<!-- fr:journal-schema=5 -->
# Journal: 2026-12-18-fix-signed-kid-main-ci

<!-- fr:journal kind=repro scope=debug id=initial-resolution created=2026-12-18T22:04:07+00:00 -->
### initial-resolution · repro · Resolving the main CI pipeline depends on anonymous access

A main push reaches the mirror, then the main-only Tekton listener. The runner must resolve the Pipeline and its Tasks at the tested SHA. The old URL resolver has no reader and the private mirror cannot serve an anonymous clone. A passing delivery check uses a different identity and cannot prove that the Pipeline resolved.
