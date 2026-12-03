# Capacity arithmetic and resource policy (normative)

## Generic layout

For integer length L ≥ 0 and nominal chunk length C > 0, derive
`N = L // C + (1 if L % C else 0)`. Index i in [0,N) has
`offset = i*C` and `length = min(C,L-offset)`. An empty object has no
indexes. A bitmap has `N//8 + (1 if N%8 else 0)` octets. Validate ranges
and signed/native conversions before arithmetic, allocation or I/O.
Generic reconstruction can use a wider representation than V1.

## V1 capacity

B includes the 32-byte envelope and excludes transport overhead. It is
selected out of band and fixed in MANIFEST along with C and L. Require:

- `112 ≤ B ≤ 2^32-1`, `1 ≤ C ≤ B-36`.
- L is an encoded u64. Receivers MUST check `L ≤ 2^61-1` before using
  it in layout validation. The SHA-256 bit-length field requires this bound.
  A layout that passes overflow-free V1 capacity checks is already below
  the bound.
- `112+4*N ≤ B` and `64+32*N ≤ B`.
- `32+ceil(N/8) ≤ B` and `64 ≤ B` follow from the previous bounds.
  No bitmap request is emitted when N is zero.
- Both implementations and the application must support B, C, N, L and
  the required state. The application must deliver whole TACR frames even
  after a transport change, using external framing as needed. For safe
  MANIFEST decoding, derive the entry count from P and compare it to N
  in the order defined in [WIRE_FORMAT §4](WIRE_FORMAT.md#4-validation-order-and-malformed-input).

For valid B and C, `Ncap = min((B-112)//4, (B-64)//32)` and
`Lcap = C*Ncap`. At the wire ceiling Ncap is 134,217,725, below the u32
index bound. No valid layout exceeds the whole-object SHA limit. For a
nonempty object and positive Ncap, the smallest candidate C is
`ceil(L/Ncap)`; it must fit `B-36`. With Ncap zero only empty objects
fit. Use integer arithmetic. Reject invalid B or C before subtracting.

Minimum frame budget for a fixed layout is the maximum of the two
manifest lengths and `36+C`; the other types fit automatically. At a
tight budget `B=C+36` feasibility is monotonic in C, so a bounded binary
search is sufficient. At C=80, B=116 fits one chunk. At B=65536 and
C=65500, Ncap=2046 and Lcap=134013000. At the wire ceiling C=4294967259,
Lcap=576460734452465775. These are geometry bounds, not device quotas.

## Receiver budget and capability profiles

For receiver admission and servicing restored active receiver records,
the configured hard input frame cap MUST be at least the declared B.
This compares against B even if every frame in the layout would fit
within a smaller cap. Apply the check for new pending offers and again at
acceptance. This is a local serviceability rule. An already accepted
receiver that is available classifies a duplicate or conflicting MANIFEST
using the actual frame cap and the candidate's own wire validity,
independently of whether it could admit the candidate as a new transfer.
A receiver paused for resources MAY classify it the same way or MAY
discard it (Storage and persistence, Recovering active receiver progress). Other quota and application
checks still apply.

A general-purpose V1 implementation MUST support both roles for at
least one active transfer with every wire-valid shape satisfying
`B ≤ 65536` and `L ≤ 1048576`, including empty transfers and recovery.
Provide a documented configuration that exercises this baseline. This
requires the ability to address and store the object through an adapter;
it does not require an object-sized memory buffer. Constrained implementations
MAY declare smaller supported ranges and MUST identify themselves as
constrained. Larger ranges MAY be supported. Publish supported ranges and
expose effective limits. Admission policy, occupied slots, transport
budgets and available storage still determine whether an individual offer
can proceed. V1 carries no capacity negotiation.

## Resource policy

Set finite limits on frame length, C, L, N, pending offers and active
transfers per context and overall, aggregate storage, metadata, terminal
records, and outgoing work. Budget both manifest lists, including reserved
sender recovery cache capacity for accepted work, and all progress and
pending bitmaps. Allocate destination only as part of explicit acceptance.
Decline new work if quotas cannot be reserved. Application policy governs
deadlines, terminal retention and explicit purge.

Bound memory independently of L with incremental I/O, bounded frames and
metadata that may be storage-backed. Never queue an entire object's DATA
frames. Document maximum frames per pull, bytes per job step and whether I/O may block. One bounded frame may
be the atomic input/output unit. Expose preparation, whole-object hashing,
recovery generation and scanning as schedulable steps with bounded I/O
and CPU per step independent of L (or a documented smaller object bound
that allows the whole job within the step budget).

On restore under decreased quotas, first validate metadata safely under
bounded work. If the receiver frame cap is below the retained B, or other
required local resources are unavailable, report the active record as paused
for resources without changing geometry, marking work complete, or deleting
data. It can resume when compatible limits are restored or be explicitly
abandoned. The same rule applies when the application lowers the
receiver frame cap below the retained B of an active receiver while the
engine is running: the receiver MUST stop handing off data requests for
that transfer and MUST report it as paused for resources, without changing
geometry, until compatible limits are restored and the application resumes
it, or it is abandoned. A live reduction of other quotas MAY pause active
transfers in the same way or MAY apply only to later admissions.
Metadata and duplicate recognition for terminal records must
remain available through a supported retention path or be explicitly
purged. A smaller current delivery budget changes scheduling feasibility,
never the retained B or chunk boundaries.
