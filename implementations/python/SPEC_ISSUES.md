# Specification issue notes

Revision `0afdc1ff9bf2928e71a0708ace9517a31080f35f`. The following four
observations remain open in the canonical finding register. Python uses
conservative local choices within existing normative behavior. No
normative changes were required by this implementation.

| Finding | Relevant requirement and Python choice | Qualification |
| --- | --- | --- |
| D2R-11 | Storage §4 and Wire §4. Drop input during restore revalidation, with no queue, reply, or progress publication. The application retries afterward. | Drop DATA during restore, then retry to verification. |
| D2R-12 | Storage §§1 and 4. Read back all durable validated bytes with the governing CRC or SHA and CRC checks, in one-chunk steps. | Inject changed neighbors and interrupt revalidation. Measure disk-backed restart readback. |
| D2R-13 | Core §3. Generate random 128-bit IDs by default and atomically reject collisions with any retained locally originated ID, independent of context. An application-supplied ID allocator must provide equivalent freshness. After purge, random uniqueness is probabilistic and the engine keeps no unbounded ID history. | Exercise duplicate allocation across contexts, role collisions and restoration of retained records. |
| D2R-14 | Lifecycle §2, Wire §4 and receiver capacity limits. For a live pending key, classify a different manifest as a local conflict after validating its actual frame cap and its own wire geometry, even when its declared B would prevent fresh admission. Preserve the original offer. | Exercise both pending and accepted conflicts, including actual frame size versus declared budget. |
