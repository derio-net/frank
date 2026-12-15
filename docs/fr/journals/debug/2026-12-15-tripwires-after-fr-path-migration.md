<!-- fr:journal-schema=5 -->
# Journal: 2026-12-15-tripwires-after-fr-path-migration

<!-- fr:journal kind=repro scope=debug id=repro created=2026-12-15T04:49:44+00:00 -->
### repro · repro · Repo Tripwires fails on main since a358099b: 24 tests

CI run on a358099b (2026-12-14T21:11Z): 24 failed; 6372c5fe was green.

<!-- fr:journal kind=root-cause scope=debug id=moved created=2026-12-15T04:49:47+00:00 -->
### moved · root-cause · fr migrate artifacts moved docs/superpowers to docs/fr and rewrote almost no references

1123 renames, 16 changed lines. Tests resolve plans, specs and journals by the old path. Git hooks, plan hooks and plan-status.sh match only the old path, so they silently match nothing.

<!-- fr:journal kind=finding scope=debug id=fix created=2026-12-15T04:50:43+00:00 state=fixed -->
### fix · finding [fixed] · Repointed docs/superpowers to docs/fr in scripts, agents, .githooks

The 24 failing tests in scripts/tests are the failing test for this fix: all pass. apps/ left alone on purpose (comments and runbook strings; editing them can roll pods or rebuild the OVMS image).
