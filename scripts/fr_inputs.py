"""Read Frank's tripwire inputs, never commands, from the product or pushed fr trees.

The tripwires run on Python 3.12. Run the v10 layout and acceptance readers once
in fr's own uv tool environment (Python >=3.14), without invoking the migrating CLI.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from functools import cache
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ('.fr/plan-config.yaml', '.fr/profiles.yaml', '.fr/ops.yaml', '.fr/ci.yaml')
ACCEPTANCE = 'docs/acceptance/features'
# The reader calls fr internals, not a public API, so the hook and CI must run
# the same release: keep this equal to the super-fr commit both workflows install.
FR_VERSION = '10.1.1'


def _git(*args: str) -> str:
    return subprocess.check_output(['git', '--no-replace-objects', '--literal-pathspecs', *args],
                                   cwd=ROOT, text=True, encoding='utf-8')


def _commit(ref: str) -> str:
    oid = _git('show-ref', '--verify', '--hash', ref).strip()
    if _git('cat-file', '-t', oid).strip() != 'commit':
        raise ValueError(f'{ref} does not name a commit')
    return oid


def _blob(commit: str, name: str) -> str:
    entry = _git('ls-tree', '-z', commit, '--', name)
    if not entry.startswith('100644 blob ') or not entry.endswith(f'\t{name}\0'):
        raise ValueError(f'expected regular file {commit}:{name}')
    return _git('cat-file', 'blob', entry.split('\t', 1)[0].split()[2])


def _placement() -> tuple[str, str] | None:
    # The switch may already be published while the removal PR is still open.
    # Decide once from committed product inputs, not from individual missing files.
    if _git('rev-parse', '--is-shallow-repository').strip() != 'false':
        raise ValueError('fr inputs require full history (fetch-depth: 0)')
    tracked = set(_git('ls-tree', '-r', '--name-only', 'HEAD', '--', *CONFIG).splitlines())
    # A branch dropping only the config must not silently switch its tests to
    # old metadata. Restoring both sets of files switches back to repo mode.
    has_matrix = bool(_git('ls-tree', '--name-only', 'HEAD', '--', ACCEPTANCE))
    if tracked or has_matrix:
        if tracked != set(CONFIG) or not has_matrix:
            raise ValueError('incomplete product configuration or acceptance matrix')
        return None
    return _commit('refs/remotes/origin/fr'), _commit('refs/remotes/origin/fr-config')


def _reader(config_only: bool) -> dict:
    if version('fr') != FR_VERSION:
        raise ValueError(f'Frank tripwires require fr {FR_VERSION}, found {version("fr")}')
    from fr.acceptance.fold import fold, fold_of_space, fold_texts
    from fr.artifacts.clean_layout import clean_over
    from fr.artifacts.paths import QUIET, SnapshotSource, register_source
    from fr.placement.merged import default_ref
    from fr.placement.quiet import parse_switch_text

    placement = _placement()
    result = {}
    if placement is None:
        # A local edit must affect the test. CI folds the exact tested commit,
        # including its own amendments, not whatever origin/main happens to hold.
        files = {p.relative_to(ROOT).as_posix(): p for p in (ROOT / ACCEPTANCE).glob('*.yaml')}
        tracked = set(_git('ls-tree', '-r', '--name-only', 'HEAD', '--', ACCEPTANCE).splitlines())
        if missing := tracked - files.keys():
            raise ValueError(f'missing acceptance fragments: {sorted(missing)}')
        if os.getenv('CI'):
            matrix = fold(ROOT, ref='HEAD', include_pending=False)
        else:
            matrix = fold_texts({name: p.read_text(encoding='utf-8') for name, p in files.items()})
    else:
        fr, config = placement
        if _git('ls-tree', '--name-only', config).splitlines() != ['.fr']:
            raise ValueError('origin/fr-config is not a configuration tree')
        if not parse_switch_text(_blob(config, '.fr/settings.yaml'), branch='fr-config'):
            raise ValueError('origin/fr-config does not select quiet placement')
        if default_ref(ROOT)[0] != 'refs/remotes/origin/main':
            raise ValueError('expected full refs/remotes/origin/main for the acceptance fold')
        if config_only:
            _blob(config, CONFIG[0])
            return result
        result['refs'] = placement
        # Give the layout a name space, not a checkout. The index, frozen
        # fragments and merge records all come from the same immutable commit.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            register_source(SnapshotSource(root, ROOT, fr, ''))
            layout = clean_over(root, QUIET, product=ROOT, pushed=(ROOT, fr))
            if problems := layout.problems():
                raise ValueError(f'invalid fr feature index: {problems}')
            if layout.linked_out():
                raise ValueError('linked feature directories are not tripwire inputs')
            result['paths'] = _historical_paths(layout)
            matrix = fold_of_space(ROOT, layout, forge=Offline())
        # A partial but well-formed fr tree can still fold successfully. Require
        # every row and amendment already present at removal, including retired
        # ids, without freezing the current statuses or excluding new features.
        parents = _git('log', '-1', '--first-parent', '--diff-filter=D', '--format=%P',
                       'HEAD', '--', CONFIG[0]).split()
        if not parents:
            raise ValueError('missing product history before quiet placement')
        original = fold(ROOT, ref=parents[0], include_pending=False)
        for row, revision in original.revisions.items():
            if matrix.revisions.get(row, -1) < revision:
                raise ValueError(f'quiet acceptance lost {row} at revision {revision}')
    if (matrix.matrix.org, matrix.matrix.repo) != ('derio-net', 'frank'):
        raise ValueError(f'wrong acceptance repository: {matrix.matrix.org}/{matrix.matrix.repo}')
    if matrix.dropped or matrix.contested or matrix.stale_pending or matrix.awaiting:
        raise ValueError(f'incomplete acceptance fold: {matrix.notices}')
    rows = [r.model_dump(mode='json', exclude_none=True) for r in matrix.matrix.rows]
    if not rows:
        raise ValueError('acceptance matrix has no rows')
    result['rows'] = rows
    result['revisions'] = matrix.revisions
    return result


class Offline:
    def merged_prs(self, branch):
        raise ValueError(f'cannot verify forge labels offline for {branch}')


def _historical_paths(layout) -> dict[str, str]:
    """Use v10's formerly lookup, including plans whose feature and plan ids differ."""
    paths = {}
    shared = ('2026-08-02--infer--igpu-embedding-rerank',
              '2026-08-03--obs--etcd-scrape-control-plane',
              '2026-09-11--infer--ovms-rerank-batch-guard',
              '2026-09-19--infer--ovms-pool-watchdog-activity-signal',
              '2026-10-31--life--update-security-lifecycle',
              '2026-11-16--infer--speech-service')
    for kind, names in {
        'plan': (*shared, '2026-08-03-hermes-retrieval-store-sidecar',
                 '2026-11-15--cicd--kid-laptops-mirror-pr-heads'),
        'spec': (*shared, '2026-08-03--orch--hermes-retrieval-store-sidecar'),
        'run': ('2026-09-11-fix-ovms-rerank-oom-guard',),
    }.items():
        for name in names:
            paths[f'{kind}/{name}'] = layout.rel(kind, name)
            if kind != 'run':
                journal = f'journal-{kind}s'
                paths[f'{journal}/{name}'] = layout.rel(journal, name)
    return paths


def _run(config_only=False) -> dict:
    tool = shutil.which('fr')
    if not tool:
        raise RuntimeError(f'install fr {FR_VERSION} with uv tool install to read Frank tripwire inputs')
    python = Path(tool).resolve().with_name('python')
    output = subprocess.check_output(
        [str(python), '-I', str(Path(__file__).resolve()), '--config' if config_only else '--inputs'],
        cwd=ROOT, env={**os.environ, 'FR_NON_INTERACTIVE': '1', 'GIT_ALLOW_PROTOCOL': '',
                       'GIT_NO_REPLACE_OBJECTS': '1', 'GIT_NO_LAZY_FETCH': '1'}, text=True,
    )
    return json.loads(output)


@cache
def inputs() -> dict:
    return _run()


def config_text(name: str) -> str:
    path = f'.fr/{name}'
    refs = inputs().get('refs')
    return _blob(refs[1], path) if refs else (ROOT / path).read_text(encoding='utf-8')


def _repo_path(kind: str, slug: str) -> Path:
    rel = {'spec': f'specs/{slug}-design.md', 'plan': f'plans/{slug}',
           'journal-plans': f'journals/plans/{slug}.md', 'journal-specs': f'journals/specs/{slug}.md',
           'run': f'runs/{slug}.yaml'}[kind]
    candidates = [ROOT / 'docs/fr' / prefix / rel for prefix in ('', 'implemented')]
    if kind == 'plan':
        candidates.append(ROOT / 'docs/fr/archived-plans' / slug)
    matches = [p for p in candidates if p.exists()]
    if len(matches) != 1:
        raise ValueError(f'expected exactly one {rel}, found {matches}')
    return matches[0]


@cache
def text(kind: str, slug: str, file: str = '') -> str:
    data = inputs()
    if kind == 'acceptance':
        if 'refs' not in data:
            return (ROOT / ACCEPTANCE / f'{slug}.yaml').read_text(encoding='utf-8')
        spec = Path(data['paths'][f'spec/{slug}'])
        return _blob(data['refs'][0], spec.with_name('acceptance.yaml').as_posix())
    if 'refs' not in data:
        path = _repo_path(kind, slug)
        return (path / file).read_text(encoding='utf-8')
    path = data['paths'][f'{kind}/{slug}']
    return _blob(data['refs'][0], f'{path}/{file}' if file else path)


@cache
def plan_files(slug: str) -> list[str]:
    data = inputs()
    if 'refs' not in data:
        root = _repo_path('plan', slug)
        return sorted(p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file())
    path = data['paths'][f'plan/{slug}']
    return _git('ls-tree', '-rz', '--name-only', f"{data['refs'][0]}:{path}").rstrip('\0').split('\0')


def metadata_docs_containing(needle: str):
    """Continue tracking moved Markdown/YAML without checking out either orphan."""
    for commit in inputs().get('refs', ()):
        found = subprocess.run(
            ['git', '--no-replace-objects', 'grep', '--no-textconv', '-Flz', '-e', needle,
             commit, '--', '*.md', '*.yaml', '*.yml'], cwd=ROOT, stdout=subprocess.PIPE, text=True,
        )
        if found.returncode == 1:  # no matching documents
            continue
        found.check_returncode()
        for match in found.stdout.rstrip('\0').split('\0'):
            name = match.removeprefix(f'{commit}:')
            yield name, _blob(commit, name)


if __name__ == '__main__':
    if sys.argv[1:] in (['--inputs'], ['--config']):
        print(json.dumps(_reader(sys.argv[1] == '--config')))
    elif _placement() is None:
        if not (ROOT / CONFIG[0]).is_file():
            raise SystemExit(f'missing required file: {CONFIG[0]}')
    else:
        _run(config_only=True)
