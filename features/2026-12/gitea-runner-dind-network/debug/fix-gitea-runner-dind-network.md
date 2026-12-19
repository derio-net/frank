<!-- fr:journal-schema=6 -->
# Journal: 2026-12-19-fix-gitea-runner-dind-network

<!-- fr:journal kind=repro scope=debug id=tls-stall-bridge created=2026-12-19T07:59:45+00:00 -->
### tls-stall-bridge · repro · Nested bridge containers stall after TCP connect

From the live DinD daemon, unprivileged curl in a default-bridge container (eth0 MTU 1500) reached TCP connect in about 15 ms to packages.microsoft.com 13.107.213.45 and 13.107.246.45 and codeload.github.com 20.250.119.71, then hit the 10 s timeout before TLS completed. Port 80 to the same Microsoft IP returned 307 immediately. The same tests from --network host (pod netns, MTU 1280) completed TLS every time. Some GitHub 140.82.x.x IPs succeeded from the bridge, which fits a server that learned a smaller path MTU earlier.

<!-- fr:journal kind=ruled-out scope=debug id=netfilter-drop created=2026-12-19T07:59:50+00:00 -->
### netfilter-drop · ruled-out · DinD netfilter does not drop the flows

iptables in DinD uses nf_tables only (legacy tables empty). FORWARD and all Docker chains accept, isolation and DOCKER drop counters are zero, NAT is the standard MASQUERADE of 172.17.0.0/16, and conntrack holds few entries. A container on the same bridge succeeded once its own MTU was 1280, so neither the backend nor NAT or conntrack causes this.

<!-- fr:journal kind=root-cause scope=debug id=mtu-mismatch created=2026-12-19T07:59:56+00:00 -->
### mtu-mismatch · root-cause · Docker in the pod keeps a 1500-byte MTU behind a 1280-byte pod path

Cilium gives the pod eth0 MTU 1280, but dockerd defaults docker0 and new bridges to 1500. Nested containers therefore advertise MSS 1460. The server sends segments larger than the path into the pod can carry. They are lost unless the server learns a smaller path MTU, so the TLS server flight stalls after a successful connect. Setting only the test container eth0 to 1280 (NET_ADMIN in its own netns) made 9 of 9 TLS handshakes succeed to the same three IPs that failed at 1500.

<!-- fr:journal kind=finding scope=debug id=pod-mtu created=2026-12-19T08:01:53+00:00 state=fixed -->
### pod-mtu · finding [fixed] · Start DinD with the pod MTU for the default and new bridges

Commit 0a6864ec5b replaces the DinD container args with a start command. It reads /sys/class/net/eth0/mtu and execs the image's dockerd-entrypoint.sh with the unchanged --host=tcp://0.0.0.0:2375. It adds --mtu and --default-network-opt=bridge=com.docker.network.driver.mtu at the same value. Empty, non-numeric, leading-zero, below-1280 and above-9000 values make the container fail to start. Docker documents --mtu for the default bridge and default-network-opts for new networks. The Kid CI Molecule platforms do not declare networks, so they use the default bridge. Image pin, privileges, env and volumes are unchanged. New tests run the command with stubbed cat and entrypoint for 1280, 1450 and 9000 and seven invalid values. The shape test pins the image and host flag. Isolated test_gitea_runner_app, capacity and alert tests: 28 passed. ruff passed. In the live DinD container, the command with exec replaced by printf produced --mtu=1280 and the matching default network option. The runner was not restarted.

<!-- fr:journal kind=review scope=debug id=runner-mtu-review created=2026-12-19T08:07:29+00:00 -->
### runner-mtu-review · review · Independent review of the DinD pod-MTU fix

RunnerMtuReview read 0a6864ec5b and judged it correct. Quoting, busybox compatibility, entrypoint and TLS paths, exec signal handling, scope and tests all held. Its one finding concerned documentation.

```review-findings
d-r1 | in | MTU black-hole gotcha missing from agents/rules/frank-gotchas.md and docs/runbooks/frank-gotchas/tekton.md, against the repo's gotcha convention
```

<!-- fr:journal kind=finding scope=debug id=d-r1 created=2026-12-19T08:07:29+00:00 state=open review_scope=in -->
### d-r1 · finding [open] (reviewer: in scope) · The MTU gotcha is missing from the repository's gotcha index

Frank records each new gotcha in agents/rules/frank-gotchas.md and in the matching runbook. This fix only had a manifest comment.

<!-- fr:journal kind=finding scope=debug id=d-r1-resolved created=2026-12-19T08:07:29+00:00 state=fixed resolves=d-r1 -->
### d-r1-resolved · finding [fixed] · resolves d-r1: The MTU gotcha is missing from the repository's gotcha index

Commit 657145d9be adds the index entry and a tekton.md section with symptoms, cause, guard test and post-rollout check. validate-agent-config.sh passed. 66 runner and documentation tests passed under fr 10 or a version-independent test environment.
