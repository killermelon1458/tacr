# Capacity arithmetic and resource policy (normative)

## Generic mathematics

For integer L >= 0, C > 0, `N = L // C + (1 if L % C != 0 else 0)`; avoid `(L+C-1)` overflow. For i in [0,N), `offset = i*C`, `length = min(C,L-offset)`. For zero L, no valid chunk index. A bitmap has `N//8 + (1 if N%8 else 0)` bytes. Check products, sums, signed conversions and native allocation lengths. Generic math is independent of limits below and may use a wider representation than wire V1.

## V1 capacity

B is the negotiated-by-application (not on-wire negotiation) maximum total encoded frame size, including TACR header/trailer, excluding external framing/encryption. C is the nominal chunk payload size. Both are fixed in MANIFEST, each u32. Require:

* `92 <= B <= 2^32-1` (empty MANIFEST length 92).
* `1 <= C <= B-36` (nominal full DATA must fit even if actual last chunk is shorter or L=0).
* `0 <= L <= min(2^64-1, 2^61-1)` (SHA-256 input bit length must be less than 2^64).
* `N = ceil(L/C) <= 2^32-1`; manifest entry count equals N.
* `92+4*N <= B` and `40+32*N <= B` (ordinary and recovery manifests respectively).
* `32+ceil(N/8) <= B` and `64 <= B` (request and completion; implied by prior rules).
* Local and application quotas pass. Both peers must be able to accept B and store L; no automatic negotiation. An application selecting a smaller budget on a replacement transport must provide external framing/fragmentation or wait for a capable path; V1 cannot resize a transfer.

For valid B and C:

```
Ncap(B) = min(2^32-1, (B-92)//4, (B-40)//32)
Lcap(B,C) = min(2^61-1, C*Ncap(B))
```

If B,C invalid, return error, not zero. With independent local object/chunk-count quotas, take their minimum as well. For given L,B and Ncap>0, smallest feasible C is `max(1, ceil(L/Ncap))` (must be <= B-36); if Ncap=0 only empty object fits. For L=0 use C>=1 within budget. Maximum frame size needed by a proposed layout, using nominal DATA capacity even for empty, is `max(92+4*N,40+32*N,36+C,32+ceil(N/8),64)`. This can be the declared B; B may be larger. If the application chooses tight B=C+36, Ncap becomes `min((C-56)//4,(C-4)//32,2^32-1)` for C>=56. For a nonempty transfer in this tight profile C>=60; at C=60, B=96, Ncap=1. The ordinary manifest dominates at small sizes; recovery dominates at large sizes. There is no universal power-of-two constraint or arbitrary 64 MiB cap.

For given L and a tight budget B=C+36, compute minimum C via binary search over permitted positive integers: feasibility is monotonic (N falls or stays constant, capacity rises). Do not use floating-point quadratic approximations for admission. For external overhead, app chooses B such that external encoded length of B bytes fits transport, including variable expansion; C may be as high as B-36. Example B=65536, C=65500 yields Ncap=2046 and Lcap=134013000 bytes. B=1048576, C=1048540 yields 32766 chunks, Lcap=34356461640 bytes. See generated exact vectors. 

## Resource policy

Every engine MUST have finite limits on accepted frame length B, C, L, N, active transfers and offers (per context and total), aggregate destination/source reservation, metadata and pending work, retained terminal records, and output work per call. Limits are configured out of band. A receiver must reject an offer before committing if the declared B, source size, worst-case recovery manifest or needed persistent state cannot be supported. An offered ID MUST NOT allocate a full destination before app admission. No universal minimum device capacity is mandated; implementations MUST document supported ranges and expose effective limits. The implementation guide gives an example profile, not a wire cap. Numeric wire values do not grant resource permission.

MUST bound memory by configured limits and use incremental IO: no whole-object copy or list of all DATA frames. For a transfer, typical transient memory is bounded by a few frames of size B, small IO buffers and bounded metadata/bitmaps; implementations may use storage-backed lists. Manifest preparation and hashing should stream in bounded blocks. For source/destination view use checked base+offset. Bound CPU per scheduling operation or expose incremental jobs so applications can yield; never automatically amplify malformed or unknown messages. Quotas must include recovery list, requested/received/pending bitmaps, and tombstones. If a quota cannot be reserved, reject/pause locally without claiming success. Retained tombstones may be purged only under explicit app policy, with the lost guarantee documented; do not silently evict live state. Deadline and retry policies are local (STATE_MACHINE).
