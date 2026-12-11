<!-- fr:journal-schema=4 -->
# Journal: 2026-12-11-ci-delivery-check-status-pagination

<!-- fr:journal kind=repro scope=debug id=39fae6b46bb3 created=2026-12-11T20:11:33+00:00 -->
### 39fae6b46bb3 · repro · ci-delivery-check: kid-laptops read-error ValueError every run since ~20:07Z

Alert layer-25-delivery-read-error fired for derio-homelab/kid-laptops. CronJob ci-delivery-check (tekton-pipelines, */5) fails every run; log line: 'derio-homelab/kid-laptops read-error ValueError'. Last Complete job ~6h before. main head ada3141 (2026-11-03) carries a scheduled laptop-silence status pair every 2h: 880 statuses on GitHub (842 laptop-silence), combined /status total_count=5 contexts.

<!-- fr:journal kind=hypothesis scope=debug id=16d45c1adfbc created=2026-12-11T20:11:36+00:00 -->
### 16d45c1adfbc · hypothesis · API.pages() 20-page cap exhausted on Gitea status history of a long-lived head

pages() reads up to 20 pages and raises ValueError('pagination exhausted'). It requests limit=100, but apps/gitea sets no MAX_RESPONSE_ITEMS, so Gitea serves its default 50/page: ceiling 1000 statuses. Gitea records pending+success per run (~457 runs x2 + ~30 others), i.e. ~1000 by the 20:07Z run. Unconfirmed exact Gitea count (admin read refused); GitHub side (100/page, 2000 ceiling) still under.

<!-- fr:journal kind=root-cause scope=debug id=a2dad756ae7f created=2026-12-11T20:11:39+00:00 -->
### a2dad756ae7f · root-cause · Status history grows unbounded on a quiet default-branch head; checker reads full history behind a fixed page cap

undelivered() only ever uses latest() per context, yet statuses() reads /commits/{sha}/statuses (full history). A scheduled workflow on an idle default branch appends two statuses every run to the same head SHA, so the history eventually exceeds 20 pages and every read of that repo raises ValueError. It is not transient: it only gets worse. Fix: read the combined endpoint /commits/{sha}/status on both forges, which returns only the latest status per context (Gitea 1.25.4 GetLatestCommitStatus: max(index) GROUP BY context_hash, paginated; GitHub: latest per context, per_page<=100, empty page past end). Gitea returns statuses: null on an empty page.

<!-- fr:journal kind=finding scope=debug id=d-fix created=2026-12-11T20:22:29+00:00 state=fixed -->
### d-fix · finding [fixed] · ci-delivery-check reads combined /status, bounded by contexts not runs

apps/tekton/manifests/ci-delivery-check.yaml: new API.combined() pages /commits/{sha}/status (both forges) until statuses is null/[]; statuses() uses it. Failing-first test test_status_history_beyond_the_page_cap_does_not_blind_checker reproduced the exact production line ('read-error ValueError') before the fix; plus pagination (Gitea null terminator) and malformed-shape tests. Existing API-level mocks moved to the combined shape. 123 tests green across checker/backfill/alerting suites.

<!-- fr:journal kind=finding scope=debug id=d-r1 created=2026-12-11T20:25:14+00:00 state=open review_scope=out -->
### d-r1 · finding [open] (reviewer: out of scope) · GitHub's 1000-statuses-per-(sha,context) cap will make kid-laptops' idle head a permanent status-delivery mismatch within days

GitHub rejects new statuses (422) once one sha+context reaches 1000. laptop-silence adds a pending+success pair every 2h to kid-laptops' idle main head (ada3141); 845 already exist for that context on GitHub, so the cap is about a week away. After that the status bridge's POSTs fail, GitHub's latest stays at the last accepted run, ci-delivery-check reports 'status delivery mismatch' every run, and ci_status_backfill.py cannot repair it (same 422). Not caused by frank#1036 (which fixes the read side). Fix options: do not post commit statuses for schedule-triggered runs, or exclude that context from forwarding and from undelivered(). Note the 422 cap in tekton.md's 2026-12-11 section.

<!-- fr:journal kind=finding scope=debug id=d-r1-resolved created=2026-12-11T20:25:31+00:00 state=open resolves=d-r1 out_of_scope=true answered_by=agent -->
### d-r1-resolved · finding [out-of-scope] · resolves d-r1: GitHub's 1000-statuses-per-(sha,context) cap will make kid-laptops' idle head a permanent status-delivery mismatch within days

Write-side limit on GitHub, independent of this read-side fix; tracked as a follow-up.

<!-- fr:journal kind=finding scope=debug id=d-r1-resolved-2 created=2026-12-11T20:25:39+00:00 state=open resolves=d-r1 tracked_by=https://github.com/derio-net/frank/issues/1037 -->
### d-r1-resolved-2 · finding [deferred → https://github.com/derio-net/frank/issues/1037] · resolves d-r1: GitHub's 1000-statuses-per-(sha,context) cap will make kid-laptops' idle head a permanent status-delivery mismatch within days

Filed at deliver as https://github.com/derio-net/frank/issues/1037.

<!-- fr:journal kind=review scope=debug id=d-review-1 created=2026-12-11T20:25:51+00:00 -->
### d-review-1 · review · Independent code review of the combined-status fix: correct and complete; 1 out-of-scope, 2 in-scope nits

One code-reviewer subagent, briefed with the diff and the established forge facts, not the conclusion.
Verdict: latest-per-context is equivalent to the old full-history read for undelivered() (Gitea max(index) per
context_hash == latest() per exact context; GitHub destination collapse unchanged); combined() validation fails
closed; cache/deadline fine; ci_status_backfill.py benefits. Ran 111 + 18 tests green on the branch content.
Findings: d-r1 (out, GitHub 1000-statuses-per-context write cap → filed frank#1037), d-r2 and d-r3 (in, test nits).

<!-- fr:journal kind=finding scope=debug id=d-r2 created=2026-12-11T20:25:51+00:00 state=open review_scope=in -->
### d-r2 · finding [open] (reviewer: in scope) · test_pagination_all_pages still parametrized status endpoints no longer served by pages()

Dropped the two commits/head/statuses cases; comment notes pages() now serves only the PR list.

<!-- fr:journal kind=finding scope=debug id=d-r3 created=2026-12-11T20:25:51+00:00 state=open review_scope=in -->
### d-r3 · finding [open] (reviewer: in scope) · combined() had no exhaustion test and no cache-reuse test

Added test_combined_status_exhaustion_and_cached_pages.

<!-- fr:journal kind=finding scope=debug id=d-r2-resolved created=2026-12-11T20:25:51+00:00 state=fixed resolves=d-r2 -->
### d-r2-resolved · finding [fixed] · resolves d-r2: test_pagination_all_pages still parametrized status endpoints no longer served by pages()

16d3b607 removes the dead parametrize cases.

<!-- fr:journal kind=finding scope=debug id=d-r3-resolved created=2026-12-11T20:25:51+00:00 state=fixed resolves=d-r3 -->
### d-r3-resolved · finding [fixed] · resolves d-r3: combined() had no exhaustion test and no cache-reuse test

16d3b607 adds exhaustion + cached-page coverage; 122 tests pass.
