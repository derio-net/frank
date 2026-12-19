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
