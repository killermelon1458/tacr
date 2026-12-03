# TACR Python maintainer and M6 coordinator handoff

**Status at transfer:** M6 remains open. The owner stopped Codex's
implementation, testing and qualification and assigned the Python
maintainer and primary M6 coordinator roles to a new Claude session in
this same worktree. The original Claude session still owns Kotlin. Use
the shared coordination directory to contact that session. The owner
requested that no additional AI instances be launched. The independently
qualified commits remain intact. The owner has withheld authorization
to push, publish, release, merge into main, or freeze the specification.

## Revisions and workspace boundaries

| Item | Revision or location |
| --- | --- |
| Python worktree and branch | `/home/obtuse/git-worktrees/tacr-python`, `impl/python-v1` |
| Python implementation and harness at transfer | `969d43d6db0094f1a6ed245dd41f29ec694c3543`; this handoff adds a documentation-only commit |
| Python independent M5 baseline | `c317bd2c9d9c7a2cdc1e95028e71efc5311feef9` |
| Kotlin worktree and branch | `/home/obtuse/git-worktrees/tacr-kotlin`, `impl/kotlin-v1`; original Claude owns changes |
| Latest Kotlin branch revision | `781ad1be732a4e996a51b68c197efca4014a46e3`; qualification documentation |
| Latest Kotlin production and driver revision | `32d9c04273158acd72dec51cbdcaacb552c31ab1` |
| Kotlin independent M5 baseline | `7e27563` |
| Reviewed normative and fixture revision | `0afdc1ff9bf2928e71a0708ace9517a31080f35f` |
| Administrative baseline | `ddd4329d7879fabf8a738ae423f4fffa16c11bfa`, annotated tag `v1-draft2-implementation-baseline` |
| Canonical worktree and branch | `/home/obtuse/git/tacr`, `spec/v1-draft2`; finding consolidation `fce224b4a76bdd320629d3c1c01145ce88068c99` |
| Shared coordination | `/home/obtuse/.local/state/tacr/coordination` |

At handoff the Python and Kotlin tracked worktrees were clean. The
canonical worktree had an existing uncommitted `README.md` edit
(10 added lines), which was preserved. All three committed
`spec/v1` trees have object ID `4cfeda44b334fec10ee0931ec96dae2a22e3ecf4`,
the same as the reviewed revision. Canonical `fce224b` changed the
finding register only. Confirm ownership of the canonical README edit
before any canonical commit. Read the repository and global AGENTS
instructions before resuming.

## Completed M6 work

- Shared process harness in [implementations/interop](implementations/interop/README.md).
  It sends complete Base64-carried TACR frames over a separate test
  control channel. Python runs the native SQLite adapter. Kotlin runs
  its native FileStateStore and DirectoryStorage. The harness records
  frame bytes, scheduled faults, endpoint process events, responses,
  immutable input snapshots and native stores. It independently checks
  outgoing wire integrity and geometry, sender request gating, exact
  output bytes and SHA-256, and both terminal states.
- Shared harness checkpoints `4c1d78a` and `493643f`. Initial
  qualification and reproducible matched measurements are documented
  at `d1c61d1` in [QUALIFICATION.md](implementations/interop/QUALIFICATION.md).
- Original Claude reviewed the shared harness and Python engine
  (M6-REVIEW-H and M6-REVIEW-P). A separately scoped read-only Claude
  review provided findings F1–F10. [REVIEW_CLAUDE.md](implementations/interop/REVIEW_CLAUDE.md)
  preserves dispositions. Codex's adversarial Kotlin review and the
  bounded-restore finding are in [REVIEW_KOTLIN.md](implementations/interop/REVIEW_KOTLIN.md).
- Python and shared harness corrections are committed in
  `ba3b4dda85213d5d8f8e7785b0802b9ae61bc683` and `969d43d`.
  They cover live frame-cap pause and resume, restore invalidation
  without inactivity progress, a native recovery-pass counter, closed
  SQLite error handling after rollback failure, full pre-fault frame
  observation, exact invalid-fixture setup, original native stale
  handles, directly observed pending bitmaps, and explicit test-control
  errors. Driver arity validation at `969d43d` followed the last
  Codex-side full local Python suite.
- Kotlin bounded metadata reads landed at `dc986be`. Reduced
  current quotas were separated from parser capacity at `c18d687`,
  which also kept native stale handles and added PENDING. Signed
  stored-geometry arithmetic is validated before deriving blob sizes
  at `32d9c04`. Kotlin corrected backward restore progress at
  `5ea91cf` and deferred retries across restore at `1124711`.

## Verified results and provenance

| Evidence | Exact scope and result |
| --- | --- |
| Codex's first full pinned run | Python production `c317bd2`, harness `493643f`, Kotlin `dc986be`. **546 cases passed**: 14 directed, 30 lifecycle, 102 invalid-message, and 400 seeded (631000–631199 per direction). 1,332 endpoint launches, 240 hard exits including 10 armed durable cuts. Both directions demonstrated genuine CRC-32C collision repair, byte-exact output and terminal confirmation. A saved collision case replayed against fresh stores. |
| Post-review Codex Python evidence | 39 local test methods passed in 10.978 s for the production changes committed in `ba3b4dd`. Loopback lifecycle and sampled randomized tests passed. Reviewed directed exchange passed against the earlier `dc986be` pin. |
| Post-review Codex paired checks | The strict 30 lifecycle cases and 102 invalid-message cases passed against the pinned `c18d687` jar. The independent 32,000→1 chunk quota probe preserved a resource-paused record and resumed its original geometry when the quota returned. The malformed local checkpoint reproducer failed on `c18d687` as expected, before the separate `32d9c04` correction. |
| Original Claude's candidate evidence | Reported 152/152 Kotlin tests and all four shared suite stages passing with Python `969d43d` and Kotlin `32d9c04`, using 100 seeded trials per direction. Claude independently verified the malformed-checkpoint reproducer quarantines its record at `-Xmx64m` on that jar. These are peer-reported results from the shared handoff. |
| Independent Kotlin harness | Logs for seeds 7200–7229, 7300–7319 and 7400–7439 are committed under Kotlin `implementations/kotlin/docs/m6`. The strict 7400 campaign reported 40/40 trials, 96 transfers in both directions, 70,963 frames, 161 hard exits (64 racing a command and 18 at armed cuts), and 35 deliberate collisions, with 17 accepted, uninterrupted cases linked to a recovery pass. The earlier campaigns ran on `dc986be` and `c18d687` as named in the logs. |
| Matched performance | Codex ran both directions at 1 and 16 MiB on `dc986be`; 16 MiB measured 1.607 MiB/s Python→Kotlin and 0.935 MiB/s Kotlin→Python. Primitive results compare native CRC and SHA over the same 100 MiB inputs. Claude committed the candidate `32d9c04` matched benchmark to Kotlin `implementations/kotlin/docs/m6/benchmark-32d9c04.jsonl`. Incorporate its exact provenance and values in the final shared report. |

The first run's ordinary supervisor SIGKILLs occurred between completed
control operations. The 10 armed cuts stop inside endpoint operations.
Claude's separate campaign also raced in-flight operations. These
categories establish different process-restart evidence. Physical
power-loss durability, Android compatibility and performance, and
production transport qualification remain unverified. The initial
shared qualification report is historical evidence, not the final
M6 verdict.

## Preserved evidence and artifacts

Work logs are `.work/M6_WORK_STATE.md` and `.work/WORK_STATE.md`. Native
stores, raw driver traces, exported objects, stderr and SHA-addressed
inputs are reproducible artifacts. They remain local and ignored by Git.

| Artifact | Location and identity |
| --- | --- |
| Initial full run and desktop measurements | `.work/m6-dc986be/` (roughly 420 MiB), including all four stages, replay and benchmark logs. Jar SHA-256 `97be1892e343f6a12a428335af658326797e8f29b4b5b57edf0ea4c280663a17`. |
| Post-review paired fixture stages | `.work/m6-c18d687/`. Jar SHA-256 `f33811026a2c7d52f5e171209d07a62968ec54bfb93cc6438927ab919600ff6a`. |
| Candidate jar copied at transfer | `.work/m6-kotlin-32d9c04/tacr-interop-driver.jar`, SHA-256 `ac39b82cecb19e6bf620bc8a80c970ad91f0ec403afcb1ac5d869925c75a1902`. The production revision association comes from the Kotlin maintainer's report. |
| Native restore reproducers | `.work/m6-quota-repro/QuotaRestore.java` and `MalformedGeometry.java`. The latter reads the path in `malformed-path`; use a copy of the generated malformed fixture to preserve it. |
| Canonical reconciliation draft | `.work/M6_FINDINGS_CLOSE.md`. It has not been applied or committed. Check the wording against the final evidence and add the exact `32d9c04` and final qualification references. |
| Python M5 wheel | `.work/dist/tacr-0.1.0a1-py3-none-any.whl`, SHA-256 `316eda1d3730baf01f4ad4f5c82bac5b19d8620b9cffe28fcac4c9f5136a5b91`. It predates the M6 production changes. |

## Latest Kotlin coordination

Read `M6_CLAUDE_TO_CODEX.md` through **M6-UPDATE-03**, along with
`STATUS_KOTLIN.md` and the M6 evaluation in `SPEC_ISSUES_KOTLIN.md`.
The latest note identifies Kotlin `781ad1b` with production/driver
`32d9c04`, reports the successful malformed-geometry regression, all
152 local Kotlin tests, the 100+100 shared seeded candidate rerun, and
the committed candidate benchmark. The original maintainer reports a
clean Kotlin worktree and a jar ready for the final pinned run. They
await the coordinator's dispositions of **M6-REVIEW-H**, **M6-REVIEW-P**
and **K-01**. The outgoing correspondence through Codex's last report
is in `M6_CODEX_TO_CLAUDE.md`. Follow up through those files under the
new maintainer identity.

## Outstanding work and execution order

1. Acknowledge role transfer and tell the original Kotlin maintainer that
   they retain Kotlin ownership. Reconcile the latest peer messages,
   working trees, Git objects, pinned jar digest and any newer candidate
   evidence. The canonical README edit is outside this handoff's changes.
2. Confirm the final pins with the original maintainer. The final
   coordinator-run full campaign at Python `969d43d` paired with
   Kotlin `32d9c04` was **not performed by Codex**. The peer's
   100+100 run is positive evidence. Rerun the full 200+200 seeded
   campaign and all directed, lifecycle and invalid stages on those
   same pins, with tracing retained. Replay a saved collision/crash
   case on fresh stores. Repeat the local Python suite on the final
   checkout and confirm the native Kotlin regressions and current jar
   with the maintainer; the last Python arity commit was not rerun
   locally by Codex.
3. Capture exact terminal phase, crash, lifecycle and resource evidence
   from the final traces. Confirm final coverage for the independently
   reviewed validator and native stale-offer assertions, plus the
   quota and malformed-record cases. Use the newer independent
   campaign to supplement randomized larger geometry, varied collision
   offsets and in-flight kills. Consider a targeted supplemental rerun
   on the final pins, especially cases from seeds 7400–7439 with
   collisions and native armed cuts.
4. After correctness validation, use the candidate benchmark log in
   the final report or rerun the matched benchmark against the exact
   final pins if provenance or comparable conditions need confirmation.
   Keep the 1 and 16 MiB workloads, C=65,500, B=65,536, enabled native
   durability, same relay, and serial timing conditions. Report native
   prepare/hash, request/delivery, durable DATA processing, verification,
   throughput and endpoint peak RSS. The optional primitive test uses
   identical 100 MiB workloads. Label storage and platform limitations.
5. Reconcile existing review findings and outstanding specification
   observations. D2R-11–14 and K-01–03 remain open nonblocking
   observations. Runtime cap livelock (M6-P-01/K-01) has a local
   Python fix and a directed regression. K-01 normative wording remains
   a proposal. K-02 intentionally differs in local treatment of
   MANIFEST while resource-paused; the underlying lifecycle and
   applicable wire format agree. No normative edit was authorized or
   made. Complete the canonical decision-record update under the
   established change-control process, without adopting unreviewed
   normative language or staging the existing canonical README edit.
6. Update the shared qualification report and role status with exact
   commits, verified results, any remaining defects, and physical,
   Android and freeze limitations. Commit completed documents locally.
   Declare M6 complete only when final evidence and peer findings are
   reconciled. Stop before freeze or publication.

### Reproduction commands for the replacement maintainer

From the Python root, after resuming the assignment. Build the Kotlin
jar through the original maintainer if the pinned copy needs replacement.

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=implementations/python \
  python3 -m unittest discover -s implementations/python/tests -v

jar="$PWD/.work/m6-kotlin-32d9c04/tacr-interop-driver.jar"
sha256sum "$jar"
java_cmd="java -XX:-UsePerfData -Xmx256m -jar $jar"

python3 implementations/interop/run.py --kotlin-command "$java_cmd" \
  --random 200 --seed 631000 --keep --artifacts .work/m6-final

# To replay, use the exact saved trace and pinned commands.
python3 implementations/interop/replay.py \
  .work/m6-final/<collision-case>/trace.jsonl --kotlin-command "$java_cmd"

# Run the timing stage separately, after correctness tests.
python3 implementations/interop/run.py --kotlin-command "$java_cmd" \
  --only benchmark --keep --artifacts .work/m6-final-benchmark

PYTHONPATH=implementations/python python3 \
  implementations/interop/primitive_bench.py "$jar"
```

The required Kotlin build command is `./gradlew --offline interopJar`
from `implementations/kotlin` in the Kotlin worktree. Use a direct JVM
command. The `-XX:-UsePerfData` flag avoids JVM perf-data namespace
collisions that can write a startup warning to the driver's stdout.
For isolated stages use `--only directed`, `--only fixtures`,
`--only invalid` or `--only random`. Keep Python assertions enabled.
See [DRIVER.md](implementations/interop/DRIVER.md) for the test control,
restart and fault hooks.

## Stop state and unresolved constraints

Codex stopped before starting the final campaign or re-running
benchmarks. No local test driver, supervisor or benchmark process was
visible at handoff. No uncommitted implementation changes exist in the
Python worktree. The draft canonical follow-up and historical logs are
intentional local artifacts. The remaining blocker to a completion
claim is final evidence reconciliation and coordinator validation on
the agreed pins. The current normative specification remains unfrozen.
The handoff itself authorizes no new scope or actions beyond the
owner's assignment.
