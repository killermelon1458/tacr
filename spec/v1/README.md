# TACR V1 Specification Draft 2

Draft 2 candidate after D2-REVIEW-01. Implementation readiness is pending
focused review of the corrected revision. The wire format is provisional.

TACR reconstructs immutable objects over application-provided message delivery.
The sender offers immutable chunk geometry. The receiver chooses which indexes
to request. Storage, transport, security and scheduling are application-local.

## Normative documents

- [Core specification](SPECIFICATION.md)
- [Architectural separation](ARCHITECTURE.md)
- [Wire format and integrity](WIRE_FORMAT.md)
- [Capacity and resource limits](RESOURCE_LIMITS.md)
- [Transfer lifecycle](STATE_MACHINE.md)
- [Storage and persistence](STORAGE_AND_PERSISTENCE.md)
- [Qualification requirements](TEST_REQUIREMENTS.md)

## Authority and handoff

Each listed normative document controls its named subject. A contradiction
between normative documents is a specification defect. Fixtures, examples,
tools and other supporting material describe and test the normative rules.
The normative text governs if they disagree. The capitalized terms MUST,
MUST NOT, SHOULD, SHOULD NOT and MAY have the meanings in RFC 2119 and
RFC 8174, as cited in [References](REFERENCES.md).

Build the implementation natively in its target language, independently
of fixture tooling and other implementation internals. Record and report
ambiguities before changing a wire interpretation. The V1 scope is defined
in the core specification. The freeze gate is defined in
[Qualification requirements](TEST_REQUIREMENTS.md#9-freeze-criteria).

## Supporting material

- [Draft 1 changes](CHANGELOG.md)
- [Implementation guide](IMPLEMENTATION_GUIDE.md)
- [Design rationale](DESIGN_RATIONALE.md)
- [Future extensions](FUTURE_EXTENSIONS.md)
- [References](REFERENCES.md)
- [Validation and local package export](VALIDATION_REPORT.md)
