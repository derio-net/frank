<!-- fr:journal-schema=5 -->
# Journal: 2026-12-18-fix-disconnect-kid-gitea-ci

<!-- fr:journal kind=repro scope=debug id=unsigned-delivery created=2026-12-18T22:08:23+00:00 -->
### unsigned-delivery · repro · The legacy main pipeline still accepts the old Gitea delivery

Inspect the matching trigger, binding and PipelineRun template. A product push is mirrored to Gitea, and the second hop selects the checkout URL and tested SHA from the delivery. This is separate from Gitea Actions and the status bridge.
