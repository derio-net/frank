<!-- fr:journal-schema=4 -->
# Journal: 2026-12-01--cicd--gitea-mirror-gc-and-pat-removal

<!-- fr:journal kind=discovery scope=plan id=41bce9749fcf created=2026-12-01T06:30:11+00:00 phase=1 -->
### 41bce9749fcf · discovery · no-refactor-because P1.T1 (phase 1)

Declarative config, a guard test, and docs: one new values key and one new test file, with no existing code to restructure. The debug run 2026-11-29-fix-gitea-frank-mirror-commit-graph already reviewed it (review-1, d-r1..d-r4).

<!-- fr:journal kind=discovery scope=plan id=371f5ded0ce7 created=2026-12-01T06:30:15+00:00 phase=1 -->
### 371f5ded0ce7 · discovery · no-refactor-because P1.T2 (phase 1)

Declarative config, a guard test, and docs: one new values key and one new test file, with no existing code to restructure. The debug run 2026-11-29-fix-gitea-frank-mirror-commit-graph already reviewed it (review-1, d-r1..d-r4).

<!-- fr:journal kind=review scope=plan id=p1-review created=2026-12-01T06:37:28+00:00 phase=1 -->
### p1-review · review · code-reviewer on ops.yaml: order, quoting, set-url semantics and multi-source sync verified; 3 medium + 8 low in-scope, 2 out (phase 1)

Independent read-only review (worktree-isolated) of ops.yaml at 25947f7a: no token shape anywhere on the branch; pre-revoke URL drop order right; set-url effective in Gitea 1.25 (runSync uses git remote update); jsonpath/JSON-patch/BusyBox quoting correct; orphan check non-vacuous.
