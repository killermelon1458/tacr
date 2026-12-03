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
| `python3 -B tools/verify_vectors.py` | Six integrity anchors, 11 layouts and three invalid layouts, 18 capacities, 16 admissions, 2,888 brute-force capacity comparisons, 30 valid binary frames, and 48 named negative predicates. |
| `python3 -B tools/check_regressions.py` | One- and two-hole repair calculations, correlated chunk and frame CRCs, 4,096 bounded cursor schedules, checkpoint predicates, baseline capacity spot checks, and structure and frame references of 11 lifecycle traces. |
| `python3 -B tools/verify_vectors.py --crypto-cases \| java -XX:-UsePerfData tools/CheckCrypto.java` | 58 checksum and digest comparisons using independent Java providers. |
| `python3 -B tools/package.py` | Complete checksum coverage of specification, tooling and fixture files. |

The Python generator computes a reflected CRC; the verifier uses the normal
polynomial and reverses input/output bits. It derives geometry independently
from encoded field lengths and validates tagged preimages from parsed bytes.
The Java check confirms SHA-256 and CRC-32C values independently of the Python
providers. The layout ceiling is arithmetic only. There were no multi-gigabyte
allocations in the checks.

For a supported package edit, regenerate applicable fixtures and refresh
checksums with `python3 -B tools/package.py --write-checksums`. To export,
run `python3 -B tools/package.py --export /path/to/new-draft2.zip`. The
export is a local deterministic ZIP including the checksum list. The
export command requires a fresh output path.

## Evidence boundary and readiness

The wire and scalar checks and targeted abstract fault probes passed. The
lifecycle traces are qualification fixtures. Their frame references and
structure were checked; their full outcomes have not been executed against
a transfer engine or durable storage adapter. Adapter crash/kill testing,
device measurement and bidirectional independent-engine interoperability
remain future qualification work.

Implementation-readiness recommendation is **pending independent review of
the committed Draft 2 candidate and resolution of material review findings**.
The draft remains provisional.
