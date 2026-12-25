# Frank Gotchas — Tekton

Long-form companion to the **Tekton** section in `agents/rules/frank-gotchas.md`. The hot file has the one-liner index; this file has the full prose, recovery commands, and dated incident notes.

## `computeResources`, not `resources`

Tekton v1 Task CRD uses `computeResources` (not `resources`) for step resource requests/limits — `resources` silently fails schema validation, causing ArgoCD `ComparisonError` ("field not declared in schema") that blocks all syncs for the app. (Note: native K8s containers in CronJobs/Jobs use `resources` — this only applies to Tekton Task steps.)

## `$(tasks.status)` returns "Completed" when tasks are skipped

Tekton `$(tasks.status)` in `finally` blocks returns `"Completed"` (not `"Succeeded"`) when some tasks are skipped via `when` clauses — use `in ["Succeeded", "Completed"]` for success checks.

## PVC workspaces mount as root

Tekton PipelineRun PVC workspaces mount as root — tasks running as non-root UID need `taskRunTemplate.podTemplate.securityContext.fsGroup` set in the TriggerTemplate/PipelineRun spec.

## `runAsUser: 65534` (nobody) → `HOME=/` (read-only)

Tekton tasks with `runAsUser: 65534` get `HOME=/` from `/etc/passwd`. Since `/` is read-only, any command that writes to `$HOME` fails — including `git config --global`. Set `env: [{name: HOME, value: /tekton/home}]` explicitly on the step.

## Gitea sends `X-Gitea-Event`, not `X-GitHub-Event`

Tekton `github` ClusterInterceptor silently drops Gitea webhooks because Gitea sends `X-Gitea-Event` header instead. Use `cel` interceptor with `header.match('X-Gitea-Event', 'push')` instead.

## Gitea Actions runner: DinD needs `DOCKER_TLS_CERTDIR=""`

The `docker:dind` sidecar in `apps/gitea-runner` defaults to generating TLS certs and listening on **2376** when `DOCKER_TLS_CERTDIR` is unset. act_runner is pointed at plain-TCP `tcp://localhost:2375`, so the pair comes up "Running" while every job hangs waiting for a docker daemon that is listening one port over, TLS-only. Set `DOCKER_TLS_CERTDIR: ""` and pass `--host=tcp://0.0.0.0:2375` explicitly (guarded by `scripts/tests/test_gitea_runner_app.py`).

## Gitea Actions runner: nested Docker networks must use the pod MTU

Cilium gives the runner pod's `eth0` an MTU of 1280, but `dockerd` defaults `docker0` and every new bridge to 1500. Containers on those bridges (Molecule platforms, `docker run` without `--network host`) advertise MSS 1460. Larger server segments do not reach the pod, so TCP connects and TLS stalls until the client times out: `curl` returns `000` with `time_connect` set and `time_appconnect` 0, and `git clone` or GPG fetches time out. Small HTTP replies succeed. Some servers learn a smaller path MTU, so the first connection fails and an immediate retry succeeds; others, such as `packages.microsoft.com`, fail every time. Jobs themselves use `network: host` and were never affected.

The DinD start command reads `/sys/class/net/eth0/mtu` and passes it as `--mtu` (default bridge) and `--default-network-opt=bridge=com.docker.network.driver.mtu=<mtu>` (new bridges). It refuses to start on an unreadable value or one outside 1280–9000 (guarded by `scripts/tests/test_gitea_runner_app.py`). A network that sets its own MTU above the pod MTU still fails. To verify after a rollout, compare `docker0` and a new bridge MTU with `eth0`, then repeat a TLS request from `--network bridge`.

## Status bridge: Gitea's state vocabulary is a SUPERSET of GitHub's

GitHub's commit-status API accepts exactly `pending | success | error | failure`. Gitea's `CommitStatusState` **also** has `skipped` and `warning`. The `stoa-status-bridge` originally forwarded `body.state` verbatim on the documented assumption that the vocabularies were identical — they are not.

The failure is asymmetric and nastier than it looks, because a **commit status has no lifecycle of its own**: it is whatever the last *successful* POST said, with no timeout and nothing that reconciles it. So a skipped Gitea job produces:

1. Gitea posts `pending` at queue time → bridge forwards it → GitHub shows pending.
2. Gitea posts `skipped` when the job is gated out → bridge forwards it → GitHub **422s** (`"Validation failed: State is not included in the list"`) → `github-status` exits non-zero.
3. The pending status is never superseded. **The PR stays `UNSTABLE` forever**, and no rerun or new push clears it.

The PipelineRun failure *is* visible — but only in `tekton-pipelines`, with nothing linking it to the blocked PR. Diagnose with:

```bash
kubectl -n tekton-pipelines get pipelinerun | grep stoa-status-bridge   # Failed rows
kubectl -n tekton-pipelines logs <pod> --all-containers | grep 'HTTP 4'
```

Fixed 2026-07-22 by narrowing the vocabulary in the `gitea-status-bridge` CEL overlays (`gh_state`: `skipped`/`warning` → `success`, everything else pass-through) and binding `state` to `$(extensions.gh_state)`. The real state is kept in the description (`Gitea: skipped`) so a gated-out job never reads as a genuine green check. Guarded by `scripts/tests/test_stoa_status_bridge.py::test_bridge_maps_gitea_only_states`.

**Why the fix originally lived in the EventListener and not the Pipeline:** at incident time, `apps/root/templates/tekton-extras.yaml` still carried array-item `jqPathExpressions` on `Pipeline` (`.spec.tasks[]?…`), which under `RespectIgnoreDifferences=true` froze the whole `.spec.tasks` array — an edit to the bridge's task params would have been silently discarded while ArgoCD reported Synced (see the ArgoCD section; frank#664). That Pipeline freeze was removed on 2026-07-30 by declaring the API defaults in git, so Pipeline task-array updates now apply normally too.

**Trigger context:** the first mass `skipped` event came from the `CI_AUTHORITY` guard PRs. Skipping on the Gitea side is *correct* while the org variable is `CI_AUTHORITY=github` (the parallel-running default) — don't chase the guard, it isn't the bug. Incident writeup: `docs/fr/debugging/2026-07-22--cicd--gitea-skipped-status-stranded-on-github.md`.

Note the bridge does **not** backfill: Gitea never re-sends a status for a job that already finished, so statuses stranded before the fix must be overwritten once by hand.

## Status bridge: events are forwarded in POD order, not EVENT order (2026-10-23)

Every Gitea `status` webhook becomes its own `stoa-status-bridge` PipelineRun, and nothing orders them. For a skipped job Gitea emits `pending` and the terminal state about two seconds apart, which is well inside pod-startup jitter. On derio-homelab/homelab PR #40 (`f227d20`), `stoa-status-bridge-h68tx` (`pending`) was created at 20:18:45 and `-pcsrh` (`skipped`→`success`) at 20:18:47. **Both completed at 20:18:52, and the pending POST landed last.** GitHub gave both the same `created_at` (20:18:50Z). The current status is the higher id, here the stale `pending`. The check read pending forever, and `layer-25-delivery-overdue` (kind=status) fired from the next `ci-delivery-check` run on. The checker was right; this is not a false positive.

Tell it apart from a lost delivery: GitHub **has** the terminal status, but on the same second as a pending with a higher id:

```bash
gh api "repos/<owner>/<repo>/commits/<sha>/statuses" --jq '.[]|[.id,.created_at,.context,.state,.description]|@tsv'
kubectl -n tekton-pipelines get pipelinerun -l triggers.tekton.dev/trigger=gitea-status-bridge -o json \
  | jq -r '.items[]|select(any(.spec.params[];.name=="revision" and .value=="<sha>"))|[.metadata.name,.metadata.creationTimestamp,.status.completionTime,(.spec.params[]|select(.name=="state").value)]|@tsv'
```

Fix: the bridge now runs a `current-state` guard ahead of `forward`. For a `pending` event it reads Gitea's combined status (`/commits/<sha>/status`, one entry per context, state under `status`). If that context has already moved past pending, it drops the event, because the terminal event's own run carries the truth. Terminal states are never suppressed, and a re-run still forwards its pending (pending is current again). A failed Gitea read forwards as before. The guard deliberately has no `when`: a task that consumes a **skipped** task's result is skipped too, so gating the guard on state would silently stop every terminal status. Residual window: a pending run that reads Gitea before the terminal status is written can still lose the race, but only if the terminal run then starts a pod and POSTs inside the guard's read→POST gap. Statuses stranded before the fix (or by that residual) are repaired with `scripts/ci_status_backfill.py`. Guard: `scripts/tests/test_stoa_status_bridge.py`.

**Addendum 2026-11-23 (frank#1029): the "residual window" was a whole pod start, and it was hit.** `current-state` and `forward` were separate tasks, i.e. separate pods, so the read→POST gap included `forward`'s pod start. On 2026-11-22 (derio-net/runs-fr PR #52, `acceptance-report / pages`) the pending run's guard read Gitea at 21:41:18–28, when pending genuinely was current; its `forward` pod then took **74s**; the terminal run, created at 21:41:52, posted at 21:42:07, and the stale pending posted at 21:42:41. The guard answered correctly for the moment it asked; the moment was just too far from the write. Fix: the check and the POST are now two **steps** of ONE task (`forward`), and the POST lives in the `github-status-report` StepAction (`apps/tekton/tasks/github-status-report.yaml`), which the `github-status` Task also `ref`s with no guard, so CI posts are unchanged. The check writes `$(results.superseded.path)` and the report step reads `/tekton/results/superseded` via `guard-file`; `true` skips, anything else posts. Steps start back-to-back in one pod, so the remaining gap is the POST's own latency, not a pod schedule. **Do not split them back into tasks:** a separate task is a separate pod, whatever its `runAfter`. Guards: `scripts/tests/test_stoa_status_bridge.py::test_check_and_post_run_in_one_pod`, `scripts/tests/test_github_status_report_guard.py`.

## `CI_AUTHORITY` is two variables, one per forge

The parallel-running guard on the stoa mirrors is a job-level condition:

```yaml
if: (vars.CI_AUTHORITY || 'github') == (github.server_url == 'https://github.com' && 'github' || 'gitea')
```

The design note says cutover is *"flip one variable, not edit five repos again"* — true **per forge**, and easy to misread as one variable overall. `vars.CI_AUTHORITY` resolves in the **forge that is running the workflow**, and Gitea and GitHub have entirely separate Actions-variable namespaces. Setting only Gitea's leaves GitHub's unset, which falls back to `'github'` — so **both** sides consider themselves authoritative and both run.

A real cutover is therefore two writes:

- **Gitea** — org variable, settable via API with the admin creds in secret `gitea-secrets` (ns `gitea`, keys `username`/`password`):
  ```bash
  curl -X PUT -u "$GU:$GP" -H 'Content-Type: application/json' -d '{"value":"gitea"}' \
    http://gitea-http.gitea.svc.cluster.local:3000/api/v1/orgs/agentic-stoa/actions/variables/CI_AUTHORITY
  ```
  (HTTP 204; the `tekton-bot` token is **not** enough — it lacks `read:organization`.)
- **GitHub** — **must be REPO-level, not org-level.** The `agentic-stoa` GitHub plan does not allow *organization* variables to be used by **private** repos (`"Organization variables cannot be used by private repositories with your plan"`), and every mirror is private — so the single org-level lever the migration plan assumed **does not exist on this plan**. *Repository* variables are not plan-gated and work fine; it is 5 writes instead of 1. Needs repo `admin`: the personal account has it, the `clawdia` token does not (`permissions.admin=false`).
  ```bash
  for r in second-brain cnc-fr cnc-frd cnc-fru hermes-brain; do
    gh api -X POST "/repos/agentic-stoa/$r/actions/variables" -f name=CI_AUTHORITY -f value=gitea
  done
  ```

Symptom of doing only the Gitea half: Gitea jobs run and report correctly, while GitHub jobs *also* run — visible as `failure` check runs rather than `skipped` ones. Both halves flipped to `gitea` on 2026-07-22 (proven on `cnc-fru#36` sha `aac669d1`: GitHub `test`/`e2e`/`smoke` all `skipped`). **Reversing in August needs both halves too** — delete the 5 repo variables *and* set the Gitea org variable back to `github`, or you land in the mirror-image split.

Unrelated to the variable but adjacent: `release.yml` in `cnc-frd` and `cnc-fru` carries **no** `CI_AUTHORITY` guard at all, so it is unaffected by either side of the flip. Every other workflow across the 5 mirrors is fully guarded.

Manual op: `cicd-stoa-ci-authority-cutover`.

## Gitea Actions runner: job containers are DinD SIBLINGS, not its host

Workflows written for GitHub-hosted runners assume the job and the Docker daemon share one machine. On `act_runner` + DinD they do not — the job is a container created *on* the daemon — so **both** affordances are missing and every `docker` step fails ~5s in:

```
ERROR: failed to connect to the docker API at unix:///var/run/docker.sock
       dial unix /var/run/docker.sock: connect: no such file or directory
```

1. **The daemon.** act_runner only mounts the docker host into job containers when it is a **unix socket** (its own `generate-config` doc: `"-"` means *"the docker host won't be mounted to the job containers"*). Ours is TCP, so the job gets no `DOCKER_HOST` at all and the CLI falls back to the non-existent socket. `docker_host: tcp://localhost:2375` is still correct **for act_runner itself** — it shares the pod netns with DinD — it just never reaches the job.
2. **Published ports.** `docker run -p 8088:80` publishes on the DinD host, so the job's own `curl http://localhost:8088` misses it.

Measured on the live daemon 2026-07-22:

```
bridge  daemon localhost:2375 FAIL   published port FAIL
host    daemon localhost:2375 OK     published port OK
```

Fix — `network: host` covers both halves; `options` injects what act_runner won't:

```yaml
container:
  docker_host: "tcp://localhost:2375"
  network: "host"
  options: "-e DOCKER_HOST=tcp://localhost:2375"
```

Guarded by `scripts/tests/test_gitea_runner_app.py::test_job_containers_can_reach_the_docker_daemon`. **Trade-off:** with `capacity: 2` two concurrent docker-using jobs share one port namespace, so fixed published ports can collide — the shared daemon already collided on fixed container/network *names*, so this widens an existing hazard, not a new one. It bit: capacity is 1 since 2026-12-20 (see below).

**Why this hid for so long:** of the 14 workflows across the 5 mirrors only `cnc-fr`/`cnc-frd`/`cnc-fru` use the docker CLI. The migration's "smoke-proven" evidence ran on `second-brain`, one of the two repos that don't — so the gap only surfaced when `CI_AUTHORITY=gitea` made Gitea the sole authority. Full prose: `docs/fr/debugging/2026-07-22--cicd--gitea-job-containers-cannot-reach-dind.md`.

## Gitea Actions runner: a config edit does NOT roll the pod by itself

`act_runner` reads `/config/config.yaml` exactly **once, at boot**. Shipped as a plain ConfigMap the name never changes, so ArgoCD writes new content into a ConfigMap the running pod has already read: **the app reports Synced, the live ConfigMap holds the new config, and the runner keeps serving the old one indefinitely.** Bit on 2026-07-23 deploying frank#674 — ArgoCD was `Synced` at the merge commit and the ConfigMap carried `network: "host"`, while the runner still had the previous day's config; it only took effect after a manual `kubectl rollout restart deploy/act-runner`. Same shape as the gitea `gitea-inline-config` gotcha.

Fixed by shipping the config through Kustomize `configMapGenerator` (`apps/gitea-runner/manifests/kustomization.yaml`), which hash-suffixes the name (`act-runner-config-<hash>`) and rewrites the Deployment's volume reference — so an edit changes the **pod spec** and ArgoCD rolls it automatically. The config itself now lives at `manifests/files/config.yaml`; do not convert it back to a literal ConfigMap manifest.

That requires `prune: true` on the Application (each edit orphans the previous ConfigMap, else permanent OutOfSync). Unlike homepage — the repo's other `prune: true` app, which holds only a Deployment/Service/ConfigMaps — this app owns exactly what the repo-wide `prune: false` rule protects, so both opt out individually with `argocd.argoproj.io/sync-options: Prune=false`:

- `act-runner-data` PVC — the runner's registration identity (`/data/.runner`)
- the registration-token ExternalSecret

Guarded by `test_config_edit_rolls_the_pod` and `test_prune_is_enabled_but_stateful_resources_opt_out`.

## Re-triggering mirror CI with an empty commit is PATH-FILTER-BLIND

The quick way to re-run a mirror's CI is to push an empty commit (same tree, new sha) to the PR branch. That works only where the workflow's `push:` trigger has no `paths:` filter — an empty commit changes **zero files**, so every paths-filtered workflow correctly matches nothing and no Gitea run is created at all.

The failure mode is misleading: the branch syncs to Gitea fine, the sha is correct, the runner is healthy, and there are simply **no runs and no `gitea-actions/*` statuses** — which reads exactly like a broken mirror or a dead webhook. Chased on 2026-07-23 against `cnc-fr#94` before spotting that all three of its push workflows (`acceptance-report`, `compose-smoke`, `parity`) are paths-filtered; `cnc-fru`/`cnc-frd`/`second-brain` are not, which is why only `cnc-fr` looked broken.

Check before diagnosing anything else:

```bash
gh api repos/agentic-stoa/<repo>/commits/<sha> --jq '.files|length'   # 0 = empty commit
gh api repos/agentic-stoa/<repo>/contents/.github/workflows/<wf>.yml?ref=<branch> \
  --jq .content | base64 -d | awk '/^on:/{f=1} f{print} /^jobs:/{exit}'
```

To actually exercise a paths-filtered workflow, touch a path it matches — or merge the PR, since `main` is normally in the branch filter and the merge commit carries the real diff.

## The shared DinD daemon has no per-job isolation — two failure modes

GitHub-hosted runners give every job a **fresh VM**: an empty tool cache, an empty Docker daemon, free port and name space. Frank's `act_runner` gives every job a **container against one long-lived shared DinD daemon**. Workflows written for the former quietly depend on that freshness, and two distinct failures fall out. Both were diagnosed on cnc-frd on 2026-07-23, and both are reproducible.

### 1. Concurrent identical tool installs race the SHARED tool cache

`actions/setup-go@v6` can fail having apparently succeeded:

```
Successfully cached go to /opt/hostedtoolcache/go/1.25.7/x64
Added go to the path
Successfully set up Go version 1.25.7
/bin/sh: 1: version: not found
::error::Command failed:  version
  ❌  Failure - Main actions/setup-go@v6
```

The doubled space is the tell: the executable resolved to `''`, so act ran `sh -c " version"`. setup-go resolved, downloaded, extracted and cached Go correctly, then failed at its very last act — resolving `go` from PATH.

act mounts `/opt/hostedtoolcache` as a **volume shared by all concurrent jobs**. With `capacity: 2`, `test` (task 301) and `lint` (task 302) started five seconds apart and both installed the *same* Go 1.25.7 into that shared path. One won; the other got an unusable tree.

**It is not intermittent — it is deterministic on cold cache + concurrency**, which is exactly why it looks random. Proven by re-running with the cache warm and the same 5-second concurrency: `lint` went `failure` → **`success` in 1m26s**, no other change. Expect it to return on any tool-version bump (the first run after it is cold again); a re-run clears it because the cache is then warm.

Ruled out along the way: @v6 actions in general (`setup-node@v6`, `setup-python@v5` pass), the DinD/`network: host` work, file-derived version resolution (`test` uses the identical `go-version-file` and passed), and action fetching.

### 2. Fixed-name Docker resources leak between jobs and collide

```
Error response from daemon: network with name smoke already exists
  ❌  Failure - Main serve + healthz
```

Workflows create fixed-name resources (`docker network create smoke`, `--name pg`, `--name cncd`). On a fresh VM those names are always free. Here the daemon persists across jobs **and across repos** — cnc-fr, cnc-fru and cnc-frd all use the name `smoke` — and a job that fails skips its cleanup, so orphans accumulate.

cnc-frd's `image-smoke` removes `cncd` but never `pg` or the network, so **it can only succeed once**: the run after a success collides. Observed exactly that (`success 1m58s` → `failure 39s`), with a leftover `smoke` network and a `pg` container up 41 minutes still on the daemon.

Note this is not caused by the `network: host` change — before that fix the job died at `docker build` in 5s and never got far enough to create anything.

Inspect and clear orphans (only when no job is running):

```bash
kubectl -n gitea-runner exec deploy/act-runner -c dind -- docker ps -a --format '{{.Names}}\t{{.Status}}'
kubectl -n gitea-runner exec deploy/act-runner -c dind -- docker network ls
# safe only if `docker ps` shows no GITEA-ACTIONS-* container:
kubectl -n gitea-runner exec deploy/act-runner -c dind -- sh -c 'docker rm -f pg; docker network rm smoke'
```

`/var/lib/docker` is an emptyDir, so a runner pod restart also clears everything.

**Durable remedies:** workflow-side, use run-scoped names (`smoke-${{ github.run_id }}`) and clean up with `if: always()`; runner-side, prune orphans between jobs. **Applied 2026-12-20: `capacity: 1`**, which serialises both failure modes away at the cost of halving throughput. The trigger: kid-laptops' `security` Molecule scenario failed three runs in a row with `Error creating container: … Read timed out. (read timeout=60)`, each time while the heavy `desktop` scenario ran in the other slot on the same DinD daemon, and each failure left `security-fedora` in `Created`, which made the next run refuse with `Platform already exists`. Expect longer queue waits (the Layer 25 queue-wait alert) while a 13-shard Molecule run drains.

## Gitea Actions runner: registration is one-shot PVC state

`act_runner` registers against Gitea once and persists its identity in `/data/.runner` on the PVC. Rotating `STOA_GITEA_RUNNER_TOKEN` (or re-minting the registration token) does **NOT** re-register an already-registered runner — the token is only read when `/data/.runner` is absent. To force a fresh registration: scale the Deployment to 0, delete `/data/.runner` (or the whole PVC — the tool cache is rebuildable), scale back up. Symptom of a half-dead registration: runner pod healthy but the Gitea admin runners page shows it Offline.

## Dual-forge repos: `.github/workflows/`, and `has_actions` on new mirrors

**2026-07-25, agentic-stoa/site.** Two silent no-run traps when a repo is meant
to build on both GitHub and Frank's Gitea:

**1. Workflow path.** Gitea Actions reads **both** `.gitea/workflows/` and
`.github/workflows/`; GitHub reads only the latter. So a workflow placed in
`.gitea/workflows/` runs on Frank and is **invisible to GitHub** — no error, no
skipped check, simply nothing. Put the workflow in `.github/workflows/` and one
file serves both forges. That is what makes the `CI_AUTHORITY` guard pattern
work at all, since the same file must evaluate on both sides.

**2. `has_actions` is not retrofitted.** Instance-level `config.actions.ENABLED`
switches Actions on for the *instance*, but a repo created afterwards does not
automatically get the Actions **unit** enabled. The repo mirrors fine, pushes
land, and no workflow ever runs — with no Actions tab to hint at why:

```bash
curl -s -X PATCH http://192.168.55.209:3000/api/v1/repos/agentic-stoa/<repo> \
  -H 'Authorization: token <token>' -H 'Content-Type: application/json' \
  -d '{"has_actions": true}'
```

Idempotent; safe to re-run across every mirror. Verify by the presence of the
Actions tab in the Gitea UI before concluding a workflow is broken.

## A gitea-listener trigger has no delivery path until you add a per-repo Gitea webhook

*Discovered 2026-07-26 closing the loop on the `www.derio.net` rollout (frank#704).*

### What happened

Phase 3 of the plan added an `agentic-stoa-site-promotion` trigger to the
`gitea-listener` EventListener: on a Gitea `push` to `agentic-stoa/site` main,
fire the `site-promotion` pipeline and move the image tag onto the Hop edge.

After the merge, everything upstream of the promotion worked and the promotion
never ran:

- GitHub push → webhook `202` → `agentic-stoa-main-sync` PipelineRun `Succeeded`
- Gitea mirror advanced to the new sha (verified byte-identical to GitHub)
- Gitea Actions built and pushed `ghcr.io/agentic-stoa/site:<sha>`
- `kubectl get pipelinerun | grep site-promotion` → **nothing, ever**

The trigger itself was fine. `kubectl get eventlistener gitea-listener -o
jsonpath='{.spec.triggers[*].name}'` listed `agentic-stoa-site-promotion`, the
CEL filter was correct, and the `site-promotion` Pipeline and TriggerTemplate
both existed. It simply never received an event.

### Root cause

**Nothing in the repo provisions Gitea → EventListener delivery.** Two things
disguised this:

1. There **is** an org-level Gitea webhook (`/api/v1/orgs/agentic-stoa/hooks`,
   id 4) pointing at `el-gitea-listener` — but its `events` list is
   **`["status"]` only**. That is the `stoa-status-bridge` path. It delivers no
   `push` events to anything.
2. Exactly one agentic-stoa repo (`companies`) has a per-repo `push` webhook,
   and it points at **`el-live-mirror-sync`** — the reverse Gitea→GitHub mirror,
   a different EventListener entirely.

So a survey of "do stoa repos have webhooks?" answers *yes* twice over while
still leaving `push`→`gitea-listener` with **zero** delivery paths, in any repo.

### Why it is dangerous

The symptom is indistinguishable from a broken pipeline, and every component you
would naturally suspect reports healthy:

| Check | Says |
|---|---|
| ArgoCD | `Synced` / `Healthy` |
| EventListener triggers | present and correct |
| Pipeline / TriggerTemplate | present |
| Mirror sync | `Succeeded` |
| Gitea Actions | green, image published |
| EventListener logs | *silent* — no rejection to find, the request never arrives |

There is no error anywhere. The natural next move — debugging the CEL filter or
the pipeline — is looking in the wrong place entirely.

### Fix

Add a per-repo `push` webhook. Scope it to the repo rather than adding an
org-wide `push` hook, or every other repo in the org starts delivering pushes to
the gitea-listener:

```bash
curl -s -X POST http://192.168.55.209:3000/api/v1/repos/agentic-stoa/<repo>/hooks \
  -u "$GITEA_ADMIN" -H 'Content-Type: application/json' \
  -d '{"type":"gitea","active":true,"events":["push"],
       "config":{"url":"http://el-gitea-listener.tekton-pipelines.svc.cluster.local:8080",
                 "content_type":"json","http_method":"post"}}'
```

No webhook secret: these triggers validate with a `cel` interceptor only
(repo `full_name` + `ref`), with no secret-validation interceptor. The in-cluster
`.svc.cluster.local` target requires `webhook.ALLOWED_HOST_LIST` to include
`*.svc.cluster.local`, which it already does.

### Verifying, without waiting for a real push

Gitea's test-delivery endpoint sends a genuine push payload for the default
branch's current HEAD, so you can exercise the whole trigger without adding a
commit:

```bash
curl -s -X POST -u "$GITEA_ADMIN" \
  http://192.168.55.209:3000/api/v1/repos/agentic-stoa/<repo>/hooks/<id>/tests   # 204
kubectl -n tekton-pipelines logs -l eventlistener=gitea-listener --tail=30 \
  | grep <trigger-name>
```

A fired trigger logs `ResolvedParams : [{Name:sha Value:<sha>}]` with
`"/trigger":"<trigger-name>"`, immediately followed by `creating resource
tekton.dev/v1, Resource=pipelineruns`.

**Do not conclude it failed from `kubectl get pipelinerun` alone** — the
`tekton.dev/pipeline=<name>` label selector does not match these runs; grep the
run names or read the listener log instead. That mistake cost a round of
debugging here after the trigger had, in fact, fired correctly.

### Checklist when adding any gitea-listener trigger

1. Add the trigger + TriggerTemplate to `apps/tekton/triggers/eventlistener.yaml`.
2. **Add a per-repo Gitea `push` webhook to `el-gitea-listener`** ← the step with no IaC.
3. Test-deliver it and confirm the trigger name appears in the listener log.

## The git resolver's feature flag is in another namespace (2026-07-26)

**Symptom.** You are asked to confirm `enable-git-resolver` is on. You run the
obvious command and get nothing:

```console
$ kubectl -n tekton-pipelines get cm resolvers-feature-flags
Error from server (NotFound): configmaps "resolvers-feature-flags" not found
```

`kubectl -n tekton-pipelines get deploy` reinforces it — there is no
`tekton-pipelines-remote-resolvers` among the ten deployments. The natural
conclusion is that Frank installed Tekton without resolver support, which would
make any `pipelineRef.resolver: git` design inert.

**Cause.** Tekton's `release.yaml` puts the remote resolvers in their **own
namespace**, `tekton-pipelines-resolvers`. Frank vendors the full release, so
they are installed — just not where the flag for everything else lives.

```console
$ kubectl -n tekton-pipelines-resolvers get cm resolvers-feature-flags -o jsonpath='{.data}'
{"enable-bundles-resolver":"true","enable-cluster-resolver":"true",
 "enable-git-resolver":"true","enable-hub-resolver":"true"}
```

**Private checkouts.** Keep the `derio-homelab/kid-laptops` mirror private.
The old Gitea push listener depended on anonymous resolution and is retired.
Receiving a push or passing a mirror delivery check does not prove that the
Pipeline and its Tasks can read the repository. Never attach credentials to
a URL from a webhook. Tekton v1.6 supports a namespaced `gitToken` and
`gitTokenKey` in URL mode; use a fixed, trusted HTTPS origin and a reader
limited to the one repository. No global resolver change is needed.

Before provisioning a reader, verify the live Gitea listener no longer names
the old binding or template and no old runs remain in flight in `kid-laptops-ci`.
Argo CD may report the unused objects as requiring pruning. Check the actual
listener rollout and affected resources; do not enable automatic pruning.

`kid-laptops-main-ci` on `github-listener` now runs independently of the
private Gitea mirror. Only the signed GitHub main push supplies the revision.
The GitHub URL is fixed. The Pipeline, its Tasks and checkout must all use
that revision and the repository-only `kid-laptops-github-reader`. Gitea
Actions and its status bridge still decide PR checks.

For rotation, check the `Ready` conditions and `status.refreshTime` of
`kid-laptops-github-reader` in `tekton-pipelines` (30-minute mint) and
`kid-laptops-ci` (2-minute copy). Check `kid-laptops-reader-sync` SecretStore
readiness in `kid-laptops-ci`. A successful mirror job does not test this
reader. Verify resolution and clone at a fresh signed main SHA after both
refresh times advance. Tekton v1.6 reads the named `gitToken` on uncached
resolution; an existing SHA can reuse a resolved result for five minutes.
A failed mint can leave an earlier unexpired token usable, so do not sign off
on rotation from a successful clone alone. Compare the resolved revision and
checkout result to the signed SHA without printing Secrets.
If delivery needs repeating, freeze main and compare the original main
push's `after` with the current GitHub head immediately before redelivery.
Do not replay superseded events: the same hook also starts the mirror.

## The generic gitea-push trigger is an exclusion list, so new triggers double-fire (2026-07-26)

**Symptom.** A repo gets its own trigger on `gitea-listener`. Its pipeline runs
correctly — and a *second*, failing `gitea-ci-*` PipelineRun appears on every
push. The failure is in a pipeline nobody wired for this repo, under a generic
name, so it reads as flaky shared CI rather than a routing bug.

**Cause.** `gitea-listener`'s catch-all `gitea-push` trigger does not select
repos, it *subtracts* them:

```yaml
value: >-
  header.match('X-Gitea-Event', 'push') &&
  !body.repository.full_name.startsWith('agentic-stoa/') &&
  !body.repository.full_name.startsWith('derio-homelab/')
```

Adding a dedicated trigger is therefore **additive**. Both match the same event
and Tekton Triggers fires every matching trigger — that is the design, not a
bug. The generic pipeline then runs `gitea-ci` against a repo that has none of
the things it expects.

**Rule.** Every repo that gains a dedicated trigger must be subtracted from the
generic filter in the same commit. `scripts/tests/test_kid_laptops_pipelinerun_contract.py`
asserts the exclusion list covers every prefix with a dedicated trigger.

## `$(uid)` is random, not unique (2026-07-26)

Tekton Triggers exposes `$(uid)` to resource templates. The documentation says
it carries *"a random value, just like the postfix generated by the Kubernetes
`generateName` metadata field"*.

Read that precisely: **random, not unique**. `generateName` gets away with it
because the API server retries on conflict — a template parameter has no such
loop. It is a short random string, and short random strings collide.

That is fine when the value only has to disambiguate an object name. It is not
fine when something downstream derives a *shared resource* from it. kid-laptops
builds its VirtualMachineInstance name from `run-id`, so two runs sharing one
would create and destroy each other's VM — a 4 GiB VM vanishing mid-converge,
reported as an unrelated Ansible connection failure.

**Rule.** Concatenate something deterministic. `run-id` is
`$(tt.params.short-sha)-$(uid)`: a collision now needs two concurrent runs on
the *same commit* that also collide on `$(uid)`, and a stray VMI is greppable
back to a commit.

## The mirror is fire-and-forget at both ends (2026-10-12)

### What happened

agentic-stoa/second-brain PR #124 (head `ab45e07`) and five commits on its
`main` got no `gitea-actions/*` statuses, while the runner was healthy and later
commits were green. Gitea had never received those commits, so no Actions run
existed to report. Two independent losses:

| Window (UTC) | Lost by | Mechanism |
|---|---|---|
| 2026-10-11 21:22 -> 2026-10-12 04:21 | 11 `github-pull-sync` runs, `PipelineRunTimeout` | #836 merged at 21:19:47Z, ahead of its pre-merge manual ops, and moved every Tekton workspace to `longhorn-hdd`. No Longhorn disk carried the `hdd` tag yet, so each PVC failed (`specified disk tag hdd does not exist`), the pod never started, and the run timed out after 1h with **no step log at all** |
| 2026-10-12 06:49 -> 06:51 | 3 GitHub webhook deliveries, HTTP 502 | `el-github-listener` and `el-gitea-listener` were single replicas pinned to pc-1 (since May, "to keep the cicd surface concentrated"), and pc-1 was draining. GitHub never retries a failed delivery |

### Why nobody noticed

- `layer-25-pipeline-failing` fires only for a pipeline with **zero successes
  in 24h**. `github-pull-sync` had succeeded that afternoon, so the rule was
  structurally blind. A backtest at 23:30Z returns nothing.
- The tempting replacement, "≥2 failures unless a success in the last hour",
  is wrong too. It fired for 165 minutes on 2026-10-11 08:30Z from ONE
  failure, because that `failed` series appeared fresh and the next hour had no
  runs at all.
- Nothing re-checks GitHub against Gitea, so a lost event leaves no trace
  anywhere except the missing status.

### Fix

- EventListeners: `replicas: 2`, a hostname `topologySpreadConstraint`, amd64
  only, a PDB `minAvailable: 1` each
  (`apps/tekton/manifests/eventlistener-pdb.yaml`).
- `mirror-reconcile` CronJob (`apps/tekton/manifests/mirror-reconcile.yaml`),
  every 15 min. It lists Gitea heads over SSH as stoa-bot, plans against the
  GitHub API (main for the main-sync repos; each open PR's head for every PR
  trigger that writes `sync-pr-<N>`), and pushes drift older than 10 min with
  `--force-with-lease=<ref>:<observed>`. The empty form means "must not exist",
  so it never overwrites a head a webhook sync pushed meanwhile. It uses
  emptyDir only and has no node pin: it is the repair path for exactly the
  storage/node failures above. Result line: `mirror-reconcile result drift=…
  repaired=… failed=…`. `repaired > 0` means the webhook path dropped something.
- Alerts (feature-health, layer-25-pipeline-outcomes). #855 shipped the
  outage-shaped pair in parallel: `layer-25-ci-workspace-pvc-pending` (a PVC
  Pending for more than 15m) and `layer-25-pipelinerun-timeout` (a run that
  failed after more than 30m). This change adds only what those two cannot see:
  `layer-25-mirror-sync-failing` (≥3 *fast* failures, inside the `le="1800"`
  bucket and so the exact complement of the timeout rule, AND ≥50% of
  `*-pull-sync` runs in 2h, `for: 30m`). It stayed quiet through the 10-11
  outage, which was all timeouts, and fired from 2026-10-13 17:55Z on a
  real fault nothing else paged: Gitea rejecting every kid-laptops push
  (frank#849). Plus `layer-25-mirror-reconcile-stale` (no reconcile success in
  about an hour).

### Real-work delivery monitoring (2026-10-14)

`ci-delivery-check` runs every five minutes without service-account access,
PVCs, forge writes, or synthetic CI. Token files come from the existing mirror
and Gitea Secrets. It checks main and open `sync-pr-N` refs (30m from source
commit time), then statuses on exact mirrored SHAs (10m from newest status
creation time). Empty eligible Gitea statuses is healthy. Latest per-context
selection sorts timestamps/IDs; any context starting `tekton` is excluded.
`skipped`/`warning` map to success with `Gitea: <state>` descriptions; other
descriptions match verbatim or a legitimate 140-character capped representation
(the current github-status task sends them verbatim). Target URL must also match.
Statuses are checked for every org in the checker's token map (agentic-stoa,
derio-homelab, derio-net), each read with that org's GitHub token.

Gitea's status API can return a relative Actions target while its webhook
forwards the absolute link. The checker resolves relative targets using the
CronJob's `GITEA_WEB_URL`, which must match Gitea `server.ROOT_URL` in
`apps/gitea/values.yaml`. Using the in-cluster API service address produces
false overdue warnings even when delivery succeeds (frank#870). Empty links
stay empty; different destinations still warn. A missing or unusable web root
is a read error when relative links need resolution.

Read-only diagnostics with selected cluster-admin access:

```bash
kubectl -n tekton-pipelines get cronjob ci-delivery-check
kubectl -n tekton-pipelines get jobs --sort-by=.metadata.creationTimestamp
kubectl -n tekton-pipelines logs job/<latest-ci-delivery-check-job>
gh api repos/<org>/<repo>/branches/main --jq .commit.sha
gh api --paginate 'repos/<org>/<repo>/pulls?state=open&per_page=100' --jq '.[] | [.number,.head.sha]'
gh api 'repos/<org>/<repo>/commits/<sha>/status?per_page=100' --jq '.statuses[] | [.context,.state]'
```

Read authenticated Gitea `/api/v1/repos/<org>/<repo>` first, then
`/branches/main` or `/branches/sync-pr-N` (`commit.id`) and
`/commits/<sha>/status?limit=100&page=N` (combined: latest per context) until
`statuses` is `null` or empty. Never print
tokens or Authorization headers. A repository/auth 404 is a read error, not a
missing branch. Dev isolation has no credentials for these private reads.

Query `ci_delivery_overdue{job="ci-delivery-check"}` and
`ci_delivery_read_error{job="ci-delivery-check"}` in VictoriaMetrics: healthy
repos have zeros. `ci_delivery_last_check_timestamp_seconds` must be fresh.
Full PUT replacement drops closed-PR findings; a partial check carries explicit
errors and fails the Job. Push failure also fails and leaves the timestamp
watchdog to detect staleness. All three delivery alerts hold for 10m; the
watchdog uses `absent()` or age >15m, covering never-started Jobs/data loss.
No idle window can establish health; the old idle rules are retired. Verify
the actual live script and Grafana provisioning after merge, not only ArgoCD
Synced. Existing outcome/platform/PVC/timeout/reconciler alerts stay intact.

### A scheduled workflow on an idle head outgrows any status page cap (2026-12-11)

`layer-25-delivery-read-error` fired for `derio-homelab/kid-laptops` with the
Job logging only `read-error ValueError`. Its default-branch head had not moved
since 2026-11-03, but the scheduled `laptop-silence` workflow adds a
pending+success pair to that same commit every 2h: 880 statuses on GitHub and
roughly 1000 on Gitea after five weeks. The checker read the full
`/commits/<sha>/statuses` history behind `pages()`' 20-page cap. Gitea ignores
`limit=100` and serves its default 50 per page (`MAX_RESPONSE_ITEMS` is unset),
so the real ceiling was 1000, and every run raised `pagination exhausted`. That
is a hard failure, not a transient one: the history only grows.

The checker only ever used the latest status per context, so it now reads the
combined `/commits/<sha>/status` endpoint on both forges. That endpoint is
bounded by the number of contexts, not the number of runs. Two Gitea 1.25 quirks
the reader handles: an empty page answers `statuses: null`, and `total_count`
counts the current page, not the total. A `read-error ValueError` with no HTTP
code is therefore a shape or pagination problem, never auth: look for a
long-lived head with a scheduled workflow before checking tokens.

### Scheduled runs are not forwarded to GitHub (2026-12-15)

The quota below is filled by scheduled workflows: their status says nothing
about the commit, and on a quiet repo every run lands on the same head
(`laptop-silence`, 2 per run, 24 a day). `stoa-status-bridge` now drops a
status whose run Gitea started on a timer (`event: schedule` in
`/actions/tasks`), and `ci-delivery-check` does not expect it. **Read a
scheduled workflow's result in Gitea; GitHub no longer shows it.** Entries
already on GitHub stay as they are.

The run is matched by the per-repo run number in the status link, not by the
id `/actions/runs/{run}` takes. Both sides fail open: a failed lookup forwards
(bridge log `gitea run lookup failed`) and keeps counting (checker log `<repo>
run lookup failed`). A run with no task at all (cancelled before a runner took
it) is not listed, so its `pending` can reach GitHub and stay there. The lookup
reaches the newest 1000 tasks (about seven weeks on `kid-laptops`); an older
scheduled status counts as overdue again.

**Blind spot.** A workflow that runs on both `push` and `schedule` uses one
context name, `... (push)`, for both. Once a scheduled run lands on a head, it
is that context's latest status, so the checker and the backfill no longer see
a lost or stuck push delivery for it, and GitHub keeps whatever it last got.
Check such a push result in Gitea.

### A spent status quota can never be delivered (2026-12-14)

`layer-25-delivery-overdue` (kind=status) fired for
`derio-homelab/kid-laptops`. The same head as above (unmoved since 2026-11-03)
had collected 900 `laptop-silence` statuses on GitHub, and every further POST
answered `422 This SHA and context has reached the maximum number of
statuses`. `github-status-report` already tolerates that 422 (#789), so every
bridge run stayed green while the checker kept reporting the delivery as
missing. Nothing can clear that finding: backfilling 422s too.

`ci-delivery-check` now reads a mismatched context's GitHub history and, at
900 entries (`STATUS_QUOTA`), logs `<repo> status quota spent on <sha8>` instead
of counting it. 900 is what GitHub was observed to accept; its docs say 1000.
GitHub keeps showing the last accepted state on that commit until the default
branch moves, and that state can be a stale `pending` or a stale `success` while
Gitea's latest is `failure`. No alert reports the difference, so read the
workflow's result in Gitea. A new head starts with a fresh budget. Diagnose with the bridge's POST log, not its PipelineRun status,
which is `Succeeded` either way.

### Stranded statuses never self-heal on a quiet repo (2026-10-19)

`mirror-reconcile` repairs refs, but nothing repairs commit statuses. Gitea
does not retry a webhook, and the bridge only sees what reaches it, so a
missed status event is lost. `ci-delivery-check` always inspects the current
head. On a repo whose head does not move, kind=status overdue therefore fires
until someone pushes.

The cause was rollout ordering. The derio-net and derio-homelab org status
hooks were created at 05:13Z (the `cicd-derio-net-gitea-org` manual op, run
pre-merge). The `gitea-status-bridge` CEL allowlist only gained those repos
when #878 deployed, and the first bridge run came at 11:45Z. Every status
event in between reached `gitea-listener` and was filtered out without a
trace. kid-laptops' 04:23Z statuses predated any hook at all. That stranded
24 statuses on five quiet heads (17 of them `Gitea: skipped` from when
`CI_AUTHORITY` was github), and the alert fired for all five repos.

When onboarding an org, widen the trigger filter before creating the hook.
To repair, re-forward through the bridge itself, which keeps the same
mapping and token selection:

```bash
# DIR: token files stoa, homelab, net, gitea from Secrets
# {stoa,derio-homelab,derio-net}-github-mirror / gitea-api-token (tekton-pipelines)
scripts/ci_status_backfill.py --tokens DIR [owner/repo ...]                 # review
scripts/ci_status_backfill.py --tokens DIR [owner/repo ...] | kubectl create -f -
```

The script re-forwards exactly the checker's `undelivered()` set, loaded from
the ConfigMap, using the bridge's TriggerTemplate. Stale `pending` statuses are
skipped unless `--include-pending`. A never-served runner label, such as
herdr's `test-macos`, would otherwise pin a permanent pending check on GitHub.

A job queued for a label no runner serves can never post a terminal status, so
the backfill cannot clear it. Cancel the run instead: Gitea then posts
`failure / Has been cancelled`, and the live bridge forwards it. Gitea 1.25 has
no REST cancel endpoint (`/api/v1/.../actions/runs/{id}/cancel` returns 404).
Use the web route `POST /<owner>/<repo>/actions/runs/<run_number>/cancel` with
an admin session and the `X-Csrf-Token` taken from the run page's
`window.config.csrfToken`; a form `_csrf` from `/user/login` is rejected.

### Known residual risk

- **pc-1 is still a single point of failure for the sync pipelines
  themselves.** The listeners now survive a pc-1 drain, but every
  TriggerTemplate still pins its PipelineRuns to pc-1, and `longhorn-hdd` exists
  only there. During a drain, webhooks are accepted, but their syncs sit Pending
  and time out. `mirror-reconcile` is then the only path, at ~25 min latency.
- **A repair re-fires Gitea Actions, not Tekton CI.** hum/content-factory/
  stoa-blog test pipelines and cnc-ci's `test` task run only from the PR
  webhook, so redeliver it for those. kid-laptops (`derio-homelab-pull-sync`)
  is not reconciled at all.
- **PR grace is measured from the head commit's time**, not the PR's
  `updated_at`, which review chatter would reset forever. An old commit
  pushed late is therefore repaired at once. That is harmless: if the webhook
  sync has already pushed the same sha, the reconciler's push is a no-op
  (git reports it up to date before checking the lease).

`github-pull-sync` itself still pushes with plain `--force`. A run stuck
Pending that binds late can push an OLDER sha over a newer head (out-of-order
webhook runs could always do this). The next reconcile repairs it, but CI
will have run once on the old sha.

### Recovery recipe

```bash
kubectl -n tekton-pipelines create job --from=cronjob/mirror-reconcile mirror-reconcile-manual-$(date +%s)
# or, for one PR: redeliver its pull_request webhook. Read the delivery id as a
# STRING; it exceeds float64 and jq rounds it to an id that does not exist.
```

## A conflicting PR gets NO `pull_request` run — and it looks like a pass (2026-10-12, frank#800)

GitHub runs `pull_request` workflows against the synthetic merge commit at
`refs/pull/N/merge`. While a PR conflicts with its base, that ref cannot be
built, so **every `pull_request` event is dropped**: no run, no queued run, no
`skipped` status, nothing in `actions/runs?branch=…`. The PR page and
`gh pr checks` both show an empty list with no red X.

PR #797 sat like that for eleven hours and was diagnosed as "draft PRs get no
CI" (#800). It was not draft state. The open drafts #839, #840 and #842 all
carried a `tripwires` run from `pull_request`. #797 had been CONFLICTING since
creation: #787 and #762 landed on main at 21:15–21:28Z, the PR opened at 22:15Z,
and `git merge-tree --write-tree f7ecc790 dcb31fe6` reports conflicts in three
files. The first runs appeared at 08:53:50Z, nine minutes after the
conflict-resolving merge commit `38b49d6e`. The `ready_for_review` nine seconds
later was a coincidence, and that coincidence is what made draft state look
like the cause.

Main carries **no required status checks**. Ruleset `protect main` has only
`deletion` and `non_fast_forward`, and there is no branch protection. So
GitHub never shows a missing check as "Expected", and nothing marks the
absence.

**Rule.** "No checks" is not a verdict. Ask
`python3 scripts/pr_ci_verdict.py <pr>`, which exits 0 only on PASSED and
separates `CONFLICTING` / `NO_CHECKS` / `UNKNOWN` / `PENDING` / `FAILED`. If a
PR shows no runs, check `gh pr view <pr> --json mergeable` before you look at
workflows, Actions settings or billing. Do not add `types: [ready_for_review]`
to fix this. Draft state was never the cause, and that trigger does nothing for
a conflicting PR. Making `tripwires` a required check on the ruleset would
show the gap as "Expected". That is an operator decision, because it also
blocks merges whenever CI is unavailable.

### A Gitea mirror with zero-byte loose objects rejects every push — and "delete the empties and re-push" does not repair it

`derio-homelab-pull-sync` failed on every run from 2026-10-13 16:50Z (`Layer 25 Pipeline Failing`, 8 failures and no successes in 24h). The step log reads `remote: error: object file …/derio-homelab/kid-laptops.git/objects/xx/… is empty`, `pack has N unresolved deltas`, `! [remote rejected] main (unpacker error)`. Gitea's bare copy held **13 zero-byte loose objects, all mtime 2026-08-01 10:42Z** (one write burst; the unclean-stop signature), in this one repo only. They sat silent for ten weeks because nothing fetched or pushed objects that depended on them; the first new push did. Tracked in frank#849.

- **Why the obvious repair fails.** Gitea's `main` pointed at `b6da197b…`, itself one of the 13. Deleting the empties leaves `refs/heads/main` pointing at a missing commit (`fsck`: `invalid sha1 pointer`), and a re-push is still rejected: the client assumes the remote already has those objects and never re-sends them. Measured on a copy of the real 5.1 MB repo.
- **What works.** Delete the empties, then pack exactly those objects from a current GitHub clone and `unpack-objects` them into the bare repo. `scripts/gitea-repair-empty-objects.sh --repo <owner/name> --source <clone> [--apply]` does that: dry-run by default, refuses before changing anything if the source cannot supply an object, verifies each object and a clean `git fsck` afterwards, and is a no-op on a clean repo. On the real data the push then fast-forwards `main` and `fsck` prints nothing.
- **Detect it before a push does.** `find /data/git/gitea-repositories -path '*/objects/*' -type f -empty` inside the gitea pod (BusyBox `find`: use `-size 0`, and `ls --full-time` rather than `--time-style`). Cluster-wide, only this repo was affected on 2026-10-13.
- **Cause (unverified).** An unclean stop of Gitea or pc-1 during a write; Gitea's volume is a 1-replica Longhorn volume on pc-1. The 2026-08-01 timeline has not been checked.
- **Scope.** `mirror-reconcile` (#851) covers `derio-homelab/kid-laptops` as well as the agentic-stoa repos (added after #859), each read with its own org's GitHub App token (`GITHUB_TOKEN_DERIO_HOMELAB` from `derio-homelab-github-mirror`; one App's token 404s on the other org's private repos). It shipped covering agentic-stoa only and its guard passed anyway, because the guard derived the expected repos from the `agentic-stoa-main-sync` trigger alone — a coverage test built from one instance of a class cannot see its siblings. The guard now unions every `*-main-sync` trigger. Reconciling a ref does not repair a corrupt Gitea repo: the push hits the same unpacker error. Tests: `scripts/tests/test_gitea_repair_empty_objects.py` pins both halves: the naive fix fails, the script's fix works.

### A dangling packed commit whose parent was pruned fails every mirror sync's commit-graph write, and Gitea never cleans it up (2026-11-29)

The pull mirror `tekton-bot/frank` logged `SyncMirrors … unable to write commit-graph … exit status 128` with `error: Could not read c812247d…` / `fatal: unable to parse commit c812247d…` on **every** sync from 2026-11-12 23:40Z, about 80 a day, and nothing alerted. The mirror itself was healthy. The error is from `mirror_pull.go:330`, the commit-graph write that runs *after* the fetch, not `:319` (the fetch). So refs stayed current (`main` matched GitHub). It was pure noise, and noise nobody had read for 17 days.

- **Mechanism.** Gitea's post-sync `git commit-graph write` takes no `--reachable`, so it scans **every commit in every pack**, dangling ones included. The dangling commit `b6a4d44e` (from a deleted branch, packed on 2026-09-13) had parent `c812247d`, which was loose. On 2026-11-12 ~23:20Z an incremental maintenance pass pruned that parent as an expired unreachable loose object and left the packed child, because only a *full* repack drops unreachable packed objects. Every ref still verified clean and `git commit-graph verify` passed. Only the pack scan trips.
- **Why it never heals.** Gitea 1.25 ships `cron.git_gc_repos` **disabled**. With 48 packs (under `gc.autoPackLimit` 50) and 1,821 loose objects (under `gc.auto` 6,700), `git gc --auto` never escalated to a full repack either.
- **Fix.** `cron.git_gc_repos` is now declared on in `apps/gitea/values.yaml` (plain `git gc`, every 72h, per-repo `TIMEOUT: 60m`; the task's own default is 60s). The `@every` interval restarts with the pod and `RUN_AT_START` is off, so a Gitea pod restarted more often than every 72h never runs gc; run it from Site Administration › Monitoring › Cron if that happens. Proven on a copy of the live repo: `commit-graph write` rc=128 → plain `git gc` → rc=0, `main` unchanged. The one-off repair and the mandatory pod restart (the inline-config Secret never rolls the pod) are fr ops `gitea-gc-cron-loaded` + `frank-mirror-orphan-gc` (plan `2026-12-01--cicd--gitea-mirror-gc-and-pat-removal`). Guard: `scripts/tests/test_gitea_git_gc_cron.py`.
- **Diagnose.** In the gitea pod: `git -C <repo.git> commit-graph write` reproduces it. To find the orphan, list commits with `git cat-file --batch-all-objects --batch-check` and grep each one's `parent` line for the missing id. Check that the mirror is fresh (`git rev-parse refs/heads/main` against GitHub) before treating it as an outage.
- **Side finding.** A Gitea pull mirror stores its credential in plaintext in the bare repo's `remote.origin.url`, so `git config --get-regexp remote` inside the pod prints the token. Use `git remote get-url origin | sed 's#//[^@]*@#//***@#'` when inspecting.

## A per-pipeline outcome rule cannot see one repo failing on a shared pipeline (frank#798, frank#850)

`layer-25-pipeline-failing` evaluates per **Pipeline** and clears itself when any run succeeds (`unless success > 0`). `derio-homelab-pull-sync` serves five repos, so if one repo's mirror pushes failed every time while the other four kept succeeding, the rule would stay quiet. This never actually happened: #798's 24 failures predate the other four joining the pipeline (#875, 2026-10-18). It is the shape the next such failure would take. The fast-failure rule (`layer-25-mirror-sync-failing`) sees only a majority of failures, and a majority needs the broken repo to dominate the traffic.

The per-repo signal already existed: `mirror-reconcile` logs `mirror-reconcile repaired <repo> <ref> <old> -> <new>` for every ref it has to re-push. `layer-25-mirror-repair-recurring` counts those per repo over 6h and fires above one. A single repaired ref is tolerated on purpose, since one dropped delivery is what the reconciler is for. The rule counts repaired refs, not runs, so one outage that strands two refs of the same repo fires at once. The query is scoped to the container named exactly `push` (`kubernetes.container_name:="push"`), which only mirror-reconcile Jobs run. The exact-match form matters: LogsQL's `container_name:push` is a word filter, `-` splits words, and it also matches Tekton's `step-pull-from-github-push-to-gitea`, whose repo-driven output could mint a page. Its runbook uses `get pipelinerun -A` rather than `-n tekton-pipelines` because `test_ci_outcome_alert_repeat.py` requires that form of every `ci_outcome` rule (the convention exists for kid-laptops-ci's own namespace).

**#798's resolution.** The kid-laptops failure behind it was the zero-byte objects of #859 (see the entry above). Once those were repaired, `derio-homelab-pull-sync` has been 9/9 OK since 2026-10-18; the alert exists so the next such failure is named per repo rather than inferred.
