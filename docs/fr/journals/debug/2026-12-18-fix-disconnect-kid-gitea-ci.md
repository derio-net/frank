<!-- fr:journal-schema=6 -->
# Journal: 2026-12-18-fix-disconnect-kid-gitea-ci

<!-- fr:journal kind=repro scope=debug id=unsigned-delivery created=2026-12-18T22:08:23+00:00 -->
### unsigned-delivery · repro · The legacy main pipeline still accepts the old Gitea delivery

Inspect the matching trigger, binding and PipelineRun template. A product push is mirrored to Gitea, and the second hop selects the checkout URL and tested SHA from the delivery. This is separate from Gitea Actions and the status bridge.

<!-- fr:journal kind=root-cause scope=debug id=reader-boundary created=2026-12-18T22:08:27+00:00 -->
### reader-boundary · root-cause · The previous anonymous CI contract must end before provisioning a reader

The resolver depended on anonymous access before the mirror became private. The old route is not an authenticated source for a private checkout. Disconnect it and confirm rollout and no runs in flight separately from provisioning. No permissions or Actions gates change in this step.

<!-- fr:journal kind=finding scope=debug id=disconnect created=2026-12-18T22:11:34+00:00 state=fixed -->
### disconnect · finding [fixed] · Remove the legacy Gitea route before provisioning any reader

Commit 9a9d5ca4c6 removes the dedicated listener route, binding, template and delivery declaration. The operator registry retains the hook's history. Tests cover disconnected admission, generic exclusions, unaffected status and mirror paths, namespace RBAC and collection of historic runs. The former GC control depended on a live kid template, so the first run failed there. The replacement exercises cross-namespace discovery independently and also requires ongoing cleanup of both actual namespaces. Focused isolation checks: 260 passed. No credential, service account, mirror or cluster changes. This is the disconnect phase only; #1049 remains open.

<!-- fr:journal kind=review scope=debug id=disconnect-review created=2026-12-18T22:14:56+00:00 -->
### disconnect-review · review · Independent review of the unsigned delivery disconnect

DisconnectReview reviewed 9a9d5ca4c6. No blocking findings. The returned finding is reproduced below with Markdown fences added.

```review-findings
d-r1 | in | Remove contradictory instructions claiming the retired Gitea push webhook stays active.
```

<!-- fr:journal kind=finding scope=debug id=d-r1 created=2026-12-18T22:14:56+00:00 state=open review_scope=in -->
### d-r1 · finding [open] (reviewer: in scope) · Conflicting guidance on the old push hook

Both the delivery registry and GitHub listener comments still referenced a second hop.

<!-- fr:journal kind=finding scope=debug id=d-r1-resolved created=2026-12-18T22:14:56+00:00 state=fixed resolves=d-r1 -->
### d-r1-resolved · finding [fixed] · resolves d-r1: Conflicting guidance on the old push hook

The declarations now call out retention of the organization status hook and retirement of the repository push hook. This correction changes no routing.
