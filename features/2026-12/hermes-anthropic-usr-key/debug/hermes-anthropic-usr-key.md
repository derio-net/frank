<!-- fr:journal-schema=6 -->
# Journal: 2026-12-hermes-anthropic-usr-key--hermes-anthropic-usr-key

<!-- fr:journal kind=repro scope=debug id=5854ebcb2466 created=2026-12-25T12:02:27+00:00 -->
### 5854ebcb2466 · repro · hermes jobs on provider anthropic fail with "credit balance is too low" although the account has credit

In the hermes container with HOME=/opt/data HERMES_HOME=/opt/data: `hermes -z "Reply with the single word: pong" --provider anthropic -m claude-haiku-4-5` returns HTTP 400 credit balance too low. The same key in a plain Messages API call returns 200, with x-api-key and with Bearer alike.
