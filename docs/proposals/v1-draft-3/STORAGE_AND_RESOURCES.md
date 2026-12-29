# Draft 3 proposal: storage, limits, estimates and progress records

> **PROPOSED DRAFT 3. NOT APPROVED FOR IMPLEMENTATION.** Sections 1 and 2 would become normative; the rest is library
> design. Nothing here changes the wire format.

## 1. Three different limits

| Limit | Set by | Example |
|---|---|---|
| Representable | The wire format | 2^61 − 1 octets from about 2 KiB messages upward |
| Configured | The application, through library limits | "Accept up to 20 GiB, 4 transfers at once" |
| Validated | Test evidence, published per release | "100 GiB tested at 64 KiB messages on this host" |

Documentation MUST NOT present one as another. Reaching a configured limit is a local refusal, never a wire error.

## 2. Admission

Before allocating anything that depends on L or N, a receiver MUST:

1. validate the offer's scalars and list forms (PROTOCOL.md section 5.6);
2. compute the estimate in section 3 with checked arithmetic;
3. compare it with per-transfer limits and with what remains of the shared budgets;
4. report the offer and its estimate to the application, which decides.

Acceptance rechecks the budgets, reserves them and commits, as one step. Any failure releases the whole reservation. A
pending offer holds at most one message. Reservations are released when the transfer's cleanup finishes, not when it
merely ends.

Shared budgets, across all transfers and per context:

- payload storage;
- metadata storage;
- memory;
- active transfers and pending offers;
- pending outgoing work.

If storage fills up after acceptance, the transfer pauses for resources with its valid progress intact. The application
then frees space and resumes, or cancels. Reserving a budget does not guarantee free disk space.

## 3. Estimates

A pure function. It allocates nothing, does no I/O and takes only integers:

```
estimate(length, chunk, budget) -> Estimate | reason it is invalid

chunks                     N
payload_bytes              L
data_wire_bytes            L + 40 N
crc_form, crc_pages        inline or paged, P
crc_wire_bytes             all manifest and page messages for the CRC-32C list
recovery_form, recovery_pages, recovery_wire_bytes       the same, if recovery happens
progress_bytes             ceil(N / 8), plus ceil(P_sha / 8) in recovery
request_frames_min         ceil(N / (8 (B − 41)))
receiver_memory_min        one frame + one page + one progress segment
receiver_metadata_disk     retained manifest + progress + retained pages (0 if pages are not kept)
sender_metadata_disk       CRC-32C list and tree; recovery list separately
```

A result that would exceed `2^63 − 1` is reported as too large, never wrapped.

`max_chunk_size(budget)` returns B − 40, so applications never copy the formula.

`choose_chunk_size(length, budget, limits)` returns the largest C allowed by `B − 40` and by the application's
chunk-memory limit, or a reason. A larger C always means fewer chunks and less metadata, so no search is needed. An
application may round C down to suit its storage, for example to a multiple of 4,096.

TACR never probes the device. Free space, memory budgets and destination policy come from the application.

## 4. Proposed default limits

These are library policy, the same in both languages, and every one can be changed by the application.

| Limit | Proposed default | Python today | Kotlin today |
|---|---:|---:|---:|
| Object size | 1 GiB | 16 MiB | 8 GiB |
| Chunks per transfer | 1,048,576 | 2,046 | 1,048,576 |
| Payload reserved, all transfers | 4 GiB | 128 MiB | 16 GiB |
| Message size | 1 MiB | 64 KiB | 1 MiB |
| Engine memory for metadata | 16 MiB | 16 MiB | 256 MiB |
| Metadata on disk | 256 MiB | Not separate | Not separate |
| Held pages per transfer | 4 | None | None |

These values are lower than Kotlin's current object and storage defaults, so a Kotlin application that relies on them
would have to set its own. A 100 GiB transfer needs an explicit opt-in by the application on both sides.

## 5. File-backed payloads

### 5.1 Rules

- The payload is written once, at its final offsets, in the file that becomes the output. The library MUST NOT need a
  second full copy when the destination allows this.
- Payloads and metadata are separate. A database may hold metadata but not the payload.
- Engine code sees only the byte-range interfaces. Paths, permissions and names belong to the adapter.

### 5.2 What a destination must declare

| Capability | If missing |
|---|---|
| Write at an offset | Needs a staging file, then a sequential copy. The adapter must say that it uses double the space |
| Read back | Same: verification has to read the bytes |
| Durable flush | Cannot be used where a durable result is promised |
| Bounded damage from an interrupted write | Allowed; restart rechecks more (PROTOCOL.md section 6.4) |
| Atomic publish (rename) | Allowed; the application must treat the file as private until VERIFIED |

The engine compares these with the requested policy at acceptance and refuses a mismatch, instead of failing part way.

### 5.3 Standard adapters

| Adapter | Behavior |
|---|---|
| File source | Opens read-only. Records identity, size and modification time; a change is SOURCE_CHANGED. Python already does this. Kotlin checks length and content only and should record more where the platform allows |
| Staged file destination (default) | Private temporary file in the destination directory, positional writes, flush, verify, rename, flush the directory |
| In-place destination | A caller-supplied file or range. Partial content is visible, so the application must accept that explicitly |
| Caller-supplied adapter | Any object meeting the interface, for example an Android document provider with a seekable descriptor |

By default, publishing refuses to replace an existing file. Replacement is an explicit option. A plain rename overwrites silently, so the
adapter needs a no-replace method where one exists, and must document the race where none does.

### 5.4 Publishing safely

1. Flush the payload, then run the whole-object check.
2. Commit "publishing", with the temporary and final names and the file's identity.
3. Rename, then flush the directory.
4. Commit VERIFIED. Only now may COMPLETE be sent.

After a crash between 2 and 4, look for the recorded file. If it is still under the temporary name, repeat step 3. If it
is under the final name, go to step 4. If it is under neither, fail. Cancelling deletes only a temporary file the
engine created, identified by its record, never an application-owned file.

### 5.5 Python's SQLite payload storage

`SQLiteStore` keeps payloads in BLOBs. It caps objects at 64 MiB, needs 10–11 disk flushes per chunk, and requires a
copy to get an ordinary file out. A search of the owner's repositories found only TACR's own tests, examples,
interoperability driver and benchmarks using it. **Recommendation:** once the file adapter passes the crash tests, keep
SQLite for metadata and remove BLOB payloads. Nothing is removed by this proposal.

## 6. Progress records

Both libraries redo work proportional to N for each chunk. In the persistence milestone:

- **Write the immutable part once.** Manifest, list or root, and destination binding are separate from progress and
  checksummed once.
- **Split V into fixed segments** of 4 KiB (32,768 chunks), each with its own checksum and sequence number. A commit touches
  one segment, so its cost does not depend on N.
- **Append commits to a small journal** and fold it into the segments when it reaches a fixed size. The amortized cost
  per chunk is constant.
- **Keep the order.** Chunk bytes are durable before the bit that says so. A torn journal tail means those chunks are
  requested again; damage anywhere else in the journal fails closed.
- **Load by segment**, so memory does not grow with N.

Strict mode, with every accepted chunk durable before it is reported, stays the default and keeps its guarantee. Batched and
volatile policies remain in the separate [persistence proposal](../../design/CONFIGURABLE_PERSISTENCE.md), which is
still awaiting review and is not approved by this document.
