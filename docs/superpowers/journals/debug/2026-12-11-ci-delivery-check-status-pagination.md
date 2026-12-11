<!-- fr:journal-schema=4 -->
# Journal: 2026-12-11-ci-delivery-check-status-pagination

<!-- fr:journal kind=repro scope=debug id=39fae6b46bb3 created=2026-12-11T20:11:33+00:00 -->
### 39fae6b46bb3 · repro · ci-delivery-check: kid-laptops read-error ValueError every run since ~20:07Z

Alert layer-25-delivery-read-error fired for derio-homelab/kid-laptops. CronJob ci-delivery-check (tekton-pipelines, */5) fails every run; log line: 'derio-homelab/kid-laptops read-error ValueError'. Last Complete job ~6h before. main head ada3141 (2026-11-03) carries a scheduled laptop-silence status pair every 2h: 880 statuses on GitHub (842 laptop-silence), combined /status total_count=5 contexts.
