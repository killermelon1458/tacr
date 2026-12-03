# Fixture interpretation

Decimal strings represent wide integers in chunk-math. Hex strings represent raw
bytes in transmission order. Wire vectors identify the active source offer by
name and give the exact frame and, where applicable, SHA-256 preimage. Empty
recovery covers codec shape only. The empty transfer never enters recovery with
a correct manifest and functioning storage.

Negative vectors give a named violated predicate, optional known MANIFEST,
endpoint state and hard local frame cap. When independent checks may report
more than one violation, `expected_first_check` names the first failed
check under the wire validation order. The ordinary budget case checks the
candidate's own B against actual size. An over-budget DATA frame is
rejected against retained B before inspecting its chunk shape. PENDING means unaccepted offer. Null
state with no known manifest means unknown key. The verifier's state predicates
cover the contexts in these fixtures. It is a package check, not a lifecycle
implementation. Truncation and extra-byte cases test length validation before
CRC. DATA byte mutations are synthetic corruption or storage-fault inputs.

Lifecycle scenarios are ordered actions on one endpoint with an implicit common
context. A harness binds offer handles to labels such as h1 and maps endpoint
states to its API. The `expect` object gives assertions immediately after the
operation or its modeled crash cut. Absent fields are unconstrained. Frames
returned by pull are dropped unless a later receive explicitly supplies one.
`request_indexes` replaces an exact frame assertion when only a mask is needed.
The harness drains required local work on `work` unless a cut is specified.
For restart tests, finish restore validation before checking active status.

- `setup` installs a consistent fixture state for the named role and manifest.
  A sender in OFFERED starts with its regular pending offer. A receiver with a
  supplied phase uses real source fixture bytes for valid ranges. VERIFIED
  starts with its regular pending COMPLETE. A REPAIR
  setup includes the corresponding recovery list.
- `receive` supplies a named exact frame. `local_cap`, when present, overrides
  the hard input cap for this operation. `accept` uses the specified handle
  and may also specify `local_cap`.
- `retry`, `pull`, `work`, `expire`, `release`, `restart`, `resume` and
  `purge` are endpoint operations. Setup and restart tests retain durable
  metadata. A `cache` value of volatile discards the old recovery cache
  on restart. `selection` is the explicitly selected missing subset.
- `repeat` injects a named `input` frame or the ordered list in `inputs` per
  iteration, then performs `pulls_per_input` pulls for the iteration.
  `handed_off_includes` is a set assertion over those pulls. The fairness
  traces use bounds for the example cursor and three-class round robin.
  Use the implementation's documented bound if it differs.
- `substitute_source` is a storage fault using only the chunk bytes in the
  named fixture. `cut` denotes the durable boundary where execution stops.
  `affected` reports every possibly damaged chunk under the adapter contract.
  `damage` instead changes a named neighbor without reporting affected ranges
  to the adapter. The harness applies the indicated first-byte XOR or
  replaces that chunk with the DATA fixture's bytes. The interrupted
  target chunk does not commit V.
  `completed_recovery_passes` counts successful full source computations
  within the active incarnation. It excludes ordinary manifest preparation.
