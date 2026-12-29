# V1 Draft 3: paged checksum lists and windowed requests

**Scope: approved by the owner on 2026-12-29.** The owner brought manifest pagination and windowed requests into V1.
**Design: proposed, awaiting owner review.** Not approved for implementation. V1 is not frozen, and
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
| Page storage | Pages are a cache that can be dropped and requested again | No durable page tracking |
| Recovery | Pages are checked against stored bytes one at a time, together with repair | Bounded memory |
| Repair check | SHA-256 alone | The CRC-32C list need not be available during recovery |
| Recovery root | Computed only when recovery is needed, as in decision 0001 | Normal transfers pay nothing for it |
| Index width | u64 | u32 would cap objects at 4.2 TB with 1 KiB messages |
| Build mismatch | New SHA-256 prefix `TACR-V1-D3` + NUL | Draft 2 and Draft 3 builds reject each other's offers at once |

Alternatives and costs are in the proposal's [DESIGN.md](../docs/proposals/v1-draft-3/DESIGN.md).

## Effect on earlier decisions

If approved, this replaces decision 0001's "both lists must fit in single frames" and its repair check. Tag binding,
offer handles, request accounting, the delayed recovery list and persistence ordering from 0001 stay in force.
