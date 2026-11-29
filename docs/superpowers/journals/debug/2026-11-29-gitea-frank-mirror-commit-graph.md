<!-- fr:journal-schema=4 -->
# Journal: 2026-11-29-gitea-frank-mirror-commit-graph

<!-- fr:journal kind=repro scope=debug id=cdc3e68cfc73 created=2026-11-29T10:41:13+00:00 -->
### cdc3e68cfc73 · repro · Gitea pull-mirror tekton-bot/frank fails commit-graph write on every sync since 2026-11-12

Gitea logs `SyncMirrors [repo: tekton-bot/frank]: unable to write commit-graph ... exit status 128` plus `Could not read c812247d…` / `fatal: unable to parse commit c812247d…` on every sync (~80/day) since 2026-11-12T23:40Z (VictoriaLogs daily counts). Only this repo is affected. Error is `mirror_pull.go:330` (post-fetch commit-graph write), NOT :319 (the fetch). Repro read-only inside the gitea pod: `git -C /data/git/gitea-repositories/tekton-bot/frank.git log -1 b6a4d44e` → `error: Could not read c812247d…`. Mirror refs are current (refs/heads/main = 3a860c4 = GitHub main), so the fetch succeeds.
