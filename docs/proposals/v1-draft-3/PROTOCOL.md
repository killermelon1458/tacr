# Proposed V1 Draft 3: wire format and lifecycle

> **PROPOSED DRAFT 3. NOT APPROVED FOR IMPLEMENTATION.** The active specification is still
> [V1 Draft 2](../../../spec/v1/README.md). The Python and Kotlin libraries implement Draft 2, not this text.

The capitalized terms have their RFC 2119 / RFC 8174 meanings, as they would apply if this text were adopted.
Anything not mentioned here stays as Draft 2 specifies it; [AUDIT_RESOLUTION.md](AUDIT_RESOLUTION.md#2-inherited-draft-2-rules)
lists what happens to each Draft 2 rule. Reasons and alternatives are in [DESIGN.md](DESIGN.md). Storage, publication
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
| Held page | A page verified against the accepted root and currently available to the receiver. |
| V | The set of validated chunks. A chunk is in V only while its durable bytes are known to pass the governing list. |
| K | The set of recovery pages that have been *checked*: every chunk of the page that is in V has stored bytes matching its SHA-256. |
| Governing list | The CRC-32C list, except in REPAIR and VERIFY_REPAIR, where it is the SHA-256 list. |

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

The body is either N SHA-256 digests (inline) or the kind 2 root (paged), followed by the tag.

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

A MANIFEST for a known key is classified as identical or conflicting before any quota for new offers is applied.

An invalid message causes no state change, reply or deadline extension.

## 6. Lifecycle

The states, terminal rules, offer handles, completion handshake and expiry rules of Draft 2 stand except as below.
SCAN_RECOVERY is removed: scanning becomes part of REPAIR. PUBLISHING is new: the object has passed its whole-object
check but its durable hand-over is not finished.

```
RECEIVING → VERIFY_NORMAL ─match→ PUBLISHING → VERIFIED → CONFIRMED
                  └─mismatch→ WAIT_RECOVERY → REPAIR → VERIFY_REPAIR ─match→ PUBLISHING
```

### 6.1 Sender

| State | Input | Effect |
|---|---|---|
| PREPARING | Local work | One pass over the source computes the whole SHA-256, the chunk CRC-32Cs and the CRC tree. Reserve the resources below. Commit the source binding, the manifest, M and the ordinary list before OFFERED. |
| OFFERED | REQUEST, target 0 or 1 | Mark every requested chunk or page pending. |
| OFFERED | REQUEST, target 2 | Mark every requested page pending and start the recovery job if it has not run. |
| OFFERED | REQUEST_RECOVERY | Mark RECOVERY_MANIFEST pending and start the recovery job if it has not run. |
| OFFERED | COMPLETE | Commit SENT_COMPLETE, stop the job, drop pending work, then send COMPLETE_ACK. |

**Admission of requests.** The sender MUST have room to mark every chunk and every page of both lists as pending: one
bit each, reserved before OFFERED. A valid request that reaches an OFFERED, unpaused transfer is therefore always
admitted in full. Repeats coalesce. The set may live in storage, be allocated as it is touched, and be lost in a
restart. A sender that cannot reserve it MUST refuse to prepare the transfer.

**Service.** MANIFEST, RECOVERY_MANIFEST, CRC-32C pages, SHA-256 pages and DATA are five classes. Serve the classes that
have eligible work in rotation. Within a class, continue after the last item served and wrap around. An item in a class
of m items is then handed off within 5·m pulls of becoming eligible, whatever else is requested or repeated. This is a
bound on pulls, not on time: unlimited replayed requests can still delay a transfer past its deadline.

**Handoff.** Before handing off any item, recheck the transfer's incarnation and phase and that the item is still
pending. Clear the bit only at handoff.

**Ordinary list.** Keep the list and its tree, in memory or on disk, until leaving OFFERED. Before DATA is handed off,
its length and CRC-32C MUST be checked against an entry from the committed inline list or from a page verified against
the committed root. An entry recomputed from the bytes being sent proves nothing. If the stored list is damaged, the
transfer pauses. The application may resume it, which allows one full rebuild that MUST reproduce the committed root and
whole SHA-256.

**Recovery job.** There is one job per transfer incarnation, shared by both kinds of request:

- It is a single pass in bounded steps that checks the source identity, length, every CRC-32C and the whole SHA-256. Any
  mismatch is SOURCE_CHANGED.
- RECOVERY_MANIFEST and SHA-256 pages become eligible only when the whole pass has succeeded.
- The result, meaning the list and its tree, is kept until leaving OFFERED. Space for it is reserved before OFFERED.
- After a restart without the stored result, the next request may start one new pass. The source is checked against the
  same manifest, so the list is the same.
- A retryable failure pauses the job. Only the application can resume it; a message never does.

### 6.2 Receiving

Acceptance commits the manifest, the destination reservation, an empty V and phase RECEIVING. It does not wait for
any page.

- **Requestable chunks.** A chunk is *requestable* when it is missing and its CRC-32C entry is available, from the
  inline list or a held page. At handoff, intersect the selection with the requestable set. DATA for a chunk whose page
  is not held is discarded without buffering.
- **Accepting pages.** Accept a kind 1 PAGE in RECEIVING only. Ignore a page that is already held or has no missing
  chunk. Drop an invalid page and request it again later.
- **Interleaving.** Chunks of held pages may be requested, received and validated while other pages are still missing.
  A receiver can finish a transfer holding one page at a time.
- **Productive pages.** Pages are a cache, but a held page MUST NOT be dropped until one of these is true:
  - the page has no work left;
  - a chunk it covers was validated, or the page was added to K, since it became held;
  - the governing list changed, or the transfer became terminal or restarted.

  A newly arrived page never displaces a page that does not meet this rule. Any page dropped with work left is requested
  again later. Changing the application's selection does not release a page.
- **Reloading.** Pages need no durability barrier. A page read back from storage MUST be verified against the root again.
- **Progress.** Only validated chunks, newly checked recovery pages and forward phase changes count as committed
  progress. Receiving a page does not extend a deadline.
- **Completion.** When V covers N, commit VERIFY_NORMAL and run the whole-object SHA-256. Both steps are local work and
  MUST resume by themselves after an interruption. A match commits PUBLISHING. A mismatch commits WAIT_RECOVERY.

The default policy requests the pages covering the lowest missing chunks, then those chunks. With room for two or more
pages it asks for the next one early, to avoid an idle round trip. The application may choose another order. Every
missing item must eventually be requested.

### 6.3 Recovery

1. In WAIT_RECOVERY, retry sends REQUEST_RECOVERY. The first valid RECOVERY_MANIFEST commits its tag, its list or
   root, an empty K and phase REPAIR in one step. An inline list is treated as one page that is always held.
2. In REPAIR, request every SHA-256 page that is not in K, **even when no chunk is missing**, and every page that covers
   a missing chunk. The rules for productive pages apply. Both obligations are retried until met.
3. **Check** each held page that is not in K: hash the stored bytes of its chunks that are in V. Then, in one commit,
   clear V for every mismatch and add the page to K. This is local work and MUST resume by itself after a restart,
   because no message would trigger it again.
4. A chunk is requestable in REPAIR when it is missing, its page is in K and that page is held. Accept its DATA only
   if the SHA-256 matches. DATA sent before recovery is judged the same way, even if its CRC-32C is right.
5. When K covers all pages **and** V covers N, commit VERIFY_REPAIR and run the whole-object check. A match commits
   PUBLISHING. A mismatch fails with INTEGRITY_INCONSISTENCY. There is one recovery phase per transfer.

In REPAIR the SHA-256 entry alone decides; the CRC-32C list is not consulted. This changes a Draft 2 outcome: a chunk
that matches its SHA-256 but not its CRC-32C is accepted, where Draft 2 failed the transfer.

A RECOVERY_MANIFEST has these effects. "Valid" means that its tag verifies for this transfer.

| Phase | Valid, same as accepted | Valid, different | Invalid tag |
|---|---|---|---|
| WAIT_RECOVERY | (none accepted yet) commit it and enter REPAIR | | Ignore |
| REPAIR, VERIFY_REPAIR | Ignore, keep all progress | Fail with RECOVERY_CONFLICT | Ignore |
| Any other phase, or restoring | Ignore | Ignore | Ignore |

A transfer paused for resources or I/O MAY ignore it in every case.

### 6.4 Restore after an unclean stop or a failed write

This applies after a restart and after a failed write in a live process. A chunk is *uncertain* if its stored bytes may
have changed since they were validated. If the storage adapter cannot say which chunks those are, every chunk in V is
uncertain.

1. **Close the transfer.** It is *restoring*: input is ignored, nothing is handed off, and status reports no validated
   count, only that a restore is in progress.
2. **Reach stable storage.** Finish or abandon outstanding writes, and read from durable state, so that a cache cannot
   hide a damaged write.
3. **Resolve every uncertain chunk.** Recheck its bytes against the governing list if its entry is at hand (an inline
   list, or a retained page verified again). Clear V for a mismatch **and for every chunk that cannot be rechecked**. In
   VERIFY_NORMAL and PUBLISHING, a matching whole-object SHA-256 also proves every chunk.
4. **Resolve K.** Remove each page that covers a chunk cleared in step 3.
5. **Choose the phase:**

   | Phase before | After |
   |---|---|
   | RECEIVING, WAIT_RECOVERY, REPAIR | Unchanged. Missing chunks are allowed in all three |
   | VERIFY_NORMAL | RECEIVING if a chunk is missing, otherwise unchanged |
   | VERIFY_REPAIR | REPAIR if a chunk is missing or a page is not in K, otherwise unchanged |
   | PUBLISHING | Unchanged if the object is proven intact; otherwise FAILED with a storage error |

6. **Commit V, K and the phase together, durably.** Only then reopen the transfer.

An interruption or a failed commit leaves the transfer restoring, and the procedure starts again from step 1. A cleared
bit is set again only by newly received DATA. A cached page never sets one. A recovery that has begun is never undone.

If the adapter cannot bound damage and no pages were retained, an unclean stop clears all progress on a paged transfer.
An adapter like that SHOULD keep its CRC-32C pages on disk (6.6 MB for 100 GiB at 64 KiB messages).

V, K, the phase, the manifest, and the recovery tag with its list or root are durable. Held pages, pending requests and
the sender's pending set may be lost at any time.

### 6.5 Publishing and completion

COMPLETE states that the receiving side holds the verified object **durably**. In PUBLISHING the receiver performs the
hand-over described in [STORAGE_AND_RESOURCES.md section 5](STORAGE_AND_RESOURCES.md#5-publishing-the-result). It
commits VERIFIED only when that has finished, including every required barrier. Before that commit it MUST NOT report
success, send COMPLETE or answer an offer with COMPLETE.

PUBLISHING accepts no DATA, pages or lists, and ignores offers. It is local work that MUST resume by itself after a
restart and MUST repeat any barrier whose completion is not recorded. If the application itself takes the object, the
transfer waits in PUBLISHING until the application confirms that it holds the object durably.

A receiver whose storage cannot meet the promise MUST refuse a request for engine-guaranteed durability when the
transfer is accepted. It MUST NOT send a weaker COMPLETE.

Cancellation and expiry in PUBLISHING are decided by one question, answered under the transfer's own lock: is the
object already visible under its final name?

- **No**, which includes an application hand-over that is not confirmed: commit ABANDONED and remove the engine's copy.
- **Yes:** it cannot be taken back. Finish the barriers and commit VERIFIED. If they keep failing, the application may
  still abandon the transfer. The status then says that the output exists but was not confirmed durable. No COMPLETE is
  sent and the engine does not delete the output.

### 6.6 Duplicates, delay and movement between transports

- Every message is safe to repeat. Late DATA for a missing chunk is judged by the governing list.
- Cancellation, expiry and failure stay local, with no wire message. Draft 2's paused and restoring rules apply to
  PAGE as they do to DATA.
- A transfer can move between transports, or use several at once, because no message depends on connection, order or
  arrival path. Coordinating transports is the application's job and is not specified here.

### 6.7 When a transfer is certain to finish

If all of these hold until the deadline, every step above ends and the transfer completes or fails explicitly:

- the application keeps pulling output, running local work and retrying what is outstanding, on both sides;
- for each outstanding need, a request sent and the response it causes are eventually both delivered intact. This covers
  offers, both kinds of page, chunks, the recovery manifest, COMPLETE and its acknowledgement;
- the source is unchanged, and storage and resources remain available;
- restarts and damaging failures are finite in number.

Request admission cannot be refused and service is bounded (6.1). A held page stays until it yields progress (6.2), so a
response that arrives always finds its page. Each release of a page follows at least one newly validated chunk or
checked page, and both are finite in number.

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
