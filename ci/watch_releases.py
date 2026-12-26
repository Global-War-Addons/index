"""Find new releases before first approval. Only build-index validates packages and opens issues."""

import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "validator"))

from gwcat import ltx
from gwcat.index_build import Index, LIVE, TAG_RE
from gwcat.indexcfg import IndexConfig
from gwcat.providers import GitHubProvider, ProviderError


def find_addons(idx, cfg, provider):
    found = set()
    for repo in provider.list_repos():
        name = repo["name"]
        if repo.get("private") or not ltx.is_valid_id(name) or cfg.reserved.is_reserved(name):
            continue
        if cfg.moderation.status(name) != "listed":
            continue
        state = idx.load_state(name, repo["full_name"])
        # A replacement repo needs first approval again. Old version numbers stay taken.
        old_id, current_id = state.get("repo_id"), repo.get("repo_id")
        replaced = old_id is not None and current_id is not None and old_id != current_id
        versions = state["versions"]
        if not replaced and any(v["status"] in LIVE for v in versions.values()):
            continue
        try:
            releases = provider.list_releases(name)
        except ProviderError as exc:
            print("::warning::Cannot list releases of %s: %s" % (name, exc))
            continue
        for release in releases:
            match = TAG_RE.match(release["tag"])
            if release["draft"] or not match:
                continue
            version = match.group(1)
            # The full poll handles retries, reuploads and changes to existing versions.
            if version not in versions and version not in state.get("retry", {}):
                print("New release: %s v%s" % (name, version))
                found.add(name)
                break
    return sorted(found)


def main():
    cfg = IndexConfig(ROOT)
    provider = GitHubProvider(cfg.org, os.environ["GITHUB_TOKEN"], cfg.index_repo)
    only = ",".join(find_addons(Index(ROOT), cfg, provider))
    print("API requests: %d, addons to check: %s" % (provider.http_stats["requests"], only or "none"))
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            print("only=" + only, file=out)


if __name__ == "__main__":
    main()
