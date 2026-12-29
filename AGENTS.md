AGENTS.md — TACR Project Instructions

1. Project Purpose

TACR (Transport-Agnostic Chunking and Reconstruction) is a language-independent protocol and library architecture for reliable reconstruction of arbitrary binary objects using application-provided communication mechanisms.

The project prioritizes, in order:

1. Correctness.
2. Reliability.
3. Interoperability.
4. Architectural simplicity.
5. Resource efficiency.
6. Maintainability.
7. Extensibility.
8. Performance optimization.

Do not sacrifice correctness, reliability, or interoperability to reduce implementation effort or improve benchmark results.

Prefer established algorithms and proven engineering mechanisms over novel solutions unless a demonstrated requirement justifies additional complexity.

2. Repository and Workspace Locations

Canonical project repository:

"~/git/tacr/"

Original independent Codex audit repository:

"~/git/tacr_codex/"

Original independent Claude audit repository:

"~/git/tacr_claude/"

Shared agent coordination directory:

"~/.local/state/tacr/coordination/"

The original Draft 1 specification is preserved in the canonical repository's initial commit:

"798a369"

The canonical repository is the authoritative location for approved specifications, implementations, interoperability fixtures, project documentation, and development history.

The original audit repositories are historical evidence and must be treated as read-only unless the owner explicitly authorizes further work within them.

Do not modify unrelated repositories, system configuration, or other agents' workspaces.

The shared coordination directory is an explicitly authorized exception to normal repository workspace boundaries.

3. Owner Authority

The project owner retains final authority over:

- Project requirements.
- Major architectural decisions.
- Supported protocol capabilities.
- Specification freezes.
- Implementation release approval.
- Public releases.
- Remote repository publication.
- Licensing decisions.
- Changes to agent responsibilities.

Agents are encouraged to work autonomously within their assigned scope.

Do not request owner approval for routine engineering decisions, straightforward defect corrections, documentation improvements, or ordinary test development.

Request owner direction when a proposed decision would materially:

- Change the project's intended scope.
- Weaken an existing reliability guarantee.
- Introduce a new required integrity algorithm.
- Introduce transport or security dependencies.
- Increase V1 protocol complexity substantially.
- Compromise architectural separation.
- Break an already frozen interoperability specification.
- Introduce a significant external dependency.
- Require destructive or irreversible action.

Document consequential decisions and their rationale.

4. Fundamental Architectural Requirements

TACR must maintain a clear separation between:

1. Generic chunk mathematics.
2. Integrity algorithms.
3. Byte-range storage abstractions.
4. Generic reconstruction functionality.
5. Wire protocol encoding and decoding.
6. Protocol-specific transfer lifecycle management.
7. Application-provided communication, scheduling, and security.

The generic chunking and reconstruction layers must not unnecessarily depend on a particular wire protocol revision.

In particular, do not embed the following into generic reconstruction functionality:

- V1 message types.
- V1 manifest representation.
- V1 manifest-size restrictions.
- V1 transmission scheduling rules.
- V1 request authorization rules.
- V1 transfer lifecycle states.
- Transport-specific message budgets.
- Arbitrary V1 file-size limits.
- Particular communication technologies.

Protocol-specific restrictions belong in the protocol layer.

Resource limits belong in appropriate implementation and application policy layers.

The generic reconstruction machinery must remain reusable by future protocol revisions.

5. Scope Boundaries

TACR must not inherently require or own:

- Network connections.
- Sockets.
- Peer discovery.
- Network addressing.
- Transport selection.
- Peer identity.
- Authentication.
- Encryption.
- Key management.
- Compression.
- Application-specific object interpretation.
- File synchronization.
- Conflict resolution between application records.
- Remote filesystem management.
- A particular operating system.
- A particular database.
- A particular threading model.
- A particular asynchronous runtime.
- Continuous communication availability.

The calling application is responsible for delivering outgoing messages and supplying incoming messages.

TACR must not assume that a transport is reliable, ordered, continuous, authenticated, encrypted, or trustworthy.

The application may compose TACR with external transport and security systems.

External integration requirements must not unnecessarily become dependencies of TACR itself.

6. Established Design Direction

The following establishes the intended V1 design direction. Exact normative behavior must be defined by the authoritative specification.

Reconstruction

- Arbitrary binary objects must be reconstructable byte for byte.
- Chunk sizes are arbitrary valid integer byte lengths.
- Do not restrict chunk sizes to powers of two without a demonstrated technical requirement.
- Logical chunk boundaries remain immutable within an individual transfer.
- Chunk identity is independent of the communication mechanism.
- Chunk offsets and lengths are derived using checked integer arithmetic.
- Reconstruction must support bounded memory consumption.
- Large objects must not inherently require large contiguous memory allocations.
- Byte-range storage abstractions should support memory, files, storage subsections, and other suitable storage mechanisms.

Capacity

- Distinguish chunk payload size from complete encoded message size.
- V1 capacity restrictions must be mathematically derived from actual wire representations.
- V1 Draft 2 requires the ordinary and recovery manifests to each fit within a single protocol message. The owner approved paged manifests and windowed requests for V1 on 2026-12-29 (decisions/0003). Draft 2 remains the active specification until the owner approves Draft 3.
- Payload transfer must not require the complete manifest to be downloaded or held in memory first.
- Do not impose arbitrary universal object-size limits where derived limits and configurable resource policies are sufficient.
- Implementations must enforce finite resource limits.
- Generic chunk mathematics must remain independent of V1 capacity restrictions.

Integrity

The established integrity algorithms are:

- CRC-32C for ordinary chunk verification.
- CRC-32C for ordinary encoded-message integrity.
- SHA-256 for authoritative whole-object verification.
- SHA-256 for exceptional chunk-level recovery.

Important control messages and manifests may require stronger integrity binding as established by the specification.

Do not introduce additional hash algorithms without a demonstrated requirement and owner approval.

Integrity verification is not authentication.

Transfer identifiers and unkeyed hashes do not establish peer identity or cryptographic authenticity.

Do not claim protection against intentional message manipulation that the protocol does not actually provide.

Transmission

V1 uses explicit receiver-driven transmission.

The sender offers a manifest and waits for the receiver to request data.

The receiver can request:

- A single chunk.
- An arbitrary subset of chunks.
- All missing chunks.

Bitmap-based requests are the established V1 mechanism.

The application controls pacing, scheduling, communication availability, and resource policies.

Receiver-driven transmission is a V1 wire protocol requirement, not a restriction on generic reconstruction functionality.

Do not introduce unnecessary receiver-side state merely to enforce behavior that can be guaranteed by the sender or safely handled through manifest validation.

Reliability

The protocol must address:

- Lost messages.
- Duplicate messages.
- Out-of-order messages.
- Delayed messages.
- Accidental message corruption.
- Missing manifests.
- Missing chunks.
- Selective retransmission.
- Interrupted communication.
- Process termination.
- Device restart.
- Transport changes during a logical transfer.
- Exceptional integrity recovery.
- Verified receiver completion.
- Lost completion notifications.
- Lost completion acknowledgments.
- Bounded resource consumption.
- Explicit failure and cleanup behavior.

Reliability does not imply guaranteed completion under permanent communication failure.

Necessary liveness assumptions must be explicitly documented.

Persistence

Persistent state must remain consistent with durably stored data.

Never record a chunk as durably validated before the corresponding data is durably stored.

Crash recovery must favor harmless redundant work over incorrectly recording completed work.

Completion and recovery state transitions require explicit durability semantics.

Storage ownership and cleanup responsibilities must be unambiguous.

Do not depend on undocumented filesystem, operating-system, or database behavior.

Timing

The application owns scheduling and timing policies.

TACR must not inherently require background threads, autonomous timers, or continuous execution.

The protocol engine should expose sufficient operations, events, and status information for the application to manage:

- Retries.
- Inactivity deadlines.
- Transfer expiration.
- Completion confirmation.
- Terminal record retention.
- Cleanup.

Invalid messages and duplicates must not indefinitely prevent expiration merely by generating activity without meaningful progress.

7. V1 Minimality

V1 should be limited in behavioral complexity rather than reliability.

Prefer fewer:

- Message types.
- Independent state variables.
- State transitions.
- Integrity algorithms.
- Configuration parameters.
- Persistence barriers.
- Redundant wire fields.
- Optional protocol behaviors.
- Dependencies.

Do not reserve speculative wire fields or implement speculative features solely because they might become useful later.

Future extensibility should primarily come from sound architectural separation.

The following capabilities are deferred unless the owner explicitly changes the V1 scope:

- Hierarchical transfers.
- Sub-chunk fragmentation.
- Adaptive logical chunk boundaries.
- Automatic bandwidth estimation.
- Automatic congestion control.
- Multiple-source reconstruction.
- Content deduplication.
- Forward error correction.
- Compression.
- Automatic algorithm negotiation.
- Automatic protocol-version negotiation.
- Integrated authentication or encryption.

An audit finding proposing a deferred capability is not automatically a valid V1 defect.

Determine whether the existing requirements can be satisfied without introducing it.

8. Specification Authority

The current authoritative normative specification is the source of truth for interoperability.

The following do not independently establish normative behavior:

- An existing implementation.
- Test-vector generators.
- Historical specifications.
- Design rationale.
- Audit reports.
- Agent assumptions.
- Coordination notes.
- Suggested future extensions.

Test fixtures must agree with the normative specification.

Implementations must not silently define new interoperability requirements through undocumented behavior.

If an ambiguity or contradiction is discovered:

1. Identify the affected normative requirements.
2. Document the issue.
3. Determine whether it requires owner direction.
4. Correct the specification through the authorized maintainer.
5. Update affected fixtures and tests.
6. Record the change and rationale.

Do not independently invent incompatible interpretations across language implementations.

Distinguish normative requirements from implementation guidance using consistent terminology such as MUST, SHOULD, and MAY.

9. Specification Lifecycle

Until explicitly frozen by the owner, the specification is a development draft.

Draft changes may modify the wire format when justified.

Once the specification is frozen, incompatible changes require an explicitly managed protocol revision.

A specification draft must not be considered implementation-ready merely because:

- Its documents appear internally consistent.
- Its supplied test vectors pass.
- A single agent reports no critical findings.
- A single implementation appears functional.

Implementation readiness requires an adequate independent review.

Specification freeze readiness additionally requires implementation evidence, interoperability testing, and reliability qualification.

Preserve historical drafts through Git history.

Record substantive specification changes in an appropriate changelog or decision record.

10. Audit and Finding Management

Independent audits are an important part of TACR development.

Treat audit reports as evidence, not automatically authoritative instructions.

A finding may be valid while its proposed correction is unnecessarily complex.

Evaluate findings independently.

For each substantive audit finding, record:

- Original finding identifier.
- Source audit.
- Affected requirements.
- Severity.
- Validation or reproduction status.
- Resolution decision.
- Correction rationale.
- Affected specification sections.
- Required regression tests.
- Current resolution status.

Possible dispositions include:

- Accepted and corrected.
- Accepted with an alternative correction.
- Duplicate of another finding.
- Rejected with technical justification.
- Deferred with owner authorization.
- Requires further investigation.
- Requires owner decision.

Do not silently discard findings.

When multiple audits identify related issues, consolidate the correction while preserving traceability to every original finding.

Independent audit evidence must remain intact.

11. Agent Roles and Coordination

Agent authority is determined by the current owner assignment.

Do not assume write authority solely because the filesystem permits modification.

Primary Maintainer

The primary maintainer is responsible for:

- Maintaining the canonical repository.
- Reconciling audit findings.
- Updating normative specifications.
- Maintaining architectural decision records.
- Regenerating authoritative fixtures.
- Coordinating development milestones.
- Integrating approved changes.
- Maintaining repository-wide consistency.

Unless explicitly reassigned, only the primary maintainer may modify the canonical specification.

Independent Reviewer

The independent reviewer is responsible for:

- Challenging proposed decisions.
- Independently verifying calculations and fixtures.
- Identifying defects and regressions.
- Producing reproducible counterexamples.
- Reviewing specific committed revisions.
- Assessing implementation and freeze readiness.

The independent reviewer must not modify the canonical specification unless explicitly authorized.

Implementation Agents

Implementation agents must:

- Work against an identified specification revision.
- Remain within their assigned implementation scope.
- Maintain language-native implementations where practical.
- Avoid undocumented wire behavior.
- Report specification defects rather than silently working around them.
- Preserve independence when an independent implementation is requested.

Coordination Directory

Use:

"~/.local/state/tacr/coordination/"

for temporary inter-agent coordination.

Maintain clearly identified:

- Current assignments.
- Active specification revision.
- Work status.
- Proposed decisions.
- Review requests.
- Review findings.
- Blocking issues.
- Owner decisions.

Every coordination message should identify its author and relevant Git revision where applicable.

Avoid simultaneous modification of the same coordination file. Prefer agent-specific files or clearly assigned document ownership.

Do not treat coordination documents as authoritative specifications.

Durable project decisions must eventually be recorded in the canonical repository.

Agents should communicate directly through the coordination directory rather than requiring the owner to manually relay routine messages.

Do not assume another agent has received or acted on a message merely because a coordination file was written.

12. Independent Implementation

TACR is intended to support independent implementations in multiple programming languages.

The protocol must not require a shared native library or cross-language bindings.

Prefer:

- Standard libraries.
- Small, established dependencies where necessary.
- Explicit binary encodings.
- Shared normative test vectors.
- Checked integer arithmetic.
- Clear storage contracts.
- Deterministic state transitions.
- Language-appropriate public APIs.

Different implementations may use different internal structures and storage mechanisms.

Interoperability depends on equivalent normative behavior, not identical source code.

When independent implementation is explicitly requested, do not inspect or imitate the other implementation before the designated independence milestone.

Independent implementations may share the normative specification, approved fixtures, and explicitly authorized conformance requirements.

13. Testing and Qualification

Correctness-critical behavior must have reproducible tests.

Prioritize:

- Mathematical invariants.
- Boundary conditions.
- Binary encoding and decoding.
- Golden interoperability vectors.
- Malformed input.
- Message loss.
- Duplication.
- Reordering.
- Delayed delivery.
- Corruption.
- Exceptional recovery.
- Integer overflow.
- Resource exhaustion.
- Persistence and restart.
- Completion and acknowledgment loss.
- Cleanup.
- Concurrent transfers.
- Cross-language interoperability.

Use deterministic fault injection wherever practical.

Use property-based testing where it provides meaningful coverage of generalized mathematics and state transitions.

Do not rely exclusively on randomly occurring corruption to exercise rare failure paths.

Use deliberate CRC-32C collision fixtures to exercise exceptional SHA-256 recovery.

Test-vector generators and verifiers must not be treated as independent validation merely because they are separate files.

Where practical, independently derive expected results using different implementations or mathematical methods.

Distinguish:

- Unit testing.
- Simulated protocol testing.
- Actual implementation testing.
- Process-restart testing.
- Physical storage durability testing.
- Cross-language interoperability testing.
- Device performance benchmarking.

Do not claim that one category establishes another.

Performance claims must identify the actual environment and workload.

Low-memory operation must be demonstrated through measurement or appropriately bounded implementation behavior.

14. Security and Defensive Processing

Although TACR does not provide authentication or encryption, incoming data must be treated as untrusted.

Implementations must validate input before performing unsafe or excessive operations.

Pay particular attention to:

- Integer overflow and underflow.
- Invalid lengths and indexes.
- Excessive allocation requests.
- Malformed manifests.
- Conflicting metadata.
- Transfer identifier collisions.
- Storage exhaustion.
- Unbounded outgoing work.
- Repeated expensive hashing requests.
- Duplicate-message floods.
- Excessive concurrent transfers.
- Invalid state transitions.

Do not trust a message merely because its CRC or SHA-256 digest is valid.

The application remains responsible for authentication, authorization, and protection against malicious peers.

Document the protocol's actual threat model and limitations accurately.

Do not introduce an implicit security model through assumptions about external transports.

15. Git and Change Management

Use Git to preserve reproducible development history.

Agents must:

- Inspect repository status before making changes.
- Respect existing work and uncommitted changes.
- Use the assigned branch or worktree.
- Avoid overwriting another agent's changes.
- Make focused local commits at meaningful milestones.
- Keep commit messages descriptive.
- Commit the exact source and specification associated with completed development milestones.
- Record validation performed before declaring a milestone complete.

Local commits within the assigned scope are authorized.

Publication workflow (standing owner authorization, 2026-12-29):

- Push ordinary development commits promptly to their corresponding branches on "github.com/killermelon1458/tacr". No separate owner audit is required first.
- Work directly on "main" while development is sequential. When independent worktree branches are used, publish those branches.
- Incomplete or broken development work may be published if its status is stated clearly. Publication is not a release, a validation claim or an approval.
- Before each push, fetch, confirm the destination, and review the outgoing diff. The repository is public. Never publish secrets, private data, unrelated changes or another agent's work.
- After each push, verify that the remote branch has the intended commit. Report failures and divergence; do not overwrite.
- Never force-push or rewrite published history.

Creating releases or tags, publishing packages, deploying, freezing the specification, changing remote configuration or repository visibility, and destructive history rewriting still require explicit owner authorization.

This authorization covers only the TACR repository. Do not infer push authorization for any other repository from the existence of a configured remote.

Do not modify another agent's branch or worktree without coordination and authorization.

Do not commit temporary coordination files, credentials, secrets, generated caches, or unrelated system artifacts.

Do not use destructive Git commands to resolve routine conflicts.

16. Context Preservation and Autonomous Execution

Maintain enough durable documentation that work can resume after:

- Context compaction.
- Model changes.
- Agent restarts.
- Usage-limit interruptions.
- Handoffs between agents.
- Unexpected process termination.

Record significant progress, decisions, completed validation, outstanding tasks, and blockers in the appropriate repository or coordination documents.

Before substantial work following a restart:

1. Read the applicable global agent instructions.
2. Read this file.
3. Read the current assignment.
4. Inspect the repository and relevant coordination status.
5. Review recent commits and work logs.
6. Resume from verified project state.

Do not rely exclusively on conversational memory.

Work autonomously through assigned milestones.

Do not stop unnecessarily for routine confirmation.

Do not represent incomplete work as completed.

If blocked by missing authorization or a consequential unresolved decision, document the blocker precisely and continue independent authorized work where practical.

17. Completion Reports

At the completion of a milestone, report:

- What was accomplished.
- Relevant Git commit identifiers.
- Specification revision, if applicable.
- Changed files or components.
- Validation performed.
- Test results.
- Remaining defects or limitations.
- Unverified assumptions.
- Decisions requiring owner approval.
- Recommended next steps.

Distinguish actual results from estimates and proposed future work.

Do not claim a specification is frozen, an implementation is production-ready, or an interoperability milestone is qualified without the necessary supporting evidence.

18. Final Engineering Principle

TACR should be the smallest practical, reliable, maintainable, language-independent solution to its actual problem.

Generalize foundational mathematics and reconstruction mechanisms where doing so is straightforward.

Restrict protocol-specific behavior where doing so reduces implementation and qualification complexity.

Do not confuse extensibility with implementing speculative features.

Do not confuse minimality with omitting necessary correctness guarantees.

The specification defines interoperability. Independent implementations and rigorous testing establish confidence in that specification.
