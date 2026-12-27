"""Verify Pack's published base snapshot and append one immutable [releases] entry."""
import datetime
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "validator"))
from gwcat import indexcfg, ltx

REPO = "Global-War-Addons/game-snapshots"
TEMPLATE = "https://github.com/" + REPO + "/releases/download/{tag}/{name}"
NAMES = ("base_snapshot.json.gz", "base_texts.tar.gz")
MAX_BYTES = 256 * 1024 * 1024


def validate(tag, hashes):
    if (not re.fullmatch(r"[a-zA-Z0-9._-]{1,64}", tag) or ".." in tag or
            ltx.parse_game_tag(tag) is None):
        raise ValueError("Invalid game release tag")
    if len(hashes) != 2 or not all(re.fullmatch(r"[0-9a-f]{64}", s) for s in hashes):
        raise ValueError("Expected two SHA-256 digests")


def verify(tag, hashes, fetch=urllib.request.urlopen):
    """Only public URLs from the configured repository. Never unpack the tar or run a game script."""
    validate(tag, hashes)
    url = f"https://api.github.com/repos/{REPO}/releases/tags/{tag}"
    with fetch(url, timeout=30) as resp:
        release = json.loads(resp.read(1024 * 1024))
    if release["tag_name"] != tag or release["draft"] or not release["published_at"]:
        raise ValueError("The snapshot release is not published")
    date = datetime.date.fromisoformat(release["published_at"][:10])
    for name, expected in zip(NAMES, hashes):
        with fetch(TEMPLATE.format(tag=tag, name=name), timeout=90) as resp, tempfile.TemporaryFile() as tmp:
            sha = hashlib.sha256()
            while chunk := resp.read(1024 * 1024):
                if tmp.tell() + len(chunk) > MAX_BYTES:
                    raise ValueError(f"{name} exceeds the snapshot limit")
                sha.update(chunk)
                tmp.write(chunk)
            if not tmp.tell() or sha.hexdigest() != expected:
                raise ValueError(f"SHA-256 mismatch for {name}")
            if name == NAMES[0]:
                tmp.seek(0)
                with gzip.GzipFile(fileobj=tmp) as gz:
                    data = gz.read(MAX_BYTES + 1)
                if len(data) > MAX_BYTES:
                    raise ValueError("Snapshot JSON exceeds the snapshot limit")
                snapshot = json.loads(data)
                if (snapshot["schema"] != "gw-base-snapshot" or snapshot["schema_version"] != 1
                        or snapshot["game"]["tag"] != tag or "configs\\system.ltx" not in snapshot["files"]
                        or "configs\\gw_release.ltx" not in snapshot["files"]
                        or snapshot["texts"]["storage"]["sha256"] != hashes[1]):
                    raise ValueError("Incomplete snapshot or wrong game tag / texts")
    return date.isoformat()


def register(root, tag, hashes, date):
    validate(tag, hashes)
    if datetime.date.fromisoformat(date).isoformat() != date:
        raise ValueError("Invalid publication date")
    cfg = indexcfg.IndexConfig(str(root))
    if cfg.snapshot_url != TEMPLATE:
        raise ValueError("The catalog uses a different snapshot repository")
    for existing, _ in cfg.game_releases:
        if ltx.same_game_tag(existing, tag):
            if existing == tag and cfg.snapshot_digests.get(tag) == tuple(hashes):
                return False
            raise ValueError(f"Game version {existing} already registered. Use a new tag.")
    path = root / "game_releases.ltx"
    original = path.read_bytes()
    line = f"{tag} = {date}, {hashes[0]}, {hashes[1]}\n"
    path.write_bytes(original + (b"" if original.endswith(b"\n") else b"\n") + line.encode("ascii"))
    if indexcfg.IndexConfig(str(root)).snapshot_digests.get(tag) != tuple(hashes):
        raise ValueError("The new snapshot was not registered under [releases]")
    return True


if __name__ == "__main__":
    tag = os.environ["GAME_TAG"]
    hashes = (os.environ["SNAPSHOT_SHA"], os.environ["TEXTS_SHA"])
    if sys.argv[1:] == ["verify"]:
        date = verify(tag, hashes)
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            print("date=" + date, file=out)
    elif sys.argv[1:] == ["register"]:
        register(ROOT, tag, hashes, os.environ["RELEASE_DATE"])
    else:
        raise SystemExit("Expected verify or register")
