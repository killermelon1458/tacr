# Implementation guide (informative)

## Start with primitives, not transports

1. Implement checked integer layout, range views, bitmap operations and CRC/SHA. Test independently, including layouts not allowed by V1.
2. Implement codec and admission capacity predicates. Use exact fixtures before state machine integration.
3. Implement receiver-driven in-memory normal transfer with explicit admission and request selection; integrate deterministic message simulator.
4. Implement persistent adapter, durable state and restore; test every boundary, then completion handshake and tombstones.
5. Implement exceptional SHA-256 recovery and collision fixtures. Qualify malformed input and resource bounds. Develop independent implementation and cross-language tests before freeze.

Example API (names and signatures illustrative, not ABI):

```text
create_send(context, source, chunk_size, message_budget) -> transfer_id
receive(context, frame) -> events / status
accept_offer(context, transfer_id, destination)
reject_offer(context, transfer_id)
request_manifest(context, known_transfer_id)
request_chunks(context, transfer_id, selection)
next_outgoing(context?, max_work?) -> frame + routing context or none
step_work(budget) -> events  # optional bounded hashing/IO work
retry(context, transfer_id, selection?)
status(context, transfer_id) -> phase, counts, reason
verified_output(context, transfer_id) -> stable read-only handle
expire(context, transfer_id)
cancel(context, transfer_id)
restore(storage)
purge(context, transfer_id)
```

Callers may use sync or async APIs. Serialize mutations per transfer. In an event-loop implementation large hashes can use bounded jobs; if sync, document worst-case blocking and let app choose worker. Do not hide background connections or timers. Application may poll statuses or subscribe to events. Return typed local error codes; do not invent wire error types. On incoming offers app checks context and size, decides whether to accept, and selects destination. On accepted nonempty transfer app chooses first subset and repeats on progress/retry. For pull-all policy, request all currently missing; for constrained peers select a small subset, then next. Avoid resetting timeout on duplicate messages. Application can batch independent outgoing frames in external transport container preserving boundaries.

## Example deployment profile (not a wire limit)

Desktop/mobile app might use B=1 MiB, C=B-36, max object 8 GiB (lower than derived cap), 4 active transfers per context, bounded aggregate storage, 1-frame pull. Embedded app might use B=4096, C=4060 and lower per-context limits. Both can interoperate at common budget chosen by app. Neither is mandated. Select timeouts by expected contact opportunities, not network RTT alone; for an asynchronous relay an hours-long deadline may be appropriate. App supplies absolute deadline, retry/backoff and separate terminal retention; for example 24 h active, 24 h confirmation wait, 7 d retained record, if those are appropriate for the app. They are illustrations, not recommended universal values. A device that is offline must reapply deadline on startup. If policy allows extension, explicitly extend before expiry. No default wire timers.

## Storage adapters

File-backed source can pin a stable immutable file or snapshot. File-backed destination preallocates or uses sparse storage, logical length exact. Journal or database stores bitmaps and metadata; data sync before bit commit. For memory-backed object use bounded array/view with no persistence claim. For a subsection use `base + offset` with checked bounds. Streaming hashing across file blocks and per-chunk CRC in one initial pass avoids loading object in memory. During rare recovery generate SHA list only on demand; receiver may hash stored chunks before response arrives as an optimization (restartable scratch; do not invalidate until list accepted). Cache recovery hashes only if resource policy permits. No required common database or on-disk format.

## Agent/programmer handoff

Read all normative files first. Keep protocol-specific admission out of generic chunk layout. Use established standard-library SHA-256 and verified CRC-32C implementation (not IEEE CRC-32); use hardware support if compatible, no mandatory native dependencies. Generate deterministic tests in target language, consume existing JSON fixtures without rewriting them to match your implementation. Implement storage fault injection and simulation before adding application transport adapters. Report decisions and spec defects with concrete counterexamples. Do not change wire codes or field widths independently. Publish no interoperability claim until cross-language verification. A production release should have an independently reviewed license and dependency policy; this package does not choose those.
