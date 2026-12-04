# TACR performance benchmarks

Benchmark tooling and results for the published **0.1.0-alpha.2** libraries. This directory is
**not** normative qualification evidence and not part of either library: it uses only the public
Python and Kotlin APIs, measures them under defined workloads, and records the environment.
The findings are in [REPORT.md](REPORT.md).

| Path | Contents |
| --- | --- |
| `python/bench.py`, `python/tacrbench/` | Python runners: `inproc` (two engines, one process), `peer` (one endpoint over a socket), `null` (adapter ceiling), `objgen` |
| `kotlin/` | Standalone Gradle project consuming the published `tacr:tacr-kotlin:0.1.0-alpha.2` Maven repository; same commands |
| `run/orchestrate.py` | Launches runs locally or over SSH, merges sender/receiver records, appends JSON lines with provenance |
| `run/suites.py`, `run/suite_syncs.py`, `run/suite_network.py` | Benchmark suites (resumable) |
| `run/sync_remote.sh` | Copies tooling and the built Kotlin distribution to a second host |
| `tools/arqs_capacity.py`, `tools/arqs_crosscheck.py` | ARQS/E2EE packet-size derivation and its cross-check |
| `tools/storage_baseline.py`, `tools/sysmon.py` | Storage baselines; `/proc` system sampler |
| `tools/gateway_install_deps.sh` | Optional `sudo` script for permanent dev/bench dependencies on the second machine |
| `results/` | Raw machine-readable results (`*.jsonl`), logs, storage baselines, network baselines; system-monitor traces as `results/network/sysmon-*.jsonl.gz` |
| `report/analyze.py` | Builds `report/summary.json`, `report/tables.md`, `report/figures/*.png` |
| `tools/crc32c_bench.py`, `run/suite_crc32c.py`, `report/analyze_crc32c.py` | CRC-32C backend microbenchmark, focused before/after suite, and its analysis ([CRC32C_REPORT.md](CRC32C_REPORT.md)) |

## Artifacts under test

Release tag [`v0.1.0-alpha.2`](https://github.com/killermelon1458/tacr/releases/tag/v0.1.0-alpha.2) (commit `2212f44`);
the artifacts are that GitHub prerelease's assets, verified against its `SHA256SUMS`:

* Python wheel `tacr-0.1.0a2-py3-none-any.whl`, SHA-256 `8dc81df58f87668b66e77cd1be51808c8e1115f48d4a0dfd3a6c2f9474504c54`,
  installed into a private venv (`~/tacr-bench/venv`). Every Python record carries the hash of the imported `tacr`
  source tree (`096ef3a7…` on both hosts).
* Kotlin jar `tacr-kotlin-0.1.0-alpha.2.jar`, SHA-256 `88d6bc2d36958df667860e198ed2e2d84833a9c68b73dfa3f0fefd7a40546e73`,
  resolved unmodified from the published Maven repository into `kotlin/build/install/tacr-bench/lib/`. Every
  Kotlin record carries the SHA-256 of the jar actually on the classpath.

## Setup (per host)

Download `tacr-0.1.0a2-py3-none-any.whl`, `tacr-kotlin-0.1.0-alpha.2-maven-repo.tar.gz` and `SHA256SUMS` from the
release page and check them with `sha256sum -c --ignore-missing SHA256SUMS`. Then:

```sh
mkdir -p ~/tacr-bench && python3 -m venv ~/tacr-bench/venv
~/tacr-bench/venv/bin/pip install --no-index --no-deps tacr-0.1.0a2-py3-none-any.whl
# (no pip/ensurepip: `python3 -m venv --without-pip` and unzip the pure-Python wheel into site-packages)
mkdir -p /tmp/tacr-repo && tar -xzf tacr-kotlin-0.1.0-alpha.2-maven-repo.tar.gz -C /tmp/tacr-repo
cd benchmarks/kotlin && ../../implementations/kotlin/gradlew installDist -PtacrRepo=/tmp/tacr-repo/repo  # JDK 21
```

`-PtacrRepo` must point at the directory that contains `tacr/tacr-kotlin/0.1.0-alpha.2/` (the tarball's `repo/`). Without it the build looks
for the maintainers' local staging copy under `.work/release/`. The `implementations/kotlin` sources are **not** used:
the benchmark resolves the published jar.

Host names, SSH aliases, data directories and LAN/Tailscale addresses for the two-machine suite are set at the top
of `run/orchestrate.py` and `run/suite_network.py` (`TACRBENCH_LAN_*` and `TACRBENCH_TS_*` environment variables
override the addresses). Adjust them for your machines.

`TACRBENCH_VENV` (default `venv`) selects the Python environment under `~/tacr-bench` that `run/orchestrate.py`
launches; `run/suite_crc32c.py` uses `venv` (published 0.1.0a2) and `venv-accel` (a later tacr build plus
google-crc32c) back to back. Python records include `host.tacr_crc32c_backend`.

Objects are deterministic (`python/tacrbench/common.py`: SplitMix64 base block of 1,048,583 bytes, tiled),
generated once per size into `~/tacr-bench/data/objects/` with an SHA-256 sidecar. Work directories under
`~/tacr-bench/work/` are deleted after every repetition.

## Running

```sh
python3 run/suites.py capacity_table fixed_budget representative adapter_null cross_local large
python3 run/suite_syncs.py                         # strace-instrumented sync counts (excluded from timing)
python3 tools/storage_baseline.py --dir ~/tacr-bench
python3 run/suite_network.py paths iperf null tacr tailscale   # needs host "gateway" over SSH
python3 report/analyze.py
```

Single runs, e.g.:

```sh
# in-process, Kotlin, durable, cold source cache
java -Xmx3g -cp 'kotlin/build/install/tacr-bench/lib/*' tacrbench.MainKt inproc \
  --length 16777216 --chunk 65536 --budget 65572 --storage durable --cache cold --reps 5 --warmup 2 \
  --data-dir ~/tacr-bench/data --work-dir ~/tacr-bench/work
# two machines: receiver listens on its own LAN address, sender connects
python bench.py peer --role receiver --listen 192.168.1.52:47410 --length 1073741824 --chunk 1048576 \
  --budget 1048612 --storage memory --run-id demo --reps 3 --warmup 1 --data-dir ~/tacr-bench/data --work-dir ~/tacr-bench/work
java ... tacrbench.MainKt peer --role sender --connect 192.168.1.52:47410 ...same geometry and --run-id...
```

The two endpoints exchange one JSON hello record (geometry, run id, repetition counts must match), then only
TACR frames, each as `u32 big-endian length || frame`. After every repetition both sides exchange a barrier
record. `--engine null` replaces TACR with a synthetic stream of identically sized records to measure the
adapter's own ceiling.

## Notes on the published data

* **Addresses.** The two hosts' Tailscale addresses are replaced consistently in all published files (obtuse →
  `100.64.0.1`, gateway → `100.64.0.2`). `results/network/paths.json` keeps the routes between the two hosts, link
  speeds, pings and the Tailscale path checks, but not the full interface and route listings or other tailnet devices.
  LAN addresses (RFC 1918) are the real ones. Host names, account names and home-directory paths appear in command
  lines and logs.
* **Compression.** The `sysmon` traces (0.5 s samples of CPU, NIC, disk and memory on both machines) are gzip-compressed;
  `zcat` them. Nothing else was altered or filtered: failed attempts stay in `*_errors.jsonl`, skipped configurations in
  `*_skipped.jsonl`, and records from the superseded adapter version stay in `cross_local.jsonl` (see REPORT §8).
* **Derived files.** `report/summary.json`, `report/tables.md` and `report/figures/` are generated by
  `report/analyze.py` from `results/`; regenerate rather than edit them.

## What every measured transfer checks

Receiver `CONFIRMED`, sender `SENT_COMPLETE`, and the SHA-256 of the receiver's verified output equal to the
generator's digest. The orchestrator refuses to record a two-process run that fails any of these.

## Environment changes made by this benchmark work

**gateway** (second machine; no root used, nothing outside the benchmark user's home touched):

* `~/tacr-bench/venv` — Python venv created with `--without-pip`; the published `tacr` wheel unzipped into its
  `site-packages` (no ensurepip on the host).
* `~/tacr-bench/tools/x` — iperf3 3.16 with `libiperf0` and `libsctp1`, fetched with `apt-get download` and
  unpacked with `dpkg-deb -x` (not installed system-wide; used through `LD_LIBRARY_PATH`).
* `~/tacr-bench/repo/benchmarks` — copy of this directory plus the built Kotlin distribution (`run/sync_remote.sh`).
* Removed after the runs: `~/tacr-bench/data` (test objects, 1.3 GB), `~/tacr-bench/work`, `~/tacr-bench/run`
  (sysmon logs, copied into `results/network/` first). No listener, service, firewall, SSH or Tailscale setting
  was changed; every listener bound one LAN or Tailscale address, accepted one connection and exited.
* CRC-32C work (December 2026): `~/tacr-bench/venv-accel` (venv with unpacked wheels: tacr 0.1.0a3.dev0,
  google-crc32c 1.9.1, crc32c 2.9.post0 and typing_extensions for the comparison), `~/tacr-bench/wheels` (those
  wheels) and `~/tacr-bench/accel-src` (microbenchmark copy). Removed after the runs; see below.
* Remaining footprint 4.3 MB; remove with `rm -rf ~/tacr-bench` on gateway when no longer needed.
* `tools/gateway_install_deps.sh` is an optional, owner-run `sudo` script that installs permanent development and
  benchmarking packages (JDK 21, Python venv/pip, iperf3 with its daemon disabled, ethtool, sysstat, fio, strace,
  perf, …). It was **not** run by the agent.

**obtuse** (primary machine): `~/tacr-bench/` holds the venv (16 MB), generated test objects (`data/`, 1.5 GB,
regenerable) and suite stdout logs (`run/`), plus `venv-accel` (tacr 0.1.0a3.dev0 and google-crc32c, for the CRC-32C
suite). Remove with `rm -rf ~/tacr-bench` when no longer needed.
