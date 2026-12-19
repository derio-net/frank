<!-- fr:journal-schema=5 -->
# Journal: 2026-12-19-fix-kid-reader-es-defaults

<!-- fr:journal kind=repro scope=debug id=es-outofsync created=2026-12-19T10:01:25+00:00 -->
### es-outofsync · repro · Argo reports the kid reader copy OutOfSync after #1054

tekton-extras shows ExternalSecret kid-laptops-ci/kid-laptops-github-reader OutOfSync while Ready. A server-side dry-run diff of the desired object against live shows no spec change.

<!-- fr:journal kind=root-cause scope=debug id=atomic-defaults created=2026-12-19T10:01:37+00:00 -->
### atomic-defaults · root-cause · ESO defaults land inside an Argo-owned atomic list

argocd-controller owns spec.data as one atomic list. ESO defaults remoteRef.conversionStrategy, decodingStrategy and metadataPolicy into it. This app uses Argo client-side diff, so the live list never equals the desired one. The other ExternalSecrets with data[].remoteRef in apps/tekton/manifests declare the three defaults and stay Synced.

<!-- fr:journal kind=finding scope=debug id=es-defaults-declared created=2026-12-19T10:02:08+00:00 state=fixed -->
### es-defaults-declared · finding [fixed] · Declare the three ESO remoteRef defaults on the kid reader copy

Commit 9aa1e25649 adds conversionStrategy Default, decodingStrategy None and metadataPolicy None to the one remoteRef of kid-laptops-ci/kid-laptops-github-reader. test_reader_is_narrowed_before_crossing_namespaces now requires the exact entry; it fails on origin/main's manifest. Through isolation, the reader, staging-gate, Tekton ignore-rule and kid RBAC tests passed: 68 tests. A read-only server-side dry-run diff of the fixed object against live exits 0. Scope, permissions and values are unchanged.

<!-- fr:journal kind=review scope=debug id=es-defaults-review created=2026-12-19T10:03:33+00:00 -->
### es-defaults-review · review · Independent review of the ESO remoteRef defaults fix

EsDefaultsReview read 9aa1e25649 without running anything. The values match the ESO v2.1.0 CRD defaults and the repo's other ExternalSecrets. Scope, permissions and other resources are unchanged; no other data[].remoteRef under apps/tekton lacks them. The exact-list assertion is deterministic.

```review-findings
none
```
