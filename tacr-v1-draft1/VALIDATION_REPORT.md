# Draft package validation

The fixture generator and independent fixture verifier were run successfully using Python 3. The verifier uses a table-driven CRC calculation, distinct from the bit-by-bit generator, and checks known external algorithm results, SHA-256, exact frame lengths, layouts, capacity boundaries, and structural rejection fixtures.

Results:

* 6 integrity vectors, including a same-CRC/different-SHA collision pair.
* 11 generic layouts, 17 capacity calculations, 14 admission boundary cases.
* 20 encoded wire frames spanning all eight message types.
* 20 structurally invalid messages confirmed rejected by the independent fixture verifier.
* 13 contextual rejection fixtures and 9 declarative lifecycle/recovery scenarios are supplied for implementation-level testing; they have not been executed against a transfer engine.
* All six JSON fixture files reproduce byte-for-byte with the generator.

This is a draft specification, not a reference implementation. No production protocol code, network tests, crash-persistence qualification, independent cross-language implementation, device throughput benchmark or independent spec audit has been completed. The generator and verifier are fixture tools only. The wire format and lifecycle must be audited and independently implemented before freeze. See TEST_REQUIREMENTS for the qualification gate.
