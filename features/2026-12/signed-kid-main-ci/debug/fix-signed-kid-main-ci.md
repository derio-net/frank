<!-- fr:journal-schema=6 -->
# Journal: 2026-12-18-fix-signed-kid-main-ci

<!-- fr:journal kind=repro scope=debug id=initial-resolution created=2026-12-18T22:04:07+00:00 -->
### initial-resolution · repro · Resolving the main CI pipeline depends on anonymous access

A main push reaches the mirror, then the main-only Tekton listener. The runner must resolve the Pipeline and its Tasks at the tested SHA. The old URL resolver has no reader and the private mirror cannot serve an anonymous clone. A passing delivery check uses a different identity and cannot prove that the Pipeline resolved.

<!-- fr:journal kind=root-cause scope=debug id=anonymous-source created=2026-12-18T22:04:13+00:00 -->
### anonymous-source · root-cause · The PipelineRun used the mirror delivery as checkout authority

The old second hop passed a webhook-supplied clone URL directly to a resolver without credentials. Supplying a reader there would trust the wrong origin. Use the existing signed GitHub main delivery with a fixed source; keep mirroring and the Gitea Actions status path independent.

<!-- fr:journal kind=finding scope=debug id=signed-main-only created=2026-12-18T22:31:14+00:00 state=fixed -->
### signed-main-only · finding [fixed] · Use trusted GitHub delivery and a rotating single-repository reader

Resolve the new template at signed main body.after only. All resolver and checkout URLs are fixed to the GitHub repository. The reader installation token has only contents and metadata read for this project. The issuer refreshes every 30 minutes and the namespaced copy every 2 minutes. Only its sync account can get the named source Secret through the new Role. The 327 focused checks passed in isolation, including wrong identity, deleted pushes, unrelated refs, forged SHA shapes, prior mirror behavior and unchanged RBAC. A separate local Helm/Sprig run rendered two synthetic generations and rejected absent and empty input. This is not a live rotation claim.

<!-- fr:journal kind=review scope=debug id=reader-review created=2026-12-19T05:17:11+00:00 -->
### reader-review · review · Independent review of signed main CI, identity and rotation

ReaderReview inspected d72811b509. The signed admission, fixed origin, SHA propagation and narrow permissions matched the requested design. The reviewer questioned how to handle a failed refresh. The finding is reproduced with Markdown fences added.

```review-findings
d-r1 | in | Refuse new CI runs when reader rotation fails or issuer freshness cannot be verified.
```

<!-- fr:journal kind=finding scope=debug id=d-r1 created=2026-12-19T05:17:11+00:00 state=open review_scope=in -->
### d-r1 · finding [open] (reviewer: in scope) · Could a retained token remain usable after a failed refresh?

ESO can retain the last successfully issued token if a later mint fails. The destination's readiness alone therefore does not prove that the issuer has rotated.

<!-- fr:journal kind=finding scope=debug id=d-r1-resolved created=2026-12-19T05:17:11+00:00 state=refuted resolves=d-r1 -->
### d-r1-resolved · finding [refuted] · resolves d-r1: Could a retained token remain usable after a failed refresh?

The operator confirmed that GitHub validity at private checkout is the admission boundary. A failed refresh does not revoke a still-valid repository-only token. Missing, invalid or expired credentials cannot read this private source; there is no fallback to another credential. Both issuer and copy freshness and a new authenticated resolution after rotation are required for rollout, as documented. A local Sprig check accepted one synthetic generation, refused missing and empty replacements, then accepted a second generation. It does not claim live rotation. Blocking a still-authorized read on controller status would add a different gate and require additional permissions the operator excluded.
