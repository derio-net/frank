<!-- fr:journal-schema=6 -->
# Journal: 2026-11-26-authentik-shm-sigbus

<!-- fr:journal kind=repro scope=debug id=38af1b7b05e6 created=2026-11-26T08:33:28+00:00 -->
### 38af1b7b05e6 · repro · authentik-server crashloops with gunicorn SIGBUS; /dev/shm 64M/64M

layer-13-auth-down fired 2026-11-26 ~08:00Z: deploy/authentik-server 1/2. Pod 797dd89f79-frjq9 (mini-2, 64d old) looped bootstrap -> 'applying django migrations' -> 'gunicorn process died, signal: bus error' every ~0.5s; startup probe 502. df /dev/shm = 64M/64M, all of it /dev/shm/authentik_prometheus_tmp (~10k files). Healthy sibling 62shr (mini-1) at 60M/64M (93%), 2152 PIDs x {counter,gauge_all,histogram}_<pid>.db. Worker deployment 1.3M. Mitigated by deleting both pods (fresh sandbox shm).

<!-- fr:journal kind=ruled-out scope=debug id=57fe2108b07b created=2026-11-26T08:33:31+00:00 -->
### 57fe2108b07b · ruled-out · Container restart does not clear it

/dev/shm is the pod sandbox's tmpfs (containerd default 64M), so it survives container restarts; liveness/startup kills cannot recover the pod and each failed start mints new PIDs, making the leak self-reinforcing. Only a pod delete resets it.

<!-- fr:journal kind=ruled-out scope=debug id=fe694c4b66d7 created=2026-11-26T08:33:34+00:00 -->
### fe694c4b66d7 · ruled-out · authentik's worker_id reuse does not bound the files

/lifecycle/gunicorn.conf.py post_fork sets prometheus ValueClass keyed by worker._worker_id and worker_exit calls mark_process_dead(worker_id). But on a 2-min-old pod the files are counter_51/52 = the gunicorn worker PIDs from 'Booting worker with pid: 51/52': with preload_app=True the metrics are instantiated in the master before post_fork, so they keep the PID-keyed identifier. mark_process_dead only removes gauge_live files anyway. max_requests=1000(+jitter 50) recycles workers, each recycle leaks 3 files (~9.5KB).

<!-- fr:journal kind=root-cause scope=debug id=5ea304cf8a9e created=2026-11-26T08:33:37+00:00 -->
### 5ea304cf8a9e · root-cause · Prometheus multiprocess files leak per worker PID into the 64M /dev/shm tmpfs; full tmpfs -> mmap SIGBUS

The image sets TMPDIR=/dev/shm/ and /lifecycle/ak defaults PROMETHEUS_MULTIPROC_DIR=${TMPDIR}/authentik_prometheus_tmp unless already set. Files accumulate ~1MB/day per server pod for the pod's lifetime; at ~64 days the 64M sandbox shm fills, prometheus_client's mmap write faults with SIGBUS, gunicorn cannot start, the pod crashloops forever.

<!-- fr:journal kind=finding scope=debug id=70774cdb7c4f created=2026-11-26T08:36:48+00:00 state=fixed -->
### 70774cdb7c4f · finding [fixed] · PROMETHEUS_MULTIPROC_DIR moved to a disk-backed emptyDir (sizeLimit 1Gi)

apps/authentik/values.yaml server.env sets PROMETHEUS_MULTIPROC_DIR=/authentik-prometheus, backed by server.volumes emptyDir{sizeLimit: 1Gi} (no medium: Memory). /lifecycle/ak only defaults the var when unset, so the env wins. helm template (chart 2026.2.1) confirms global.env is preserved and the worker is untouched. Failing test first: scripts/tests/test_authentik_prometheus_multiproc_dir.py (2 failed before, 2 passed after). Gotcha one-liner + authentik.md prose added.

<!-- fr:journal kind=review scope=debug id=0f1e892de9de created=2026-11-26T08:36:51+00:00 -->
### 0f1e892de9de · review · Self-review: no blocking findings

Checked: emptyDir is mode 0777 so the non-root authentik user can write it (ak's chown branch only runs as root); a disk emptyDir survives container restarts like the tmpfs did, but sizeLimit now converts exhaustion into an eviction; 1Gi at ~1MB/day is ~3 years, far longer than pods live between chart bumps. Not fixed here (out of scope): the upstream PID-keyed leak in authentik's gunicorn.conf.py (preload_app metrics bypass the worker_id ValueClass) — candidate for a goauthentik issue. Post-merge check: new server pods must show PROMETHEUS_MULTIPROC_DIR in /proc/1/environ, files under /authentik-prometheus, /dev/shm near-empty.

<!-- fr:journal kind=finding scope=debug id=aa22a848286d created=2026-12-25T11:46:07+00:00 state=refuted -->
### aa22a848286d · finding [refuted] · Upstream fix exists: goauthentik#25883, not backported to 2026.2

Refutes the review entry's 'candidate for a goauthentik issue': the leak is already fixed upstream. #25883 (merged 2026-09-09, tracked in #22856/#25876) installs the worker-id MultiProcessValue before preload_app loads Django. Verified by reading lifecycle/gunicorn.conf.py at each release tag: absent in 2026.2.7 (Frank's line, never backported) and 2026.5.6/2026.8.1; present from 2026.5.7, 2026.8.2 and 2026.11.0-rc2. Remedy for Frank = this emptyDir now, upgrade to 2026.5.7+/2026.8.2+ later; keep the emptyDir as a backstop.
