from pathlib import Path

import yaml

from scripts.fr_inputs import text

ROOT = Path(__file__).resolve().parents[2]


def test_spec_and_life_layer_exist():
    assert "## Requirements" in text("spec", "2026-10-31--life--update-security-lifecycle")
    layers = yaml.safe_load((ROOT / "docs/layers.yaml").read_text())["layers"]
    assert any(layer["code"] == "life" for layer in layers)
