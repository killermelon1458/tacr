# TACR V1 Specification Draft 2

Candidate for independent specification review. Implementation readiness is
pending the revision-bound review. The wire format is provisional.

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

## Supporting material

- [Draft 1 changes](CHANGELOG.md)
- [Implementation guide](IMPLEMENTATION_GUIDE.md)
- [Design rationale](DESIGN_RATIONALE.md)
- [Future extensions](FUTURE_EXTENSIONS.md)
- [References](REFERENCES.md)
- [Validation and local package export](VALIDATION_REPORT.md)
