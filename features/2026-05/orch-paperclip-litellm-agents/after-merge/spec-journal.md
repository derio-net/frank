<!-- fr:journal-schema=6 -->
# Journal: 2026-05-orch-paperclip-litellm-agents

<!-- fr:journal kind=discovery scope=spec id=recovered-checks-57d51205 created=2026-12-20T18:31:37+00:00 -->
### recovered-checks-57d51205 · discovery · Historical post-merge checks for #294 (P2.T4.S2 and P2.T4.S3)

Source: [57d512056343](https://github.com/derio-net/frank/blob/57d512056343d747f6c2a08dc5ef29edccb0b5f5/docs/superpowers/plans/2026-05-17--orch--paperclip-litellm-agents/02.yaml). Historical evidence only; no new execution, authorization or gate decision.

- P2.T4.S2 — 2026-05-17T18:24:27+00:00 — PASS post-merge. ConfigMap content matches git exactly. XDG_CONFIG_HOME=/etc/paperclip/opencode-base confirmed. opencode 1.15.3 (image-baked, /usr/local/bin/opencode) in use — image bumped to sha-93cd933 (v2026.517.0) ships 1.15.3 directly.

- P2.T4.S3 — 2026-05-17T18:24:27+00:00 — PASS post-merge. 'opencode run -m litellm/qwen-coder-14b say ping' succeeded (note: -p flag changed to --password in v1.15.3; message is now positional). Output: '> build · qwen-coder-14b'. LiteLLM log confirms POST /v1/chat/completions 200 OK from paperclip pod IP 10.244.10.19.
