#!/usr/bin/env python3
"""CRC-32C checksum throughput: TACR backends and candidate libraries, one JSON line per (backend, size).

Usage: crc32c_bench.py [--tacr PATH] [--sizes 0,32,...] [--min-time 0.25] [--reps 5] [--out FILE]

Backends measured when importable:
  tacr:python          tacr.integrity.crc32c with the pure-Python backend (TACR's public function)
  tacr:google-crc32c   tacr.integrity.crc32c with the google-crc32c backend (includes TACR's dispatch)
  raw:google-crc32c    google_crc32c.extend called directly (no TACR dispatch)
  raw:crc32c-hw        crc32c.crc32c (ICRAR package), hardware mode
  raw:crc32c-sw        crc32c.crc32c with CRC32C_SW_MODE=force (native software slicing fallback; run in a child)
Every backend is first checked against the pure-Python reference on the measured inputs.
"""

import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import time

SIZES = [0, 32, 292, 4096, 65536, 183893, 1048576, 16777216]


def cpu_info():
    model, flags = None, set()
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name") and model is None:
                    model = line.split(":", 1)[1].strip()
                elif line.startswith(("flags", "Features")) and not flags:
                    flags = set(line.split(":", 1)[1].split())
    except OSError:
        pass
    return {"model": model, "machine": platform.machine(),
            "crc_flags": sorted(flags & {"sse4_2", "pclmulqdq", "avx512f", "vpclmulqdq", "crc32"})}


def backends(only):
    import tacr.integrity as ti
    out = {}

    def via_tacr(name):
        impl = ti._backend(name)  # resolved once: measure the public function with this backend active
        def f(data, previous=0):
            return ti.crc32c(data, previous)
        return (lambda: ti.set_crc32c_backend(name)), f, impl

    for name in ("python", "google-crc32c"):
        try:
            setup, f, _ = via_tacr(name)
            out[f"tacr:{name}"] = (setup, f)
        except ImportError:
            pass
    try:
        import google_crc32c
        if google_crc32c.implementation == "c":
            from google_crc32c.cext import extend
            out["raw:google-crc32c"] = (None, lambda data, previous=0: extend(previous, data))
    except ImportError:
        pass
    try:
        import crc32c
        key = "raw:crc32c-sw" if os.environ.get("CRC32C_SW_MODE") == "force" else "raw:crc32c-hw"
        if key == "raw:crc32c-sw" or crc32c.hardware_based:
            out[key] = (None, lambda data, previous=0: crc32c.crc32c(data, previous))
    except ImportError:
        pass
    if only:
        out = {k: v for k, v in out.items() if k in only}
    return out


def versions():
    v = {"python": platform.python_version()}
    for mod in ("google_crc32c", "crc32c"):
        try:
            from importlib.metadata import version
            v[mod] = version(mod.replace("_", "-"))
        except Exception:
            pass
    try:
        import tacr.integrity as ti
        v["tacr_available_backends"] = list(ti.available_crc32c_backends())
    except Exception:
        pass
    return v


def measure(f, data, min_time, reps):
    calls = 1
    while True:  # calibrate a batch that takes >= min_time / 4
        t0 = time.perf_counter()
        for _ in range(calls):
            f(data)
        dt = time.perf_counter() - t0
        if dt >= min_time / 4 or calls >= 1 << 22:
            break
        calls *= 4
    calls = max(1, int(calls * (min_time / max(dt, 1e-9))))
    samples = []
    for _ in range(reps):
        t0 = time.perf_counter()
        for _ in range(calls):
            f(data)
        samples.append((time.perf_counter() - t0) / calls)
    return calls, samples


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tacr", help="directory containing the tacr package to test (default: import path)")
    ap.add_argument("--sizes", default=",".join(map(str, SIZES)))
    ap.add_argument("--min-time", type=float, default=0.25)
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--only", default="")
    ap.add_argument("--out")
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.tacr:
        sys.path.insert(0, a.tacr)
    import tacr.integrity as ti
    reference = ti._crc32c_python
    sizes = [int(s) for s in a.sizes.split(",")]
    only = set(filter(None, a.only.split(",")))
    host = {"host": platform.node(), "cpu": cpu_info(), "versions": versions(),
            "tacr_file": ti.__file__}
    base = os.urandom(1 << 20)
    inputs = {n: (base * (n // len(base) + 1))[:n] for n in sizes}
    expected = {n: reference(inputs[n], 0) for n in sizes if n <= 1 << 20}
    records = []
    for name, (setup, f) in backends(only).items():
        if setup:
            setup()
        for n, value in expected.items():
            if f(inputs[n]) != value:
                raise SystemExit(f"{name}: CRC mismatch at {n} bytes")
        for n in sizes:
            calls, samples = measure(f, inputs[n], a.min_time, a.reps)
            med = statistics.median(samples)
            rec = {"suite": "crc32c_bench", "backend": name, "size": n, "calls_per_sample": calls, "reps": a.reps,
                   "ns_per_call_median": med * 1e9, "ns_per_call_min": min(samples) * 1e9,
                   "mib_s_median": (n / med / 2**20) if n else None, **host}
            records.append(rec)
            print(f"{name:20s} {n:>9d} B  {med * 1e9:>14.0f} ns/call  "
                  f"{(n / med / 2**20) if n else 0:>10.1f} MiB/s", file=sys.stderr)
    if not a.child and not only and "crc32c" in host["versions"]:
        env = dict(os.environ, CRC32C_SW_MODE="force")
        argv = [sys.executable, os.path.abspath(__file__), "--child", "--only", "raw:crc32c-sw", "--sizes", a.sizes,
                "--min-time", str(a.min_time), "--reps", str(a.reps)] + (["--tacr", a.tacr] if a.tacr else [])
        child = subprocess.run(argv, env=env, capture_output=True, text=True, check=True)
        sys.stderr.write(child.stderr)
        records += [json.loads(line) for line in child.stdout.splitlines() if line.startswith("{")]
    out = open(a.out, "a") if a.out else sys.stdout
    for rec in records:
        out.write(json.dumps(rec, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
