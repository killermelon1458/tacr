# Codex adversarial Kotlin implementation review

> **Supplementary note (2026-12-03, added for publication; the review below is
> unchanged).** This is an AI-assisted review recorded at the time it was
> written. M6-K-IMPL-01, shown below as "Open", was subsequently **fixed** in
> Kotlin `dc986be`, `c18d687` and `32d9c04`; see the
> [M6 qualification report](QUALIFICATION.md) and
> [FINDING_RESOLUTIONS](../../decisions/FINDING_RESOLUTIONS.md).

Reviewed implementation baseline `7e27563` and driver checkpoint
`e98d4f3` against normative revision `0afdc1ff9bf2928e71a0708ace9517a31080f35f`.
The Kotlin maintainer owns implementation changes.

## M6-K-IMPL-01 — file-store reads can exceed record limits before validation

Open. Storage §4 requires bounded restore validation and Test Requirements
§7 includes corrupt persisted metadata and uncontrolled allocation.
`FileStateStore.read` calls `File.readBytes()` for any existing checkpoint
blob. `TacrEngine.load` and the retained manifest/recovery decoders check
shape after this allocation. A corrupted or oversized local metadata file
can therefore cause a large allocation before the decoder refuses it.
The same pattern reads an arbitrarily large session marker with
`readText()`. This is an implementation defect in the file adapter, with
no proposed wire or normative change.

Suggested regression: present an oversized sparse state blob and an
oversized session marker while using a constrained JVM heap. Verify
bounded rejection or quarantine of the record and conservative treatment
of the marker. Apply a documented native checkpoint-file bound that
preserves existing supported records, and use bounded reads even if a
file changes between a length check and the actual read.

## Additional review observations

- The default file resolver relies on its application-owned immutable
  reference contract. It detects changed length and checksums during
  protocol work. Recovery also checks the whole digest. A source path
  that an application can replace is outside that resolver contract.
- The destination resolver relies on the application's exclusive
  ownership of each accepted destination reference. The M6 driver
  allocates distinct references per admitted transfer.
- The POSIX state adapter propagates filesystem errors from supported
  directory fsync. Its fallback for runtimes without directory fsync
  remains a documented platform limitation.
- Sender gating, round-robin control classes and data cursor are
  separate. Receiver selection is intersected with durable holes at
  handoff. The shared harness observes the resulting wire frames.
