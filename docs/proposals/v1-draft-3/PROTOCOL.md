# Proposed V1 Draft 3: wire format and lifecycle

> **PROPOSED DRAFT 3. NOT APPROVED FOR IMPLEMENTATION.** The active specification is still
> [V1 Draft 2](../../../spec/v1/README.md). The Python and Kotlin libraries implement Draft 2, not this text.

The capitalized terms have their RFC 2119 / RFC 8174 meanings, as they would apply if this text were adopted.
Anything not mentioned here stays as Draft 2 specifies it; [AUDIT_RESOLUTION.md](AUDIT_RESOLUTION.md#2-inherited-draft-2-rules)
lists what happens to each Draft 2 rule. Reasons and alternatives are in [DESIGN.md](DESIGN.md). Storage contracts
and limits are in [STORAGE_AND_RESOURCES.md](STORAGE_AND_RESOURCES.md).

## 1. Terms

| Term | Meaning |
|---|---|
| L, C, B, N | Object length, nominal chunk length, frame budget, chunk count. N = ceil(L / C). Unchanged. |
| List | An ordered array with one entry per chunk. Kind 1 is the CRC-32C list (4-octet entries). Kind 2 is the SHA-256 recovery list (32-octet entries). |
| Inline list | A list carried whole in its manifest message. |
| Paged list | A list too large for that. Its manifest carries a 32-octet *root*, and its entries travel in PAGE messages. |
| Page | A run of consecutive entries, plus the proof that ties them to the root. |
| E, P | Entries per page and number of pages for one paged list. |
| V | The *saved* chunks: checked against the governing list, on stable storage, and recorded there as received. |
| W | The *unsaved* chunks: checked and written, but waiting for the next checkpoint. W is lost in a restart. |
| Missing | In neither V nor W. |
| Checkpoint | Flush the payload, then record W as saved. Chunks move from W to V. |
| Reach R | What the storage adapter declares: a failed or interrupted write changes no octet more than R octets away from the octets it was writing (STORAGE_AND_RESOURCES.md section 5.2). It may also declare *no bound*. |
| Governing list | The CRC-32C list until a recovery list is accepted, and the SHA-256 list from then on. |
| Selection | The chunks the application wants now. The default is every chunk. It decides what is *requested*, not what may arrive. |

## 2. Conventions and integers

Draft 2's envelope, byte order, CRC-32C, SHA-256 and "one frame per input" rules are unchanged. The version octet
stays `01`.

- L is u64 and MUST satisfy `L ≤ 2^61 − 1`, the largest octet count whose bit length SHA-256 can encode.
- C and B are u32. Chunk indexes, page indexes and request starts are u64.
- N and P never exceed `2^61 − 1`, so every valid value fits a signed 64-bit integer. A decoder without unsigned
  64-bit arithmetic MUST reject a u64 whose top bit is set before using it.
- Use division forms that cannot overflow, such as `n = L//C + (1 if L%C else 0)`. Never compute `(L + C − 1)//C`,
  or `index * C` before checking `index < N`.
- At the limits, `32·N` and `L + 40·N` do not fit u64, and a chunk count may not fit a signed 32-bit integer. Compare
  against divided limits instead of multiplying, and check that native array sizes and counts fit before narrowing.
- Every length below is derived, not carried. There is exactly one valid encoding of each message.

### 2.1 Domain separation

The SHA-256 prefix changes from `TACR-V1-SHA256` + NUL to the 11 octets **`TACR-V1-D3` + NUL**. A Draft 2 peer
therefore fails the tag check on a Draft 3 MANIFEST, and the reverse, so mismatched builds fail at the first
message without a handshake. Freezing V1 does not require another change to this string.

Only offers and tagged messages are separated this way. An untagged frame such as REQUEST can be read differently by
each draft. It has no effect unless the transfer ID is already known, so transfers of different drafts MUST NOT share a
context, a state store or a transfer ID. A mismatched pair simply never starts; it may look like a timeout.

| Digest | Preimage after the prefix |
|---|---|
| MANIFEST tag M | H, body |
| RECOVERY_MANIFEST tag | H, M, body |
| COMPLETE, COMPLETE_ACK tag | H, M |
| Page leaf | `00`, kind, the page's entries |
| Tree node | `01`, left digest, right digest |

H is the 28-octet header, which begins with `54` ("T"), so no tag preimage can equal a leaf or node preimage.

## 3. Capacity and list form

### 3.1 Scalar bounds

`112 ≤ B ≤ 2^32 − 1`, `1 ≤ C ≤ B − 40` and `L ≤ 2^61 − 1`. The chunk bound is 4 octets tighter than Draft 2
because the DATA index is now u64.

### 3.2 Inline or paged

The form is a pure function of N and B. It is not signalled and a sender has no choice.

- The CRC-32C list is inline if `N ≤ (B − 112)//4`, otherwise paged. The paged form also requires `B ≥ 144`.
- The SHA-256 list is inline if `N ≤ (B − 64)//32`, otherwise paged.

Many transfers have an inline CRC-32C list and a paged recovery list. The reverse cannot occur.

### 3.3 Page geometry

Let w be the entry width (4 or 32). For d = 0, 1, 2, … compute:

```
E(d) = (B − 41 − 32·d) // w        stop: no layout exists if the numerator is below w
P(d) = ceil(N / E(d))
```

Use the **smallest d with P(d) ≤ 2^d**. Then E = E(d) and P = P(d). d never exceeds 61, so a loop MUST stop there.
Page p covers entries `p·E` up to `min(N, (p+1)·E)`. Only the last page may be shorter.

A sender MUST NOT create, and a receiver MUST reject, a transfer for which either list has neither form. Every
offered transfer is therefore recoverable.

## 4. Page commitment

### 4.1 Tree

Each page is one leaf. The tree has the shape of RFC 9162 (Certificate Transparency) section 2.1, with TACR's own
prefixes. For one leaf the root is the leaf digest. For n > 1 leaves, let k be the largest power of two below n;
the root is the node digest of the root of the first k leaves and the root of the rest.

### 4.2 Proof

The proof for page p lists the sibling digests from leaf level upward. Its length q is determined by p and P:

```
q = 0; i = p; last = P − 1
while last > 0:
    if i is odd or i < last: q = q + 1
    i = i // 2; last = last // 2
```

q never exceeds d, so every page fits B.

### 4.3 Verification

```
digest = leaf digest; i = p; last = P − 1
while last > 0:
    if i is odd:       digest = node(next sibling, digest)
    else if i < last:  digest = node(digest, next sibling)
    i = i // 2; last = last // 2
accept only if digest equals the root
```

A page that verifies is the page the root commits to, at that index, with that entry count and order. The receiver
derives p's range, P and the exact payload length itself, and L, C and B are bound to the root by the manifest tag.
Verification needs no other page, so pages may arrive in any order and by any route.

Two pages with identical entries can have identical leaves and proofs. Either is then correct at both indexes, because
the root commits to the same content at both. This is not an error.

## 5. Messages

| Code | Name | Direction | Payload octets | Change from Draft 2 |
|---:|---|---|---|---|
| 1 | MANIFEST | S → R | 80 + 4N inline; 112 paged | Paged form added |
| 2 | REQUEST_MANIFEST | R → S | 0 | None |
| 3 | DATA | S → R | 8 + chunk length | Index is u64 |
| 4 | REQUEST | R → S | 9 + b, b ≥ 1 | Replaces REQUEST_DATA |
| 5 | REQUEST_RECOVERY | R → S | 0 | None |
| 6 | RECOVERY_MANIFEST | S → R | 32 + 32N inline; 64 paged | Paged form added |
| 7 | COMPLETE | R → S | 32 | None |
| 8 | COMPLETE_ACK | S → R | 32 | None |
| 9 | PAGE | S → R | 9 + 32q + w × entries | New |

Total frame length is 32 more in every case.

### 5.1 MANIFEST (1)

| Offset | Size | Field |
|---:|---:|---|
| 0 | 8 | L |
| 8 | 4 | C |
| 12 | 4 | B |
| 16 | 32 | Whole-object SHA-256 |
| 48 | 4N, or 32 | Inline: CRC-32C values in index order. Paged: root of the kind 1 list |
| end − 32 | 32 | Tag M |

An inline list of 8 entries and a root are both 32 octets. They cannot be confused, because section 3.2 decides the
form. The empty object MUST carry the SHA-256 of empty input, and is always inline.

### 5.2 DATA (3)

u64 chunk index i, then exactly `min(C, L − i·C)` chunk octets. Require `i < N`.

### 5.3 REQUEST (4)

| Offset | Size | Field |
|---:|---:|---|
| 0 | 1 | Target: 0 chunks, 1 CRC-32C pages, 2 SHA-256 pages |
| 1 | 8 | Start s |
| 9 | b | Bitmap, least significant bit first |

Bit j of octet k requests item `s + 8k + j`. The item count is N for target 0 and P of that list otherwise.

- s MUST be a multiple of 8, and the first and last bitmap octets MUST be nonzero. Each window therefore has one
  encoding.
- `1 ≤ b ≤ B − 41`, and the highest requested item MUST be below the item count. Check `s < count` first, then
  `k ≤ (count − 1 − s)//8`, then the individual bits.
- Targets 1 and 2 are invalid when that list is inline.

A zero bit means only "not requested here". Requests are idempotent, may overlap, may arrive in any order and carry
no sequence number. Several windows may be outstanding, and disjoint windows may be sent over different transports.

### 5.4 RECOVERY_MANIFEST (6)

The body is either N SHA-256 digests (inline) or the kind 2 root (paged), followed by the tag. Check the exact length for
the form first, then the tag. A frame that fails either check is invalid and is ignored; only a valid one is compared with
an accepted list (section 6.3).

### 5.5 PAGE (9)

| Offset | Size | Field |
|---:|---:|---|
| 0 | 1 | Kind: 1 or 2 |
| 1 | 8 | Page index p |
| 9 | 32q | Proof |
| 9 + 32q | w × entries | Entries in chunk order |

Require a paged list of that kind, `p < P` and the exact derived length, then verify against the root. No tag is
needed: the root does that job.

### 5.6 Validation order

Draft 2's order stands. For MANIFEST: check the scalar bounds, derive n by division, choose the form, require the
exact payload length for that form, require that both lists have a form, and only then verify the tag and copy
anything. These steps need no allocation that depends on L or N. For PAGE and REQUEST, check the phase, the shape and
the exact length before hashing. Check a whole REQUEST before applying any of its bits.

Two different limits apply to a MANIFEST, and they MUST NOT be confused:

- The **actual** frame length is checked against the local frame limit first, for every input.
- The **declared** B is checked against the local frame limit only when the key is unknown, and again at acceptance. A
  MANIFEST for a known key is classified before that check and before any quota for new offers.

| Role of the known key | Same manifest | Different valid manifest |
|---|---|---|
| Pending offer | Same handle, no new event | Report a local conflict; the first offer stays |
| Receiver in RECEIVING to VERIFY_REPAIR | No effect | Fail with MANIFEST_CONFLICT |
| The same, paused for resources | No effect, or drop | Fail with MANIFEST_CONFLICT, or drop |
| Closed, or paused for I/O | Drop | Drop |
| HELD | No effect | No effect: the object has already passed, as in VERIFIED |
| VERIFIED, or confirmation expired | Schedule one COMPLETE | No effect |
| CONFIRMED | May schedule one COMPLETE | No effect |
| FAILED, ABANDONED | Drop | Drop |
| Lifecycle record unreadable, or disposed of (section 6.4) | Drop | Drop |
| Sender | Report a role collision | Report a role collision |

An invalid message causes no state change, reply or deadline extension.

## 6. Lifecycle

The states, terminal rules, offer handles, completion handshake and expiry rules of Draft 2 stand except as below.
SCAN_RECOVERY is removed: scanning becomes part of REPAIR. HELD is new and occurs only if the application asked for it: the
object is verified, and COMPLETE waits for the application's confirmation.

```
RECEIVING → VERIFY_NORMAL ─match→ [HELD →] VERIFIED → CONFIRMED
                  └─mismatch→ WAIT_RECOVERY → REPAIR → VERIFY_REPAIR ─match→ [HELD →] VERIFIED
```

### 6.1 Sender

| State | Input | Effect |
|---|---|---|
| PREPARING | Local work | One pass over the source computes the whole SHA-256, the chunk CRC-32Cs and the CRC tree. Commit the source binding, the manifest, M and the ordinary list before OFFERED. |
| OFFERED | REQUEST, target 0 or 1 | Mark every requested chunk or page pending. |
| OFFERED | REQUEST, target 2 | Mark every requested page pending and start the recovery job if it has not run. |
| OFFERED | REQUEST_RECOVERY | Mark RECOVERY_MANIFEST pending and start the recovery job if it has not run. |
| OFFERED | COMPLETE | Commit SENT_COMPLETE, stop the job, drop pending work, then send COMPLETE_ACK. |

Cancellation, expiry and failure also stop the job and drop pending work.

**Admission of requests.** The sender MUST have room to mark every chunk and every page of both lists as pending: one
bit each, reserved before OFFERED. A valid request that reaches an OFFERED, unpaused transfer is therefore always
admitted in full. Repeats coalesce. The set may be lost in a restart.

**Service.** No eligible item may wait for ever, whatever else is requested or repeated. The engine MUST therefore rotate over
its transfers, and within a transfer over the kinds of output that have eligible work (MANIFEST, RECOVERY_MANIFEST, CRC-32C pages,
SHA-256 pages, DATA). Within a kind it continues after the last item served and wraps around. No number of pulls or time is promised.

**Handoff.** Before handing off any item, recheck the transfer's incarnation and phase and that the item is still
pending. Clear the bit only at handoff.

**Ordinary list.** Keep the list and its tree until leaving OFFERED. Before DATA is handed off, its length and CRC-32C MUST be
checked against an entry from the committed inline list or from a page verified against the committed root. An entry
recomputed from the bytes being sent proves nothing. If the stored list turns out to be damaged, the transfer fails; the
application offers the object again under a new ID.

**Recovery.** The recovery list is not stored and no space is reserved for it. There is one *job* per transfer incarnation,
shared by both kinds of request:

- The job is one pass over the source in bounded steps. It checks the source identity, the length and the whole SHA-256. From **the
  same octets in memory** it computes the chunk digests, and keeps the tree above them, or the part of the tree that
  it has memory for. Any mismatch is SOURCE_CHANGED. Only after the whole pass do RECOVERY_MANIFEST and SHA-256 pages become eligible.
- A page is calculated when it is due: read its chunks again, hash them, and compare the result with the kept tree **before**
  handoff. A mismatch is SOURCE_CHANGED and nothing is sent. Never build a new root from what was read.
- After a restart, requests from the wire may start one new pass for that incarnation. It must again match the
  committed whole SHA-256. The recovery list depends only on the source octets, C and B, so the same source gives the same
  list and a changed source gives none. Nothing about the list needs to be saved.
- A retryable failure pauses the job. Only the application can resume it; a message never does.
- The sender MUST bound the memory for the job and state it in its estimate (STORAGE_AND_RESOURCES.md section 3.2). It MAY keep pages it has
  calculated, in memory or temporary storage, and drop them at any time. It compares them with the tree before each use.

The receiver gets no sign that a pass is running, and a pass reads the whole source. A receiver's deadline in WAIT_RECOVERY
is therefore a separate setting. It has to allow for one read of L octets at the slowest supported sender (for 100 GiB, tens
of minutes), and the sender reports the progress of the pass to its own application.

### 6.2 Receiving

Acceptance commits the manifest, the destination, the settings of section 6.5, an empty V and phase RECEIVING. It does not wait for any page.

- **Pages stay.** A verified CRC-32C page is written to the engine's own storage and kept until the whole-object check has
  matched or a recovery list has been accepted. Only one page needs to be in memory. Any genuine page may be kept, whether or not it was requested or
  covers selected chunks: together they are never larger than the reserved space.
- **Reading a page back.** Before use, show that it is the page that was verified for that index of this transfer, for example with a
  stored copy of its leaf digest. If it is damaged or absent, request it again. Pages need no flush.
- **Requests.** Request a page if it is not stored and covers a selected missing chunk. Request a chunk if it is selected
  and missing and its entry is available from the inline list or a stored page. Nothing else is requested.
- **DATA.** Accept it if the chunk is missing, its entry is available and the CRC-32C matches, whatever is selected now: DATA carries no request number, so
  late answers look like any other. Otherwise drop it without buffering. A chunk in V or W is never overwritten.
- **Checkpoints.** An accepted chunk is written and joins W. When the octets in W reach the *checkpoint interval*, when nothing is
  missing any more, before a clean close, and when the application asks for it, make a checkpoint: flush the payload, and only
  after that succeeds record the chunks as saved. An interval of one octet saves every chunk by itself.
- **Status** shows saved and unsaved chunks separately. Unsaved chunks are never described as durable.
- **Progress for deadlines.** A newly accepted chunk, a finished recovery page (section 6.3) and a forward phase change count. The arrival of a
  page, duplicates and invalid input do not.
- **Completion.** When V covers N, run the whole-object SHA-256 (VERIFY_NORMAL). A match commits HELD or VERIFIED (section 6.5). A
  mismatch commits WAIT_RECOVERY.

**Pacing belongs to the application.** It chooses how many chunks to ask for and when to repeat a request. The engine does not count what
is in flight, and one 64 KiB REQUEST can ask for 34 GB. A library SHOULD offer a small rolling window as its default. The
engine's own limits cover what it holds: frames, pages, W and pending work.

**Selection.** The application may change it at any time, at no cost: nothing is thrown away and nothing blocks the next page. It must
eventually select every missing chunk. Requesting roughly in order keeps the number of gaps small, which is what a crash costs (section 6.4).

### 6.3 Recovery

1. In WAIT_RECOVERY, retry sends REQUEST_RECOVERY. The first valid RECOVERY_MANIFEST commits its tag, its list or root and phase REPAIR
   in one step. The CRC-32C pages may now be deleted.
2. REPAIR goes through the SHA-256 pages **in order, one at a time**. An inline list is one page that is always there. For each page:
   - request it until it arrives, **even when no chunk is missing**, and verify it;
   - hash the stored bytes of its chunks that are in V or W. Every mismatch becomes missing. This is local work and MUST resume by itself;
   - request the page's missing chunks. Accept DATA only for a missing chunk of this page, and only if its SHA-256 matches.
   - When none of its chunks is missing, go to the next page.

   A receiver MAY request a limited number of the following pages early and keep them until their turn. They are still used in order. On a slow
   link with small messages this is what makes recovery practical.
3. After the last page, make a checkpoint and run the whole-object SHA-256 (VERIFY_REPAIR). A match commits HELD or VERIFIED. A
   mismatch fails with INTEGRITY_INCONSISTENCY. There is one recovery phase per transfer.

The selection does not apply in REPAIR. A chunk that is found wrong MUST be removed from V durably before it is written, by the rule
in section 6.4. Where recovery stands is not saved: **after a restart it starts again at the first page**, with V as it was saved.

From the moment the recovery list is accepted, the SHA-256 entry alone decides; the CRC-32C list is not consulted again. This
changes a Draft 2 outcome: a chunk that matches its SHA-256 but not its CRC-32C is accepted, where Draft 2 failed the
transfer.

A RECOVERY_MANIFEST has these effects. "Valid" means that its length and its tag are right for this transfer.

| Phase | Valid, same as accepted | Valid, different | Invalid |
|---|---|---|---|
| WAIT_RECOVERY | (none accepted yet) commit it and enter REPAIR | | Ignore |
| REPAIR, VERIFY_REPAIR | Ignore, keep all progress | Fail with RECOVERY_CONFLICT | Ignore |
| Any other phase, or closed | Ignore | Ignore | Ignore |

A transfer paused for resources or I/O MAY ignore it in every case.

### 6.4 Restart, and any storage step that fails

One procedure covers a restart, a failed write, a failed flush, and a commit whose outcome is unclear.

1. **Close the transfer** and forget everything volatile, including W. While it is closed, input is ignored, nothing is handed off,
   and status shows no progress.
2. **Read the lifecycle record.** If it is unreadable, the transfer stays closed (below).
3. **Read V.** Any part of it that is damaged counts as missing.
4. **Apply the crash rule,** in memory only: every chunk in V that has an octet at most R octets away from an octet of a missing chunk
   becomes missing too. If the adapter declares *no bound* and any chunk is missing, V becomes empty.
5. **Reopen.** RECEIVING, WAIT_RECOVERY, REPAIR, HELD and the terminal states are recorded. The two verification phases are not: with
   nothing missing, RECEIVING verifies again, and REPAIR checks its pages again.

No payload is read and nothing is written. Then two rules hold at all times:

- **Payload before record.** A chunk is recorded as saved only after a payload flush that covers it has succeeded.
- **Removal before write.** Payload is written only to a chunk that **no** progress record that could still be read claims. So after a
  restart, a failed step or a mismatch in REPAIR, the smaller V is saved as a whole, successfully, before the next payload write. If that
  fails, start again at step 1.

**Why this is enough.** Every write goes to a missing chunk. If it is interrupted or fails, it can damage that chunk and what lies within R of
it. The chunk was not recorded as saved, so it is still missing after a restart, and the rule removes its neighbours. Chunks
further away were flushed earlier and nothing has touched them. If nothing is missing, no write was unfinished and nothing is
in doubt. A later flush does not repair an earlier failed one, but nothing relies on that: the chunks in question are received and written again.

**What it costs.** At most the checkpoint interval plus one chunk, plus ⌈R / C⌉ chunks on each side of every gap. Restarts without a payload
write in between cost nothing further, because step 4 writes nothing. With many scattered gaps much more can be lost: if every
second chunk is missing, everything received is. [DESIGN.md section 3.7](DESIGN.md#37-chunks-in-doubt-after-a-crash) has figures.

**The lifecycle record** holds the facts that decide what the engine may do: key, manifest and incarnation, settings, phase, the accepted recovery
list or root with its tag, and terminal decisions.

- If it cannot be read, the transfer stays closed with a storage error. The engine sends, writes and deletes nothing for it, and MUST NOT use an older
  record, guess, or accept the same key again. The application may retry the read or dispose of the transfer
  (STORAGE_AND_RESOURCES.md section 6.3).
- The same holds for a sender's record.
- A decision has effects outside the engine only once it is **known to be durable**. A record that is merely readable after a restart or an unclear
  commit may still disappear in a power loss. So commit it once more, or have the store guarantee that what it returns is durable, before sending a
  COMPLETE, a COMPLETE_ACK or a request under a recovery list, or reporting a terminal state.

**Only the whole-object SHA-256 leads to HELD or VERIFIED.** Passing every CRC-32C or every chunk digest MUST NOT replace it.

### 6.5 Completion

COMPLETE states that the receiving side holds the verified object **durably**: it survives a power loss. From HELD or VERIFIED on, the engine never
writes, reads, renames, moves or deletes the object. It belongs to the application, which supplied the place for it.

The application chooses at acceptance, and the choice is part of the lifecycle record:

| Setting | After the whole-object check matches | Allowed if |
|---|---|---|
| Complete at once | Commit VERIFIED, report it, send COMPLETE | The destination and the engine's records survive a power loss, and the application guarantees that the file's name does too |
| **Hold COMPLETE** | Commit HELD and report it. COMPLETE waits until the application confirms | Always. Required for a memory destination and any storage that does not survive a power loss |

- **Confirming** names the transfer incarnation. It means: "I hold this object durably." The engine commits VERIFIED, then sends COMPLETE. Confirming
  again changes nothing.
- **After a restart** a held transfer is reported as held again. The engine asks nothing and checks nothing. The application looks at its own files and records,
  finishes what it was doing, and confirms.
- **Giving up.** Cancellation or expiry in HELD commits ABANDONED. No COMPLETE is ever sent, and the application's file is untouched. A confirmation that arrives
  later returns "too late, the sender was not told".
- **Before HELD or VERIFIED is committed** the engine MUST NOT report success, send COMPLETE or answer an offer with COMPLETE.
- **A lost COMPLETE** is repeated from the VERIFIED record, also after a restart. An engine whose records are only in memory cannot do that: after a
  restart the sender's next offer looks new, and the application must recognize the object itself. The library reports this mode as not resumable.

Failure and cancellation never delete or change the application's file, in any state.

### 6.6 Duplicates, delay and movement between transports

- Every message is safe to repeat. Late DATA for a missing chunk is judged by the governing list.
- Cancellation, expiry and failure stay local, with no wire message. Draft 2's paused and restoring rules apply to
  PAGE as they do to DATA.
- A transfer can move between transports, or use several at once, because no message depends on connection, order or
  arrival path. Coordinating transports is the application's job and is not specified here.

### 6.7 When a transfer is certain to finish

If all of these hold until the deadline, the transfer completes or fails explicitly:

- the application keeps pulling output for every transfer, running local work and retrying what is outstanding, on both sides,
  and it eventually selects every missing chunk;
- for each outstanding need, a request sent and the response it causes are eventually both delivered intact. This covers
  offers, both kinds of page, chunks, the recovery manifest, COMPLETE and its acknowledgement;
- the application confirms or abandons a held transfer, and resumes or abandons what is paused;
- the source is unchanged, storage and resources remain available, and the lifecycle record stays readable;
- restarts, failed storage steps and other damage are finite in number, and each local job can finish between them.

**Why.** Requests are never refused and nothing waits for ever (6.1). A stored page stays, so each page is fetched once. Then each accepted chunk
leaves one fewer missing, and each recovery page is finished once. Only a restart or a failure adds missing chunks, and there are finitely many of those.

Restarts that keep coming before the next checkpoint can prevent progress. With an adapter that declares *no bound*, a transfer finishes
only if it runs once without an interruption.

## 7. Boundary examples

At B = 65,536 and C = 65,496:

| N | CRC-32C list | SHA-256 list |
|---:|---|---|
| 2,046 | Inline, 8,296-octet MANIFEST | Inline, exactly 65,536 octets |
| 2,047 | Inline | Paged: d = 1, E = 2,045, P = 2 |
| 16,356 | Inline, exactly 65,536 octets | Paged |
| 16,357 | Paged: 144-octet MANIFEST, d = 0, E = 16,373, P = 1 | Paged |
| 16,374 | Paged: d = 1, E = 16,365, P = 2 | Paged |

The smallest budgets at which each form is possible:

| B | First possible | Example |
|---:|---|---|
| 112 | Empty object | |
| 116 | One chunk, up to 76 octets | |
| 120 | Paged SHA-256 list | N = 2: d = 0, E = 2, P = 1. Its PAGE is 105 octets, the smallest for this kind |
| 233 | Paged CRC-32C list | N = 31: CRC-32C d = 0, E = 48, P = 1; SHA-256 d = 4, E = 2, P = 16 |
| 1,024 | Practical size for large files | See [the cost tables](DESIGN.md#5-costs) |

A paged MANIFEST is 144 octets, but no transfer with B from 144 to 232 can use one. At B = 144, paging the CRC-32C list
needs N ≥ 9 while recovery allows at most 4 chunks. At B = 232 the figures are 31 and 16. These are required rejection
tests. The smallest CRC-32C PAGE is 109 octets (B = 265, N = 57, second page).
