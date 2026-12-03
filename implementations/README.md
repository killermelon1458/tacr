# TACR V1 implementations

**Status (2026-12-03).** Two independently developed native implementations
of TACR V1 Draft 2 are consolidated here. Each passed its own M5
qualification independently and both passed M6 cross-language
interoperability qualification. They are released locally as development
prereleases for experimental application integration. The specification is
**not frozen**.

| Implementation | Directory | Build | Library version | Independent M5 baseline |
| --- | --- | --- | --- | --- |
| Python (CPython 3.11+, no dependencies) | [python](python/README.md) | setuptools wheel / sdist | `0.1.0a2` | `c317bd2` (originally Codex) |
| Kotlin/JVM (Java 8 bytecode, kotlin-stdlib only) | [kotlin](kotlin/README.md) | Gradle, local Maven repo | `0.1.0-alpha.2` | `7e27563`, tag `kotlin-v1-m5-independent-baseline` (Claude) |
| Cross-language harness and M6 evidence | [interop](interop/README.md) | Python scripts driving both | — | — |

Application developers should start with the
[integration guide](../docs/INTEGRATION.md). The
[0.1.0-alpha.2 publication-readiness report](../docs/RELEASE_0.1.0-alpha.2.md)
and the [0.1.0-alpha.1 release-readiness report](../docs/RELEASE_0.1.0-alpha.1.md)
record exact commits, artifact hashes and qualification results. Everything
here is licensed under the [Apache License 2.0](../LICENSE).

Development history. The two implementations were written on separate
branches (`impl/python-v1`, `impl/kotlin-v1`) without inspecting each other
until the owner lifted independence after M5. Commits after the baselines
above are collaborative M6 corrections and review fixes; they are listed in
the qualification reports. Both branches were merged into `main` with their
full histories. Each implementation keeps its own build, dependencies and
public API; there is no shared native code.

## Development rules that still apply

Interoperability is defined by the [specification](../spec/v1/README.md)
and its fixtures, never by either implementation. Report specification
issues through change control (below) rather than working around them in
one language. Keep a regression in both implementations for any
interoperability-relevant correction and rerun the interop harness.

## Historical: independent design rules (M1–M5)

Each agent works in its assigned worktree and implements the approved
specification in its own language. Git worktrees share objects and refs.
Isolation is organizational, and both agents must honor it until the owner
authorizes lifting it after M5. Before that point each agent must avoid
inspecting, copying, imitating or deriving an implementation from the other
agent's production code. The independence requirement extends to module and
class structure, state-machine design, storage details and implementation
workarounds. A shared reference engine would compromise independent design.

Agents may exchange specification issues, approved normative changes,
qualification requirements and their approved interpretations, milestone
status, blockers and owner decisions. The shared development inputs are the
approved normative text, fixtures and conformance requirements. Code-derived
interpretations require central resolution before they can govern either
implementation. Archived review tools and experiments are historical evidence.

Python should be native Python with minimal dependencies and deterministic,
inspectable tests. Kotlin should be native Kotlin with a core usable from
ordinary JVM and Android applications, including older Android devices where
practical. Keep Android-specific APIs outside the core where practical.
Language versions, builds, frameworks and dependencies are delegated
implementation choices.

## Specification change control

During M1–M6 the maintainers exchanged issues in a local coordination
directory (`~/.local/state/tacr/coordination/`, not part of this repository);
their outcomes are recorded in [FINDING_RESOLUTIONS](../decisions/FINDING_RESOLUTIONS.md).
New specification issues should be reported to the project maintainers. Include a stable ID, author, approved spec revision, affected
requirement, the ambiguous or failing scenario, proposed correction, and
whether the issue blocks progress. Include only evidence that respects the
independence boundary.

The specification maintainer records the disposition in the index and
commits any approved change on the canonical specification branch.
Substantive decisions and resulting qualification changes are preserved in the
canonical repository. The maintainer gives both agents the same approved
revision, decision and fixture implications. Both agents adopt that exact
normative tree and record the revision used for qualification. Branch-local
changes cannot establish authoritative behavior. Routine language and adapter
decisions that leave interoperability intact remain delegated.

## Milestones

| Milestone | Shared deliverables |
| --- | --- |
| M1 — Generic foundations | Chunk mathematics, CRC-32C and SHA-256, byte-range storage abstractions, generic reconstruction, and boundary and property tests. |
| M2 — Wire protocol | Canonical codec, integrity checks for messages and manifests, transfer-bound completion, capacity and admission arithmetic, malformed-input rejection, and qualification against exact wire fixtures. |
| M3 — Transfer engine | Sender and receiver lifecycles, explicit manifest admission, receiver bitmap requests, fair outgoing scheduling, selective retransmission, duplicate and out-of-order handling, verified completion and ACK, and application-controlled retry and expiration. |
| M4 — Persistence and exceptional recovery | Durable adapters, consistent checkpoints and restart revalidation, source immutability, exceptional SHA-256 recovery including deliberate CRC-32C collisions, terminal retention, and restart-safe cleanup. |
| M5 — Independent qualification | Applicable normative fixtures and lifecycle scenarios, deterministic fault injection, resource limits, process termination and restart, storage consistency, an independent implementation self-audit, and documented limits and evidence. |
| M6 — Cross-language interoperability | Complete 2026-12-03 ([report](interop/QUALIFICATION.md)). Exercise Python sender to Kotlin receiver and the reverse, bidirectional and concurrent transfers, cross-language faults, exceptional and restart recovery, resource and performance qualification, and resolution of implementation-discovered specification defects. |

Before freeze, meet the specification's [qualification gate](../spec/v1/TEST_REQUIREMENTS.md#9-freeze-criteria),
including reviewed normative text and fixtures, passing directed and randomized
tests, restart and durability evidence for claimed adapters, and bidirectional
wire interoperability between two independent implementations in different
languages. Specification freeze requires explicit owner approval.
