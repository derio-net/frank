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

<!-- fr:journal kind=finding scope=plan id=p1-r1 created=2026-12-01T06:37:32+00:00 phase=1 state=fixed review_scope=in -->
### p1-r1 · finding [fixed] (reviewer: in scope) · Revoke verification asked for no mirror error while the commit-graph error persists (phase 1)

gc moved pre-merge and made a `needs` of the revoke; verification now checks the fetch (main advances, no mirror_pull.go:319 error). ed72d612.

<!-- fr:journal kind=finding scope=plan id=p1-r2 created=2026-12-01T06:37:35+00:00 phase=1 state=fixed review_scope=in -->
### p1-r2 · finding [fixed] (reviewer: in scope) · No check that other mirrors don't use the PAT before revoking (phase 1)

drop-embedded-pat's apply and check now fail while any Gitea repo config embeds a credential (grep -l, file names only; live count today is 1, frank). ed72d612.

<!-- fr:journal kind=finding scope=plan id=p1-r3 created=2026-12-01T06:37:39+00:00 phase=1 state=fixed review_scope=in -->
### p1-r3 · finding [fixed] (reviewer: in scope) · drop-pat check held the token-bearing URL in a shell variable (phase 1)

Check pipes git config into grep -qxF inside the pod; the URL never enters a variable or argv. ed72d612.

<!-- fr:journal kind=finding scope=plan id=p1-r4 created=2026-12-01T06:37:43+00:00 phase=1 state=fixed review_scope=in -->
### p1-r4 · finding [fixed] (reviewer: in scope) · Finding the token by Last used is unreliable (phase 1)

Commands identify it by repo access, name and expiry, name the org Active tokens view, and say to revoke every candidate if ambiguous. ed72d612.

<!-- fr:journal kind=finding scope=plan id=p1-r5 created=2026-12-01T06:37:47+00:00 phase=1 state=fixed review_scope=in -->
### p1-r5 · finding [fixed] (reviewer: in scope) · Chart version hardcoded in the explicit sync (phase 1)

Read live from .spec.sources[0].targetRevision, after asserting sources[1].ref == values. ed72d612.

<!-- fr:journal kind=finding scope=plan id=p1-r6 created=2026-12-01T06:37:50+00:00 phase=1 state=fixed review_scope=in -->
### p1-r6 · finding [fixed] (reviewer: in scope) · Cron op restarted Gitea on every re-run (phase 1)

Apply exits 0 when app.ini already has the section enabled. ed72d612.

<!-- fr:journal kind=finding scope=plan id=p1-r7 created=2026-12-01T06:37:54+00:00 phase=1 state=fixed review_scope=in -->
### p1-r7 · finding [fixed] (reviewer: in scope) · gc can lose a lock race with a mirror sync (phase 1)

Apply retries 3x with 30s backoff; summary says data is safe. ed72d612.

<!-- fr:journal kind=finding scope=plan id=p1-r8 created=2026-12-01T06:37:58+00:00 phase=1 state=fixed review_scope=in -->
### p1-r8 · finding [fixed] (reviewer: in scope) · Cron check window not section-scoped (phase 1)

Section-scoped awk; live check rc 1, positive control rc 0, cross-section negative control rc 1. ed72d612.

<!-- fr:journal kind=finding scope=plan id=p1-r9 created=2026-12-01T06:38:02+00:00 phase=1 state=fixed review_scope=in -->
### p1-r9 · finding [fixed] (reviewer: in scope) · Orphan check exit came from rev-list only (phase 1)

set -o pipefail inside the sh -c; live check rc 128. ed72d612.

<!-- fr:journal kind=finding scope=plan id=p1-r10 created=2026-12-01T06:38:05+00:00 phase=1 state=refuted review_scope=in -->
### p1-r10 · finding [refuted] (reviewer: in scope) · DB sanitized-address claim unverified (phase 1)

Verified on 2026-12-01 through the Gitea API: original_url, clone_url and mirror fields hold no credential. original_url is write-once, so a recurring probe (and a Gitea token in the ops profile) would re-prove a constant.

<!-- fr:journal kind=finding scope=plan id=p1-r11 created=2026-12-01T06:38:09+00:00 phase=1 state=fixed review_scope=in -->
### p1-r11 · finding [fixed] (reviewer: in scope) · Orphan gc's need on the cron op not required (phase 1)

Dropped; gc is pre-merge and independent. ed72d612.

<!-- fr:journal kind=finding scope=plan id=p1-r12 created=2026-12-01T06:38:43+00:00 phase=1 state=open review_scope=out -->
### p1-r12 · finding [open] (reviewer: out of scope) · Copies outside the repo can only be neutralised by revoking (phase 1)

PVC snapshots and backups, agent transcripts and session-memory stores keep the token; revocation is the fix and should be prompt.

<!-- fr:journal kind=finding scope=plan id=p1-r13 created=2026-12-01T06:38:47+00:00 phase=1 state=open review_scope=out -->
### p1-r13 · finding [open] (reviewer: out of scope) · Delete the unused mirror instead of repairing it (phase 1)

Zero reads since 2026-10-01, undeclared; deleting removes the credential and the gc repair.

<!-- fr:journal kind=finding scope=plan id=p1-r12-resolved created=2026-12-01T06:39:09+00:00 phase=1 state=open resolves=p1-r12 out_of_scope=true -->
### p1-r12-resolved · finding [out-of-scope] · resolves p1-r12: Copies outside the repo can only be neutralised by revoking (phase 1)

Reflected in the revoke op (do it promptly; it names the unscrubbable copies). The general mechanism is super-fr#1865; local-store purge is a host-side script.

<!-- fr:journal kind=finding scope=plan id=p1-r13-resolved created=2026-12-01T06:39:20+00:00 phase=1 state=open resolves=p1-r13 out_of_scope=true -->
### p1-r13-resolved · finding [out-of-scope] · resolves p1-r13: Delete the unused mirror instead of repairing it (phase 1)

Already decided by the operator in the debug session of 2026-11-29 (repair plus gc, keep the mirror); recorded in debug journal 2026-11-29-gitea-frank-mirror-commit-graph.

<!-- fr:journal kind=finding scope=plan id=p1-r12-resolved-2 created=2026-12-01T06:54:46+00:00 phase=1 state=open resolves=p1-r12 tracked_by=https://github.com/derio-net/super-fr/issues/1865 -->
### p1-r12-resolved-2 · finding [deferred → https://github.com/derio-net/super-fr/issues/1865] · resolves p1-r12: Copies outside the repo can only be neutralised by revoking (phase 1)

The general mechanism (detect, contain, revoke, purge local copies) is super-fr#1865; here the revoke op carries it.

<!-- fr:journal kind=finding scope=plan id=p1-r13-resolved-2 created=2026-12-01T06:54:54+00:00 phase=1 state=open resolves=p1-r13 tracked_by=https://github.com/derio-net/frank/issues/1035 -->
### p1-r13-resolved-2 · finding [deferred → https://github.com/derio-net/frank/issues/1035] · resolves p1-r13: Delete the unused mirror instead of repairing it (phase 1)

Filed at deliver as https://github.com/derio-net/frank/issues/1035.
