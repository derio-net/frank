<!-- fr:journal-schema=6 -->
# Journal: 2026-12-runner-ubuntu-latest-2404--runner-ubuntu-latest-2404

<!-- fr:journal kind=repro scope=debug id=7d7afb43401e created=2026-12-25T11:46:40+00:00 -->
### 7d7afb43401e · repro · setup-python dies with "CPU ISA level is lower than required" on ubuntu-latest jobs

hermes-brain bdd-tests on Gitea (runs up to 486, since at least 2026-11-27) failed in Set up Python at "Upgrading pip": `./python: CPU ISA level is lower than required`. setup-python had downloaded python-3.12.16-linux-26.04-x64. Reproduced on the act-runner DinD daemon (pc-1): `gitea/runner-images:ubuntu-latest` reports VERSION_ID=26.04 and the 26.04 CPython build fails with that error; `gitea/runner-images:ubuntu-24.04` (24.04) runs the 24.04 build (`Python 3.12.16`). hermes-brain#21 (runs-on: ubuntu-24.04) went green on Gitea run 488.
