# V1 Draft 3: paged checksum lists and windowed requests

**Scope: approved by the owner on 2026-12-29.** The owner brought manifest pagination and windowed requests into V1.
**Design: proposed, revised twice after independent and adversarial reviews, awaiting re-review.** Not approved for implementation. V1 is not frozen, and
[Draft 2](../spec/v1/README.md) remains the active specification.

Proposal: [docs/proposals/v1-draft-3](../docs/proposals/v1-draft-3/README.md).

## Owner requirements recorded here

- V1 keeps version octet 1. Draft 3 may break Draft 2 and alpha.2 compatibility. No handshake, negotiation, legacy
  decoder or second implementation is kept for compatibility. Revisit negotiation after V1 freezes.
- Both checksum lists use one shared paging mechanism, and small transfers avoid an extra round trip.
- Payload transfer must not wait for the whole manifest or need it in memory.
- No avoidable object-size cap in the protocol. Representable, configured and validated limits are stated separately.
- Applications own storage, budgets and acceptance. TACR estimates and enforces the limits they set.
- File-backed payloads are first class. Persistence and storage work are separate later milestones.

## Proposed decisions

| Topic | Proposal | Main reason |
|---|---|---|
| Tying pages to the offer | Merkle root in the manifest; each page carries its proof (RFC 9162 tree shape, SHA-256) | A page can be checked alone, in any order, with a constant-size offer |
| List form | Inline when it fits, otherwise paged, decided by N and B alone | No extra round trip for small transfers, and one valid encoding |
| Requests | One REQUEST message: target, u64 start, bitmap | Removes the last message that grows with the object |
| Page storage | Pages are a cache. A page keeps its place while it has selected work or owes an answer; by default an asked page answers once before it goes | No durable page tracking, no endless fetch-and-drop cycle, and no deadlock when the application jumps elsewhere |
| Outstanding requests | Limited by configuration | One request can cover 34 GB |
| Sender pending work | One bit for every chunk and page, reserved before the offer | A valid request is never refused, so none can be starved |
| Restore | Chunks in doubt move to a separate "uncertain" set and are rechecked locally when their page is there | Reported progress always describes good bytes, and only bad bytes are sent again |
| Final authority | Once an object is in doubt, only a matching whole-object SHA-256 over stable bytes lets publication continue. A private object may return to repair | Matching CRC-32Cs do not prove content |
| Completion | New PUBLISHING state; COMPLETE only after flushes that survive a power loss, or after the application confirms it holds the object durably under a recorded reference | A sender may delete its source on COMPLETE |
| Failed flush | Repeat the operation, not only the flush. Record every intent before changing a name | A later flush can succeed without writing the lost change |
| File ownership | A private namespace or a strong identity, declared by the adapter. Never replace or delete a file whose owner is unclear | Names and reused file numbers prove nothing |
| Admission | Size estimate and storage reservation are separate; three shared budgets. After a restart, occupied storage is counted before anything is admitted | The offer's numbers cannot show what an adapter will use |
| Progress records | Required guarantees, not a format: records only add, clears are checkpoints, unclear commits are settled first, no silent return to an older checkpoint | A lost, late or damaged record can never bring back a damaged chunk |
| Recovery | Pages are checked against stored bytes one at a time, together with repair | Bounded memory |
| Repair check | SHA-256 alone | The CRC-32C list need not be available during recovery |
| Recovery root | Computed only when recovery is needed, as in decision 0001, by one bounded job per incarnation. Its tag and root are committed, and every page is checked against them before it is sent | Normal transfers do not compute it, repeated requests cannot cause repeated work, and a damaged stored list cannot produce a second root |
| Index width | u64 | u32 would cap objects at 4.2 TB with 1 KiB messages |
| Build mismatch | New SHA-256 prefix `TACR-V1-D3` + NUL | Draft 2 and Draft 3 builds reject each other's offers at once |

Alternatives and costs are in the proposal's [DESIGN.md](../docs/proposals/v1-draft-3/DESIGN.md).

## Owner direction after the audit (2026-12-29)

The owner accepted the findings of the independent Codex audit of `4607a47`, with these directions:

- Use the simplest sound bounded mechanism for request admission.
- Match durability claims to what each storage adapter can do.
- Keep resource accounting practical.
- Keep the recovery list computed only when needed, and let SHA-256 alone decide in repair. Leave the optional subtree
  shortcut out of the first qualification.
- Decide shared default limits in stage 2. Favor retiring SQLite payload storage in stage 4, once its replacement is
  qualified and old stores can be exported.
- Fix the Kotlin `poll()` event defect separately.

## Owner direction after the re-review and the adversarial review (2026-12-29)

- Correct every finding of both reviews in one revision. Keep the wire format and the approved architecture.
- The whole-object SHA-256 is authoritative. Returning to repair before publication is allowed where it is simple and safe.
- Recheck uncertain stored chunks instead of clearing them.
- Keep the space reservation for the recovery list and its computation on demand.
- Require behavior from storage and progress records, not a particular format.
- Do not silently override the application's selection; make any exception explicit in the interface.

Each finding's correction is in [AUDIT_RESOLUTION.md](../docs/proposals/v1-draft-3/AUDIT_RESOLUTION.md).

## Effect on earlier decisions

If approved, this replaces decision 0001's "both lists must fit in single frames" and its repair check. Tag binding,
offer handles, the delayed recovery list and persistence ordering from 0001 stay in force. Its request accounting stays
too, extended with pending bits for pages.
