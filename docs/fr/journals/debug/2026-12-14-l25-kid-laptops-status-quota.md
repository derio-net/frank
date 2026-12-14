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
