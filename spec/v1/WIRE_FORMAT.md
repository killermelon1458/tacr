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

Total encoded length = 32 + P. The wire maximum total length is 2^32-1 (not 2^32-1 plus overhead). No accepted frame may exceed local message cap or the applicable transfer budget (see §4). The decoder MUST check actual length and configured limits before any allocation based on fields; reject short, extra, overflowing, wrong magic/version/type/reserved or CRC-invalid frames. If a malformed frame cannot be associated safely with a context, no wire response is generated. No scanning for magic inside a message.

## 2. Integrity algorithms

CRC-32C (Castagnoli/iSCSI): width 32, normal polynomial 0x1EDC6F41, reflected polynomial 0x82F63B78, init 0xFFFFFFFF, reflected input and output, xorout 0xFFFFFFFF. For empty bytes result 0x00000000; ASCII `123456789` result 0xE3069283 (wire bytes e3 06 92 83). A straightforward reflected implementation XORs each input byte into the low byte of the register, then for each of 8 bits shifts right, XORing reflected polynomial if the prior low bit was one. Final XOR with 0xFFFFFFFF. Do not use IEEE CRC-32. The numeric value is encoded big-endian regardless of a library's native byte order or SCTP's checksum field convention.

SHA-256 as FIPS 180-4, raw 32-byte digest in conventional order. Empty digest e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855; ASCII `abc` digest ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad. Chunk hashes cover exactly original chunk bytes (no index/header/padding); whole digest covers exact original object in order (no concatenated chunk digests). Frame CRC covers header and payload, excludes trailer. The frame CRC checks the encoded frame. The chunk CRC checks bytes against the source metadata and applies to local storage and reconstruction. A same-length corruption confined to DATA chunk bytes preserves both CRC comparisons or neither when the header and trailer are unchanged. These checks do not multiply the detection probabilities for that fault. Whole-object SHA-256 remains authoritative.

### 2.1 Transfer-bound SHA-256

The separator prefix is the ASCII bytes of `TACR-V1-SHA256` followed by one
zero octet. `H` is the exact 28-octet header including version, type, ID and
the final payload length (including the 32-octet tag). Concatenation below
uses raw bytes with no added delimiters. The frame CRC is computed after
appending the tag and is excluded from these preimages.

| Type | Payload | Tag preimage after prefix |
|---|---|---|
| MANIFEST | ordinary body followed by tag M | H, ordinary body |
| RECOVERY_MANIFEST | recovery body followed by tag | H, M, recovery body |
| COMPLETE | tag only | H, M |
| COMPLETE_ACK | tag only | H, M |

Compute SHA-256 of the prefix and listed bytes. M is the validated tag of
the exact immutable ordinary MANIFEST. Type in H separates message purposes,
including COMPLETE from COMPLETE_ACK. The ordinary body includes B, C, L,
whole digest and ordered chunk CRCs. M therefore binds both completion
assertions and the recovery list to these fields and the transfer ID.
The application context remains local and is not included in a wire hash.
These digests detect accidental corruption and provide no authentication.

## 3. Message types and direction

| Code | Name | Direction | Payload bytes |
|---:|---|---|---|
| 1 | MANIFEST | S → R | 80 + 4N |
| 2 | REQUEST_MANIFEST | R → S | 0 |
| 3 | DATA | S → R | 4 + actual chunk length |
| 4 | REQUEST_DATA | R → S | ceil(N/8) |
| 5 | REQUEST_RECOVERY | R → S | 0 |
| 6 | RECOVERY_MANIFEST | S → R | 32 + 32N |
| 7 | COMPLETE | R → S | 32 |
| 8 | COMPLETE_ACK | S → R | 32 |

Wrong direction for a known local role is ignored/rejected without mutation. Unknown messages other than MANIFEST do not allocate transfer state. Type 2 is for a known ID supplied by the application or a receiver already aware of that offer; loss of the first MANIFEST is normally recovered by sender reoffer, not a request for an unknowable ID.

### 3.1 MANIFEST (type 1)

Ordinary body offsets (relative to payload):

| Offset | Size | Field |
|---:|---:|---|
| 0 | 8 | L: total original object length |
| 8 | 4 | C: nominal chunk length |
| 12 | 4 | B: maximum encoded frame budget for this transfer |
| 16 | 32 | whole-object SHA-256 |
| 48 | 4N | CRC-32C values, increasing chunk index |
| 48+4N | 32 | tag M (follows the body) |

Derive N from L and C per [capacity rules](RESOURCE_LIMITS.md).
The empty object MUST carry SHA-256 of empty bytes. The full manifest is
immutable, including B. No pagination fields or encoded chunk count.

### 3.2 REQUEST_MANIFEST (type 2)

Empty payload. Request exactly the existing MANIFEST; no negotiation or altered metadata.

### 3.3 DATA (type 3)

Payload starts with u32 chunk index i, then exact chunk bytes of length min(C,L-iC). No offset, separate length, hash field, request token or padding. Require 0 <= i < N, exact length, valid frame CRC, manifest CRC, and any applicable recovery SHA-256. The receiver MUST have accepted the transfer and be in a receiving or repair phase. No individual request history is consulted. Ignore unknown and already validated chunks without buffering or overwriting. Apply repair checks regardless of when the DATA was sent.

### 3.4 REQUEST_DATA (type 4)

Payload is exactly ceil(N/8) bytes. Chunk i corresponds to bit `(i mod 8)` (least-significant bit = bit 0) of byte `floor(i/8)`. One means request transmission; zero means no request, not acknowledgment or cancellation. Unused high bits of final byte MUST be zero. At least one bit MUST be set; empty/all-zero requests invalid. Requests can overlap; no sequence number, cumulative semantics, or per-chunk ACK. Sender can coalesce pending bits by OR and emits each requested chunk at most once per pending bit, clearing it on handoff. Later requests may set the bit again. Example N=10, indexes 0, 3, 8 => `09 01`.

### 3.5 REQUEST_RECOVERY (type 5)

Empty payload. Requests full SHA-256 chunk manifest; receiver only emits in exceptional recovery state. Sender generates and caches the verified list as specified in the state machine. No negotiation or partial requests.

### 3.6 RECOVERY_MANIFEST (type 6)

Recovery body: N consecutive 32-byte SHA-256 digests in chunk order.
Total frame length is 64+32N, including the tag. Accept only in the phases
defined by the state machine. Ordinary chunk CRCs still apply in repair.

### 3.7 COMPLETE (type 7) and COMPLETE_ACK (type 8)

Each is exactly one 32-octet tag as defined in §2.1. Verify the tag against
the retained M and the exact received header. COMPLETE asserts verified
durable reconstruction. COMPLETE_ACK asserts the sender durably recorded
that assertion. Terminal records retain M and B for retry and validation.

## 4. Validation order and malformed input

1. Check context, actual length (32 through the hard local frame cap), fixed
   header, supported version and type, reserved bits, exact payload length,
   and CRC. Check bounds before converting to a native index or allocating.
2. Resolve direction and eligible state without allocating transfer state.
   Other than MANIFEST, known-transfer messages must fit the retained B.
   MANIFEST instead uses its own declared B, even for duplicate or conflict
   classification. Hard local decoder capability limits apply in either
   case. Temporary admission quotas apply to new offers and acceptance.
3. Check type shape, scalar and contextual bounds. For MANIFEST, first
   require `P ≥ 80` and `(P−80) mod 4 = 0`. The encoded entry count is
   `n = (P−80)//4`. Check B and C against the scalar bounds and require
   `L ≤ 2^61−1`. Then require `L//C + (1 if L%C else 0) = n`.
   Check ordinary capacity by comparing the actual frame size to B and
   recovery capacity by requiring `n ≤ (B−64)//32`. Apply these checks
   before copying lists. Use the bounded n for subsequent count arithmetic.
   For RECOVERY_MANIFEST use the accepted N and M.
   Verify each applicable tag before creating an offer, classifying a
   conflict or acting on completion. DATA integrity and phase rules apply
   before any storage mutation.
4. Invalid, ineligible or unknown non-offer frames produce no durable
   mutation, deadline progress or automatic reply. Bounded diagnostics may
   be recorded. Valid duplicates and conflicts follow the state machine.

An unknown valid MANIFEST is eligible for bounded pending-offer storage
only if it passes the receiver admission limits in RESOURCE_LIMITS,
including the hard input cap for the declared B.
