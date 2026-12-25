<!-- fr:journal-schema=6 -->
# Journal: 2026-12-hermes-anthropic-usr-key--hermes-anthropic-usr-key

<!-- fr:journal kind=repro scope=debug id=5854ebcb2466 created=2026-12-25T12:02:27+00:00 -->
### 5854ebcb2466 · repro · hermes jobs on provider anthropic fail with "credit balance is too low" although the account has credit

In the hermes container with HOME=/opt/data HERMES_HOME=/opt/data: `hermes -z "Reply with the single word: pong" --provider anthropic -m claude-haiku-4-5` returns HTTP 400 credit balance too low. The same key in a plain Messages API call returns 200, with x-api-key and with Bearer alike.

<!-- fr:journal kind=ruled-out scope=debug id=00beabbbaf19 created=2026-12-25T12:02:38+00:00 -->
### 00beabbbaf19 · ruled-out · Exhausted credit, or a wrong key

A plain request with the stored key returns 200. The key and its credit are fine.

<!-- fr:journal kind=ruled-out scope=debug id=4fc66d8f1d9c created=2026-12-25T12:02:50+00:00 -->
### 4fc66d8f1d9c · ruled-out · Fixing it by bumping the image now

v0.22.0 is the first release with the upstream fix. Coming from v0.18.2 it also moves the Hindsight provider to a plugin, retires the session_reset idle/daily modes and changes the state schema, while the ssh sidecar still runs v0.19 on the same files. That needs its own change.

<!-- fr:journal kind=root-cause scope=debug id=f4115a00c244 created=2026-12-25T12:03:03+00:00 -->
### f4115a00c244 · root-cause · hermes classifies sk-ant-usr- keys as OAuth and adds Claude Code markers, which Anthropic refuses for API credit

`_is_oauth_token` (/opt/hermes/agent/anthropic_adapter.py:400) exempts only sk-ant-api. Adding each marker alone to a working request: the claude-code-20250219 beta, the claude-cli user agent and the Claude Code system prompt each give 400 credit balance too low; the oauth-2025-04-20 beta alone gives 200. With the line patched, the same one-shot returns pong. Fixed upstream in NousResearch/hermes-agent#137140 (v0.22.0).
