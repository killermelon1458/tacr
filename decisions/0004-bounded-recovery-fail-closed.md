# Bounded recovery, fail closed

**Approved by the owner on 2026-12-29** as a design direction for the V1 Draft 3 proposal and the planning of its implementation.
It does not adopt or activate Draft 3 and authorizes no implementation or migration. [Draft 2](../spec/v1/README.md) stays active.

## Direction

1. **Recover from expected interruptions:** network loss, process death, device restart, power loss and ordinary recoverable storage
   errors, within what the storage adapter declares. Keep resumable progress. Avoid sending data again where the lifecycle state is
   readable and stable bytes can be shown.
2. **For extreme failures outside those guarantees, pause safely or fail explicitly.** Do not build complex, speculative recovery for
   them. A new transfer may be needed.
3. **Never guess** a lifecycle decision, ownership or durability from insufficient evidence.
4. **Never** acknowledge COMPLETE while integrity or durability is uncertain, rewrite content that is exposed or belongs to the
   application, or touch files that belong to others.
5. **Failure is not permission to delete.** Keep bytes that may be recoverable, and their reservations, until they are safely
   reconciled or the application explicitly disposes of them.
6. **Four separate questions:** is the content right, who owns the file, what was decided, and is it durable? An answer to one is not an
   answer to another. A matching hash does not show ownership.
7. **Damaged progress may be rebuilt conservatively** if the lifecycle state is intact. A damaged lifecycle state fails closed unless it is
   established independently.
8. **Prefer removing** a destructive replay step or an optional recovery path to adding a mechanism for a rare failure.

Intended application workflows, above all ARQS Chat attachments, must stay practical. If a simplification would compromise one, document
it and ask the owner first.

**Unchanged:** the wire architecture, the recovery list computed only when needed, repair judged by SHA-256 alone, the final whole-object
SHA-256, bounded resource accounting, file-backed storage and the compatibility policy before the freeze. There is no arbitrary object-size
cap in the protocol.

## How Draft 3 applies it

| Direction | Proposed rule | Text |
|---|---|---|
| 1 | Uncertain chunks in RECEIVING and REPAIR are rechecked locally. An intact sealed object continues without being read | [PROTOCOL](../docs/proposals/v1-draft-3/PROTOCOL.md) 6.4 |
| 2, 3, 7 | An older checkpoint is never used. An unreadable lifecycle state closes the transfer until the application sets it aside | PROTOCOL 6.4; [STORAGE](../docs/proposals/v1-draft-3/STORAGE_AND_RESOURCES.md) 6.1 |
| 4 | A sealed object is never written again or reopened for repair | PROTOCOL 6.4 |
| 4, 6 | The engine changes only names and ranges it holds in exclusive use. A published name is never taken back | STORAGE 5.1–5.5 |
| 5 | Uncertain outcomes and failures delete nothing. The application disposes, or allows it in advance | PROTOCOL 6.5; STORAGE 2, 5.5 |
| 8 | Removed paths, with their practical effect | [DESIGN](../docs/proposals/v1-draft-3/DESIGN.md) 3.10 |

No intended ARQS Chat workflow is compromised by these rules, as far as its source shows
([PLAN](../docs/proposals/v1-draft-3/PLAN.md) 3.2). That was read, not tested.
