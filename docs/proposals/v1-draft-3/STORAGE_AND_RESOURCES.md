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

1. Bound the actual frame and the declared B by the local frame limit.
2. Validate the scalars, both list forms and the tag without copying a list (PROTOCOL.md section 5.6).
3. If the key is known, classify the offer as identical or conflicting and stop. New-offer quotas do not apply.
4. Check the quota for pending offers, by count and by total octets. Keep the exact frame, or a stable reference to it.
5. Report the offer and its size estimate to the application, which decides.

Acceptance uses the live offer handle. In one step it computes the reservation (section 3), checks it against the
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
- **After a restart**, each restored transfer reserves again, reading its record in bounded steps. If a limit was lowered
  and it no longer fits, it is paused, not deleted. Its obligations and its record remain.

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
| Metadata storage | MANIFEST, RECOVERY_MANIFEST, two copies of the V and K segments, the journal at its largest, retained pages if any, and one cleanup record | MANIFEST, both lists and both trees |
| Memory | One input, one output and one recovery frame, each held page, and the segments in use. Add L for a memory store | Two frames and the pending set (or its storage-backed segments) |

For one 100 GiB transfer, as computed by `plan()` in [tools/check_layout.py](tools/check_layout.py):

| B | Receiver memory | Receiver metadata | Sender memory | Sender metadata | of which recovery list and tree |
|---:|---:|---:|---:|---:|---:|
| 1,024 | 20 KB | 32.8 MB | 16.5 MB | 5.42 GB | 4.89 GB |
| 65,536 | 279 KB | 492 KB | 336 KB | 59.1 MB | 52.5 MB |
| 183,929 | 752 KB | 221 KB | 441 KB | 21.0 MB | 18.7 MB |

These are calculated from the format with one held page and 4 KiB segments. They leave out native object overhead, which
each library must measure and add. The 1 KiB row shows why very small messages are a poor choice for very large files.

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
| **Durable data:** a flush after which bytes survive | Cannot be used for an engine-guaranteed result |
| **Durable names:** a flush after which a created or renamed file keeps its name | Same |
| **Publish without replacing:** one atomic step that fails if the final name exists | Same, unless the application explicitly allows replacement |
| Bounded damage from an interrupted write | Allowed. A restore rechecks more (PROTOCOL.md section 6.4) |

Each adapter also states the failure it covers: process death only, or power loss as well. That statement is what the
engine reports. TACR never claims more than the adapter does. Whether a real disk honours a flush is outside TACR and
needs separate evidence for each platform.

### 5.2 Who guarantees the result

The application chooses one at acceptance:

| Policy | VERIFIED and COMPLETE follow | Refused at acceptance if |
|---|---|---|
| **Engine-guaranteed** | All steps in section 5.3 | The adapter lacks durable data, durable names or publish without replacing |
| **Application hand-over** | The application takes the verified object and confirms that it holds it durably | Never; this works with any adapter, including memory |

There is no fallback from the first to the second, and none from publish-without-replacing to "check, then rename". A
memory store can use only the second. That changes today's behavior: both libraries now send COMPLETE as soon as a memory
transfer verifies, after which the sender may delete its source.

After a restart, an unconfirmed hand-over is offered to the application again. Its own step must therefore be safe to repeat.

### 5.3 Engine-guaranteed steps

At acceptance:

1. Record a unique private staging name, before creating the file. A crash can then leave an orphan but never an
   unknown one.
2. Create the file exclusively, flush its directory and record the file's identity with the accepted transfer.

After the last chunk:

3. Flush the data and length, then run the whole-object SHA-256 on the flushed bytes. Close the file to engine writes.
4. Commit PUBLISHING with both names, the file identity and the length.
5. Publish under the final name in one atomic step that cannot replace another file.
6. Flush every directory involved.
7. Confirm that the final name still refers to the recorded file with the recorded length.
8. Commit VERIFIED. Only now may the result be reported and COMPLETE sent.
9. Remove the staging name if the publish method left one. This is a recorded, repeatable cleanup.

An adapter that writes directly in a private final location skips steps 4–5 but not the flush, the check or the commit.

**After an interruption in PUBLISHING**, look at the names. A name is *ours* only if it refers to the recorded file.

| Staging name | Final name | Action |
|---|---|---|
| Ours | Absent | Repeat from step 5 |
| Ours or absent | Ours | Repeat from **step 6**. A visible name does not prove that the directory was flushed |
| Ours | Someone else's | Pause with a name conflict. The application supplies another name or cancels |
| Not ours | Not ours | Fail with a storage error. Never adopt or delete the other file |

If the identity or content is in doubt, run the whole-object SHA-256 again before continuing. A failed flush, including a
failed directory flush, pauses the transfer; resuming repeats it. PROTOCOL.md section 6.5 covers cancellation.

Cleanup deletes only a file that the engine created, checked against the recorded identity. It never deletes a file the
application owns or an output that is already visible.

### 5.4 Standard adapters

| Adapter | Behavior |
|---|---|
| File source | Opens read-only and records identity, size and modification time; a change is SOURCE_CHANGED. Python already does this. Kotlin checks length and content only and should record more where the platform allows |
| Staged file destination (default) | Private file on the same file system as the destination, published as in section 5.3 |
| In-place destination | A caller-supplied file or range. Partial content is visible, so the application must accept that explicitly |
| Caller-supplied adapter | Anything meeting the interface, for example an Android document provider with a seekable descriptor. Usually needs application hand-over |

Where possible the payload is written once, at its final offsets, in the file that becomes the output. Engine code sees
only the byte-range interfaces. An adapter may use a database for payloads if it chooses; the engine does not
depend on files.

### 5.5 Python's SQLite payload storage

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

| Part | Contents | Written |
|---|---|---|
| Immutable record | Manifest, destination binding, format version, transfer incarnation | Once |
| Checkpoint | Generation number, phase, recovery tag and root or list, and fixed segments of **V and K**, each with a checksum | Replaced as a whole: new segments first, then the header that names them |
| Journal | "Chunk validated" and "page checked" records, each with incarnation, checkpoint generation, sequence number and checksum | Appended |

**The journal only ever adds.** Clearing a bit or changing the phase always writes a new checkpoint. This one rule makes
damage safe. If a clear were a journal record and that last record were lost, a damaged chunk would count as valid
again. When records only add, losing any of them merely causes a chunk to be fetched or a page to be checked again.

- **Replay:** start from the checkpoint and apply records of the same incarnation and generation, in sequence. Stop at
  the first record that is invalid. A torn last record is normal. An invalid record with valid ones after it is storage
  damage: report it and run the restore procedure.
- **Page checks:** a check that clears bits commits the clears and the new K together as a checkpoint. A check that
  clears nothing appends one K record.
- **Folding:** when the journal reaches a fixed size, write a new checkpoint of only the segments that changed, then start
  a new journal. Records of an older generation are ignored, so a crash between the two steps is harmless.
- **Cost:** a commit appends one record. A fold touches at most one segment per record. Counts and "next missing chunk" use
  a total per segment. No step rewrites or scans the whole bitmap.
- **Databases:** one transaction that updates the affected segments is an equivalent implementation.
- **Old stores:** Draft 2 records are never reinterpreted. A new version refuses them with a clear reason and leaves them in
  place (PLAN.md section 3).

**Strict** mode, with every accepted chunk durable before it is reported, stays the default. The batched and volatile
policies remain in the separate [persistence proposal](../../design/CONFIGURABLE_PERSISTENCE.md), which is not approved.
If batching is approved later, these conditions apply under Draft 3:

- Chunks awaiting a flush are never requested, overwritten or reported as durable.
- The flush before every request is no longer needed, because those chunks are excluded from requests. That proposal now
  says so in its section 17.
- A flush still happens at a fixed limit, and before verification, a phase change, or dropping a page.
- A partly filled last batch is flushed when no more chunks are expected, so it cannot hold a page or a transfer open.
