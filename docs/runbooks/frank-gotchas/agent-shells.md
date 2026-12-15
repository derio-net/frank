# Frank Gotchas — Agent shells (paperclip-shell *[retired 2026-10-04]*, ruflo-shell, secure-agent-kali *[retired 2026-11]*)

> **Live shells today:** ruflo-shell, hermes-agent-shell, alert-agent and the other multi-agent-shell pods. `paperclip-shell` was retired 2026-10-04 with the Paperclip fresh start, and the secure-agent-pod (`secure-agent-kali` + `vk-local`) was retired 2026-11 with VibeKanban; mentions of either below are historical and kept for the lessons.

Long-form companion to the **Agent shells** section in `agents/rules/frank-gotchas.md`. The hot file has the one-liner index; this file has the full prose, recovery commands, and dated incident notes.

These all share the `agent-shell-base` image (s6-overlay v3 init, sshd, supercronic, tmux) and inherit the same gotchas.

## PVC mounts at `/home/claude` hide image-baked files

Entrypoints, configs, and templates must live outside (e.g., `/opt/`, `/entrypoint.sh`) and seed PVC contents on first boot.

## HISTORICAL (retired 2026-11): secure-agent-kali claude install pattern (intentional duplicate)

secure-agent-kali bootstraps `claude` via `npm i -g` (root-owned, at `/usr/bin/claude`) and updates via the native installer into `~/.local/bin/claude` on the PV. The `⚠ Leftover npm global installation at /usr/bin/claude` warning from `claude doctor` is **expected and intentional** — do not try to remove it. Baking the native installer into the image would be wiped by the PV mount on first boot.

## Supercronic auto-reloads on `~/.crontab` change

No restart needed after updating crontab content.

## Sidecar `runAsUser` overriding image default needs explicit `HOME`

Sidecar containers with `runAsUser` overriding the image's default UID need explicit `HOME` env var — the binary resolves HOME from `/etc/passwd` which points to the image-baked user's home dir (not writable under the overridden UID).

## s6-overlay v3 in non-root mode requires specific env

s6-overlay v3 in non-root mode requires `S6_KEEP_ENV=1` and `S6_VERBOSITY=2` — without these, services don't inherit the container env. The `with-contenv` wrapper around `cont-init.d` / `services.d` scripts is also required for them to see `$AGENT_HOME`.

## s6-overlay v3 in non-root mode also needs `/run` chown'd to AGENT_UID at image build time

Preinit writes `/run/s6-linux-init-container-results` and `/run/s6/container_environment` *directly under `/run`*, not just into pre-existing subdirs. Chowning only `/run/service`, `/run/s6`, `/run/s6-rc`, `/run/sshd` (etc.) leaves `/run` itself root-owned, and a pod with `allowPrivilegeEscalation: false` + `capabilities.drop=["ALL"]` cannot let `s6-overlay-suexec` chown it at runtime. Symptom: `fatal: /run belongs to uid 0 instead of 1000 and we're lacking the privileges to fix it`.

Fix: `chown -R ${AGENT_UID}:${AGENT_GID} /run /var/run` in the image. CI smoke tests must run `/init` under matching `--cap-drop=ALL --security-opt=no-new-privileges` to catch this — `--user 1000` alone is not strict enough.

## s6-overlay v3 ships `with-contenv` at `/command/`, NOT `/usr/bin/`

The canonical shebang for cont-init.d / cont-finish.d / services.d scripts is `#!/command/with-contenv bash`. Using `#!/usr/bin/with-contenv bash` (a common copy-paste error from older s6 v2 docs) makes every supervised script exit 127 ("not found" on the interpreter), which s6 reports as `cont-init: warning: some scripts exited nonzero` → `legacy-cont-init: command exited 1` → `rc.init: fatal: stopping the container`.

Same applies to anything you call from outside the supervisor (e.g. `kubectl exec ... s6-svstat ...`): `/command/` isn't on the agent-base PATH, so always use full paths like `/command/s6-svstat /run/service/sshd`. Suppressing stderr around such probes (`2>/dev/null`) silently converts an ENOENT into a "wait longer" — don't do that in smoke tests.

## `agent-shell-base` parameterizes user via `AGENT_USER` / `AGENT_HOME`

Defaults `agent` / `/home/agent`. `secure-agent-kali` (retired 2026-11) overrode to `claude` / `/home/claude` to preserve PV-resident state. New shell-driven children inherit the defaults — don't hardcode `/home/claude` in any new `cont-init.d` / `services.d` script.

## `cont-init.d/30-authorized-keys` only fires at pod boot

It COPIES (not symlinks) `/etc/ssh-keys/authorized_keys` into `${AGENT_HOME}/.ssh/authorized_keys`. sshd runs with the default `AuthorizedKeysFile=~/.ssh/authorized_keys` (no drop-in in `/etc/ssh/sshd_config.d/`), so anything that lands in `/etc/ssh-keys/` after boot or that gets rotated mid-life never reaches sshd unless you re-run the hook by hand or restart the pod.

This bites two cases on every shell sidecar (ruflo-shell, formerly secure-agent-kali (retired 2026-11) and paperclip-shell (retired 2026-10-04)):
- (1) bootstrapping the SOPS-managed `*-ssh-keys` Secret on a pod that's already running with `optional: true` on its volume — the pod booted with `/etc/ssh-keys/` empty so the `[ -f ]` guard short-circuited
- (2) any operator-key rotation

Recovery without restart:

```bash
kubectl exec -n <ns> deploy/<name> -c <shell> -- bash -c \
  'cp /etc/ssh-keys/authorized_keys "${AGENT_HOME:-/home/agent}/.ssh/authorized_keys" && \
   chmod 600 "${AGENT_HOME:-/home/agent}/.ssh/authorized_keys"'
```

Long-term fix would be a `ln -sf` in the hook so the symlink follows kubelet's atomic-projection rotations, but that's an agent-images change.

## tmux-continuum auto-restore only fires on fresh server start

`tmux source ~/.tmux.conf` in a running server reloads plugins but does NOT trigger restore. Auto-restore = fresh server start (i.e. the first attach after a pod restart).

## `/etc/skel/.tmux.conf` only seeds on first boot of a fresh PV

Existing PVs (like the retired `secure-agent-kali`'s) keep their existing `~/.tmux.conf`. To pick up the resurrect/continuum config, append `source-file /etc/agent/tmux-resurrect.conf` to `~/.tmux.conf` manually once.

## s6 crashloop bail (5 deaths in 60s) leaves the service down silently

`sshd`-down is visible via the K8s readinessProbe (pod removed from LB); `supercronic`-down is only visible in `s6-svstat /run/service/supercronic`. Future enhancement: alert on bail. Recover by fixing the underlying cause then `s6-svc -u /run/service/<name>`.

## `shareProcessNamespace: true` is incompatible with agent-shell-base

Any pod where a sidecar container uses agent-shell-base (or any image where `s6-overlay-suexec` runs as the entrypoint) will fail with `s6-overlay-suexec: fatal: can only run as pid 1` once the pod's PID namespace is shared. The second container's entrypoint inherits a non-pid-1 slot, suexec refuses to start, and that container never reaches sshd / services.d.

If the goal is cross-container debugging via `ps -ef`, use the shared workspace volume instead (every shell sidecar already mounts `/workspace`); reach for `kubectl exec -c <other>` for live process inspection. Affects ruflo, paperclip, and any future hybrid pod that pairs an app container with an agent-shell-base sidecar.

## HISTORICAL (retired 2026-11, VibeKanban removed) — vk-local 4 Gi limit is load-bearing when the bridge over-feeds the executor cap

`VK_MAX_CONCURRENT_EXECUTIONS=4` bounds *active* executor spawns inside vibe-kanban; it does NOT bound the bridge's own slot count (separate config in `agent-images`). When the bridge dispatches more cards than the executor cap, the surplus queues inside vk-local and the queued sessions retain non-zero memory (claude/npm/node child trees survive across the semaphore wait). The design memo for PR #264 assumed queued sessions held ~0 MiB; the 2026-05-18 incident invalidated that assumption.

**Incident — 2026-05-18 07:10:57 UTC**: `vk-local` OOMKilled (exit 137) on `secure-agent-pod-f88d4cfb6-8ds89` / gpu-1, ~9.5h after the May 17 23:40 CEST image bump to `agent-images@be41440`. Bridge log immediately pre-kill: `active workspaces: 8, max: 8, slots available: 0` with 10 existing VK cards. MCP timeouts (`No response from MCP server within 30.0s`) preceded SIGKILL — classic cgroup pressure → GC stall → unresponsiveness chain. Phase 5 soak (2026-05-03 → 16) had peaked at p99 2.95 GiB with queue depth 3; the 4 Gi limit chosen on commit `390f64a` left only 1 Gi headroom and a 2× bump in upstream load consumed it.

**Mitigation**: vk-local `limits.memory` restored to 8 Gi (the pre-dial-back value). Do not re-dial-back without:
1. Capping the bridge's own slot count at or below `VK_MAX_CONCURRENT_EXECUTIONS` (so queue depth in vk-local stays bounded), OR
2. Re-running the soak under realistic busy load (≥8 in-flight cards for 14 days) and seeing p99 RSS stay below 3 GiB.

**Diagnostics**: kubectl describe pod's `lastState.terminated.reason: OOMKilled` is the canonical signal — Kubernetes events age out within ~1h on Frank, so the pod-level field is more durable. The metrics-server may also be down in this cluster (kubectl top fails with "Metrics API not available"), so prefer cadvisor → VictoriaMetrics for memory time-series.

## HISTORICAL (retired 2026-11, VibeKanban removed) — vk-issue-bridge 30 s MCP timeout cascades to zombie execution_processes

The bridge's MCP client (`/opt/scripts/vk_mcp_client.py:76`) defaults `_recv(timeout=30.0)`. Heavy operations — notably `start_workspace`, which provisions a git worktree + imports CLAUDE.md/AGENTS.md + runs setupscript — routinely exceed 30 s under bridge load (≥4 active sibling workspaces hammering the longhorn-backed `/home/claude` PV). On timeout:

1. Bridge raises `TimeoutError` and `sys.exit`s (no `try/except` around the `sync_issue()` call in `vk-issue-bridge.py:1066`).
2. Server-side, vk-local's request-handler future is dropped, which **cancels the `Child::wait().await`** for the in-flight setupscript / codingagent / cleanupscript.
3. The child shell process runs to completion (`|| true` ensures exit 0) but **vibe-kanban never calls `waitpid()`** because the wait future was cancelled. Child → zombie. DB row stays `status='running'` forever.
4. UI shows the workspace stuck "active" with no output. New bridge cycles add more.

**Terminal form — the wedged executor pool (2026-07-24 incident)**: every zombie
row also holds a `VK_MAX_CONCURRENT_EXECUTIONS` semaphore permit that is never
released (the permit is freed on collection, and collection was cancelled). The
cap does not time permits out, so leaks are cumulative and terminal: once
`active == max` is reached on dead executions, **every subsequent spawn queues
forever** — "my agents hang" with the pod 2/2 Running, zero restarts, ArgoCD
green. Live signature at `/metrics`: `vibekanban_active_executions` ==
`vibekanban_max_executions` with `vibekanban_queued_executions` > 0 while `ps`
shows no live executor processes (only `[sh] <defunct>`). 2026-07-24: 10 rows
stuck `running` (codingagent + setupscript + cleanupscript — so the reap-miss
is any cancelled request future, not just the bridge path), active pinned at
4/4, 10 spawns queued. The cap was raised 4 → 8 the same day (throughput
headroom, NOT a fix — more concurrency means heavier PV contention, slower
setupscripts, and more 30 s-timeout leaks until the client fix ships).

**Detection signals** (any one is sufficient):

- **Automated**: Grafana rule `vk-executor-pool-wedged` (feature-health,
  `health_bridge_only="true"` → Health Bridge bug-issue only, no Telegram)
  fires when `active >= max` AND `queued > 0` hold for 1 h. The vk-local
  `/metrics` endpoint is scraped via the existing `VMPodScrape` (vk-http :8081,
  30 s); the rule's bool-product expr returns 0/1 while the scrape is alive, so
  NoData strictly means "scrape dead" (surfaced as DatasourceNoData → degraded).
  Guard: `scripts/tests/test_vk_wedge_alert.py`.
- `/metrics` on vk-local :8081 — `vibekanban_active_executions` pinned at
  `vibekanban_max_executions` with `vibekanban_queued_executions` > 0 and not
  draining.
- `ps -eo pid,etime,comm,args` inside vk-local shows multiple `[sh] <defunct>` children of `vibe-kanban` PID 7.
- `python3 -c "import sqlite3; ..."` against `/home/claude/.local/share/vibe-kanban/db.v2.sqlite`:
  `SELECT status, COUNT(*) FROM execution_processes GROUP BY status` shows multiple `running` rows whose `created_at` is >5 min ago and `completed_at IS NULL`.
- Bridge log on supercronic in the kali container: traceback at `vk_mcp_client.py:81 TimeoutError: No response from MCP server within 30.0s`, then `[bridge] starting — dry_run=False` on next cycle (proves the crash-restart loop).

**Recovery** (canonical, non-destructive — used on 2026-05-18):

```bash
POD=$(kubectl get pod -n secure-agent-pod -o jsonpath='{.items[0].metadata.name}')
kubectl exec -n secure-agent-pod $POD -c vk-local -- kill -TERM 1
# tini propagates SIGTERM → vibe-kanban shuts down → k8s restarts vk-local only.
# At startup, vk-local logs `Found orphaned execution process X / Marked X as failed` for every stuck row.
# Worktrees on the PVC survive — check /var/tmp/vibe-kanban/worktrees/ before re-running cards whose coding agent had already completed (some `running` rows are the trailing cleanupscript only).
```

**Important — check whether the codingagent actually finished before retrying**: not all `failed` cards need to be re-run. Some have a `completed` codingagent and only a stuck cleanupscript. Inspect the worktree diff first:

```bash
ls -la /var/tmp/vibe-kanban/worktrees/<hash>-<name>/frank/
cd /var/tmp/vibe-kanban/worktrees/<hash>-<name>/frank && git status && git log --oneline -5
```

**Durable fix** lives upstream of frank — in the bridge code, migrated from `derio-net/agent-images` to `derio-net/super-fr` (the `fr_vk.bridge` module). Two changes are needed there:
1. Bump the MCP client's `_recv` default timeout from `30.0` to `180.0`.
2. Wrap the `sync_issue()` invocation in the bridge `main()` with `try/except TimeoutError: continue` so a single slow call doesn't kill the whole cycle.

Status 2026-07-24: NOT yet shipped — the deployed `fr_vk/_mcp_client.py` (fr
v3.15.0 on the kali container) still defaults `_recv(timeout=30.0)`, and the
exact `TimeoutError: No response from MCP server within 30.0s` traceback fired
at 08:58 UTC that morning. Note the same `VkMcpClient` is used by every fr → VK
dispatch path (`fr apply --to vk` included), so any dispatcher can leak permits,
not only the supercronic bridge.

There's also an upstream `vibe-kanban` server-side bug — the request-handler future should not own the `Child::wait()` lifetime; child processes should be tracked in a global registry with a background reaper. That's a forked-fork change in `derio-net/vibe-kanban`, lower priority once the timeout is bumped.

## sshd scrubs container env on SSH login — env-dependent commands silently no-op

sshd runs with the OpenSSH default `PermitUserEnvironment no` posture and does not preserve the K8s `envFrom` env injected at PID 1, so anything launched via `ssh agent@<host> -- some-command` runs with the bare login env — `FRANK_C2_TELEGRAM_BOT_TOKEN`, `FRANK_C2_TELEGRAM_CHAT_ID`, `INFISICAL_*`, etc. are absent from the SSH session.

Concrete bite (historical: paperclip-shell, retired 2026-10-04; and ruflo-shell, any future shell sidecar): `ssh agent@<host> -- paperclip-shell-reconcile` runs reconcile fine and the MOTD updates, but `notify-telegram.sh` exits 0 silently on failure because the token isn't there. The boot-time path (`cont-init.d`) and `kubectl exec` both inherit PID-1 env and DO see the secrets.

Workarounds, in order of cleanliness:
- (a) source from `/proc/1/environ` inside the script — see MEMORY.md `pod_env_secrets.md` for the `_env_from_pid1 NAME` helper. **Requires a non-sshd PID 1** (an s6/`dumb-init`-style init that preserves environ): where sshd is PID 1 (e.g. the hermes `ssh` sidecar, no init), OpenSSH clobbers `/proc/1/environ` with its proctitle and this reads junk — capture the env at container start instead (the frank#688 env-snapshot wrapper below).
- (b) use `kubectl exec` instead of `ssh` for env-dependent reconcile invocations
- (c) accept the silence and rely on MOTD as the SSH-path failure surface (the MOTD line is unaffected — it's written from `last-reconcile.motd` regardless of env)

## `FR_ISOLATION_TARGET=worktree` on the agent pods — docker-less in-pod fr isolation

super-fr v3.15.0 (derio-net/super-fr#397) shipped docker-less isolation host modes. **Host-worktree mode** activates when the process env carries `FR_ISOLATION_TARGET=worktree`: `fr isolation up/exec/down` runs as a plain git worktree in the host env — zero docker/devcontainer calls — so `fr-goal` / `fr-brainstorming` / `fr-debugging` become runnable inside Frank's unprivileged agent pods (which cannot spawn a devcontainer). Unknown values fail closed; a host without the variable is unchanged (still devcontainer mode). frank#686.

Frank declares the variable on **every agent-bearing container**, across both pods (the secure-agent-pod half was retired 2026-11; spec: `docs/fr/implemented/specs/2026-07-24--agents--fr-isolation-target-env-design.md`):

| Deployment | Container | Why |
|---|---|---|
| `secure-agent-pod` (retired 2026-11) | `kali` | interactive agent shell (SSH + `kubectl exec`) |
| `secure-agent-pod` (retired 2026-11) | `vk-local` | spawns VK executor processes — they inherit this env |
| `hermes-agent-shell` | `hermes` | gateway runs the agent's terminal commands |
| `hermes-agent-shell` | `ssh` | interactive sidecar (SSH/Mosh + `kubectl exec`) |

Excluded on purpose: `hindsight` (Postgres/embedder sidecar, no agent processes).

**A plain env var is not sufficient on its own.** Both pods serve interactive agents over SSH/Mosh, and sshd (`UsePAM no`, no `PermitUserEnvironment`) scrubs the container env from login shells — the "sshd scrubs container env on login" gotcha above. Env-only would cover VK executors (children of `vk-local`) and `kubectl exec` sessions, but an agent SSHing in would see NO `FR_ISOLATION_TARGET` and silently fall back to devcontainer mode → fail. So the var is also re-exported into SSH login shells via the established `/proc/1/environ` profile.d-shim pattern (readable because these containers run entirely as UID 1000, so PID 1 is the same UID):

- **hermes** — the existing `apps/hermes-agent-shell/manifests/configmap-byok-env.yaml` (`35-hermes-agent-shell-byok-env.sh`) already re-exports the BYOK vars; `FR_ISOLATION_TARGET` was added to its loop list (`OPENAI_BASE_URL OPENAI_API_KEY FR_ISOLATION_TARGET`). No new mount. **BUT the environ loop is vacuous in this sidecar** (see the PID-1 caveat below) — the var is actually delivered by a static `export FR_ISOLATION_TARGET=worktree` fallback appended to the shim (fine: it's static config, not a secret; the guard test pins the literal to the Deployment value).
- **kali** (retired 2026-11) — a new `apps/secure-agent-pod/manifests/configmap-fr-env.yaml` (ConfigMap `secure-agent-pod-env`, key `35-secure-agent-pod-fr-env.sh`) follows the hermes pattern exactly, re-exporting only `FR_ISOLATION_TARGET`. The `kali` container mounts it single-file via subPath at `/etc/profile.d/35-secure-agent-pod-fr-env.sh` (readOnly). Numbered `35-` so it runs before the image's `50-…-motd.sh`. `vk-local` needs no shim (no sshd; executors inherit the process env directly).

Both shim files are subPath mounts — kubelet never live-updates them — but the value is static, so a normal pod roll suffices. Both Deployments use `strategy: Recreate`, so ArgoCD auto-sync on merge rolls each pod (briefly dropping live SSH/tmux/VK sessions); the operator controls timing by choosing when to merge.

**PID-1 caveat (live-verified 2026-07-24, the post-#687 smoke test): the `/proc/1/environ` escape hatch requires a non-sshd PID 1.** In the hermes `ssh` sidecar, PID 1 is `sshd` itself (the `hermes-agent-shell-ssh` image has no s6/init), and OpenSSH overwrites its argv/environ region with its process title — `/proc/1/environ` returns `sshd: … [listener] 0 of 10-100 startups`, not the env. Any shim reading it gets nothing. `secure-agent-pod`'s `kali` is unaffected (s6 `/init` is PID 1 and preserves environ; login-shell re-export live-proven with `env -i bash -lc`).

**BYOK secret re-export — FIXED via an env-snapshot wrapper (frank#688).** The static `FR_ISOLATION_TARGET` got a literal fallback (above), but the dynamic BYOK secrets (`OPENAI_BASE_URL`/`OPENAI_API_KEY`) can't be hardcoded. Fix (frank-side, no image rebuild — issue candidate 1): the `ssh` container overrides its `command` to snapshot those secrets from the container env — which the wrapper process *does* have, before it hands off — into `/run/hermes-env/byok` (an `emptyDir` `medium: Memory` tmpfs, `0600` via `umask 077`, so the secrets stay in RAM), then `exec`s the image entrypoint (`/usr/local/bin/hermes-ssh-sidecar-entrypoint.sh` — NOT raw sshd, or its host-key + authorized_keys first-boot prep would be skipped). The `35-…-byok-env.sh` shim reads that file as a fallback after `/proc/1/environ` (which still works on s6 hosts like `kali`). The command-wrapper path and the shim read-path MUST stay equal — both are pinned by `scripts/tests/test_hermes_ssh_byok_env_snapshot.py`, alongside the memory-emptyDir mount. Verify live: `kubectl exec … -c ssh -- bash -lc 'echo ${OPENAI_BASE_URL:-MISSING}'` (login-shell path) resolves, and `cat /run/hermes-env/byok` shows the two `0600` lines. The agent-images-side alternative (candidate 2: give the sidecar a `dumb-init`/s6 PID 1 so `/proc/1/environ` survives) was deferred — the frank-side wrapper needs no cross-repo image build+bump and matches the sibling #689 frank-side precedent.

The whole contract (all four containers carry the var, both shims re-export it, the kali shim ConfigMap exists and is mounted) is pinned by the guard test `scripts/tests/test_fr_isolation_target_env.py`. Verify live with `kubectl exec … -- sh -c 'echo $FR_ISOLATION_TARGET'` (process env) and `kubectl exec … -- bash -lc 'echo $FR_ISOLATION_TARGET'` (login-shell path, proves the profile.d shim).

## HISTORICAL (retired 2026-11): secure-agent-kali build: pin `kali.download`, never the `http.kali.org` redirector

The `agent-images` kali Dockerfile builds on `debian:bookworm-slim` → `agent-base` → `agent-shell-base`, then adds the kali-rolling repo and `apt-get dist-upgrade`s onto it. The repo URL **must** be the official Cloudflare-backed CDN `https://kali.download/kali`, not `https://http.kali.org/kali`.

`http.kali.org` is a redirector that round-robins to community mirrors of varying freshness. During a fast rolling transition (the GCC-16 toolchain churn of 2026-05), a mirror's `Packages` index can advertise a version whose `.deb` has not propagated to (or was already GC'd from) that mirror's `pool/`. `dist-upgrade` then fails with a hard 404:

```
E: Failed to fetch .../pool/main/g/gcc-16/gcc-16-base_16-20260322-1_amd64.deb  404  Not Found
E: Unable to fetch some archives, maybe run apt-get update or try with --fix-missing?
```

The failure is **non-deterministic and mirror-dependent** — a local build (or a CI retry minutes later) that happens to hit a consistent mirror passes, which makes it look transient. It is not: any community mirror can be index↔pool-skewed at any time. `kali.download` keeps its index and pool consistent. Diagnosis that nails it without a full build: probe the exact 404'd deb on both mirrors —

```bash
for m in http://http.kali.org/kali https://kali.download/kali; do
  curl -s -o /dev/null -w "%{http_code} $m\n" -L "$m/pool/main/g/gcc-16/gcc-16-base_16-20260322-1_amd64.deb"
done
# http.kali.org → 404, kali.download → 200, while both indexes advertise the same version.
```

First hit: `agent-images` build for the VK_BRIDGE_PIN v2.2.13 bump (2026-05-25). Fixed in `kali/Dockerfile` in `derio-net/agent-images`.

## HISTORICAL (retired 2026-11, VibeKanban removed) — The `fr_vk.bridge` daemon logs its banner to stderr — smoke tests must capture `2>&1`

The PVC-resident bridge (`fr_vk.bridge` module — formerly v2 `vk.bridge` — installed by `cont-init.d/55-install-fr-bridge` from a `super-fr` git tag) emits its per-tick banner and `dry-run complete` line via Python **logging**, which writes to **stderr**, not stdout:

```
$ python -m fr_vk.bridge --dry-run 1>/tmp/out 2>/tmp/err   # exits 0
$ cat /tmp/out      # empty
$ cat /tmp/err
[bridge] - v2.2.13 - 2026-05-25 16:26:48 UTC - tick
fr_vk.bridge: dry-run complete
```

Any health check or CI smoke test that does `out=$(fr-bridge --dry-run)` captures **stdout only** → `$out` is empty → banner/version assertions fail. Under bash `set -eo pipefail` (GitHub Actions default) the step then aborts before any teardown/diagnostics run, so the log shows the banner printed live (uncaptured stderr) followed immediately by an unexplained exit 1. Always `2>&1` the capture.

This silently broke `agent-images`' `smoke-test-secure-agent-kali` job on **every** build after the 2026-05-19 v2-bridge cutover — the kali image had not published a green build from `main` for a week before it was diagnosed (2026-05-25). The pre-cutover v1 bridge printed to stdout, which is why the same test passed on bridge ≤ v2.1.7.

## BYOK shells: hermes ≥0.15 ignores OPENAI_* env for chat — pin the provider in config.yaml

The hermes-agent-shell BYOK contract supplies `OPENAI_BASE_URL` + `OPENAI_API_KEY` (ExternalSecret → container env → `/etc/profile.d/35-…-byok-env.sh` shim into login shells). The hermes CLI does **not** consume those for chat inference by itself: provider `auto` resolves to **openrouter** (→ `HTTP 401 Missing Authentication header` against `https://openrouter.ai/api/v1` on first `hermes` run), and the plain `OPENAI_API_KEY` registers only as the STT/TTS key in `hermes config`.

What does and doesn't pin the default provider (verified on v0.15.2, 2026-06-04):

- **Works** — `model:` as a *mapping* in `~/.hermes/config.yaml` (`hermes_cli/auth.py` reads `model_cfg.get("provider")`):
  ```yaml
  model:
    default: mistral-small-24b
    provider: litellm        # user-defined name from providers:
  providers:
    litellm:
      base_url: http://litellm.litellm.svc:4000/v1
      key_env: OPENAI_API_KEY   # resolved from the login-shell env (BYOK shim)
  ```
- **Works** — explicit flag: `hermes chat --provider litellm -m <alias>` (user-defined names are valid `--provider` values; they normalize to the built-in `custom` path with the entry's `base_url`).
- **Does NOT work** — every model-string prefix form: `model: litellm/<alias>`, `model: custom/<alias>`, `model: custom:litellm:<alias>`. The model string is opaque in this build; the whole string is sent as the model name to the *default* provider (openrouter). The paperclip-era `ollama-cloud/<alias>` trick worked because `ollama-cloud` is a built-in provider — it does not generalize to user-defined names.

Provider entry schema (`providers:` keyed dict, v12+ config; `custom_providers:` list is the legacy equivalent): `base_url`, `api_key`/`key_env`/`api_key_env`, `api_mode`, `model`/`default_model`/`models`, `extra_body`, … (see `_KNOWN_KEYS` in `hermes_cli/config.py`). Unknown keys log a warning and are ignored.

`~/.hermes/config.yaml` lives on the home PVC — it survives restarts but is **not** declarative; seeding it is a manual operation (`orch-hermes-config-provider` in the runbook). Model-side note: the "every reply is a fake tool-call JSON" symptom (`{"name": "text_to_speech", …}`) was NOT a model quirk — it was LiteLLM's `ollama/` prefix breaking tools+streaming; fixed cluster-wide by switching the lineup to `ollama_chat/` (see the LiteLLM entry in `other-apps.md`). Residual genuine model quirks: thinking models can return reasoning-only turns (`qwen36-a3b` exhausted retries with content-free reasoning). `mistral-small-24b` is the most coherent local default; switch per-session with `/model`. The `hermes-405b` LiteLLM DB alias routes to OpenRouter (`Model Group=hermes-4`) which rejects tool-use requests (404) — dead since the 2026-06-04 cloud-alias purge.

## hermes shell: fetch-text for web pages + context budgets must mirror the server (2026-06-06)

Hermes v0.15.2 has **no key-free native web-extract backend** (firecrawl /
tavily / exa / parallel / xai need paid keys; ddgs and searxng are
search-only), so "read this URL" degrades to terminal `curl -s` and floods the
context window with raw HTML — the trigger of the 2026-06-06 session-amnesia
incident (full chain in other-apps.md).

- `fetch-text <url>` — ConfigMap-mounted stdlib-only extractor at
  `/usr/local/bin/fetch-text` (`apps/hermes-agent-shell/manifests/
  configmap-fetch-text.yaml`, subPath mount, 0755). Title + body text,
  20k-char default cap (`--max-chars`), `--stdin` mode for tests
  (`scripts/tests/test_fetch_text.py` runs the exact ConfigMap bytes).
  kubelet never live-updates subPath mounts — script edits need a pod
  restart. SOUL.md carries the steering line (manual-op
  `orch-hermes-soul-fetch-text`).
- Context budgets live in the hermes config.yaml on the PVC
  (`providers.litellm.models.<alias>.context_length`) and MUST mirror live
  server reality: 64k pair = 65536, all other aliases =
  `OLLAMA_CONTEXT_LENGTH` = 16384 (manual-op `orch-hermes-context-budgets`).
  When the gateway lineup changes, update both together — a believed window
  larger than the real one re-opens the silent-truncation amnesia hole; the
  resolver's fallback for unknown aliases is 256K.
- `tool_output.max_bytes` is 24000 (was 50000): the largest single tool
  result that still leaves >50% of a 16k window when the operator `/mode`s
  to a non-64k model.
- Default model is `gemma-12b-64k-nothin`; `/mode gemma-12b-64k` re-enables
  thinking when reasoning depth is worth the latency.

### Rework-1 addendum (2026-06-06): the 64k floor, the clamp, and the brain transplant

- **hermes hard-requires ≥64k context** — its preamble alone is ~15k tokens
  (`in≈15,030` per API call on a trivial task). With truthful budgets it
  refuses every 16k model at init: *"below the minimum 64,000 required."*
  Don't "fix" this with a lying `context_length` override — that re-opens the
  silent-truncation amnesia hole.
- **Derived-tag `num_ctx` silently clamps to the trained ceiling** —
  `qwen3:14b` requested at 65536 loads at 40,960; the Modelfile accepts the
  value, `ollama create` succeeds, and only `ollama ps` CONTEXT shows the
  truth. Check it for every new derived tag.
- **gemma4-12B failed the hermes agentic gate** (think off: hallucinated tool
  names + a 90-iteration identical-call loop on `hostname`, confabulated
  answer; think on: skipped tools, confabulated a summary from the URL slug).
  Plain chat/vision is fine — keep `gemma-12b-64k-nothin` for that.
- **`qwen36-a3b-64k` is the hermes default and agent brain** — gate PASSED
  2026-06-06 (4/4): grounded fetch-text summary of the killer blog post,
  exact URL+command recall in a continued session, `hostname` in ONE tool
  call (gemma4 took 90 and confabulated), 0 ollama truncations. Measured: 24 GB total, 39/61 CPU/GPU hybrid (MoE
  3B-active), 61 t/s generation, 1,792 t/s long prefill — hermes's preamble
  costs ~8 s cold, then ollama prefix-caches across session turns.
- Loop insurance: `tool_loop_guardrails.hard_stop_enabled: true` in hermes
  config.yaml (default thresholds stop identical no-progress tool calls at 5).

## `claude install` group-OOMs 4Gi shell pods — Bun HTTP buffering (~17×), all SSH sessions drop at once

**Incident (2026-06-07, hermes-agent-shell):** operator ran `claude install` in an SSH session;
every SSH connection to the pod closed simultaneously and the pod went CrashLoopBackOff-ish
(4 restarts across the incident, including diagnosis re-runs).

**Mechanism.** The container cgroup has `memory.oom.group` set, so the kernel kills *every*
task in the cgroup when one process trips the limit — sshd included. That's the "all sessions
die at the same instant" signature, distinct from a single killed session. The tripping
process: `claude install` downloads the ~245 MB native build **in-process** via Bun's HTTP
client, which buffers the artifact ~17× in anonymous memory (kernel killed it at anon-rss
4,172,660 kB ≈ 4.17 GiB; 17 × 245 MB ≈ 4.16 GiB — near-exact match). Kernel evidence
(`talosctl -n <node> dmesg`): `claude` with thread "HTTP Client", `total-vm` ~73 GB (normal
JSC reservation, ignore it), anon-rss ≈ the pod limit, then `memory.oom.group` kill list.

**What does NOT work:**
- `BUN_JSC_forceRAMSize` — the buffering is in Bun's native HTTP layer, below JSC GC. Tested, OOM'd identically.
- `curl -fsSL https://claude.ai/install.sh | bash` — the script's *download* is plain curl
  (fine), but its last step runs `"$binary" install`, and `claude install` **re-downloads via
  the same Bun path even when the running binary IS the target version**. Tested, OOM'd identically.
- Upstream: claude-code#22536, closed not-planned.

**Memory-safe install (constant-memory, what the installer would have produced):**

```bash
DL=https://downloads.claude.ai/claude-code-releases
version=$(curl -fsSL "$DL/latest")
checksum=$(curl -fsSL "$DL/$version/manifest.json" | jq -r '.platforms["linux-x64"].checksum')
vdir="$HOME/.local/share/claude/versions"
mkdir -p "$vdir" "$HOME/.local/bin"
curl -fsSL -o "$vdir/$version.tmp" "$DL/$version/linux-x64/claude"
echo "$checksum  $vdir/$version.tmp" | sha256sum -c
chmod +x "$vdir/$version.tmp" && mv "$vdir/$version.tmp" "$vdir/$version"
ln -sfn "$vdir/$version" "$HOME/.local/bin/claude"
claude --version   # login shells resolve ~/.local/bin ahead of the baked /usr/bin/claude
```

**Durable fix:** hermes-agent-shell limit raised 4Gi → 8Gi (peak ~4.2–4.5 GiB fits; kali's
32Gi is why the same install always worked there). Residual risk at 4Gi-class pods: the
native build's **background auto-updater** uses the same download path — i.e. a pod can
group-OOM mid-session with no operator action; either give the pod ≥8Gi or set
`DISABLE_AUTOUPDATER=1`.

## hermes-agent-shell: Hermes venv is PVC-resident, seeded from a relocatable image seed (frank#496)

The `agent` user (uid 1000) in `hermes-agent-shell` cannot patch image-baked
files: the pod is `runAsNonRoot` + `allowPrivilegeEscalation: false` +
`capabilities.drop: ["ALL"]`, and `fsGroup: 1000` only re-groups *mounted
volumes*, never image layers. The old image baked the Hermes venv `root:root`
at `/opt/hermes-agent`, so maintaining Hermes in-pod (`hermes update`,
hot-patching `site-packages`) was impossible — the frank#496 incident.

**Design (image `agent-images@83bdab4`+):**

- The image bakes a **relocatable** seed venv at `/opt/hermes-agent`
  (`uv venv --relocatable` — console scripts get a `#!/bin/sh` polyglot
  shebang that re-execs python by *relative* path, so the venv runs from any
  directory after a copy). It is a read-only build artifact, NOT the live
  runtime. The auto-continue patch (below) is `git apply`'d into it at build,
  and `/opt/hermes-agent/.seed-version` is stamped `<HERMES_VERSION>+autocontinueN`.
- On first boot, `cont-init.d/35-hermes-venv-seed` (runs as uid 1000, before
  `40-shell-inventory`) `cp -a`'s the seed onto the `/home/agent` PVC at
  **`/home/agent/.local/opt/hermes-agent`** — the **live** venv, uid-1000-owned
  and writable. The launcher `/usr/local/bin/hermes` points at the PVC venv.
  In-pod patches / `hermes update` now persist across pod restarts.
- **Version-gated re-seed:** the hook compares `$SEED/.seed-version` vs the live
  marker. Mismatch (first boot, or an image/Hermes bump) → replace the live
  venv (superseding any in-pod patches with the new image's). Match → no-op,
  **preserving** in-pod hot-patches. So an image bump cleanly rolls forward;
  a plain restart keeps the operator's edits.
- The venv cannot be baked directly at the PVC path — the PVC mount at
  `/home/agent` **shadows** anything baked under it (see the "PVC mounts hide
  image-baked files" gotcha above).

**Manual re-seed:** the hook's shebang is `#!/command/with-contenv bash` (s6
execline wrapper, only resolves inside supervised cont-init). To re-run it by
hand, invoke via bash — a bare `docker exec`/`kubectl exec
.../35-hermes-venv-seed` hits `execlineb: fatal: unable to exec ifelse` (exit
127) because the execline env isn't set up:

```bash
kubectl exec -n hermes-agent-shell deploy/hermes-agent-shell -- \
  bash /etc/cont-init.d/35-hermes-venv-seed
```

**Auto-continue patch (baked):** `agent-images/hermes-agent-shell/patches/hermes-autocontinue-chat-completions.patch`
widens one gate in Hermes' `agent/conversation_loop.py`. Hermes v0.15.2 ships a
countermeasure for the "announce-only turn" failure (a planning/ack message
with `finish_reason=stop` and no tool call — endemic to `qwen36-a3b` at ~16k
ctx): it injects `[System: Continue now. Execute the required tool calls…]` and
loops. But it was gated on `api_mode == "codex_responses"`, so it never fired
on Frank's OpenAI-compatible LiteLLM path (`api_mode == "chat_completions"`,
the `determine_api_mode` default for a custom provider on
`http://litellm.litellm.svc:4000/v1`). The patch widens the gate to
`in ("codex_responses", "chat_completions")`; the detection heuristic
(`looks_like_codex_intermediate_ack`) is provider-agnostic. Applied at build
with `git apply` (zero fuzz → the build fails if the hunk drifts on a
`HERMES_VERSION` bump; refresh the patch then, and bump the `+autocontinueN`
seed-version suffix so live pods re-seed).

## hermes-agent-shell Hindsight sidecar: pod-level `fsGroup` re-loosens PGDATA on every remount

The Hindsight sidecar runs Postgres on its own Longhorn PVC at `/opt/hindsight/pgdata`. A pod recreate/remount re-applies the pod-level `fsGroup: 1000` across that volume (default `fsGroupChangePolicy: Always`), re-loosening PGDATA to group-rwx — and Postgres refuses to start (`data directory … has group or world access`; it requires `0700`).

**Nasty because first boot hides it**: `fsGroup` runs on the *empty* volume, then `initdb` creates PGDATA at `0700` afterwards — so it looks fine. The **second** boot re-loosens the now-populated dir and breaks.

Fixed image-side: the sidecar runs `chmod 700 $PGDATA` on every boot before Postgres starts (do the same on an old data dir before a migration `pg_dump`). Belt-and-braces on the pod securityContext: `fsGroupChangePolicy: OnRootMismatch` skips the re-walk once the volume root already matches. Supersedes the old single-container `~/.local/pgsql` form (frank#601).

## A stock Postgres image under strict non-root: `PGDATA` must be a SUBDIRECTORY of the mount (gbrain sidecar, 2026-08-03)

frank#759 added a fourth container to `hermes-agent-shell` — `gbrain`, a
retrieval store on stock `pgvector/pgvector:0.8.6-pg18` — under the same strict
posture the `ssh` and `hindsight` sidecars run: `runAsUser`/`runAsGroup` 1000,
`runAsNonRoot: true`, `allowPrivilegeEscalation: false`,
`capabilities.drop: [ALL]`, on a Longhorn PVC under a pod-level `fsGroup: 1000`.

**It works — and the single reason it works is one line of env.** `PGDATA` is
`/opt/gbrain/pgdata`, a *subdirectory* of the `/opt/gbrain` mount, never the
mount root.

**One mechanism explains both halves: the stock entrypoint chmods `$PGDATA` to
`0700` on every start.** `docker_create_db_directories` is called *before* the
`DATABASE_ALREADY_EXISTS` branch — i.e. on every boot, not only the first — and
its second line is:

```sh
mkdir -p "$PGDATA"
# ignore failure since there are cases where we can't chmod (and PostgreSQL might fail later anyhow …)
chmod 00700 "$PGDATA" || :
```

- **Subdirectory form:** the container *creates and owns* `pgdata`, so that
  `chmod` **succeeds**. The stock image therefore already carries — upstream, for
  free — the identical boot-time hook the `hermes-agent-shell-hindsight` image
  hand-rolls (`chmod 700 $PGDATA` before starting Postgres). There is no `chown`,
  no `supplementalGroups` hunt and no init container in the working version.
- **Mount-root form:** the same `chmod` hits `EPERM` on a root-owned directory
  and is **swallowed by the `|| :`** — so nothing stops or even warns, and the
  entrypoint sails on into `initdb`, which does its own chmod and dies:
  `initdb: error: could not change permissions of directory "/opt/gbrain": Operation not permitted`.
  (Had it got past that, the postmaster's own check would have refused a data
  directory wider than `0750` — `data directory "…" has group or world access`.)

Reproduced 2026-08-03 against the pinned digest, mirroring the pod: `docker run
--user 1000:1000 --cap-drop ALL` on a volume root `chown 0:1000 && chmod 2775`,
`trust` auth, `-c listen_addresses=127.0.0.1 -c port=5434`, an initdb.d script.
First boot created `PGDATA` as `drwx------ 1000:1000` and answered `pg_isready`
in 3 s; `chmod 2770` on that populated directory (simulating the `fsGroup`
re-walk) followed by a restart came back **`drwx------` again**, `pg_isready` in
1 s — the entrypoint had put it back. The mount-root variant exited 1 with the
error above. The earlier design gate additionally built an `hnsw` index and
verified the extension. Both `apps/vk-remote` and the `hindsight` sidecar had
used the subdirectory form for a long time with no recorded reason; this is the
reason.

**The volume root is `2775`, not `0775`.** The kubelet's `SetVolumeOwnership`
ORs the setgid bit into directories (`mask |= os.ModeSetgid`) alongside the
group `rwx`, and changes only the group (`Lchown(-1, fsGroup)`) — so the root
lands at `root:1000 drwxrwsr-x`. Do **not** attribute the created subdirectory's
gid to that setgid bit: measured both ways, `mkdir` under a `2775` parent and
under a `0775` parent both produce a gid-1000 directory here, because the
container's own `runAsGroup: 1000` already makes its egid 1000. The setgid bit
would only become load-bearing for a container whose *primary* gid differed and
which got 1000 as a supplemental group via `fsGroup`.

**No `-k /tmp` needed — do not copy that flag forward.** The
`hermes-agent-shell-hindsight` image passes a socket-directory flag, and it is
tempting to inherit it into any new Postgres sidecar. The official Postgres
image (which `pgvector/pgvector` is built on) ships `/var/run/postgresql` at
mode `3777` for exactly the arbitrary-uid case, so an unprivileged uid can
create its socket there unaided. Verified in the same gate; one fewer flag.

**`fsGroupChangePolicy: OnRootMismatch` is NOT what protects `gbrain` on the
second boot — the entrypoint is.** An earlier version of this entry said the
opposite, reasoning that a stock image "has no boot-time chmod hook" and that
the policy was therefore the only thing standing between a re-walk and a
refusing Postgres. That premise is false, as the reproduction above shows: the
hook exists upstream and runs on every start. The pod-level policy in
`deployment.yaml` was added for Hindsight's sake and stays — it is correct, it
costs nothing, and skipping a recursive re-walk of a growing database directory
is worth having — but for `gbrain` it is defence-in-depth, exactly as it is for
Hindsight. Getting this backwards matters practically: it points a future
debugger at the pod `securityContext` when the thing that would actually break
`gbrain` is a `command:` override that bypasses `docker-entrypoint.sh`
(guarded in `scripts/tests/test_hermes_gbrain_sidecar.py`) or a `PGDATA` moved
to the mount root.

If `gbrain` ever does come back from a restart logging `data directory … has
group or world access`, the one-shot recovery is
`kubectl -n hermes-agent-shell exec deploy/hermes-agent-shell -c gbrain -- chmod 700 /opt/gbrain/pgdata`
(the container runs as the directory's owning uid, so it can) — and the question
to ask next is what stopped the entrypoint from running.

Two more things that travel with this shape:

- **Probes are `exec` + `pg_isready`, never `tcpSocket`/`httpGet`.** The server
  binds `127.0.0.1` only and the kubelet dials the *pod IP*; the `hindsight`
  container spent 37 restarts proving that. Port is 5434 because 5433 is
  Hindsight's Postgres and all four containers share one network namespace.
  There is no `containerPort` either — nothing off-pod can reach this.
- **`/docker-entrypoint-initdb.d` is first-boot-only.** The
  `CREATE EXTENSION vector` ConfigMap is read *only* when the entrypoint has to
  initialise an empty `PGDATA`; on an initialised volume, editing it changes
  nothing while ArgoCD reports Synced and the new SQL sits visibly on disk
  inside the pod. Later extension/schema changes are `psql` work. That is also
  why the app's exemption in `scripts/tests/test_config_reaches_the_process.py`
  is *correct* for this mount rather than merely tolerated: no rolling mechanism
  could deliver a change to a file the process never re-reads.

Guard: `scripts/tests/test_hermes_gbrain_sidecar.py`. It asserts the
PGDATA/mount **relationship** read back off the manifest (rename the mount and
the test follows; point PGDATA at the root or off the volume and it fails) and
derives the probe port from the server's own `-c port=` arg, so a probe/server
drift fails whichever side moved.

## Agent GitHub auth: rotating App installation token — git helper + gh wrapper, not a PAT (2026-06-08)

The secure-agent-pod (retired 2026-11; the lessons carry to the remaining shells) authenticated to GitHub with a short-lived **GitHub App
installation token** (App `derio-fr-automation`), not a personal access token.
ESO's `GithubAccessToken` ClusterGenerator mints a ~1 h token; an ExternalSecret
writes it to the `agent-github-token` Secret, mounted as a **live-updated volume**
at `/var/run/github/token` (kubelet refreshes the file as ESO rotates it; the App
private key never reaches the pod). This replaced the `clawdia-ai-assistant`
org-owner PAT, which was then demoted to member + revoked.

Two consumers, two shims — both read the mounted token file:

- **git** — the `~/.gitconfig` credential helper (baked at `/opt/gitconfig`,
  seeded to the PVC on first boot, upgraded in place by `02-credential-migrate`).
  username is `x-access-token` (the App-token convention; also accepted with a
  PAT). It MUST read the token with `$(cat "$t")`: **git runs credential helpers
  via `/bin/sh` = dash**, where the bash-only `$(< file)` read shortcut yields an
  EMPTY string → `password=` → GitHub rejects auth on PRIVATE repos with
  *"Invalid username or token. Password authentication is not supported for Git
  operations."* PUBLIC repos read with no auth and **mask** the bug — so a
  public-repo check is a false pass. **Always verify against a private repo.**

- **gh** — the `/usr/local/bin/gh` wrapper (ahead of the apt `/usr/bin/gh` in
  PATH) injects the current token per call:
  `if [ -r /var/run/github/token ]; then exec env GH_TOKEN="$(cat /var/run/github/token)" /usr/bin/gh "$@"; fi`.
  Needed because App tokens **rotate** (a long-lived process's captured env token
  goes stale) and gh otherwise falls back to a stale value or the revoked
  `~/.config/gh/hosts.yml` PAT → *"Bad credentials"* (the fr-bridge's GraphQL
  plan-discovery surfaced this). App tokens also lack **user-context**:
  `gh auth status` / `gh api user` report "invalid", but repo/issue/PR/GraphQL
  ops (what `fr apply` + the bridge need) work fine.

### Two traps that masked/broke this

1. **`gh auth setup-git` host override.** A past `gh auth setup-git` leaves
   `credential.https://github.com.helper = !/usr/bin/gh auth git-credential` on
   the PVC. Git makes the **host-specific** helper win for github.com (an empty
   `credential.https://github.com.helper=` line first RESETS the list), so the
   generic App-token helper is ignored and git asks gh for the password — getting
   gh's stored (revoked) token → 401. `02-credential-migrate` now re-seeds
   `/opt/gitconfig` (which has no host override) whenever it finds
   `gh auth git-credential` in the PVC gitconfig.
2. **Per-repo + per-org install coverage.** An installation token only covers
   the repos added to the App install, in that org. Repos not in the install 404
   ("Repository not found"); repos in another org aren't covered at all. The
   fr-bridge tracks repos across orgs, so each needs coverage (add to the install)
   or its own App/token — or drop it from the bridge's repo list.

### HISTORICAL (retired 2026-11): Recovery — live stopgap before the fixed image rolls

Durable fix is in `agent-images` (gitconfig `$(cat)`, the gh wrapper,
`02-credential-migrate` upgrades). To patch a running pod immediately
(`/usr/local/bin` is root-owned, so write the gh wrapper to `~/.local/bin`, which
is first in PATH):

```bash
kubectl -n secure-agent-pod exec -i deploy/secure-agent-pod -c kali -- bash -s <<'EOF'
git config --global --unset-all 'credential.https://github.com.helper' 2>/dev/null || true
git config --global credential.helper '!f() { for t in /var/run/github/token /run/s6/basedir/env/GITHUB_TOKEN; do [ -r "$t" ] || continue; echo username=x-access-token; printf "password=%s\n" "$(cat "$t")"; return; done; }; f'
mkdir -p "$HOME/.local/bin"
cat > "$HOME/.local/bin/gh" <<'WRAP'
#!/bin/sh
_tok="${GH_APP_TOKEN_FILE:-/var/run/github/token}"; _real="${GH_REAL_BIN:-/usr/bin/gh}"
if [ -r "$_tok" ]; then exec env GH_TOKEN="$(cat "$_tok")" "$_real" "$@"; fi
exec "$_real" "$@"
WRAP
chmod +x "$HOME/.local/bin/gh"
EOF
```

Verify against a PRIVATE repo (public ones false-pass):
`git ls-remote https://github.com/derio-net/willikins HEAD` and
`gh api graphql -f query='{repository(owner:"derio-net",name:"willikins"){name}}'`.

The same App pattern backs other CI on the cluster via per-app `GithubAccessToken`
generators (e.g. tekton mirror pipelines for a separate org), with the key in the
consuming namespace — see `storage-secrets-ssa.md` for the generator gotcha.

## agent-images bump PR body rendering (best-effort enrichment)

The agent-images bump PR body is rendered by `scripts/render_bump_body.py`, called from `agent-images-bump.yml`. It lists the upstream `agent-images` PR(s) in the `old…new` SHA range with a one-line summary each.

Enrichment is **best-effort** — any `gh api` failure (or a missing pre-bump pin) falls back to the legacy two-line body, so the bump PR always opens even when enrichment can't run. The "what changed" filter mirrors agent-images `build.yaml`'s `paths-ignore: docs/**` (docs-only upstream PRs trigger no rebuild, so they're excluded from the list — showing them would imply a rebuild that didn't happen).

Summary + title come from the **squash commit body** (GitHub copies the PR description there). A subject's `(#NN)` may reference an **issue**, not a PR — e.g. `8606edf` → issue #88, not PR #88 — so refs link to `.../issues/NN` (canonical; GitHub redirects to the PR when it is one) rather than hard-coding `/pull/NN`, which would 404 on an issue-numbered subject.

## `AGENT_IMAGES` allowlist — bump workflow image coverage

The bump workflow originally covered images via a **hardcoded per-file `sed` list**, which silently skipped any app pinning an agent-image not on it. `alert-agent`, `n8n-01`, and `hermes-agent-shell` all went stale this way — never auto-bumped since they were added, because nobody remembered to add them to the list.

Fixed by generalizing to an **`AGENT_IMAGES` allowlist looped over all of `apps/`** — every image rides the same agent-images SHA except `vk-remote` (its own short-tag build). A post-bump **"Verify coverage" step** fails the workflow loudly if any 40-hex `ghcr.io/derio-net/*` pin under `apps/` wasn't bumped to the new SHA (`blog` is frank-built, excepted).

Adding a new agent-image to the build matrix means adding its name to `AGENT_IMAGES` — `scripts/tests/test_agent_images_bump_coverage.py` guards the allowlist locally (frank#570).

## shell-inventory npm-global dist-tag guard → reinstall-every-boot → `ENOTEMPTY` deadlock on the PVC

**Incident 2026-06-06 → 2026-06-15 (ruflo-shell).** Telegram fired
`ruflo-shell: 1 install(s) failed on boot — npm i -g claude-flow@alpha` on
*every* pod restart for ~9 days before it was investigated.

### Two bugs, one symptom

The Layer-2 inventory reconciler (`/usr/local/lib/<shell>/install-inventory.sh`,
run by `cont-init.d/40-shell-inventory`) installs declared npm-global packages
and is meant to **skip ones already present at any version**. The guard was:

```bash
if npm ls -g "$pkg" --depth=0 >/dev/null 2>&1; then   # $pkg = "claude-flow@alpha"
```

**Bug A — the guard never matches a dist-tagged spec.** It passed the *full*
spec, including the `@alpha` dist-tag, to `npm ls`. `npm ls` can't resolve a
dist-tag locally, so it exits non-zero even when the package IS installed:

```
npm ls -g claude-flow@alpha   → exit 1   (guard fails → install attempted)
npm ls -g claude-flow         → exit 0
npm ls -g @openai/codex       → exit 0   (scoped NAME, not a version selector — skipped fine)
```

So `claude-flow` was the only package that re-ran `npm i -g` on every boot
(codex and the scoped `@anthropic-ai/...` entries skip correctly). This alone
silently auto-pulls a new alpha on every bounce — contradicting the inventory
ConfigMap's own comment that "pod bounces don't auto-pull new alphas."

**Bug B — the reinstall deadlocks on a stale npm retired dir.** npm replaces a
global package by renaming the old dir to a hidden *retired* path
`.{name}-{hash}`, installing the new one, then deleting the retired dir. **That
hash is deterministic per install path** — so the retired name is *stable*
across runs. An interrupted reinstall (pod killed mid-install) left
`.claude-flow-ufsFGjVA` behind, non-empty. Every later install then tried to
rename the live `claude-flow` onto that same already-occupied name →
`ENOTEMPTY: directory not empty, rename 'claude-flow' -> '.claude-flow-ufsFGjVA'`
→ abort. Permanent, because the mise node tree lives under
`/home/agent/.local/share/mise/...` = the **home PVC**, so the orphan survives
restarts (an image-baked node tree would reset every boot).

Diagnostic tell: the orphan and the failing rename target share the *same* hash
suffix. `npm ls -g claude-flow` (bare) exits 0 and looks healthy — the breakage
is only visible by listing the `node_modules` dir and seeing the `.claude-flow-*`
sibling, or by running the guard's exact tagged command.

### Recovery (live, wedged PVC)

```bash
# cd to repo root first (relative KUBECONFIG), then source .env
P=$(kubectl get pod -n ruflo-system -l app=ruflo -o name | head -1 | cut -d/ -f2)
D=/home/agent/.local/share/mise/installs/node/20.20.2/lib/node_modules
# Remove ONLY the stale retired dir (explicit name — never a wildcard, never the real `claude-flow`):
kubectl exec "$P" -c ruflo-shell -n ruflo-system -- sh -c "rm -rf $D/.claude-flow-<hash>"
# Re-run the reconcile and confirm failed=0:
kubectl exec "$P" -c ruflo-shell -n ruflo-system -- sh -lc '/usr/local/lib/ruflo-shell/install-inventory.sh' \
  | grep -E 'claude-flow|summary'
# Expect: ✓ npm i -g claude-flow@alpha  /  === summary: ... failed=0 ===  /  MOTD warning clears.
```

### Durable fix (agent-images#124)

Derive the bare package **name** before the presence check — strip a trailing
`@version`/`@tag`, preserving a leading `@scope` — and `npm ls -g "$name"`;
install still uses the full `$pkg`:

```bash
name="$pkg"
[[ "${pkg#@}" == *@* ]] && name="${pkg%@*}"
if npm ls -g "$name" --depth=0 >/dev/null 2>&1; then ...
```

`claude-flow@alpha`→`claude-flow`, `@openai/codex`→`@openai/codex`,
`@scope/pkg@1.2.3`→`@scope/pkg`. Applied to all 5 shell images (ruflo, hermes,
multi-agent, infra, paperclip — identical guard) with a bats regression in
`hermes-agent-shell/tests/test_install_inventory.bats`. Lands in the cluster on
the next ruflo image bump in `frank`.

## Driving claude inside a multi-agent-shell agent (alert-agent saga, 2026-06-18)

The agentic alert-agent's "DMs aren't answered" was **seven stacked root causes**, each
masking the next. The durable, reusable lessons (not the per-incident details):

- **Agent instructions must be a file the harness auto-loads — NOT `SKILL.md`.** claude Code
  auto-loads **`CLAUDE.md` only** (cwd + `~/.claude/CLAUDE.md`); it never reads a file named
  `SKILL.md`. codex/opencode/antigravity/pi read **`AGENTS.md`** (the agents.md standard);
  Copilot reads `.github/copilot-instructions.md`; **not** `GEMINI.md` (antigravity uses
  AGENTS.md). A deployment mounting agent instructions at `~/SKILL.md` loads them into NOTHING —
  on a free-text turn the model has no tools/boundary and fumbles (reaches for `kubectl`,
  times out). Provide a canonical **`AGENTS.md`** + a `CLAUDE.md`; multi-agent-shell's
  `cont-init.d/46-agent-instructions` fans `~/AGENTS.md` out to the per-harness filenames
  (idempotent, fail-open, never clobbers a real mounted file; `AGENT_INSTRUCTION_LINKS`-overridable).
- **The non-login s6 driver's PATH must track `$AGENT_HOME`.** `base/Dockerfile` hardcodes
  `PATH=/home/claude/.local/bin:…`; `agent-shell-base` overrode HOME/AGENT_HOME to `/home/agent`
  but (until #132) NOT PATH — so the agent-session driver (launches `claude` via tmux with the
  baked PATH, not a login shell, so the profile.d `~/.local/bin` shim doesn't apply) resolved the
  npm `/usr/bin/claude`, not the PV-native build → `Auto-update failed: no write permission to npm
  prefix` forever. agent-shell-base now re-sets `PATH=${AGENT_HOME}/.local/bin:…`.
- **Native claude install is memory-safe-curl, never `claude install`** (the latter buffers ~4 GiB
  → `exit 137` on a memory-capped pod). Baked at `cont-init.d/45-native-harnesses`
  (`install-native-harness.sh`, idempotent/fail-open). The native **auto-updater** uses the same
  ~4.2 GiB path → the agent container needs **≥8 Gi** (alert-agent raised 3→8, frank#575).
- **`claude --session-id <uuid>` REJECTS a session left "in use" by a HARD kill** (`Error: Session
  ID … is already in use`, exit 1) — a graceful SIGTERM (normal pod stop) releases it, an **OOM
  SIGKILL does not**. `claude --resume <uuid>` recovers the stuck session. The driver picks by
  transcript existence: glob `~/.claude/projects/*/<uuid>.jsonl` → exists ⇒ `--resume`, else
  `--session-id` (so `--resume`-on-missing never picker-hangs). The "in use" marker lives in the
  jsonl/store, not a lockfile, and survives the process.
- **claude's MOTD auth check / credential path is `~/.claude/.credentials.json`** (leading dot).
  A check for `credentials.json` (no dot) always reads "✗ not logged in" despite valid auth.
- **A thorough chat answer can take ~5 min** (claude sweeping every probe). Don't cap an
  interactive DM at 2 min: with threaded turns (per-session lock) a long turn doesn't block the
  consumer, so the bridge uses `DM_TIMEOUT_S=600`; pair with a SKILL "answer fast/focused, lead
  with the pre-computed facts" nudge so most answers finish in well under a minute.

## Upstream version pins in agent-images (2026-07-23 sweep)

Nothing watched the version pins in `derio-net/agent-images`, so between
hand-measurements every one of them drifted untracked. The first full
measurement (2026-07-23) found one pin actively wrong and several multi-release
gaps. What follows is what that measurement taught, not a changelog.

### talosctl must track the cluster, and "latest" is the wrong fix

The shells shipped `talosctl v1.9.5` against a cluster running **Talos v1.12.6**
on all seven nodes — three minor versions of skew, where Talos supports only
±1. There was no alert and no symptom: an out-of-support client mostly works
until a call hits API drift, and then fails in a way that reads like a cluster
problem rather than a client problem.

The obvious fix is the wrong one. Upstream latest was `v1.13.7`; pinning there
puts the client *ahead* of the nodes and re-creates the same drift the moment
the cluster lags. **The target is the cluster's version.**

- `LAST_MEASURED_CLUSTER_TALOS` in `scripts/version_audit.py` (agent-images) is
  the single source of truth.
- `scripts/tests/test_talosctl_pin_parity.py` enforces two things: that
  `infra-shell` and `kali` pin the *same* value (they can silently drift apart —
  nothing made them move together), and that both equal that constant.
- **After a cluster Talos upgrade:** update the constant; the test then names
  the Dockerfiles still needing the bump.

Same exposure with a wider tolerance: `kubectl` in `infra-shell`/`kali` is
fetched from `dl.k8s.io/release/stable.txt` — always latest, unpinned. It is
within ±1 of the cluster's v1.35.3 today by luck, not by design.

`omnictl` has the same shape and a harder problem: it must track the running
**Omni server**, whose version is *not recorded in this repo* (it lives in an
`omni.env` on the Omni host; `omni/omni/compose.yaml` only interpolates
`${OMNI_IMG_TAG}`). The audit reports it `unknown` rather than guessing — a
wrong omnictl is worse than an old one, because it is the client for the one
control plane you need during a recovery.

### agent-images CI does not build pull requests

`build.yaml` triggers on **push to `main` only** (`paths-ignore: docs/**`),
`workflow_dispatch` and `repository_dispatch` — **never `pull_request`**. Two
consequences that have to be internalised together:

1. A bump PR shows a green checkmark and has built *nothing*.
2. Pushing the feature branch does not build it either, because the push
   trigger is branch-restricted.

```bash
gh workflow run build.yaml --ref <branch>    # the ONLY way to exercise a branch
gh run watch
```

The per-image `smoke-test-*` jobs it runs assert `/init` boots under a
K8s-equivalent securityContext — precisely the failure an s6 or Node bump
causes. They are the control that makes those bumps acceptable at all.

### A Hermes bump can miss the pod entirely

The Hermes venv is built as a relocatable seed at `/opt/hermes-agent` and copied
onto the `/home/agent` PVC on first boot, gated by a `.seed-version` marker
(frank#496). `cont-init.d/35-hermes-venv-seed` re-seeds only when the seed's
marker differs from the live one.

So **the image is not the evidence**. An image shipping 0.19.0 and a pod serving
0.15.2 is a perfectly healthy-looking state: pod Ready, ArgoCD Synced, nothing
red. Verify with `hermes --version` **inside the running pod**.

The marker must stay derived from `${HERMES_VERSION}` — a literal would freeze
every existing PVC at whatever it seeded first. Guarded by
`scripts/tests/test_hermes_seed_marker.py` in agent-images.

Also remember `config.yaml` is PVC state (manual-op `orch-hermes-config-provider`):
the provider **mapping** (model-string prefixes do NOT pin the provider) and the
`context_length` overrides must equal live reality, or the compressor engages
against a wrong boundary and poisons the session.

**The calver/semver trap.** `hermes-agent` publishes **calver** git and Docker
tags but **semver** on PyPI:

| git / Docker tag | PyPI version |
|---|---|
| `v2026.5.29.2` | 0.15.2 |
| `v2026.7.7.2`  | 0.18.2 |
| `v2026.7.20`   | 0.19.0 |

Because the two pins look like different products, nothing surfaced that
`hermes-agent-shell` (PyPI 0.15.2) and `hermes-agent-shell-ssh` (Docker
`v2026.7.7.2`) — two containers in the **same pod** — were running upstream
releases seven weeks apart. Both now land on `v2026.7.20`. When bumping one,
map it through this table and check the other.

### Hermes 0.19.0 retired a local patch — and moved the behaviour into config

The 2026-07-23 branch build failed on `hermes-agent-shell` with
`patch failed: agent/conversation_loop.py:4180 ... patch does not apply`. That was
a **third** local patch (`hermes-autocontinue-chat-completions.patch`) that the
sweep's risk assessment had not inventoried — it had covered the seed marker and
the config schema, but not the patch set.

The `git apply` is deliberately zero-fuzz precisely so this fails loudly rather
than silently no-opping. It worked as designed.

The right response was to ask *why* it no longer applies, not to rebase it:

- **0.15.2** hardcoded the "announce-only turn" countermeasure (inject
  `[System: Continue now…]`) to `api_mode == "codex_responses"`. Frank drives
  Hermes over an OpenAI-compatible LiteLLM endpoint (`api_mode
  "chat_completions"`), so it never fired — hence the local patch widening the gate.
- **0.19.0** replaced that hardcoded gate with a real config knob,
  `intent_ack_continuation` (see `agent_runtime_helpers.intent_ack_continuation_mode`),
  with four modes mirroring `tool_use_enforcement`:

  | value | resolved mode | behaviour |
  |---|---|---|
  | `"auto"` (**default**) | `codex_only` | the old hardcoded behaviour |
  | `true` / `always` / `on` | `all` | fires on **every** api_mode ← what our patch forced |
  | `false` / `never` / `off` | `off` | never continue |
  | `[list]` | `all` if a substring matches the active model | per-model |

So the patch was **obsolete, not broken**, and was dropped rather than rebased.

**The consequence is a config requirement, not a code one.** The default is
`auto`, so unless the agent `config.yaml` sets:

```yaml
agent:
  intent_ack_continuation: true
```

Hermes silently reverts to codex-only continuation on Frank's `chat_completions`
path — no error, no failed pod, just an agent that stops after an announce-only
reply. `config.yaml` is PVC state (manual-op `orch-hermes-config-provider`), so
no image change can do this for you.

The seed-marker suffix now reads `+nopatches1` — it records the local *patch set*,
which is empty.

### Measuring drift against a monorepo

`ruflo` looked like the scariest item in the sweep ("607 commits behind") and
measured as one of the safest. Two traps:

1. **GitHub's compare API caps `.files[]` at 300 entries.** A `grep` over the
   truncated list reported *zero* changes in the subtree — a confident false
   negative.
2. **`ruvnet/ruflo` is a monorepo**, and agent-images builds only
   `ruflo/src/ruvocal/`. Repo-wide commit counts say nothing about it.

Measured properly — enumerate `git/trees/<ref>:<subtree>?recursive=1` at both
refs and diff the path→blob-SHA maps — the range was **501 blobs at both refs,
no paths added or removed, exactly one changed file**. Both local patch targets
were byte-identical, so the patches still applied (proved locally with
`docker build --target source`, which runs the four post-apply `grep` guards).

The one changed file was **ADR-166 security hardening** closing a disclosed
unauthenticated RCE chain in `mcp-bridge` (deny-by-default `terminal_execute`,
loopback bind, bearer auth, CORS allowlist). It is not in our runtime stage.

Residual risk no pin controls: `package.json` was byte-identical, so its semver
ranges still resolve to whatever npm publishes **at build time**. "No source
change" never means "identical image".

### Two pin classes — read a version table with this in mind

- **Bootstrap** (`claude-code`, `codex`, `opencode`): the Dockerfile line is a
  first-boot seed only. The CLI self-updates in-pod and floats forward via the
  shell inventory's `harnesses:` key, so a nine-release gap is near-meaningless.
- **Rebuild-only** (everything else): the image rebuild is the *only* refresh
  path. This is where staleness is real.

Three things float untracked on **every** rebuild regardless: `agy` (vendor
install script, no pin, no self-update), `kubectl` (from `stable.txt`), and the
unpinned `@anthropic-ai/claude-code`. Any rebuild silently moves them.

Run the audit on demand: `cd scripts && uv run python version_audit.py`
(agent-images). It is a report, not a gate — always exits 0, and there is
deliberately no scheduled watcher opening drift PRs.

### The frank hermes-agent-shell pod has three Hermes provenances

The 2026-07-23 version sweep assumed (in its spec's image→app mapping) that the base
`hermes-agent-shell` image — the one with the PyPI venv and the `.seed-version` PVC
re-seed mechanism (frank#496) — is what runs in the cluster. **It isn't.** Live
verification found the deployed pod carries three *different* Hermes provenances, and
only one of them is a swept agent-image:

| Container | Image | Swept? |
|---|---|---|
| `hermes` (runtime agent/dashboard/API) | `docker.io/nousresearch/hermes-agent:v2026.7.7.2` — **pinned directly in the manifest** | **No** — not a `ghcr.io/derio-net/*` image, so the agent-images bump workflow never rewrites it |
| `ssh` (operator CLI sidecar) | `hermes-agent-shell-ssh`, built FROM that same upstream docker tag (v2026.7.20 in the sweep) | Yes |
| `hindsight` (memory sidecar) | `hermes-agent-shell-hindsight` | Yes |

And the base `hermes-agent-shell` image (PyPI `HERMES_VERSION`, the `.seed-version`
venv) is **built but deployed nowhere** — same status as `infra-shell`.

Consequences worth remembering:

- **A `HERMES_VERSION` (PyPI) bump changes nothing running.** It rebuilds an
  undeployed image; verify it via CI smoke, not a live pod.
- **To move the running agent's Hermes, edit the manifest's upstream docker tag**
  (`docker.io/nousresearch/hermes-agent:<tag>`), not an agent-image. That tag is
  calver — map it through the calver/semver table above.
- **The `ssh` sidecar and the `hermes` runtime can be different versions** (they were:
  v2026.7.20 vs v2026.7.7.2 after the sweep) because one is built FROM the tag and the
  other pins it directly. `hermes --version` gives a different answer per container.
- **The retired auto-continue patch (and its `intent_ack_continuation` config
  follow-up) only ever mattered for the base image.** Since that image isn't deployed,
  retiring the patch has no effect on the running agent — the runtime `hermes`
  container is upstream 0.18.2, which never carried our patch and predates the config
  knob. The config op becomes relevant only if the manifest's runtime tag is bumped to
  ≥0.19.0.

## agent-session `--resume`: a transcript stranded in a stale project dir (2026-07-23)

**Symptom.** The C&C Telegram bot answers *every* DM with `agent busy — deterministic
snapshot`, indefinitely, with a perfectly valid credential. Nothing pages: the pod is
`3/3 Running`, ArgoCD is green, `cred-expiry-check` prints `tier=ok`.

**How the session dies.** `agent-session::launch_command` picks between two launches:

```
transcript exists -> claude --resume <uuid>
no transcript     -> claude --session-id <uuid>
```

The existence test, `_session_jsonl_exists`, globs **across all project dirs**:

```python
glob.glob(os.path.join(HOME, ".claude", "projects", "*", uuid + ".jsonl"))
```

But claude resolves `--resume` **within the single project dir derived from the launch
cwd**. So a transcript sitting in some *other* project dir makes the predicate say
"resume this" and claude then say:

```
$ cd /home/agent && claude --resume 63abf571-… --permission-mode auto
No conversation found with session ID: 63abf571-b929-52a5-ba8b-5353059493e6
EXIT=1
```

claude exits 1, the pane dies, tmux tears down its last session, `wait_ready` burns its
full 30 s (`not ready after 30.0s; proceeding`), `session_send` times out, and the
bridge posts the deterministic snapshot. **Nothing self-heals** — every DM takes the
identical path forever.

**The predicate is broader than the behaviour it predicts.** That is the whole bug: a
check that exists solely to forecast what claude will do must use claude's own scoping
rule.

**What activated it.** The `-e PWD=HOME` fix in `_create_session` (the one whose long
comment explains that the s6 scandir leaked in as `$PWD`) corrected where *new*
transcripts are written — and migrated *nothing*. Any session whose transcript predates
that fix lives under `-run-s6-legacy-services-agent-session-server` while the session now
launches from `/home/agent`. The transcript became unreachable the moment the fixed image
shipped (frank's c7a80f6 sweep). A fix that changes where state lives needs a migration
for the state already there.

**Diagnosis — compare project dirs.** A working session and a wedged one differ only here:

```
wedged  -> ~/.claude/projects/-run-s6-legacy-services-agent-session-server/<uuid>.jsonl
healthy -> ~/.claude/projects/-home-agent/<uuid>.jsonl
```

Corroborating signals: `ps` in the `agent` container shows the session server up but **no
tmux server and no claude process**; `tmux ls` → `no server running`. A hand-made session
(`--session-id`, no prior transcript) launches fine, which isolates the resume path.

**Recovery — relocate, don't delete.** Copy the transcript into the project dir the launch
cwd derives:

```sh
U=<session-uuid>
cp ~/.claude/projects/-run-s6-legacy-services-agent-session-server/$U.jsonl \
   ~/.claude/projects/-home-agent/$U.jsonl
```

Verified live: the next drive returned `turn=46` — the full 45-turn history came back, and
the pane rendered the real prior alert chatter. Deleting the transcript also restores
service (it falls through to `--session-id`) but throws the conversation away; relocating
is strictly better.

**`--session-id` is safe across project dirs.** Probed live: `claude --session-id <uuid>`
starts a healthy REPL *even when* a transcript with that uuid exists in a different project
dir — claude's "Session ID already in use" guard is project-scoped too. So the durable fix
(scope the glob to the launch cwd) cannot strand a caller in a session-id collision.

**Durable fix lives in `agent-images`**, not here: `/usr/local/bin/agent-session`, baked into
`multi-agent-shell`. `_session_jsonl_exists` should glob the project dir for the launch cwd
rather than `projects/*`. Frank's `apps/n8n-01/manifests/agent-session-driver.yaml` is an
older copy of the driver that predates the resume logic — patching it fixes nothing.

**Related blind spot.** The image's login MOTD prints `✓ claude (…, age 0d)` from file
presence alone, so it reads ✓ through both this failure and the blank-token one.

## A hand-started daemon in ANY sidecar can squat another container's "loopback-only" port

**Symptom.** `hermes-agent-shell`'s `hindsight` container OOMKills repeatedly (exit 137,
22 restarts by 2026-08-27) against a 2Gi limit, while `kubectl top` shows it sitting at a
comfortable ~808Mi. It reads exactly like an undersized limit. It is not.

**Cause.** Containers in a pod share **one network namespace**. `hindsight` runs its own
PostgreSQL bound to `127.0.0.1:5433` (deliberately loopback-only — the manifest declares no
`containerPort` for it, and the probes are `exec` for the same reason). A PostgreSQL started
**by hand inside the `ssh` sidecar** had already taken that port:

```
/opt/data/home/.local/micromamba/envs/hindsight-pg-fresh/bin/postgres \
  -D /opt/data/home/.local/pgsql/hindsight-data -p 5433 -k /opt/data/home/.local/pgsql
```

PPID 1, started 2026-08-19 20:17:09 UTC, surviving every `hindsight` restart because it lives
in a different container. So `hindsight`'s supervised postgres could never bind, and s6
respawned it **~1×/second, indefinitely** — half a million PIDs in twelve hours. Each attempt
starts a postmaster that allocates shared buffers, logs
`FATAL: could not create any TCP/IP sockets`, and exits. That churn, layered on a legitimate
~800Mi baseline (torch-CPU embedder), is what reaches 2Gi and trips the OOM killer.

**The data trap.** `hindsight-api` connects by URL (`…@127.0.0.1:5433/postgres`), so it
transparently attached to the squatter and has been writing live memory data into
`/opt/data/home/.local/pgsql/hindsight-data` ever since. The container's own
`/opt/hindsight/pgdata` has been cold since 2026-08-19 20:16 (one minute before the squatter
started) and holds a July-era snapshot. **Killing the stray postgres without migrating its data
first silently reverts the agent's memory by weeks.** Dump and restore before reclaiming the
port.

**Diagnosis.** Read the container's *first* postgres log line after start. A bind failure at
t+0s means a squatter; a leak ramps. Then find the owner — the socket is in a shared namespace,
so the holder may be in a different container:

```bash
# 1. inode of the listener, from any container in the pod
kubectl -n <ns> exec <pod> -c <container> -- python3 -c "
for line in open('/proc/net/tcp').read().splitlines()[1:]:
    p = line.split()
    if p[3] == '0A':
        addr, port = p[1].split(':')
        ip = '.'.join(str(int(addr[i:i+2], 16)) for i in (6, 4, 2, 0))
        print('LISTEN %s:%d inode=%s' % (ip, int(port, 16), p[9]))"

# 2. match that inode against open fds in EVERY container of the pod
for c in <c1> <c2> <c3>; do
  kubectl -n <ns> exec <pod> -c "$c" -- sh -c '
    for p in /proc/[0-9]*; do for f in "$p"/fd/*; do
      case "$(readlink "$f" 2>/dev/null)" in *<INODE>*)
        echo "$c pid=$(basename "$p") $(tr "\0" " " < "$p/cmdline")";;
      esac; done; done 2>/dev/null'
done
```

**Fix.** Remove the stray process (after migrating its data), not the memory limit. A limit bump
is a mitigation that stops the crash loop; it does not stop the fork storm, and the sidecar's
postgres still never serves. Raising `requests` is separately justified: 512Mi was below the
container's real idle floor of ~808Mi.

**Prevention.** Never leave a hand-started service running in an agent shell — it outlives the
debugging session, is invisible to GitOps, and reconciles away nothing. Upstream, the hindsight
image's s6 `postgres` longrun should back off exponentially and give up loudly instead of
retrying forever on a fatal, non-transient bind error (see `s6 crashloop bail` above — that
5-deaths-in-60s bail evidently does not apply to this service).

## Retired incident (secure-agent-pod, 2026-11), live lesson for any `Recreate` + RWO workload: Under `Recreate` + an RWO PVC, image PULL TIME is DOWNTIME — so layer SHAPE is an availability property (2026-08-15)

The retired `secure-agent-pod` mounted an RWO PVC, so its Deployment had to be `strategy: Recreate`
(the RollingUpdate deadlock in `storage-secrets-ssa.md`). `Recreate` kills the old pod
**first**, so nothing runs until the new image finishes pulling. Every second of pull is
an outage of everything the pod hosts — including the `fr-bridge` supercronic cron.

That turned a routine `chore(agents): bump agent-images` into a **critical page on a
completely healthy cluster**. Timeline of the 2026-08-15 bump (frank#767):

| Time (UTC) | Event |
|---|---|
| 16:36:00 | last bridge tick — clean, `0 errors` |
| 16:37:08 | PR #767 merged |
| 16:37:24 | ArgoCD rolls the Deployment; `Recreate` kills the old pod |
| 16:37:55 | new pod starts pulling `secure-agent-kali` |
| 16:51 / 16:53 | `VK Issue Bridge Stale` (critical) + `Layer 18 Persistent Agent Heartbeat Stale` fire |
| **17:04:11** | **image pull completes — 26m 16s** |
| 17:06:00 | first tick of the new pod; heartbeat resumes |
| ~17:08 | both alerts self-resolve |

Both heartbeat rules threshold at `time() - willikins_heartbeat_last_success_timestamp
{job="vk_issue_bridge"} > 600` held `for: 5m`, i.e. they fire ~15 min into any gap —
**shorter than the pod's own redeploy window**, so the page was structural, not a fluke.
The 2026-08-13 bump crossed the same threshold (peak 1431s). Routine chores reliably
paged `critical`.

### The pull was not network-bound — it was one monolithic layer

The tell is a controlled comparison inside the *same* rollout, on the *same* node:

| image | changed bytes | duration | throughput |
|---|---|---|---|
| `vk-local` | 399 MB | 69 s | **5.78 MB/s** |
| `secure-agent-kali` | 2146 MB | 1576 s | **1.36 MB/s** |

gpu-1 sustained 4.3× more throughput on one image than the other, minutes apart. containerd
fetches layers **concurrently** but decompresses and unpacks each one **serially**, so a
single huge layer is a hard bottleneck that no amount of bandwidth relieves. kali shipped a
**1.56 GB layer — 67% of the image** — from one `RUN` installing `kali-tools-top10`.

Two independent defects, and the second mattered more:

- **Dead weight.** The `kali-tools-top10` metapackage hard-Depends on three tools the pod is
  structurally incapable of running: `aircrack-ng` (Wi-Fi cracking; a container has no radio),
  `burpsuite` + `openjdk-25-jre-headless` (Java Swing GUI, no display, and Community has no
  headless mode) and the `wireshark` GUI. It also never installed **`tshark`**, wireshark's
  CLI — so the image carried the unusable half and not the usable one.
- **Shape.** Even after the diet, one blob serialises the whole pull.

### The fix, and what each half bought (agent-images#159)

Replace the metapackage with an explicit member list (**Metasploit kept**), add `tshark`, and
split the single `RUN` into four. Metasploit's `mingw-w64` cross-compiler toolchain (~630 MB)
and `oracle-instantclient-basic` (206 MB) are named a layer earlier **purely to partition the
blob** — they were already entering the image as its dependencies, so image *content* is
unchanged and it degrades gracefully if that dependency set ever shifts.

Measured on the next real rollout (frank#773, 2026-08-15 19:43):

```
                      BEFORE      AFTER      change
  pull duration       1576 s      214 s      -86%   (26m16s -> 3m34s)
  throughput          1.36 MB/s   4.87 MB/s  +258%
  bytes downloaded    2146 MB     1042 MB    -51%
  largest layer       1558 MB     450 MB     -71%
  image total         2.34 GB     1.75 GB    -25%
  peak staleness      1793 s      413 s      (threshold 600 s)
  samples over 600s   10          0
  the alert           FIRED       DID NOT FIRE
```

**Bytes fell 51% but time fell 86%** — the diet alone predicts ~13 min; unblocking parallelism
bought the rest. Layer *count* went UP (45→48) while the image got smaller, which is the
intended direction: more layers is a transfer-parallelism win as long as total bytes don't
grow. "Reduce layer count" is image hygiene advice, not pull-speed advice, and here the two
pull in opposite directions.

### What to carry forward

- **413 s against a 600 s threshold is a 31% margin, not a comfortable one.** That pull
  benefited from 32 of 48 layers already being cached on gpu-1; a bump that changes the base
  lineage fetches closer to the full 1.75 GB. This made the page *unlikely*, not impossible.
- **If it pages again, the durable fix is a pre-pull, not more dieting** — an ArgoCD PreSync
  hook Job pinned to gpu-1 running the new image tag with a no-op command warms the node cache
  *before* the `Recreate` cutover, so downtime becomes seconds regardless of image size. The
  old pod stays up throughout. It composes with the layer work rather than replacing it.
- **Any `Recreate` + RWO workload has this exposure**, not just this pod. When adding one,
  ask what its outage window is and whether anything alerts inside that window.
- Related: `docs/runbooks/frank-gotchas/grafana.md` on heartbeat dead-man rules, and the
  `Recreate` entries in `storage-secrets-ssa.md`.

## `apt-cache policy` in a non-root pod reports the INSTALLED version as the candidate (2026-08-15)

Checking whether a package exists before editing a Dockerfile is the right instinct, but doing
it inside a running agent pod quietly measures the wrong thing.

The kali image ends every apt layer with `rm -rf /var/lib/apt/lists/*`, so the pod carries **no
package index**. Containers run as uid 1000, so refreshing it fails:

```
$ apt-get update
E: List directory /var/lib/apt/lists/partial is missing. - Acquire (13: Permission denied)
```

With no index, `apt-cache policy` falls back to dpkg's installed database. **Every installed
package reports its own installed version as `Candidate:`** — which looks exactly like a
successful availability check — while anything *not* installed reports `Candidate: (none)`,
which looks exactly like "not available in this distro."

That nearly produced a wrong conclusion: `tshark` showed `Candidate: (none)` and was read as
"Kali doesn't ship tshark." It does. It simply wasn't installed.

**Check the authoritative index instead** — no cluster, no pod, no mutation:

```bash
# main / contrib / non-free are all enabled by kali/Dockerfile's sources.list line
for comp in main contrib non-free; do
  curl -sL -o "$comp.gz" \
    "https://kali.download/kali/dists/kali-rolling/$comp/binary-amd64/Packages.gz"
done
python3 - <<'PY'
import gzip, glob, os
loc = {}
for f in glob.glob('*.gz'):
    comp = os.path.basename(f)[:-3]
    with gzip.open(f, 'rt', errors='replace') as fh:
        for line in fh:
            if line.startswith('Package: '):
                loc.setdefault(line[9:].strip(), []).append(comp)
for p in ['tshark', 'nmap', 'metasploit-framework']:
    print(f"{p:<24} {loc.get(p, ['ABSENT'])}")
PY
```

Two things that check catches and the in-pod one cannot:

- **`nmap` lives in `non-free`**, not `main` — Kali relicensed it under the NPSL. A component
  assumption that happens to hold for every other package silently fails for this one.
- A package that is genuinely absent is distinguishable from one that is merely uninstalled.

**General shape:** a diagnostic that returns plausible-looking data after its own setup step
failed is worse than one that errors. The `apt-get update` failure was invisible because it had
been run with output suppressed. Same family as the ArgoCD "Synced means synced to a *stale*
revision" trap and the `*.cluster.derio.net` wildcard making a DNS check vacuous — the check
runs, goes green, and measures something else. Where a negative control is cheap, run one.
