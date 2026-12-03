# TACR 0.1.0-alpha.2 publication-readiness report

Prepared 2026-12-03 by the Python maintainer and primary coordinator
(Claude, AI agent) for the project owner. Nothing has been pushed or
published. **The TACR V1 specification remains an unfrozen development
draft.**

## Summary

| Question | Answer |
| --- | --- |
| What changed since 0.1.0-alpha.1 | Apache-2.0 licensing, license metadata in both packages, publication-oriented documentation, audit provenance notes. **No library code, wire, fixture or specification change.** |
| Ready for public publication as a development prerelease | **Yes**, as described here, once the owner authorizes it. See [publication blockers](#outstanding-items-before-or-at-publication) (none technical). |
| Ready for a stable release | **No.** That still needs a frozen specification and the qualification gaps listed under [limitations](#supported-platforms-and-known-limitations). |
| Local prerelease tag | `v0.1.0-alpha.2`, annotated, on the commit that adds this report. `v0.1.0-alpha.1` (on `ffaae8a`) is preserved as the M6 release baseline. |
| Specification | `spec/v1` tree `73208d24fa42f2cc0cabb306b0c8f6f2a9a14e1b`, unchanged since `cbd975a`; wire format V1 Draft 2, **not frozen**. |

## Repository management

- The canonical checkout `~/git/tacr` is on `main`. The owner's working-copy
  README edit was verified identical to its committed form in `6edceb5`
  (SHA-256 `3a3ff5f0…`) and was set aside without a forced checkout. It is
  kept in stash entry `7fde73f3` ("tacr-owner-readme-before-main-switch-2026-12-03")
  and copied, with a patch, under `.work/alpha2/`. The owner-authored
  "External AI Agent Invocation" section is in the new README verbatim.
- The work was done on local branch `release/v0.1.0-alpha.2` from `ffaae8a`
  and fast-forwarded into `main`.
- Historical branches (`spec/v1-draft2`, `impl/python-v1`, `impl/kotlin-v1`,
  `integration/v1`), worktrees, tags and the audit repositories are untouched.

## Apache-2.0 licensing changes

| Item | Change |
| --- | --- |
| `LICENSE` (root) | Official, unmodified Apache License 2.0 text, SHA-256 `cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30` (matches `https://www.apache.org/licenses/LICENSE-2.0.txt`). Covers the whole repository: specification, implementations, interop tooling, vectors and fixtures, documentation, audit and qualification material. |
| `implementations/python/LICENSE`, `implementations/kotlin/LICENSE` | Identical copies so each build can package the license. |
| Python package | `license = "Apache-2.0"`, `license-files = ["LICENSE"]` (PEP 639; `setuptools>=77`). Wheel metadata `License-Expression: Apache-2.0`; license in `dist-info/licenses/LICENSE` and in the sdist. |
| Kotlin package | POM `<licenses>` entry Apache-2.0; `META-INF/LICENSE` in the library and sources jars. |
| README and guides | License sections in the root, Python and Kotlin READMEs and the integration guides. |
| Not added | No copyright line, `NOTICE` file or per-file headers: the copyright holder is the owner's decision (see below). The `spec/v1` package was left byte-identical so its reviewed tree hash and `PACKAGE_SHA256SUMS.txt` remain valid; the root `LICENSE` covers it. |

Third-party material: the Gradle wrapper (`gradlew`, `gradlew.bat`,
`gradle/wrapper/gradle-wrapper.jar`) is Gradle's Apache-2.0 code with its
own headers; the jar matches Gradle's published SHA-256 for 9.4.0
(`55243ef5…`). The Kotlin library's only runtime dependency, kotlin-stdlib,
is Apache-2.0 and is referenced, not bundled. Build and test dependencies
(Kotlin Gradle plugin, JUnit 5 under EPL-2.0, setuptools under MIT) are not
redistributed. The M6 interop driver jar bundles kotlin-stdlib; it is test
tooling and is not part of the release artifacts.

## Historical audit preservation

Re-verified byte for byte on 2026-12-03; nothing new needed importing.

| Source | Evidence | Result |
| --- | --- | --- |
| `~/git/tacr_codex` (`f8b1343`) | All 11 tracked `audit/` files (report, findings JSON, proposed changes, test gaps, validation results, work log, fixtures, tools) | Identical to `audits/codex/` |
| `~/git/tacr_claude` (`8320f5a`) | All 16 tracked `audit/` files (report, fixtures, results, tools) | Identical to `audits/claude/` |
| `~/.local/state/tacr/reviewer` (`19aeefc`) | All 20 reviews, findings, results, tools and fixtures; the two first-review tool versions at `c7581c5` | Identical to `audits/claude-draft2/` |

Intentionally not imported: the duplicate Draft 1 specification snapshots
and zip archives (Draft 1 is commit `798a369`), and agents' local
work-state notes. Finding dispositions are in
[FINDING_RESOLUTIONS](../decisions/FINDING_RESOLUTIONS.md). `audits/README.md`
now states that these are AI-assisted independent technical reviews, not
third-party certification. A clearly marked supplementary note was added to
[REVIEW_KOTLIN.md](../implementations/interop/REVIEW_KOTLIN.md) because it
still shows M6-K-IMPL-01 as "Open" although it was fixed; no review text was
changed.

## Publication inspection

| Check | Result |
| --- | --- |
| Credentials and secrets (all history, file contents and commit messages) | None found. |
| Personal information | Every commit's author and committer is the owner's configured Git name and email; they will be public on push. Commit messages contain only the `noreply@anthropic.com` co-author trailer. No other email address is in the tree. |
| Machine-specific information | The local account and host name `obtuse` and paths under `/home/obtuse` appear in qualification logs and replay traces (`implementations/interop/evidence/`) and in `docs/history/M6_HANDOFF_CODEX_TO_CLAUDE.md`. Home-relative paths such as `~/git/tacr_codex` and `~/.local/state/tacr/` appear in AGENTS.md and historical documents. They are not secrets. The evidence is left unaltered because trace hashes are recorded in `cases.jsonl`. |
| Temporary and generated files | None tracked in any commit. `.work/` and `__pycache__/` are ignored. |
| Size | 206 tracked files; repository 5.1 MiB. The largest file is a 238 KB replay trace. The evidence is proportionate and is kept. |
| Distribution artifacts | Contain only library code, metadata and the license. The sdist now records `root/root` instead of the local account. The Maven `maven-metadata.xml` contains a build timestamp. |
| Agent instruction files | `AGENTS.md` and `CLAUDE.md` are owner-authored development policy and are kept. |
| Claims | README and guides state the unfrozen draft status, untested platforms and the security model. No certification or production-readiness claim remains. Nonblocking: `spec/v1/README.md` still says "Implementation readiness is pending focused review", which predates D2-REVIEW-02. It is left unchanged to keep the specification package byte-stable and to avoid wording-only spec churn; fix it at the next spec revision. |

## Release artifacts

Staged locally (untracked) under `.work/release/0.1.0-alpha.2/` with a
verifying `SHA256SUMS`. All were built from clean `git archive` exports.

| Artifact | SHA-256 | Reproducibility |
| --- | --- | --- |
| `python/tacr-0.1.0a2-py3-none-any.whl` | `8dc81df58f87668b66e77cd1be51808c8e1115f48d4a0dfd3a6c2f9474504c54` | Byte-identical across 3 clean builds (`SOURCE_DATE_EPOCH=1796342400`, setuptools 84.2.1, CPython 3.12.3) |
| `python/tacr-0.1.0a2.tar.gz` (sdist) | `14e19187fd4930f709dd6dc6473c66cf5f077bbbb740a54f551910803df37ff0` | The archive is not byte-reproducible (it records file times); the extracted contents are identical across builds |
| `kotlin/tacr-kotlin-0.1.0-alpha.2.jar` | `88d6bc2d36958df667860e198ed2e2d84833a9c68b73dfa3f0fefd7a40546e73` | Byte-identical across 3 clean builds (Gradle 9.4.0 offline, OpenJDK 21) |
| `kotlin/tacr-kotlin-0.1.0-alpha.2-sources.jar` | `e871820e5094bcbe2c281f34cb3748a6852d963960c7d20236c06d4e9948f395` | Yes |
| `…/tacr-kotlin-0.1.0-alpha.2.pom` | `95ec058f6a9756b4e7aa00a89426a671a2cf81c8cf3fdbdb92bcede202314529` | Yes |
| `…/tacr-kotlin-0.1.0-alpha.2.module` | `d8ac887a92393e79e8cc93ce0ca008a13e85135c910b868dbc5bc6c23c1cce3b` | Yes |
| `LICENSE` | `cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30` | — |

Content equivalence to the qualified alpha.1 code:

- The `tacr/` package in the wheel is identical to the 0.1.0a1 wheel.
- The Kotlin library and sources jars differ from 0.1.0-alpha.1 only by the
  added `META-INF/LICENSE`; every class and source file is identical.
- The interop driver jar built from this tree is byte-identical to the
  M6-qualified driver (`ac39b82c…`).

## Validation

| Check | Result |
| --- | --- |
| Python unit and qualification suite (clean export) | 39/39 passed |
| Kotlin test suite (clean export, `./gradlew --offline test`) | 152/152 passed, 0 skipped |
| Wheel install in a fresh venv; `in_memory.py` and `persistent_exchange.py` (lossy link, receiver restart) | Passed; license file installed |
| sdist install in a fresh venv (isolated build fetches setuptools ≥ 77) and both examples | Passed |
| Kotlin standalone example from a clean copy against the local Maven repository | Passed (receiver restart, CONFIRMED, digest match) |
| Shared harness (`run.py`) from a clone of `61a0765` with the alpha.2-built driver jar | All stages passed: 14 directed, 30 lifecycle fixtures, 102 invalid-message fixtures, 100 randomized trials (seed 633000, 50 per direction) |
| Committed M6 CRC-32C collision traces (`evidence/m6-final/replay/collision-{0,1}`) replayed on fresh stores | 2/2 exact replays |
| Kotlin maintainer's independent harness (`xharness.py`), seeds 7700–7709 | 10/10 passed: 24 transfers, 17,235 frames, 20 process kills, 7 deliberate CRC-32C collisions (3 repaired through SHA-256 recovery, 4 restarted) |

The full M6 campaign was not repeated: no implementation code changed.

The Kotlin maintainer's session was unavailable during this assignment.
The review request for the Kotlin build and documentation changes is
recorded as M6-COORD-08 in the coordination directory, and Kotlin
reproducibility was verified by the primary coordinator alone.

## Supported platforms and known limitations

| Item | Status |
| --- | --- |
| Python | CPython 3.11+; tested on 3.12.3, x86-64 Linux, SQLite 3.45.1. No runtime dependencies. The SQLite store requires POSIX. |
| Kotlin/JVM | Java 8 bytecode, kotlin-stdlib only; tested on OpenJDK 21, x86-64 Linux. The file store requires POSIX rename semantics. |
| Android | Not verified on any device or emulator. |
| macOS and Windows | Not tested. |
| Durability | Process kill and restart qualified on ext4. Physical power loss is not qualified. |
| Real transports and applications | Not yet qualified. |
| Performance | Python is pure Python. About 1.6–1.8 MiB/s cross-language for a 16 MiB object on the M6 test host. |
| Wire format | V1 Draft 2, unfrozen. The provisional version byte and draft label are unchanged. |

Nonblocking observations carried forward:

- D2R-12: Python revalidates every valid chunk on restart.
- D2R-13: wording on ID uniqueness.
- D2R-14: local diagnostic names differ.
- K-03: the JVM array-size bound.
- The stale status line in `spec/v1/README.md`.

Before freezing the specification:

1. Get a fresh independent review of the `cbd975a` clarifications.
2. Collect durability evidence on the target storage, including power loss.
3. Complete a real application and transport integration, ideally including Android.
4. The owner decides the version byte and draft label.

## Outstanding items before or at publication

No technical blockers. Owner decisions:

1. **Copyright notice (optional).** Apache-2.0 applies without one. If a
   copyright line or `NOTICE` file is wanted, the owner must state the
   holder; agents did not invent one. Contributions were largely
   AI-generated under the owner's direction.
2. **Public identity.** On push, commit metadata exposes the owner's Git name
   and email, and the evidence logs expose the local account name. Neither
   needs a history rewrite unless the owner wants that.
3. **Which tags to publish.** Push only the intended tags; see the commands below.
4. **Package registries.** Neither PyPI nor Maven Central is configured.
   The Maven group `tacr` is not a reverse-DNS namespace and would need to
   change before Maven Central publication.

## Commands for the owner (not run)

```sh
cd ~/git/tacr
git log --oneline -1 main                 # expect the commit tagged v0.1.0-alpha.2
git push origin main
git push origin v0.1.0-alpha.1 v0.1.0-alpha.2
# optional historical references:
# git push origin v1-draft2-implementation-baseline kotlin-v1-m5-independent-baseline
```

`origin` is `git@github.com:killermelon1458/tacr.git`. Its `main` is
`798a369`, an ancestor of local `main`, so the push is a fast-forward. A
GitHub release or package upload is a separate step: attach the files from
`.work/release/0.1.0-alpha.2/` with `SHA256SUMS`.

## Publication record (2026-12-03)

The owner authorized publication after accepting this report. Owner decisions:

- Apache-2.0 is kept with no copyright line or NOTICE file.
- Git author information and local account names may stay public.
- PyPI and Maven Central publication is deferred.
- The specification remains unfrozen.

| Item | Value |
| --- | --- |
| Public repository | https://github.com/killermelon1458/tacr (fast-forward push `798a369..2212f44`, no force) |
| Prerelease | https://github.com/killermelon1458/tacr/releases/tag/v0.1.0-alpha.2 (marked prerelease) |
| Published tags | `v0.1.0-alpha.2` → `2212f44`, `v0.1.0-alpha.1` → `ffaae8a` (historical M6 baseline, no separate download), `v1-draft2-implementation-baseline` → `ddd4329`, `kotlin-v1-m5-independent-baseline` → `7e27563` |
| Python independent baseline | `c317bd2`. No tag existed and none was created; the commit is published as part of `main`'s history and is identified in `implementations/README.md`. |
| Release assets | The wheel, sdist, Kotlin jar, sources jar, POM, Gradle module, `tacr-kotlin-0.1.0-alpha.2-maven-repo.tar.gz` (SHA-256 `546e8411695e685211d3d8d04952ada465b5d1e3ad008b0ee3ed83a2e5aefbba`, the local Maven repository layout) and `SHA256SUMS`. Every asset was downloaded anonymously after publication and matched the qualified hashes above. |
| Kotlin packaging review | **Still outstanding.** M6-COORD-08 asks the Kotlin maintainer to review the Kotlin build and doc changes in `65dac1a` and `583380b`; that session was unavailable. The owner ruled the review non-blocking. Reproducibility and the class-level identity with alpha.1 were verified by the primary coordinator only. |
