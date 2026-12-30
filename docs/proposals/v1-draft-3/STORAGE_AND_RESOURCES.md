# Draft 3 proposal: storage, limits, publication and progress records

> **PROPOSED DRAFT 3. NOT APPROVED FOR IMPLEMENTATION.** Sections 1, 2, 5 and 6 would become normative; the rest is
> library design. Nothing here changes the wire format.

## 1. Three different limits

| Limit | Set by | Example |
|---|---|---|
| Representable | The wire format | 2^61 − 1 octets from about 2 KiB messages upward |
| Configured | The application, through library limits | "Accept up to 20 GiB, 4 transfers at once" |
| Validated | Test evidence, published per release | "100 GiB tested at 64 KiB messages on this host" |

Documentation MUST NOT present one as another. Reaching a configured limit is a local refusal, never a wire error.

## 2. Admission

A receiver handles an incoming MANIFEST in this order:

1. Check the **actual** frame length against the local frame limit. This applies to every message.
2. Validate the scalars, both list forms and the tag without copying a list (PROTOCOL.md section 5.6).
3. If the key is known, classify the offer by the table in PROTOCOL.md section 5.6 and stop. Neither the declared B nor
   new-offer quotas apply.
4. Refuse a new offer whose **declared** B exceeds the local frame limit.
5. Check the quota for pending offers, by count and by total octets. Keep the exact frame, or a stable reference to it.
6. Report the offer and its size estimate to the application, which decides.

Acceptance checks the declared B again. It uses the live offer handle. In one step it computes the reservation (section 3), checks it against the
per-transfer limits **and** what remains of the shared budgets, reserves it and commits the transfer. Two acceptances at
the same moment can never both take the last of a budget. A sender does the same before OFFERED.

Three shared budgets cover all transfers in all contexts: **payload storage**, **metadata storage** and **memory**.
There are also limits on active transfers, pending offers and retained terminal records. This is all a library needs
to enforce. Everything else feeds into these numbers.

- **A failed acceptance** returns its reservation only when the rollback is known to be complete. If it is unclear
  whether the commit happened, or a staging file may be left over, the reservation stays until that is resolved.
- **A finished transfer** returns its reservation when cleanup is finished, not when the transfer ends. Cleanup itself
  must work when the disk is full, so the space for its record is part of the original reservation.
- **Storage running out later** pauses the transfer with its valid progress intact. The application frees space and
  resumes, or cancels. A reservation is bookkeeping; it does not guarantee free disk space.
### After a restart: count first, then admit

What a restored transfer already occupies is a fact, not a request. It is charged whether or not it fits.

1. **Inventory.** Before admitting or preparing anything new, read every record that uses the shared budgets, in bounded
   steps: active and terminal transfers, unresolved intents (section 5.4), hand-overs and unfinished cleanup, in **every**
   context that shares them. Charge what each one occupies or may occupy, **even above the limit**. If the adapter cannot
   say how much is allocated, charge the full reservation. A commit whose outcome is unclear is charged until it is resolved.
2. **Resume.** A restored transfer asks only for what it needs *in addition*: memory, and storage not yet allocated. If that
   does not fit, it is paused, not deleted, and what it occupies stays charged.
3. **Admit.** While a budget is over its limit, nothing new that needs it is admitted.

A context that is opened later is inventoried and charged before it is used. Until then, a library that knows of it keeps
admission closed.

**Cleanup that can never finish**, for example on a volume that no longer exists, stays charged until the application
explicitly writes it off. The library refuses this while the storage can be reached. The write-off is recorded, and the engine
never touches that name again: anything left there belongs to the application.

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

The estimate says nothing about disk or memory. The same 1 GiB offer needs 1 GiB in a private file on the destination
disk, 2 GiB if it is staged and then copied, or 1 GiB of RAM in a memory store.

### 3.2 Reservation

`reservation(estimate, adapter, policy)` returns the three budget amounts. Adapters declare what they use. The amounts
are conservative upper bounds, and a library may simply round up.

| Budget | Receiver | Sender |
|---|---|---|
| Payload storage | L, times 2 if the adapter stages and copies. Space in a file the application supplied is reported separately, not counted twice | 0, or L if the source is copied first |
| Metadata storage | MANIFEST, RECOVERY_MANIFEST, two copies of the V, U and K segments, the journal at its largest, retained pages if any, and the publishing and cleanup records | MANIFEST, both lists and both trees, the recovery commitment, and the pending set if it is kept in storage |
| Memory | One input, one output and one recovery frame, each held page, the segments in use and the bounded set of outstanding requests. Add L for a memory store | One input and one output frame, the page that DATA is checked against, and the pending set. If the set is kept in storage, only the segments loaded, but then the whole set is charged to metadata storage |
| Both | What the library and the adapter use for their own objects and buffers, as measured (`native` in the tool) | The same |

For one 100 GiB transfer, as computed by `plan()` in [tools/check_layout.py](tools/check_layout.py):

| B | Receiver memory | Receiver metadata | Sender memory | Sender metadata | of which recovery list and tree |
|---:|---:|---:|---:|---:|---:|
| 1,024 | 28.7 KB | 60.1 MB | 16.5 MB | 5.42 GB | 4.89 GB |
| 65,536 | 287 KB | 910 KB | 402 KB | 59.1 MB | 52.5 MB |
| 183,929 | 760 KB | 369 KB | 625 KB | 21.0 MB | 18.7 MB |

These are calculated from the format with one held page, 4 KiB segments and pending bits in memory. They leave out native
object overhead, which each library must measure and add. The 1 KiB row shows why very small messages are a poor choice for very large files.

What is charged is the actual representation. A window of 8.4 million adjacent chunks fits one 1 MiB frame as a bitmap,
while a set of 8.4 million separate integers would use far more. Pending work must therefore be stored as bitmaps.

### 3.3 Choosing a chunk size

`max_chunk_size(budget)` returns B − 40, so applications never copy the formula.

`choose_chunk_size(length, budget, limits)` starts from the largest C allowed by B − 40, the application's memory limit
and its alignment, then runs the estimate and the reservation **on the final value**. If a limit refuses it, the function
says which one.

The largest C always gives the fewest chunks, but not always the least retained metadata. At B = 65,536 and
L = 1,071,252,576, C = 65,496 keeps a full 65,536-octet offer, while C = 65,495 crosses into the paged form and keeps
144 octets plus droppable pages. An application with a tight metadata limit may try a smaller C. No general search is
promised.

TACR never probes the device. Free space, memory budgets and destination policy come from the application.

## 4. Default limits: deferred to stage 2

No default is proposed for approval now. The earlier shared 1 GiB default is withdrawn. Stage 2 must bring measured
values for each language and each kind of store, and address these points:

- A default per file and one per chunk count must agree. 1,048,576 chunks at 1 KiB messages is only 984 MiB.
- Python would rise from 16 MiB per object and Kotlin would fall from 8 GiB. Each change needs its own reason.
- A memory store needs a much lower default than a file store. Stage 2 has no file destination in Python yet.
- Draft 2's baseline (every valid layout up to B = 65,536 and L = 1 MiB) is kept. Under Draft 3 it includes 1 MiB in
  one-octet chunks, whose recovery list alone is 32 MiB. A library must either hold that list on disk or declare itself
  constrained, as Draft 2 already allows.
- A stage 2 receiver that downloads all pages first must limit or spool them, say so in its documentation, and still
  work with an incremental peer.

## 5. Publishing the result

### 5.1 What an adapter declares

| Capability | If missing |
|---|---|
| Write at an offset, and read back | Needs private staging, then a copy. The adapter declares the doubled space |
| **Durable data:** a flush after which bytes survive | No engine-guaranteed result |
| **Durable names:** a flush after which a created, renamed or removed name keeps its state | Same |
| **Publish without replacing:** one atomic step that fails if the final name exists | Same. There is no "check, then rename" and no option to replace |
| **Failures covered:** process death only, or power loss too. The state store declares this as well | Same, unless both cover power loss |
| **Ownership:** a *private namespace* that nothing but the engine writes to, or a *strong identity* | No engine-created staging |
| **Damage evidence** that survives the process and is kept until a restore commits. A failure model in which a write cannot affect other bytes needs no stored evidence | Allowed. Every validated chunk is in doubt after an unclean stop |
| **Stable reads:** can read what is really on durable storage | Allowed. Checked bytes are written again and flushed |
| **Safe repeat:** after a failed flush, a later successful one covers the earlier changes or fails too | Allowed, and the normal case. Section 5.3 applies |

- A **strong identity** survives restarts and remounts and is never given to another file while a record refers to it. A
  device and inode number is *weak*: it can be reused as soon as the file is deleted.
- A **weak identity** is enough to continue only after the whole-object SHA-256 has been computed again. It is never enough to
  delete or write a file. Comparing two names that both exist at this moment is reliable even so.
- An unusual or random name is not proof of ownership. It only makes accidents unlikely.

TACR never claims more than the adapter declares. Whether a real disk honours a flush is outside TACR and needs separate
evidence for each platform. Calling the functions successfully proves nothing: on a memory file system they all succeed.

### 5.2 Who guarantees the result

The application chooses one at acceptance:

| Policy | VERIFIED and COMPLETE follow | Refused at acceptance if |
|---|---|---|
| **Engine-guaranteed** | All steps in section 5.4, against power loss | The adapter lacks durable data, durable names, publish without replacing, power-loss coverage or ownership |
| **Application hand-over** | The application takes the verified object and confirms that it holds it durably (section 5.6) | Never; this works with any adapter, including memory |

There is no fallback from the first to the second. A memory store can use only the second. That changes today's behavior:
both libraries now send COMPLETE as soon as a memory transfer verifies, after which the sender may delete its source.

### 5.3 When a flush fails

A system may report a failed flush once, drop the changes, keep showing them to readers, and succeed on the next flush. So:

- A failed flush makes **everything it covered** uncertain. A later success proves nothing about it.
- **Repeat the operation, then the flush.** Write the bytes again; make the name change again. If that is not possible, stop
  and pause. Repeating only the flush is allowed only if the adapter declares *safe repeat*.
- A flush whose success is not in the durable record counts as failed. After a restart nobody knows how it ended.
- **Record the intent first.** Before creating, removing or changing a name, commit which name and what for. Otherwise a stop
  in the middle leaves something that no record explains.
- Never delete a file that may be the last good copy on the strength of a name whose flush failed.

| Operation | How it is repeated |
|---|---|
| Payload write | Read, check, write the same bytes, flush. A chunk that was not in V is simply requested again |
| New staging file | Create another one under a new recorded name |
| Final name | Record that a repeat is starting. Take the name back (remove the second link, or rename to the recorded private name), publish again, flush. Nobody was told about the name yet |
| Removal in a private namespace | Create the name again, remove it, flush |
| Removal elsewhere | Do not repeat. Report the name as possibly left over |
| State store commit | Section 6.1 |

### 5.4 Engine-guaranteed steps

At acceptance:

1. Commit an **intent**: a new private staging name and its reservation.
2. Create the file exclusively. If the name exists, leave that file alone and start again with another name. Flush the
   directory.
3. Commit the accepted transfer with the file's identity. The intent is now resolved.

After the last chunk:

4. Flush the data and length, then run the whole-object SHA-256. Close the file to engine writes.
5. *Only an adapter that stages elsewhere and copies:* record a second private name on the destination volume as in steps 1–2,
   copy, flush, and run the whole-object SHA-256 on **the flushed copy**. The copy is the file used from here on. The first
   file is kept until VERIFIED.
6. Commit PUBLISHING with every name, the file identity and the length. This commit is always made.
7. Publish under the final name in one atomic step that cannot replace another file.
8. Flush every directory changed since the last successful flush.
9. Confirm that the final name refers to the recorded file with the recorded length.
10. Commit VERIFIED. Only now may the result be reported and COMPLETE sent.
11. Remove what is left of the staging files, after committing the removal. If the final name no longer refers to the
    file, keep the staging file and report it: it may be the last copy, and the application decides.

An adapter that writes **in place**, into a file or range that the application supplied, does steps 4, 6, 9 and 10 only. The
application guarantees that the name itself is already durable. Partial content is visible, a cancellation leaves it as it is,
and the engine never deletes it.

**A stop between steps 1 and 3** leaves an intent and perhaps a file. In a private namespace the engine deletes that name.
Elsewhere it cannot know whose file it is, even with a strong identity, because none was recorded: it leaves the file, reports
it and keeps its space charged until the application decides.

### 5.5 Continuing PUBLISHING after an interruption

First resolve doubt about the content (PROTOCOL.md section 6.4). Then look at both names. A name is *ours* if it refers to the
recorded file by the rules in section 5.1.

| Staging name | Final name | Action |
|---|---|---|
| Ours | Absent | Continue from step 7 |
| Ours, absent or someone else's | Ours | No successful flush is recorded, so repeat the publication (section 5.3), then step 8. Leave someone else's file alone and use a new recorded name instead |
| Ours | Someone else's | Pause with a name conflict. The application cancels, or supplies another name, which is **committed before it is used** |
| Absent or someone else's | Absent or someone else's | Fail with a storage error. Never adopt or delete the other file |
| Either cannot be read | | Pause and change nothing |

PROTOCOL.md section 6.5 covers cancellation, including storage that cannot be read. If a final name was ever taken back for a
repeat, its absence does not prove that it is gone, so a cancellation then reports "output may exist".

### 5.6 Application hand-over

The engine commits a **hand-over reference** with PUBLISHING. It names this incarnation of the transfer and never matches
another one. Then:

1. The engine offers the verified object with its reference. The offer may be repeated, also after a restart.
2. The application takes the object, by copying it or by renaming the engine's file. It makes its copy durable and
   records the reference durably with it.
3. The application confirms with the reference. The engine commits VERIFIED, then sends COMPLETE.

- **After a restart the engine asks first:** "do you hold this reference?" Yes counts as the confirmation. No means that it
  is offered again. Without an answer it waits. Only after a No may it examine its own copy; if that is missing or damaged, the
  transfer fails, because an object that was once offered is not reopened for repair.
- **Confirming twice** is harmless.
- **After ABANDONED or FAILED** a confirmation returns "too late, the sender was not told". The application may keep its copy.
  The sender still has its source.
- **An unknown reference** returns "unknown".
- **Cancelling** a transfer that was offered ends the offer. The engine then deletes only its own copy.

| Engine state store | What can be promised |
|---|---|
| Durable | The reference, VERIFIED, M and B survive a restart, so a lost COMPLETE is repeated and an unconfirmed offer is made again |
| Volatile | COMPLETE is still sent only after a confirmation, so it is always true. But a restart forgets the transfer: a lost COMPLETE is **not** repeated, and the sender's next offer looks new. The application must recognize the object itself. The library reports this mode as not resumable |

Hand-over finishes only if the application eventually confirms or abandons.

### 5.7 Standard adapters

| Adapter | Behavior |
|---|---|
| File source | Opens read-only and records identity, size and modification time; a change is SOURCE_CHANGED. Python already does this. Kotlin checks length and content only and should record more where the platform allows |
| Staged file destination | Private file on the same file system as the destination, published as in section 5.4 |
| In-place destination | A caller-supplied file or range. Partial content is visible, so the application must accept that explicitly |
| Caller-supplied adapter | Anything meeting the interface, for example an Android document provider with a seekable descriptor. Usually needs application hand-over |

**Publishing without replacing must be qualified on each platform** before the staged destination becomes a default there.
Python 3.12 has no such rename, and Java's `ATOMIC_MOVE` replaced an existing file in a test on Linux. A hard link followed by
removing the staging name works where links are allowed. Android was not tested.

Where possible the payload is written once, at its final offsets, in the file that becomes the output. Engine code sees
only the byte-range interfaces. An adapter may use a database for payloads if it chooses; the engine does not
depend on files.

### 5.8 Python's SQLite payload storage

`SQLiteStore` keeps payloads in BLOBs, caps objects at 64 MiB, needs 10–11 disk flushes per chunk, and requires a copy to
get a file out. The owner favors retiring this built-in path. It stays until all of these are done in stage 4:

- the file destination has passed its crash and durability qualification;
- a fresh check shows who still uses BLOB payloads;
- existing stores can be opened, and their finished objects exported and unfinished ones cancelled, with documented
  steps.

SQLite metadata and the backend-neutral adapter interface remain.

## 6. Progress records

Both libraries now redo work proportional to N for each chunk. The replacement must keep Draft 2's rule that durable
bytes come before the bit that claims them.

### 6.1 What any implementation must guarantee

1. **Whole checkpoints.** V, U, K, the phase and the recovery identity change together or not at all. At every moment at least
   one complete acknowledged checkpoint is durable. Its parts are durable before the header that names them, and the
   previous one is reclaimed only after the new header is durable.
2. **Losing a record only forgets work.** Between checkpoints, records may only add: "chunk validated" (into V, out of U) and
   "page checked". Taking a chunk out of V, or changing the phase, always writes a checkpoint. If a clear were a record and
   that record were lost, a damaged chunk would count as valid again.
3. **An unclear commit is settled first.** If a commit or append fails, or its outcome is unknown, the engine closes the
   transfer. Before it touches the destination again it writes a new checkpoint from what it knows to be good, without the
   unclear change. Otherwise the record may turn up later and vouch for bytes that were overwritten since.
4. **Never go back silently.** If the newest acknowledged checkpoint cannot be read, or that cannot be excluded, an older one
   is not used as it stands: it may contain bits that were cleared since. Either refuse with a storage error, or restore from
   it with V and K empty, **every chunk in U**, and phase REPAIR if it holds a recovery list, otherwise RECEIVING. The second is
   allowed only if the publishing record shows that no publication or hand-over was started. Nothing is deleted.
5. **Damage is reported.** A record that is found damaged is reported, even though rule 2 makes it harmless.
6. **Bounded cost.** One accepted chunk costs a constant amount of record keeping. No step rewrites or scans a whole bitmap,
   or a whole index of segments. All parts, resident or not, are charged (section 3.2).

The format is free: it is never exchanged between implementations.

### 6.2 One way to do it (not required)

| Part | Contents | Written |
|---|---|---|
| Immutable record | Manifest, destination binding, format version, transfer incarnation | Once |
| Publishing record | Intents, names, file identity, hand-over reference | Before each step that needs it (section 5) |
| Checkpoint | Generation number, phase, recovery tag and root or list, and fixed segments of V, U and K, each with a checksum | New segments, flush, header, flush. Then the old generation may go |
| Journal | "Chunk validated" and "page checked" records with incarnation, generation and checksum | Appended |

- **Replay:** start from the checkpoint and apply the intact records of the same incarnation and generation. Their order does
  not matter. Sequence numbers are useful for noticing a missing record; safety does not depend on them.
- **Page checks:** a check that clears bits commits the clears and the new K together as a checkpoint. A check that
  clears nothing appends one K record.
- **Uncertain chunks** that fail their recheck need no record. If that is forgotten, they are checked again.
- **Folding:** when the journal reaches a fixed size, write a new checkpoint of only the segments that changed, then start
  a new journal. Records of an older generation are ignored, so a crash between the two steps is harmless.
- **A torn new header** looks like a damaged acknowledged one. Treating both by rule 4 is safe and costs a local recheck. A
  store that can tell them apart may use the older checkpoint normally.
- **Databases:** one transaction that updates the affected rows is an equivalent implementation.
- **Old stores:** Draft 2 records are never reinterpreted. A new version refuses them with a clear reason and leaves them in
  place (PLAN.md section 3).

### 6.3 Flush policy

**Strict** mode, with every accepted chunk durable before it is reported, stays the default. The batched and volatile
policies remain in the separate [persistence proposal](../../design/CONFIGURABLE_PERSISTENCE.md), which is not approved.
If batching is approved later, these conditions apply under Draft 3:

- Chunks awaiting a flush are never requested, overwritten or reported as durable.
- The flush before every request is no longer needed, because those chunks are excluded from requests. That proposal now
  says so in its section 17.
- A flush still happens at a fixed limit, and before verification, a phase change, or dropping a page.
- A partly filled last batch is flushed when no more chunks are expected, so it cannot hold a page or a transfer open.
