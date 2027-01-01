"""Coverage for exported Lua names and addon-owned events, including older Pack snapshots."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import builder
import checker
import luascan
from common import dump_json_gz
from textnorm import text_sha256


class LuaReferences(unittest.TestCase):
    def test_assignment_targets(self):
        sc = luascan.scan("""
            -- forged, other = 1, 2
            local one, two = 1, 2
            A, -- units
            B, C = 2, 0.7, 0.5
            nr, foreign.field = read()
            local function f(p, q)
                local i, j = 1, 2
                i, value, q = read()
            end
            send(A, arg)
            for x, y in pairs(t) do end
        """)
        self.assertEqual(sc["vars"], {"A": 4, "B": 5, "C": 5, "nr": 6})
        self.assertEqual(sc["runtime"], ["value"])
        self.assertEqual(sc["runtime_fields"], ["foreign.field"])
        self.assertFalse(luascan.scan('local s = "x, y = 1, 2"')["vars"])

    def test_module_scope_and_inline_snapshot(self):
        names = luascan.scan("local a\nfunction f(b) end\na, b = read()")
        self.assertEqual(names["vars"], {"b": 3})
        (self.scripts / "test.script").write_text("print(base.A, base.unknown)", encoding="utf-8")
        self.snap["lua"]["modules"]["base"]["vars"] = []
        self.snap["texts"] = {"storage": {"mode": "inline"},
                              "files": {self.vp: {"sha256": text_sha256(self.source), "text": self.source}}}
        self.assertEqual(self.problems(), [("lua_name", "base.unknown")])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.scripts = self.root / "addon/gamedata/scripts"
        self.scripts.mkdir(parents=True)
        self.vp = "scripts\\base.script"
        self.source = "A, B, C = 1, 2, 3\nlocal hidden, private = 1, 2\n"
        self.snap = {"game": {"tag": "1.2"}, "files": {}, "ltx": {"trees": {}},
                     "lua": builder.build_lua({self.vp: self.source}), "events": {"used_by_base": ["ready"]}}
        self.args = SimpleNamespace(snapshot=str(self.root / "base_snapshot.json.gz"), old_snapshot=None,
                                    addon=str(self.root / "addon"), out=str(self.root / "report.json"), format="json")

    def problems(self):
        dump_json_gz(self.snap, self.args.snapshot)
        checker.run(self.args)
        result = json.loads(Path(self.args.out).read_text(encoding="utf-8"))
        return [(p["kind"], p["ref"]) for p in result["problems"]]

    def test_own_events_across_scripts(self):
        (self.scripts / "a.script").write_text("""
            RegisterScriptCallback("ready", f)
            RegisterScriptCallback("custom", f)
            UnregisterScriptCallback("custom", f)
            RegisterScriptCallback("typo", f)
            RegisterScriptCallback("fake", f)
            RegisterScriptCallback("prefix", f)
        """, encoding="utf-8")
        (self.scripts / "z.script").write_text("""
            -- event_bus.declare("typo", "")
            local text = [[event_bus.declare("fake", "")]]
            other.event_bus.declare("fake", "")
            event_bus.declare("prefix" .. suffix, "")
            function on_load()
                event_bus.declare(
                    'custom', "Is")
            end
        """, encoding="utf-8")
        self.assertEqual(self.problems(), [("event", "typo"), ("event", "fake"), ("event", "prefix")])
        (self.scripts / "z.script").unlink()
        self.assertIn(("event", "custom"), self.problems())

    def test_snapshot_and_legacy_pack(self):
        (self.scripts / "test.script").write_text("print(base.A, base.B, base.C, base.hidden, base.typo)",
                                                 encoding="utf-8")
        expected = [("lua_name", "base.hidden"), ("lua_name", "base.typo")]
        self.assertEqual(self.problems(), expected)
        # Pack's pinned generator did not record multiple assignments in the JSON.
        self.snap["lua"]["modules"]["base"]["vars"] = []
        self.assertIn(("lua_name", "base.A"), self.problems())
        name = "base_texts.tar.gz"
        builder.write_texts_tar({self.vp: self.source}, str(self.root / name))
        meta = {"sha256": text_sha256(self.source), "size": len(self.source)}
        self.snap["texts"] = {"storage": {"mode": "tar", "file": name}, "files": {self.vp: meta}}
        self.assertEqual(self.problems(), expected)
        meta["sha256"] = "0" * 64
        self.assertIn(("lua_name", "base.A"), self.problems())
