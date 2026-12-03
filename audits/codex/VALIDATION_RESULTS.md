# Audit validation results

## Environment and baseline

All project work and Git metadata stayed in the supplied workspace. No dependencies were downloaded. Tools used were Git 2.43.0, Info-ZIP, sha256sum, Python 3.12.3 and its standard library, GCC 13.3.0 with undefined-behavior sanitizer, and OpenJDK 21.0.13.1 on Linux x86_64. Kotlin and Rust compilers were not found on PATH. The audit used one repository-local author identity.

The ZIP’s SHA-256 was `b1eb6448562497b4bbf70e47d525a6ad2dc9504207b1ea0110100fc7fd5065b1`. Its 22 ZIP entries passed CRC checks. Before extraction, inspection rejected absolute paths, noncanonical paths, parent traversal, nonregular entries and duplicate paths. The checksum list exactly covered the other 21 files and all SHA-256 digests matched. Exact post-extraction comparison confirmed each of the 22 files equals the corresponding ZIP member. The original archive and extracted tree were committed before substantive analysis in `f96aa301906e59bb5a6b4a870e210331157a5968`.

Default `git init` failed on a pre-existing read-only `.git` mount. The repository was initialized into writable `.audit-git` in the same workspace, with the workspace as its work tree. No remote was configured. The final baseline comparison passed, with no content or mode changes to the original tracked package.

## Commands and observed results

Run from the workspace root. Python must run with assertions enabled.

| Command | Result |
|---|---|
| `unzip -Z -l TACR_V1_Specification_Draft_1.zip` | 22 regular entries, 128,430 uncompressed bytes |
| `unzip -t TACR_V1_Specification_Draft_1.zip` and `sha256sum TACR_V1_Specification_Draft_1.zip` | ZIP CRCs and stated SHA-256 confirmed |
| `(cd tacr-v1-draft1 && sha256sum -c PACKAGE_SHA256SUMS.txt)` | 21/21 package hashes passed |
| `python3 -B tacr-v1-draft1/tools/verify_vectors.py` | 6 integrity, 11 layout, 17 capacity, 14 admission, 20 wire and 20 structural negatives passed |
| `python3 -B tacr-v1-draft1/tools/generate_vectors.py --check` | All six checked-in fixture files matched regeneration |
| `python3 -B audit/tools/check_vectors.py` | Confirmed all supplied scalar fixtures including 3 invalid generic layouts, 2,000 shuffled layout trials, 2,526 fixed-budget minimum-C cases and 1,000 tight-budget searches. Checked 6 integrity records, exact collision CRC and distinct SHA, 20 canonical frames, 20 structural negatives, 13 context-predicate negatives, 2,000 arbitrary input arrays and 1,177 exact-frame length mutations. |
| `python3 -B audit/tools/check_traces.py` | Verified reproducible directed fixtures and the same-delta corruption effects; experimentally checked the proposed digest preimages. Exercised 6 event orderings, 6 receiver checkpoints, 5 completion checkpoints, repair reselection and an ascending-starvation prefix. |
| `java -XX:-UsePerfData audit/tools/BoundaryProbe.java` | Big-endian unsigned fields, high-bit u64 exclusion, max allowed product, JDK CRC-32C and SHA-256 passed |
| C11 probe command below | Endian conversion, length overflow, V1 maximum plus one rejection, unsigned generic layout, no sanitizer output |
| `git --git-dir=.audit-git --work-tree=. diff --exit-code f96aa30 -- TACR_V1_Specification_Draft_1.zip tacr-v1-draft1` | Clean |
| `git --git-dir=.audit-git --work-tree=. fsck --full` and `git --git-dir=.audit-git --work-tree=. remote` | Repository integrity check clean; empty remote list |
| Local acceptance check using Python `zipfile`, `hashlib`, `json` and `re` | Exact archive extraction, 16 sequential finding IDs, severity counts, proposal and test coverage references, and existence of affected documents confirmed |

Compile and run the C probe with a temporary build directory in the assigned workspace.

```sh
(
  set -e
  mkdir audit/.build
  trap 'rm -f audit/.build/boundary_probe; rmdir audit/.build' EXIT
  cc -std=c11 -Wall -Wextra -Werror -fsanitize=undefined -o audit/.build/boundary_probe audit/tools/boundary_probe.c
  audit/.build/boundary_probe
)
```

The mathematical check uses independently enumerated per-message bounds and an independent ceiling formulation, with fixed seeds `0x54414352` for partition data and `0xB17` for bounded arbitrary input arrays. It does not allocate files or message buffers near wire maxima. The Python CRC check uses a normal-polynomial most-significant-bit division calculation. The package generator uses a reflected per-bit path and its verifier uses a reflected table. SHA-256 in Python uses the same standard provider interface as the package, and representative SHA/CRC values were separately checked using Java.

Reproduce the counterexamples using `python3 -B audit/tools/check_traces.py` and [the directed wire fixtures](fixtures/directed-wire-cases.json). Pass `--write-fixtures` to reproduce only the audit fixture file. The modeled durable cuts represent required abstract commit states and ordering. They do not simulate physical storage devices or implement a persistent adapter.

## Observed draft failures and limits of evidence

- TACR-001. A CRC-preserving ID mutation has the same 32-byte payload and trailer as the original. Draft equality permits a different OFFERED sender for the same bytes to commit. Proposed header-and-digest binding rejected the mutation in the byte probe.
- TACR-002. A CRC-preserving list alteration invalidated one clean chunk and its correct replacement could not match the accepted list. A valid later list is a conflicting list under the draft. Proposed SHA check rejected the same payload mutation in the byte probe.
- TACR-004. The two exact fixture MANIFEST lengths are 92 and 96. The new one is valid against its own B and invalid under the retained cap. That difference exposes the conflict predicate disagreement.
- TACR-015. The supplied verifier accepted a valid-CRC all-zero bitmap substituted in memory as a positive frame. The independent parser rejected it. No packaged fixture was modified; the checked-in positive frames agree with the wire spec.
- There were no unexpected failures in the final runs. The initial Git initialization error was recovered within the workspace. Directed tests succeed by confirming specified counterexamples and clearly distinguish draft behavior from proposed behavior.

The bundled verifier does not execute contextual variants or lifecycle scripts. The audit’s 13 context predicates use fixture-specific state, separate from a complete transfer engine. None of the nine declarative lifecycle scripts was executed end to end. Physical durability, arbitrary malfunctioning storage, network I/O, runtime throughput or battery figures, Kotlin/Rust behavior, and bidirectional independent engine interoperability remain unverified. Expiry window assumptions and storage guarantees require application or adapter evidence during implementation qualification.
