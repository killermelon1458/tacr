#!/usr/bin/env python3
"""Count storage synchronization system calls per role (strace -c), in separate instrumented runs.

strace slows the traced process, so these runs are excluded from all timing results.
Counts fsync, fdatasync, sync_file_range and msync of the traced process and its threads.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import orchestrate as o  # noqa: E402

SOCK = f"unix:{o.LOCAL.root}/run/sync.sock"
TRACE = ("fsync", "fdatasync", "sync_file_range", "msync")


def counts(path):
    out = {}
    for line in open(path):
        m = re.match(r"\s*[\d.]+\s+[\d.]+\s+\d+\s+(\d+)\s+(?:\d+\s+)?(\w+)\s*$", line)
        if m and m.group(2) in TRACE:
            out[m.group(2)] = int(m.group(1))
    return out


def main():
    os.makedirs(f"{o.LOCAL.root}/run", exist_ok=True)
    for impl in ("python", "kotlin"):
        for L, C in ((1 << 20, 65500), (1 << 20, 4096), (4 << 20, 4096)):
            B = max(C + 36, 64 + 32 * (-(-L // C)))
            for traced in ("sender", "receiver"):
                path = f"{o.LOCAL.root}/run/strace-{impl}-{traced}-{L}-{C}.txt"
                wrap = ("strace", "-f", "-qq", "-c", "-e", "trace=" + ",".join(TRACE), "-o", path)
                recs = o.pair(o.LOCAL, impl, o.LOCAL, impl, SOCK, SOCK, L, C, B, storage="durable", reps=1, warmup=0,
                              suite="syncs", s_wrap=wrap if traced == "sender" else (), r_wrap=wrap if traced == "receiver" else (),
                              tags={"instrumented": "strace", "traced": traced})
                c = counts(path)
                n = recs[0]["N"]
                total = sum(c.values())
                o.append("sync_counts", {"impl": impl, "role": traced, "L": L, "C": C, "B": B, "N": n, "syscalls": c,
                                         "total": total, "per_chunk": total / n, "note": "whole process lifetime incl. store open/close"})
                print(impl, traced, L, C, "N=", n, c, "per chunk %.2f" % (total / n))


if __name__ == "__main__":
    main()
