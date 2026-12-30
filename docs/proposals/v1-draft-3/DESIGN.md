# Draft 3 design: reasons, alternatives and costs

> **PROPOSED DRAFT 3. NOT APPROVED FOR IMPLEMENTATION.** Supports [PROTOCOL.md](PROTOCOL.md).

**Guiding policy:** recover reliably from ordinary interruptions, and pause or fail explicitly in extreme ones instead of guessing
([decision 0004](../../../decisions/0004-bounded-recovery-fail-closed.md)).

## 1. What limits Draft 2

Three messages must each hold something for every chunk: the CRC-32C list (4 octets per chunk), the SHA-256 recovery
list (32 octets) and the request bitmap (1 bit). The recovery list binds first. Draft 3 splits all three, so no
message grows with the object.

## 2. What the hashes do and do not protect

| Situation | What protects the transfer | Result |
|---|---|---|
| Accidental corruption in transit | Frame CRC-32C, then the page's root check or the chunk's CRC-32C | Item dropped and requested again |
| Page mixed up, stale or from another transfer | Root check at that exact index | Rejected, unless its content is identical |
| Sender's stored CRC-32C or recovery list was damaged | The sender checks each page or inline list against its committed root or tag before sending it, and never derives a new root from a stored list | The sender pauses, and the application may allow one new pass. No second, conflicting list is ever sent |
| Stored bytes change after they were verified | Damage evidence, then the whole-object SHA-256 | Repaired until the object is sealed. After that a pause or a storage failure, never a rewrite. Matching CRC-32Cs never overrule the whole digest |
| Source changed after the offer | CRC-32C check against the committed list before each DATA; full check in the recovery job; whole-object SHA-256 at the receiver | SOURCE_CHANGED, or a failure at the receiver. Never false success |
| Sender's list is consistent but wrong for the data | Sender's CRC check before each DATA; whole-object SHA-256 at the receiver | Explicit failure, never false success |
| Attacker can alter messages; offer not authenticated | **Nothing in TACR** | Attacker can substitute the whole object. The application must authenticate the channel |
| Attacker can alter messages; application authenticates M separately | Offer, CRC-32C pages and final SHA-256 are bound to M | Wrong output is never verified, but the attacker can still block the transfer |

Two limits matter in the last row:

- CRC-32C is not cryptographic. A committed CRC-32C page proves which *checksums* were offered. It does not prove
  that a chunk is genuine, because chunks with a chosen CRC-32C are easy to forge. The whole-object SHA-256 decides.
- The recovery root arrives later and is not part of M. Its tag ties it to M, but that does not show that the offer chose
  that list. A forged one can cause failure, stalls or wasted work, but not false success.
- No tag or hash here proves who sent a message. That includes COMPLETE, so an application whose sender deletes its
  source on completion must authenticate that message and guard against replay if its channel is hostile.

This is why payload can safely move before the whole manifest arrives. A page is accepted only if the root in the
accepted offer commits to it, a chunk only if its page is accepted, and output only if the whole object matches.

## 3. Alternatives considered

### 3.1 Tying pages to the offer

| Option | For | Against | Verdict |
|---|---|---|---|
| **Merkle root, each page carries its proof** | Constant-size offer. Any page verifies alone, in any order. No extra states | Proof overhead: 32 octets × log2(P) per page | **Chosen** |
| Tag per page over (M, index, entries) | Smallest and simplest | Anyone, including a faulty sender, can compute it. It does not show the page belongs to the offered list | Rejected: does not meet the membership requirement |
| One hash over the whole list | Constant size, no proofs | Nothing is proven until every page has arrived, and a mismatch does not identify the bad page | Rejected: blocks incremental use |
| Offer lists every page digest | No proofs | Capped again by B: about 509 MB at 4 KiB, and 64 MB once recovery is included | Rejected: keeps an artificial cap |
| Hash chain, each page naming the next | 32 octets per page | Strictly in order; one lost page stalls the rest, and pages cannot be fetched in parallel | Rejected |
| Multi-level index pages | Lowest overhead at small B: about 0.47 GB rather than 1.45 GB of CRC-32C pages for 100 GiB at 1 KiB | Receiver must fetch and track each level before the next. One more round trip per level | Rejected: more states to save about 1 % of the object |

The chosen tree uses the RFC 9162 shape, a published construction, and only SHA-256. It adds no dependency.

### 3.2 Inline or always paged

| | Inline when it fits (chosen) | Always paged |
|---|---|---|
| Small transfer | Offer, request, data | One more round trip and an extra message |
| Code | Two body forms, one rule to choose | One form |
| 64 KiB messages | Inline up to 16,356 chunks, about 1.07 GB | Always at least one page |

One extra round trip is minor on a LAN but not on a store-and-forward relay. The second form is a single branch in the
codec: after parsing, both supply entries through the same interface. The sender gets no choice of form, so there is
one valid encoding and nothing extra to negotiate or test.

### 3.3 Requests

| Option | Verdict |
|---|---|
| **Start position plus bitmap** | **Chosen.** One form covers one chunk, scattered holes and dense runs |
| Start and count ranges | Smaller for dense runs, but scattered loss needs many ranges, so a bitmap would still be needed |
| Fixed numbered windows | Saves a few octets, but fixes the window size and makes splitting work between transports awkward |

Chunk and page requests share one message with a target octet, so there is one codec, one validator and one pending-set
mechanism. Draft 3 adds a single message type in total.

**Admitting requests at the sender.** The first version let a full sender drop requests and serve the rest fairly. The
audit showed that this can refuse the same chunk forever, because repeated old requests keep taking the freed place.

| Option | Verdict |
|---|---|
| **One pending bit for every chunk and page** | **Chosen.** Nothing is ever refused, so there is no fairness of admission to prove. It costs one bit where the CRC-32C list already costs 32, can live in storage and need not survive a restart |
| Fixed set plus a queue for refused requests | Constant memory, but fairness then depends on how much old traffic arrives, and that needs its own rules and proof |
| Fixed set, and the receiver promises small windows | Moves a sender's safety into the peer's behavior, and duplicates still fill the set |

At 100 GiB the set is 205 KB with 64 KiB messages and 16.5 MB with 1 KiB messages.

**Keeping pages at the receiver.** The first version tied a page to the current selection, so an application that kept
changing its mind could discard every chunk it asked for. The second version kept every page until it had produced something,
whatever was selected. That stopped a transfer for ever when the application jumped elsewhere: the old page had no selected
chunk to request, and the new page had no place.

| Option | Verdict |
|---|---|
| **A page stays while it has selected work or owes an answer** | **Chosen.** An unasked page is free at once. An asked page repeats one request until it is answered, unless the application gives the answer up |
| Keep every page until it has produced something | Rejected: the deadlock above |
| Drop a page as soon as it is not selected | Rejected as the default: an application that changes after every request never keeps a chunk. Available as "supersede" |
| Keep a page until all its chunks are done | One page can cover 1 GB, so a media player could not jump elsewhere for a long time |
| Require enough memory for all pages | Gives up bounded memory |

The default asks for at most one chunk per held page that the application no longer wants. That is the price of never
throwing away an answer that is already on its way. It is stated in the selection call, not hidden.

**Late answers after "supersede".** An earlier text promised to discard them. That cannot be kept: DATA carries no request number, so the
receiver cannot tell an old answer from a new one. Adding a number would change the wire format to throw away correct data. Superseding
therefore ends the *obligation*, and late DATA is judged by the ordinary rules.

### 3.4 Field widths

Chunk indexes widen from u32 to u64. This costs 4 octets per DATA message: 0.4 % at 1 KiB and 0.006 % at 64 KiB. Keeping u32 would cap
objects at 4.2 TB with 1 KiB messages and 281 TB with 64 KiB. The owner asked for no avoidable cap, and a single index
type is also simpler. B and C stay u32: a 4 GiB message is already far beyond practical use.

### 3.5 When the recovery list is committed

Draft 2 deliberately computes chunk SHA-256 values only if recovery is needed (decision 0001). This proposal keeps
that. The alternative is to put the recovery root in every MANIFEST:

| | Delayed root (proposed) | Root in every offer |
|---|---|---|
| Normal transfer | No extra work | Sender hashes the object twice, in the same disk pass |
| Messages | 9 types | 7, if small recovery lists also travel as pages; this would raise the minimum offer size |
| States | WAIT_RECOVERY and RECOVERY_CONFLICT remain | Both disappear |
| Recovery | Sender rereads the whole object first | Sender rereads only the chunks behind requested pages, if it kept the tree |
| Binding | Recovery list tied to M by a tag | Recovery list committed by M itself |

The extra hashing measured on Obtuse (Ryzen 7 3800XT, OpenSSL, one core, 256 MiB in memory) is 0.49–0.54 s per GiB for
chunks of 64 KiB and up, 0.70 at 4 KiB and 1.14 at 1 KiB. Whole-object hashing costs 0.53 on the same machine. The
Gateway host has no SHA instructions; the published benchmarks put its whole-object SHA-256 at 3.6 s per GiB in Python and
8.0 s in Kotlin, so preparing 100 GiB there would take roughly 6 to 13 minutes longer. **Recommendation: keep the delayed root.** The
simplification is real, but every transfer on every phone would pay for a case that should almost never happen. This
is the one structural choice that is much cheaper to change now than after implementation.

The owner accepted this on 2026-12-29, with the audit's conditions: one bounded job, a result kept until the transfer
ends, and exact conflict rules (PROTOCOL.md sections 6.1 and 6.3).

### 3.6 Left out: skipping pages by subtree

A proof contains authenticated digests of neighbouring subtrees. A receiver could rebuild such a digest from its own
bytes and skip every page under it, so one damaged chunk could be found with about log2(P) downloaded pages. This was
optional and is now **left out of Draft 3 and its first qualification**. It changes no wire bytes, so it can be added
later. It would then need: exact subtree ranges including odd tails, every covered chunk in V, a stable snapshot of the
bytes, results that only ever add to K and never to V, limits on repeated reads, and its own tests.

### 3.7 Bytes in doubt after a crash

| Option | For | Against | Verdict |
|---|---|---|---|
| Clear every chunk that cannot be rechecked at once | One bitmap fewer | A crash can cost all progress: up to 107 GB sent again for 100 GiB at 64 KiB | Replaced |
| **Keep them as "uncertain" and recheck them when their page is there** | Only damaged bytes are sent again | One more bit per chunk (205 KB for 100 GiB at 64 KiB), the pages (6.6 MB) and one local read | **Chosen by the owner** |

Bytes that pass are written again unless the adapter can read stable storage. Otherwise a chunk that exists only in the
system's cache could be declared durable. For an adapter whose writes cannot affect other bytes nothing is in doubt, so
none of this work arises.

### 3.8 Damage found after sealing

The second revision let a still private object return from PUBLISHING to repair, and let a restore rewrite a whole object whose cached bytes
matched. The third review showed that this rewrote objects which were already visible, and that an interrupted rewrite could destroy them.

| Option | Verdict |
|---|---|
| Return to repair while the object is "certainly private" | Removed. It needs proof that nothing was ever visible or offered, for a moment that usually lasts milliseconds |
| Rewrite sealed bytes that match in a cache | Removed. A crash in the middle can destroy the only good copy |
| **Never write a sealed object** | **Chosen.** Stable bytes decide if the adapter can read them; otherwise the application confirms its copy or abandons. An ordinary stop needs none of this, because no write was outstanding |

The verification phases still return to RECEIVING or REPAIR, since the object is not sealed there.

### 3.9 Rules that were tested for removal

| Rule | Result | Decision |
|---|---|---|
| Accept repair DATA only after its page is in K | Not needed for the final bytes. An exhaustive search of a small repair (`kreq`) finds the same results with and without it | Kept, and tested directly: correct DATA that arrives before the check writes nothing and leaves V unchanged |
| Sequence numbers in the journal | Not needed for safety, because records only add. The model loses and reorders records (`records`) | No longer required, only recommended for noticing damage |
| Prescribed bitmap layout, journal format and segment size | They do not affect interoperability | Replaced by required guarantees; the layout is one example |

### 3.10 Recovery that was removed

| Removed | Now | When it is noticed in practice |
|---|---|---|
| Starting again from an older checkpoint | The transfer stays closed until the application sets it aside, and the object is sent again under a new ID | Only when a committed record is damaged. An interrupted commit is not such a case |
| Treating any unclear commit as "did not happen" | Only additions may be forgotten. Any other decision is committed again | A short extra pause after a failed commit |
| Taking a published name back and publishing again | The directory is flushed again. Adapters must declare that this is enough | Platforms that cannot show it use in-place output or hand-over |
| Recognizing a published file by its content | The transfer pauses if ownership is unclear | Never with the adapters in STORAGE_AND_RESOURCES.md section 5.7 |
| Engine-created files outside a private directory | Not supported | An application that wants this supplies the file itself |
| Returning from PUBLISHING to repair; rewriting sealed bytes | Pause or storage failure | Only after damage to an object that was already complete |
| Deleting private copies after a failure or an unclear cancellation | They are kept until the application disposes of them, or allowed it in advance | Space stays in use until then |
| Resuming one transfer while other records are still being counted | It waits for the inventory | Shortly after a restart |

## 4. Conflicts found in existing requirements

| Conflict | Resolution |
|---|---|
| AGENTS.md section 6 required each manifest to fit one message, and section 7 deferred pagination | Changed by the owner's 2026-12-29 approval; see [decision 0003](../../../decisions/0003-draft3-paged-lists-and-windowed-requests.md) |
| Draft 2 restore rechecks chunks against the CRC-32C list, which may no longer be held | A chunk in doubt leaves V before any progress is shown, and returns only after its page was fetched and its bytes were checked. PROTOCOL.md section 6.4 |
| Draft 2 says "do not add app-unselected bits" to a request, but a page that owes an answer must be able to repeat its request | One narrow exception, at most one chunk per held page, documented in the selection call and avoidable with "supersede". PROTOCOL.md section 6.2 |
| Draft 2 lets a failed flush pause and be retried, without saying what the retry must redo | Payload is written again and then flushed. A name is only flushed again, which the adapter must declare to be enough. STORAGE_AND_RESOURCES.md section 5.3 |
| Draft 2 defines completion as durable but allows memory-only stores, which send COMPLETE today | COMPLETE needs engine-guaranteed durability or a confirmed application hand-over. PROTOCOL.md section 6.5 |
| Draft 2 repair needs both the SHA-256 and the CRC-32C entry | SHA-256 alone decides in REPAIR |
| Separate scan and repair phases would need the whole recovery list, or a second download of it | Phases merged; pages are checked one at a time |
| The persistence proposal flushes a batch before every request. With small rolling windows that means a flush per window, which cancels most of the benefit of batching | Not needed: a chunk awaiting its flush is already excluded from requests. That proposal now lists the changes it would need in its section 17 |

## 5. Costs

KB, MB and GB are powers of ten. Regenerate with `tools/check_layout.py --tables`.

### 5.1 Largest object

| B | Largest C | Draft 2 cap (C = B−36) | Draft 3 cap | What binds |
|---:|---:|---:|---:|---|
| 255 | 215 | 1.09 KB | 6.88 KB | recovery page proof depth |
| 512 | 472 | 6.66 KB | 3.87 MB | recovery page proof depth |
| 1,024 | 984 | 29.6 KB | 528 GB | recovery page proof depth |
| 4,096 | 4,056 | 512 KB | 2.31 EB | 2^61−1 length bound |
| 65,536 | 65,496 | 134 MB | 2.31 EB | 2^61−1 length bound |
| 183,929 | 183,889 | 1.06 GB | 2.31 EB | 2^61−1 length bound |
| 1,048,576 | 1,048,536 | 34.4 GB | 2.31 EB | 2^61−1 length bound |

2.31 EB is `2^61 − 1` octets. These are limits of the message format, not claims that such transfers have been
tested or are practical. At 1 KiB the limit comes from the proof leaving room for only one or two SHA-256 entries per
page. With C = B − 40, message size stops limiting the object at B = 1,705.

### 5.2 Metadata

C = B − 40. "Pages × entries (d)" describes a paged list. Percentages are of the object size.

| Object | B | N | CRC-32C list (form, pages, wire) | SHA-256 list (form, pages, wire) | DATA framing | Chunk requests, dense / one page at a time | V bitmap |
|---|---:|---:|---|---|---:|---:|---:|
| 1 MiB | 1,024 | 1,066 | 5 × 221 (d=3), 5.03 KB = 0.48 % | 45 × 24 (d=6), 44.2 KB = 4.2 % | 4.1 % | 1 / 5 | 134 B |
| 1 MiB | 4,096 | 259 | inline, 1.15 KB | 3 × 124 (d=2), 8.67 KB = 0.83 % | 0.99 % | 1 / 1 | 33 B |
| 1 MiB | 65,536 | 17 | inline, 180 B | inline, 608 B | 0.061 % | 1 / 1 | 3 B |
| 1 MiB | 183,929 | 6 | inline, 136 B | inline, 256 B | 0.022 % | 1 / 1 | 1 B |
| 1 MiB | 1,048,576 | 2 | inline, 120 B | inline, 128 B | 0.0038 % | 1 / 1 | 1 B |
| 1 GiB | 1,024 | 1,091,202 | 7,740 × 141 (d=13), 7.9 MB = 0.74 % | 83,939 × 13 (d=17), 83.2 MB = 7.8 % | 4.1 % | 139 / 7,740 | 136 KB |
| 1 GiB | 4,096 | 264,730 | 282 × 941 (d=9), 1.15 MB = 0.11 % | 2,323 × 114 (d=12), 9.44 MB = 0.88 % | 0.99 % | 9 / 282 | 33.1 KB |
| 1 GiB | 65,536 | 16,395 | 2 × 16,365 (d=1), 65.9 KB = 0.0061 % | 9 × 2,042 (d=4), 526 KB = 0.049 % | 0.061 % | 1 / 2 | 2.05 KB |
| 1 GiB | 183,929 | 5,840 | inline, 23.5 KB | 2 × 5,745 (d=1), 187 KB = 0.017 % | 0.022 % | 1 / 1 | 730 B |
| 1 GiB | 1,048,576 | 1,025 | inline, 4.21 KB | inline, 32.9 KB | 0.0038 % | 1 / 1 | 129 B |
| 100 GiB | 1,024 | 109,120,105 | 1,417,145 × 77 (d=21), 1.43 GB = 1.3 % | 21,824,021 × 5 (d=25), 21.6 GB = 20 % | 4.1 % | 13,876 / 1,417,145 | 13.6 MB |
| 100 GiB | 4,096 | 26,472,925 | 29,645 × 893 (d=15), 121 MB = 0.11 % | 245,120 × 108 (d=18), 998 MB = 0.93 % | 0.99 % | 817 / 29,645 | 3.31 MB |
| 100 GiB | 65,536 | 1,639,401 | 101 × 16,317 (d=7), 6.58 MB = 0.0061 % | 806 × 2,036 (d=10), 52.7 MB = 0.049 % | 0.061 % | 4 / 101 | 205 KB |
| 100 GiB | 183,929 | 583,908 | 13 × 45,940 (d=4), 2.34 MB = 0.0022 % | 102 × 5,739 (d=7), 18.7 MB = 0.017 % | 0.022 % | 1 / 13 | 73 KB |
| 100 GiB | 1,048,576 | 102,404 | inline, 410 KB | 4 × 32,764 (d=2), 3.28 MB = 0.0031 % | 0.0038 % | 1 / 1 | 12.8 KB |
| 10 TiB | 1,024 | 11,173,898,657 | does not fit | does not fit | 4.1 % | 1,420,893 / 1,420,893 | 1.4 GB |
| 10 TiB | 4,096 | 2,710,827,485 | 3,238,743 × 837 (d=22), 13.2 GB = 0.12 % | 26,839,877 × 101 (d=25), 109 GB = 0.99 % | 0.99 % | 83,565 / 3,238,743 | 339 MB |
| 10 TiB | 65,536 | 167,874,623 | 10,324 × 16,261 (d=14), 676 MB = 0.0062 % | 82,738 × 2,029 (d=17), 5.42 GB = 0.049 % | 0.061 % | 321 / 10,324 | 21 MB |
| 10 TiB | 183,929 | 59,792,137 | 1,304 × 45,884 (d=11), 240 MB = 0.0022 % | 10,432 × 5,732 (d=14), 1.92 GB = 0.017 % | 0.022 % | 41 / 1,304 | 7.47 MB |
| 10 TiB | 1,048,576 | 10,486,161 | 41 × 262,085 (d=6), 42 MB = 0.00038 % | 321 × 32,757 (d=9), 336 MB = 0.0031 % | 0.0038 % | 2 / 41 | 1.31 MB |

- Wire sizes are exact and include the manifest message. They count each message once, so losses add to them.
- The CRC-32C list is sent on every transfer. The SHA-256 list is sent only in recovery.
- Chunk requests are **lower bounds**. "Dense" assumes full windows and every page already held. "One page at a time"
  cannot send a window that spans two pages. Page requests, small windows, holes and losses all add more.
- 1 KiB messages work for 100 GiB but are a poor choice: DATA framing alone adds 4 %, and a full recovery adds 20 %.
- From 4 KiB upward the CRC-32C list costs about a tenth of a percent or less.

### 5.3 Round trips, passes and memory

| | Inline | Paged |
|---|---|---|
| Round trips before the first chunk arrives, from the offer | 1 | 2 |
| Later pages | None | Possibly none with two or more page slots and early requests. With one slot, at least one round trip per page |
| Recovery, before the first repair | 2 | 3 |

| Disk work | Sender | Receiver |
|---|---|---|
| Normal transfer | 1 full read to prepare, 1 to send | 1 full write, 1 read to verify |
| Recovery adds | 1 full read, then the repaired chunks | Up to 2 more full reads (check, verify), plus the repaired chunks |
| An unclean stop adds | Nothing, or 1 full read if a recovery list was lost | While receiving or repairing, and only without damage evidence: 1 read of what was received, and 1 write of the same bytes if it cannot read stable storage |

These figures assume that the sender kept its lists and trees and that no read or write had to be repeated. Draft 3 adds
no full pass over the payload in a normal transfer. For 100 GiB at 64 KiB messages:

| | Memory | On disk |
|---|---|---|
| Receiver | About 290 KB with one held page | About 0.9 MB; 6.6 MB more if it keeps the CRC-32C pages |
| Sender | About 400 KB, including 205 KB of pending bits | 6.6 MB for the CRC-32C list; 52.5 MB more reserved for recovery |

These are calculated from the format. Real memory use must be measured once it is implemented.

## 6. Remaining trade-offs

- **The sender reserves space it will rarely use.** Room for the recovery list is set aside before the offer: 52.5 MB for
  100 GiB at 64 KiB messages, but 4.9 GB at 1 KiB.
- **A crash while receiving costs local work** if the storage keeps no damage evidence: reading, and usually rewriting, everything
  received so far.
- **Changing pages has a price.** By default a page that was asked must answer once. With "supersede" the application can
  waste everything it asks for.
- **Engine-guaranteed publishing demands more of the adapter:** a repeatable name flush and a private directory. No platform has been
  qualified yet. In-place output needs neither.
- **A damaged lifecycle record costs the whole transfer,** even if every payload byte is good.
- **Kept copies use space** after a failure until the application disposes of them.
- **On a shared destination, another program can remove the output** just after the last check and before the private copy goes.
  The engine cannot prevent that, and it cannot prevent the same removal a moment later either.
- **Volatile engine state cannot repeat a lost COMPLETE after a restart.** This is stated, not solved.
- **Lost pages cost a round trip** in which their chunks cannot be used. Requesting pages early hides most of it.
- **A receiver that drops pages** downloads them again. That is its own choice of memory over bandwidth.
- **Very small messages stay limited:** about 6.9 KB per object at 255 octets and 3.9 MB at 512. Such links should let
  the application frame larger TACR messages.
- **There is no cancel message.** A receiver that requests everything at once cannot take it back, so rolling windows
  are the recommended default.
