#!/usr/bin/env python3
"""Storage baselines in a disposable directory: sequential write/read throughput and durable-write latency.

* Sequential write: SIZE bytes in 1 MiB blocks, then fsync (throughput includes the final fsync).
* Sequential read: cold (after per-file POSIX_FADV_DONTNEED; no global cache drop) and warm.
* Durable-write latency: pwrite of N bytes + fdatasync / fsync, and the atomic-publication
  pattern (write temp, fsync, rename, fsync directory) used by file-backed state stores.
* SQLite: one small-row commit per transaction with journal_mode=DELETE, synchronous=EXTRA.
Files are removed afterwards. Stdlib only.
"""

import argparse
import json
import os
import platform
import sqlite3
import statistics
import subprocess
import time

T = time.perf_counter


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]


def lat_summary(xs):
    ms = [x * 1000 for x in xs]
    return {"n": len(ms), "median_ms": statistics.median(ms), "p90_ms": pct(ms, 90), "p99_ms": pct(ms, 99),
            "min_ms": min(ms), "max_ms": max(ms), "mean_ms": statistics.fmean(ms)}


def seq(path, size, block=1 << 20):
    buf = os.urandom(block)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    t0 = T()
    left = size
    while left:
        n = min(block, left)
        os.write(fd, buf[:n])
        left -= n
    t_written = T()
    os.fsync(fd)
    t1 = T()
    os.close(fd)
    out = {"write_MiBps_incl_fsync": size / (t1 - t0) / 2**20, "write_MiBps_to_cache": size / (t_written - t0) / 2**20,
           "final_fsync_s": t1 - t_written}
    for label in ("cold", "warm"):
        fd = os.open(path, os.O_RDONLY)
        if label == "cold":
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        t0 = T()
        while os.read(fd, block):
            pass
        out[f"read_{label}_MiBps"] = size / (T() - t0) / 2**20
        os.close(fd)
    os.unlink(path)
    return out


def sync_latency(d, size, n, kind):
    path = os.path.join(d, f"lat-{kind}-{size}")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.ftruncate(fd, size * n)
    os.fsync(fd)
    buf = os.urandom(size)
    xs = []
    for i in range(n):
        t0 = T()
        os.pwrite(fd, buf, i * size)
        (os.fdatasync if kind == "fdatasync" else os.fsync)(fd)
        xs.append(T() - t0)
    os.close(fd)
    os.unlink(path)
    return lat_summary(xs)


def rename_latency(d, n, size=256):
    xs = []
    dfd = os.open(d, os.O_RDONLY | os.O_DIRECTORY)
    buf = os.urandom(size)
    for i in range(n):
        t0 = T()
        tmp, final = os.path.join(d, "blob.tmp"), os.path.join(d, "blob")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.write(fd, buf)
        os.fsync(fd)
        os.close(fd)
        os.rename(tmp, final)
        os.fsync(dfd)
        xs.append(T() - t0)
    os.close(dfd)
    os.unlink(os.path.join(d, "blob"))
    return lat_summary(xs)


def sqlite_latency(d, n):
    path = os.path.join(d, "lat.db")
    db = sqlite3.connect(path, isolation_level=None)
    db.execute("PRAGMA journal_mode = DELETE")
    db.execute("PRAGMA synchronous = EXTRA")
    db.execute("CREATE TABLE t (k INTEGER PRIMARY KEY, v BLOB)")
    xs = []
    for i in range(n):
        t0 = T()
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT OR REPLACE INTO t VALUES (?, ?)", (i % 8, os.urandom(64)))
        db.execute("COMMIT")
        xs.append(T() - t0)
    db.close()
    for f in (path, path + "-journal"):
        if os.path.exists(f):
            os.unlink(f)
    return lat_summary(xs)


def device_info(d):
    info = {"dir": d}
    try:
        src = subprocess.run(["findmnt", "-n", "-o", "SOURCE,FSTYPE,OPTIONS", "-T", d], capture_output=True, text=True).stdout.split()
        info.update({"source": src[0], "fstype": src[1], "mount_options": src[2]})
        dev = os.path.basename(src[0]).rstrip("0123456789")
        if dev.startswith("nvme"):
            dev = dev.rstrip("p")
        info["model"] = open(f"/sys/block/{dev}/device/model").read().strip()
        info["rotational"] = open(f"/sys/block/{dev}/queue/rotational").read().strip()
        info["scheduler"] = open(f"/sys/block/{dev}/queue/scheduler").read().strip()
        st = os.statvfs(d)
        info["free_gib"] = st.f_bavail * st.f_frsize / 2**30
    except Exception as e:  # informational only
        info["error"] = repr(e)
    return info


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dir", required=True)
    ap.add_argument("--size-mib", type=int, default=1024)
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--repeat", type=int, default=3)
    a = ap.parse_args()
    d = os.path.join(a.dir, "storage-baseline")
    os.makedirs(d, exist_ok=True)
    st = os.statvfs(d)
    if st.f_bavail * st.f_frsize < (a.size_mib << 20) * 4 + (8 << 30):
        raise SystemExit("not enough free space for a bounded baseline")
    rec = {"host": platform.node(), "kernel": platform.release(), "device": device_info(d), "size_mib": a.size_mib,
           "seq": [seq(os.path.join(d, "seq.bin"), a.size_mib << 20) for _ in range(a.repeat)],
           "latency": {}}
    for size in (4096, 65536, 1 << 20):
        for kind in ("fdatasync", "fsync"):
            rec["latency"][f"pwrite{size}+{kind}"] = sync_latency(d, size, a.n, kind)
    rec["latency"]["atomic_rename_publish"] = rename_latency(d, a.n)
    rec["latency"]["sqlite_commit_extra"] = sqlite_latency(d, a.n)
    os.rmdir(d)
    print(json.dumps(rec, indent=1))


if __name__ == "__main__":
    main()
