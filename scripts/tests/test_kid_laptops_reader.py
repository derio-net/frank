"""Private main CI may read its repository, not the mirror writer or App key."""

import re
from pathlib import Path

import yaml

TEKTON = Path(__file__).resolve().parents[2] / "apps/tekton"
MANIFESTS = TEKTON / "manifests"
SOURCE = "tekton-pipelines"
CI = "kid-laptops-ci"
READER = "kid-laptops-github-reader"


def _reader(kind, namespace):
    docs = yaml.safe_load_all((MANIFESTS / f"{READER}.yaml").read_text())
    (doc,) = [d for d in docs if d["kind"] == kind and d["metadata"].get("namespace") == namespace]
    return doc


def test_reader_is_narrowed_before_crossing_namespaces():
    mirror = yaml.safe_load((MANIFESTS / "clustergenerator-derio-homelab-github-app.yaml").read_text())
    org = mirror["spec"]["generator"]["githubAccessTokenSpec"]
    gen = _reader("GithubAccessToken", SOURCE)
    assert gen["apiVersion"] == "generators.external-secrets.io/v1alpha1"
    assert gen["spec"] == {
        "appID": org["appID"], "installID": org["installID"], "auth": org["auth"],
        "permissions": {"contents": "read", "metadata": "read"},
        "repositories": ["kid-laptops"],
    }
    mint = _reader("ExternalSecret", SOURCE)["spec"]
    assert mint["target"]["name"] == READER
    assert mint["dataFrom"] == [{"sourceRef": {"generatorRef": {
        "apiVersion": gen["apiVersion"], "kind": gen["kind"], "name": gen["metadata"]["name"],
    }}}]
    assert mint["target"]["template"]["mergePolicy"] == "Replace"
    assert set(mint["target"]["template"]["data"]) == {"token"}
    copy = _reader("ExternalSecret", CI)["spec"]
    assert copy["target"]["name"] == READER
    assert copy["target"]["deletionPolicy"] == "Delete"
    assert "dataFrom" not in copy
    # Argo owns `data` as one atomic list, so ESO's defaulted remoteRef fields
    # must be declared or the live object never matches (permanent OutOfSync).
    assert copy["data"] == [{"secretKey": "token", "remoteRef": {
        "key": READER, "property": "token",
        "conversionStrategy": "Default", "decodingStrategy": "None", "metadataPolicy": "None",
    }}]


def test_reader_gets_one_named_secret_and_no_task_account_has_its_role():
    store = _reader("SecretStore", CI)
    copy = _reader("ExternalSecret", CI)["spec"]
    assert copy["secretStoreRef"] == {"kind": "SecretStore", "name": store["metadata"]["name"]}
    reader = _reader("ServiceAccount", CI)
    assert reader["automountServiceAccountToken"] is False
    account = reader["metadata"]["name"]
    assert account not in {"default", "kid-laptops-ci-kubevirt", "tekton-triggers-sa"}
    assert store["spec"]["provider"]["kubernetes"] == {
        "remoteNamespace": SOURCE,
        "server": {"url": "https://kubernetes.default.svc", "caProvider": {
            "type": "ConfigMap", "name": "kube-root-ca.crt", "key": "ca.crt",
        }},
        "auth": {"serviceAccount": {"name": account}},
    }
    role = _reader("Role", SOURCE)
    assert role["rules"] == [{
        "apiGroups": [""], "resources": ["secrets"], "verbs": ["get"], "resourceNames": [READER],
    }]
    grant = _reader("RoleBinding", SOURCE)
    assert grant["roleRef"]["kind"] == "Role"
    assert grant["roleRef"]["name"] == role["metadata"]["name"]
    assert grant["subjects"] == [{"kind": "ServiceAccount", "name": account, "namespace": CI}]


def test_rotation_budget_includes_propagation_and_resolver_cache():
    def seconds(namespace):
        spec = _reader("ExternalSecret", namespace)["spec"]
        assert spec.get("refreshPolicy", "Periodic") == "Periodic"
        interval = re.fullmatch(r"([1-9][0-9]*)([smh])", spec["refreshInterval"])
        assert interval
        return int(interval[1]) * {"s": 1, "m": 60, "h": 3600}[interval[2]]

    # Worst normal timing: the second controller just missed the mint, then
    # allow a full 5m result-cache interval and leave another 10m for CI.
    assert seconds(SOURCE) + seconds(CI) + 300 + 600 < 3600
