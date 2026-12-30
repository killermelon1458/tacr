# Simpler storage and restart

**Approved by the owner on 2026-12-30**, following a requirements and complexity audit of the V1 Draft 3 proposal at `77c426b`. It directs the revision
of that proposal. It does not adopt or activate Draft 3 and authorizes no specification change, implementation or migration.
[Draft 2](../spec/v1/README.md) stays active.

**Reason.** The earlier revisions avoided small losses with states and records that then needed protection themselves. All five blockers found in four
reviews came from two such parts: chunks in doubt after a crash, and publishing the finished file. The same outcomes are reached with less.

## The seven decisions

P, S and D are the proposal's [PROTOCOL](../docs/proposals/v1-draft-3/PROTOCOL.md), [STORAGE_AND_RESOURCES](../docs/proposals/v1-draft-3/STORAGE_AND_RESOURCES.md)
and [DESIGN](../docs/proposals/v1-draft-3/DESIGN.md).

| # | Decision | The owner's conditions | Text |
|---|---|---|---|
| 1 | After a crash or a failed write, receive again the chunks near missing ones, instead of rechecking and rewriting everything | A defensible contract for how far damage reaches; a file system's block size alone is not enough. A simple conservative fallback where there is none, with its cost. Save removals before later writes. The whole-file SHA-256 stays | P 6.4; S 5.2; D 3.7 |
| 2 | The application supplies the destination and does any renaming or moving. The engine never does | Durable completion and its repetition stay. The application can confirm before COMPLETE is sent. Limits of memory-only storage are stated | P 6.5; S 5 |
| 3 | One adjustable checkpoint interval; one lifecycle record; bounded-cost progress | Payload durable before its record. Unsaved and saved progress shown apart. No saved progress inside recovery. Unreadable lifecycle fails closed. Requirements, not a format | P 6.2–6.4; S 6 |
| 4 | Keep verified CRC-32C pages on disk until the download ends. Recovery pages in order | Bounded memory, integrity check, fetching damaged pages again. The application's selection and pacing stay its own. Count the index too | P 6.2, 6.3; S 3.2 |
| 5 | The sender calculates the recovery list when asked. No space is reserved for it | Stable source; no changed source may change the list. Bounded memory without excluding large files | P 6.1; S 3.2; D 3.5 |
| 6 | Each engine counts only its own transfers, and all of them before it accepts anything | Unreadable and leftover data stays charged. Purge does not weaken recognition of ended transfers | S 2, 6.3 |
| 7 | Nothing waits for ever, without promised numbers | Keep the regression test for the original case | P 6.1 |

## What this supersedes

| Earlier guarantee or direction | Now |
|---|---|
| Recheck uncertain chunks instead of clearing them (owner, 2026-12-29) | Clear, but only near gaps. All chunks if the adapter cannot bound damage |
| Reserve space for the recovery list before every offer (owner, 2026-12-29) | Nothing is reserved |
| "Engine-guaranteed" publication under a final name, and the hand-over protocol | The application's job. The engine offers *hold COMPLETE* |
| Every accepted chunk is durable before it is reported, as the default | Reported as unsaved until the next checkpoint. An interval of one octet gives the old behavior |
| The four policies of the [persistence proposal](../docs/design/CONFIGURABLE_PERSISTENCE.md) | One interval, and *hold COMPLETE* |
| Recovery resumes at the page where it stopped | It starts again at the first page |
| A damaged ordinary list at the sender can be rebuilt | The transfer fails |
| Shared budgets for several engines | Not offered |
| An item is served within 5·m pulls, or 5·T·m for T transfers | It is served eventually |

**Unchanged:** the wire format, inline and paged lists, request windows, transport independence, checking each chunk on arrival, the whole-file SHA-256, repair of
single chunks, bounded memory, resuming after ordinary interruptions, and [decision 0004](0004-bounded-recovery-fail-closed.md).

## Found while revising

- **A rule was added:** a lifecycle record that is read after a restart is committed again, or guaranteed durable by its store, before anything is sent on the strength
  of it. Otherwise COMPLETE could be sent and the record behind it lost in a power loss. `77c426b` did not cover this.
- **The audit's safety net has a hole.** It said that the whole-file SHA-256 catches damage beyond the declared reach. That fails in one case: a failed flush in
  a running system, while reads still return good copies from memory. So the reach must be tested for each platform.
- **The audit's figure for 1 KiB messages was too low:** stored pages with their index take 493 MB for 100 GiB, not 436 MB.
