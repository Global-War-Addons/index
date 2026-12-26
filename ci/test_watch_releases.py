import unittest
from unittest.mock import Mock, call, patch

import watch_releases as watch
from gwcat.indexcfg import Moderation, Reserved


def release(tag, draft=False):
    return {"tag": tag, "draft": draft}


class WatchReleasesTests(unittest.TestCase):
    def setUp(self):
        self.cfg = Mock(reserved=Reserved(prefixes=["gw_"]), moderation=Moderation())
        self.states = {}
        self.idx = Mock(spec=watch.Index)
        self.idx.load_state.side_effect = lambda name, repo: self.states.get(name, {"versions": {}})
        self.provider = Mock(spec=watch.GitHubProvider)

    def scan(self, *names):
        self.provider.list_repos.return_value = [
            {"name": name, "full_name": "org/" + name, "repo_id": 42, "private": name == "private"}
            for name in names]
        with patch("builtins.print"):
            result = watch.find_addons(self.idx, self.cfg, self.provider)
        self.provider.download_asset.assert_not_called()
        self.provider.create_issue.assert_not_called()
        self.idx.save_state.assert_not_called()
        return result

    def test_only_read_releases_of_unapproved_addons(self):
        self.cfg.moderation.blocked["blocked"] = "blocked"
        self.cfg.moderation.revoked["revoked"] = "revoked"
        for status in watch.LIVE:
            self.states[status] = {"versions": {"1.0.0": {"status": status}}}
        self.provider.list_releases.return_value = [release("v2.0.0")]
        self.assertEqual(self.scan("index", "template", "gw_reserved", "not-an-id", "private",
                                   "blocked", "revoked", "listed", "yanked", "new"), ["new"])
        self.provider.list_releases.assert_called_once_with("new")

    def test_ignore_known_versions_retries_drafts_and_bad_tags(self):
        self.states["addon"] = {"versions": {"1.0.0": {"status": "pending"}, "1.0.1": {"status": "rejected"},
                                             "1.0.2": {"status": "invalid"}}, "retry": {"1.0.3": {"count": 1}}}
        self.provider.list_releases.return_value = [
            release("v1.0.0"), release("v1.0.1"), release("v1.0.2"), release("v1.0.3"),
            release("v1.0.4", draft=True), release("v01.0.4"), release("latest")]
        self.assertEqual(self.scan("addon"), [])

    def test_one_entry_per_addon_even_while_an_earlier_version_is_pending(self):
        self.states["waiting"] = {"versions": {"1.0.0": {"status": "pending"}}}
        self.provider.list_releases.return_value = [release("v1.0.0"), release("v1.1.0"), release("v1.2.0")]
        self.assertEqual(self.scan("waiting", "fresh"), ["fresh", "waiting"])

    def test_replaced_repo_and_error_in_another_repo(self):
        self.states["replaced"] = {"repo_id": 41, "versions": {"1.0.0": {"status": "listed"}}}
        self.provider.list_releases.side_effect = [
            watch.ProviderError("unavailable"), [release("v1.0.0"), release("v1.0.1")]]
        self.assertEqual(self.scan("broken", "replaced"), ["replaced"])
        self.assertEqual(self.provider.list_releases.call_args_list, [call("broken"), call("replaced")])
