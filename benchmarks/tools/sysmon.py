#!/usr/bin/env python3
"""Low-overhead whole-system sampler (stdlib, /proc only) for runs on either machine.

Writes one JSON line per interval: wall time, per-CPU busy fraction, NIC byte rates for the
given interfaces, block-device write/read rates and fsync-relevant flush counts, MemAvailable.
Stop with SIGTERM/SIGINT. Overhead: one /proc read set per interval (default 0.5 s).
"""

import argparse
import json
import signal
import sys
import time


def cpu_times():
    out = {}
    for line in open("/proc/stat"):
        if line.startswith("cpu"):
            f = line.split()
            vals = list(map(int, f[1:]))
            idle = vals[3] + vals[4]
            out[f[0]] = (sum(vals), idle, vals[0] + vals[1], vals[2], vals[5] + vals[6])
    return out


def net(ifaces):
    out = {}
    for line in open("/proc/net/dev").readlines()[2:]:
        name, rest = line.split(":", 1)
        name = name.strip()
        if name in ifaces:
            f = rest.split()
            out[name] = (int(f[0]), int(f[8]))
    return out


def disk(devs):
    out = {}
    for line in open("/proc/diskstats"):
        f = line.split()
        if f[2] in devs:
            # reads completed, sectors read, writes completed, sectors written, flushes completed (field 20 if present)
            out[f[2]] = (int(f[3]), int(f[5]), int(f[7]), int(f[9]), int(f[18]) if len(f) > 18 else 0)
    return out


def mem_avail():
    for line in open("/proc/meminfo"):
        if line.startswith("MemAvailable:"):
            return int(line.split()[1])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--iface", action="append", default=[])
    ap.add_argument("--disk", action="append", default=[])
    ap.add_argument("--interval", type=float, default=0.5)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    signal.signal(signal.SIGINT, lambda *_: stop.append(1))
    f = open(a.out, "a", buffering=1)
    prev = (time.time(), cpu_times(), net(a.iface), disk(a.disk))
    while not stop:
        time.sleep(a.interval)
        cur = (time.time(), cpu_times(), net(a.iface), disk(a.disk))
        dt = cur[0] - prev[0]
        rec = {"t": cur[0], "dt": dt, "cpu": {}, "net": {}, "disk": {}, "mem_avail_kib": mem_avail()}
        for k, (tot, idle, user, sys_, irq) in cur[1].items():
            p = prev[1].get(k)
            if p and tot > p[0]:
                d = tot - p[0]
                rec["cpu"][k] = {"busy": 1 - (idle - p[1]) / d, "user": (user - p[2]) / d, "sys": (sys_ - p[3]) / d,
                                 "irq": (irq - p[4]) / d}
        for k, (rx, tx) in cur[2].items():
            p = prev[2].get(k)
            if p:
                rec["net"][k] = {"rx_MBps": (rx - p[0]) / dt / 1e6, "tx_MBps": (tx - p[1]) / dt / 1e6}
        for k, v in cur[3].items():
            p = prev[3].get(k)
            if p:
                rec["disk"][k] = {"read_MBps": (v[1] - p[1]) * 512 / dt / 1e6, "write_MBps": (v[3] - p[3]) * 512 / dt / 1e6,
                                  "writes_ps": (v[2] - p[2]) / dt, "flushes_ps": (v[4] - p[4]) / dt}
        f.write(json.dumps(rec) + "\n")
        prev = cur
    f.close()


if __name__ == "__main__":
    sys.exit(main())
