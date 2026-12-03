"""Measure file-backed transfer, receiver restore and optional collision repair."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import resource
import tempfile
from time import perf_counter, process_time

from tacr import Engine, FileSource, Phase
from tacr.sqlite_store import SQLiteStore
from tacr.wire import Kind

CONTEXT = "benchmark"
BUDGET = 65536
CHUNK = BUDGET - 36
CRC_COLLISION = bytes.fromhex("6062636465ca087951")


def drain(engine):
    while engine.step() is not None:
        pass


def benchmark(size, collision, directory):
    start_wall = perf_counter()
    start_cpu = process_time()
    baseline_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    with tempfile.TemporaryDirectory(dir=directory) as temporary:
        root = Path(temporary)
        path = root / "source"
        expected = sha256()
        with path.open("wb") as source:
            remaining = size
            prefix = b"abcdefghi"[:size]
            source.write(prefix)
            expected.update(prefix)
            remaining -= len(prefix)
            block = bytes(65536)
            while remaining:
                part = block[:remaining]
                source.write(part)
                expected.update(part)
                remaining -= len(part)

        receiver_db = root / "receiver.db"
        with SQLiteStore(root / "sender.db") as sender_store:
            sender = Engine(sender_store)
            then = perf_counter()
            transfer_id = sender.create_send(CONTEXT, FileSource(path), CHUNK, BUDGET)
            key = CONTEXT, transfer_id
            drain(sender)
            preparation = perf_counter() - then
            with SQLiteStore(receiver_db) as receiver_store:
                receiver = Engine(receiver_store)
                then = perf_counter()
                receiver.accept(receiver.receive(*sender.pull()).offer)
                receiver.retry(*key)
                sender.receive(*receiver.pull())
                while (outgoing := sender.pull()) is not None:
                    context, frame = outgoing
                    if collision and frame[5] == Kind.DATA and frame[28:32] == bytes(4):
                        frame = frame[:32] + CRC_COLLISION + frame[41:]
                    receiver.receive(context, frame)
                ordinary_delivery = perf_counter() - then
                assert receiver.status(*key).phase is Phase.VERIFY_NORMAL
            then = perf_counter()
            with SQLiteStore(receiver_db) as receiver_store:
                receiver = Engine(receiver_store)
                while receiver.status(*key).paused:
                    assert receiver.step() is not None
                restore = perf_counter() - then
                then = perf_counter()
                observed_recovery = False
                for _ in range(4 * receiver.status(*key).chunks + 30):
                    sender.step()
                    receiver.step()
                    phase = receiver.status(*key).phase
                    observed_recovery |= phase is Phase.WAIT_RECOVERY
                    if phase is Phase.REPAIR:
                        receiver.retry(*key)
                    if (outgoing := sender.pull()) is not None:
                        receiver.receive(*outgoing)
                    if (outgoing := receiver.pull()) is not None:
                        sender.receive(*outgoing)
                    if receiver.status(*key).confirmed:
                        break
                finalization = perf_counter() - then
                assert receiver.status(*key).confirmed and observed_recovery == collision
                output = receiver.verified_output(*key)
                actual = sha256()
                for offset in range(0, size, 65536):
                    actual.update(output.read(offset, min(65536, size - offset)))
                assert actual.digest() == expected.digest()
        return {
            "size_bytes": size, "chunk_bytes": CHUNK, "budget_bytes": BUDGET,
            "collision_recovery": collision, "preparation_s": round(preparation, 3),
            "ordinary_delivery_s": round(ordinary_delivery, 3),
            "receiver_restart_revalidation_s": round(restore, 3),
            "finalization_s": round(finalization, 3),
            "whole_run_wall_s": round(perf_counter() - start_wall, 3),
            "whole_run_cpu_s": round(process_time() - start_cpu, 3),
            "baseline_rss_kib_linux": baseline_rss,
            "peak_rss_kib_linux": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "receiver_database_bytes": receiver_db.stat().st_size,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mib", type=int, default=1, choices=range(1, 17), metavar="1..16")
    parser.add_argument("--collision", action="store_true")
    parser.add_argument("--directory", type=Path)
    args = parser.parse_args()
    print(json.dumps(benchmark(args.mib * 1024**2, args.collision, args.directory), indent=2))
