"""Smoke guard for the speech-service spec, plan and acceptance fragment."""

import yaml

from scripts.fr_inputs import text

SLUG = "2026-11-16--infer--speech-service"


def test_speech_spec_plan_and_acceptance_exist():
    assert text("spec", SLUG)
    assert text("plan", SLUG, "_meta.yaml")
    assert text("plan", SLUG, "ops.yaml")
    assert yaml.safe_load(text("acceptance", SLUG))["feature"] == SLUG
