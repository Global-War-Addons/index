"""Ownership of the extra string and Lua namespaces assigned by the catalog."""
from pathlib import Path
import tempfile
import unittest

import util  # noqa: F401 (sys.path)
from gwcat import content, indexcfg, ltx
from gwcat.report import Report


def registry(text):
    return indexcfg.ResourcePrefixes(ltx.parse(text), indexcfg.Reserved(prefixes=("gw_",)))


class ResourcePrefixTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.prefixes = registry("[string_prefixes]\nexample = st_ex, opt_ex\nother = st_ext\n"
                                 "[script_prefixes]\nexample = ui_ex\n")

    def check(self, addon="example", strings=(), script=None, base_files=(), base_strings=()):
        files = {}
        if strings:
            rows = "".join('<string id="%s"/>' % k for k in strings)
            files["gamedata/configs/text/eng/test.xml"] = "<string_table>" + rows + "</string_table>"
        if script:
            files["gamedata/scripts/" + script] = ""
        for path, data in files.items():
            dest = self.root / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(data, encoding="utf-8")
        report = Report("namespace")
        content.check_namespaces(self.root, files, {"id": addon}, report, base_files, self.prefixes, base_strings)
        return report

    def test_exact_or_delimited(self):
        self.assertFalse(self.check(strings=["st_ex", "st_ex_value", "OPT_EX_TIP", "st_example_tip"],
                                   script="ui_ex.script").items)
        self.assertFalse(self.check("other", ["st_ext_title"], "other_main.script").items)
        report = self.check(strings=["st_excess", "ui_ex_title"], script="ui_extra.script")
        self.assertEqual(set(report.codes("warning")), {"namespace_string", "namespace_script"})

    def test_owner_checked_before_normal_id_rule_and_without_game(self):
        report = self.check("other", ["st_ex_other_name"], "ui_ex_other.script", base_files=None)
        self.assertEqual([x["code"] for x in report.errors], ["namespace_conflict", "namespace_conflict"])

    def test_base_collisions(self):
        report = self.check(strings=["st_ex_existing"], script="ui_ex_main.script",
                            base_files={r"scripts\ui_ex_main.script"}, base_strings={"st_ex_existing"})
        self.assertEqual(len(report.errors), 2)
        self.assertEqual(set(report.codes("error")), {"namespace_conflict"})

    def test_invalid_claims(self):
        for body in ("example = st_ex\nsecond = st_ex", "example = st_ex_more\nsecond = st_ex",
                     "example = st_ex, st_ex_more", "example = st_ex,", "example = *", "index = st_ex",
                     "gw_core = st_ex", "example = st_ex\nsecond = st_example"):
            with self.subTest(body=body), self.assertRaises(indexcfg.ConfigError):
                registry("[string_prefixes]\n" + body)

    def test_alias_does_not_take_another_addon_id(self):
        self.prefixes.check_id("example")
        self.prefixes.check_id("excess")
        for name in ("ex", "ex_child", "ui_ex", "st_ex"):
            with self.subTest(name=name), self.assertRaises(indexcfg.ConfigError):
                self.prefixes.check_id(name)
