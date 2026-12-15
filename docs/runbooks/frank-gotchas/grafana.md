# Frank Gotchas — Grafana

Long-form companion to the **Grafana** section in `agents/rules/frank-gotchas.md`. The hot file has the one-liner index; this file has the full prose, recovery commands, and dated incident notes.

## OIDC secret key naming

Grafana OIDC: secret key must be `GF_AUTH_GENERIC_OAUTH_CLIENT_SECRET` for `envFromSecret` to work.

## 12.x SSE alert rules require 3-step A→B→C format

A (datasource query), B (reduce `__expr__`, reducer: last), C (threshold `__expr__`, expression: B). Classic condition format (`datasourceUid: "-100"`) fails with `sse.parseError`.

## `ALERTS{}` does NOT exist in VictoriaMetrics for Grafana-managed alerts

Use `alertlist` panel type, not a stat panel querying `ALERTS{}`.

## Table panels need explicit `format: table`

Grafana table panels with Prometheus instant queries require `"format": "table"` on targets — without it, data returns as time-series frames that don't render in tables. Use `filterFieldsByName` transform, not `labelsToFields` with `mode: "rows"`.

## Alertmanager dedup window is 4h after re-provisioning a contact point

After re-provisioning a contact point, the alertmanager treats previously-fired alerts as "already notified" for the default 4h `repeat_interval`. Fix: restart the Grafana pod to reset internal notification state.

## File-provisioned alerting is read at boot, not watched

Grafana alerting (rules, contact points, notification policy) and the Feature Health dashboard are file-provisioned via ConfigMaps in `apps/grafana-alerting/manifests/`. They are read-only in the UI. Edit the ConfigMap YAML, commit, push, then restart the Grafana pod (`kubectl delete pod -n monitoring -l app.kubernetes.io/name=grafana`) — provisioning files are read at boot, not watched.

## Provisioning env-var coercion turns numbers into ints

Grafana provisioning env var substitution coerces numeric values to integers during YAML-to-JSON transformation — even double-quoted `"$VAR"` doesn't help. Workaround: use YAML block scalar `chatid: |\n  $VAR` to force string type. See [grafana/grafana#69950](https://github.com/grafana/grafana/issues/69950).

## "Cannot change provenance from 'api' to 'file'"

If API-provisioned resources exist with matching UIDs, they must be deleted from the database first (scale down Grafana, use sqlite3 to `DELETE FROM provenance_type` and `DELETE FROM alert_rule`, scale back up).

## Helm chart regenerates admin password Secret on re-render

PVC-backed database retains old password. Fix: `grafana cli admin reset-admin-password "$NEW_PASS"` inside the pod after re-deployment.

## VictoriaMetrics chart `genCA` regenerates webhook caBundle

VictoriaMetrics Helm chart `genCA` regenerates webhook caBundle on every render — must add `ignoreDifferences` on `ValidatingWebhookConfiguration` `.webhooks[].clientConfig.caBundle` in the ArgoCD Application to prevent ArgoCD from overwriting the operator-managed cert.

## `kube_pod_status_ready` false-positives in batch namespaces

`kube_pod_status_ready{condition="true"}` false-positives in namespaces with batch workloads (Tekton, Argo Workflows, Jobs) — task pods stay around in Completed / Error state after their PipelineRun/Workflow finishes (Tekton leaves them for log inspection). Their Ready condition is False post-exit, so a Grafana alert that uses `kube_pod_status_ready{namespace=~"...",condition="true"}` + `reduce.last` + `threshold lt 1` will fire whenever any task pod is in the "last" position of the returned vector. The alert title looks ominous (`Layer 25 CI/CD Platform Degraded`) but cluster is fine.

Discovered 2026-05-14 in `layer-25-cicd-down`. Two fixes:
- (a) rewrite the query to use `sum(kube_deployment_status_replicas_unavailable{namespace=~"..."}) > 0` — Deployments are the long-running things; task pods aren't owned by Deployments and are naturally excluded
- (b) add a TTL GC for old PipelineRuns/Jobs (we shipped `apps/tekton/manifests/pipelinerun-ttl-gc.yaml` — daily 04:30 UTC, 7-day TTL)

Both fixes belong together — the query rewrite stops the false positive, the TTL keeps the namespace from accumulating clutter.

Fix (a) was generalised to the whole `feature-health` folder on 2026-08-02 and is
now enforced by a tripwire — see [The feature-health folder alerts on workload
availability, not pod
readiness](#the-feature-health-folder-alerts-on-workload-availability-not-pod-readiness-2026-08-02),
which also documents the four traps in performing that rewrite.

## Verifying a `mute_time_intervals` mute actually suppressed delivery

A time-interval mute on a notification-policy route does NOT surface the way silences do, so the obvious checks mislead:

- The alert's v2 `/api/alertmanager/grafana/api/v2/alerts` status stays `state: active` — only **silences** (`silencedBy`) and **inhibitions** (`inhibitedBy`) flip an alert to `suppressed`. A time-interval mute is applied at the *notify* stage, leaving `state: active`.
- Grafana 12's v2 alert `status` object has **no `mutedBy` field at all** (`{state, silencedBy, inhibitedBy}` only) — querying `.status.mutedBy` yields `null` whether or not the mute is active. It proves nothing.

Verify the mute by the **dispatcher-vs-notification metric gap** on the Grafana `/metrics` endpoint (`kubectl exec deploy/victoria-metrics-grafana -c grafana -- wget -qO- http://127.0.0.1:3000/metrics`):

- `grafana_alerting_dispatcher_alert_processing_duration_seconds_count` increments — the alert reached the dispatcher and matched a route.
- `grafana_alerting_notification_latency_seconds_count` stays **0** — the notify stage sent nothing.
- `grafana_alerting_silences{state="active"} 0` — rules out a silence, leaving the mute timing as the only suppression mechanism.

Two corroborating signals from the v2 `/alerts` API:

- `receivers[]` reflects ROUTING, not delivery. A canary route whose receiver is set to a real contact point (e.g. `Telegram - Willikins`) still lists that name even when fully muted — the mute, not the receiver, stops delivery.
- A **single** entry in `receivers[]` confirms `continue: false` stopped route evaluation at that route. If the alert had continued, downstream matching routes (e.g. `grafana_folder="feature-health"` → `Health Bridge Webhook`) would appear as additional receivers. For the cert-expiry canary this is the proof that health-bridge never sees the canary (no never-closing bug issue).

Established 2026-06-07 proving the cert-expiry canary's perma-mute (issue #251, `apps/grafana-alerting/manifests/notification-policy-cm.yaml`). The canary's two instances (warning 14d + critical 7d) fired, dispatcher count = 2, notification latency count = 0, single receiver — Telegram and health-bridge both silent, operator confirmed no Telegram message.

## Unset Telegram parse_mode means HTML — `<>&` in annotations → 400 Bad Request, silent non-delivery

**Status (frank#799):** the `Telegram - Willikins` contact point is now pinned to `parse_mode: None` (plain text), so the failure below no longer occurs. The earlier belief that leaving `parse_mode` unset gives plain text was wrong: grafana/alerting `receivers/telegram/v1/config.go:84-86` falls back to **HTML** when it is unset, and `"None"` is what maps to plain. Proven live on 2026-10-10 with a receivers/test probe on Grafana 12.3.3 containing a bare `<`: unset returned Telegram 400, `None` returned ok. `scripts/tests/test_telegram_parse_mode_explicit.py` asserts every Telegram receiver sets it. Markdown remains rejected (it strips underscores). Keeping `<>&` out of annotations stays a style guard. The rest of this section describes the HTML-mode failure as it presented.

Before the pin, the contact point sent messages with Telegram's **HTML `parse_mode`** (by default). Grafana renders the alert's `summary`/`runbook` annotations into the message body **without HTML-escaping**, so any of these in an annotation value breaks Telegram's HTML parser:

- `<…>` that looks like a tag — e.g. a `<node-ip>` placeholder, `<pod>`, `<name>`
- a bare `<` or `>` (including `>6`, `<1GiB` written literally)
- a bare `&`

Telegram's Bot API rejects the malformed message with **`400 Bad Request`**, and Grafana's notifier aborts the send. The failure is **silent end-to-end**:

- The rule still evaluates, fires, and dispatches (`ngalert ... "Sending alerts to local notifier" count=1`).
- **Other receivers on the same alert deliver fine** — e.g. a `feature-health` alert still reaches the Health Bridge webhook (which sends raw JSON, no HTML), so `frank-ops#N` lifecycle works. Only Telegram is affected.
- `grafana_alerting_notification_latency_seconds_count` keeps incrementing (other alerts/receivers), and in practice `grafana_alerting_notification_errors_total` did **not** surface this — so the metrics look healthy.

The only reliable signal is the notifier log:

```
kubectl logs -n monitoring deploy/victoria-metrics-grafana -c grafana \
  | grep -iE 'ngalert.notifier.*level=error.*telegram'
# ... err="Telegram - Willikins/telegram[0]: ... failed to send telegram message:
#         webhook response status 400 Bad Request"
```

**Rule (style, since frank#799):** keep `<`, `>`, `&` out of `summary`/`runbook` annotation *values* — under `parse_mode: None` they no longer break delivery, so the older rules that still carry them are harmless and deliberately left as-is, but bracket-free text survives any future parse-mode change. Use `6+` not `>6`, a bracket-free placeholder like `NODE_IP` not `<node-ip>`, and `{{ $labels.* }}` templates for real values. YAML **comments** (`#`) in the rule are safe — Grafana strips them at provisioning, so they never reach the message.

**Why static checks miss it:** the YAML is valid, the rule provisions cleanly, routing/labels are correct — the rule looks perfect until it actually tries to *deliver*. Only an end-to-end firing (real or synthetic-metric-import) exercises the Telegram send path. Caught 2026-06-08 on the `layer-1-nic-link-flap` rule: it fired correctly on a real gpu-1 `enp3s0` flap but its annotations carried `talosctl -n <node-ip> dmesg` and `(>6 carrier changes/30m)`, so every page 400'd and the operator got nothing — discovered only by driving the post-merge Test Plan. This is the concrete proof of the repo rule "a layer is not Deployed until its workflow has been triggered + observed end-to-end."

## Telegram message template

The `Telegram - Willikins` receiver renders through the `frank-telegram` notification template (`message: '{{ template "frank.telegram.message" . }}'`), not Grafana's default. The template lives in `apps/grafana-alerting/manifests/contact-points-cm.yaml` under the top-level `templates:` list, in the same provisioning document as the contact points. Spec: `docs/fr/implemented/specs/2026-10-22--obs--telegram-alert-brevity-design.md`.

- **It is read at boot.** A merged edit changes nothing until `kubectl -n monitoring rollout restart deploy/victoria-metrics-grafana`. Before restarting, confirm the live ConfigMap carries the new text (`kubectl -n monitoring get cm grafana-alerting-contact-points -o jsonpath='{.data.contact-points\.yaml}' | grep frank.telegram.message`). If you restart before ArgoCD applies the change, Grafana re-reads the old text, and the result is indistinguishable from a failed restart.
- **Preview before merging.** `POST /api/alertmanager/grafana/config/api/v1/templates/test` with `{name, template, alerts: [...]}` renders every `define` against sample alerts and sends nothing. Read the `frank.telegram.message` entry of `results`. Do NOT use `receivers/test` for this, because it delivers to Telegram. The 2026-10-22 preview ran via `kubectl -n monitoring exec deploy/victoria-metrics-grafana -c grafana -- curl … http://localhost:3000/…` (the image ships curl and wget), using the admin password already present in the container env.
- **No `$` anywhere in the template, comments included.** The provisioning file is env-interpolated, which is how `$FRANK_C2_TELEGRAM_BOT_TOKEN` gets filled in, so a `$name` in the template could be rewritten at boot. That rules out range variables, `$.` and regex backreferences. Count with the builtin `slice` (`len (slice .Alerts.Firing 5)`). Do URL surgery with backreference-free `reReplaceAll` chains (the rule uid is cut out of `.GeneratorURL`, because Grafana strips `__`-prefixed labels from `.Labels`). To separate list items, render the first one on its own and give every later one a leading separator. `scripts/tests/test_telegram_alert_template.py` guards the no-`$` rule and the rest of the contract.
- **Missing fields degrade, they don't break.** Severity and summary sit behind `with`. The rule/silence links are built only when `.GeneratorURL` matches `/alerting/grafana/<uid>/view`. Any other absolute URL is printed raw, and anything else is dropped. Grafana appends `?orgId=1` even to an EMPTY generator URL, so "non-empty" does not mean "a link". A contact-point "Test" notification therefore renders as a bare `🔥 FIRING · TestAlert`, with no stray text.
- **Telegram caps a message at 4096 characters.** Five firing blocks of a rule with very long annotations can come close: `layer-25-mirror-sync-failing` carries ~620 characters of summary plus runbook. Past the cap, the end of the message (the overflow line and the resolved section) is what gets lost. The default template hit the cap with far fewer alerts. If it bites, shorten that rule's runbook or lower the cap.
- **After the restart, read back what Grafana loaded.** `GET /api/v1/provisioning/templates/frank-telegram` (admin creds) must equal the ConfigMap's `template:` block byte for byte. A mismatch means provisioning rewrote the text.

## GPU-time-shared layers: probe end-to-end, not pod existence (2026-06-15)

**Symptom.** The Derio Ops board was **all green** while local inference was **down
cluster-wide**: `ai-alert-helper` was the only App showing trouble (Degraded — its `digest`/
`surge-check` CronJobs `curl -f`'d the helper → the helper's LiteLLM call 500'd → `curl` exit 22).
Every Ollama-backed LiteLLM model was returning **500**.

**Root cause (two layers).**
1. **The outage.** gpu-1 holds the cluster's only GPU; the `gpu-switcher` hands it to **one**
   workload at a time — Ollama (Layer 11 inference) **or** ComfyUI (Layer 16 media). When the GPU
   went to ComfyUI, the `ollama` Deployment scaled to `replicas:0` (its App has
   `ignoreDifferences` on `/spec/replicas`, so it stays **Synced/Healthy with 0 pods**). LiteLLM
   completions to `ollama.ollama.svc:11434` then failed with `APIConnectionError ... [Operation
   not permitted]` — **EPERM is Cilium socket-LB's response to a ClusterIP with no endpoints**, NOT
   a dead backend (a dead backend gives ECONNREFUSED). This is a *red herring* that points at a
   network policy; it's actually "zero pods behind the Service."
2. **The blind dashboard.** The `Layer 11 Local Inference Degraded` rule queried the **per-pod**
   `kube_pod_status_ready{namespace=~"ollama|litellm"}` and fired if `< 1`. With 0 Ollama pods
   there are **0 series** — nothing `< 1` to fire on. The rule can only catch "a pod that exists
   but is NotReady," never "the pod was scaled away." `kube_deployment_status_replicas_unavailable`
   is **also** 0 (0 desired → 0 unavailable). LiteLLM emits **no** Prometheus metrics (OSS —
   Enterprise-only). So inference was un-monitored end-to-end, and the alerter that should have
   reported it (`ai-alert-helper`) was itself a victim of the same outage.

**Fix — synthetic end-to-end probes (plan `2026-06-15--obs--gpu-timeshare-health-probes`).**
Two blackbox-exporter modules + VMProbes produce `probe_success{layer="11"|"16"}`:
- `litellm_chat` — a real `POST /v1/chat/completions` (fast `gemma-12b-nothin` alias), auth via the
  LiteLLM master key (`bearer_token_file`, ESO-synced from the existing Infisical
  `LITELLM_MASTER_KEY` to the `monitoring` ns; mounted `optional:true` so the pod — and the blog
  uptime probe — survive a brief unsynced window).
- `comfyui_object_info` — `GET /object_info` asserting a core node (`KSampler`) is loaded, so it
  catches custom-node import failures, not just liveness.

**Honest-but-quiet routing.** Exactly one of inference/media is **always down by design** (whoever
lacks the GPU), so paging on either is pure noise → it'd get muted → silent again. The per-layer
rules carry `gpu_timeshare: "true"` and an **early `continue:false` route to Health Bridge only**
(degraded tile, **no Telegram**; ORDER IS LOAD-BEARING — it must precede the `severity=*` →
Telegram routes, same reason as the cert-canary watchdog). `noDataState: Alerting` so a vanished
probe reads as down, not the old silent `OK`. The **only** pager is `gpu-node-both-down`:
`sum(probe_success{probe_group="gpu_timeshare"}) < 1` (both down → gpu-1/driver dead, both scaled
to 0, or switcher stuck), `severity:critical`, **no** `gpu_timeshare` label (routes normally →
Telegram + health-bridge bug), `for:10m` to ride out the switch-over gap, `noDataState: OK` (both
series absent = scrape gap = monitoring blindness, not a confirmed GPU death).

**Truth table.** Ollama owns GPU → L11 green, L16 degraded(quiet). ComfyUI owns GPU → L11
degraded(quiet), L16 green. Neither → both degraded **+ PAGE**.

**Verify (VMUI, datasource VictoriaMetrics):** `probe_success{probe_group="gpu_timeshare"}` — one
series 1, one series 0 in steady state. Which workload holds the GPU: `kubectl -n ollama get deploy
ollama` vs `kubectl -n comfyui get deploy comfyui` (the `0/0` one yielded the GPU).

---

## Node-shutdown tombstones flood the feature-health alerts (2026-08-02)

**Symptom.** 72 of 236 Grafana rules in state `Alerting`, 48 of them
`Layer 3 Cilium Agent Down`. Telegram lit up. The cluster was entirely healthy.

**What was actually true at the time:**

| Check | Result |
|---|---|
| `kubectl get nodes` | all 7 `Ready` |
| `kubectl -n kube-system get deploy cilium-operator` | `2/2 READY, 2 AVAILABLE` |
| every `Running` pod, ready-containers vs total | **zero** partially-ready pods cluster-wide |
| `cilium-operator` pods | 50 total — 47 `Failed`, 2 `Running`, 1 `Succeeded` |

**Cause.** The Phase 6 `frank.derio.net` retirement ConfigPatch rolled the three
control planes at ~16:2x UTC. As each node drained, the scheduler kept placing
`cilium-operator` replicas onto it and the shutting-down kubelet **rejected**
every one:

```
phase:   Failed
reason:  NodeShutdown
message: Pod was rejected: Pod was rejected as the node is shutting down.
```

That rejection loop minted 47 tombstones in minutes. Kubernetes does **not**
garbage-collect them — `--terminated-pod-gc-threshold` defaults to 12500 — so
kube-state-metrics keeps exporting a NotReady `kube_pod_status_ready` series for
each one indefinitely, and each series keeps its layer's feature-health rule
firing.

This is the same object family as the graceful-shutdown tombstones documented in
`storage-secrets-ssa.md`, but a **different `reason`**: those pods were killed
mid-run (`reason: Terminated`); these were rejected before they ever started
(`reason: NodeShutdown`).

### The tooling bug this exposed

`agents/skills/frank-alert-triage/classify.py` declared:

```python
_TERMINAL_POD_STATES = frozenset({"Succeeded", "Completed", None})
```

Kubernetes has **two** terminal phases, `Succeeded` **and `Failed`**. A pod in
either can never transition back to Ready, so its readiness series is stale in
both cases. Because `Failed` was missing, the classifier muted `Succeeded`
tombstones correctly and escalated `Failed` ones as `unexplained` — 48 false
escalations, i.e. the triage tool pointed at a non-existent Cilium outage.

The runbook already knew about `Failed` tombstones; the classifier did not. When
a gotcha file and the tool that pages disagree, the tool wins in practice.

**Fixed** by adding `Failed` to the terminal set, plus an optional `pod_reason`
kwarg. The reason never changes the verdict — a terminal pod is stale regardless
— but it changes the recommended action:

- `NodeShutdown` / `Terminated` → node-lifecycle artifact, no diagnostic value,
  **safe to delete**.
- any other reason (`DeadlineExceeded` on a timed-out CI job, an app crash) →
  still a false-positive alert, but the pod object **is** the failure evidence.
  Report the reason; do **not** advise deleting it.

### Two traps when diagnosing this

1. **Never read the phase off `kubectl get pods` column output.** A node-shutdown
   tombstone renders as `0/1 ContainerStatusUnknown` — that column is a *display*
   string, not `status.phase` (which is `Failed`). Tooling that greps columns
   sees a vocabulary the API never emits.
2. **Distinguish a tombstone flood from a real outage by the pod names.** Many
   *distinct* pod names from a single ReplicaSet ⇒ tombstones; a genuine outage
   re-alerts on the same pod. Corroborate with the owning workload: a Deployment
   reading fully `AVAILABLE` beside dozens of NotReady pod alerts is the
   signature of stale series.

### Operator cleanup (recommended, not run by the triage skill)

```bash
# Node-shutdown tombstones only — leaves DeadlineExceeded/app failures intact.
kubectl get pods -A --field-selector=status.phase=Failed \
  -o jsonpath='{range .items[?(@.status.reason=="NodeShutdown")]}{.metadata.namespace}{" "}{.metadata.name}{"\n"}{end}' \
  | while read -r ns name; do kubectl -n "$ns" delete pod "$name"; done
```

The alerts resolve on a short delay, not instantly: the deleted pod's readiness
series ages out of VictoriaMetrics on its ~5-minute staleness window.

### Standing exposure — CLOSED, see the next section

Every node reboot regenerates these tombstones, and it still does: nothing
lowers `--terminated-pod-gc-threshold` (a kube-controller-manager flag, i.e. a
Talos ConfigPatch). What changed is that **no feature-health rule reads pod
readiness any more**, so the tombstones no longer have an alert to fire. The
whole folder was moved onto workload availability the same day — see
[The feature-health folder alerts on workload availability, not pod
readiness](#the-feature-health-folder-alerts-on-workload-availability-not-pod-readiness-2026-08-02)
below, which is the durable fix this paragraph originally described as not done.

The triage-tool fix above is still load-bearing: `Failed` pods remain terminal,
they remain uncollected, and any *future* rule written against
`kube_pod_status_ready` would flood again. A tripwire now forbids exactly that
inside the `feature-health` folder.

---

## The feature-health folder alerts on workload availability, not pod readiness (2026-08-02)

The durable fix for the tombstone flood above. **14 rules** in
`apps/grafana-alerting/manifests/alert-rules-cm.yaml` were touched: 12 migrated
off `kube_pod_status_ready` (`layer-3`, `-4`, `-5`, `-6`, `-8`, `-10`, `-12`,
`-13`, `-14`, `-15`, `-19`, `-24`) plus 2 new rules
(`workload-unexpectedly-scaled-to-zero`, `layer-8-observability-collectors-down`).
`layer-25-cicd-down` was already on workload metrics from 2026-05 and is the
in-repo precedent the rest now follow.

**Why the metric had to change, not just the query.** `kube_pod_status_ready`
answers "is this *pod* ready?" The alert wants to answer "is this *workload*
serving?" A terminal pod — `Succeeded` or `Failed` — keeps exporting a NotReady
series forever, because Kubernetes does not garbage-collect terminal pods until
`--terminated-pod-gc-threshold` (default **12500**). Filtering the tombstones out
inside the existing query was considered and rejected: it keeps the wrong
question and doubles the series joined on every evaluation. The workload
counters have no pod dimension at all, so the failure mode is gone by
construction rather than suppressed.

The five metrics now in use:

| Kind | Metric | Notes |
|---|---|---|
| Deployment | `kube_deployment_status_replicas_unavailable` | direct counter |
| DaemonSet | `kube_daemonset_status_number_unavailable` | direct counter |
| StatefulSet | `kube_statefulset_status_replicas - kube_statefulset_status_replicas_ready` | **no `_unavailable` metric exists** |
| desired replicas | `kube_deployment_spec_replicas` | scale-to-0 rule only |
| end-to-end | `probe_success` | layer-8's health-bridge self-probe |

### The threshold inverts — and two polarity traps inside that inversion

Readiness rules fired on `lt 1` ("fewer than one ready"). Unavailability
counters fire on `gt 0` ("more than zero unavailable"). **All 12 migrated rules
flipped `lt 1` → `gt 0`.** Getting this backwards yields a rule that fires
constantly or never, and both look completely plausible in a diff. If a
feature-health rule seems stuck firing or suspiciously silent, check the
threshold polarity against the metric's meaning *first*.

Two things inside that inversion do **not** follow from it — one a *clause*
within a migrated rule, one a *whole rule's* threshold. Both were found by
measuring against the live cluster, and neither is visible by reading:

**1. `probe_success` is 1 on SUCCESS.** It is inverted relative to every
unavailability counter around it. `layer-8-observability-down` unions a
health-bridge `/healthz` probe into its workload branches; carried over verbatim
under the new `gt 0` threshold it would have **fired continuously while
health-bridge was healthy and gone silent the moment it died** — on the sharpest
signal in the folder, at `severity: critical`, produced by the careful obedient
diff. Shipped as `probe_success{instance="…"} == bool 0`, which maps
success→0 / failure→1 and so matches the polarity of the counts it is unioned
with. `== bool` keeps every label except `__name__`, so the surrounding
`label_replace` and `or` are unaffected.

**2. `metric == 0` is a PromQL *filter*, not a comparison.** Without `bool`, it
returns the matching series carrying their **original** value — which for this
filter is always `0`. So `workload-unexpectedly-scaled-to-zero`
(`kube_deployment_spec_replicas{…} == 0`) hands the reduce node a `0` on exactly
the series that should alert, and `gt 0` can **never** fire. Measured:
`kube_deployment_spec_replicas == 0` returned 2 series with value `0`, not `1`.
That rule therefore ships `== 0` + `evaluator: {type: lt, params: [1]}`, which
reads exactly like the pre-migration readiness threshold this
whole change removed. **Do not "tidy" it to `gt 0`: that silently deletes the
rule.** The guard
`test_the_scale_to_zero_rule_fires_on_the_series_its_filter_returns` asserts the
`== 0` / `lt 1` **pairing**, so moving to `== bool 0` requires inverting to
`gt 0` in the same edit. (`== bool 0` + `gt 0` is equally correct and was
rejected on cost only — `bool` drops the filter, pushing all 73 non-excluded
Deployments through the reduce node every minute for a normally-empty signal.)

> So: **"every feature-health rule thresholds at `gt 0`" is false**, and so is
> the narrower "every *workload-availability* rule does". Of the 39 rules in the
> folder, 27 threshold at `gt` and **12 at `lt`** — probes, heartbeat dead-man
> switches, cert-expiry countdowns and the GPU-timeshare rules all legitimately
> ask "is this below a floor?". `gt 0` is the convention for **unavailability
> counters specifically**, not for the folder. Among the workload-availability
> rules, `workload-unexpectedly-scaled-to-zero` is the single `lt 1`, and it is
> documented in-file so nobody mistakes it for a leftover.

### A pod regex is not a workload regex

The old selectors matched pod names, which carry the suffix Kubernetes appends
(`cilium-8x4kt`, `longhorn-manager-p2wjq`). A workload selector matches the
workload **name**. Carrying the regex over literally broke two rules, silently:

```
daemonset=~"cilium-.*"            -> 1 series   [cilium-envoy]           <- TRAP
daemonset=~"cilium.*"             -> 2 series   [cilium, cilium-envoy]
deployment=~"cilium.*"            -> 1 series   [cilium-operator]

daemonset=~"longhorn-manager-.*"  -> 0 series                            <- TRAP
daemonset="longhorn-manager"      -> 1 series   [longhorn-manager]
```

`cilium-.*` drops the **`cilium` DaemonSet** — the agent, the single most
important workload in Layer 3 — while still returning series for cilium-envoy
and cilium-operator, so the rule passes every structural assertion and verifies
"non-empty" against live data while never watching the agent again.
`longhorn-manager-.*` matches nothing at all: zero series, and under
`noDataState: OK` that is perfectly quiet — a rule deleted in all but name.

**Neither is catchable by diff review or by any assertion about rule structure.**
After rewriting a selector from pod-shaped to workload-shaped, assert the
**returned workload names** against `kubectl get deploy,ds,sts` — not merely that
the result is non-empty. Non-empty was true for the broken Layer 3.

### StatefulSets: the subtraction is a default vector match

There is no `kube_statefulset_status_replicas_unavailable`. The rules use
`kube_statefulset_status_replicas - kube_statefulset_status_replicas_ready`,
which is a **default (all-labels) vector match** — a single divergent label
between the two metrics silently drops the series and produces a rule that can
never fire. Verify by counting, not by eyeballing:

```
count(kube_statefulset_status_replicas - kube_statefulset_status_replicas_ready)  -> 13
count(kube_statefulset_status_replicas)                                           -> 13
```

13 in, 13 out, nothing dropped. Both metrics come from the same
kube-state-metrics target so their label sets are identical, which is why
`on(namespace,statefulset)` is unnecessary here. **Re-run that count if a query
ever spans two scrape targets.**

### A Deployment at 0 replicas is usually HEALTHY on Frank

This is the most confusing thing in the area, and `workload-unexpectedly-scaled-to-zero`
exists only because of it. Two independent mechanisms park a Deployment at 0
by design:

1. **The gpu-switcher timeshare.** gpu-1 holds the cluster's only GPU and the
   switcher hands it to one workload at a time, scaling the loser to 0. The set
   is declared in the `WORKLOADS` env var in
   `apps/gpu-switcher/manifests/deployment.yaml`
   (`ollama:ollama:ollama,comfyui:comfyui:comfyui`). Whichever one currently
   holds the GPU is at 1 and the other at 0 — **re-measure at a different moment
   and they swap; neither reading contradicts the other.**
2. **Argo Rollouts with `workloadRef.scaleDown: onsuccess`.** The controller
   scales the Helm chart's Deployment to 0 the moment the Rollout goes Healthy,
   and the Rollout's own ReplicaSets serve the traffic. Live right now:

   ```
   deploy/litellm   spec.replicas=0   available=<none>
   rollout/litellm  desired=5  ready=5  available=5
   ```

   **A `litellm` Deployment reading 0 while LiteLLM serves 5/5 is correct.** A
   naive scale-to-0 rule would have paged on a completely healthy LLM gateway on
   day one.

The rule's exclusions — `namespace!~"ollama|comfyui"`, `deployment!~"litellm"` —
are **CI-derived from those two declarative sources**, not hand-maintained: a
guard parses the `WORKLOADS` env var and every `apps/**/rollout.yaml` for
`workloadRef.scaleDown: onsuccess`, and fails if the rule's alternation literals
do not set-equal the derived sets. The split is not arbitrary either: the GPU
namespaces exist to be timeshared so excluding them wholesale is honest, whereas
`litellm` is an ordinary namespace that merely contains one Rollout-managed
Deployment — a separate guard fails if any namespace holding an `onsuccess`
Rollout is excluded wholesale.

> **Derive the exclusion set from `workloadRef.scaleDown`, never from a
> manifest's prose.** `apps/sympozium-extras/manifests/rollout.yaml` carried a
> leading comment claiming its Deployment was scaled to 0. It was not — the
> `workloadRef` sets no `scaleDown`, so the Argo Rollouts default `never`
> applies and `sympozium-apiserver` runs at 1/1. Anyone reading that comment
> would have excluded a Deployment that is supposed to be up and stopped
> watching it. The comment was corrected on 2026-08-02; the field is the fact,
> the comment is the trap.

### `for:` windows were preserved, not normalised

The design spec said "5m everywhere except DaemonSet rules"; that was wrong and
was reverted. **Swapping the metric a rule watches is not licence to re-tune its
sensitivity** — tightening `layer-6-gitops-down` (ArgoCD, critical) from 10m to
5m raises the chance of firing during a slow rollout, which is the exact
false-positive class this work removes. `layer-25-cicd-down`, the precedent, had
already been left at 10m for the same reason.

What is policy:

- **A rule whose expr queries a DaemonSet metric carries `for: 15m`**, to ride
  out a node drain. Two folder-wide guards enforce both directions (15m ⇒
  DaemonSet metric, DaemonSet metric ⇒ 15m). Today that is `layer-3`, `layer-4`,
  `layer-5` and `layer-8-observability-collectors-down`.
- **`workload-unexpectedly-scaled-to-zero` is the one 15m exemption**, recorded
  in `FIFTEEN_MINUTE_EXEMPTIONS` where the dict *value* is the written
  justification — an entry cannot be added without saying why. Its reason: a
  `Recreate`-strategy Deployment passes through 0 replicas on **every** ordinary
  rollout, and several Frank apps are on `Recreate` precisely because their PVC
  is RWO, so a short window would page on routine hand-deploys of exactly those
  apps. A second guard fails a stale exemption (rule moved off 15m or deleted)
  and a reason under 80 characters.
- **Everything else kept its pre-migration window.** Do not assume the folder is
  uniform — it currently holds `for:` values of `0s`, `0m`, `1m`, `2m`, `5m`,
  `10m`, `15m`, `30m`, `1h`, `2h` and `3h`, with five rules at 10m on purpose.

### Annotations: `$values.B.Value`, not `$value`

In Grafana unified alerting `{{ $value }}` renders the verbose multi-ref form
(`[ var='B' labels={…} value=1 ]`), unreadable in a Telegram message or a
Health Bridge tile. Every migrated rule uses
`{{ $values.B.Value | printf "%.0f" }}` (B is the reduce node in all of them),
matching the pre-existing `vk-bridge-failures` precedent.

Summaries name the **workload**, not the pod: each expr `label_replace`s the
kind-specific label into a common `workload` label plus a lowercase `kind`, so
one template renders `deployment/argocd-server` or `daemonset/cilium` across
branches. `layer-8-observability-down` is the exception — it normalises onto
`component` instead, because its third branch is a `probe_success` series with
no workload to name, and it renders `probe/health-bridge-healthz` alongside
`deployment/…` and `statefulset/…`. Its runbook annotation deliberately
interpolates **nothing**: `rollout status {{ $labels.component }}` would emit
`rollout status probe/health-bridge-healthz`, a paste-able command that is
garbage at 03:00 on a critical alert.

### Verifying a rule change — ArgoCD tells you nothing

**Grafana reads file-provisioned rules at boot and never watches them** (see the
section above on file-provisioned alerting). So ArgoCD `Synced/Healthy` proves
the ConfigMap changed and says **nothing** about what Grafana is evaluating; the
pod must be restarted. Both halves need checking separately:

```bash
# 1. Does the query mean what you think? Read the expr OUT OF the ConfigMap
#    (double YAML load — the CM has ONE data key holding a whole provisioning
#    document) and POST it through Grafana's datasource proxy. Never retype the
#    query: retyping is how "what was verified" and "what ships" diverge.
#    Grafana: PLAIN HTTP on 192.168.55.203 (https gets a TLS reset), basic auth
#    admin / secret victoria-metrics-grafana .data.admin-password in ns
#    monitoring; datasource proxy uid P4169E866C3094E38.
#
#    Query each top-level `or` branch SEPARATELY — a whole-expr result hides a
#    branch that returns nothing.

# 2. Is Grafana actually running it?
kubectl -n monitoring rollout restart deploy/victoria-metrics-grafana
```

What to assert on the result: the **workload names returned** (not just
non-empty), that every series carries the labels the annotations interpolate (an
empty `{{ $labels.workload }}` renders a broken resource path), and the
**values** — every migrated rule should read `0` on a healthy cluster, which is
the quiet state under `gt 0` and would have fired permanently under the old
`lt 1`. That last check is the polarity proof.

### Known coverage limits, deliberately not widened here

Recorded so they are not mistaken for oversights, and not folded into a query
rewrite:

- `layer-13-auth-down` stays **Deployment-only**. The `authentik-postgresql`
  StatefulSet was outside the rule before the migration, and Authentik's
  Postgres going down absolutely breaks SSO — worth its own change, not smuggled
  in under a rewrite.
- `layer-14-vcluster-down`'s namespace regex `vcluster-.*` does **not** match
  `cnc-staging-vcluster` (that namespace is suffixed, not prefixed), so that
  vCluster has never been covered — before or after this migration.
- `layer-8-observability-down` watches Deployments and StatefulSets only. That
  is a **routing** decision, not a hole: folding the `monitoring` DaemonSets back
  in would drag a critical 5m rule to 15m, so they get their own warning-level
  `layer-8-observability-collectors-down` at 15m instead, scoped to the whole
  namespace with no name selector so a third collector is covered automatically.
- **`layer-12-agents-down` no longer watches the replicas that actually serve
  Sympozium.** `sympozium-system` runs `sympozium-apiserver` twice: once from the
  Deployment and once from a blue/green **Argo Rollout** whose `workloadRef` has
  no `scaleDown` (so the default `never` applies and both run). The old pod regex
  matched both sets of pods; `kube_deployment_status_replicas_unavailable{deployment="sympozium-apiserver"}`
  sees only the Deployment's. The Rollout's ReplicaSet — which is what the
  blue/green Service actually fronts — is now **unwatched**, and there is no
  `rollout_*` / `argo_rollouts_*` metric anywhere in `alert-rules-cm.yaml`.
  Unlike `litellm` (covered end-to-end by the Layer 11 probe), Sympozium has no
  compensating probe. This is a genuine narrowing introduced by the migration,
  found in code review; closing it means either a Rollouts-aware metric or an
  end-to-end probe, and either is its own change.

### feature-health alerts DO page Telegram — the folder is not Health-Bridge-only

Believed otherwise throughout this work and corrected at code review, because it
changes what adding a rule here costs. `notification-policy-cm.yaml` evaluates,
in order:

```
canary_watchdog → HB          (continue: false)
canary          → Telegram    (perma-muted, continue: false)
telegram_direct → Telegram    (continue: false)
blog-edge       → AI Helper   (continue: false)
gpu_timeshare   → HB          (continue: false)
health_bridge_only → HB       (continue: false)
severity=critical → Telegram  (continue: TRUE)     ← both of these
severity=warning  → Telegram  (continue: TRUE)     ← precede the folder route
grafana_folder=feature-health → HB (continue: false)
```

So a feature-health rule carrying none of the escape-hatch labels delivers to
**Telegram *and* Health Bridge**. The escape hatches sit above the severity
routes precisely because that is how you opt out — `gpu_timeshare` is the
existing example, keeping the by-design GPU switch off the phone.

Two consequences:

- **The 2026-08-02 flood was noticed because these alerts page.** If the folder
  were Health-Bridge-only, 25 permanently-firing alerts would have sat unseen
  indefinitely.
- **Adding a warning-level rule here adds a pager**, not a dashboard tile. That
  is why `workload-unexpectedly-scaled-to-zero` carries
  `health_bridge_only: "true"`: it watches ~73 Deployments cluster-wide, and two
  procedures this repo documents park a Deployment at 0 for far longer than its
  15m window — the Longhorn instance-manager retirement in
  `storage-secrets-ssa.md` ("scale workloads to 0 and wait for natural detach")
  and the durable scale-to-0 recipe in `frank-argocd.md`. Both are correct
  operator actions. "Someone left a Deployment at 0" is a dashboard fact, not a
  3 a.m. page.

`layer-8-observability-collectors-down` deliberately does **not** carry the
label: a collector dying is worth a page, and it matches how every other
warning-level rule in the folder already behaves.

All of the above is guarded by
`scripts/tests/test_feature_health_workload_metrics.py`, which runs on every PR
via `.github/workflows/repo-tripwires.yml`. The durable parts are the
no-pod-readiness tripwire, the two `for: 15m` policy guards, the exemption-rot
guard and the exclusion-set derivation; the per-uid expectation maps are
migration scaffolding.

### A filter-style rule sits in `NoData` when it is healthy

`workload-unexpectedly-scaled-to-zero` is permanently in `Normal (NoData)` on a
healthy cluster, and that is correct. Its expression is a PromQL **filter**:

```promql
kube_deployment_spec_replicas{namespace!~"ollama|comfyui",deployment!~"litellm"} == 0
```

`== 0` drops every series that does not match, so when nothing is unexpectedly
scaled to zero the query returns **no series at all** — which is precisely the
condition the rule exists to report as healthy. `noDataState: OK` means it never
alerts on that.

This inverts the usual reading. For the twelve migrated rules, whose expressions
always return series, `NoData` means the query is wrong — a typo'd metric name
produces NoData rather than an error, and that is the check worth running after
any rule edit. For a filter-style rule it means the opposite.

Measured 2026-08-03 post-merge: 5 feature-health rules in `NoData`, of which 4
were already there beforehand (the two cert-expiry canary-absent watchdogs,
`Exercise Reminder Stale`, `VK Issue Bridge Failures`). The delta was exactly
this one rule.

So the post-deploy check "no feature-health rule is in NoData" needs a carve-out
for filter-style rules, or it reports a healthy rule as broken. Same PromQL fact
as the `== 0` / `lt 1` threshold pairing documented above, showing up in a
second place.

## A chart's control-plane scrape selects PODS — on Talos the Endpoints object is empty and nothing says so (2026-08-03)

**Frank's `kube-etcd` Service had an empty `Endpoints` object for 148 days, and
every other object in the chain looked correct the entire time.** This is not
"we forgot to configure an etcd scrape". The scrape *was* configured — from the
day the cluster was built — and it was inert, and nothing anywhere reported it.

### The reusable shape

`victoria-metrics-k8s-stack` (and `kube-prometheus-stack`, which it is modelled
on) ships scrape blocks for the control-plane components: `kubeEtcd`,
`kubeControllerManager`, `kubeScheduler`. Each renders a headless Service whose
**selector matches pods by label** — `component: etcd`, `component:
kube-scheduler` — because both charts assume the **kubeadm** layout, where those
components run as labelled static pods.

**Talos does not run etcd as a pod at all.** It is a host system service,
managed by the machine config, invisible to any pod selector. So:

- the Service exists, and `kubectl get svc` shows it, correctly;
- the `VMServiceScrape` exists, and points at that Service, correctly;
- the `Endpoints` object exists and is **empty**, forever;
- vmagent therefore has **zero targets**, produces **zero series**, and logs
  nothing, because there is nothing to fail at;
- ArgoCD reports `Synced/Healthy`, because every object it was asked to create
  exists.

`kubeEtcd.enabled` is **`true` by chart default**, so this state is what you get
by *not* configuring anything. Frank's `apps/victoria-metrics/values.yaml` never
mentioned `kubeEtcd`, and the live objects had been sitting there since day one:

```text
service/…-kube-etcd     ClusterIP   None   2379/TCP   148d
endpoints/…-kube-etcd   <none>                        148d
vmservicescrape.operator.victoriametrics.com/…-kube-etcd
```

Same family as the `maxScrapeSize` whole-response drop above: **a selector or a
limit silently yields nothing, and the only symptom is an absence.** An etcd
problem on this cluster was invisible until it became an apiserver problem.

#### etcd is the only ENDPOINTS failure — but kube-scheduler is a second blind spot of a different species

Two distinct claims live here and they are easy to collapse into one wrong one.

**1. The selector failure is etcd's alone.** The obvious generalisation ("pod
selectors are wrong on Talos, so check the scheduler and controller-manager
too") is **false** as a statement about *Endpoints*. Talos runs kube-apiserver,
kube-controller-manager and kube-scheduler as **static pods** carrying exactly
the `component:` labels the chart expects, so the selector finds them and the
`Endpoints` object populates. Only **etcd** is a host system service, which is
why it is the only component whose Endpoints object is empty.

```text
endpoints/…-kube-etcd        <none>                                                   148d
endpoints/…-kube-scheduler   192.168.55.21:10259,192.168.55.22:10259,…:10259          148d
```

**2. `kube-scheduler` is nonetheless unmonitored — its scrape RESOLVES and then
FAILS.** Populated Endpoints is not coverage. Measured live 2026-08-03:

```text
count(up==0) by (job)                          ->  {job="kube-scheduler"}  3
max_over_time(up{job="kube-scheduler"}[90d])   ->  0, 0, 0
{__name__=~"scheduler_.*"}                     ->  []      (zero series, 148 days)
```

Three targets, three failing scrapes, **zero** scheduler metrics on the cluster
for as long as etcd went unscraped. Talos binds 10259 with TLS/auth that the
chart's default endpoint (`scheme: https` + the ServiceAccount bearer token +
the in-cluster CA) does not satisfy — a different mechanism from etcd's, with
the same outcome. So "`kube-scheduler` reports into `up` like any other job" is
literally true and maximally misleading: it reports `up=0`.

The two failures are worth telling apart because they are diagnosed differently
and fixed differently:

| | `kube-etcd` (fixed here) | `kube-scheduler` (NOT fixed here) |
|---|---|---|
| Endpoints | **empty** — pod selector matches nothing | populated, 3 addresses |
| Targets | zero | three |
| `up` | **series absent entirely** | `0` |
| Cause | Talos runs etcd as a host system service | Talos binds 10259 with TLS/auth the chart default does not satisfy |
| Find it with | `kubectl get endpoints` | `up < 1` — this layer's own idiom |

That second row is the one that matters when reading these numbers: an *absent*
series and a series at `0` are different states, and only the first is NoData.
The consequence is written up under "Ordering" in
`patches/phase08-obs/README.md`: `up` is synthesised by the scraper for every
*configured* target, so a rule reading `up < 1` fires on a resolved-but-failing
scrape and stays silent on one that produces no targets at all.

`kube-scheduler` is left as a known, now-*documented* gap rather than fixed in
passing — the fix is a separate decision about scraping Talos's static-pod
control plane (client cert, or a metrics-bind-address change), not a values typo.

(`kubeControllerManager` is disabled on Frank for an unrelated reason: the
generated Service name is 65 characters and Kubernetes allows 63. It is exposed
to neither failure because it is not scraped at all.)

**The near-miss worth recording:** the first draft of this entry claimed the
scheduler had the same empty-Endpoints shape, on the strength of a
`helm template` render showing a selector-based Service and no `Endpoints`
object. That inference is invalid. **A template render can never show
`Endpoints`** — the API server creates and populates them at *runtime* from
pods matching the selector — so *every* selector-based component looks
endpoint-less in a render, healthy ones included. Confusing render-time with
runtime is a second silent-absence trap sitting directly on top of the first,
and it is why the diagnosis below is deliberately a **live** check and not a
render.

### The diagnosis: TWO checks, because there are two failures

```bash
# 1. Did the scrape resolve any targets at all? An empty ENDPOINTS column is
#    the whole signal for the etcd-shaped failure.
#    NOTE: list them bare, without a label selector. (This is the historical
#    148-day diagnosis. etcd no longer uses an Endpoints object at all; see the
#    ArgoCD exclusion trap further down.)
kubectl -n kube-system get endpoints | grep -E 'etcd|scheduler|controller-manager'

# These two look CORRECT while the scrape is dead. Do not stop here.
kubectl -n kube-system get svc | grep kube-etcd
kubectl get vmservicescrape -A | grep kube-etcd
```

```promql
# 2. Did the targets it DID resolve actually answer? Populated Endpoints is
#    not coverage — this is what catches kube-scheduler, which has three
#    healthy-looking Endpoints and three failing scrapes.
count(up == 0) by (job)
up{job="kube-scheduler"}      # 0 on all three, since the cluster was built
up{job="kube-etcd"}           # 3 series at 1 once this layer is deployed
```

The second check is this layer's own `up < 1` idiom, pointed at the rest of the
control plane. Run both: check 1 finds a scrape with no targets, check 2 finds a
scrape whose targets never answer, and neither check finds the other's failure.

### What made it survive 148 days: the apiserver's storage client

A reasonable person greps `etcd` in VMUI, finds series, and concludes etcd is
monitored. Those series exist **whether or not etcd is scraped**, because they
are exported by the **apiserver**, describing its own client calls into etcd:

| Present the whole 148 blind days (apiserver storage client) | Actually missing (etcd itself) |
|---|---|
| `etcd_request_duration_seconds` | `etcd_server_has_leader` |
| `etcd_request_errors_total` | `etcd_server_leader_changes_seen_total` |
| `etcd_requests_total` | `etcd_server_quota_backend_bytes` |
| `etcd_lease_object_counts` | `etcd_disk_wal_fsync_duration_seconds_bucket` |
| `etcd_bookmark_counts` | `etcd_mvcc_db_total_size_in_bytes` |

The left column tells you the apiserver's storage calls are slow. It cannot tell
you whether the quorum has a leader, how often it re-elected one, how long a WAL
fsync takes, or how close the backend is to its quota.

**This is also the shape of the most plausible future *repair*.** When one of the
etcd rules breaks — a chart bump, a metric rename, a scrape that stops — the
fastest-looking fix is to repoint it at a metric that demonstrably has data, and
every such metric is in the left column. The rule goes green, the dashboard fills
in, and Frank measures the wrong process while believing the gap is closed. That
is why `scripts/tests/test_etcd_scrape.py` asserts the *forbidden* families
(`etcd_request_*`, `etcd_requests_*`, `etcd_lease_*`, `etcd_bookmark_*`) as well
as the allowed ones, for both the alert rules and the dashboard panels.

### The fix, in two files applied by two different tools

```yaml
# apps/victoria-metrics/manifests/vmstaticscrape-kube-etcd.yaml — ArgoCD
apiVersion: operator.victoriametrics.com/v1beta1
kind: VMStaticScrape
metadata:
  name: kube-etcd
  namespace: monitoring
spec:
  jobName: kube-etcd          # the job every layer-2-etcd-* rule selects on
  targetEndpoints:
    - targets: [192.168.55.21:2381, 192.168.55.22:2381, 192.168.55.23:2381]
      scheme: http            # no bearer token, no TLS: 2381 is plain HTTP
      path: /metrics
```

```yaml
# apps/victoria-metrics/values.yaml — ArgoCD
kubeEtcd:
  enabled: false              # stated, not omitted: the chart default is true
```

```yaml
# patches/phase08-obs/omni-configpatch-etcd-metrics.yaml — omnictl, by hand
cluster:
  etcd:
    extraArgs:
      listen-metrics-urls: http://0.0.0.0:2381
```

Port 2381 is etcd's **dedicated metrics listener**: plain HTTP, read-only,
serving `/metrics` and `/health` only, carrying no key material. Scraping 2379
instead would mean handing a scraper an etcd **client certificate**, which also
grants full read/write to all cluster state — a credential whose blast radius
dwarfs the value of a latency histogram.

**Nothing in the repo connects those two files but the port number**, and they
are applied by different tools (`omnictl` out of band, ArgoCD from `main`), so a
typo in either reproduces exactly the silent empty-target failure being fixed.
`scripts/tests/test_etcd_scrape.py` derives the port out of the ConfigPatch URL
and compares it against every port the `VMStaticScrape` dials, and derives the three
control-plane IPs out of the machine table in
`agents/rules/frank-infrastructure.md` rather than restating them.

**And the order between them is NOT free — apply the ConfigPatch first.** The
plan originally said either order was safe, on the reasoning that before the
patch "the target is simply down and every rule sits at `NoData` with
`noDataState: OK`". That is wrong, for the reason the `kube-scheduler` numbers
above already demonstrate: **`up` is synthesised by the scraper for every
configured target** — `1` on a successful scrape, `0` on a failed one — and is
never absent while the target is configured. Declaring the targets is what
creates them, so merging the scrape first hands vmagent three
targets dialling a refused port. They sit at `up=0`, `layer-2-etcd-member-down`
(`up < 1`, `for: 10m`, critical, no `health_bridge_only`) fires ten minutes
later, and the notification policy's root `repeat_interval: 3m` pages Telegram
every three minutes against a healthy quorum. The ConfigPatch is harmless
standalone — a read-only metrics port nothing is scraping yet — so it goes
first. The same asymmetry governs rollback (see the recovery block below).

### Trap: the first fix was a static `Endpoints` object, and ArgoCD never applies that kind

#762 first shipped the GitOps half as chart values: `kubeEtcd.endpoints`, which
makes the chart render a selector-less Service plus a **static** `Endpoints`
object. `helm template` rendered it correctly and every manifest-level test
passed. After the merge (2026-09-13) the scrape had **zero targets**:

```text
ExcludedResourceWarning: Resource /Endpoints victoria-metrics-victoria-metrics-k8s-stack-kube-etcd is excluded in the settings
```

ArgoCD's `resource.exclusions` (`apps/argocd/values.yaml`, the argo-cd chart
defaults) exclude `Endpoints` and `EndpointSlice` cluster-wide, so the object was
dropped on every sync while the Application read `Synced/Healthy`. The Service,
which is not excluded, moved to 2381, so a spot check of the Service looked like
the change had landed. `up{job="kube-etcd"}` never existed, and
`layer-2-etcd-scrape-absent` fired fifteen minutes after the merge, into
health-bridge (frank-ops#126), exactly as designed.

Fixed by the `VMStaticScrape` above, a kind ArgoCD applies. Two consequences for
anyone debugging this layer:

- **Read vmagent's target list, not an `Endpoints` object.** A `kube-etcd`
  Endpoints object, if one still exists, is an empty chart-era leftover. Both old
  label-selector forms (`-l jobLabel=` / `-l k8s-app=kube-etcd`) are obsolete.
- **The job name is declared in one place**, the `VMStaticScrape`'s `jobName`.
  It used to arrive by two hops (`VMServiceScrape.spec.jobLabel` naming a Service
  label). A selector naming a job that does not exist yields no series: for the
  `absent()` watchdog that means firing permanently against a healthy scrape, and
  for every other rule it means NoData, which `noDataState: OK` reads as health.

The general trap, and the repo-wide tripwire for it, is in
`docs/runbooks/frank-gotchas/argocd.md`.

### Recovery / verification commands

```bash
# Is the listener actually open? Ask from INSIDE the cluster, not the laptop.
kubectl -n monitoring exec \
  "$(kubectl -n monitoring get pod -l app.kubernetes.io/name=vmagent -o name | head -1)" \
  -- wget -qO- http://192.168.55.21:2381/metrics | head
# Repeat for .22 and .23. Before the ConfigPatch, all three: Connection refused.

# Does vmagent have the targets? Three 192.168.55.2x:2381 rows, health "up".
# No kube-etcd rows at all means the scrape object is missing.
kubectl -n monitoring get vmstaticscrape kube-etcd
kubectl -n monitoring exec \
  "$(kubectl -n monitoring get pod -l app.kubernetes.io/name=vmagent -o name | head -1)" \
  -c vmagent -- wget -qO- http://127.0.0.1:8429/api/v1/targets \
  | jq -r '.data.activeTargets[] | select(.labels.job=="kube-etcd") | "\(.labels.instance) \(.health) \(.lastError)"'
# Did ArgoCD drop anything? An ExcludedResourceWarning here means a kind in git
# was never applied.
kubectl -n argocd get application victoria-metrics -o jsonpath='{.status.conditions}'

# Did the scrape land? 3 series, all 1, on a healthy cluster.
#   up{job="kube-etcd"}
# And the etcd-side families must exist, not just the apiserver-client ones:
#   etcd_server_has_leader
#   etcd_disk_wal_fsync_duration_seconds_bucket
#   etcd_mvcc_db_total_size_in_bytes

# Is anything ELSE resolving targets and then failing them? (this is what finds
# kube-scheduler: 3 populated Endpoints, 3 failing scrapes, 0 series)
#   count(up == 0) by (job)

# Rollback: revert BOTH halves — remove the VMStaticScrape FIRST (git revert,
# then kubectl delete, because the app is prune: false), then delete the Omni
# ConfigPatch. Deleting the patch alone leaves the scrape in place, so `up`
# reads 0 rather than disappearing: layer-2-etcd-member-down
# PAGES (critical, for: 10m, repeats every 3m) while absent(up{job="kube-etcd"})
# stays empty and the blindness watchdog never fires. See
# patches/phase08-obs/README.md.
```

### The chart's upstream etcd dashboard and VMRule are retired — delete the orphans

While the scrape came from the chart's `kubeEtcd` block, the chart also rendered
an upstream etcd dashboard (ConfigMap
`victoria-metrics-victoria-metrics-k8s-stack-etcd`, title `etcd`, uid
`c2f4e12cdf69feb95caa41a5a1b423d9`) and a `VMRule` of the same name carrying 15
upstream etcd alerts. Neither has a toggle of its own
(`defaultDashboards.dashboards` exposes only `victoriametrics-vmalert`,
`victoriametrics-operator` and `node-exporter-full`); both follow
`kubeEtcd.enabled`. So #762 first shipped with a duplicate of each. The `VMRule`
was always inert, because `vmalert.enabled: false` and alerting on Frank is
Grafana-managed.

`kubeEtcd.enabled` is now **false**, so the chart renders neither. The
Application is `prune: false`, though, so their live copies and the chart's dead
kube-etcd Service, Endpoints and `VMServiceScrape` stay until they are deleted by
hand, after ArgoCD has synced the disable (manual op
`obs-etcd-chart-orphans-delete`, **executed 2026-09-14**). Before that, Grafana
showed two etcd boards, and the one that looked canonical was the dead one:

| | Title | uid | Source |
|---|---|---|---|
| **Curated — the live one** | `Frank Layer 2 — etcd (curated)` | `frank-l2-etcd` | `apps/grafana-alerting/manifests/etcd-dashboard-cm.yaml` |
| Upstream — orphan, delete it | `etcd` | `c2f4e12cdf69feb95caa41a5a1b423d9` | chart-rendered while `kubeEtcd.enabled` was true |

The live etcd alerts are the six `layer-2-etcd-*` rules in
`apps/grafana-alerting/manifests/alert-rules-cm.yaml`. If you find "duplicate etcd
monitoring", the upstream artefacts are the ones to delete.

### A CI platform can be 100% green on "is it replicated" while every pipeline it runs fails

`stoa-status-bridge` failed **100% of its runs for 39 days** (2026-08-02 →
2026-09-10, 298 PipelineRuns) and nothing anywhere registered it. Found by eye,
from the pod count (#790). `layer-25-cicd-down` was `Normal` the entire time —
correctly, because it asks a different question than the one that matters here:
`sum(kube_deployment_status_replicas_unavailable{namespace=~"gitea|tekton-pipelines|zot"})
> 0` is "is the CI *platform* replicated", and the tekton-pipelines-controller
Deployment was healthy throughout. Frank had a rule for "is CI up" and none for
"does CI work", and those are not the same claim.

**The 2026-05-14 rewrite that created this gap was correct, and left it on
purpose-shaped ground.** It moved `layer-25-cicd-down` off
`kube_pod_status_ready` specifically because Tekton task pods report
`Ready=False` by design once they complete, and alerting on that produced a
false-positive flood — the same defect class the rest of this file documents at
length for the other eleven migrated rules. The comment that rewrite left in
`alert-rules-cm.yaml` even names completed task pods accumulating "until a GC
sweep" as the reason to stop counting them. That comment is *why* 292 `Failed`
corpses from `stoa-status-bridge` read as background noise instead of as
signal: the rule that would have reacted to them was deliberately retired, and
correctly so — pod readiness was never the right signal for "did the pipeline
succeed", it was only ever a proxy for "is the platform up", and a proxy that
happened to fire on the platform's actual failure mode by coincidence. Fixing
the false-positive flood and closing the outcome gap needed two different
metrics; only one was in scope in May.

**The signal was there the entire time — it was just never scraped.**
`tekton-pipelines-controller` v1.6.0 has always served
`tekton_pipelines_controller_pipelinerun_duration_seconds{namespace,pipeline,status}`
(a histogram; `status` is `success` or `failed`) on its own `/metrics` endpoint.
There was no `VMServiceScrape` for `tekton-pipelines` at all — not a wrong
selector, not a wrong port, a namespace vmagent had simply never been pointed
at. `{__name__=~"tekton.*"}` returned an empty list from VMSingle when measured
on 2026-09-13, and `git log -S VMServiceScrape -- apps/tekton/` shows no such
manifest was ever declared — the strongest claim the evidence actually supports.
(A hand-applied scrape would not appear in either check, but this repo is
declarative-only bar documented bootstrap secrets.) Closing #790 was therefore two pieces of work, not one:
make the signal visible, then alert on it (spec:
`docs/fr/implemented/specs/2026-09-13--obs--pipelinerun-failure-alerting-design.md`).

**The scrape needs a mandatory drop, or it re-runs the kube-state-metrics
incident against a different target.** Of the controller's 6,572 series,
**5,721 (87.1%) are `tekton_pipelines_controller_taskruns_pod_latency_milliseconds`**,
labelled by TaskRun **pod name** — one new, permanent series per TaskRun ever
reconciled, on a 1-month retention, growing with CI volume forever. That is the
identical unbounded-cardinality shape that took kube-state-metrics to 21.6 MiB
on 2026-07-27, tripped `-promscrape.maxScrapeSize`, and silently blinded every
`kube_*` alert rule in the folder (documented earlier in this file) because
vmagent drops an oversized scrape response **whole**, not trimmed. Nothing
queries that metric. The scrape ships with
`metricRelabelConfigs: [{action: drop, source_labels: [__name__], regex:
tekton_pipelines_controller_taskruns_pod_latency_milliseconds}]`, leaving
851 bounded series — not tidiness, the precondition for adding this scrape
at all without walking straight back into the July incident.

**Historical idle-rule traps (rules retired 2026-10-14).** The outcome ratio
still uses `unless`; the idle examples below explain the retired design, not
the current notification policy. Quiet human-driven CI is not a fault.

**Three PromQL traps, all present in the naive first draft of these rules:**

1. **`unless`, not `and ... success == 0`.** A pipeline that has never
   succeeded since controller start has **no `success` series at all** for it.
   `and ... == 0` is a vector match — the right-hand side must return an actual
   series (value 0) for the match to hold, and an absent series is not a
   zero-valued one. So `failed >= 3 and success == 0` silently drops the whole
   result for exactly the pipelines this rule exists to catch: the ones that
   have never once succeeded. Same family as the `metric == 0`-as-filter trap
   above, one PromQL operator over. `unless` is the set-difference operator —
   "every series on the left with no label-matching series on the right" — and
   an absent right-hand series behaves exactly like the "zero successes" case
   it needs to, whether the right side returns nothing or a real zero.

2. **`or vector(0)` is inert under `sum by (...)`, and the reason is the two
   sides never share a label set to begin with.** The obvious shape for
   watching two pipelines with one rule —
   `sum by (pipeline) (increase(...{pipeline=~"a|b"}[24h])) or vector(0)` — looks
   like a dead-man for both and is not one. `vector(0)` produces a series with
   **no labels at all**. PromQL's `or` returns its right-hand side only where
   the left has **no matching series whatsoever**; it does not fill in missing
   *label values* within an existing result. So if `stoa-status-bridge` still
   has a series and `github-pull-sync` does not, the left side is non-empty,
   the union keeps it completely unchanged, and the dead pipeline contributes
   nothing — the label sets on the two sides of `or` were never going to align
   to produce a per-pipeline zero. It is a switch that only fires when **both**
   watched pipelines go idle simultaneously. The fix is one rule per watched
   pipeline, with a bare `sum(...)` (no `by`) — only a fully unlabelled
   aggregate collapses to a genuinely empty vector over an absent series, which
   is the one condition under which the `vector(0)` fallback can engage at
   all. `sum by (pipeline)(...) or vector(0)` reads as carrying a fallback that
   is not actually reachable.

3. **`absent_over_time()` is the wrong primitive here — it answers "was the
   series missing", not "did the counter move".** The controller keeps
   emitting a pipeline's `pipelinerun_duration_seconds` histogram on every
   scrape once that pipeline has run at least once — the series does not
   disappear when the pipeline stops running, it just stops incrementing. A
   pipeline that ran ten hours ago and hasn't since still has a present,
   unchanging series; `absent_over_time` reads that as "not absent" and sees
   nothing wrong. `increase()` over the same window is the question actually
   meant — "did this counter move" — and correctly reads 0 whether the series
   is present-but-stalled or genuinely absent (via the `or vector(0)` fallback
   above).

**Current policy: compare work, not cadence.** `ci-delivery-check` reads GitHub
main/open-PR heads and Gitea main/`sync-pr-N` refs every five minutes. Mirror
drift gets 30m from the source commit's committer date. Eligible Gitea statuses
on mirrored heads get 10m to match GitHub `gitea-actions/<context>` state,
description and target URL. No eligible statuses is healthy (path filters).
The three new Layer 25 rules hold for 10m: positive overdue counts, explicit
read errors, and missing or older-than-15m completed-check timestamp. The last
uses `absent()` so never-started Jobs and lost Pushgateway data are visible.
Existing outcome/platform/PVC/timeout/reconciler rules remain.

The two `layer-25-idle-*` UIDs have orgId 1 `deleteRules` tombstones; deleting
YAML definitions alone does not delete stored rules. Grafana loads provisioning
on startup. After the merged ConfigMap is applied, use the documented Grafana
restart/reload procedure and read `/api/v1/provisioning/alert-rules`: verify
both idle UIDs are absent, all retained fault rules remain, and the three
`layer-25-delivery-*` rules exist. ArgoCD Synced alone is not that proof.
See `tekton.md` for exact checker and forge diagnostic commands. No forge
writes or synthetic CI events are required for this monitoring path.


### A rule uid over 40 characters takes Grafana down entirely

Grafana caps alert-rule `uid` at **40 characters**, and rejecting one is not a
per-rule outcome. The whole provisioning step fails, the `grafana` container
exits non-zero, and it `CrashLoopBackOff`s:

```
logger=provisioning level=error msg="Failed to provision alerting"
  error="alert rules: invalid alert rule
  cannot create rule with UID 'layer-25-pipeline-idle-stoa-status-bridge':
  UID is longer than 40 symbols"
Error: ✗ invalid service state: Failed ... starting module provisioning
```

Every dashboard, every datasource and every alert rule is down until someone
edits the ConfigMap. There is no partial-success mode and no degraded state —
the pod simply never becomes ready.

**Shipped once, on 2026-09-14 (#797).** `layer-25-pipeline-idle-stoa-status-bridge`
is 41 characters; its sibling `layer-25-pipeline-idle-github-pull-sync` is 39 and
would have been fine. Both were renamed to a `layer-25-idle-<pipeline>` scheme.

**What makes this worth writing down is everything that did not catch it.**
Eleven rule-specific guards in `test_pipelinerun_outcome_alerting.py`, the
folder-wide guards in `test_feature_health_workload_metrics.py` (including one
that asserts uids are non-empty and globally unique), `fr plan self-review`,
four rounds of phase review, and a green CI run all passed it. Every one of
those asks whether a rule is well-*formed*; the limit is Grafana's, so no
amount of reasoning about the rule's content can surface it. Only counting the
characters can.

It also survived the deploy-verification step that was supposed to catch
exactly this class: ArgoCD reported `Synced/Healthy`, the ConfigMap on the
cluster contained the new rules, and the failure appeared only when the pod was
restarted — because **Grafana parses provisioning at boot**. A ConfigMap that
has synced proves nothing about whether Grafana can start with it. The restart
is the test.

**Guard:** `test_no_rule_uid_exceeds_grafanas_forty_character_limit`, scoped to
the entire provisioning document rather than one folder, because the blast
radius is the document. Note `headscale-api-key-expiry-heartbeat-stale` is
already at exactly 40 — the margin is one character, not a comfortable one.

**Recovery**, if it happens again: there is no rollback that helps, because the
ConfigMap and the Deployment are separate objects — rolling the Deployment back
re-mounts the same broken ConfigMap. Suspend `selfHeal` on the
`grafana-alerting` Application, patch the uid in the live ConfigMap, restart the
pod, then land the real fix in git and re-enable `selfHeal`. Restore the
`automated` map *exactly* as it was (`{"selfHeal": true}` — a `--type=merge`
patch REPLACES that nested map, so passing `prune: false` alongside silently
adds drift).


### A rule that FILTERS resolves through NoData — so `noDataState: OK` is load-bearing for resolution

`layer-25-pipeline-failing` was proven end-to-end on 2026-09-14 with a synthetic
always-failing pipeline: it dispatched at 10:33:35Z (a 30-minute gap matching
`for: 30m` exactly) and cleared at 11:38:30Z on the first passing run.

The interesting part is *how* it cleared. Grafana's rule API reports the
resolved instance as **`Normal (NoData)`**, not plain `Normal`. That is
structural, not incidental: the rule's refId A is a FILTER —

```promql
sum by (pipeline) (increase(...{status="failed"}[24h])) >= 3
unless
sum by (pipeline) (increase(...{status="success"}[24h])) > 0
```

— so when the first success lands, `unless` subtracts the only series A was
returning and **A returns nothing at all**. Nothing is NoData, and
`noDataState: OK` is what turns that into `Normal`.

**Consequence.** Hardening this rule to `noDataState: Alerting` is a plausible
change — NoData genuinely can mean the datasource went blind, and several rules
in this folder would be improved by it. Here it would ship a rule that fires
correctly and then **can never stop firing**, because its own success condition
is byte-for-byte indistinguishable from its datasource dying. Any rule whose
query filters rather than thresholds has this property.

The delivery overdue/read-error filters also resolve through NoData. Their
`noDataState: OK` is intentional; the separate timestamp watchdog converts
missing telemetry into an explicit finding with `absent()`.

**Also observed:** the alert named a pipeline that no longer existed, because
the throwaway Pipeline object had been deleted while its counters lived on. The
rule reads the controller's in-memory counters, not live Pipeline objects, so a
deleted pipeline keeps alerting until it succeeds once or the controller pod
restarts. Harmless, but worth recognising rather than chasing.

### PVC capacity alerts read the kubelet, go NoData when unmounted, and repeat every 4h

Nothing alerted on PVC fill until frank#722 (the hermes tool-home expansion in #715 was the prompt). Group `pvc-capacity` in the feature-health folder holds three rules: `pvc-capacity-warning` (above 85% for 30m), `pvc-capacity-critical` (above 95% for 5m) and `pvc-inodes-warning` (above 90% of inodes for 30m).

- **Source.** `kubelet_volume_stats_*`, scraped from the kubelet. It is unaffected by the kube-state-metrics `maxScrapeSize` drop that blinds every `kube_*` rule.
- **Expression.** `100 * max by (namespace, persistentvolumeclaim) (used) / (max by (namespace, persistentvolumeclaim) (capacity) > 0)`. The `max by` collapses the duplicate series that exists briefly while a volume moves between nodes. The `> 0` drops a zero denominator, which would give +Inf and fire forever.
- **NoData.** A volume that is not mounted reports no series. The rule goes NoData and `noDataState: OK` keeps it quiet. Those volumes cannot fill, so this is expected, not a blind spot.
- **Route.** `pvc_capacity="true"` matches a parent route with `repeat_interval: 4h` and `continue: false`; its children are Telegram (continue true) and the Health Bridge. Without it a full volume would re-page every 3m for days until someone expands or prunes it.
- **Live baseline, 2026-10-10.** 36 byte series, top 78.2% (`secure-agent-pod/agent-home`, a PVC since retired 2026-11); inode maximum 34.7%; no zero denominators.
- **First move when it fires.** Check Longhorn provisioning headroom before expanding (see the Storage entry on silently refused expansion in `storage-secrets-ssa.md`), then look for untracked workloads and prunable data.

### Increasing idle windows did not establish CI health — real-work checks replace them

`layer-25-idle-stoa-status-bridge` fired on 2026-10-13 ("0 runs in 6h") with everything healthy: `el-gitea-listener` 1/1 for 33h with no restarts, and the first event after the gap created a PipelineRun immediately. The cause was the window, not the pipeline. The rule's comment justified `[6h]` with "max observed idle gap 0.5h → 12x headroom", measured 2026-09-13. Traffic is human- and CI-driven and bursty (~143 runs/day on average), and the longest idle gap is now 8.3h; four gaps of 6h or more fell inside 3.4 days of retained runs.

- **Dating the drift.** The 30-day hourly series from VictoriaMetrics shows no idle stretch of 5h or more until 2026-10-07, then five of 6h or more. Four weekends fall in that window, so it is not weekend quiet. The 0.5h premise was true when it was written.
- **Why nothing caught it.** The calibration lived in a comment. No test compared the window with an observed gap, so the rule stayed green in review and CI while its premise rotted.
- **Replacement.** The temporary 6h → 24h increase still assumed required human activity. Both idle rules are now retired with deletion tombstones. `test_pipelinerun_outcome_alerting.py` pins real-work predicates and absent telemetry, not dated traffic floors.
- **Measure gaps, not rates.** An average (148/day) hides a bursty source. Exact gaps come from `creationTimestamp` of the retained runs; for a longer base, `increase(...[1h])` over 30d from `vmsingle` and count consecutive empty buckets. The retained PipelineRuns reach back only ~3.4 days.
- **Detection.** A missed mirror ref warns after its 30m grace, the next five-minute check, and Grafana's 10m hold; a missed forwarded status uses a 10m grace plus the same check/hold. Ordinary quiet stays healthy indefinitely.

## Repeat interval: 3m by default, 4h only by label (2026-11-03)

The root notification policy sets `repeat_interval: 3m`, and the `severity=critical` / `severity=warning` routes do not override it. Any firing alert that reaches Telegram through them is re-sent every three minutes for as long as it fires. That is tolerable for a sharp, fast-clearing rule and unbearable for one with a long evaluation window: `layer-25-pipeline-failing` asks "three failures and zero successes in 24h", so after kid-laptops-ci failed three times on 2026-11-02 it would have kept re-paging the same text until a run succeeded or the failures aged out.

Two labels opt a rule into a 4h repeat: `pvc_capacity="true"` (frank#722) and `ci_outcome="true"` (`layer-25-pipeline-failing`, `layer-25-pipelinerun-timeout`). Both routes sit before the severity routes with `continue: false`, and their children re-create the normal delivery: Telegram (`continue: true`) then Health Bridge. A child must not set its own matchers or `repeat_interval`, or it silently drops a receiver or undoes the throttle. Guards: `scripts/tests/test_pvc_capacity_alert.py`, `scripts/tests/test_ci_outcome_alert_repeat.py`, and the route-order pin in `scripts/tests/test_cert_expiry_canary.py`.

The same fix corrected both rules' runbook hints, which hard-coded `-n tekton-pipelines`: kid-laptops-ci runs in its own namespace (#791), so the suggested command listed nothing. They now use `kubectl get pipelinerun -A`.
