# Draft 2 candidate validation

The baseline inventory confirmed that both audit extracts match canonical
Draft 1 commit `798a369fd203060de32c22303a936020a930b6ca`. Both source ZIPs
passed ZIP integrity checks and had SHA-256
`b1eb6448562497b4bbf70e47d525a6ad2dc9504207b1ea0110100fc7fd5065b1`.
All 21 Draft 1 package checksums and its bundled verifier passed.

## Candidate checks

Run from the package directory with Python assertions enabled. Candidate checks
ran on Linux with Python 3.12.3 and OpenJDK 21.0.13.1.

| Command | Verified result |
| --- | --- |
| `python3 -B tools/generate_vectors.py --check` | Four generated JSON files match byte for byte. |
| `python3 -B tools/verify_vectors.py` | Six integrity anchors, 11 layouts and three invalid layouts, 18 capacities, 17 admissions, 2,888 brute-force capacity comparisons, 30 valid binary frames, and 51 named rejection checks. |
| `python3 -B tools/check_regressions.py` | One- and two-hole repair calculations, correlated chunk and frame CRCs, 4,096 schedules for the three-class round-robin example with re-raised controls, checkpoint predicates through ordered clear cuts, readback checks for unknown torn-neighbor damage, declared-budget checks, and structure and frame references of 15 lifecycle traces. |
| `python3 -B tools/verify_vectors.py --crypto-cases \| java -XX:-UsePerfData tools/CheckCrypto.java` | 58 checksum and digest comparisons using independent Java providers. |
| `python3 -B tools/package.py` | Complete checksum coverage of specification, tooling and fixture files. |

The Python generator computes a reflected CRC; the verifier uses the normal
polynomial and reverses input/output bits. It derives geometry independently
from encoded field lengths and validates tagged preimages from parsed bytes.
The Java check confirms SHA-256 and CRC-32C values independently of the Python
providers. The layout ceiling is arithmetic only. There were no multi-gigabyte
allocations in the checks. A standalone C11 probe with undefined-behavior
sanitization also passed eight fixed-width cases, including the wire-ceiling
layout, excessive L, misalignment, and the recovery budget one byte short.
The authority text, qualification gates and all ten review dispositions were
checked against the baseline and the review findings.

For a supported package edit, regenerate applicable fixtures and refresh
checksums with `python3 -B tools/package.py --write-checksums`. To export,
run `python3 -B tools/package.py --export /path/to/new-draft2.zip`. The
export is a local deterministic ZIP including the checksum list. The
export command requires a fresh output path.

## Independent review evidence

Claude's D2-REVIEW-01 examined `5a9c75eee00c444e9353be23acff4f86a0f839e6`.
It independently rebuilt the 30 positive frames, checked the 48 original
negative cases and ran scheduling and storage fault models. Those models
identified strict control priority as a starvation case and found 46 repair
failures in 2,000 torn-neighbor runs without revalidation, versus zero in
2,000 with revalidation. The ten findings are tracked in the repository
finding register. The existing canonical frames are unchanged in the
corrected candidate. The independent verdict applies to the reviewed
revision, with readiness conditional on corrections.

## Evidence boundary and readiness

The wire and scalar checks and targeted abstract fault probes passed. The
lifecycle traces are qualification fixtures. Their frame references and
structure were checked; their full outcomes have not been executed against
a transfer engine or durable storage adapter. Adapter crash/kill testing,
device measurement and bidirectional independent-engine interoperability
remain future qualification work.

Implementation-readiness recommendation is **pending focused independent review
of the corrected Draft 2 candidate**.
The draft remains provisional.
