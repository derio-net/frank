<!-- fr:journal-schema=6 -->
# Journal: 2026-12-18-fix-private-mirror-placement-refs

<!-- fr:journal kind=repro scope=debug id=mirror-missing created=2026-12-18T21:19:46+00:00 -->
### mirror-missing · repro · Quiet CI checkout lacks both metadata branches

A full clone after the current GitHub listener and repair job can have main and sync-pr-N but neither fr nor fr-config. The signed push filters select main only. The scheduled planner only compares the default branch and open same-repository PRs. Neither transfer path checks destination visibility.

<!-- fr:journal kind=root-cause scope=debug id=mirror-paths created=2026-12-18T21:20:05+00:00 -->
### mirror-paths · root-cause · The webhook and the repair job share an incomplete set of refs

Both paths treat the mirror as product-only. No branch fetch depth can supply a ref that neither path publishes. The product push commands also accept a writable replica as proof of trust, which does not establish private visibility or identity.

<!-- fr:journal kind=finding scope=debug id=lost-placement-branches created=2026-12-18T21:37:03+00:00 state=fixed -->
### lost-placement-branches · finding [fixed] · Guard private transfers and keep placement branches available to full checkouts

Signed pushes and scheduled repairs now fetch the exact ref, compare its head, reject workflow roots and push only fast-forwards. Both paths check destination ID, full name and private visibility; the guard also covers their product and PR pushes. Local bare-repo tests on host and Alpine exercised creation in both orders, a full clone, stale events, divergence and workflow refusal. Planner tests cover closed-on-error privacy checks and absent vs inaccessible metadata. The 13 focused files ran through isolation on CI's Python 3.12: 318 passed and two existing host-only auth cases skipped on Alpine. No live operations.

<!-- fr:journal kind=review scope=debug id=mirror-review created=2026-12-18T21:47:25+00:00 -->
### mirror-review · review · Independent review of private mirror and webhook delivery

MirrorReview inspected e9d791fa57 and its callers. The push subscriptions already receive the events but lacked delivery declarations. A separate main-only CI consumer assumed public read access.

```review-findings
d-r1 | in | Declare both placement triggers in their existing webhook delivery records to satisfy CI.
d-r2 | in | Make downstream main CI resolution compatible with the mandatory private mirror.
```

<!-- fr:journal kind=finding scope=debug id=d-r1 created=2026-12-18T21:47:25+00:00 state=open review_scope=in -->
### d-r1 · finding [open] (reviewer: in scope) · Missing placement triggers in the declared delivery paths

The existing signed push subscriptions must name both new consumers in webhooks.yaml.

<!-- fr:journal kind=finding scope=debug id=d-r2 created=2026-12-18T21:47:25+00:00 state=open review_scope=in -->
### d-r2 · finding [open] (reviewer: in scope) · Downstream main CI requires authenticated resolver and checkout

Coordinate authenticated main CI resolution in apps/tekton/triggers/kid-laptops-ci.yaml with the downstream project's Task resolution and checkout. Verify trusted source, least-privilege reads and exact tested revision end to end; preserve every existing gate.

<!-- fr:journal kind=finding scope=debug id=d-r1-resolved created=2026-12-18T21:47:25+00:00 state=fixed resolves=d-r1 -->
### d-r1-resolved · finding [fixed] · resolves d-r1: Missing placement triggers in the declared delivery paths

Commit 625ad3ac27 declares each trigger on its own existing subscription. Isolated checks including test_webhook_delivery_paths.py passed (342 passed, 2 skipped).

<!-- fr:journal kind=finding scope=debug id=d-r2-resolved created=2026-12-18T21:47:25+00:00 state=open resolves=d-r2 out_of_scope=true answered_by=operator -->
### d-r2-resolved · finding [out-of-scope] · resolves d-r2: Downstream main CI requires authenticated resolver and checkout

The operator requires a separate coordinated change for the pre-existing downstream dependency on anonymous reads exposed by the mirror visibility change. The mirror transport does not provide CI checkout credentials. This remains required and open; no gate is waived.

<!-- fr:journal kind=finding scope=debug id=d-r2-resolved-2 created=2026-12-18T21:47:52+00:00 state=open resolves=d-r2 tracked_by=https://github.com/derio-net/frank/issues/1049 -->
### d-r2-resolved-2 · finding [deferred → https://github.com/derio-net/frank/issues/1049] · resolves d-r2: Downstream main CI requires authenticated resolver and checkout

Filed at deliver as https://github.com/derio-net/frank/issues/1049.
