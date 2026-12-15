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

<!-- fr:journal kind=discovery scope=debug id=first-pass created=2026-12-15T05:11:46+00:00 -->
### first-pass · discovery · First review pass on the path repointing: six gaps fixed, two left out of scope

Fixed in 838b1a3e: live plan spec refs and globs, three dead blog links, the README tree, runbooks, patches and clusters docs, pointers to archived files. Out of scope: apps/ comments and Grafana runbook annotations keep old paths (editing them rolls pods); plan-status.sh and hooks use archived-plans/ while fr archives to implemented/plans.

<!-- fr:journal kind=review scope=debug id=review-1 created=2026-12-15T05:11:46+00:00 -->
### review-1 · review · Two review passes over the path repointing

First pass d-r1..d-r8, verification pass d-r9..d-r14.

<!-- fr:journal kind=finding scope=debug id=d-r9 created=2026-12-15T05:11:46+00:00 state=open review_scope=in -->
### d-r9 · finding [open] (reviewer: in scope) · ci_gate_coverage.py repointed but its shipped copy was not, breaking the byte-equality test

<!-- fr:journal kind=finding scope=debug id=d-r10 created=2026-12-15T05:11:46+00:00 state=open review_scope=in -->
### d-r10 · finding [open] (reviewer: in scope) · runs-fr URL rewritten to a tree that repo does not have

<!-- fr:journal kind=finding scope=debug id=d-r11 created=2026-12-15T05:11:46+00:00 state=open review_scope=in -->
### d-r11 · finding [open] (reviewer: in scope) · kid-laptops spec path rewritten though that repo has not migrated

<!-- fr:journal kind=finding scope=debug id=d-r12 created=2026-12-15T05:11:46+00:00 state=open review_scope=in -->
### d-r12 · finding [open] (reviewer: in scope) · operating/23 plan link still 404s

<!-- fr:journal kind=finding scope=debug id=d-r13 created=2026-12-15T05:11:46+00:00 state=open review_scope=in -->
### d-r13 · finding [open] (reviewer: in scope) · RESUMING names an archived plan under docs/fr/plans

<!-- fr:journal kind=finding scope=debug id=d-r14 created=2026-12-15T05:11:46+00:00 state=open review_scope=out -->
### d-r14 · finding [open] (reviewer: out of scope) · patches/phase08-obs sync-runbook sentence reads as contradictory

<!-- fr:journal kind=finding scope=debug id=d-r9-resolved created=2026-12-15T05:11:46+00:00 state=fixed resolves=d-r9 -->
### d-r9-resolved · finding [fixed] · resolves d-r9: ci_gate_coverage.py repointed but its shipped copy was not, breaking the byte-equality test

Reverted the script line; test_ci_budget_manifests passes.

<!-- fr:journal kind=finding scope=debug id=d-r10-resolved created=2026-12-15T05:11:46+00:00 state=fixed resolves=d-r10 -->
### d-r10-resolved · finding [fixed] · resolves d-r10: runs-fr URL rewritten to a tree that repo does not have

Points at docs/superpowers/implemented/plans/ in runs-fr.

<!-- fr:journal kind=finding scope=debug id=d-r11-resolved created=2026-12-15T05:11:46+00:00 state=fixed resolves=d-r11 -->
### d-r11-resolved · finding [fixed] · resolves d-r11: kid-laptops spec path rewritten though that repo has not migrated

Reverted.

<!-- fr:journal kind=finding scope=debug id=d-r12-resolved created=2026-12-15T05:11:46+00:00 state=fixed resolves=d-r12 -->
### d-r12-resolved · finding [fixed] · resolves d-r12: operating/23 plan link still 404s

Points at the implemented plan folder.

<!-- fr:journal kind=finding scope=debug id=d-r13-resolved created=2026-12-15T05:11:46+00:00 state=fixed resolves=d-r13 -->
### d-r13-resolved · finding [fixed] · resolves d-r13: RESUMING names an archived plan under docs/fr/plans

Points at implemented/.

<!-- fr:journal kind=finding scope=debug id=d-r14-resolved created=2026-12-15T05:11:46+00:00 state=open resolves=d-r14 out_of_scope=true -->
### d-r14-resolved · finding [out-of-scope] · resolves d-r14: patches/phase08-obs sync-runbook sentence reads as contradictory

A record of an apply as executed.

<!-- fr:journal kind=finding scope=debug id=d-r14-resolved-2 created=2026-12-15T05:11:59+00:00 state=open resolves=d-r14 tracked_by=https://github.com/derio-net/frank/issues/1043 -->
### d-r14-resolved-2 · finding [deferred → https://github.com/derio-net/frank/issues/1043] · resolves d-r14: patches/phase08-obs sync-runbook sentence reads as contradictory

Filed at deliver as https://github.com/derio-net/frank/issues/1043.
