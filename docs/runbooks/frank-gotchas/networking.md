# Frank Gotchas — Networking

Long-form companion to the **Networking** section in `agents/rules/frank-gotchas.md`. The hot file has the one-liner index; this file has the full prose, recovery commands, and dated incident notes.

## mosh `--ssh=CMD` argv ordering trap

`mosh --ssh=CMD` appends the positional `[user@]host` as a separate argv token — so `mosh --ssh="ssh user@IP" IP` becomes `ssh user@IP IP mosh-server…`, and SSH treats the second `IP` as the remote command: `bash: IP: command not found`.

Correct shape: put flags only in `--ssh` and put `user@host` in the positional:

```bash
mosh --ssh="ssh -i ~/.ssh/<key>" --server="mosh-server new -p 60000:60015" agent@IP
```

The LB-port-range `--server` pin is also mandatory — without it, `mosh-server` roams the full 60000–61000 default range and most ports aren't forwarded by the Service. Use the per-shell wrappers in `apps/*/client-setup/laptop/` to avoid repeating this.

## Cilium 1.17 FQDN policies need DNS-proxy initialization

Cilium 1.17 FQDN policies fail with "FQDN regex compilation LRU not yet initialized" if no endpoint on the node has previously triggered DNS proxy initialization. Workaround: restart Cilium agent on the node, or use CIDR-based policies until the issue is resolved upstream.

Stale BPF egress rules persist even after deleting the CiliumNetworkPolicy — must also restart the Cilium agent to clear them.

## MixedProtocolLBService — TCP + UDP on a single Cilium L2 LB IP

MixedProtocolLBService — TCP/22 + UDP/60000–60015 on a single Cilium L2 LB IP works on Cilium 1.17 + K8s 1.35. `paperclip-shell` (192.168.55.221, retired 2026-10-04) and `ruflo-shell` (192.168.55.222) both expose SSH and Mosh on the same `LoadBalancer` Service via a multi-protocol port list. No feature gate flip, no annotation, no per-protocol service split. The ports are bound on a single EndpointSlice and answered by the same sidecar Pod. Useful when adding any future shell sidecar — don't pay the complexity tax of two Services.

## `lbipam.cilium.io/ips` alone is NOT a sharing directive

Separate Service objects need `lbipam.cilium.io/sharing-key` to share one LB IP. When you can't merge multiple ports into one `Service` (because the upstream Helm chart splits them, e.g. Gitea's `gitea-http` :3000 and `gitea-ssh` :2222), annotating both Services with the same `lbipam.cilium.io/ips: "<addr>"` does NOT cause Cilium L2 IPAM to coordinate the allocation. IPAM treats each annotation as an independent request, gives the IP to whichever Service it processes first, and leaves the other at `EXTERNAL-IP <pending>` indefinitely with no error event.

The fix is to *also* add `lbipam.cilium.io/sharing-key: "<arbitrary-string>"` (any value, identical across the Services that should share). Cilium documents this as the only mechanism for cross-Service IP sharing when port sets don't conflict.

The Gitea SSH LB stayed pending for 41 days because the chart's split into two Services hid the failure — pipelines clone via the in-cluster ClusterIP so nothing inside the cluster noticed; only operator workstations needing `git@host:repo.git` were affected, and they had quietly switched to HTTPS.

Always check `kubectl get svc -A | grep pending` after deploying any chart that splits one logical service across multiple `Service` objects on a shared LB IP.

Order of preference for "two ports, one IP":
- (a) one Service with both ports if the chart allows it (MixedProtocolLBService gotcha above)
- (b) two Services with matching `sharing-key`
- (c) accept two distinct LB IPs

## Caddy JSON access logs put the vhost in `request.host`, not `_msg`

Hop's Caddy ships JSON access logs to Frank's VictoriaLogs. Every access-log line shares the same `_msg` value — literally `"handled request"`. The requested host lives in a structured field, `request.host`. This trips anyone who reaches for the obvious substring filter:

```logsql
# WRONG — matches zero rows, always. _msg is the constant "handled request".
_time:1d kubernetes.host:hop-1 AND _msg:"blog.derio.net"

# RIGHT — filter the structured field.
_time:1d kubernetes.host:hop-1 AND request.host:"blog.derio.net"
```

The failure is silent: a zero-match filter returns `0`, which reads like "no traffic" rather than "wrong field." It bit the AI digest twice — `surge.py._hour_count` filtered `_msg:"blog.derio.net"` and so could never detect a blog surge, and `facts.build_for_digest` omitted any host filter at all, counting *every* Hop vhost.

Live evidence (2026-05-25): the unfiltered edge total was **15,717 requests/day** across all Hop vhosts (Headscale, Headplane, landing, ACME, bots, probes, blog), while `request.host:"blog.derio.net"` was a small fraction of that. Always scope edge queries to the node with `kubernetes.host:hop-1`, then group or filter on `request.host` for a specific vhost:

```logsql
_time:1d kubernetes.host:hop-1 AND _msg:"handled request" | stats by (request.host) count()
```

## gpu-1 NIC link-flap → Cilium datapath collapse → simultaneous SSH drops on all gpu-1 pods (2026-06-08)

**Symptom.** Two unrelated SSH sessions — to `hermes-agent-shell` (LB `192.168.55.226`) and `secure-agent-pod` (retired 2026-11; LB `192.168.55.215`) — dropped at the *same instant* with `Shared connection to <ip> closed` and exit code **255**. Both pods are on **gpu-1**.

**Misleading "alive" signals.** Both pods were `Running` with `0` restarts; `kubectl exec` into them worked fine; the node was `Ready`; gpu-1 had ~105 GB free RAM. None of the usual Frank failure modes (Longhorn IM leak, `claude install` OOM that kills sshd, memory wedge) applied. The trap: `exec` rides API-server → kubelet → CRI (the node's kubelet stream) and does **not** traverse the Cilium pod datapath, whereas SSH-via-LoadBalancer **does**. So a pod can look perfectly healthy to the control plane while its pod networking is severed.

**Root cause.** gpu-1's onboard Realtek 2.5GbE NIC (`r8169 0000:03:00.0`, `enp3s0`) was physically link-flapping:

```
12:06:43 r8169 enp3s0: Link is Up - 2.5Gbps   → talos assigns 192.168.55.31/24 + default route
12:06:53 r8169 enp3s0: Link is Down           → talos REMOVES 192.168.55.31/24
12:06:56 Up   12:06:57 Down   12:07:02 Up   12:07:03 Down   ...   (every 1-10s)
```

Every link-down strips `192.168.55.31/24` from `enp3s0` — which is Cilium's **direct-routing device**. With the device IP gone, the Cilium agent on gpu-1 cannot (re)initialize its datapath and loops every 10s:

```
level=error msg="Unable to write node config header"
  error="...node_config.h: IPv4 direct routing device IP not found" subsys=datapath-loader
level=warn  msg="Failed to initialize datapath, retrying later" retry-delay=10s
# plus: L2-announce lease renewals fail with TLS handshake timeout to 127.0.0.1:7445 (KubePrism)
```

With the datapath unprogrammed, **all pod traffic to/from gpu-1 dies** — every TCP connection to a gpu-1-hosted pod resets, so every SSH session into a gpu-1 pod drops together. The Cilium errors are a **symptom**; the disease is the physical link. `talosctl` and `kubectl exec` against gpu-1 also flake intermittently during the storm (`connection reset by peer` to apid).

**Trigger.** A **power outage the previous night** (~03:57Z, matching the first `enp3s0` flap and the Cilium agent's "8h ago" restart). The ungraceful power-cycle left the cable/connector marginally seated on a chassis that has **only one NIC port** (no host-side failover). Fine at idle, dropping under 2.5G renegotiation churn. It then escalated from intermittent (over ~8h) to a continuous storm.

**Scope confirmation.** gpu-1 only — `node_network_carrier_changes_total{device="enp3s0"}` over the incident was **76 on gpu-1**, **0 elsewhere**; mini-1 had 3 carrier changes across its entire 97-day uptime, pc-1 had 0. Not the switch, not the LAN.

**Diagnosis commands.**

```bash
source .env
# physical layer — the actual flap
talosctl -n 192.168.55.31 dmesg | grep 'enp3s0: Link is' | tail
# the symptom — Cilium datapath loop
kubectl logs -n kube-system <cilium-pod-on-gpu-1> --since=5m | grep -Ei 'direct routing|datapath|node config'
# prove pod is alive (exec bypasses the datapath) while SSH (via LB) is dead
kubectl exec -n hermes-agent-shell deploy/hermes-agent-shell -- uptime
# scope: carrier changes per node from metrics
curl -sG 'http://<vmsingle>:8428/api/v1/query' \
  --data-urlencode 'query=increase(node_network_carrier_changes_total{device="enp3s0"}[12h])'
```

**Recovery.** Nothing in software — Cilium retries every 10s and self-heals the instant the link is *stably* up. **Do not drain gpu-1**: it is the only GPU node (ollama/litellm/comfyui live there) and both agent pods are hard-pinned (`nodeSelector: kubernetes.io/hostname: gpu-1`), so they'd go `Pending`, not migrate. Fix is physical:

1. **Reseat (or replace) the Ethernet cable; move the *switch-end* port** (host has one port only). Reseating resolved the 2026-06-08 incident — link went quiet, Cilium reloaded the BPF datapath onto `enp3s0` (`cil_from_netdev`/`cil_to_netdev`) within seconds, `cilium-dbg status --brief` → `OK`. Reconnect SSH afterward.
2. **It recurred after the cable reseat → durable driver/power mitigation.** The reseat only downgraded the continuous storm to intermittent flapping (recurred 2026-06-08 13:18/13:30/13:49/20:45, caught by the `layer-1-nic-link-flap` alert). `r8169` flapping is classically PCIe **ASPM** / **EEE** instability that survives reboots (unlike a reseat). The durable fix is prepped as an Omni ConfigPatch: **`patches/phase04-gpu/403-gpu1-pcie-aspm.yaml`** (`machine.install.extraKernelArgs: [pcie_aspm=off]`, gpu-1 machine UUID). Apply in a maintenance window — it reboots the only GPU node:
   ```bash
   omnictl apply -f patches/phase04-gpu/403-gpu1-pcie-aspm.yaml
   talosctl -n 192.168.55.31 read /proc/cmdline | grep -o 'pcie_aspm=off'   # verify after reboot
   # then watch the flap counter go quiet:
   # increase(node_network_carrier_changes_total{instance="192.168.55.31:9100",device="enp3s0"}[30m])
   ```
   If `pcie_aspm=off` doesn't hold, escalate: switch-end cable + different switch port → cap the link to 1G (2.5G negotiation) → NIC replacement (one chassis port, no host-side failover).

**Likely the real cause of the long-standing gpu-1 flakiness.** The `gpu-1.md` gotcha "`kubectl port-forward` flakes regularly with CNI-netns errors on gpu-1 pods only" is very plausibly chronic low-grade link instability on this same NIC, now gone acute. Re-attribute once a durable fix (cable + ASPM) is proven to hold.

### Why none of the existing alerts fired (monitoring gap)

The data was captured perfectly (`node_network_carrier_changes_total` = 76 on gpu-1), but **no alert fired**, because every host/network rule is a binary *down-state* threshold with `for: 5m`:

| Rule | Expr | Why it stayed silent |
|------|------|----------------------|
| Layer 1 Hardware Node NotReady | `kube_node_status_condition{condition="Ready",status="false"}` `for: 5m` | Node never sustained NotReady — kubelet posted `Ready` during each up-window; the 40s node-monitor-grace never elapsed continuously. |
| Layer 3 Cilium Agent Down | `kube_pod_status_ready{pod=~"cilium-.*",condition="true"}` `for: 5m` | The Cilium pod stayed `Running`/`Ready` the whole time — it was *alive and retrying*, not down. Pod-readiness ≠ datapath-healthy. |
| Endpoint Down | `probe_success{probe_group="feature_health"}` `for: 5m` | Blackbox feature-health probes; intermittent up-windows let probes succeed within any 5m, so nothing sustained. |

Two structural blind spots:
- **"Alive but flapping" ≠ "down."** A fast flap is up-on-average and never sustains a 5m down-state, so binary `== false` / `for: 5m` rules are blind to it *by construction*. The correct signal is a **rate of change**, not a state threshold.
- **Scrape aliasing.** `changes(node_network_up{device="enp3s0"}[12h])` registered only **1** — the ~30s scrape sampled "up" most times and missed the sub-10s flaps. The kernel **counter** `node_network_carrier_changes_total` caught all 76. Alert on the counter's rate, never on the up/down gauge.

**The fix** — the `layer-1-nic-link-flap` rule (`apps/grafana-alerting/manifests/alert-rules-cm.yaml`, added in the 2026-06-08 `obs--nic-link-flap-alert` plan) fires on flap *rate* regardless of state-sustain or scrape interval:

```
increase(node_network_carrier_changes_total{device=~"en.*|eth.*"}[30m]) > 6
# folder feature-health, severity warning, github_issue frank-ops#1 → Telegram + Health Bridge
# annotations template {{ $labels.instance }} / {{ $labels.device }} (the metric has
# instance+device, NOT node); for: 0m (the 30m window is the smoothing).
```

The 30m window catches *sustained* flapping (≥6 changes/30m) while staying reboot/replug-safe: `increase()` is counter-reset-aware, so a reboot (~1 boot link-up) and a cable replug (≤2) stay under the threshold. A node-down alert would also help if it triggered faster, but the flap-rate rule is the precise catch — it fires once flapping is sustained, well before a full storm severs connectivity. (A *truly* sparse fault — one flap per ~10 min — stays under threshold by design; no rate threshold can catch that without also flagging routine reboots.)

## External-edge death: re-front orphaned `*.frank.derio.net` names on in-cluster Traefik

When the **external edge** that fronts a domain dies (2026-06-20: the frank-omni Pi 5 — it was Omni + the Docker-Traefik edge + the cert-minter for `*.frank.derio.net`; see `omni.md`), the in-cluster Traefik (`192.168.55.220`) can take the orphaned names over with **zero consumer edits** — the apps hard-code their `*.frank.derio.net` hostnames (Grafana `root_url`, OAuth `redirect_uris`, the kube-apiserver `oidc-issuer-url`, `AUTHENTIK_HOST`) and those resolve by *name*, not by pod.

### Symptom

`*.frank.derio.net` resolves to the in-cluster Traefik LB (`.220`) but the browser gets **`ERR_CERT_AUTHORITY_INVALID`**, and — because the `security-headers` middleware sets **HSTS with `includeSubDomains`** — it's a **hard block with no "proceed" button** (not a normal click-through cert warning). The tell:

```bash
echo | openssl s_client -connect 192.168.55.220:443 -servername <name>.frank.derio.net 2>/dev/null \
  | openssl x509 -noout -subject
# subject=CN=TRAEFIK DEFAULT CERT   ← Traefik got the SNI but has NO IngressRoute for that Host,
#                                     so it served its self-signed fallback cert.
```

### Fix — an IngressRoute mirroring the `.cluster` twin

For each orphaned name, add an `IngressRoute` to `apps/traefik/manifests/ingressroutes.yaml` that **mirrors its working `*.cluster.derio.net` counterpart** (same backend `service`, same `entryPoints`), matches `Host(`<name>.frank.derio.net`)`, and serves a `*.frank.derio.net` cert. ArgoCD (the only surviving apply path while Omni is down) syncs it, and **Traefik re-mints the cert itself** via its existing Cloudflare DNS-01 resolver — the `CF_DNS_API_TOKEN` is scoped to the whole `derio.net` zone, so it issues `frank.` certs exactly as it does `cluster.` ones (DNS-01 only needs a TXT in the zone, no public reachability). One `*.frank.derio.net` wildcard cert covers all of them.

```yaml
    - match: Host(`grafana.frank.derio.net`)
      kind: Rule
      middlewares:                      # see the forward-auth trap below
        - name: ip-allowlist
        - name: security-headers
      services:
        - name: victoria-metrics-grafana
          namespace: monitoring
          port: 80
  tls:
    certResolver: cloudflare
    domains:
      - main: "*.frank.derio.net"
```

`auth.frank.derio.net` additionally needs an operator **DNS flip `.10 → .220`** (it was a dedicated A record at the dead Pi); the other legacy names already resolve to `.220`.

### The forward-auth `.frank` 404 trap

Do **not** blindly copy the `authentik-forwardauth` middleware from the `.cluster` route. Authentik's proxy providers are registered with `external_host: *.cluster.derio.net`, so the forward-auth check **404s on the `.frank` host** — and the 404 comes **from Authentik** (`x-powered-by: authentik`, `x-authentik-id` on the response), not from Traefik or the backend. Authentik simply has no application matching that Host. Adding `.frank` to the providers needs a blueprint `external_host` change **plus** the manual outpost-assignment ORM step, which needs `kubectl exec` (unavailable while Omni is down).

Split by whether the backend **self-authenticates**:

- **Auth-less UIs** (`longhorn-frontend`, `hubble-ui`) genuinely need the gate → **keep** `authentik-forwardauth`. (These work on `.frank` only because their providers happen to carry a legacy `.frank` redirect URI; you'll see a clean `302 → auth.frank.derio.net/.../authorize`.)
- **Self-authing apps** (Grafana OAuth, Infisical, Paperclip better-auth, n8n owner account) never needed it → **drop** `authentik-forwardauth` from their `.frank` route. They fall back to native login, still behind the LAN-only `ip-allowlist`. This drops the SSO *gate* on `.frank` for the outage window (native login + LAN-only instead); restore it when the edge returns.

### Verify

```bash
# valid cert + reaches the backend (NOT TRAEFIK DEFAULT CERT, NOT Authentik):
curl -sS -m10 https://<name>.frank.derio.net/ -o /dev/null -w 'http=%{http_code} ssl_verify=%{ssl_verify_result}\n'
echo | openssl s_client -connect 192.168.55.220:443 -servername <name>.frank.derio.net 2>/dev/null \
  | openssl x509 -noout -subject -issuer -enddate
# who answers — the backend (good) vs 'x-powered-by: authentik' (forward-auth still intercepting):
curl -sS -m10 -D- https://<name>.frank.derio.net/ -o /dev/null | grep -iE '^HTTP|x-powered-by|^location'
```

**TEMPORARY** — these routes are commented as such in the manifest. Revert when the replacement edge (the Proxmox/Omni rebuild, `omni.md`) restores the original front door, or fold the names into the `frank.derio.net` retirement (`docs/fr/implemented/specs/2026-06-01--net--frank-derio-net-retire-design.md`). Incident: #590 (auth) / #591 (8 services) / #592 (forward-auth split), 2026-06-20.

## Static Talos interface with no `nameservers` → public-DNS fallback → time-sync boot hang

**Signature:** a node that **pings but is dead** — ICMP replies on its IP, but Talos `apid` (`:50000`) refuses/does not answer, `kubectl get node` shows `NotReady` ("Kubelet stopped posting node status"), and Omni siderolink shows `CONNECTED: false`. The console (F3 → Summary) shows `CONNECTIVITY: OK` yet the log spams:

```
[talos] error serving dns request {"component":"dns-resolve-cache","error":"read udp <ip>:xxxxx->192.168.10.12:53: i/o timeout"}
[talos] failed looking up "time.cloudflare.com" ... controller":"time.SyncController" ... i/o timeout
[talos] task startAllServices (1/1): service "apid" to be up, service "kubelet" to be up
```

**Root cause (gpu-1, ~12h outage, 2026-07-12).** A Talos interface configured **`dhcp: false`** with a static address but **no `machine.network.nameservers`** falls back to Talos's built-in **public** resolvers `1.1.1.1` / `8.8.8.8`. The homelab **blocks public DNS network-wide by ACL** (internal DNS is enforced). So the host resolves **nothing**:

1. Static interface, no nameservers → public-DNS fallback (`1.1.1.1`/`8.8.8.8`).
2. Public DNS ACL-blocked → every lookup `i/o timeout`.
3. NTP server `time.cloudflare.com` is a **hostname** → can't resolve → **time never syncs**.
4. Talos **gates service startup on time-sync** → `apid`, `kubelet`, `siderolink` block **forever**. Network is up (ICMP + gateway reachable, `CONNECTIVITY: OK`), the service layer is dead.

**Why only static hosts hit it.** The minis / raspis / pc-1 use **DHCP**, and the DHCP server hands them the internal resolvers `192.168.10.11` / `192.168.10.12`. gpu-1 was the **first static-networked host** in the fleet, so it was the first exposed. Every other host silently depended on DHCP-provided DNS.

**A NIC/switch swap does NOT fix it.** During the incident, moving gpu-1 between its USB 2.5G adapter and the onboard NIC, and between the Omada and unmanaged switches, only changed *which IP pinged* — never whether Talos booted. Public DNS is blocked on every path to the internet, independent of NIC. (Two red herrings surfaced and were ruled out: an Omni-Pi cold-boot **clock-jump** — future-dated logs, self-corrected by NTP, Omni was NOT wedged; and a transient **duplicate-IP** when both NICs were cabled at once, USB static `.31` + onboard DHCP-reservation `.31` — the fix there is one NIC at a time.)

**Fix (declarative, fleet-wide).** A cluster-wide Omni ConfigPatch sets the internal resolvers for **every** host so none silently depends on DHCP:

```
# patches/phase01-node-config/02-cluster-wide-nameservers.yaml  (id: 102-cluster-nameservers)
machine:
  network:
    nameservers: [192.168.10.11, 192.168.10.12]
```

Applied staged via `omnictl apply -f` (manual-op `net-apply-cluster-nameservers`), gpu-1 first (the static host proves the mechanism — DHCP does not supply *its* DNS). A repo guard `scripts/tests/test_cluster_wide_nameservers.py` fails if any static-NIC patch (`dhcp: false` + `addresses`) ships without this cluster-wide patch. Static-NIC patches (e.g. `patches/phase04-gpu/404-gpu1-usb-25g-nic.yaml`) must **not** add their own nameservers — the cluster patch is the single source of truth.

**Emergency unblock (if you must boot a static host before the patch is live):** temporarily allow that host → `1.1.1.1`/`8.8.8.8:53` (or its intended internal resolvers) through the ACL so it resolves → syncs time → boots → connects to Omni → then apply the declarative patch and re-tighten. There is no console-only workaround if nothing the host can reach answers `:53` (the gateway `192.168.55.1` does **not** run DNS).

## Caddy vhosts whose backend may not exist yet: use `handle_errors`

**2026-07-25, www.derio.net.** Replacing a static `respond` with a
`reverse_proxy` is not a neutral swap. Before the change the vhost served a
holding page unconditionally; after it, any moment the backend Service has no
ready pod the visitor gets a **502** — strictly worse than what was there
before.

That bites hardest on the very first deploy, when the backend image does not
exist yet (here: the site image is only built after an operator-run enrollment
of the source repo into the Gitea mirror, which necessarily happens *after* the
GitOps merge).

The fix is to make degradation explicit:

```
www.derio.net {
  log
  crowdsec
  import security_headers
  reverse_proxy www.www-system.svc:8080
  handle_errors {
    respond "Coming soon." 200
  }
}
```

Two things this buys:

1. **It decouples the merge from the operator's manual pass.** The PR can land
   whenever; the site simply keeps serving the holding page until the first
   image is promoted. Without it the merge and the enrollment must be
   choreographed, which is exactly the kind of ordering constraint that gets
   forgotten.
2. **It keeps paying in steady state.** A crashed pod, a bad image, or a
   rolling update shows visitors a holding page instead of a gateway error.

The deployment's image is pinned to a 40-zero sha for the same reason — a sha
that cannot resolve, so nothing accidentally serves a stale or unintended
image before the first real promotion.

Trade-off to know: `handle_errors` will also mask a genuine backend fault
behind a friendly 200. The blackbox probe therefore checks
`https://www.derio.net` for reachability, and the real signal that the site is
serving *content* rather than the fallback is the deploy verification step
(`curl -s https://www.derio.net | grep counter.derio.net`).

## MagicDNS verification is vacuous under the homelab wildcard

**Date:** 2026-08-02 · **Layer:** edge · Spec:
`docs/fr/implemented/specs/2026-08-02--edge--litellm-mesh-dns-design.md`

Homelab DNS (192.168.10.11/12) serves a **wildcard** `*.cluster.derio.net →
192.168.55.220` (Traefik's LB). Measured:

```
dig +short @192.168.10.11 nope-xyz.cluster.derio.net              -> 192.168.55.220
dig +short @192.168.10.11 definitely-not-a-service.cluster...     -> 192.168.55.220
```

The zone is **not public** — Cloudflare DoH returns `Status: 3` (NXDOMAIN) for
every `*.cluster.derio.net` name — so the wildcard only applies on the LAN or
through a subnet router.

### Why this breaks verification

A Headscale `extra_records` entry that points at Traefik (`192.168.55.220`) is
**indistinguishable from the wildcard**. So a verification step like

```
dscacheutil -q host -a name litellm-api.cluster.derio.net   # expect 192.168.55.220
```

passes identically whether the record exists, was never added, or the headscale
restart silently failed. It is not a weak check; it is a check that cannot fail.
This shipped into a plan's manual phase and was caught only in review — the
operator would have run it immediately before travelling and read green.

### The discriminating check

Only a record whose value **differs** from the wildcard proves anything:

| Name | Value | Discriminates? |
|---|---|---|
| `gitea-ssh.cluster.derio.net` | `192.168.55.209` | yes |
| `litellm-lb.cluster.derio.net` | `192.168.55.206` | yes |
| `litellm-api.cluster.derio.net` | `192.168.55.220` | **no — same as wildcard** |

Since all `extra_records` live in one ConfigMap and are loaded by one restart,
proving a discriminating one proves the rest.

### Run three lookups, not one

```bash
sudo dscacheutil -flushcache; sudo killall -HUP mDNSResponder   # or you replay the pre-change answer
dscacheutil -q host -a name gitea-ssh.cluster.derio.net    # -> .209  POSITIVE control: MagicDNS is answering, and outranks the wildcard
dscacheutil -q host -a name nope-xyz.cluster.derio.net     # -> .220  NEGATIVE control: this is what the wildcard says
dscacheutil -q host -a name litellm-lb.cluster.derio.net   # -> .206  PROOF: differs from the wildcard
```

Reading the three together separates failure modes that a single lookup
conflates:

- `gitea-ssh` = `.220` → you are **not on the tailnet**, or Tailscale DNS is
  toggled off. Nothing to do with the change under test.
- `gitea-ssh` = `.209` but `litellm-lb` = `.220` → the **headscale restart did
  not take effect**; it is still serving its boot-time map.
- `litellm-lb` = `.206` → the new map is live.

macOS has no `getent`; use `dscacheutil -q host -a name`. On Linux mesh nodes
(the laptops, argonath) `getent hosts <name>` is correct.

### Related

Same family as ArgoCD's "`Synced` can mean synced to a STALE revision"
(`argocd.md`) and the `configMapGenerator` traps in
`storage-secrets-ssa.md`: in each, a check runs, reports success, and is
measuring something other than what the reader believes. The general defence is
a negative control — assert that something which *must* fail actually does.

## Pinned L2 announcement for `externalTrafficPolicy: Local` Services

Symptom: `curl http://192.168.55.212:3100/` from the LAN fails instantly with `Couldn't connect` (connection refused in single-digit ms), while the Traefik hostname works and ArgoCD is green. A timeout would mean nobody announces the IP; a fast refusal means a node DID answer ARP but has no local endpoint.

Cause: Cilium 1.17 elects the L2 announcer per Service among all nodes the matching policies allow, and does not exclude nodes without a local endpoint for `Local` traffic. `default-l2-policy` has no `nodeSelector`, so raspi-1 won the `cilium-l2announce-paperclip-system-paperclip-lb` lease (2026-10-09) and kept renewing it; the only pod runs on gpu-1 (Deployment `nodeSelector`).

Fix (2026-11-14): label the Service `l2.derio.net/pinned: gpu-1`; `pinned-gpu-1-l2-policy` selects that label + node gpu-1; `default-l2-policy` gets `serviceSelector: DoesNotExist(l2.derio.net/pinned)`. Policies are additive, so the exclusion is required. The lease moved to gpu-1 within ~5 s of the default-policy edit; `.212` then answered 200 and a forged `X-Forwarded-For: 203.0.113.9` request logged the client's real address and a 403. Leases of the other 19 LoadBalancer Services were untouched.

Check: `kubectl -n kube-system get lease cilium-l2announce-<ns>-<svc> -o jsonpath='{.spec.holderIdentity}'` must equal the pod's node. If the pod ever moves, move the label value and the policy's node with it (the guard compares the Deployment `nodeSelector`).

