<!-- fr:journal-schema=6 -->
# Journal: 2026-12-14-l25-kid-laptops-status-quota

<!-- fr:journal kind=repro scope=debug id=repro created=2026-12-14T21:18:22+00:00 -->
### repro · repro · layer-25-delivery-overdue kind=status fires for derio-homelab/kid-laptops

ci-delivery-check logs `derio-homelab/kid-laptops status delivery mismatch` on every run (2026-12-14 ~19:50Z onward). Head ada3141 has not moved since 2026-11-03. Gitea latest `laptop-silence / silence (push)` = success 20:08:03Z; GitHub latest = pending 18:08:02Z.

<!-- fr:journal kind=ruled-out scope=debug id=bridge-missed created=2026-12-14T21:18:30+00:00 -->
### bridge-missed · ruled-out · Not a lost webhook, a filtered trigger, or the pending-order guard

A stoa-status-bridge PipelineRun exists and is Succeeded for every event, including all four GitHub is missing.

<!-- fr:journal kind=ruled-out scope=debug id=other-contexts created=2026-12-14T21:18:38+00:00 -->
### other-contexts · ruled-out · Not the other contexts on the head, and not the 2026-11-29 vanished-statuses shape

molecule and acceptance-report agree between Gitea and GitHub. Nothing disappeared from GitHub: the history only stops growing.

<!-- fr:journal kind=root-cause scope=debug id=quota created=2026-12-14T21:18:46+00:00 -->
### quota · root-cause · GitHub's per-(sha, context) status cap is spent, and the checker does not know it can be

Bridge logs (7fv5s, mb6ch): HTTP 422 `This SHA and context has reached the maximum number of statuses`. GitHub holds exactly 900 laptop-silence statuses on ada3141 (scheduled every 2h on an idle head). The bridge tolerates that 422 and exits 0 (#789, deliberate: no retry can succeed); ci-delivery-check, added later, still expects the delivery, so it reports a mismatch nothing can clear. It drops to 0 for ~10m after each new Gitea run, then fires again.

<!-- fr:journal kind=finding scope=debug id=fix created=2026-12-14T21:21:55+00:00 state=fixed -->
### fix · finding [fixed] · ci-delivery-check skips a context whose GitHub status quota is spent

Source change: `API.quota_spent` + `STATUS_QUOTA = 900` in apps/tekton/manifests/ci-delivery-check.yaml, read only after a mismatch. Pinned by test_a_context_github_refuses_forever_is_not_overdue (failed first). Live read-only run: before `status: 1`, after `status: 0`.

<!-- fr:journal kind=review scope=debug id=review-1 created=2026-12-14T21:24:33+00:00 -->
### review-1 · review · Independent review of the quota fix

Verdict: correct and safe to merge, no Critical or Important findings. Raised d-r1, d-r2, d-r3 (in) and d-r4 (out).

<!-- fr:journal kind=finding scope=debug id=d-r1 created=2026-12-14T21:24:33+00:00 state=open review_scope=in -->
### d-r1 · finding [open] (reviewer: in scope) · Skip log line omits the sha

The only trace of which commit is muted.

<!-- fr:journal kind=finding scope=debug id=d-r2 created=2026-12-14T21:24:33+00:00 state=open review_scope=in -->
### d-r2 · finding [open] (reviewer: in scope) · Runbook omits that a stale success can mask a Gitea failure, and 900 observed vs 1000 documented

Docs understate what is hidden.

<!-- fr:journal kind=finding scope=debug id=d-r3 created=2026-12-14T21:24:33+00:00 state=open review_scope=in -->
### d-r3 · finding [open] (reviewer: in scope) · No test that a failed history read yields read-error rather than suppression

A later tolerant except could mute real faults.

<!-- fr:journal kind=finding scope=debug id=d-r4 created=2026-12-14T21:24:33+00:00 state=open review_scope=out -->
### d-r4 · finding [open] (reviewer: out of scope) · A scheduled workflow on an idle head still spends the GitHub status quota

kid-laptops laptop-silence posts every 2h onto an idle head. Each event runs a bridge PipelineRun that can only 422, GitHub stays stale on that commit, and the next idle head fills the same way. Same shape as the 2026-09-10 incident (#789).

<!-- fr:journal kind=finding scope=debug id=d-r1-resolved created=2026-12-14T21:24:33+00:00 state=fixed resolves=d-r1 -->
### d-r1-resolved · finding [fixed] · resolves d-r1: Skip log line omits the sha

Log line now ends 'on <sha8>'; pinned by test_the_skip_names_the_commit (failed first).

<!-- fr:journal kind=finding scope=debug id=d-r2-resolved created=2026-12-14T21:24:33+00:00 state=fixed resolves=d-r2 -->
### d-r2-resolved · finding [fixed] · resolves d-r2: Runbook omits that a stale success can mask a Gitea failure, and 900 observed vs 1000 documented

Runbook states the stale success / Gitea failure case and 900 observed vs 1000 documented.

<!-- fr:journal kind=finding scope=debug id=d-r3-resolved created=2026-12-14T21:24:33+00:00 state=fixed resolves=d-r3 -->
### d-r3-resolved · finding [fixed] · resolves d-r3: No test that a failed history read yields read-error rather than suppression

test_a_history_that_cannot_be_read_is_an_error_never_a_skip covers timeout, malformed page and page exhaustion.

<!-- fr:journal kind=finding scope=debug id=d-r4-resolved created=2026-12-14T21:24:33+00:00 state=open resolves=d-r4 out_of_scope=true -->
### d-r4-resolved · finding [out-of-scope] · resolves d-r4: A scheduled workflow on an idle head still spends the GitHub status quota

True, but not caused by this change; filed as a follow-up.

<!-- fr:journal kind=finding scope=debug id=d-r4-resolved-2 created=2026-12-14T21:24:45+00:00 state=open resolves=d-r4 tracked_by=https://github.com/derio-net/frank/issues/1040 -->
### d-r4-resolved-2 · finding [deferred → https://github.com/derio-net/frank/issues/1040] · resolves d-r4: A scheduled workflow on an idle head still spends the GitHub status quota

Filed at deliver as https://github.com/derio-net/frank/issues/1040.

<!-- fr:journal kind=discovery scope=debug id=second-review created=2026-12-15T05:08:38+00:00 -->
### second-review · discovery · Second review (scheduled-run skip): four findings, all addressed

(1) The run lookup sat between the pending check and the POST, reopening the frank#1029 race: scheduled() now runs first (test_current_state_is_the_last_read_before_the_post). (2) No test that __main__ honours the verdict or that the checker paginates: added. (3) A push+schedule workflow shares one context, so a later scheduled run hides a lost push delivery: documented as a blind spot. (4) Queued-run caveat overstated and the 1000-task horizon unstated: corrected.
