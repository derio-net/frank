<!-- fr:journal-schema=5 -->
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
