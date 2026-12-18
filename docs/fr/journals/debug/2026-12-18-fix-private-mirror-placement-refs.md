<!-- fr:journal-schema=5 -->
# Journal: 2026-12-18-fix-private-mirror-placement-refs

<!-- fr:journal kind=repro scope=debug id=mirror-missing created=2026-12-18T21:19:46+00:00 -->
### mirror-missing · repro · Quiet CI checkout lacks both metadata branches

A full clone after the current GitHub listener and repair job can have main and sync-pr-N but neither fr nor fr-config. The signed push filters select main only. The scheduled planner only compares the default branch and open same-repository PRs. Neither transfer path checks destination visibility.
