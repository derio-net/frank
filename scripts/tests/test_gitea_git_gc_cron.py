"""Guard: Gitea's periodic `git gc` cron is declared ON.

Gitea 1.25 ships `cron.git_gc_repos` DISABLED. Without a full gc, an
unreachable commit that lost its parent to an incremental prune stays in its
pack forever, and Gitea's post-sync `git commit-graph write` (a scan of every
packed commit, dangling ones included) fails on every mirror sync. That was
tekton-bot/frank, failing ~80x/day from 2026-11-12 to 2026-11-29. Plain `git
gc` (Gitea's default ARGS) drops the dangling commit; proven on a copy of the
live repo.
"""

from pathlib import Path

import yaml

VALUES = Path(__file__).resolve().parents[2] / "apps/gitea/values.yaml"


def _gc_cron():
    config = yaml.safe_load(VALUES.read_text())["gitea"]["config"]
    assert "cron.git_gc_repos" in config, "Gitea's git gc cron is off by default and must be declared"
    return config["cron.git_gc_repos"]


def test_git_gc_cron_is_enabled():
    assert _gc_cron()["ENABLED"] is True


def test_git_gc_runs_plain_gc():
    # Extra ARGS (e.g. --aggressive) are not what was proven, and --prune=now
    # would drop unreachable objects inside the 2-week safety window.
    assert _gc_cron().get("ARGS", "") == ""
