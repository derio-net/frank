"""Guard the GitHub -> Gitea mirror wiring for derio-homelab/kid-laptops.

kid-laptops is private and lives in a THIRD GitHub org — neither `derio-net`
nor `agentic-stoa` — so it cannot reuse either existing credential.

Three traps are locked down here, each of which fails silently:

  - **The ESO namespace trap.** ESO resolves `auth.privateKey.secretRef` in the
    CONSUMING ExternalSecret's namespace and *ignores* a `namespace:` field on
    the ref. Writing one looks correct, reads correct in review, and leaves the
    ExternalSecret in SecretSyncedError forever while ArgoCD reports green.
    That exact mistake hid for seven days on `frank-gitops-push`.

  - **Token TTL vs refresh.** A GitHub App installation token lives ~1h. A
    refreshInterval at or above that guarantees windows where Tekton reads an
    expired token.

  - **The frozen-array trap.** `github-pull-sync` hardcodes the `stoa-github-mirror`
    Secret inside `.spec.tasks[]`, and this repo's tekton-extras
    `ignoreDifferences` carries array-item jqPathExpressions on `.spec.tasks[]?`
    — which make ArgoCD carry the LIVE array into every apply, so edits to it
    are discarded while syncs report Succeeded. kid-laptops therefore gets its
    own Pipeline object rather than a new param on the shared one. This test
    asserts the shared pipeline was left alone.
"""

import re
from pathlib import Path

import pytest
import yaml  # hard dep (pyproject) — a missing yaml must ERROR, not silently skip

REPO = Path(__file__).resolve().parents[2]
GENERATOR = REPO / "apps/tekton/manifests/clustergenerator-derio-homelab-github-app.yaml"
MIRROR_ES = REPO / "apps/tekton/manifests/externalsecret-derio-homelab-github-mirror.yaml"
WEBHOOK_ES = REPO / "apps/tekton/manifests/externalsecret-derio-homelab-github-webhook-secret.yaml"
PULL_SYNC = REPO / "apps/tekton/pipelines/derio-homelab-pull-sync.yaml"
SHARED_PULL_SYNC = REPO / "apps/tekton/pipelines/github-pull-sync.yaml"
EL_GITHUB = REPO / "apps/tekton/triggers/eventlistener-github.yaml"

# homelab-fr-automation, owned by derio-homelab. NOT derio-fr-automation (3994132):
# that App is private to derio-net, so installing it here would have required
# flipping it to "Any account" — a setting GitHub only lets you flip back while
# there are no installations outside the owner account.
HOMELAB_APP_ID = "4403773"
HOMELAB_KEY_SECRET = "github-app-homelab-key"
TRIGGER_NAME = "derio-homelab-main-sync"
REPO_FULL_NAME = "derio-homelab/kid-laptops"


def _docs(path: Path) -> list[dict]:
    assert path.exists(), f"missing manifest: {path.relative_to(REPO)}"
    return [d for d in yaml.safe_load_all(path.read_text()) if d]


def _one(path: Path, kind: str) -> dict:
    matches = [d for d in _docs(path) if d.get("kind") == kind]
    assert len(matches) == 1, f"expected one {kind} in {path.name}, got {len(matches)}"
    return matches[0]


def test_generator_uses_the_orgs_own_app_and_key() -> None:
    gen = _one(GENERATOR, "ClusterGenerator")
    assert gen["metadata"]["name"] == "github-app-derio-homelab"
    spec = gen["spec"]
    assert spec["kind"] == "GithubAccessToken"
    gen_spec = spec["generator"]["githubAccessTokenSpec"]
    assert gen_spec["appID"] == HOMELAB_APP_ID, (
        "must be derio-homelab's own App, not derio-net's derio-fr-automation"
    )
    # A real installation id, not a leftover sentinel.
    assert gen_spec["installID"].isdigit(), gen_spec["installID"]
    # Per-org key: reusing github-app-derio-key would put both orgs behind one
    # private key, losing the per-org revocation that motivated a separate App.
    assert gen_spec["auth"]["privateKey"]["secretRef"]["name"] == HOMELAB_KEY_SECRET


def test_generator_private_key_ref_omits_namespace() -> None:
    gen = _one(GENERATOR, "ClusterGenerator")
    ref = gen["spec"]["generator"]["githubAccessTokenSpec"]["auth"]["privateKey"]["secretRef"]
    assert "namespace" not in ref, (
        "secretRef must NOT carry a namespace: ESO resolves it in the consuming "
        "ExternalSecret's namespace and ignores this field. Setting it produces "
        "a permanently unsynced secret with no error anywhere but the ES status."
    )
    assert ref["name"] and ref["key"]


def test_mirror_externalsecret_consumes_the_generator_and_refreshes_under_an_hour() -> None:
    es = _one(MIRROR_ES, "ExternalSecret")
    assert es["metadata"]["namespace"] == "tekton-pipelines"
    gen_ref = es["spec"]["dataFrom"][0]["sourceRef"]["generatorRef"]
    assert gen_ref["kind"] == "ClusterGenerator"
    assert gen_ref["name"] == "github-app-derio-homelab"

    interval = es["spec"]["refreshInterval"]
    assert interval.endswith("m"), f"expected minutes, got {interval!r}"
    assert int(interval[:-1]) < 60, (
        f"refreshInterval {interval} is not under the ~1h installation-token TTL"
    )


def test_webhook_hmac_secret_is_its_own_not_borrowed_from_stoa() -> None:
    es = _one(WEBHOOK_ES, "ExternalSecret")
    assert es["spec"]["target"]["name"] == "derio-homelab-github-webhook-secret"
    remote_key = es["spec"]["data"][0]["remoteRef"]["key"]
    assert not remote_key.startswith("/agentic-stoa/"), (
        "a derio-homelab webhook must not share the agentic-stoa HMAC secret"
    )


def test_kid_laptops_has_its_own_pull_sync_pipeline() -> None:
    pipeline = _one(PULL_SYNC, "Pipeline")
    assert pipeline["metadata"]["name"] == "derio-homelab-pull-sync"
    rendered = PULL_SYNC.read_text()
    assert "derio-homelab-github-mirror" in rendered, (
        "the pipeline must read the derio-homelab token, not the stoa one"
    )
    assert "stoa-github-mirror" not in rendered


def test_shared_pull_sync_pipeline_was_not_edited() -> None:
    rendered = SHARED_PULL_SYNC.read_text()
    assert "derio-homelab" not in rendered, (
        "github-pull-sync's .spec.tasks[] is inside a frozen array "
        "(tekton-extras ignoreDifferences uses array-item jqPathExpressions on "
        ".spec.tasks[]?). Edits there apply green and never go live. Add a new "
        "Pipeline object instead."
    )


def test_github_eventlistener_has_a_kid_laptops_main_sync_trigger() -> None:
    els = [d for d in _docs(EL_GITHUB) if d.get("kind") == "EventListener"]
    triggers = [t for el in els for t in el["spec"]["triggers"]]
    matching = [t for t in triggers if t.get("name") == TRIGGER_NAME]
    assert matching, f"no trigger named {TRIGGER_NAME}"
    trigger = matching[0]

    cel = [i for i in trigger["interceptors"] if i.get("ref", {}).get("name") == "cel"]
    assert cel, "expected a cel interceptor"
    cel_filter = cel[0]["params"][0]["value"]
    assert REPO_FULL_NAME in cel_filter
    assert "refs/heads/main" in cel_filter

    gh = [i for i in trigger["interceptors"] if i.get("ref", {}).get("name") == "github"]
    assert gh, "expected the github ClusterInterceptor for HMAC validation"
    secret_param = next(p for p in gh[0]["params"] if p["name"] == "secretRef")
    assert secret_param["value"]["secretName"] == "derio-homelab-github-webhook-secret"

    bound = {b["name"] for b in trigger["bindings"]}
    assert {"github-repo", "gitea-repo", "sha", "ref-to"} <= bound, bound


EL_GITEA = REPO / "apps/tekton/triggers/eventlistener.yaml"


def _trigger_filter(path: Path, trigger_name: str) -> str:
    els = [d for d in _docs(path) if d.get("kind") == "EventListener"]
    for el in els:
        for t in el["spec"]["triggers"]:
            if t.get("name") == trigger_name:
                for i in t["interceptors"]:
                    if i.get("ref", {}).get("name") == "cel":
                        return next(p["value"] for p in i["params"] if p["name"] == "filter")
    raise AssertionError(f"no cel filter on trigger {trigger_name}")


class _Obj(dict):
    """Attribute access over a payload, as CEL's `body.a.b` reads it."""

    def __getattr__(self, name):
        try:
            v = self[name]
        except KeyError as exc:  # a missing field is a CEL evaluation error
            raise AttributeError(name) from exc
        return _Obj(v) if isinstance(v, dict) else v


class _Headers:
    def __init__(self, headers: dict):
        self._h = {k.lower(): v for k, v in headers.items()}

    def match(self, name: str, value: str) -> bool:
        return self._h.get(name.lower()) == value


def _eval_cel(expr: str, body: dict, headers: dict | None = None) -> bool:
    """Evaluate the SUBSET of CEL these trigger filters use (l-tests-r5):
    `&&`, `||`, `==`, `!=`, `in [...]`, `has(x.y)`, `header.match(n, v)`,
    `body.after.matches(pattern)`, `body.ref.startsWith(prefix)` and
    single-quoted strings. Anything outside that subset fails loudly rather than
    being guessed at, so a filter that grows new syntax breaks this test first."""
    expr = re.sub(r"body\.after\.matches\(('[^']+')\)", r"_match(\1, body.after)", expr)
    expr = expr.replace("body.ref.startsWith(", "body.ref.startswith(")
    if re.search(r"[?:]|\bmatches\(|\bsize\(|\bstartsWith|\bendsWith|\bexists", expr):
        raise AssertionError(f"filter uses CEL outside the evaluated subset: {expr}")
    py = re.sub(r"\bhas\(([\w.]+)\)", r"_has(lambda: \1)", expr)
    py = py.replace("&&", " and ").replace("||", " or ")
    py = re.sub(r"!(?!=)", " not ", py)

    def _has(fn):
        try:
            fn()
            return True
        except AttributeError:
            return False

    # Names go in GLOBALS: the lambdas `has()` becomes resolve free names there.
    scope = {"__builtins__": {}, "body": _Obj(body), "header": _Headers(headers or {}), "_has": _has}
    scope["_match"] = lambda pattern, value: re.search(pattern, value, re.ASCII) is not None
    return bool(eval(py, scope))  # noqa: S307 - repo-owned filter text


def _pr_event(action: str, head_repo: str | None, repo: str = REPO_FULL_NAME, number: int = 4) -> dict:
    pr = {"number": number, "head": {"sha": "c" * 40}}
    if head_repo is not None:
        pr["head"]["repo"] = {"full_name": head_repo}
    return {"action": action, "repository": {"full_name": repo}, "pull_request": pr}


@pytest.mark.parametrize(
    "event, admitted",
    [
        (_pr_event("opened", REPO_FULL_NAME), True),
        (_pr_event("synchronize", REPO_FULL_NAME), True),
        (_pr_event("reopened", REPO_FULL_NAME), True),
        (_pr_event("synchronize", "someone/kid-laptops-fork"), False),  # fork: never writes sync-pr
        (_pr_event("opened", None), False),  # deleted fork repo: head.repo is null
        (_pr_event("closed", REPO_FULL_NAME), False),
        (_pr_event("labeled", REPO_FULL_NAME), False),
        (_pr_event("synchronize", "derio-homelab/other", repo="derio-homelab/other"), False),
    ],
)
def test_homelab_pr_sync_admits_only_same_repo_kid_laptops_pr_heads(event: dict, admitted: bool) -> None:
    """R1, evaluated against payloads rather than grepped."""
    cel_filter = _trigger_filter(EL_GITHUB, "derio-homelab-pr-sync")
    assert _eval_cel(cel_filter, event) is admitted


@pytest.mark.parametrize(
    "change, admitted",
    [
        ({}, True),
        ({"ref": "refs/heads/sync-pr-4"}, False),
        ({"ref": "refs/pull/42/head"}, False),
        ({"ref": "refs/tags/main"}, False),
        ({"ref": "refs/heads/fr"}, False),
        ({"ref": "refs/heads/fr-config"}, False),
        ({"ref": "refs/heads/main-fork"}, False),
        ({"deleted": True}, False),
        ({"after": "0" * 40}, False),
        ({"after": "abcd"}, False),
        ({"after": "a" * 41}, False),
        ({"after": "a" * 39 + "z"}, False),
        ({"repository": {"id": 9}}, False),
        ({"repository": {"full_name": "someone/kid-laptops"}}, False),
        ({"repository": {"fork": True}}, False),
        ({"repository": {"private": False}}, False),
    ],
)
def test_signed_kid_main_admission(change: dict, admitted: bool) -> None:
    event = {"ref": "refs/heads/main", "after": "a" * 40, "deleted": False, **change}
    event["repository"] = {
        "full_name": REPO_FULL_NAME, "id": 1204223597, "fork": False, "private": True,
        **change.get("repository", {}),
    }
    assert _eval_cel(_trigger_filter(EL_GITHUB, "kid-laptops-main-ci"), event) is admitted


@pytest.mark.parametrize(
    "change, admitted",
    [
        ({}, True),
        ({"ref": "refs/heads/fr-queue/one"}, True),
        ({"ref": "refs/heads/main"}, False),
        ({"ref": "refs/heads/sync-pr-4"}, False),
        ({"ref": "refs/heads/fr"}, False),
        ({"ref": "refs/heads/fr-config-change/x"}, False),
        ({"ref": "refs/tags/fr-queue/s-0123abcd/slot-1"}, False),
        ({"deleted": True}, False),
        ({"repository": {"full_name": "derio-homelab/homelab"}}, False),
    ],
)
def test_queue_sync_admits_only_kid_laptops_queue_branch_pushes(change: dict, admitted: bool) -> None:
    event = {
        "ref": "refs/heads/fr-queue/s-0123abcd/slot-1", "after": "a" * 40, "deleted": False,
        "repository": {"full_name": REPO_FULL_NAME}, **change,
    }
    assert _eval_cel(_trigger_filter(EL_GITHUB, "kid-laptops-queue-sync"), event) is admitted


def test_queue_sync_mirrors_the_pushed_commit_under_the_same_branch() -> None:
    el = _one(EL_GITHUB, "EventListener")
    trigger = next(t for t in el["spec"]["triggers"] if t["name"] == "kid-laptops-queue-sync")
    bound = {b["name"]: b["value"] for b in trigger["bindings"]}
    assert bound == {
        "github-repo": REPO_FULL_NAME, "gitea-repo": REPO_FULL_NAME,
        "sha": "$(body.after)", "ref-to": "$(body.ref)",
    }
    assert trigger["template"]["ref"] == "derio-homelab-pr-sync-template"


def test_mirror_pushes_cannot_start_the_old_ci_pipeline() -> None:
    triggers = _one(EL_GITEA, "EventListener")["spec"]["triggers"]
    for trigger in triggers:
        assert trigger["template"].get("ref") != "kid-laptops-ci-template"
        assert not any(b.get("ref") == "kid-laptops-push-binding" for b in trigger.get("bindings", []))
