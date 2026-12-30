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
| V | The set of validated chunks. A chunk is in V only while its durable bytes are known to pass the governing list. In REPAIR, a chunk whose page is not in K yet may have been validated by its CRC-32C only. |
| U | The set of *uncertain* chunks: bytes are stored, but nothing proves that they are still good. U and V never overlap. A chunk in U counts as missing. |
| K | The set of recovery pages that have been *checked*: every chunk of the page that is in V has stored bytes matching its SHA-256. K only grows; damage to a progress record may forget pages, which are then checked again. |
| Governing list | The CRC-32C list until a recovery list is accepted, and the SHA-256 list from then on, in every later phase. |
| Selection | The chunks the application wants now. The default is every chunk. It decides what is *requested*, not what may arrive. |
| Sealed | From PUBLISHING on. The engine never writes a sealed object again, for any reason. |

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
| Restoring, or paused for I/O | Drop | Drop |
| PUBLISHING | No effect | No effect: the object has already passed, as in VERIFIED |
| VERIFIED, or confirmation expired | Schedule one COMPLETE | No effect |
| CONFIRMED | May schedule one COMPLETE | No effect |
| FAILED, ABANDONED | Drop | Drop |
| Lifecycle state unreadable (section 6.4) | Drop | Drop |
| Sender | Report a role collision | Report a role collision |

An invalid message causes no state change, reply or deadline extension.

## 6. Lifecycle

The states, terminal rules, offer handles, completion handshake and expiry rules of Draft 2 stand except as below.
SCAN_RECOVERY is removed: scanning becomes part of REPAIR. PUBLISHING is new: the object has passed its whole-object
check but its durable hand-over is not finished.

```
RECEIVING → VERIFY_NORMAL ─match→ PUBLISHING → VERIFIED → CONFIRMED
                  └─mismatch→ WAIT_RECOVERY → REPAIR → VERIFY_REPAIR ─match→ PUBLISHING
```

A restore can go back from a verification phase to RECEIVING or REPAIR (section 6.4). Nothing goes back from PUBLISHING: the
object is sealed.

### 6.1 Sender

| State | Input | Effect |
|---|---|---|
| PREPARING | Local work | One pass over the source computes the whole SHA-256, the chunk CRC-32Cs and the CRC tree. Reserve the resources below. Commit the source binding, the manifest, M and the ordinary list before OFFERED. |
| OFFERED | REQUEST, target 0 or 1 | Mark every requested chunk or page pending. |
| OFFERED | REQUEST, target 2 | Mark every requested page pending and start the recovery job if it has not run. |
| OFFERED | REQUEST_RECOVERY | Mark RECOVERY_MANIFEST pending and start the recovery job if it has not run. |
| OFFERED | COMPLETE | Commit SENT_COMPLETE, stop the job, drop pending work, then send COMPLETE_ACK. |

Cancellation, expiry and failure also stop the job and drop pending work.

**Admission of requests.** The sender MUST have room to mark every chunk and every page of both lists as pending: one
bit each, reserved before OFFERED. A valid request that reaches an OFFERED, unpaused transfer is therefore always
admitted in full. Repeats coalesce. The set may live in storage, be allocated as it is touched, and be lost in a
restart. A sender that cannot reserve it MUST refuse to prepare the transfer.

**Service.** MANIFEST, RECOVERY_MANIFEST, CRC-32C pages, SHA-256 pages and DATA are five classes. Serve the classes that
have eligible work in rotation. Within a class, continue after the last item served and wrap around. An item in a class
of m items is then handed off within 5·m pulls **of its own transfer** after becoming eligible, whatever else is requested or
repeated. An engine that hands out output for T active transfers through one call MUST also rotate over the transfers; the
bound is then 5·T·m calls. These bounds count pulls, not time: unlimited replayed requests can still delay a transfer past
its deadline.

**Handoff.** Before handing off any item, recheck the transfer's incarnation and phase and that the item is still
pending. Clear the bit only at handoff.

**Ordinary list.** Keep the list and its tree, in memory or on disk, until leaving OFFERED. Before DATA is handed off,
its length and CRC-32C MUST be checked against an entry from the committed inline list or from a page verified against
the committed root. An entry recomputed from the bytes being sent proves nothing. If the stored list is damaged, the
transfer pauses. The application may resume it, which allows one full rebuild that MUST reproduce the original inline
entries or root, and the whole SHA-256.

**Recovery job.** There is one job per transfer incarnation, shared by both kinds of request:

- It is a single pass in bounded steps that checks the source identity, length, every CRC-32C and the whole SHA-256. Any
  mismatch is SOURCE_CHANGED.
- When the whole pass has succeeded, commit the **recovery commitment** durably: the RECOVERY_MANIFEST tag, and the root of a
  paged list. Only then do RECOVERY_MANIFEST and SHA-256 pages become eligible.
- **Before each handoff**, check the inline list against the tag, or the page and its proof against the root. This applies to
  a stored, reloaded or rebuilt list alike. Never derive a new root or tag from a stored list.
- If that check fails, nothing is sent, the pending bits stay and the job pauses. The application may allow one new pass per
  resumption. It MUST reproduce the commitment; if it does not, the transfer fails and no other list is ever sent.
- The result, meaning the list and its tree, is kept until leaving OFFERED. Space for it is reserved before OFFERED.
- After a restart without a usable result, requests from the wire may start **one** new pass for that resumed incarnation. It
  MUST reproduce a commitment that was recorded.
- A retryable failure pauses the job. Only the application can resume it; a message never does.

The receiver gets no sign that a pass is running, and a pass reads the whole source. A receiver's deadline in WAIT_RECOVERY
is therefore a separate setting. It has to allow for one read of L octets at the slowest supported sender (for 100 GiB, tens
of minutes), and the sender reports the progress of the pass to its own application.

### 6.2 Receiving

Acceptance commits the manifest, the destination reservation, empty V and U, and phase RECEIVING. It does not wait for
any page.

- **Requestable chunks.** A chunk is *requestable* when it is selected, missing, not in U, and its entry is available from
  the inline list or a held page. DATA for a chunk whose page is not held is discarded without buffering.
- **Interleaving.** Chunks of held pages may be requested, received and validated while other pages are still missing.
  A receiver can finish a transfer holding one page at a time.
- **Validation.** Check the bytes, write them, flush, then commit the bit. If the write or the flush fails, the chunk stays
  missing and section 6.4 applies. A chunk in V is never overwritten.
- **Reloading.** Pages need no flush, so a power loss may remove stored pages. A page read back from storage MUST be
  verified against the root again.
- **Progress.** Only validated chunks, newly checked recovery pages and forward phase changes count as committed
  progress. Receiving a page does not extend a deadline.
- **Completion.** When V covers N, commit VERIFY_NORMAL and run the whole-object SHA-256. Both steps are local work and
  MUST resume by themselves after an interruption. A match commits PUBLISHING. A mismatch commits WAIT_RECOVERY.

**Which pages may stay.** Pages are a cache of limited size. These rules decide who gets a place:

1. A page *has work* if it belongs to the governing list and either covers a selected chunk that is missing or in U, or is
   a SHA-256 page that is not in K.
2. Request only pages that have work, and never more than there are free places. Ignore an arriving page that has no
   work, even if it is genuine and was once requested.
3. A held page *owes an answer* once chunks have been requested from it, until one of its chunks has been validated or
   rechecked, or the page was added to K, since it became held.
4. A held page that has work, or owes an answer, is not displaced by another page. Every other page may be dropped at once.
5. The application may give up a held page that has work only after the page has been *useful* since it became held: one of its
   chunks was validated or rechecked, or the page was added to K. Until then, only a changed selection frees it. The engine
   therefore does a page's local work (chunks in U, a page not in K) before the page can go.

**What the selection controls.** It is applied when a request is handed off: the request names only chunks selected at that
moment, with the one exception below. It is **not** applied when DATA arrives. DATA carries no request number, so an answer to
an old request looks like any other. Valid DATA for a missing chunk is accepted if its page is held (and, in REPAIR, in K), whatever
is selected now; otherwise it is dropped.

**Changing the selection.** The application may change it at any time. A page that loses its work and has not been asked
for anything is free immediately. For a page that owes an answer, the application chooses:

| Choice | Effect |
|---|---|
| **Finish** (default) | The page stays until it has answered. The engine reduces what it still wants from the page to **one** chunk and may repeat the request for that one. This is the only case in which it requests a chunk outside the current selection: at most one per held page |
| **Supersede** | The engine gives up what the page owed. The page is free at once unless it still has selected work. Answers already on their way are treated like any late DATA: kept if the rule above allows it, dropped if the page is gone. An application that keeps superseding can prevent all progress |

A library MUST document this choice as part of its selection call. No unselected chunk is requested in any other way.

**Outstanding requests.** The receiver MUST limit the chunk octets that are *outstanding*: requested, and neither received nor
given up. One 64 KiB REQUEST can ask for 34 GB.

- Count real chunk lengths; the last chunk may be shorter.
- A limit below one full chunk (below L, if there is only one chunk) could never request anything. Refuse it when the transfer is
  accepted or the limit is changed.
- A chunk is not requested again until the application calls for a retry. A retry repeats an outstanding chunk and does not
  count it twice.
- This limits what the receiver still waits for, **not what is in flight**. Answers to repeated or given-up requests still
  travel. Applications MUST bound their own transport queues.

The default policy selects everything, requests the pages covering the lowest missing chunks, then those chunks, and keeps
each page until its work is done. With room for two or more pages it asks for the next one early, to avoid an idle round
trip. Apart from retries, duplicates and restarts, no answer is wasted under this policy. The application may choose
another order. It must eventually select every missing chunk.

### 6.3 Recovery

1. In WAIT_RECOVERY, retry sends REQUEST_RECOVERY. The first valid RECOVERY_MANIFEST commits its tag, its list or
   root, an empty K and phase REPAIR in one step. An inline list is treated as one page that is always held.
2. In REPAIR, request every SHA-256 page that is not in K, **even when no chunk is missing**, and every page that covers
   a selected missing chunk. The rules of section 6.2 apply. Both obligations are retried until met.
3. **Check** each held page that is not in K: hash the stored bytes of its chunks that are in V. Then, in one commit,
   clear V for every mismatch and add the page to K. This is local work and MUST resume by itself after a restart,
   because no message would trigger it again.
4. A chunk is requestable in REPAIR when its page is also in K. Accept its DATA only if the SHA-256 matches. DATA sent before
   recovery is judged the same way, even if its CRC-32C is right. Before the page is in K, nothing is written and V does not
   change, even if the DATA is correct.
5. When K covers all pages **and** V covers N, commit VERIFY_REPAIR and run the whole-object check. A match commits
   PUBLISHING. A mismatch fails with INTEGRITY_INCONSISTENCY. There is one recovery phase per transfer.

From the moment the recovery list is accepted, the SHA-256 entry alone decides; the CRC-32C list is not consulted again. This
changes a Draft 2 outcome: a chunk that matches its SHA-256 but not its CRC-32C is accepted, where Draft 2 failed the
transfer.

A RECOVERY_MANIFEST has these effects. "Valid" means that its length and its tag are right for this transfer.

| Phase | Valid, same as accepted | Valid, different | Invalid |
|---|---|---|---|
| WAIT_RECOVERY | (none accepted yet) commit it and enter REPAIR | | Ignore |
| REPAIR, VERIFY_REPAIR | Ignore, keep all progress | Fail with RECOVERY_CONFLICT | Ignore |
| Any other phase, or restoring | Ignore | Ignore | Ignore |

A transfer paused for resources or I/O MAY ignore it in every case.

### 6.4 Restore after an unclean stop or a failed write

This applies after a restart, and in a live process after a failed write, a failed flush or a commit whose outcome is
unclear.

**The lifecycle state comes first.** These facts are *authoritative*: the manifest and incarnation, the phase, the accepted
recovery list or root with its tag, terminal decisions, what was published or offered, who owns which file, and what is reserved.
If the current ones cannot be read, the transfer stays closed with a storage error. The engine then sends, writes, deletes and
releases nothing, and it MUST NOT continue from an older record, guess, or accept the same key again. The application may retry the
read, or set the transfer aside (STORAGE_AND_RESOURCES.md section 6.1). Everything below assumes that they are intact.

**Which chunks are in doubt.** A chunk is *in doubt* if its stored bytes may have changed since they were validated. What an
adapter declares decides this (STORAGE_AND_RESOURCES.md section 5.1):

| Situation | In doubt |
|---|---|
| Damage evidence is kept | The chunks it names |
| No evidence, but no payload write or flush was outstanding, and the adapter declares *no damage without a write* | None |
| Otherwise | Every chunk in V |
| A damaged progress record, in addition | The chunks it covered |

Payload is written only in RECEIVING and REPAIR, so nothing is outstanding in the other phases.

**Procedure.** It writes no payload.

1. **Close the transfer.** It is *restoring*: input is ignored, nothing is handed off, and status reports no validated
   count, only that a restore is in progress.
2. **Reach stable storage.** Finish or abandon outstanding writes and flush. If the flush fails, stay closed.
3. **Choose the phase**, and move every chunk in doubt from V to U unless the phase is PUBLISHING. Nothing needs to be read or
   downloaded for this.

   | Phase before | No chunk in doubt | Some chunk in doubt |
   |---|---|---|
   | RECEIVING, WAIT_RECOVERY, REPAIR | Unchanged | Unchanged |
   | VERIFY_NORMAL | Unchanged | RECEIVING |
   | VERIFY_REPAIR | Unchanged | REPAIR |
   | PUBLISHING | Unchanged, without reading the object | The sealed rule below |

4. **Commit V, U and the phase together, durably.** Only then reopen the transfer and drop the damage evidence.

An interruption or a failed commit leaves the transfer restoring, and the procedure starts again from step 1. A recovery that
has begun is never undone.

**A sealed object in doubt** is only read, never written or reopened for repair:

- If the adapter has stable reads, compute the whole-object SHA-256 over stable bytes. A match lets publication continue. A
  mismatch fails the transfer with a storage error, and nothing is deleted.
- Otherwise pause. The application may confirm that it holds its own durable copy, checked against the whole-object SHA-256
  (section 6.5), or abandon the transfer.

**Only the whole-object SHA-256 leads to PUBLISHING.** Passing every CRC-32C or every chunk digest MUST NOT replace it. A
transfer that went back from a verification phase passes it again.

**Settling uncertain chunks.** After the restore, a chunk in U is local work as soon as its entry in the governing list is
available, from an inline list, a retained page or a page fetched because it covers U:

- Read the stored bytes and check them. If they fail, remove the chunk from U; it is now simply missing.
- If they pass, treat them **as if they had just arrived**: write them again, flush, and commit the move from U to V. The
  write may be skipped only if the bytes read were stable. Hold one chunk at a time, and write the checked bytes themselves.
- Do this before requesting the chunk. Only missing or bad bytes are requested from the sender.
- An interruption leaves the chunk in U, and it is checked again.
- This needs *exclusive use* of the destination (STORAGE_AND_RESOURCES.md section 5.1), as every payload write does.

**Stable bytes** are bytes known to be on durable storage. A read normally cannot show that: after a failed flush, a system
may keep returning bytes that it never wrote. So a check counts only if the adapter can read from stable storage, or if the
checked bytes are written again and flushed successfully.

A crash therefore costs a paged transfer no progress. It costs one local read, possibly one local write, and the pages:
6.6 MB for 100 GiB at 64 KiB messages if they were not kept.

V, U, K, the phase, the manifest, and the recovery tag with its list or root are durable. Held pages, requests, the selection
and the sender's pending set may be lost at any time.

### 6.5 Publishing and completion

COMPLETE states that the receiving side holds the verified object **durably**: it survives a power loss. In PUBLISHING the
receiver performs the hand-over described in
[STORAGE_AND_RESOURCES.md section 5](STORAGE_AND_RESOURCES.md#5-publishing-the-result). It commits VERIFIED only when that has
finished, including every required flush. Before that commit it MUST NOT report success, send COMPLETE or answer an offer
with COMPLETE.

PUBLISHING accepts no DATA, pages or lists. It is local work that MUST resume by itself after a restart. A flush whose
success is not recorded counts as failed (STORAGE_AND_RESOURCES.md section 5.3).

A receiver whose storage cannot meet the promise MUST refuse a request for engine-guaranteed durability when the
transfer is accepted. It MUST NOT send a weaker COMPLETE.

If the application takes the object itself, the transfer waits in PUBLISHING until the application confirms that it holds
the object durably. After a restart the engine MUST ask **before** it judges its own copy, because the application may have moved
the file away. The answer is *yes*, *no* or *pending*. *No* is definitive: the application has checked its own storage. Until it can
say so, it answers *pending*, and the engine waits.

**Cancellation and expiry in PUBLISHING** are decided under the transfer's own lock:

| Is there output? | Result |
|---|---|
| Certainly not: nothing was published, and the application has taken nothing | Commit ABANDONED and remove the engine's private copies |
| Yes, the published file is visible | It is not taken back. Finish the flush and commit VERIFIED. If it keeps failing, the application may still abandon the transfer, with the outcome "output exists, not confirmed durable" |
| It cannot be known: storage or ownership cannot be established, or the application's answer is pending | Commit ABANDONED with the outcome "output may exist" |

In the last two cases an abandonment deletes nothing. The engine's private copies stay, recorded and charged, until the
application disposes of them.

No abandoned transfer sends COMPLETE, and the engine never renames, replaces or deletes a file under the final name. A
confirmation that arrives after ABANDONED or FAILED changes nothing and returns "too late, the sender was not told".

**FAILED deletes nothing either**, unless the application asked for that when it accepted the transfer
(STORAGE_AND_RESOURCES.md section 5.5).

### 6.6 Duplicates, delay and movement between transports

- Every message is safe to repeat. Late DATA for a missing chunk is judged by the governing list.
- Cancellation, expiry and failure stay local, with no wire message. Draft 2's paused and restoring rules apply to
  PAGE as they do to DATA.
- A transfer can move between transports, or use several at once, because no message depends on connection, order or
  arrival path. Coordinating transports is the application's job and is not specified here.

### 6.7 When a transfer is certain to finish

If all of these hold until the deadline, every step above ends and the transfer completes or fails explicitly:

- the application keeps pulling output for every transfer, running local work and retrying what is outstanding, on both sides;
- for each outstanding need, a request sent and the response it causes are eventually both delivered intact. This covers
  offers, both kinds of page, chunks, the recovery manifest, COMPLETE and its acknowledgement;
- every chunk that is still missing or in U, and every recovery page that is not in K, *settles*. That means its page has work
  under a selection that then stays unchanged, or changes only with "finish", until the page has arrived and the item has been
  dealt with: by local work for a chunk in U or an unchecked page, and by one request and its answer for a missing chunk;
- the application eventually answers *yes* or *no* to a hand-over and confirms or abandons it, and it resumes or abandons what is
  paused;
- the source is unchanged, storage and resources remain available, and the lifecycle state stays readable;
- restarts, failed flushes and other damage are finite in number, and each local job can finish between them.

**Why.** Requests are never refused and service is bounded (6.1). A place is held only by a page that has work or owes an
answer. A page that has work offers local work or a requestable chunk, and a page that owes an answer repeats one request.
Under the delivery assumption each of them therefore yields a validated chunk, a settled chunk or a checked page. Between two
damaging events there are at most N, N and P of those. So every *useful* stay of a page makes progress, and there are
finitely many. A stay ends without being useful only when the application changes its selection first, which the third assumption
limits.

The fairness bounds of section 6.1 hold for items that stay eligible. This proves an end, not a good speed. An application
that changes pages after every answer can cause up to one full allowance of outstanding chunks to be sent for each chunk it
keeps.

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
