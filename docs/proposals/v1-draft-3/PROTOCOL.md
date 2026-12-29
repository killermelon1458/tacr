# Proposed V1 Draft 3: wire format and lifecycle

> **PROPOSED DRAFT 3. NOT APPROVED FOR IMPLEMENTATION.** The active specification is still
> [V1 Draft 2](../../../spec/v1/README.md). The Python and Kotlin libraries implement Draft 2, not this text.

The capitalized terms have their RFC 2119 / RFC 8174 meanings, as they would apply if this text were adopted.
Anything not mentioned here stays as Draft 2 specifies it. Reasons and alternatives are in [DESIGN.md](DESIGN.md);
storage, limits and estimates are in [STORAGE_AND_RESOURCES.md](STORAGE_AND_RESOURCES.md).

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
| V | The set of validated chunks. Unchanged from Draft 2. |
| K | The set of recovery pages whose chunks have been *checked* against stored bytes (section 6.3). |

## 2. Conventions and integers

Draft 2's envelope, byte order, CRC-32C, SHA-256 and "one frame per input" rules are unchanged. The version octet
stays `01`.

- L is u64 and MUST satisfy `L ≤ 2^61 − 1`, the largest octet count whose bit length SHA-256 can encode.
- C and B are u32. Chunk indexes, page indexes and request starts are u64.
- N and P never exceed `2^61 − 1`, so every valid value fits a signed 64-bit integer. A decoder without unsigned
  64-bit arithmetic MUST reject a u64 whose top bit is set before using it.
- Use division forms that cannot overflow, such as `n = L//C + (1 if L%C else 0)`. Never compute `(L + C − 1)//C`,
  or `index * C` before checking `index < N`.
- Every length below is derived, not carried. There is exactly one valid encoding of each message.

### 2.1 Domain separation

The SHA-256 prefix changes from `TACR-V1-SHA256` + NUL to the 11 octets **`TACR-V1-D3` + NUL**. A Draft 2 peer
therefore fails the tag check on a Draft 3 MANIFEST, and the reverse, so mismatched builds fail at the first
message without a handshake. Freezing V1 does not require another change to this string.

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

The two are independent. Many transfers have an inline CRC-32C list and a paged recovery list.

### 3.3 Page geometry

Let w be the entry width (4 or 32). For d = 0, 1, 2, … compute:

```
E(d) = (B − 41 − 32·d) // w        stop: no layout exists if the numerator is below w
P(d) = ceil(N / E(d))
```

Use the **smallest d with P(d) ≤ 2^d**. Then E = E(d) and P = P(d). The loop ends within 62 steps for any valid N.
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
the exact length before hashing.

An invalid message causes no state change, reply or deadline extension.

## 6. Lifecycle

The states, terminal rules, offer handles, completion handshake and expiry rules of Draft 2 stand except as below.
SCAN_RECOVERY is removed: scanning becomes part of REPAIR.

### 6.1 Sender

| State | Input | Effect |
|---|---|---|
| PREPARING | Local work | One pass over the source computes the whole SHA-256, the chunk CRC-32Cs and the CRC tree. Commit the source binding, manifest and M before OFFERED. |
| OFFERED | REQUEST, target 0 | Mark chunks pending. |
| OFFERED | REQUEST, target 1 | Mark CRC-32C pages pending. |
| OFFERED | REQUEST_RECOVERY | Send RECOVERY_MANIFEST, generating the SHA-256 list first if needed. |
| OFFERED | REQUEST, target 2 | Mark SHA-256 pages pending. Generate the list first if it is not available, for example after a restart. |
| OFFERED | COMPLETE | Commit SENT_COMPLETE, drop pending work, send COMPLETE_ACK. |

- **Lists may live on disk or be regenerated.** The sender need not keep either list in memory. Regenerated entries
  MUST reproduce the committed root; otherwise fail with SOURCE_CHANGED.
- **Recovery generation** is one coalesced pass that checks length, every CRC-32C and the whole SHA-256, as in
  Draft 2. Send nothing from the list until the pass succeeds.
- **Bounded pending work.** A sender MAY ignore the part of a request that exceeds its pending-work limit. It MUST be
  able to hold at least one full request frame (8(B − 41) items) per active transfer and MUST NOT drop an item already
  marked. The receiver's normal retry recovers the rest.
- **Fairness.** MANIFEST, RECOVERY_MANIFEST, PAGE and DATA are separate classes. Each continuously pending class,
  and each continuously pending item within a class, is handed off within finitely many pulls.

### 6.2 Receiving

Acceptance commits the manifest, the destination reservation, an empty V and phase RECEIVING. It does not wait for
any page.

- **Pages.** Accept a kind 1 PAGE in RECEIVING only. If it is already held, ignore it. If it is invalid, drop it and
  request it again later. Two different valid pages for one index cannot exist short of a SHA-256 collision, so there
  is no page-conflict state.
- **Requesting chunks.** A chunk is *requestable* when it is missing and its CRC-32C entry is available (inline list
  or held page). At handoff, intersect the selection with the requestable set. DATA for a chunk whose page is not held
  is discarded without buffering.
- **Interleaving.** Chunks of held pages may be requested, received and validated while other pages are still missing.
  A receiver can finish a transfer holding one page at a time.
- **Pages are a cache.** A receiver MAY drop any page and request it again. It MUST be able to hold one page, and MUST
  keep a page while chunks it covers are in its current selection. Pages need no durability barrier, but a page read
  back from storage MUST be verified against the root again before use.
- **Progress.** Receiving a page is not committed progress and does not extend deadlines. Only validated chunks,
  newly checked recovery pages and phase changes count.
- **Completion.** When V covers N, run the whole-object SHA-256 check exactly as in Draft 2. A match commits VERIFIED.
  A mismatch commits WAIT_RECOVERY.

The default policy requests the pages covering the lowest missing chunks, then those chunks, and asks for the next
page early enough to avoid an idle round trip. Applications may choose other windows. Every missing item must
eventually be requested.

### 6.3 Recovery

1. In WAIT_RECOVERY, retry sends REQUEST_RECOVERY. The first valid RECOVERY_MANIFEST commits its tag, its list or
   root, an empty K and phase REPAIR together. An inline list is treated as one page that is already held.
2. In REPAIR, request SHA-256 pages that are unchecked, or that cover missing chunks and are not held.
3. **Check** each held page that is not in K: hash the stored bytes of its chunks that are in V, clear V for every
   mismatch, make the clears durable, then add the page to K (or publish both atomically). This is local work. It
   MUST resume by itself after a restart, because no message would trigger it again.
4. A chunk is requestable in REPAIR when it is missing, its page is in K and that page is held. Accept its DATA only
   if the SHA-256 matches. Other chunks can be repaired while pages are still arriving.
5. When K covers all pages and V covers N, run the whole-object check (VERIFY_REPAIR). A match commits VERIFIED. A
   mismatch is INTEGRITY_INCONSISTENCY. There is one recovery phase per transfer.

In REPAIR the SHA-256 entry alone decides; the CRC-32C list is not consulted. Draft 2 also required the CRC-32C to
match. That would force both lists to be available at once, and the final SHA-256 still decides the outcome.

*Optional shortcut.* A verified proof contains authenticated digests of neighbouring subtrees. If the receiver's
stored bytes reproduce such a digest, every page under it MAY be added to K without being requested. One damaged
chunk can then be located with about log2(P) pages instead of P.

A different valid RECOVERY_MANIFEST after the first is RECOVERY_CONFLICT, as in Draft 2.

### 6.4 Restart and resume

V, K, the phase, the manifest and the recovery tag with its list or root are durable. Pages, pending requests and the
sender's caches may be lost at any time. For chunks whose stored bytes are uncertain after an unclean stop:

| Phase | Action before resuming |
|---|---|
| RECEIVING | Recheck against the CRC-32C entry if available; otherwise clear V for that chunk. |
| VERIFY_NORMAL | Continue. The whole-object check reads every byte, and a mismatch enters recovery. |
| WAIT_RECOVERY | Nothing. Every page will be checked. |
| REPAIR | Remove the affected pages from K. They are checked again. |
| VERIFY_REPAIR | If any page is affected, remove it from K and return to REPAIR. |

An adapter that cannot bound the damage of an interrupted write SHOULD keep CRC-32C pages on disk; otherwise a crash
while RECEIVING clears all progress on a paged transfer.

### 6.5 Duplicates, delay, cancellation and failure

- Every message is safe to repeat. Late DATA for a missing chunk is judged by the current phase's list.
- Cancellation, expiry and failure stay local, with no wire message. Draft 2's paused and restoring rules apply to
  PAGE as they do to DATA.
- A transfer can move between transports, or use several at once, because no message depends on connection, order or
  arrival path. Coordinating transports is the application's job and is not specified here.
- Eventual completion needs Draft 2's conditions plus one more: each needed page is eventually delivered while its
  chunks are still missing.

## 7. Boundary examples

At B = 65,536 and C = 65,496:

| N | CRC-32C list | SHA-256 list |
|---:|---|---|
| 2,046 | Inline, 8,296-octet MANIFEST | Inline, exactly 65,536 octets |
| 2,047 | Inline | Paged: d = 1, E = 2,045, P = 2 |
| 16,356 | Inline, exactly 65,536 octets | Paged |
| 16,357 | Paged: 144-octet MANIFEST, d = 0, E = 16,373, P = 1 | Paged |
| 16,374 | Paged: d = 1, E = 16,365, P = 2 | Paged |

| Smallest useful B | Why |
|---:|---|
| 112 | Empty object only |
| 116 | One chunk of up to 76 octets |
| 144 | First size that can carry a paged offer |
| 1,024 | First practical size for large files; see [the cost tables](DESIGN.md#5-costs) |
