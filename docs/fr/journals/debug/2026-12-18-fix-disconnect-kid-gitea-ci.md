<!-- fr:journal-schema=5 -->
# Journal: 2026-12-18-fix-disconnect-kid-gitea-ci

<!-- fr:journal kind=repro scope=debug id=unsigned-delivery created=2026-12-18T22:08:23+00:00 -->
### unsigned-delivery · repro · The legacy main pipeline still accepts the old Gitea delivery

Inspect the matching trigger, binding and PipelineRun template. A product push is mirrored to Gitea, and the second hop selects the checkout URL and tested SHA from the delivery. This is separate from Gitea Actions and the status bridge.

<!-- fr:journal kind=root-cause scope=debug id=reader-boundary created=2026-12-18T22:08:27+00:00 -->
### reader-boundary · root-cause · The previous anonymous CI contract must end before provisioning a reader

The resolver depended on anonymous access before the mirror became private. The old route is not an authenticated source for a private checkout. Disconnect it and confirm rollout and no runs in flight separately from provisioning. No permissions or Actions gates change in this step.
