# Required architectural separation (normative)

The boundary is about dependency direction and observable behavior, not class count or folder names. A small implementation may use functions in a few files, provided the same separation is testable.

```text
Application / routing / timers / security / transport / resource policy
                    |
V1 orchestration: offer, bitmap requests, retry, recovery, completion
                    |                     |
                    |             V1 codec + admission/capacity rules
                    |
Generic reconstruction + progress primitives
                    |
Generic chunk math / integrity / bounded byte-range storage
```

## A. Generic chunk mathematics

MUST compute layout for any representable finite object length and positive integer chunk size; no power-of-two assumptions, no V1 manifest cap, no application message budget. Functions should be pure and independently callable/testable. The generic layer may enforce checked numeric representation and valid ranges, but MUST NOT enforce V1 or deployment-specific quotas. Use integer arithmetic (RESOURCE_LIMITS gives definitions). Return range descriptors `(offset,length)` without reading or copying data. No array proportional to total object length is required. Boundary tests MUST include mathematically valid layouts that V1 rejects.

## B. Integrity and reconstruction primitives

MUST provide incremental CRC-32C and SHA-256, independent of message encoding; indexed reading/writing, exact-length checks, verification against caller-supplied expected integrity values, durable progress accounting via storage interfaces, and ordered whole-object hashing. A reconstruction primitive MUST NOT know whether data was requested, what message type carried it, whether manifests fit on wire, or how completion is acknowledged. It may accept chunks in any order from a caller and must not overwrite an already committed valid chunk unless explicitly invalidated by the caller's recovery logic. Verification and reconstruction MUST be possible without loading the whole object. Bounded bitmaps or storage-backed equivalent are permitted. No requirement to implement generic arbitrary nesting or virtual filesystem infrastructure.

## C. Byte-range storage

Separate read-only source and writable destination abstractions, with length, exact bounded positional reads/writes and a durability barrier/transaction mechanism. A source or destination can be a bounded view of another object: translate offset using checked addition; reject ranges outside the view. A view MUST NOT require an intermediate file or full copy. A resumable engine MUST provide a durable adapter satisfying the storage contract. Files and bounded memory fixtures are examples. Storage lifecycle, paths, allocation and permissions are application-local. Provide a commit or replay boundary that composes generic progress with opaque caller metadata. Provide isolation, recovery or readback of validated ranges under the failure model so the caller can restore conservative progress as specified in STORAGE_AND_PERSISTENCE.

## D. V1 codec and policy

Only this layer knows magic, version, types, byte order, bitmap wire convention, manifest layouts, exact frame lengths, V1 arithmetic limits and transfer budget. Validate before passing metadata to reconstruction. Resource policies are injected/configured at engine boundary; generic functions remain useful beyond them. Wire codec MUST be independently testable with fixtures and without storage or transport. Reject unsupported versions rather than silently reinterpreting them.

## E. V1 state machine

Owns admission, immutable transfer metadata, sender request scheduling, normal/recovery phases, application-triggered retry and deadline actions, completion handshakes, and terminal records. Use generic reconstruction primitives for byte work. Sender request gating is a V1 behavior. Generic reconstruction consumes authorized caller operations without consulting request history. State transitions are serialized per key. No sockets, sleep, transport-specific code or required background threads. Application controls scheduling and capacity, and can replace transport between messages without a protocol event.

## F. Extension isolation

MUST be possible to introduce a future manifest assembler or hierarchical coordinator by composing the generic layer without replacing chunk math or storage-range semantics. No V2 code, feature flags, recursive wire types or speculative negotiation are required. A future implementation may use different progress representations while retaining the same semantics. Do not make generic code allocate an entire manifest just because V1 uses single-message manifests.
