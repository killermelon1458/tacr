# Draft 3 design: reasons, alternatives and costs

> **PROPOSED DRAFT 3. NOT APPROVED FOR IMPLEMENTATION.** Supports [PROTOCOL.md](PROTOCOL.md).

**Guiding policies:** recover reliably from ordinary interruptions, and pause or fail explicitly in extreme ones instead of guessing
([decision 0004](../../../decisions/0004-bounded-recovery-fail-closed.md)). Prefer sending a little data again to machinery that avoids it
([decision 0005](../../../decisions/0005-simpler-storage-and-restart.md)).

## 1. What limits Draft 2

Three messages must each hold something for every chunk: the CRC-32C list (4 octets per chunk), the SHA-256 recovery
list (32 octets) and the request bitmap (1 bit). The recovery list binds first. Draft 3 splits all three, so no
message grows with the object.

## 2. What the hashes do and do not protect

| Situation | What protects the transfer | Result |
|---|---|---|
| Accidental corruption in transit | Frame CRC-32C, then the page's root check or the chunk's CRC-32C | Item dropped and requested again |
| Page mixed up, stale or from another transfer | Root check at that exact index | Rejected, unless its content is identical |
| Sender's stored CRC-32C list was damaged | The sender checks each page or inline list against its committed root or tag before using it, and never derives a new root | The transfer fails, and the object is offered again under a new ID |
| Stored bytes damaged by an interrupted or failed write | The crash rule, then the whole-object SHA-256 | The chunks in question are received again. Matching CRC-32Cs never overrule the whole digest |
| A stored CRC-32C page was damaged | Its leaf digest, when it is read back | Requested again |
| Source changed after the offer | CRC-32C check against the committed list before each DATA; whole SHA-256 in the recovery pass; comparison with the kept tree for each recovery page; whole-object SHA-256 at the receiver | SOURCE_CHANGED, or a failure at the receiver. Never a second recovery list, and never false success |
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

**Keeping pages at the receiver.** Three earlier versions let pages compete for a few places in memory. The first one discarded chunks that
had been asked for, the second could stop for ever, and the third needed five rules, two ways to change the selection and a long
argument that nothing gets stuck.

| Option | Verdict |
|---|---|
| **Store every verified page until the download ends** | **Chosen.** One page in memory. Nothing is pushed out, so changing the selection costs nothing. The receiver stores the whole file anyway; beside it the pages take 0.006 % at 64 KiB messages, 0.1 % at 4 KiB and 0.46 % at 1 KiB, with their index |
| A few places in memory with rules for who may stay | Rejected: saves that disk space at the price above |
| Store the proofs too, so that a page can be checked against the root again | Rejected: 1.3 % at 1 KiB. A stored digest finds local damage just as well |

**Late answers.** DATA carries no request number, so the receiver cannot tell an old answer from a new one. Correct data for a missing chunk is
simply kept.

**How much to request** is left to the application. An engine limit on "outstanding" octets could never bound what is in flight, because repeated requests
travel too. The engine bounds what it holds itself.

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

The owner accepted this on 2026-12-29.

**Storing the list or calculating it on demand.** The previous revision reserved disk space for the list before every offer (52.5 MB for 100 GiB at 64 KiB messages, 4.9 GB
at 1 KiB), recorded a commitment to it, and had rules for a damaged copy. Now the sender keeps only the tree and calculates pages when asked.

| | Stored list (before) | Calculated (now) |
|---|---|---|
| Reserved before every offer | 32 octets per chunk plus the tree | Nothing |
| Extra reading in recovery | One pass | One pass, and once more in total for all pages in order |
| After a restart | Reuse the list, or a new pass | A new pass |
| Durable commitment | Tag and root recorded | Not needed: the pass must match the whole SHA-256 in the manifest, and that fixes the list |

The memory for the tree could have become the new problem (1.4 GB at 1 KiB messages). Keeping only the tree above blocks of pages avoids it: a block is rebuilt from the
source and must match the kept digest (STORAGE_AND_RESOURCES.md section 3.2).

### 3.6 Left out: skipping pages by subtree

A proof contains authenticated digests of neighbouring subtrees. A receiver could rebuild such a digest from its own
bytes and skip every page under it, so one damaged chunk could be found with about log2(P) downloaded pages. This was
optional and is now **left out of Draft 3 and its first qualification**. It changes no wire bytes, so it can be added
later. It would then need: exact subtree ranges including odd tails, every covered chunk in V, a stable snapshot of the
bytes, results that only ever add to K and never to V, limits on repeated reads, and its own tests.

### 3.7 Chunks in doubt after a crash

| Option | For | Against | Verdict |
|---|---|---|---|
| Clear every chunk | Simplest | Sends 107 GB again for 100 GiB in the worst case | Only when the adapter declares *no bound* |
| Keep every chunk as "uncertain", reread, check, write again and flush | Only damaged bytes are sent again | A third chunk set, three more adapter capabilities, going back from verification, and reading and writing everything received after every app kill | Was the owner's choice; replaced by decision 0005 |
| Trust everything and rely on the final check | No rule at all | An ordinary crash would lead to a full recovery | Rejected |
| **Drop only what lies near a gap** | The saved list already shows it. No extra record, no payload read, nothing rewritten | A few megabytes sent again per crash. Needs one declared number, R | **Chosen** |

**What one stop costs** at a random moment, with requests in order, 5 % of them lost, and R = 65,535. Print with `tools/check_crash.py --costs`. This is a calculation, not
a measurement:

| Object, chunk | Checkpoint interval | Unsaved, mean / most | Neighbours, mean / most |
|---|---:|---:|---:|
| 1.47 GB, 785,849 (ARQS Chat) | one chunk | none / none | 1.8 MB / 5.5 MB |
| | 8 MiB | 4.0 MB / 7.9 MB | 1.4 MB / 3.9 MB |
| | 64 MiB | 32.3 MB / 66.8 MB | 0.9 MB / 3.9 MB |
| 107 GB, 65,496 | one chunk | none / none | 0.8 MB / 2.0 MB |
| | 8 MiB | 4.4 MB / 8.4 MB | 0.3 MB / 1.5 MB |
| | 64 MiB | 34.7 MB / 66.9 MB | 0.2 MB / 1.4 MB |

The chunk being written at that moment comes on top. The window was 16 chunks for the first object and 64 for the second.

| Declared reach | Chunks lost on each side of a gap, C = 785,849 | C = 65,496 | C = 984 |
|---:|---:|---:|---:|
| 4,095 | 1 (0.8 MB) | 1 (65 KB) | 5 (5 KB) |
| 65,535 | 1 (0.8 MB) | 2 (131 KB) | 67 (66 KB) |
| 1,048,575 | 2 (1.6 MB) | 17 (1.1 MB) | 1,066 (1.0 MB) |

- **Gaps multiply the cost.** Ten gaps cost about ten times as much. If every second chunk is missing, everything received is lost. An application that fetches scattered
  parts should make them long, or fill the gaps soon.
- **Repeated stops** cost nothing more unless a payload write happened in between. Each interrupted write widens every gap by the neighbours again.
- **No bound** loses everything received so far, on average half of the file.

### 3.8 Rules that were tested for removal

| Rule | Result | Decision |
|---|---|---|
| Accept repair DATA only after its page has been compared with stored bytes | Not needed. A chunk that is not known to be wrong still counts as received, so its DATA is a duplicate | Removed as a rule |
| Save the smaller set before the first write, not only at the next checkpoint | Needed: without it a second stop brings a damaged chunk back (`check_crash.py broken`) | Kept |
| Record the two verification phases | Not needed: the work starts again anyway | Removed |
| Commit the lifecycle record again after a restart | Needed: a record that can be read may still vanish in a power loss, after COMPLETE was sent (`check_rules.py decisions`). The previous revision missed this | Added |
| Save which recovery pages were checked | Not needed: they are checked again | Removed |

### 3.9 What was removed, and what it means in practice

| Removed | Now | When it is noticed |
|---|---|---|
| The uncertain set U, rechecking and rewriting after a crash | Chunks next to gaps are received again | A few megabytes per crash. Restarts no longer read the received file |
| Damage evidence, stable reads, *no damage without a write* | One declared number, R | Storage without a bound starts again after a crash |
| PUBLISHING, staging files, copies to other volumes, publishing without replacing, repeatable name flushes, file identities, recorded intents, "output may exist" | The application supplies the file and moves it if it wants to. HELD covers the time in between | An application that wants a final name renames the file itself |
| The question "do you hold this?" with *yes*, *no* and *pending* | The transfer is reported as held until it is confirmed | After a restart the application continues where it was |
| Four persistence policies, checkpoint generations, journal rules | One interval, one set of saved chunks, one lifecycle record | A crash loses up to one interval |
| The set K of checked recovery pages, and choosing their order | Pages in order, starting again after a restart | A restart in recovery reads the file again and fetches the pages again (52.7 MB for 100 GiB at 64 KiB) |
| Page places, "owes an answer", *finish* and *supersede*, the outstanding limit | Pages stay | A little more disk space |
| The stored recovery list, its reservation, its recorded commitment and the rules for a damaged copy | Calculated when asked | One more read of the source in recovery |
| Rebuilding a damaged ordinary list | The transfer fails | The object is offered again |
| Budgets shared by several contexts | One engine counts itself | Applications with several engines divide the space |
| The bounds 5·m and 5·T·m | Nothing waits for ever | Not noticed |

Decision 0004's other removals stay: no older record is ever used, a finished object is never written again, and nothing is deleted after a failure.

## 4. Conflicts found in existing requirements

| Conflict | Resolution |
|---|---|
| AGENTS.md section 6 required each manifest to fit one message, and section 7 deferred pagination | Changed by the owner's 2026-12-29 approval; see [decision 0003](../../../decisions/0003-draft3-paged-lists-and-windowed-requests.md) |
| Draft 2 restore makes the receiver revalidate or clear chunks whose bytes may have changed, and revalidate everything if the adapter cannot bound the damage | Clearing is the only way now. It covers the chunks within the declared reach, or all of them if there is no bound. PROTOCOL.md section 6.4 |
| Draft 2 counts a chunk as progress when it is durable, but a chunk can now wait for a checkpoint | An accepted chunk counts for deadlines. Status shows saved and unsaved chunks apart. PROTOCOL.md section 6.2 |
| Draft 2 lets a failed flush pause and be retried, without saying what the retry must redo | The chunks are received and written again. A later flush alone proves nothing. PROTOCOL.md section 6.4 |
| Draft 2 defines completion as durable but allows memory-only stores, which send COMPLETE today | COMPLETE needs durable storage and records, or the application's confirmation. PROTOCOL.md section 6.5 |
| Draft 2 repair needs both the SHA-256 and the CRC-32C entry | SHA-256 alone decides in REPAIR |
| Draft 2 requires reserved sender capacity for the recovery list | Replaced by a stated memory bound. STORAGE_AND_RESOURCES.md section 3.2 |
| Separate scan and repair phases would need the whole recovery list, or a second download of it | Phases merged; pages are handled one at a time |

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
| Later pages | None | None if the next page is requested early; otherwise one round trip per page |
| Recovery, before the first repair | 2 | 3 |

| Disk work | Sender | Receiver |
|---|---|---|
| Normal transfer | 1 full read to prepare, 1 to send | 1 full write, 1 read to verify |
| Recovery adds | 1 full read for the pass and 1 for the pages in order, then the repaired chunks | 2 more full reads (compare, verify), plus the repaired chunks. Pages are used in order. Without early requests each costs a round trip: 806 for 100 GiB at 64 KiB messages, 21.8 million at 1 KiB |
| An unclean stop adds | Nothing, or 1 full read if it happened during recovery | Nothing is read. Lost chunks are written again. In recovery, 1 full read |

These figures assume that no read or write had to be repeated. Memory and storage are in
[STORAGE_AND_RESOURCES.md section 3.2](STORAGE_AND_RESOURCES.md#32-reservation). Real memory use must be measured once it is implemented.

## 6. Remaining trade-offs

- **R is a promise nobody has tested yet.** Everything about crashes rests on it. A wrong value can leave one case that even the whole-object SHA-256 misses
  (STORAGE_AND_RESOURCES.md section 5.2).
- **A crash sends some data again:** up to one checkpoint interval and the neighbours of every gap. Scattered requests make this expensive.
- **Storage without a bound** starts again after every interrupted write.
- **Recovery is slower for the sender** by one read of the source. With large messages one page stands for much data: 134 MB of source at 64 KiB
  messages, 34 GB at 1 MiB. Asking for pages out of order repeats that reading.
- **A restart during recovery** compares the whole file again.
- **Stored pages use disk space** until the download ends: 6.6 MB for 100 GiB at 64 KiB messages, 493 MB at 1 KiB.
- **Applications that move the finished file** have to do it safely themselves.
- **Several engines** are not protected from promising the same disk space twice.
- **A damaged lifecycle record costs the whole transfer,** even if every payload byte is good. So does a damaged ordinary list at the sender.
- **Engine records in memory only** cannot repeat a lost COMPLETE after a restart. This is stated, not solved.
- **Very small messages stay limited:** about 6.9 KB per object at 255 octets and 3.9 MB at 512. Such links should let
  the application frame larger TACR messages.
- **There is no cancel message.** A receiver that requests everything at once cannot take it back, so rolling windows
  are the recommended default.
