<!-- fr:journal-schema=4 -->
# Journal: 2026-11-29-gitea-frank-mirror-commit-graph

<!-- fr:journal kind=repro scope=debug id=cdc3e68cfc73 created=2026-11-29T10:41:13+00:00 -->
### cdc3e68cfc73 · repro · Gitea pull-mirror tekton-bot/frank fails commit-graph write on every sync since 2026-11-12

Gitea logs `SyncMirrors [repo: tekton-bot/frank]: unable to write commit-graph ... exit status 128` plus `Could not read c812247d…` / `fatal: unable to parse commit c812247d…` on every sync (~80/day) since 2026-11-12T23:40Z (VictoriaLogs daily counts). Only this repo is affected. Error is `mirror_pull.go:330` (post-fetch commit-graph write), NOT :319 (the fetch). Repro read-only inside the gitea pod: `git -C /data/git/gitea-repositories/tekton-bot/frank.git log -1 b6a4d44e` → `error: Could not read c812247d…`. Mirror refs are current (refs/heads/main = 3a860c4 = GitHub main), so the fetch succeeds.

<!-- fr:journal kind=ruled-out scope=debug id=a3525ef504e2 created=2026-11-29T10:41:16+00:00 -->
### a3525ef504e2 · ruled-out · Not a broken ref and not a corrupt commit-graph layer

All 804 refs pass `git rev-list --quiet`; `git commit-graph verify` is clean; no `.keep` files. `c812247d` (2026-09-13 docs commit) is absent from the object store and was never on main. No ref reaches it.

<!-- fr:journal kind=hypothesis scope=debug id=8e051ab2b80f created=2026-11-29T10:41:18+00:00 -->
### 8e051ab2b80f · hypothesis · A dangling packed commit whose parent was pruned breaks the pack-scan commit-graph write

`b6a4d44e` (parent `c812247d`) lives in pack-85743fd (fetched 2026-09-13 20:45) and is unreachable from every ref. Gitea's post-sync `git commit-graph write` (no --reachable) reads every commit in every pack, including dangling ones, and dies parsing the missing parent. `objects/info/packs` and the base graph layer were rewritten 2026-11-12 23:20Z, 20 min before the first failure: a maintenance pass pruned the loose, unreachable `c812247d` (older than gc's 2-week expiry) but left its packed child, because no full repack (-a -d) ran (48 packs < autoPackLimit 50, 1821 loose < gc.auto 6700).

<!-- fr:journal kind=root-cause scope=debug id=78c5d1301197 created=2026-11-29T10:42:21+00:00 -->
### 78c5d1301197 · root-cause · Dangling packed commit b6a4d44e lost its parent to a partial prune, and Gitea never runs a full gc to drop it

Gitea's post-sync `git commit-graph write` scans every commit in every pack. Dangling `b6a4d44e` (pack-85743fd, 2026-09-13) has parent `c812247d`, which an incremental maintenance pass on 2026-11-12 ~23:20Z pruned as an expired loose unreachable object; the packed child survived. So the write fails (exit 128) on every sync. It never self-heals, because only a full repack drops unreachable packed objects, and Gitea 1.25's `cron.git_gc_repos` is disabled by default (our app.ini has no [cron.*] section; no gc task has ever logged). Proven on a copy of the live repo in the gitea pod: `commit-graph write` rc=128 with the identical error → `git repack -a -d` → rc=0, `commit-graph verify` ok, main unchanged at 3a860c4, all refs intact. Impact is log noise only: the fetch succeeds and refs stay current. The mirror itself has had zero reads since 2026-10-01, is not declared anywhere in the repo, and stores a plaintext GitHub PAT in its remote URL.

<!-- fr:journal kind=finding scope=debug id=b307cf5e003d created=2026-11-29T10:51:00+00:00 state=fixed -->
### b307cf5e003d · finding [fixed] · Declare cron.git_gc_repos (plain git gc, 72h); one-off gc + pod roll as a manual op

Failing test first: scripts/tests/test_gitea_git_gc_cron.py failed (section absent), then passed after apps/gitea/values.yaml declared `cron.git_gc_repos` (ENABLED, @every 72h, 60m, empty ARGS). helm template (gitea chart 12.5.0) renders ENABLED=true/SCHEDULE/TIMEOUT into gitea-inline-config. Plain `git gc` proven on a copy of the live repo: commit-graph write rc=128 → rc=0, main unchanged. The pod must be rolled for the config to load, and the repo gc'd once: manual op `cicd-gitea-git-gc-cron-and-frank-mirror-repair` (pending).

<!-- fr:journal kind=review scope=debug id=review-1 created=2026-11-29T10:56:04+00:00 -->
### review-1 · review · code-reviewer: fix correct and safe to merge; 3 low in-scope findings, 1 out-of-scope

Independent reviewer (code-reviewer, worktree-isolated, read-only) verified against Gitea v1.25.4 source and a live read-only pod survey:
chart key `cron.git_gc_repos` renders into [cron.git_gc_repos] via env-to-ini; ENABLED/SCHEDULE/TIMEOUT valid (TIMEOUT is per-repo, default 60s);
root cause confirmed in source (WriteCommitGraph runs `commit-graph write` without --reachable, called at mirror_pull.go:329);
72h plain gc safe (git 2.49.1 cruft packs, no --prune=now, serial per-repo, 24 repos ~990MB, 8.4GB free); manual-op commands, container user, paths and order correct.

<!-- fr:journal kind=finding scope=debug id=d-r1 created=2026-11-29T10:56:04+00:00 state=open review_scope=in -->
### d-r1 · finding [open] (reviewer: in scope) · Migration repoint leaves four always-loaded docs naming the removed docs/superpowers/plan-config.yaml

AGENTS.md:90, agents/rules/repo-principles.md:22, repo-workflows.md:6, plan-post-deploy-checklist.md:2.

<!-- fr:journal kind=finding scope=debug id=d-r2 created=2026-11-29T10:56:04+00:00 state=open review_scope=in -->
### d-r2 · finding [open] (reviewer: in scope) · Manual op gives no next step when gitea-inline-config lacks the new key

ArgoCD can stay Synced at a pre-merge revision; the op should check the synced revision and give the explicit sync operation.

<!-- fr:journal kind=finding scope=debug id=d-r3 created=2026-11-29T10:56:04+00:00 state=open review_scope=in -->
### d-r3 · finding [open] (reviewer: in scope) · @every 72h interval resets on every Gitea restart

RUN_AT_START is false, so a pod restarted more often than every 72h never runs gc.

<!-- fr:journal kind=finding scope=debug id=d-r4 created=2026-11-29T10:56:04+00:00 state=open review_scope=out -->
### d-r4 · finding [open] (reviewer: out of scope) · fr artifact migration bundled into a bug-fix branch; its message overstates the plan-config change

Operator prefers migrations as their own chore PR; .fr/plan-config.yaml is byte-identical to the old file despite "schema 1 -> 2".

<!-- fr:journal kind=finding scope=debug id=d-r1-resolved created=2026-11-29T10:56:04+00:00 state=fixed resolves=d-r1 -->
### d-r1-resolved · finding [fixed] · resolves d-r1: Migration repoint leaves four always-loaded docs naming the removed docs/superpowers/plan-config.yaml

826db9b6 repoints all four lines at .fr/plan-config.yaml; git grep finds no other non-archive reference.

<!-- fr:journal kind=finding scope=debug id=d-r2-resolved created=2026-11-29T10:56:04+00:00 state=fixed resolves=d-r2 -->
### d-r2-resolved · finding [fixed] · resolves d-r2: Manual op gives no next step when gitea-inline-config lacks the new key

826db9b6 adds a check of .status.operationState.operation.sync.revisions against the merge SHA and the explicit multi-source sync operation (revisions in .spec.sources order: chart 12.5.0, then values ref) before the Secret check.

<!-- fr:journal kind=finding scope=debug id=d-r3-resolved created=2026-11-29T10:56:04+00:00 state=fixed resolves=d-r3 -->
### d-r3-resolved · finding [fixed] · resolves d-r3: @every 72h interval resets on every Gitea restart

826db9b6 documents the reset in the values comment and the tekton.md gotcha, with the manual run path. A fixed cron expression was not adopted: Gitea's accepted SCHEDULE syntax beyond @every/descriptors was not verified, and the live pod's 48d uptime makes the risk low.

<!-- fr:journal kind=finding scope=debug id=d-r4-resolved created=2026-11-29T10:56:04+00:00 state=open resolves=d-r4 out_of_scope=true -->
### d-r4-resolved · finding [out-of-scope] · resolves d-r4: fr artifact migration bundled into a bug-fix branch; its message overstates the plan-config change

Forced by fr, not by this fix: fr 9.1 refuses every command until the artifacts are migrated, and migrated them at `fr run start` on this branch. The follow-up repoint (d53ab2c0) is the minimum needed for the pre-commit hook to accept any commit here. The commit-message wording is fr's own output.

<!-- fr:journal kind=finding scope=debug id=d-r4-resolved-2 created=2026-11-29T10:56:23+00:00 state=open resolves=d-r4 tracked_by=https://github.com/derio-net/frank/issues/1033 -->
### d-r4-resolved-2 · finding [deferred → https://github.com/derio-net/frank/issues/1033] · resolves d-r4: fr artifact migration bundled into a bug-fix branch; its message overstates the plan-config change

Filed at deliver as https://github.com/derio-net/frank/issues/1033.
