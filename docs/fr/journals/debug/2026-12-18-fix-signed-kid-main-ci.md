<!-- fr:journal-schema=5 -->
# Journal: 2026-12-18-fix-signed-kid-main-ci

<!-- fr:journal kind=repro scope=debug id=initial-resolution created=2026-12-18T22:04:07+00:00 -->
### initial-resolution · repro · Resolving the main CI pipeline depends on anonymous access

A main push reaches the mirror, then the main-only Tekton listener. The runner must resolve the Pipeline and its Tasks at the tested SHA. The old URL resolver has no reader and the private mirror cannot serve an anonymous clone. A passing delivery check uses a different identity and cannot prove that the Pipeline resolved.

<!-- fr:journal kind=root-cause scope=debug id=anonymous-source created=2026-12-18T22:04:13+00:00 -->
### anonymous-source · root-cause · The PipelineRun used the mirror delivery as checkout authority

The old second hop passed a webhook-supplied clone URL directly to a resolver without credentials. Supplying a reader there would trust the wrong origin. Use the existing signed GitHub main delivery with a fixed source; keep mirroring and the Gitea Actions status path independent.
