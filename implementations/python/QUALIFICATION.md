# Independent qualification

Branch `impl/python-v1`. Reviewed normative and fixture revision
`0afdc1ff9bf2928e71a0708ace9517a31080f35f`. Administrative starting point
`ddd4329d7879fabf8a738ae423f4fffa16c11bfa`. Independent milestone commits
are `a112798` (M1), `04c6158` (M2), `bdf0f96` (M3) and `f47f841` (M4).
The commit containing this report identifies the M5 source and tests.
The reviewed specification tree and all 26 package checksum entries were
verified against the baseline.

## Reproduction

From the repository root, run the standard-library suite.

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=implementations/python \
  python3 -m unittest discover -s implementations/python/tests -v
```

All 37 test methods passed in 11.169 seconds. The package also built offline using pip and setuptools, installed into a
temporary target, and ran the in-memory example using the installed wheel.

## Evidence and coverage

| Area | Cases and evidence |
| --- | --- |
| Generic math and ranges | 11 layout entries, 3 invalid layouts, 18 capacity entries and 17 admission entries. 1,000 mathematical layouts from seed 637 plus directed cases. Arbitrary widths beyond V1, odd and tail chunks, empty data, checked views, short reads and failed durability barriers. |
| Integrity and wire | All 6 integrity entries and the collision pair, all 30 exact frame encodings, all 51 invalid inputs at the engine boundary, every truncation of each canonical frame, and 1,000 invalid bounded inputs from seed 598. |
| Directed lifecycle | All 15 normative scenarios against the actual engine, once using memory and once using SQLite. Additional directed tests exercise all eight message types under loss, corruption, duplication and delayed delivery; exact offer admission; coexistence of local send and receive; bounded work and resources; ACK loss; and expiry with duplicate traffic. |
| Mixed delivery | 1,000 trials with seeds 714000–714999 on the memory adapter. Inject loss, arbitrary one-bit corruption, duplication, reordering, handoff delay and engine recreation, then verify byte equality and both completion states after a fault-free interval. |
| Exceptional recovery | Deliver equal-length wrong bytes with the checked-in CRC-32C and valid frame CRC. Ordinary validation succeeds, whole SHA fails, and SHA-based repair clears and replaces only the affected chunks. Cover inconsistent SHA/CRC metadata, conflicting recovery lists and a second whole-object mismatch. |
| Actual process restart | 38 SIGKILL cuts before and after 19 transactions, including sender source binding and offer, receiver staging, ordinary and repair data/progress, entry into recovery, recovery list and scan checkpoint, atomic seal and completion, sender completion and source release, ACK, cancellation and cleanup, expiry, output release, and purge. Fresh processes reopened the database. Recoverable receiver cuts continued to exact output and confirmation. |
| Storage faults | Forced SQLite page-limit exhaustion rolls back admission. Simulated neighbor damage covers both CRC and SHA revalidation, including restarting during revalidation. Missing destination and corrupt metadata fail closed. Detect source mutation and preserve application ownership. |
| Independent readiness | Qualification used the reviewed normative documents and fixtures. The Kotlin implementation and archived protocol engines were outside the implementation inputs. M6 interoperability remains pending separate owner authorization. |

The adapter claims recoverable SQLite transactions under its documented
local filesystem assumptions. SIGKILL exercises interrupted processes and
journal recovery. Physical power loss, hardware write-back behavior, and
mobile or network filesystems were outside the test environment. Testing
used CPython 3.12.3 and SQLite 3.45.1 on x86-64 Linux. Other supported Python
versions and platforms were outside the measured matrix. The specification
remains unfrozen. Production qualification and cross-language
interoperability require separate evidence.

## Adversarial self-audit

The audit exercised exact preimages, hard cap and declared budget ordering,
bounded pending work, source changes, stale handles, phase changes at
handoff, restore invalidation, and ownership through crash recovery. It
found and corrected four implementation defects.

- A caller could release a shared memoryview of manifest CRCs. The public
  view now refers to an immutable frame and can be released independently.
- Looking up destination storage before CRC validation could let bad DATA
  encounter a storage error. The engine now completes chunk validation
  before opening the destination.
- If a fatal I/O error also prevented writing the failure checkpoint, the
  engine could resume from the old local phase. It now keeps the failure
  intent and suppresses work until the terminal checkpoint can commit.
- SQLite sealing previously updated the large BLOB row and materialized
  object-sized data. The verified phase now seals the output atomically
  by updating bounded checkpoint metadata only.

Local metadata checksums and a hard SQLite page cap were added during
fault qualification. The four open canonical specification observations
have conservative local treatments. [Specification issue notes](SPEC_ISSUES.md)

## Resource and performance measurements

AMD Ryzen 7 3800XT, Linux 6.17 x86-64, CPython 3.12.3, SQLite 3.45.1,
ext4 on `/dev/sdb2`. These are single runs of the file-backed source
and SQLite receiver, including frame delivery in-process, restart
revalidation and final output read. Message budget was 65,536 bytes and
chunk size 65,500 bytes. The receiver database and source were in
temporary directories on the same filesystem.

| Workload | Prepare | Ordinary delivery | Restore readback | Finalization | Total wall / CPU | Process peak RSS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 MiB ordinary | 0.177 s | 0.780 s | 0.173 s | 0.027 s | 1.208 / 0.804 s | 23,532 KiB |
| 1 MiB with genuine CRC collision | 0.178 s | 0.793 s | 0.172 s | 0.375 s | 1.584 / 1.094 s | 23,440 KiB |
| 16 MiB ordinary | 2.128 s | 12.589 s | 2.666 s | 0.597 s | 18.574 / 14.885 s | 24,204 KiB |

Startup process peaks were 22,284, 22,320 and 21,932 KiB, respectively.
Receiver database sizes were 1,081,344 bytes for both 1 MiB runs and
16,826,368 bytes for the 16 MiB run. These values exclude the transient
journal and source files. Output SHA-256 was separately checked in each
run. Optional generic hash measurements used 100 MiB of repeated 64 KiB
buffers outside the default transfer profile. Incremental CRC-32C took
12.759 s, whole SHA-256 took 0.050 s and per-buffer SHA-256 took 0.050 s,
with a 19,244 KiB process peak. These desktop measurements provide no
mobile, battery or thermal evidence. One and four GiB workloads were
outside the measured profile.

```sh
PYTHONPATH=implementations/python python3 implementations/python/examples/benchmark_sqlite.py --mib 1 --directory /tmp
PYTHONPATH=implementations/python python3 implementations/python/examples/benchmark_sqlite.py --mib 1 --collision --directory /tmp
PYTHONPATH=implementations/python python3 implementations/python/examples/benchmark_sqlite.py --mib 16 --directory /tmp
```
