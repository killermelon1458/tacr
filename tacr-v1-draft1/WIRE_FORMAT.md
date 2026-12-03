# V1 binary wire format (normative)

## 1. Conventions

Octet = 8 bits. All numeric fields are unsigned fixed-width integers in big-endian order; digest and ID fields are raw octets, never hex text. `u8/u16/u32/u64` denote 1/2/4/8 octets. No padding, alignment, trailing bytes or optional fields. Offsets below are zero-based. One frame per input; a stream adapter outside this protocol must preserve boundaries. Numeric calculations MUST be checked before conversion or allocation.

### Common envelope (all types)

| Offset | Size | Field | Value |
|---:|---:|---|---|
| 0 | 4 | magic | ASCII `TACR` (54 41 43 52 hex) |
| 4 | 1 | version | 01 hex |
| 5 | 1 | type | table below |
| 6 | 2 | reserved | 0000 hex |
| 8 | 16 | transfer ID | raw bytes |
| 24 | 4 | payload length P | u32 |
| 28 | P | payload | exact type layout |
| 28+P | 4 | frame CRC-32C | over bytes [0, 28+P), encoded u32 big-endian |

Total encoded length = 32 + P. The wire maximum total length is 2^32-1 (not 2^32-1 plus overhead). No accepted frame may exceed local message cap or, for known transfers, budget B. The decoder MUST check actual length and configured limits before any allocation based on fields; reject short, extra, overflowing, wrong magic/version/type/reserved or CRC-invalid frames. If a malformed frame cannot be associated safely with a context, no wire response is generated. No scanning for magic inside a message.

## 2. Integrity algorithms

CRC-32C (Castagnoli/iSCSI): width 32, normal polynomial 0x1EDC6F41, reflected polynomial 0x82F63B78, init 0xFFFFFFFF, reflected input and output, xorout 0xFFFFFFFF. For empty bytes result 0x00000000; ASCII `123456789` result 0xE3069283 (wire bytes e3 06 92 83). A straightforward reflected implementation XORs each input byte into the low byte of the register, then for each of 8 bits shifts right, XORing reflected polynomial if the prior low bit was one. Final XOR with 0xFFFFFFFF. Do not use IEEE CRC-32. The numeric value is encoded big-endian regardless of a library's native byte order or SCTP's checksum field convention.

SHA-256 as FIPS 180-4, raw 32-byte digest in conventional order. Empty digest e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855; ASCII `abc` digest ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad. Chunk hashes cover exactly original chunk bytes (no index/header/padding); whole digest covers exact original object in order (no concatenated chunk digests). Frame CRC covers header and payload, excludes trailer. Normal chunk CRC and frame CRC are separate checks serving different purposes; no independence/security claim.

## 3. Message types and direction

| Code | Name | Direction | Payload bytes |
|---:|---|---|---|
| 1 | MANIFEST | S → R | 60 + 4N |
| 2 | REQUEST_MANIFEST | R → S | 0 |
| 3 | DATA | S → R | 4 + actual chunk length |
| 4 | REQUEST_DATA | R → S | ceil(N/8) |
| 5 | REQUEST_RECOVERY | R → S | 0 |
| 6 | RECOVERY_MANIFEST | S → R | 8 + 32N |
| 7 | COMPLETE | R → S | 32 |
| 8 | COMPLETE_ACK | S → R | 32 |

Wrong direction for a known local role is ignored/rejected without mutation. Unknown messages other than MANIFEST do not allocate transfer state. Type 2 is for a known ID supplied by the application or a receiver already aware of that offer; loss of the first MANIFEST is normally recovered by sender reoffer, not a request for an unknowable ID.

### 3.1 MANIFEST (type 1)

Payload offsets:

| Offset | Size | Field |
|---:|---:|---|
| 0 | 8 | L: total original object length |
| 8 | 4 | C: nominal chunk length |
| 12 | 4 | N: chunk count |
| 16 | 4 | B: maximum encoded message budget for this transfer |
| 20 | 32 | whole-object SHA-256 |
| 52 | 4 | start index (MUST be 0) |
| 56 | 4 | entry count (MUST equal N) |
| 60 | 4N | CRC-32C values, increasing chunk index |

`N = ceil(L/C)` (zero if L=0), C>0, and all limits in RESOURCE_LIMITS apply. For empty object the digest MUST equal SHA-256 of empty bytes. No filenames, MIME types or user metadata. Entire payload is immutable, including B. Same ID + identical manifest is idempotent. Different valid manifest for accepted same ID is a conflict; state rules apply. The start/count fields are reserved for possible future versions; V1 does not accept a subset.

### 3.2 REQUEST_MANIFEST (type 2)

Empty payload. Request exactly the existing MANIFEST; no negotiation or altered metadata.

### 3.3 DATA (type 3)

Payload starts with u32 chunk index i, then exact chunk bytes of length min(C,L-iC). No offset, separate length, hash field, request token or padding. Require 0 <= i < N, exact length, valid frame CRC, manifest CRC, and any applicable recovery SHA-256. Receiver MUST have accepted transfer and previously authorized this index by a request. Unrequested and unknown DATA are discarded without buffering. Already valid duplicate is ignored; do not overwrite it. Late data for an index re-requested in recovery is subject to stronger verification regardless of when it was sent.

### 3.4 REQUEST_DATA (type 4)

Payload is exactly ceil(N/8) bytes. Chunk i corresponds to bit `(i mod 8)` (least-significant bit = bit 0) of byte `floor(i/8)`. One means request transmission; zero means no request, not acknowledgment or cancellation. Unused high bits of final byte MUST be zero. At least one bit MUST be set; empty/all-zero requests invalid. Requests can overlap; no sequence number, cumulative semantics, or per-chunk ACK. Sender can coalesce pending bits by OR and emits each requested chunk at most once per pending bit, clearing it on handoff. Later requests may set the bit again. Example N=10, indexes 0, 3, 8 => `09 01`.

### 3.5 REQUEST_RECOVERY (type 5)

Empty payload. Requests full SHA-256 chunk manifest; receiver only emits in exceptional recovery state. Sender can regenerate from immutable source or use cache. No negotiation or partial requests.

### 3.6 RECOVERY_MANIFEST (type 6)

Payload: start index u32 (0), count u32 (N), then N consecutive 32-byte SHA-256 digests in chunk order. Total frame length 40+32N. A receiver accepts only after entering recovery and issuing REQUEST_RECOVERY. A repeated identical list is harmless; a different valid list after acceptance while repairing is a conflict. No nested manifest, page or separate checksum list. Manifest CRC values still apply in repair.

### 3.7 COMPLETE (type 7) and COMPLETE_ACK (type 8)

Payload is the 32-byte whole-object digest from the immutable MANIFEST. Verify exact equality to retained digest and correct state/direction. No other status is encoded. COMPLETE asserts verified durable reconstruction; COMPLETE_ACK asserts sender has durably recorded that assertion. Neither authenticates its origin. Terminal records retain digest and budget to allow validation. See state machine for retransmission and cleanup.

## 4. Validation order and malformed input

1. Check application context, actual byte length, minimum 32, global/local max, fixed header and version/type/reserved, length equality via checked arithmetic, frame CRC.
2. Locate local role/state without creating a transfer (except eligible MANIFEST offer); check known B. Check type payload structure/size and any contextual bounds. Validate manifest scalar fields and expected list sizes before allocating/copying lists or bitmaps.
3. Check direction, phase and authorization; for DATA verify exact index/length and integrity before storage. For control messages require exact payload structure. Invalid or irrelevant frames do not change durable state, reset deadlines or trigger automatic replies. Optional bounded diagnostic counters are allowed.
4. Valid conflicting manifests for active accepted state are the explicit exception: terminal conflict, never overwrite metadata. Do not allow an invalid manifest to kill an existing transfer. Terminal verified/completed records cannot be downgraded by conflicts.

Unknown MANIFEST is an admission candidate, not permission to allocate object storage. See STATE_MACHINE. All message bytes are considered untrusted.
