<!-- fr:journal-schema=5 -->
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
