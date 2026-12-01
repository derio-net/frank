# Gitea mirror gc and embedded-PAT removal

Carries the fix found by debug run `2026-11-29-fix-gitea-frank-mirror-commit-graph`
(journal `docs/superpowers/journals/debug/2026-11-29-gitea-frank-mirror-commit-graph.md`)
so its operations run through the DevOps gate (`fr ops gate`), which needs a plan:
an fr-debugging run records none.

Phase 1 is the code, already committed on the branch. The operations live in
`ops.yaml`:

- pre-merge: gc the mirror so the orphaned commit stops failing every sync;
  strip the fine-grained PAT embedded in the `tekton-bot/frank` pull mirror's
  remote URL (derio-net/frank is public, so it needs no credential), proving no
  other Gitea repo embeds one; then revoke that PAT on GitHub. It was printed
  into an agent session transcript on 2026-11-29.
- post-merge: load the new gc cron (the inline-config Secret never rolls the
  pod; a no-op when already loaded).
