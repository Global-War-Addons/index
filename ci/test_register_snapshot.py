import gzip
import hashlib
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest

import register_snapshot as reg


def sha(data):
    return hashlib.sha256(data).hexdigest()


class RegisterSnapshotTests(unittest.TestCase):
    tag = "0.6.1-Beta"
    date = "2026-12-27"

    def setUp(self):
        self.release = {"tag_name": self.tag, "draft": False, "published_at": self.date + "T21:24:30Z"}
        self.texts = gzip.compress(b"texts")
        self.base = {
            "schema": "gw-base-snapshot", "schema_version": 1,
            "game": {"tag": self.tag},
            "files": {"configs\\system.ltx": {}, "configs\\gw_release.ltx": {}},
            "texts": {"storage": {"sha256": sha(self.texts)}},
        }
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("source", "moderation", "reserved_ids", "tags"):
            shutil.copy(reg.ROOT / (name + ".ltx"), self.root)
        self.path = self.root / "game_releases.ltx"
        self.path.write_bytes(b"; keep this\n[releases]")

    def snapshot(self):
        return gzip.compress(json.dumps(self.base).encode(), mtime=0)

    def hashes(self):
        return sha(self.snapshot()), sha(self.texts)

    def fetch(self, url, timeout):
        if url == "https://api.github.com/repos/" + reg.REPO + "/releases/tags/" + self.tag:
            return io.BytesIO(json.dumps(self.release).encode())
        for name, blob in zip(reg.NAMES, (self.snapshot(), self.texts)):
            if url == reg.TEMPLATE.format(tag=self.tag, name=name):
                return io.BytesIO(blob)
        self.fail(url)

    def test_verify_register_and_repeat(self):
        hashes = self.hashes()
        date = reg.verify(self.tag, hashes, self.fetch)
        self.assertEqual(date, self.date)
        self.assertTrue(reg.register(self.root, self.tag, hashes, date))
        self.assertFalse(reg.register(self.root, self.tag, hashes, "2026-12-28"))
        self.assertEqual(self.path.read_text(), "; keep this\n[releases]\n" +
                         f"{self.tag} = {date}, {hashes[0]}, {hashes[1]}\n")

    def test_immutable_and_no_alias(self):
        hashes = self.hashes()
        reg.register(self.root, "v1.4", hashes, self.date)
        before = self.path.read_bytes()
        for tag, pair in [("1.4.0", hashes), ("v1.4", ("a" * 64, hashes[1]))]:
            with self.assertRaises(ValueError):
                reg.register(self.root, tag, pair, self.date)
        self.assertEqual(self.path.read_bytes(), before)

    def test_bad_dispatch_rejected_before_fetch(self):
        for tag, pair in [("../a", self.hashes()), ("latest", self.hashes()), ("1.4", ("abc", "def"))]:
            with self.assertRaises(ValueError):
                reg.verify(tag, pair, lambda *a, **k: self.fail("unexpected fetch"))

    def test_only_published_matching_snapshot(self):
        self.release["draft"] = True
        with self.assertRaises(ValueError):
            reg.verify(self.tag, self.hashes(), self.fetch)
        self.release["draft"] = False
        for key, value in [("game", {"tag": "0.1"}), ("files", {}), ("schema_version", 99)]:
            old = self.base[key]
            self.base[key] = value
            with self.assertRaises(ValueError):
                reg.verify(self.tag, self.hashes(), self.fetch)
            self.base[key] = old

    def test_verify_both_digests_and_text_reference(self):
        h = self.hashes()
        self.texts = b"changed"
        for pair in (("0" * 64, h[1]), h, self.hashes()):
            with self.assertRaises(ValueError):
                reg.verify(self.tag, pair, self.fetch)
