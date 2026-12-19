<!-- fr:journal-schema=5 -->
# Journal: 2026-12-19-fix-kid-reader-es-defaults

<!-- fr:journal kind=repro scope=debug id=es-outofsync created=2026-12-19T10:01:25+00:00 -->
### es-outofsync · repro · Argo reports the kid reader copy OutOfSync after #1054

tekton-extras shows ExternalSecret kid-laptops-ci/kid-laptops-github-reader OutOfSync while Ready. A server-side dry-run diff of the desired object against live shows no spec change.
