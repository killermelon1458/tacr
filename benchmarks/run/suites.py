#!/usr/bin/env python3
"""Benchmark suites. Usage: suites.py SUITE [SUITE ...]   (resumable: completed configs are skipped)."""

import json
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import orchestrate as o  # noqa: E402

KiB, MiB, GiB = 1 << 10, 1 << 20, 1 << 30
ARQS_PT = 183_893       # Pumping Tracker carrier (180 KiB wire_bytes), 45-byte context -> B = 183,929
ARQS_SRV = 196_007      # ARQS server default 256 KiB packet, same envelope -> B = 196,043
CHUNKS = [256, 512, 1 * KiB, 2 * KiB, 4 * KiB, 8 * KiB, 16 * KiB, 32 * KiB, 64 * KiB, 128 * KiB,
          ARQS_PT, ARQS_SRV, 256 * KiB, 1 * MiB]
PY_SQLITE_MAX_FRAME, PY_SQLITE_MAX_OBJECT = 1 * MiB, 64 * MiB
SOCK = f"unix:{o.LOCAL.root}/run/bench.sock"


def nchunks(L, C):
    return L // C + (1 if L % C else 0)


def min_budget(L, C):
    n = nchunks(L, C)
    return max(112, C + 36, 112 + 4 * n, 64 + 32 * n)


def valid(L, C, B):
    n = nchunks(L, C)
    return 112 <= B <= 2**32 - 1 and 1 <= C <= B - 36 and 112 + 4 * n <= B and 64 + 32 * n <= B


def supported(impl, storage, L, C, B):
    """Published implementation capabilities (not wire limits)."""
    if impl == "python" and storage == "durable":
        if B > PY_SQLITE_MAX_FRAME:
            return f"Python SQLiteStore max_frame {PY_SQLITE_MAX_FRAME} < B"
        if L > PY_SQLITE_MAX_OBJECT:
            return f"Python SQLiteStore max_object {PY_SQLITE_MAX_OBJECT} < L"
    if storage == "memory" and L > 2 * GiB - 64:
        return "in-memory destination is one ByteArray/bytearray"
    return None


def done_keys(suite):
    path = o.results_path(suite)
    keys = set()
    if os.path.exists(path):
        for line in open(path):
            r = json.loads(line)
            keys.add(r.get("tags", {}).get("key"))
    return keys


def skip(suite, key, why):
    o.append(suite + "_skipped", {"key": key, "reason": why})
    print(f"  skip {key}: {why}")


def run(suite, key, fn):
    if key in done_keys(suite):
        return
    try:
        recs = fn({"key": key})
        print("  " + o.summarize(recs), flush=True)
    except Exception as e:
        o.append(suite + "_errors", {"key": key, "error": repr(e), "trace": traceback.format_exc()[-3000:]})
        print(f"  ERROR {key}: {e!r}"[:600], flush=True)


# --------------------------------------------------------------------------- suites

def capacity_table():
    """Pure arithmetic: V1 capacity per chunk size at the tightest budget and at fixed budgets."""
    rows = []
    for C in CHUNKS:
        for label, B in (("tight", C + 36), ("B=64KiB", 65536), ("B=1MiB", MiB), ("B=4MiB", 4 * MiB)):
            if C > B - 36:
                rows.append({"C": C, "budget": label, "B": B, "valid": False, "reason": "C > B-36"})
                continue
            ncap = min((B - 112) // 4, (B - 64) // 32)
            rows.append({"C": C, "budget": label, "B": B, "valid": True, "Ncap": ncap, "Lcap": C * ncap})
        for L in (64 * KiB, MiB, 16 * MiB, 100 * MiB, GiB):
            B = min_budget(L, C)
            rows.append({"C": C, "L": L, "budget": "min", "B": B, "N": nchunks(L, C), "overhead_per_data_frame": 36,
                         "manifest_bytes": 112 + 4 * nchunks(L, C), "recovery_manifest_bytes": 64 + 32 * nchunks(L, C)})
    path = os.path.join(o.BENCH, "results", "capacity_table.json")
    json.dump(rows, open(path, "w"), indent=1)
    print("wrote", path, len(rows), "rows")


def fixed_budget():
    """Isolate chunk size: constant B, matched L."""
    s = "fixed_budget"
    plans = [  # (B, L, storage, impls)
        (MiB, 4 * MiB, "memory", ("kotlin", "python")),
        (MiB, 1 * MiB, "durable", ("kotlin", "python")),
        (4 * MiB, 16 * MiB, "memory", ("kotlin",)),
    ]
    for B, L, storage, impls in plans:
        for C in CHUNKS:
            if C > B - 36:
                C = B - 36  # "1 MiB" chunk at B = 1 MiB is represented by the largest valid C
            for impl in impls:
                key = f"{impl}/{storage}/B{B}/L{L}/C{C}"
                if not valid(L, C, B):
                    skip(s, key, "V1 capacity: layout invalid at this B")
                    continue
                if (why := supported(impl, storage, L, C, B)):
                    skip(s, key, why)
                    continue
                reps = 3 if impl == "kotlin" else 2
                if impl == "python" and storage == "durable" and C <= 1024:
                    reps = 1
                run(s, key, lambda t, impl=impl, L=L, C=C, B=B, storage=storage, reps=reps:
                    o.inproc(o.LOCAL, impl, L, C, B, storage=storage, reps=reps, suite=s, tags=t))


def representative():
    """Transport-representative: smallest valid B for each (L, C)."""
    s = "representative"
    for L in (64 * KiB, MiB, 16 * MiB):
        for C in CHUNKS:
            B = min_budget(L, C)
            for storage in ("memory", "durable"):
                for impl in ("kotlin", "python"):
                    key = f"{impl}/{storage}/L{L}/C{C}"
                    if (why := supported(impl, storage, L, C, B)):
                        skip(s, key, why)
                        continue
                    if impl == "python" and L == 16 * MiB and storage == "durable" and C < 4 * KiB:
                        skip(s, key, "time budget: Python durable at >4096 chunks (~10 fdatasync/chunk) covered at L=1MiB")
                        continue
                    if impl == "kotlin" and L == 16 * MiB and storage == "durable" and C < 1 * KiB:
                        skip(s, key, "time budget: Kotlin durable at >16384 chunks (~3 fsync/chunk) covered at L=1MiB")
                        continue
                    reps = 3 if impl == "kotlin" else 2
                    if impl == "python" and L == 16 * MiB:
                        reps = 1
                    run(s, key, lambda t, impl=impl, L=L, C=C, B=B, storage=storage, reps=reps:
                        o.inproc(o.LOCAL, impl, L, C, B, storage=storage, reps=reps, suite=s, tags=t))


def large():
    """Sustained throughput with large objects (transport-representative B)."""
    s = "large"
    for L in (100 * MiB, GiB):
        for C in (64 * KiB, ARQS_PT, 256 * KiB, MiB):
            B = min_budget(L, C)
            for storage in ("memory", "durable"):
                for cache in (("warm", "cold") if storage == "durable" else ("warm",)):
                    key = f"kotlin/{storage}/{cache}/L{L}/C{C}"
                    run(s, key, lambda t, L=L, C=C, B=B, storage=storage, cache=cache:
                        o.inproc(o.LOCAL, "kotlin", L, C, B, storage=storage, cache=cache, reps=3, warmup=1, suite=s, tags=t))
    # Python: sustained points only (CRC-bound ~2 MiB/s; 1 GiB takes ~10 min per transfer)
    for L, C, storage in ((100 * MiB, ARQS_PT, "memory"), (64 * MiB, ARQS_PT, "durable"), (GiB, MiB, "memory")):
        B = min_budget(L, C)
        key = f"python/{storage}/warm/L{L}/C{C}"
        if (why := supported("python", storage, L, C, B)):
            skip(s, key, why)
            continue
        run(s, key, lambda t, L=L, C=C, B=B, storage=storage:
            o.inproc(o.LOCAL, "python", L, C, B, storage=storage, reps=1, suite=s, tags=t, timeout=4 * 3600))


PAIRS = (("python", "python"), ("kotlin", "kotlin"), ("python", "kotlin"), ("kotlin", "python"))


def adapter_null():
    """Adapter ceiling: same record sizes/counts, no TACR."""
    s = "adapter_null"
    for transport, listen in (("unix", SOCK), ("tcp", "127.0.0.1:47200")):
        for sp, rp in PAIRS:
            for C in (256, 4 * KiB, 64 * KiB, ARQS_PT, MiB):
                L = 256 * MiB if C >= 4 * KiB else 32 * MiB
                B = C + 36
                key = f"{sp}->{rp}/{transport}/C{C}"
                run(s, key, lambda t, sp=sp, rp=rp, listen=listen, L=L, C=C, B=B, transport=transport:
                    o.pair(o.LOCAL, sp, o.LOCAL, rp, listen, listen, L, C, B, reps=3, warmup=1, engine="null",
                           link="localhost" if transport == "tcp" else "local", suite=s, tags=t))


def cross_local():
    """All four pairings, two processes, Unix socket and localhost TCP."""
    s = "cross_local"
    for transport, listen in (("unix", SOCK), ("tcp", "127.0.0.1:47300")):
        for L, C in ((16 * MiB, 4 * KiB), (16 * MiB, 64 * KiB), (16 * MiB, ARQS_PT), (16 * MiB, MiB), (MiB, 4 * KiB)):
            B = min_budget(L, C)
            for storage in ("memory", "durable"):
                for sp, rp in PAIRS:
                    key = f"{sp}->{rp}/{transport}/{storage}/L{L}/C{C}"
                    why = supported(sp, storage, L, C, B) or supported(rp, storage, L, C, B)
                    if why:
                        skip(s, key, why)
                        continue
                    py = "python" in (sp, rp)
                    reps = 2 if py else 5
                    run(s, key, lambda t, sp=sp, rp=rp, L=L, C=C, B=B, storage=storage, transport=transport, listen=listen, reps=reps:
                        o.pair(o.LOCAL, sp, o.LOCAL, rp, listen, listen, L, C, B, storage=storage, reps=reps,
                               link="localhost" if transport == "tcp" else "local", suite=s, tags=t))
    # Kotlin pair large-object point to compare with in-process (pipelining across processes)
    for transport, listen in (("unix", SOCK), ("tcp", "127.0.0.1:47300")):
        for storage in ("memory", "durable"):
            L, C = GiB, MiB
            B = min_budget(L, C)
            key = f"kotlin->kotlin/{transport}/{storage}/L{L}/C{C}"
            run(s, key, lambda t, L=L, C=C, B=B, storage=storage, transport=transport, listen=listen:
                o.pair(o.LOCAL, "kotlin", o.LOCAL, "kotlin", listen, listen, L, C, B, storage=storage, reps=3, warmup=1,
                       link="localhost" if transport == "tcp" else "local", suite=s, tags=t))


def focused():
    """Repeated measurements at selected points, plus N-scaling (fixed C and B, varying L)."""
    s = "focused"
    # N-scaling: per-chunk cost vs chunk count (B = 4 MiB fixed so every L is valid)
    for impl, Ls in (("kotlin", (MiB, 2 * MiB, 4 * MiB, 8 * MiB, 16 * MiB, 30 * MiB)), ("python", (256 * KiB, MiB, 4 * MiB, 8 * MiB))):
        for L in Ls:
            C, B = 256, 4 * MiB
            key = f"nscale/{impl}/L{L}/C{C}/B{B}"
            run(s, key, lambda t, impl=impl, L=L, C=C, B=B: o.inproc(o.LOCAL, impl, L, C, B, reps=5 if impl == "kotlin" else 2,
                                                                     suite=s, tags={**t, "series": "nscale"}))
    # Repeated focused points (transport-representative B), memory and durable
    for L, C in ((16 * MiB, 4 * KiB), (16 * MiB, 64 * KiB), (16 * MiB, ARQS_PT), (16 * MiB, MiB), (MiB, ARQS_PT)):
        B = min_budget(L, C)
        for storage in ("memory", "durable"):
            for impl in ("kotlin", "python"):
                if impl == "python" and (L > MiB and storage == "durable" and C < 64 * KiB):
                    continue
                if (why := supported(impl, storage, L, C, B)):
                    skip(s, f"{impl}/{storage}/L{L}/C{C}", why)
                    continue
                key = f"rep/{impl}/{storage}/L{L}/C{C}"
                run(s, key, lambda t, impl=impl, L=L, C=C, B=B, storage=storage: o.inproc(
                    o.LOCAL, impl, L, C, B, storage=storage, reps=7 if impl == "kotlin" else 3, warmup=3 if impl == "kotlin" else 0,
                    suite=s, tags={**t, "series": "repeat"}))


SUITES = {f.__name__: f for f in (focused, capacity_table, fixed_budget, representative, large, adapter_null, cross_local)}

if __name__ == "__main__":
    os.makedirs(f"{o.LOCAL.root}/run", exist_ok=True)
    for name in sys.argv[1:]:
        print(f"== {name}", flush=True)
        SUITES[name]()
