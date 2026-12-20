"""Guard: runner memory limit 2Gi, pinned to pc-1 (frank#875, R18), capacity 1.

Capacity was 2 under R18; it is 1 since 2026-12-20, because two concurrent
Molecule jobs on the one DinD daemon timed out each other's container creation.
"""

from pathlib import Path

import yaml

RUNNER_DIR = Path(__file__).resolve().parents[2] / "apps/gitea-runner/manifests"


def _deployment():
    for d in yaml.safe_load_all((RUNNER_DIR / "deployment.yaml").read_text()):
        if d and d.get("kind") == "Deployment":
            return d
    raise AssertionError("no Deployment")


def test_runner_container_memory_limit_is_2gi():
    spec = _deployment()["spec"]["template"]["spec"]
    runner = next(c for c in spec["containers"] if c["name"] == "runner")
    assert runner["resources"]["limits"]["memory"] == "2Gi"


def test_runner_stays_on_pc1():
    spec = _deployment()["spec"]["template"]["spec"]
    assert spec["nodeSelector"] == {"kubernetes.io/hostname": "pc-1"}


def test_runner_runs_one_job_at_a_time():
    cfg = yaml.safe_load((RUNNER_DIR / "files/config.yaml").read_text())
    assert cfg["runner"]["capacity"] == 1
