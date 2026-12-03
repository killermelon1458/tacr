# TACR V1 independent implementation preparation

**Status.** Claude's [focused D2-REVIEW-02 verdict](../audits/claude-draft2/reviews/D2-REVIEW-02_0afdc1f.md)
found Draft 2 ready for independent implementation. The specification is
unfrozen. Production readiness and interoperability qualification require
implementation evidence. Both assignments are prepared and await separate
owner initiation.

## Baseline and assignments

The initial approved specification revision is
`0afdc1ff9bf2928e71a0708ace9517a31080f35f`. The full [specification tree](../spec/v1/README.md),
including [fixtures](../spec/v1/test-vectors/README.md) and
[qualification requirements](../spec/v1/TEST_REQUIREMENTS.md), comes directly
from that commit. The local annotated tag `v1-draft2-implementation-baseline`
points to the administrative closeout commit that both branches start from.
Use `git rev-parse 'v1-draft2-implementation-baseline^{commit}'` to resolve
that commit. The canonical checkout is on `spec/v1-draft2`.

| Assignment | Agent | Branch | Worktree |
| --- | --- | --- | --- |
| Python | Codex | `impl/python-v1` | `~/git-worktrees/tacr-python/` |
| Kotlin | Claude | `impl/kotlin-v1` | `~/git-worktrees/tacr-kotlin/` |

The [finding register](../decisions/FINDING_RESOLUTIONS.md#claude-draft-2-review-d2-review-02)
tracks the four nonblocking observations D2R-11 through D2R-14. Their proposed
directions require approval through specification change control before they
become part of the baseline.

## Independent design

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

Use `~/.local/state/tacr/coordination/`. Codex maintains the shared
`SPEC_ISSUES.md` index. Submit a new issue in the author's
`SPEC_ISSUES_PYTHON.md` or `SPEC_ISSUES_KOTLIN.md`, creating that file when
needed. Include a stable ID, author, approved spec revision, affected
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
| M6 — Cross-language interoperability | Pending separate owner authorization after both independent M5 qualifications. Exercise Python sender to Kotlin receiver and the reverse, bidirectional and concurrent transfers, cross-language faults, exceptional and restart recovery, resource and performance qualification, and resolution of implementation-discovered specification defects. |

Before freeze, meet the specification's [qualification gate](../spec/v1/TEST_REQUIREMENTS.md#9-freeze-criteria),
including reviewed normative text and fixtures, passing directed and randomized
tests, restart and durability evidence for claimed adapters, and bidirectional
wire interoperability between two independent implementations in different
languages. Specification freeze requires explicit owner approval.
