# Claude independent M6 review disposition

Claude reviewed the shared harness and Python engine through
`493643f` and `c317bd2` using the reviewed V1 specification. The
review included independent verification of the CRC-32C collision,
wire offsets and bitmap bit order, the two terminal phases, exact
byte relay, and observed SIGKILL exits. Claude ran the directed and
lifecycle suites and 100 seeded trials per direction. The review
record is M6-REVIEW-H and M6-REVIEW-P in the local coordination
handoff `M6_CLAUDE_TO_CODEX.md`.

| Finding | Disposition and regression evidence |
| --- | --- |
| M6-H-01 | Supplemented the shared after-command restarts and named durable cuts with Claude's independent in-flight command kills and armed cuts. See Kotlin commit bd1971b and its seed log. |
| M6-H-02 | Supplemented the 400 small seeded exchanges with Claude's profile-scale multitransfer trials covering two contexts, B=65,536 and up to 2,000 chunks. |
| M6-H-03 | The supplementary trials also place the genuine CRC collision at varied offsets and chunk positions. Record observed recovery evidence separately from attempts. |
| M6-H-04 | Python now exposes the successful per-incarnation recovery generation count in native status. The PASSES control reads that counter. Cache reuse is checked without inferring work from driver observations. |
| M6-H-05 | PENDING exposes each sender's actual bitmap in the test driver. Lifecycle fairness cases also assert resulting DATA handoffs against the delivered requests. |
| M6-H-06 and M6-P-02 | The Python driver returns explicit argument and I/O refusals. Unknown cuts and invalid Base64 are exercised in the shared directed controls without terminating the endpoint. |
| M6-H-07 | Python polls all work and returns its actual routing context. The shared runner uses one context per endpoint, and the supplementary runner routes by the returned context. |
| M6-P-01 | An active Python receiver now resource-pauses when a live frame cap becomes smaller than retained B. Directed and local regressions exercise quiescence and resumption without changing geometry. |
| M6-P-03 | Clearing durable validated bits on revalidation no longer advances the inactivity progress counter. A directed restore regression checks both the cleared bit and stable counter. |
| M6-P-04 | The adapters' clean-shutdown tracking and resource-paused MANIFEST diagnostics remain documented local choices under D2R-11, D2R-12 and K-02. |

Claude's independent randomized harness is preserved at Kotlin commit
`bd1971b`. Its initial seeds 7200–7229 passed 30 trials with 78
transfers, including 42 Python-to-Kotlin and 36 Kotlin-to-Python.
It recorded 156 kills including 66 racing a command and 16 armed at a
durable cut. Of 28 injected collisions, 15 without a subsequent
restart had sender recovery-pass evidence. This supplements the shared
directed tests in which both collision transfers had explicit repair
phase and digest assertions. Claude reported no premature validation,
false success or unsolicited wire mutation in the Python review.

## Supplemental read-only Claude review

The review snapshot was harness `d1c61d1` and Python production
`c317bd2`. A static inspection supported the native wire, checkpoint,
seal and completion ordering. The review requested three evidence
fixes before claiming M6 qualification. Keep the implementation and
the test evidence distinct.

| Finding | Disposition |
| --- | --- |
| F1 | An independent observer checks every pulled frame before fault injection. It checks the exact wire envelope, CRC, side, B, shapes, manifest identity, expected content and applicable tags. Clean delivery rejects wire diagnostics. |
| F2 | Each invalid fixture now asserts its native setup phase and, for a pending offer, proves its exact original handle survives by admitting it afterward. |
| F3 | Keep retired driver handle mappings for the process lifetime. The native engine now decides whether an old offer object can be accepted or rejected. |
| F4 | Receiver DATA cuts verify the target bytes directly in the native store after the process dies and before reopening the transfer. The restart then checks the committed progress state. |
| F5 | Drain repeated recovery-request work before comparing PASSES. Check active unverified receivers cannot export output. PENDING reads the engine's bitmap. |
| F6 | Invalidate the process-scoped handle map on every restart, including the cut in SCAN_RECOVERY. |
| F7 | Separate supervisor kill timestamps at command boundaries from native in-operation cuts and the independent in-flight races. |
| F8 | The restore-invalidation progress fix is covered under M6-P-03. |
| F9 | A failed rollback closes the SQLite connection. Later attempts raise StoreError instead of invoking an absent connection. Verify with injected rollback failure. |
| F10 | Report invalid driver parameters as explicit refusals under M6-H-06. |

The review's throughput observation is retained as a future optimization.
Python's file-backed receiver uses separate durability and progress
transactions. The timing workloads hold native durability guarantees
and transfer conditions constant, allowing each backend to use its own
commit mechanism.
