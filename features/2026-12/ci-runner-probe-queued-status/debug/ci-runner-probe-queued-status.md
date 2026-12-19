<!-- fr:journal-schema=6 -->
# Journal: 2026-12-ci-runner-probe-queued-status--ci-runner-probe-queued-status

<!-- fr:journal kind=repro scope=debug id=repro created=2026-12-19T20:18:42+00:00 -->
### repro · repro · layer-25-runner-queue-wait fires while the runner is online and draining

Alert `layer-25-runner-queue-wait` fired 2026-12-19. Probe lines: `ci-runner-probe runners_online=1 oldest_waiting_s=33739 waiting=2 unservable=0`. Gitea admin API reported runner `act-runner-5dff4c5956-dwpqw` online+busy; act_runner log shows kid-laptops tasks 10998→11036 claimed 18:37–19:36. The two "waiting" jobs (11082 run 9582, 11337 run 9625, both `molecule`) are status 7 = Blocked in `action_run_job`; zero jobs in status 5 (Waiting/queued) instance-wide.

<!-- fr:journal kind=ruled-out scope=debug id=h-runner-down created=2026-12-19T20:18:53+00:00 -->
### h-runner-down · ruled-out · Runner offline, saturated or stuck

Ruled out: runner online, busy, claiming a task every 1–2 min (capacity 2); no job in Gitea status 5 (queued for a runner).

<!-- fr:journal kind=root-cause scope=debug id=root-cause created=2026-12-19T20:19:04+00:00 -->
### root-cause · root-cause · The probe queries ?status=waiting, which Gitea maps to Blocked (waiting on needs), not queued

Gitea 1.25.4 `routers/api/v1/shared/action.go` `convertToInternal` uses GitHub semantics: `pending|waiting|requested|action_required` → `StatusBlocked`; `queued` → `StatusWaiting`. `GiteaClient.list_admin_waiting_jobs` (apps/ci-budget/files/forges.py) requests `/admin/actions/jobs?status=waiting`, so `runner_probe` ages fan-in jobs blocked on their `needs` from creation. Any multi-job workflow running >35 min (kid-laptops `molecule` needs 14 per-role jobs) trips the 15-min threshold for the whole 20-min window, and a real runner backlog (status 5) is invisible. Secondary: job 11082 stayed Blocked 14h after all needs finished (a Gitea-side orphan); run #2732 cancelled by the operator request.

<!-- fr:journal kind=finding scope=debug id=fix-queued-filter created=2026-12-19T20:22:02+00:00 state=fixed -->
### fix-queued-filter · finding [fixed] · Probe lists jobs with status=queued (waiting for a runner) instead of status=waiting (blocked on needs)

`GiteaClient.list_admin_waiting_jobs` → `list_admin_queued_jobs`, URL `/admin/actions/jobs?status=queued`
(apps/ci-budget/files/forges.py); watcher.py calls it. Failing tests first: `JOBS_URL`, the client test and
`test_main_logs_one_probe_line_when_the_probe_token_is_set` pinned `status=queued` and went red (3 failed),
then green after the change (scripts/tests/test_ci_budget_watcher.py + test_ci_runner_alerts.py: 91 passed).
Live check with the probe token: `status=queued` returned three kid-laptops jobs with status `queued`;
`status=waiting` returned only the blocked `molecule` fan-in job. Log line and alert rule unchanged.
Caveat documented in `runner_probe`: `created_at` is job creation, so a fan-in job enters the queue already
aged; the alert's every-probe-for-20m window is what prevents a page on a briefly-queued job.

<!-- fr:journal kind=review scope=debug id=review-1 created=2026-12-19T20:24:25+00:00 -->
### review-1 · review · Reviewer ProbeFixReview: fix correct, no in-scope findings; one out-of-scope finding (d-r1)

Checked against Gitea v1.25.4 `convertToInternal`: `queued` → StatusWaiting (waiting for a runner), `waiting` →
StatusBlocked. No caller, doc, runbook or alert text left on the old name or filter; the alert annotations
("waited … for a runner") are now true. Docstring caveat accurate (API `created_at` = `job.Created`, no
queued-at field). Tests pin the URL in three places; a revert goes red. 91 passed.

<!-- fr:journal kind=finding scope=debug id=d-r1 created=2026-12-19T20:24:25+00:00 state=open review_scope=out -->
### d-r1 · finding [open] (reviewer: out of scope) · runner_probe ages queued jobs from created_at, so sustained saturation can overstate oldest_waiting_s for fan-in jobs

Gitea exposes no queued-at time, so a fan-in job enters the queue already aged by its needs. The rule's
min-over-20m plus `for: 5m` keeps a briefly-queued one from paging; only sustained saturation (which the alert
names as a cause) can still cross 900s with an overstated number. Fixable with a first-seen-queued map in the
watcher's ConfigMapState. Predates this change (the age source is unchanged).

<!-- fr:journal kind=finding scope=debug id=d-r1-resolved created=2026-12-19T20:24:25+00:00 state=open resolves=d-r1 out_of_scope=true -->
### d-r1-resolved · finding [out-of-scope] · resolves d-r1: runner_probe ages queued jobs from created_at, so sustained saturation can overstate oldest_waiting_s for fan-in jobs

True, not caused by this fix: the age source (created_at) is unchanged; deferred as a follow-up issue.

<!-- fr:journal kind=finding scope=debug id=d-r1-resolved-2 created=2026-12-19T21:11:58+00:00 state=open resolves=d-r1 tracked_by=https://github.com/derio-net/frank/issues/1060 -->
### d-r1-resolved-2 · finding [deferred → https://github.com/derio-net/frank/issues/1060] · resolves d-r1: runner_probe ages queued jobs from created_at, so sustained saturation can overstate oldest_waiting_s for fan-in jobs

Filed at deliver as https://github.com/derio-net/frank/issues/1060.
