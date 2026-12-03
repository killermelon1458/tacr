# Transport-Agnostic Chunking and Reconstruction (TACR)
## V1 specification — Draft 1 | 2026-12-02

**Status:** implementation-ready draft for independent implementation and review, not a frozen or qualified standard. TACR is a working name, not a registered project name. Wire version 1 is provisional until qualification. No production library is included.

TACR reconstructs arbitrary immutable byte objects over application-provided message exchange. It uses receiver-selected fixed chunks, CRC-32C checksums, mandatory whole-object SHA-256, and exceptional SHA-256 chunk recovery. It has no transport, identity, authentication, encryption, network address, discovery, or scheduler dependency.

### Reading order

1. [SPECIFICATION.md](SPECIFICATION.md): scope, guarantees and protocol contract.
2. [ARCHITECTURE.md](ARCHITECTURE.md): mandatory separation of generic functions and protocol.
3. [WIRE_FORMAT.md](WIRE_FORMAT.md): normative byte encoding, integrity and validation.
4. [RESOURCE_LIMITS.md](RESOURCE_LIMITS.md): exact capacity arithmetic and resource policies.
5. [STATE_MACHINE.md](STATE_MACHINE.md): normative lifecycle, requests, recovery, completion and retry.
6. [STORAGE_AND_PERSISTENCE.md](STORAGE_AND_PERSISTENCE.md): normative storage and restart guarantees.
7. [TEST_REQUIREMENTS.md](TEST_REQUIREMENTS.md): required qualification and fixture interpretation.
8. [IMPLEMENTATION_GUIDE.md](IMPLEMENTATION_GUIDE.md): suggested development order and application API.
9. [DESIGN_RATIONALE.md](DESIGN_RATIONALE.md), [FUTURE_EXTENSIONS.md](FUTURE_EXTENSIONS.md), [REFERENCES.md](REFERENCES.md): informative context.

`test-vectors/` contains checked-in JSON fixtures. `tools/generate_vectors.py` regenerates them using Python 3 standard library only; it is a fixture generator, not a protocol implementation. `tools/verify_vectors.py` independently checks the fixture encoding, math, integrity and selected rejection cases. `PACKAGE_SHA256SUMS.txt` lists package file digests (excluding itself). Run from this directory:

```sh
python3 tools/verify_vectors.py
python3 tools/generate_vectors.py --check
```

### Authority and handoff

The normative documents are SPECIFICATION, ARCHITECTURE, WIRE_FORMAT, RESOURCE_LIMITS, STATE_MACHINE, STORAGE_AND_PERSISTENCE and TEST_REQUIREMENTS. Each controls its named subject; a contradiction is a specification defect, not permission to select whichever interpretation is convenient. Fixtures illustrate and test the normative rules, not supersede them. Other documents are informative. MUST, MUST NOT, SHOULD, SHOULD NOT and MAY have their RFC 2119/8174 meanings when capitalized.

Implement a native library in your target language, not a wrapper around the generator. Keep a decision log for ambiguities; report conflicts before changing the wire format. Do not implement deferred features. Qualify independent implementations in both directions before freezing the draft; avoid copying one implementation's state machine into the other. No specific implementation language, dependency manager, license, repository layout or release policy is imposed by this package.
