<!-- fr:journal-schema=5 -->
# Journal: 2026-12-19-fix-gitea-runner-dind-network

<!-- fr:journal kind=repro scope=debug id=tls-stall-bridge created=2026-12-19T07:59:45+00:00 -->
### tls-stall-bridge · repro · Nested bridge containers stall after TCP connect

From the live DinD daemon, unprivileged curl in a default-bridge container (eth0 MTU 1500) reached TCP connect in about 15 ms to packages.microsoft.com 13.107.213.45 and 13.107.246.45 and codeload.github.com 20.250.119.71, then hit the 10 s timeout before TLS completed. Port 80 to the same Microsoft IP returned 307 immediately. The same tests from --network host (pod netns, MTU 1280) completed TLS every time. Some GitHub 140.82.x.x IPs succeeded from the bridge, which fits a server that learned a smaller path MTU earlier.
