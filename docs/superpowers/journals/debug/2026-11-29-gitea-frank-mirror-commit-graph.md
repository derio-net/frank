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
