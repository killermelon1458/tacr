# V1 Draft 3: paged checksum lists and windowed requests

**Scope: approved by the owner on 2026-12-29.** The owner brought manifest pagination and windowed requests into V1.
**Design: proposed, revised a fourth time on 2026-12-30 under [decision 0005](0005-simpler-storage-and-restart.md), awaiting a focused review.** Not approved for implementation. V1 is not frozen, and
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
| Page storage | Every verified page stays on disk until the download ends; one is in memory | Nothing competes for places, so nothing can get stuck |
| How much to request | The application decides. Selection controls what is requested; late DATA for a missing chunk is kept | DATA carries no request number |
| Sender pending work | One bit for every chunk and page, reserved before the offer. Service rotates | A valid request is never refused, so none can be starved |
| Restart | Chunks near missing ones are received again, within the reach that the adapter declares | The saved list already shows what an interrupted write can have hit |
| Final authority | Only the whole-object SHA-256 leads to success. The engine never touches the object afterwards | Matching CRC-32Cs do not prove content |
| Completion | COMPLETE needs durable storage and records, or is held until the application confirms | A sender may delete its source on COMPLETE |
| File ownership | The application supplies, names and moves the file | The engine then has nothing to publish, recognize or clean up |
| Admission | Size estimate and reservation are separate. One engine counts everything it owns before it accepts more | The offer's numbers cannot show what an adapter will use |
| Records | One lifecycle record that fails closed; saved chunks that can only be forgotten; one checkpoint interval | A lost, late or damaged record can never bring back a damaged chunk or undo a decision |
| Recovery | SHA-256 pages in order, each compared with stored bytes and repaired; starts again after a restart | Bounded memory and nothing more to save |
| Repair check | SHA-256 alone | The CRC-32C list need not be available during recovery |
| Recovery list | Calculated only when needed, as in decision 0001, and never stored. Each page is compared with the tree of one checked pass | Normal transfers do not compute it, and a changed source cannot produce a second list |
| Index width | u64 | u32 would cap objects at 4.2 TB with 1 KiB messages |
| Build mismatch | New SHA-256 prefix `TACR-V1-D3` + NUL | Draft 2 and Draft 3 builds reject each other's offers at once |

Alternatives and costs are in the proposal's [DESIGN.md](../docs/proposals/v1-draft-3/DESIGN.md).

## Earlier owner directions

The three sections below are history. Where [decision 0005](0005-simpler-storage-and-restart.md) differs, it applies: above all for rechecking uncertain chunks,
the space reservation for the recovery list, and publication.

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

## Owner direction after the third independent review (2026-12-29)

The owner approved [decision 0004](0004-bounded-recovery-fail-closed.md), bounded recovery and fail closed, and asked for a focused revision:
remove unsafe recovery paths instead of adding mechanisms, and keep recovery from ordinary interruptions. Where it differs from the
direction above, 0004 applies. In particular, returning from publication to repair was allowed "where it is simple and safe"; the
proposal no longer does it.

Each finding's correction is in [AUDIT_RESOLUTION.md](../docs/proposals/v1-draft-3/AUDIT_RESOLUTION.md).

## Effect on earlier decisions

If approved, this replaces decision 0001's "both lists must fit in single frames" and its repair check. Tag binding,
offer handles, the delayed recovery list and persistence ordering from 0001 stay in force. Its request accounting stays
too, extended with pending bits for pages.
