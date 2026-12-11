<!-- fr:journal-schema=4 -->
# Journal: 2026-12-11-ci-delivery-check-status-pagination

<!-- fr:journal kind=repro scope=debug id=39fae6b46bb3 created=2026-12-11T20:11:33+00:00 -->
### 39fae6b46bb3 · repro · ci-delivery-check: kid-laptops read-error ValueError every run since ~20:07Z

Alert layer-25-delivery-read-error fired for derio-homelab/kid-laptops. CronJob ci-delivery-check (tekton-pipelines, */5) fails every run; log line: 'derio-homelab/kid-laptops read-error ValueError'. Last Complete job ~6h before. main head ada3141 (2026-11-03) carries a scheduled laptop-silence status pair every 2h: 880 statuses on GitHub (842 laptop-silence), combined /status total_count=5 contexts.

<!-- fr:journal kind=hypothesis scope=debug id=16d45c1adfbc created=2026-12-11T20:11:36+00:00 -->
### 16d45c1adfbc · hypothesis · API.pages() 20-page cap exhausted on Gitea status history of a long-lived head

pages() reads up to 20 pages and raises ValueError('pagination exhausted'). It requests limit=100, but apps/gitea sets no MAX_RESPONSE_ITEMS, so Gitea serves its default 50/page: ceiling 1000 statuses. Gitea records pending+success per run (~457 runs x2 + ~30 others), i.e. ~1000 by the 20:07Z run. Unconfirmed exact Gitea count (admin read refused); GitHub side (100/page, 2000 ceiling) still under.
