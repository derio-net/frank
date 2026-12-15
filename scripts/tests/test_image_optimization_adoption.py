"""Frank adopts blog-craft #14's WebP image pipeline (fixtures @ blog-craft 362e2be9).

Pure-python invariants (config + drop-divergence) always run; the build check
needs Hugo Extended (WebP encode) and is skipped otherwise.

See docs/fr/implemented/specs/2026-07-04--repo--frank-image-optimization-adoption-design.md
"""
import glob
import os
import re
import shutil
import subprocess

import pytest
import yaml

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BLOG = os.path.join(REPO, "blog")
FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "blog-craft-362e2be")


def test_config_opts_into_optimization():
    with open(os.path.join(REPO, ".blog-craft.yaml")) as f:
        cfg = yaml.safe_load(f)
    opt = (cfg.get("image") or {}).get("optimize") or {}
    assert opt.get("enabled") is True, "image.optimize.enabled must be true"
    assert opt.get("format") == "webp"
    # a recorded pin is what update.py needs for a real 3-way base; the exact
    # release moves (was the #14 SHA, then v0.9.0, now v0.10.0+) — don't freeze it
    assert cfg.get("blog_craft_version"), "blog_craft_version pin must be recorded"


def test_mechanism_templates_match_blog_craft():
    """Both mechanism templates track blog-craft@362e2be9 byte-for-byte.

    opt-image.html used to carry ONE deliberate fix ahead of blog-craft@5dc31f8
    (the srcset top candidate was clamped against the cap instead of the
    primary's real width, so banners narrower than the cap rendered upscaled
    from 960w). The pinned commit ships that fix upstream — `$topW :=
    $primary.Width` — and adds `sizes`/`fetchpriority`, so frank re-synced and
    the recorded divergence is gone. Any difference now is unrecorded drift.
    """
    for name, dest in (
        ("render-image.html", "_markup/render-image.html"),
        ("opt-image.html", "partials/opt-image.html"),
    ):
        live = open(os.path.join(BLOG, "layouts", dest), "rb").read()
        ref = open(os.path.join(FIX, name), "rb").read()
        assert live == ref, f"blog/layouts/{dest} diverges from blog-craft@362e2be9"


def test_opt_image_keeps_the_srcset_top_candidate_fix():
    """A fixture refresh must never reintroduce the pre-362e2be9 srcset clamp.

    The HTML spec drops `src` from the candidate list once a srcset uses `w`
    descriptors, so if the top candidate is clamped to the cap rather than the
    primary's width the full-resolution file becomes unreachable — measured at
    2.0x upscaling on a 1512px Retina viewport. Guard both copies: the fixture
    is what the equality test above trusts.
    """
    for path in (
        os.path.join(BLOG, "layouts", "partials", "opt-image.html"),
        os.path.join(FIX, "opt-image.html"),
    ):
        src = open(path).read()
        assert "(slice 480 960 $maxW)" not in src, (
            f"{path} regressed to the upstream srcset clamp — banners will "
            "silently render upscaled from 960w again"
        )
        assert "$topW := $primary.Width" in src, (
            f"{path}: the srcset's top candidate must be the primary's real width"
        )


def test_banners_relocated_to_assets():
    assets = sorted(os.path.basename(p) for p in glob.glob(os.path.join(BLOG, "assets", "images", "banner-*.png")))
    assert assets, "no banners under blog/assets/images/ (Hugo can't process static/)"
    stale = glob.glob(os.path.join(BLOG, "static", "images", "banner-*.png"))
    assert not stale, f"banners still in static/images (unprocessable): {stale}"


_hugo = shutil.which("hugo")
_extended = _hugo and "+extended" in subprocess.run([_hugo, "version"], capture_output=True, text=True).stdout
_BUILD = {}


def _build():
    if "dest" not in _BUILD:
        dest = subprocess.run(["mktemp", "-d"], capture_output=True, text=True).stdout.strip()
        r = subprocess.run(["hugo", "--minify", "--destination", dest, "--logLevel", "error"],
                           cwd=BLOG, capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        _BUILD["dest"] = dest
    return _BUILD["dest"]


@pytest.mark.skipif(not _extended, reason="Hugo Extended required for WebP encode")
def test_build_emits_webp():
    dest = _build()
    # a post with a cover + inline image
    hits = glob.glob(os.path.join(dest, "**", "building", "01-introduction", "index.html"), recursive=True)
    assert hits, "intro post not built"
    html = open(hits[0]).read()
    # quote-agnostic: production build is --minify (strips attribute quotes)
    assert re.search(r'src=["\']?[^"\'>\s]+\.webp', html), "no webp <img> on the intro post"
    assert "srcset=" in html and ".webp" in html
    # banners become webp too (banner rendered on section/home pages)
    assert glob.glob(os.path.join(dest, "**", "*.webp"), recursive=True), "no webp derivatives generated"
