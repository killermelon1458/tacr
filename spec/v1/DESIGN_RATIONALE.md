# Design rationale (informative)

The project originally grew from a need for reliable chunk delivery over an HTTPS store-and-forward relay (ARQS) and general reuse over other paths, including local wireless and LAN. A generic protocol engine is preferable to embedding reconstruction in any particular transport or encryption layer. It does not assume identities, a reliable stream, ordering, connection state or continuous availability. A minimum contract still exists: app can route complete messages both ways eventually, with sufficient size and storage.

## Why not CFDP directly?

CFDP acknowledged mode supplies excellent prior art for selective recovery, transaction identity, metadata retransmission and positive completion acknowledgment. Its byte-range representation can adapt segmentation across links. We instead prefer immutable indexed pieces with explicit expected CRCs and simple durable bitmaps, similar in spirit to BitTorrent piece verification. We do not need CFDP wire compatibility, remote filestore semantics, or adaptive segmentation. The tradeoff is original lifecycle specification and test burden; borrow reliability reasoning, not the entire standard. Adaptive segmentation is useful when a path's hard message-size cap changes, not simply because bandwidth drops. V1 preserves fixed boundaries and relies on external framing or waits for a capable path.

## Why receiver requests?

A manifest is an explicit offer. A bitmap request both confirms admission and states exactly what the receiver wants. One additional round trip is accepted to avoid unknown-transfer buffering and unsolicited sender work. Accepted receivers can validate delayed data without a persisted request ledger. Receiver can request one index or all, and app controls pacing. This is not strict network credit: delayed requested data can arrive later. V1 deliberately excludes push mode; generic reconstruction has no request dependency, allowing a future protocol to change scheduling without rewriting it.

## Why two algorithms?

CRC-32C detects common accidental errors cheaply with four bytes per chunk. Whole SHA-256 provides final integrity; CRC collisions do not permit verified incorrect output when expected SHA is trustworthy. If final hash fails, request full SHA-256 chunk list once, identify mismatches and retransmit selectively. No xxHash, hash negotiation, truncation levels or Merkle proofs initially. Full recovery list trades bandwidth for one logical response, useful on intermittent links. Frame CRC protects the encoded message, including header and index. A fixed-header DATA transit fault confined to chunk bytes is correlated across both CRC checks. Transfer-bound SHA-256 protects both manifest types and separates completion purposes. Neither hash authenticates a peer. If expected digest is adversarially replaced, external authenticity is necessary. No measured performance claim; benchmark on old Android/embedded targets.

## Why arbitrary sizes and derived caps?

Pure integer arithmetic works for odd sizes as well as powers of two. App can precisely target its transport/encryption envelope. B is a maximum encoded frame, C raw data bytes; requiring both lists to fit B keeps V1 parsing and persistence simple without arbitrary fixed object ceiling. For tight B=C+36 and large C, Lcap scales approximately C²/32. The larger recovery list reduces the maximum chunk count to about one eighth of the ordinary-only bound at large B. At B=4096, C=4060 the cap is 126 chunks (511,560 bytes). Local quotas remain finite and must be separate from mathematical validity. Restricting power-of-two sizes would not significantly reduce property-test complexity.

## Why separation and durability?

Views over byte ranges enable file-backed/memory-backed objects and future hierarchical transfer without intermediate copies. Generic math does not know protocol limits. Wire validation and state machine own only V1 restrictions. A bit represents durable accepted bytes, not receipt in a socket. Completion is receiver verification, sender assertion receipt, and acknowledgment as separate facts. Retained terminal records recover lost ACKs after source deletion. Finite retention means arbitrarily delayed duplicates cannot always be recognized. Timeouts are local application policy because transport cadence ranges from milliseconds to hours.

## Why defer features?

Single complete manifests eliminate page tracking, partial metadata and page-conflict state. Fixed chunks eliminate arbitrary overlapping ranges. One repair phase avoids escalation trees. No algorithm negotiation, remote cancel, FEC, compression, transport selection or identity system. Minimalism is in behavior, not fragile hardcoded capacities. Qualify the smaller complete system before expanding it.
