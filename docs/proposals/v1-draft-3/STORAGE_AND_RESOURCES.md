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

### After a restart: count first, then reserve

What a restored transfer already occupies is a fact, not a request. It is charged whether or not it fits.

1. **Inventory.** Before reserving anything, read every record that uses the shared budgets, in bounded
   steps: active and terminal transfers, unresolved intents (section 5.4), hand-overs, unfinished cleanup and kept copies, in
   **every** context that shares them. Charge what each one occupies or may occupy, **even above the limit**. If the adapter cannot
   say how much is allocated, charge the full reservation. A commit whose outcome is unclear is charged until it is resolved.
2. **Until the inventory is complete, no budget grows.** This covers new transfers, further needs of existing ones, and memory
   as well as storage. Observing a transfer and any step that costs nothing are allowed.
3. **Resume.** A restored transfer asks only for what it needs *in addition*: memory, and storage not yet allocated. If that
   does not fit, it is paused, not deleted, and what it occupies stays charged.
4. **Admit.** While a budget is over its limit, nothing new that needs it is admitted.

Contexts that share a budget register with it before the first reservation. A context that is opened later closes the budget again
until it has been inventoried. A record that cannot be read is charged with the reservation in its immutable part
(section 6.1). If that part is unreadable too, the inventory stays incomplete until the application sets the record aside.

**Leftovers the engine cannot or may not remove** stay charged: cleanup on a volume that is gone, copies kept after a failure, and
files whose ownership is unclear. Only an explicit call by the application ends that. It takes over whatever is left; the call is
recorded, and the engine never touches those names again.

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
| Payload storage | L, times 2 if the adapter stages and copies (kept until both are removed). Space in a file the application supplied is reported separately, not counted twice | 0, or L if the source is copied first |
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
| **Exclusive use:** a contract for the transfer's whole lifetime, below | No engine-created files, and no in-place output |
| **Durable data:** a flush after which bytes survive | No engine-guaranteed result |
| **Repeatable name flush:** a successful flush of a directory makes every name change that is visible in it durable, also after an earlier flush failed or its outcome is unknown | Same |
| **Publish without replacing:** one atomic step that fails if the final name exists | Same. There is no "check, then rename" and no option to replace |
| **Recognizing the published file:** the private name stays until VERIFIED, so both names can be compared; or a *strong identity* | Same |
| **Failures covered:** process death only, or power loss too. The state store declares this as well | Same, unless both cover power loss |
| **No damage without a write:** a stop while no payload write or flush is outstanding changes no stored byte. How far an interrupted write reaches may be unknown | Same, unless the adapter has stable reads |
| **Damage evidence:** a durable record of what interrupted or failed writes may have changed, kept until a restore commits | Allowed. Every validated chunk is in doubt after an unclean stop in RECEIVING or REPAIR |
| **Stable reads:** can read what is really on durable storage | Allowed. Checked bytes are written again and flushed |

- **Exclusive use** means that until the transfer ends, only the engine creates, writes, renames or removes the names or the
  range concerned, and that the name keeps referring to the same file. A private directory that no other program or second engine
  uses can offer this. So can an application for a file it supplies. A public download folder cannot.
- **Actions follow the contract, not evidence.** The engine renames, removes or writes only what it holds in exclusive use, or
  through one conditional operation that checks and acts in a single step. A check followed by an action can hit a file that
  arrived in between, however strong the identity is.
- **Equal bytes never show ownership.** Neither does an unusual name.
- A **strong identity** survives restarts and remounts and is never given to another file while a record refers to it. A
  device and inode number is *weak*: it can be reused as soon as the file is deleted. Comparing two names, or a name with an open
  file, is reliable even so.
- **Damage evidence covers all affected ranges:** everything the failed flush covered, and every neighbouring chunk that shares a
  storage unit with it. An adapter that cannot name such a unit has no evidence. With 196,021-octet chunks and 4 KiB units, one write touches both neighbours.

TACR never claims more than the adapter declares. Whether a real disk honours a flush, and whether a real directory flush is
repeatable, is outside TACR and needs separate evidence for each platform. Calling the functions successfully proves nothing: on a
memory file system they all succeed.

### 5.2 Who guarantees the result

The application chooses one at acceptance:

| Policy | VERIFIED and COMPLETE follow | Refused at acceptance if |
|---|---|---|
| **Engine-guaranteed** | All steps in section 5.4, against power loss | The adapter lacks a capability that section 5.1 requires for it. In-place output needs no name capabilities, because the engine changes no name |
| **Application hand-over** | The application takes the verified object and confirms that it holds it durably (section 5.6) | Never; this works with any adapter, including memory |

There is no automatic fallback from the first to the second. The application may ask for the change explicitly when a transfer
pauses in PUBLISHING. A memory store can use only the second. That changes today's behavior:
both libraries now send COMPLETE as soon as a memory transfer verifies, after which the sender may delete its source.

### 5.3 When a flush fails

A system may report a failed flush once, drop the changes, keep showing them to readers, and succeed on the next flush. So:

- A failed flush makes **everything it covered** uncertain. A flush whose success is not in the durable record counts as failed.
- **Payload:** read, check, write the same bytes again, then flush. A later flush alone proves nothing. This happens only in
  RECEIVING and REPAIR and on private copies that are not sealed yet.
- **Names:** flush again. The declared *repeatable name flush* makes that enough. The engine never undoes and repeats a name change.
  An adapter without it can be used only for hand-over; there, a failed name flush at acceptance refuses the transfer.
- **If it keeps failing,** pause. Nothing is deleted, and no COMPLETE is sent.
- **Record the intent first.** Before creating or removing a name, commit which name and what for. Otherwise a stop
  in the middle leaves something that no record explains.

### 5.4 Engine-guaranteed steps

At acceptance, for engine-created files:

1. Commit an **intent**: a new private staging name and its reservation.
2. Create the file exclusively. If the name exists, leave that file alone and start again with another name. Flush the
   directory.
3. Commit the accepted transfer with the file's identity. The intent is now resolved. Only then write to the file.

After the last chunk:

4. Flush the data and length, then run the whole-object SHA-256. Close the file to engine writes.
5. *Only an adapter that stages elsewhere and copies:* create and record a second private file on the destination volume as in steps
   1–3, copy, flush, and run the whole-object SHA-256 on **the flushed copy**. The copy is the file used from here on. The first
   file is kept until VERIFIED.
6. Commit PUBLISHING with every name, the file identity and the length. This commit is always made. The object is now sealed.
7. Publish under the final name in one atomic step that cannot replace another file.
8. Flush every directory changed since the last recorded flush.
9. Confirm that the final name refers to the recorded file with the recorded length.
10. Commit VERIFIED. Only now may the result be reported and COMPLETE sent.
11. Remove the private copies, those on other volumes first (section 5.5).

**A stop between steps 1 and 3** leaves an intent and perhaps an empty file, which the engine deletes. If the file is not empty,
the intent did not create it: leave it and report it.

**In-place output** goes into a file or range that the application supplied under the exclusive-use contract. The application
also guarantees that the name is already durable. The engine does steps 4, 6, 9 and 10.

- At every start it opens the file once and uses only that handle. Before the first write it compares identity, offset and length
  with the record. A difference is a storage error, and nothing is written.
- Step 9 compares the name with the open handle.
- When it resumes in PUBLISHING with only a weak identity, it also computes the whole-object SHA-256 over the exact range
  before VERIFIED.
- A weak identity cannot reveal every breach of the contract. The contract is what protects the file; the checks are a second line.
- Partial content is visible while the transfer runs. The engine never deletes, renames or truncates the file, whatever the outcome.

### 5.5 Continuing PUBLISHING after an interruption, and cleanup

First resolve doubt about the content (PROTOCOL.md section 6.4). Then look at the final name again, and at the private staging name.
The final name is *ours* if it can be recognized by section 5.1, *someone else's* if it demonstrably refers to another file, and
otherwise *unclear*.

| Final name | Staging name | Action |
|---|---|---|
| Ours | Any | Flush the directory again, then steps 9 and 10 |
| Absent | Present | Continue from step 7 |
| Absent | Absent | Fail with a storage error |
| Someone else's | Any | Pause with a name conflict. The application cancels, or supplies another name, which is **committed before it is used** |
| Unclear, or it cannot be read | Any | Pause and change nothing |

PROTOCOL.md section 6.5 covers cancellation.

**Cleanup after VERIFIED.** Immediately before removing *each* private copy, confirm that the final name still refers to the
recorded file with the recorded length, and that no damage evidence concerns it. If not, keep **every** remaining copy, report it
and let the application decide. VERIFIED says that the object was complete once, not that it still exists.

On a shared destination this check and the removal are two steps. Another program can take the output away between them. That has the
same effect as doing it a moment after cleanup, and the engine can prevent neither. An application that wants to rule it out keeps
the destination in exclusive use until cleanup has finished, or uses hand-over.

**Cleanup after ABANDONED or FAILED.** A cancellation or expiry with certainly no output removes the private copies: that is the
application's decision. In every other case, and after FAILED, they are kept and charged until the application disposes of them. An
application may give that permission in advance, when it accepts the transfer: *discard on failure*. It applies only while the
lifecycle state is readable and no output exists or may exist.

A removal is recorded first, then made and flushed. If the flush fails or is not on record, look at the name again after a restart.

### 5.6 Application hand-over

The engine commits a **hand-over reference** with PUBLISHING. It names this incarnation of the transfer and never matches
another one. Then:

1. The engine offers the verified object with its reference. The offer may be repeated, also after a restart.
2. The application **records the reference and where the object will go**, then takes the object, by copying it or by renaming the
   engine's file. This rename is the one change that the application may make in the engine's private directory. It makes its file
   durable and records that it holds it.
3. The application confirms with the reference. The engine commits VERIFIED, then sends COMPLETE.

**After a restart the engine asks first:** "do you hold this reference?"

| Answer | Meaning | Engine |
|---|---|---|
| Yes | The application holds the object durably | Counts as the confirmation |
| Pending | It has not finished looking, or its own commit has not succeeded. A file that it copied or renamed, but did not record before the stop, is this case | Waits. It neither offers again nor examines or deletes its own copy |
| No | Definitive: the application has checked its records *and* its files, holds nothing, and will not claim it later | Offers again. If its own copy is missing or damaged, the transfer fails |

- **A commit that fails at the application** changes nothing for the engine. The application keeps its file and tries again, drops
  its own copy and answers No, or cancels.
- **Confirming twice** is harmless.
- **Cancelling** ends the offer. If the application has certainly taken nothing, or holds the object durably, the engine deletes its
  own private copy. If the answer is still pending, the outcome is "output may exist" and the engine keeps its copy until the
  application disposes of it. The application's files are never touched.
- **After ABANDONED or FAILED** a confirmation returns "too late, the sender was not told". The application may keep its copy.
  The sender still has its source.
- **An unknown reference** returns "unknown".

| Engine state store | What can be promised |
|---|---|
| Durable | The reference, VERIFIED, M and B survive a restart, so a lost COMPLETE is repeated and an unconfirmed offer is made again |
| Volatile | COMPLETE is still sent only after a confirmation, so it is always true. But a restart forgets the transfer: a lost COMPLETE is **not** repeated, and the sender's next offer looks new. The application must recognize the object itself. The library reports this mode as not resumable |

Hand-over finishes only if the application eventually stops answering *pending*, and then confirms or abandons.

### 5.7 Standard adapters

| Adapter | Behavior |
|---|---|
| File source | Opens read-only and records identity, size and modification time; a change is SOURCE_CHANGED. Python already does this. Kotlin checks length and content only and should record more where the platform allows |
| Staged file destination | Private file on the same file system as the destination, published as in section 5.4. The private directory must be in exclusive use |
| In-place destination | A caller-supplied file or range under the exclusive-use contract. Partial content is visible, so the application must accept that explicitly. No name is changed |
| Caller-supplied adapter | Anything meeting the interface, for example an Android document provider with a seekable descriptor. Usually needs application hand-over |

**Publishing without replacing must be qualified on each platform** before the staged destination becomes a default there.
Python 3.12 has no such rename, and Java's `ATOMIC_MOVE` replaced an existing file in a test on Linux. A hard link followed by
removing the staging name works where links are allowed. Android was not tested. The *repeatable name flush* must be qualified in
the same way. Until both are shown on a platform, use in-place output or hand-over there.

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
   transfer. What happens next depends on what was being recorded:
   - *An addition* ("chunk validated", "page checked") may be forgotten. Before it touches the destination again, the engine writes
     a new checkpoint from what it knows to be good, without the addition. Otherwise the record may turn up later and vouch for
     bytes that were overwritten since.
   - *Anything else*, such as a cleared chunk, a phase, a recovery list, a terminal decision, a name, an offer or the return of a
     reservation, is **not** forgotten. The engine commits the same decision again until that succeeds. Until then it takes no step
     that depends on either outcome. If the process stops, the next start uses whichever state it finds.
4. **An unreadable lifecycle state stops the transfer.** Every record belongs to one of two kinds:
   - *Lifecycle state*, listed in PROTOCOL.md section 6.4. If the current one cannot be read, or it is unclear which one is current,
     the transfer stays closed with a storage error. An older checkpoint is **never** used: it may lack a recovery list, a
     cancellation or a publication that was already acted on. Nothing is sent, written, deleted or released.
   - *Progress*: V, U and K. If a part is damaged while the lifecycle state is intact, the chunks it covered are in doubt and its
     pages are no longer in K. Restore then goes on as usual.
5. **Damage is reported.** A record that is found damaged is reported, even though rule 2 makes it harmless.
6. **Bounded cost.** One accepted chunk costs a constant amount of record keeping. No step rewrites or scans a whole bitmap,
   or a whole index of segments. All parts, resident or not, are charged (section 3.2).

The format is free: it is never exchanged between implementations. Two requirements keep rule 4 from affecting ordinary crashes:

- **An interrupted commit leaves exactly one current state,** the old one or the new one, and a reader can tell which. A database
  transaction does this. So does a file that is written, flushed and then renamed over the old one, followed by a directory flush.
  A layout in which a half-written header looks like a damaged one does not qualify.
- **The transfer's key and reservation are stored apart from the parts that change.** Then one damaged checkpoint affects one
  transfer: its key is still recognized and its space is still charged.

**Setting a transfer aside.** This is the application's explicit decision for a transfer whose lifecycle state stays unreadable. It
commits a terminal record with the outcome "state unknown, output may exist", so the key is never accepted again. The engine lists
the files it knows of, touches none of them, and keeps them charged until the application takes them over. To receive the object
after all, the sender starts a new transfer with a new ID. The same applies to a sender whose lifecycle state is unreadable. No tool
to repair such records is planned.

### 6.2 One way to do it (not required)

| Part | Contents | Written |
|---|---|---|
| Immutable record | Key, manifest, reservation, destination binding, format version, transfer incarnation | Once |
| Publishing record | Intents, names, file identity, hand-over reference | Before each step that needs it (section 5) |
| Checkpoint | Generation number, phase, recovery tag and root or list, and fixed segments of V, U and K, each with a checksum | New segments, flush, header, flush. Then the old generation may go |
| Journal | "Chunk validated" and "page checked" records with incarnation, generation and checksum | Appended |

- **Replay:** start from the checkpoint and apply the intact records of the same incarnation and generation. Their order does
  not matter. Sequence numbers are useful for noticing a missing record; safety does not depend on them.
- **Page checks:** a check that clears bits commits the clears and the new K together as a checkpoint. A check that
  clears nothing appends one K record.
- **Uncertain chunks** that fail their recheck need no record. If that is forgotten, they are checked again.
- **The header** holds the lifecycle state and names the segments. It is replaced in one atomic step.
- **Folding:** when the journal reaches a fixed size, write a new checkpoint of only the segments that changed, then start
  a new journal. Records of an older generation are ignored, so a crash between the two steps is harmless.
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
