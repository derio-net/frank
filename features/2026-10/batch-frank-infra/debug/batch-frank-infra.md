<!-- fr:journal-schema=6 -->
# Journal: 2026-10-11-batch-frank-infra

<!-- fr:journal kind=repro scope=debug id=e0be643d4d4c created=2026-10-11T21:38:00+00:00 -->
### e0be643d4d4c · repro · All three members still present on origin/main c6ab533b

- #821: apps/ovms-retrieval/manifests/pool-watchdog.yaml still CRITICAL_PERCENT=53 against memory.current (no file-LRU subtraction).
- #774: clusters/hop/apps/headscale/manifests/configmap.yaml autoApprovers.routes lists only 192.168.10/50/55; exitNode only tag:subnet-router.
- #827: #823 (cb112fa9) is merged in git; per the issue the live Deployment carries a stale 2026-05-17 kubectl-apply managedFields entry that blocks the sync. Live cluster state, not re-checked yet.

<!-- fr:journal kind=hypothesis scope=debug id=92fbda2702a7 created=2026-10-11T21:38:06+00:00 -->
### 92fbda2702a7 · hypothesis · Batch premise (one shared root cause) does not hold: three independent causes

#827 = SSA field-ownership residue from a hand apply (live metadata, fix is a managedFields deletion plus a gotcha). #821 = the watchdog numerator counts reclaimable page cache (manifest/script change). #774 = an incomplete Headscale autoApprovers policy on Hop (ConfigMap change, coordinated with ice#3). No shared mechanism, no shared file, and two of them are on different clusters. Per the batch rule, stop and ask before fixing any.

<!-- fr:journal kind=finding scope=debug id=310e848709a9 created=2026-10-11T21:39:14+00:00 state=open -->
### 310e848709a9 · finding [open] · Operator decision: one PR, three independent fixes

Operator chose to keep one draft PR on fix/batch-frank-infra with a separate commit and failing test per member. #827's live managedFields deletion stays an operator manual-op; the PR carries the gotcha and a guard.

<!-- fr:journal kind=root-cause scope=debug id=673a390a5229 created=2026-10-11T21:44:15+00:00 -->
### 673a390a5229 · root-cause · #821: Rule 1 counted reclaimable file-LRU page cache in memory.current

memory.current includes active_file+inactive_file, which grow with pod uptime (1.40 GiB at 12 days) and are reclaimed before OOM. The 53% line was calibrated on a fresh pod (LRUs=0), so the trigger drifted tighter: 7.74 GiB incident peak + 12-day cache = 9.58 GiB > 8.48 GiB line.

<!-- fr:journal kind=finding scope=debug id=962fb3db1696 created=2026-10-11T21:44:25+00:00 state=fixed -->
### 962fb3db1696 · finding [fixed] · #821 fixed: Rule 1 numerator = memory.current - active_file - inactive_file

Commit 79fa4015. Failing-first tests: test_the_exec_reads_both_file_lrus_from_memory_stat, test_rule_one_does_not_count_reclaimable_page_cache (incident peak on a 12-day pod: restarted before, busy/no restart after), test_rule_one_still_fires_when_the_unreclaimable_part_is_critical, test_the_restart_line_reports_the_figure_rule_one_compared. CRITICAL_PERCENT stays 53. Targeted run: test_ovms_pool_watchdog + test_ovms_retrieval_manifests, 73 passed.

<!-- fr:journal kind=finding scope=debug id=e62bf9ab92c9 created=2026-10-12T06:01:46+00:00 state=fixed -->
### e62bf9ab92c9 · finding [fixed] · Watchdog evaluated container-supplied cgroup figures in bash arithmetic

Raised by the background commit security review of 79fa4015. Bash $(( )) evaluates variable contents, and the shmem/current/max/file-LRU figures come from a shell inside the ovms container. Pre-existing for limit/current; widened by the new numerator. Fixed by an is_uint gate that reports unreadable-cgroup. Failing-first: test_a_non_numeric_cgroup_field_is_never_evaluated (5 params, all failed before the fix). Targeted run: 78 passed.

<!-- fr:journal kind=finding scope=debug id=65803854394e created=2026-10-12T06:01:50+00:00 state=open -->
### 65803854394e · finding [open] · #774 moved out of this batch to the pending Headscale policy revision (ice#3)

#774 adds autoApprovers entries, and a pending policy revision (ice#3) changes the same autoApprovers block in the opposite direction. Operator decided: no Headscale change in this PR; #774 is decided together with ice#3. Removed from the PR's Closes list.

<!-- fr:journal kind=root-cause scope=debug id=ea3d9a09b9e4 created=2026-10-12T06:05:50+00:00 -->
### ea3d9a09b9e4 · root-cause · #827: a 2026-05-17 kubectl Apply manager co-owns the dropped containers

Live (read-only, 2026-10-11): paperclip app OutOfSync, operationState Failed at 4fd62d8 with 'containers[1].image / initContainers[0].image: Required value'. managedFields[0] = kubectl Apply 2026-05-17T13:04:15Z, owning the paperclip-shell and hermes-init list items but not their image fields. SSA keeps an item while any manager owns it, so ArgoCD's apply released only the image fields.

<!-- fr:journal kind=finding scope=debug id=2b7e186d5b30 created=2026-10-12T06:05:54+00:00 state=fixed -->
### 2b7e186d5b30 · finding [fixed] · #827: detector, guarded patch, manual-op and gotcha

Commit 047c2ff5. scripts/stale_field_managers.py plus test_stale_field_managers.py (7 tests, all failed first) against a live metadata-only fixture. Manual-op orch-paperclip-drop-stale-field-manager comes before the wipe, in the plan prose and the runbook, asserted equal. Live patch NOT run: operator step.

<!-- fr:journal kind=finding scope=debug id=c8ff3b4865ed created=2026-10-12T06:06:30+00:00 state=open -->
### c8ff3b4865ed · finding [open] · Latent: 41 bootstrap helm Apply managers on argocd/cilium/longhorn objects, filed as #843

Same mechanism as #827, not a second root cause: latent, nothing is failing. Out of scope for this PR (live changes to core infrastructure); filed as frank#843.

<!-- fr:journal kind=review scope=debug id=675d7e44d363 created=2026-10-12T06:09:12+00:00 -->
### 675d7e44d363 · review · Milestone review: inline (reviewer subagent could not get a worktree)

Two code-reviewer dispatches with isolation: worktree both failed in fr-worktree-create.sh (index.lock 'File exists' on a fresh agent-* worktree, then checkout could not create files), so the review ran inline. Findings: (1) FIXED — the #827 detector only saw Apply managers; a client-side kubectl apply (Update by kubectl-client-side-apply) co-owning list items blocks deletions the same way. Widened to overlapping Update managers; tests failed first; fleet result unchanged (0 such entries live, method validated on paperclip = 44 overlapping items). (2) FIXED earlier — background security review: cgroup figures evaluated in bash arithmetic (is_uint gate). (3) OUT OF SCOPE, nit — pool-watchdog idle_for=$(( now - last )) evaluates a Deployment annotation; whoever can write it can already change the Deployment's image. (4) Checked, no change: exec line order matches sed 1-5 / tail +6; JSON patch tests precede each remove, highest index first, so earlier removes never shift later paths; CRITICAL_PERCENT 53 matches the 0.43 GiB offset measured with file LRUs at 0. (5) Corrected — the latent helm count is 41, not 42 (the scan's 42 include paperclip).
