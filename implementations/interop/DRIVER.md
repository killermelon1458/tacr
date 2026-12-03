# M6 endpoint driver contract v1

Specification revision `0afdc1ff9bf2928e71a0708ace9517a31080f35f`.
Run each endpoint as a separate OS process with a private persistent
directory. The orchestrator may kill a process and run the same executable
with the same directory again. The driver is test code and calls the
production engine and native persistent adapter.

## Test control

Use UTF-8, one tab-delimited command per line on stdin, and one response line
on stdout, flushed per command. Send logs and diagnostics to stderr. On
startup print `READY<TAB>1`. Use `OK` followed by the result fields on
success and `ERR<TAB>reason` for refused application operations.
A dash denotes an absent field. Integers are decimal except for transfer IDs,
which are 32 lowercase hex digits. Contexts and filenames used by the test
suite are ASCII letters, digits, dots, underscores and hyphens. Files are
relative to the driver's private directory. Boolean result fields are
`0` or `1`.

The test control carries each complete opaque TACR frame as RFC 4648
standard Base64 without line breaks. Drivers decode Base64 and supply the
resulting bytes directly to the production receive API. When a driver pulls
an outgoing frame it returns those bytes verbatim through Base64. The
orchestrator sends it unchanged or explicitly applies a recorded fault.
Neither driver parses, canonicalizes or rewrites a transmitted frame.

| Request and fields | Result fields following OK |
| --- | --- |
| `SEND context id source C B` | ID. The harness writes an immutable file under `ROOT/source/source` before issuing SEND. |
| `IN context base64` | New offer handle or dash, then one local diagnostic or dash. Handles are valid only in this process incarnation and must not be reused in that process. Use the production offer object as the admission authority. |
| `ACCEPT handle destination` | No fields. Kotlin uses the destination reference under `ROOT/destination`; Python uses its engine-owned SQLite destination. |
| `REJECT handle` | No fields. |
| `SOLICIT context id` | No fields. Use the application's explicit request for a known manifest ID. |
| `STEP` | Boolean indicating work performed or more work immediately available. Use one bounded engine work call. |
| `PULL context` | Routing context and exact frame Base64, or one dash when no frame is available. The orchestrator only uses one context per endpoint per run, including simultaneous transfers. |
| `STATUS context id` | Phase, paused reason, validated count, total chunks, budget, progress sequence, verified, confirmed, terminal reason, release eligible. STATUS returns one dash for an unrecognized ID. Validated count is dash during revalidation. Paused is `RESTORE`, `RESOURCES`, `IO`, or dash. |
| `MISSING context id` | Comma-separated indexes in order, or dash when there are none. |
| `RETRY context id selection` | No fields. Selection is `*` for default, dash for an empty subset, otherwise comma-separated indexes. |
| `RESUME context id` | No fields. |
| `CANCEL context id`, `EXPIRE context id` | No fields. |
| `PURGE context id` | No fields. The caller may discard output as part of explicit purge. |
| `OUTPUT context id filename` | Number of bytes exported, or dash if no verified output is available. The driver copies through the engine's public verified-output API into `ROOT/export/filename` using bounded reads. The orchestrator compares bytes and computes SHA-256 independently. |
| `LIMITS frame max_object` | No fields. Set local input frame and object-size caps without touching wire data. A launch option `--frame N` sets the initial limit before restoring the engine. Disposable tests use caps that both adapters can represent. |
| `CLOSE` | No fields. Dispose of the production adapter normally and exit. |

The launch command accepts `ROOT [--frame N]`. For Kotlin, publish a direct
Java command or executable wrapper that uses `exec`, so the process pid is
the actual JVM. Gradle can build the driver, but the orchestrator must be able
to signal the endpoint JVM directly. Log stderr to a file per incarnation.
Terminal reasons and malformed-input diagnostics can differ locally where
the specification permits it.

## Directed fault extensions

The common harness exercises ordinary cuts by killing the endpoint after a
completed control request. The normative lifecycle cut fixtures additionally
need `ARM <cut>` to cause the next matching operation to exit at an existing
durable boundary and `DAMAGE <context> <id> <offset> <base64>` for deliberate
destination damage before restart. Driver fault adapters may use existing
test hooks or native storage fault wrappers. These controls must not cross the
TACR delivery layer. Exact extension names and scope are recorded in the
review request when the core handshake runs.

The common named cut controls are `ARM CHUNK_DURABLE` (after durable exact
bytes, before publishing receiver validation) and `ARM SCAN_CHECKPOINT`
(after the scan, before publishing the successor checkpoint).
An armed endpoint's exit must be visible to the supervisor.
`PASSES context id` returns the successful full recovery generation count
for a sender in the current active incarnation. Source files remain
application-owned. Tests remove them only after release eligibility or
alter them when deliberately exercising the source-change failure rule.

`PENDING context id` observes the sender's currently eligible DATA
bitmap as comma-separated indexes or a dash. It is a test-only
observation and performs no handoff.
