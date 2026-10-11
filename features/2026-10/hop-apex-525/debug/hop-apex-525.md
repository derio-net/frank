<!-- fr:journal-schema=6 -->
# Journal: 2026-10-10-hop-apex-525

<!-- fr:journal kind=repro scope=debug id=d8d6d242ed72 created=2026-10-10T18:13:11+00:00 -->
### d8d6d242ed72 · repro · derio.net apex answers Cloudflare 525

curl https://derio.net/ -> 525 (apex A proxied: 188.114.96.3/97.3). Direct origin probe: `openssl s_client -connect 91.99.8.121:443 -servername derio.net` -> TLS alert 80 internal_error; same probe with SNI www.derio.net -> CN=www.derio.net, verify ok.

<!-- fr:journal kind=root-cause scope=debug id=d999459d964d created=2026-10-10T18:13:20+00:00 -->
### d999459d964d · root-cause · Hop Caddyfile has no derio.net vhost, so Caddy holds no apex cert

clusters/hop/apps/caddy/manifests/files/Caddyfile defines www.derio.net but not derio.net. Caddy only issues certs for named site addresses, so an apex SNI handshake fails with internal_error and Cloudflare (proxied) reports 525. Caddy issues via acme_dns cloudflare (DNS-01), so adding the vhost yields a valid cert regardless of the record being proxied; no DNS change is required for the fix. Issue item 3 (handle_errors re-import) is already on main; item 2 (real www image) is live state, outside this repo change.

<!-- fr:journal kind=finding scope=debug id=b05cc7e4545f created=2026-10-10T18:16:35+00:00 state=fixed -->
### b05cc7e4545f · finding [fixed] · Apex vhost added: derio.net 301s to www.derio.net{uri}

Caddyfile gains `derio.net { log; crowdsec; redir https://www.derio.net{uri} permanent }`. Pinned by scripts/tests/test_caddy_apex_vhost.py (3 tests, red before the fix, green after), which also asserts the apex sends no HSTS (includeSubDomains from the apex would cover every *.derio.net). Verified with `caddy adapt` on the production image ghcr.io/derio-net/caddy-cloudflare:2.11.3: route host=derio.net -> crowdsec -> static_response 301 Location https://www.derio.net{http.request.uri}. Kustomize configMapGenerator rolls the Caddy pod on merge (a few seconds of public-edge downtime, Recreate+hostPort).

<!-- fr:journal kind=review scope=debug id=b00090fc6268 created=2026-10-10T18:17:48+00:00 -->
### b00090fc6268 · review · Self-review: one finding, fixed (crowdsec/log on a proxied vhost)

Finding (in scope, fixed): the first cut gave the apex `log` + `crowdsec` for parity with www. The apex record is Cloudflare-proxied, so remote_ip is always a CF edge: the bouncer could only ban a Cloudflare POP and the logs would feed CrowdSec signals naming Cloudflare. Removed both; pinned by test_apex_neither_bounces_nor_logs_cloudflare_edges. Also checked: Cloudflare 525 implies SSL mode Full/Full(strict), which the DNS-01 Lets Encrypt cert satisfies, so no DNS/Cloudflare change is required. Out of scope (not filed by me, offered to operator): no blackbox probe covers the apex; www still serves the holding page (live state: site image).
