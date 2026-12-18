"""Neither a dedicated nor a catch-all Gitea delivery may launch kid CI."""

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
EL_GITEA = REPO / "apps/tekton/triggers/eventlistener.yaml"

EXCLUDED_PREFIXES = ("agentic-stoa/", "derio-homelab/")


def _docs(path: Path) -> list[dict]:
    assert path.exists(), f"missing manifest: {path.relative_to(REPO)}"
    return [d for d in yaml.safe_load_all(path.read_text()) if d]


def _trigger(name: str) -> dict:
    els = [d for d in _docs(EL_GITEA) if d.get("kind") == "EventListener"]
    triggers = [t for el in els for t in el["spec"]["triggers"]]
    matching = [t for t in triggers if t.get("name") == name]
    assert matching, f"no trigger named {name} on gitea-listener"
    return matching[0]


def test_generic_gitea_push_excludes_every_dedicated_repo_prefix() -> None:
    cel_filter = _trigger("gitea-push")["interceptors"][0]["params"][0]["value"]
    for prefix in EXCLUDED_PREFIXES:
        assert f"startsWith('{prefix}')" in cel_filter, (
            f"the generic gitea-push filter does not exclude {prefix!r}. Any repo "
            "with its own trigger must be subtracted here, or every push to it "
            "creates a second, failing gitea-ci PipelineRun."
        )


def test_no_delivery_can_create_a_kid_pipeline_during_disconnect() -> None:
    """Check resources and target namespaces, not just the old trigger name."""
    for path in EL_GITEA.parent.glob("*.yaml"):
        for doc in _docs(path):
            if doc["kind"] == "TriggerBinding":
                assert doc["metadata"]["name"] != "kid-laptops-push-binding"
            if doc["kind"] != "TriggerTemplate":
                continue
            assert doc["metadata"]["name"] != "kid-laptops-ci-template"
            for run in doc["spec"]["resourcetemplates"]:
                assert run["metadata"].get("namespace") != "kid-laptops-ci", path
