# Draft 3 proposal: limits, storage contracts and records

> **PROPOSED DRAFT 3. NOT APPROVED FOR IMPLEMENTATION.** Sections 1, 2, 5 and 6.1 to 6.3 would become normative; the rest is
> library design. Nothing here changes the wire format.

## 1. Three different limits

| Limit | Set by | Example |
|---|---|---|
| Representable | The wire format | 2^61 − 1 octets from about 2 KiB messages upward |
| Configured | The application, through library limits | "Accept up to 20 GiB, 4 transfers at once" |
| Validated | Test evidence, published per release | "100 GiB tested at 64 KiB messages on this host" |

Documentation MUST NOT present one as another. Reaching a configured limit is a local refusal, never a wire error.

## 2. Admission and budgets

A receiver handles an incoming MANIFEST in this order:

1. Check the **actual** frame length against the local frame limit. This applies to every message.
2. Validate the scalars, both list forms and the tag without copying a list (PROTOCOL.md section 5.6).
3. If the key is known, classify the offer by the table in PROTOCOL.md section 5.6 and stop. Neither the declared B nor
   new-offer quotas apply.
4. Refuse a new offer whose **declared** B exceeds the local frame limit.
5. Check the quota for pending offers, by count and by total octets. Keep the exact frame, or a stable reference to it.
6. Report the offer and its size estimate to the application, which decides.

Acceptance checks the declared B again. It uses the live offer handle. In one step it computes the reservation (section 3), checks it against
the per-transfer limits and what remains of the engine's budgets, reserves it and commits the transfer. Two acceptances at the same moment can never
both take the last of a budget. A sender does the same before OFFERED.

**One engine, one set of budgets.** An engine has limits for payload, metadata storage and memory, and for the number of active transfers, pending offers and
terminal records. It counts only its own transfers.

- **`open()` counts everything first.** It lists every key and reads every record the engine owns, active, terminal and unreadable, and charges what each
  occupies, even above a limit. Until it has finished, nothing is accepted, offered or allocated. If it is interrupted, it starts again.
- **Over a limit after a restart:** existing transfers keep what they have and stay charged. Nothing new is admitted until there is room. A transfer that needs
  more memory than there is stays paused.
- **Engine-owned storage** is records, saved progress and stored pages. It is charged until it is really gone. When a transfer ends, its progress and
  pages are deleted; that can be repeated safely, because the engine alone uses its storage. Files there that belong to no
  record are left over from an interrupted step and are deleted by `open()`. The room for a terminal record is part of the original
  reservation, so a transfer can end when the disk is full.
- **Payload** is charged while a transfer is active. The space itself belongs to the application.
- **Storage running out** pauses the transfer with its saved progress intact. A reservation is bookkeeping; it does not
  guarantee free disk space. Where the platform allows, the application should allocate the whole file before it accepts: a write that fails
  for lack of space is a failed write, and each attempt can cost the chunks next to the gaps.

**Several engines** do not know of each other. The application divides the space between them, gives each its own record store and
destinations, and keeps each transfer key at one engine: an offer delivered to the wrong engine looks new there. An engine MUST take exclusive use of its
store when it opens it and refuse a store that is in use, where the platform can show that.

## 3. Size estimate and reservation

These are separate because the first depends only on the offer, and the second on where the bytes will go.

### 3.1 Size estimate

A pure function of L, C and B. It allocates nothing and does no I/O:

```
estimate(length, chunk, budget) -> Estimate | INVALID_LAYOUT | UNSUPPORTED | TOO_LARGE

chunks                                              N
crc_form, crc_pages, crc_wire_bytes                 exact, including the MANIFEST
recovery_form, recovery_pages, recovery_wire_bytes  exact, if recovery happens
data_wire_bytes                                     L + 40 N
chunk_requests_min                                  a lower bound for dense windows; excludes page requests
```

INVALID_LAYOUT means no conforming peer can use the layout. UNSUPPORTED means this library cannot, for example because
a count does not fit a native type. TOO_LARGE means a result would exceed 2^63 − 1; results never wrap.

### 3.2 Reservation

`reservation(estimate, adapter, policy)` returns the budget amounts. They are conservative upper bounds, and a library may simply round up.

| Budget | Receiver | Sender |
|---|---|---|
| Payload | L, in memory for a memory store | 0 |
| Metadata storage | MANIFEST, RECOVERY_MANIFEST, saved progress and its successor, stored CRC-32C pages with their index, a terminal record | MANIFEST, the CRC-32C list and its tree |
| Memory | One input and one output frame, one page, one bit per chunk, the unsaved chunks' indexes | One input and one output frame, the page that DATA is checked against, one pending bit per chunk and page |
| Memory, only in recovery | The same, plus any pages requested early | The kept part of the tree, and one block of pages (below) |
| Both | What the library and the adapter use for their own objects and buffers, as measured (`native` in the tool) | The same |

Computed by `plan()` in [tools/check_layout.py](tools/check_layout.py); print with `--needs`:

| Object, B | Receiver memory | Receiver metadata | of which pages | Sender memory | Sender metadata | Sender memory in recovery | Source read again for one page |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 GiB, 1,024 | 139 KB | 5.08 MB | 4.67 MB | 151 KB | 4.86 MB | 104 KB | 1.64 MB |
| 1 GiB, 4,096 | 45.4 KB | 1.17 MB | 1.07 MB | 45.7 KB | 1.08 MB | 52.4 KB | 3.7 MB |
| 1 GiB, 65,536 | 199 KB | 78.2 KB | 65.7 KB | 199 KB | 65.8 KB | 132 KB | 134 MB |
| 1 GiB, 183,929 | 553 KB | 35.9 KB | 0 B | 553 KB | 46.8 KB | 368 KB | 1.06 GB |
| 1 GiB, 1,048,576 | 3.15 MB | 49.4 KB | 0 B | 3.15 MB | 8.31 KB | 1.08 MB | none, inline |
| 100 GiB, 1,024 | 13.6 MB | 534 MB | 493 MB | 16.5 MB | 527 MB | 1.14 MB | 10.1 MB |
| 100 GiB, 4,096 | 3.32 MB | 117 MB | 107 MB | 3.36 MB | 108 MB | 474 KB | 28 MB |
| 100 GiB, 65,536 | 402 KB | 7.18 MB | 6.56 MB | 402 KB | 6.56 MB | 182 KB | 133 MB |
| 100 GiB, 183,929 | 625 KB | 2.56 MB | 2.34 MB | 625 KB | 2.34 MB | 374 KB | 1.06 GB |
| 100 GiB, 1,048,576 | 3.16 MB | 448 KB | 0 B | 3.16 MB | 819 KB | 2.1 MB | 34.4 GB |

These are calculated from the format. They leave out native object overhead, which each library must measure and add. The receiver's bit per chunk
may be read from storage in parts where memory is tighter.

**Stored CRC-32C pages** need 4 octets per chunk plus 40 per page for an index and a digest. The proofs are not needed again. Keeping them too would nearly triple
the 1 KiB row, to 1.43 GB.

**Sender in recovery.** Nothing is reserved on disk. The sender keeps the tree above blocks of 2^h pages, and the digests of the block
that it is serving. It chooses h to fit its memory. h = 0 keeps the whole tree: for 100 GiB that is 52 KB at 64 KiB messages, 16 MB at 4 KiB and 1.4 GB at
1 KiB. The table uses the h that needs least, so no layout has to be refused for memory.

- The receiver asks for pages in order, so all of them together cost **one more read of the source** after the pass.
- A page asked for out of turn costs the last column. With large messages that is much: one page covers 32,764 chunks of 1 MiB. There the list itself
  is small (3.3 MB for 100 GiB), so a sender SHOULD keep the pages it has calculated in temporary storage if there is room. If there is not,
  recovery still works.
- A peer that keeps asking for pages out of order can make the sender read much. Work happens only when the application lets the
  job run, one page per pull at most. The application limits it as it limits any other work for that peer.

### 3.3 Choosing a chunk size

`max_chunk_size(budget)` returns B − 40, so applications never copy the formula.

`choose_chunk_size(length, budget, limits)` starts from the largest C allowed by B − 40, the application's memory limit
and its alignment, then runs the estimate and the reservation **on the final value**. If a limit refuses it, the function
says which one.

The largest C always gives the fewest chunks, but not always the smallest offer. At B = 65,536 and
L = 1,071,252,576, C = 65,496 gives a full 65,536-octet offer, while C = 65,495 crosses into the paged form with
a 144-octet offer. An application with a tight limit may try a smaller C. No general search is promised.

TACR never probes the device. Free space, memory budgets and destination policy come from the application.

## 4. Default limits: deferred to stage 2

No default is proposed for approval now. Stage 2 must bring measured values for each language and each kind of store, and address these points:

- A default per file and one per chunk count must agree. 1,048,576 chunks at 1 KiB messages is only 984 MiB.
- Python would rise from 16 MiB per object and Kotlin would fall from 8 GiB. Each change needs its own reason.
- A memory store needs a much lower default than a file store. Stage 2 has no file destination in Python yet.
- Draft 2's baseline (every valid layout up to B = 65,536 and L = 1 MiB) is kept. It includes 1 MiB in one-octet chunks.
- The checkpoint interval needs a default that is measured on real storage. Loss after a crash and flushes per second pull in opposite directions
  ([DESIGN.md section 3.7](DESIGN.md#37-chunks-in-doubt-after-a-crash)).
- A stage 2 receiver that downloads all pages first must say so in its documentation, and still work with an incremental peer.

## 5. Payload storage

### 5.1 Who owns what

The **application** supplies the destination: a file, a range inside one, or memory. It creates it, names it, and later moves, copies or deletes it.
The **engine** writes chunks at their final offsets inside that range, reads them back, and never touches anything outside it. It never creates, renames,
truncates or deletes the application's file. So there is no staging copy and nothing to publish.

The application guarantees, from acceptance until HELD, VERIFIED or another terminal state:

- nobody else writes to the range, and the same place is supplied again after a restart. An adapter that can tell a replaced, moved or shortened file MUST refuse
  it, and the transfer pauses with nothing written. One that cannot relies on this guarantee;
- partial content is visible to anyone who can open the file, and the application accepts that;
- to use "complete at once": the file's **name** is already durable when it accepts. Creating a file and flushing its contents does not show
  that on every platform.

### 5.2 What an adapter declares

| Capability | Meaning | If missing |
|---|---|---|
| Write and read at an offset | Within the range | Not usable |
| **Flush** | When it succeeds, every write to the range since the last successful flush is on stable storage, including writes by an earlier run, and including errors that the system noticed in the background | Not usable for anything but memory |
| **Survives a power loss** | The flush holds after a power loss, not only after a process death. The record store declares the same | COMPLETE must be held |
| **Reach R** | A write that failed, was interrupted, or was not covered by a successful flush changes no octet more than R octets away from the octets it was writing. A number of octets, or *no bound* | *No bound* |

**What R has to cover.** R is a promise about damage, in octets of the destination, under every kind of stop the adapter claims to survive.

- If storage changes in aligned units of U octets, R = U − 1 is enough for every file offset, chunk size, short last chunk and nonzero range offset. No alignment has to be known.
  U is the **largest** unit that any layer rewrites as a whole: memory page, file system block or cluster, encryption or compression block, RAID stripe, device sector, flash page.
- **A file system's block size alone proves nothing.** It says nothing about the layers below it.
- A generous value is cheap: it costs ⌈R / C⌉ chunks on each side of a gap. With chunks of 64 KiB and more, 65,535 costs one or two.
- Some storage has no such bound. Examples are a compressed or deduplicating file system, a payload inside a database file, a network file system that does not document
  it, a RAID without protection against interrupted stripes, and a drive that can lose older data when power fails. Then declare *no bound*.
- The declaration is tested and published per platform and storage type, with the failures that were tried (PLAN.md section 2.2). None exists yet.

**With no bound,** every restart or failed write while chunks are missing discards all saved chunks. Nothing false is reported, but on average half of the
file is sent again: 0.7 GB for a 1.47 GB file. If interruptions come faster than a whole transfer takes, it never finishes. Such an adapter suits short transfers. This is a
deliberate limit: rereading everything instead would need the ability to read past every cache, which no adapter has shown.

**If a declared R is wrong,** the whole-object SHA-256 usually finds the damage, and recovery repairs it. One case escapes: a failed flush in a running system damages a distant chunk
on the disk while reads still return the good copy from memory. Nothing in TACR can see that. This is why R is a tested promise and not a guess.

### 5.3 Memory destinations and other weak storage

A memory store can receive and verify, but "stored safely" can only come from the application. So its transfers must hold COMPLETE: the application copies the
object to durable storage, records that, and confirms. This changes today's behavior. Both libraries now send COMPLETE as soon as a memory transfer verifies, after which the
sender may delete its source.

### 5.4 Giving the file its final name (example, not part of TACR)

An application that wants the file elsewhere uses *hold COMPLETE*:

1. On HELD, move the file within the volume, or copy it. Choose a method that does not replace a file it does not know.
2. Flush the file if it was copied, and make the new name durable in the way the platform requires.
3. Record in its own database that it has the object, then confirm.

After a restart the transfer is reported as held again. The application looks where the file is and continues. The engine does not look at the file, so a rename
without a record cannot confuse it. An application that delivers to another volume can also supply a file there from the start.

### 5.5 Python's SQLite payload storage

`SQLiteStore` keeps payloads in BLOBs, caps objects at 64 MiB, needs 10–11 disk flushes per chunk, and requires a copy to
get a file out. The owner favors retiring this built-in path. It stays until all of these are done in stage 4:

- the file destination has passed its crash and durability qualification;
- a fresh check shows who still uses BLOB payloads;
- existing stores can be opened, and their finished objects exported and unfinished ones cancelled, with documented steps.

SQLite metadata and the backend-neutral adapter interface remain. An adapter may use a database for payloads if it chooses, and declares what section 5.2 asks.

## 6. Records

### 6.1 The lifecycle record

Small, and replaced as a whole. PROTOCOL.md section 6.4 says what it holds. Any store will do that guarantees:

1. **One current state.** A commit that was interrupted leaves the old state or the new one, and a reader can tell which. A database transaction does this. So does
   a file that is written, flushed and renamed over the old one, followed by a directory flush.
2. **A successful commit is durable.** An unclear one closes the transfer, which then reads the record again.
3. **No effect before certainty.** What was read after a restart or an unclear commit is committed once more before anything outside the engine depends on it, unless
   the store guarantees that it only returns durable states.
4. **No older state, ever.** If the current record is unreadable, the transfer stays closed.
5. **Keys can be listed** without reading the records. If they cannot, `open()` fails: the engine would not know what it must not accept again.

### 6.2 Saved progress

It holds V and nothing else. Phase and recovery list are in the lifecycle record.

1. **Adding** a chunk may be lost, repeated or reordered without harm. It only ever follows a successful payload flush.
2. **Removing** chunks replaces the whole set in one atomic step. After an unclear replacement no payload is written until a new one has succeeded.
3. **Damage is noticed** and only forgets chunks, never adds them.
4. **Bounded cost.** Over a transfer, an accepted chunk costs a constant amount of record keeping, whatever N is. A whole replacement (N / 8 octets) happens
   only before the first payload write after a restart or a failure, once for each recovery page with wrong chunks, and when the additions have grown as large as the set.

One layout that does this: a bitmap in blocks with checksums, followed by appended records "chunks a to b" with a checksum each, in a file that is replaced by renaming. A
database table updated in transactions is equivalent. The format is never exchanged between implementations.

**The checkpoint interval** is one number per transfer, in octets of payload. It replaces the four policies of the earlier
[persistence proposal](../../design/CONFIGURABLE_PERSISTENCE.md). TACR has no timer: an application that wants to save after a quiet moment asks
for a checkpoint.

### 6.3 Transfers whose lifecycle record is unreadable

They stay closed and charged, and their key stays known. The engine reports them. The application can retry the read, or **dispose** of the transfer. That is an explicit
call. It commits a terminal record with the outcome "state unknown", then deletes the engine's progress and pages for it. The application's file is not touched. The key is still
never accepted again. To receive the object after all, the sender starts a new transfer with a new ID.

**Purge** is Draft 2's rule and unchanged: it applies only to a terminal record, on the application's request after its retention time, and ends recognition of that key. An unreadable
or active transfer cannot be purged.

Draft 2 records are never reinterpreted. A new version refuses them with a clear reason and leaves them in place (PLAN.md section 3).
