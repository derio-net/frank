"""Exercise the two signed placement routes, the shipped planner and its git transport."""
import io
import json
import shutil
import urllib.request

import pytest

from .test_ci_mirror_resilience import _cel, _github_listener, _run_plan_main
from .test_kid_laptops_mirror_wiring import _eval_cel
from . import test_mirror_reconcile_behaviour as behaviour
from .test_mirror_reconcile_behaviour import NAME, _git, _head, _plan, _run

runner = behaviour.runner
world = behaviour.world

KID = "derio-homelab/kid-laptops"
BRAIN = "agentic-stoa/second-brain"


@pytest.mark.parametrize("repo", [KID, BRAIN])
@pytest.mark.parametrize("branch,deleted,accept", [
    ("fr", False, True), ("fr-config", False, True), ("fr", True, False),
    ("fr-queue/one", False, False), ("fr-config-change/x", False, False),
    ("sync-pr-4", False, False), ("main", False, False),
])
def test_placement_event_admission(repo, branch, deleted, accept):
    routes = [t for t in _github_listener()["spec"]["triggers"] if t["name"].endswith("-placement-sync")]
    for name in (repo, "other/" + repo.split("/")[1]):
        event = {"repository": {"full_name": name}, "ref": f"refs/heads/{branch}", "deleted": deleted}
        matched = [t for t in routes if _eval_cel(_cel(t)["filter"], event)]
        if not accept or name != repo:
            assert not matched
            continue
        route, = matched
        github = next(i for i in route["interceptors"] if i["ref"]["name"] == "github")
        params = {p["name"]: p["value"] for p in github["params"]}
        assert params["eventTypes"] == ["push"]
        owner = "stoa" if name == BRAIN else "derio-homelab"
        assert params["secretRef"]["secretName"] == f"{owner}-github-webhook-secret"
        assert route["template"]["ref"] == f"{name.split('/')[1]}-placement-template"


@pytest.mark.parametrize("repo, rid, token", [
    (KID, 15, "GITHUB_TOKEN_DERIO_HOMELAB"), (BRAIN, 8, "GITHUB_TOKEN"),
])
@pytest.mark.parametrize("mode", [
    "private", "public", "missing-token", "wrong-id", "wrong-name", "unknown",
    "wrong-type", "offline", "empty", "source-denied", "first-ref",
])
def test_private_repair_admits_only_verified_replicas(tmp_path, monkeypatch, repo, rid, token, mode):
    class API:
        def open(self, request, timeout):
            assert request.full_url == f"http://gitea-http.gitea.svc:3000/api/v1/repos/{repo}"
            assert request.get_header("Authorization") == "token reader"
            if mode == "offline":
                raise OSError("unreachable")
            obj = {"id": rid, "full_name": repo, "private": True}
            if mode == "unknown":
                del obj["private"]
            if mode == "public":
                obj["private"] = False
            if mode == "wrong-id":
                obj["id"] += 1
            if mode == "wrong-name":
                obj["full_name"] = "elsewhere/project"
            if mode == "wrong-type":
                obj["private"] = "true"
            reply = io.BytesIO(json.dumps(obj).encode())
            reply.status = 200
            return reply

    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: API())
    sha = "a" * 40

    def github(path, auth):
        assert auth == "installation"
        if path == f"/repos/{repo}":
            return {"default_branch": "main"}
        if path.endswith("/branches/main"):
            return {"commit": {"sha": sha, "commit": {"committer": {"date": "2020-01-01T00:00:00Z"}}}}
        if "/pulls?" in path:
            return [{"number": 7, "head": {"sha": sha, "repo": {"full_name": repo}}}]
        if path.endswith("/commits/" + sha):
            return {"commit": {"committer": {"date": "2020-01-01T00:00:00Z"}}}
        assert path == f"/repos/{repo}/git/matching-refs/heads/fr"
        if mode == "source-denied":
            raise PermissionError("404")
        branches = [] if mode == "empty" else ["fr", "fr-queue/test", "fr-config-change/x"]
        if mode not in {"first-ref", "empty"}:
            branches.append("fr-config")
        return [{"ref": f"refs/heads/{b}", "object": {"type": "commit", "sha": sha}}
                for b in branches]

    plan, errors = _run_plan_main(
        tmp_path, monkeypatch, github, main=repo, pr=repo,
        env_extra={token: "installation", "GITEA_TOKEN": "" if mode == "missing-token" else "reader"},
    )
    if mode not in {"private", "empty", "source-denied", "first-ref"}:
        assert not plan and "private Gitea destination not verified" in errors
        return
    assert bool(errors) == (mode == "source-denied")
    expected = {"refs/heads/main", "refs/heads/sync-pr-7"}
    if mode in {"first-ref", "private"}:
        expected.add("refs/heads/fr")
    if mode == "private":
        expected.add("refs/heads/fr-config")
    assert {line.split()[2] for line in plan.splitlines()} == expected


def _mirror(world):
    for side in ("github", "gitea"):
        target = world["root"] / side / f"{BRAIN}.git"
        shutil.copytree(world["root"] / side / f"{NAME}.git", target)
    world["gitea"] = target
    return world["root"] / "github" / f"{BRAIN}.git"


def _publish(world, source, name, filename):
    src = world["src"]
    _git("switch", "--orphan", name, cwd=src)
    path = src / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("sample\n")
    _git("add", filename, cwd=src)
    _git("commit", "-qm", name, cwd=src)
    _git("push", "-q", str(source), name, cwd=src)
    return _git("rev-parse", "HEAD", cwd=src)


def _repair(world, name, sha, have="-"):
    ref = f"refs/heads/{name}"
    _plan(world, f"{BRAIN} {ref} {ref} {sha} {have}")
    return _run(world, "push.sh")


@pytest.mark.parametrize("first", ["fr", "fr-config"])
def test_full_ci_checkout_gets_both_independent_histories(world, first):
    source = _mirror(world)
    names = {"fr": "features/month/item/spec.md", "fr-config": ".fr/settings.yaml"}
    for name in (first, next(k for k in names if k != first)):
        sha = _publish(world, source, name, names[name])
        result = _repair(world, name, sha)
        assert not result.returncode, result.stdout + result.stderr
        assert _head(world, "refs/heads/" + name) == sha
    checkout = world["root"] / "ci"
    _git("clone", "--no-local", "-b", "main", str(world["gitea"]), str(checkout))
    assert _git("rev-parse", "--is-shallow-repository", cwd=checkout) == "false"
    for name, path in names.items():
        assert _git("show", f"origin/{name}:{path}", cwd=checkout) == "sample"
    assert _git("rev-parse", "HEAD", cwd=checkout) == world["c"]["c1"]


@pytest.mark.parametrize("folder", [".gitea", ".github"])
def test_workflow_tip_never_reaches_mirror(world, folder):
    source = _mirror(world)
    sha = _publish(world, source, "fr", f"{folder}/workflows/run.yml")
    assert _repair(world, "fr", sha).returncode != 0
    assert not _git("ls-remote", str(world["gitea"]), "refs/heads/fr")


def test_replays_foreign_shas_and_divergence_do_not_replace_history(world):
    source = _mirror(world)
    old = _publish(world, source, "fr", "features/item/spec.md")
    assert not _repair(world, "fr", old).returncode
    src = world["src"]
    _git("commit", "--allow-empty", "-qm", "next", cwd=src)
    new = _git("rev-parse", "HEAD", cwd=src)
    _git("push", "-q", str(source), "fr", cwd=src)
    assert _repair(world, "fr", old).returncode != 0
    assert _repair(world, "fr", world["c"]["p1"]).returncode != 0
    assert _head(world, "refs/heads/fr") == old
    assert not _repair(world, "fr", new, old).returncode
    _git("switch", "--detach", old, cwd=src)
    _git("commit", "--allow-empty", "-qm", "other", cwd=src)
    fork = _git("rev-parse", "HEAD", cwd=src)
    # Use another empty mirror and an independent tip, no forced update.
    other = world["root"] / "other"
    _git("init", "-q", "--bare", str(other))
    _git("push", "-q", str(other), "HEAD:refs/heads/fr", cwd=src)
    world["gitea"].rename(world["root"] / "original")
    other.rename(world["gitea"])
    assert _repair(world, "fr", new, fork).returncode != 0
    assert _head(world, "refs/heads/fr") == fork
