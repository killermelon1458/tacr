# TACR M6 process interoperability

The Python orchestrator launches the Python and Kotlin drivers as separate
Linux processes using their native durable stores. The drivers receive
complete wire messages via the test-only [control interface](DRIVER.md).
The orchestrator records raw outgoing frames and either delivers them
verbatim or applies a named, reproducible fault. Its assertions inspect
stage, exact frame bytes, sender request gating, and reconstructed bytes
and SHA-256 independently of either engine.

## Reproduce

Build the Kotlin driver from the intended local revision.

```sh
cd ~/git-worktrees/tacr-kotlin/implementations/kotlin
./gradlew --offline interopJar
```

Run the suite from the Python worktree. Use a pinned jar during a
qualification run so a concurrent Kotlin rebuild cannot change the peer.

```sh
python3 implementations/interop/run.py \
  --kotlin-command "java -XX:-UsePerfData -Xmx256m -jar /absolute/path/to/tacr-interop-driver.jar" \
  --random 200
```

Use `--only directed`, `--only fixtures`, `--only invalid`,
`--only random` or `--only benchmark` to isolate stages. Default seed is 631000. The seed
ranges apply independently to the two directions. Test-only
`--loopback` exercises the harness with two Python processes.

Failures preserve their exact trace, immutable inputs, driver stderr,
and persistent native store under `.work/m6`. Use `--keep` to retain
successful traces too. Replay on fresh native stores with the original
driver commands or provide command overrides for another build.

```sh
python3 implementations/interop/replay.py .work/m6/<case>/trace.jsonl
```

The timing workload holds message budget, chunk size, source content,
process relay and native durable mode constant across directions. The
measurements include control framing and harness overhead. Each adapter's
native commit mechanism retains its normal durability settings.

Compare the two libraries' native checksum and hash routines on a
matched 100 MiB in-memory workload. The peer jar supplies the actual
Kotlin implementation classes.

```sh
PYTHONPATH=implementations/python python3 implementations/interop/primitive_bench.py /absolute/path/to/tacr-interop-driver.jar
```
