# V1 Draft 3: paged checksum lists and windowed requests

**Scope: approved by the owner on 2026-12-29.** The owner brought manifest pagination and windowed requests into V1.
**Design: proposed, revised after an independent audit, awaiting re-review.** Not approved for implementation. V1 is not frozen, and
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
| Page storage | Pages are a cache, but a page is kept until it has yielded a validated chunk or a completed check | No durable page tracking, and no endless fetch-and-drop cycle |
| Sender pending work | One bit for every chunk and page, reserved before the offer | A valid request is never refused, so none can be starved |
| Restore | Chunks that cannot be rechecked are cleared, and progress is hidden until that is committed | Reported progress always describes good bytes |
| Completion | New PUBLISHING state; COMPLETE only after the required flushes, or after the application confirms it holds the object durably | A sender may delete its source on COMPLETE |
| Admission | Size estimate and storage reservation are separate; three shared budgets | The offer's numbers cannot show what an adapter will use |
| Progress journal | Records only add; clears and phase changes are checkpoints | A lost record can never bring back a damaged chunk |
| Recovery | Pages are checked against stored bytes one at a time, together with repair | Bounded memory |
| Repair check | SHA-256 alone | The CRC-32C list need not be available during recovery |
| Recovery root | Computed only when recovery is needed, as in decision 0001, by one bounded job per incarnation whose result is kept | Normal transfers do not compute it, and repeated requests cannot cause repeated work |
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

Each finding's correction is in [AUDIT_RESOLUTION.md](../docs/proposals/v1-draft-3/AUDIT_RESOLUTION.md).

## Effect on earlier decisions

If approved, this replaces decision 0001's "both lists must fit in single frames" and its repair check. Tag binding,
offer handles, the delayed recovery list and persistence ordering from 0001 stay in force. Its request accounting stays
too, extended with pending bits for pages.
