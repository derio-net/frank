<!-- fr:journal-schema=5 -->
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
