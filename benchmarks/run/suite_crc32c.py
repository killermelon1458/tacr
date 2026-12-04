#!/usr/bin/env python3
"""Focused before/after measurements for the optional Python CRC-32C backend (resumable).

Variants, run back to back per configuration so host drift affects both alike:
  alpha2  ~/tacr-bench/venv        published tacr 0.1.0a2 wheel (pure-Python CRC-32C)
  accel   ~/tacr-bench/venv-accel  tacr 0.1.0a3.dev0 (commit 9e84376) + google-crc32c 1.9.1
Kotlin endpoints always use the published 0.1.0-alpha.2 jar.

Usage: suite_crc32c.py {local|gateway|lan} [...]
Results: results/obtuse/crc32c_{local,gateway,lan}.jsonl (tags.variant, host.tacr_crc32c_backend).
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import orchestrate as o  # noqa: E402
import suites as S  # noqa: E402
import suite_network as N  # noqa: E402

VARIANTS = (("alpha2", "venv"), ("accel", "venv-accel"))
PY_DURABLE_1M = S.MiB - 36  # largest C the Python SQLiteStore admits (B <= 1 MiB)


def variants(suite, key, fn):
    for name, venv in VARIANTS:
        os.environ["TACRBENCH_VENV"] = venv
        S.run(suite, f"{key}/{name}", lambda t, name=name: fn({**t, "variant": name}))
    os.environ.pop("TACRBENCH_VENV", None)


def inproc_plan(host, suite, plan):
    for L, C, storage, reps in plan:
        B = S.min_budget(L, C)
        key = f"{host.name}/inproc/python/{storage}/L{L}/C{C}"
        variants(suite, key, lambda t, L=L, C=C, B=B, storage=storage, reps=reps:
                 o.inproc(host, "python", L, C, B, storage=storage, reps=reps, suite=suite, tags=t))


def local():
    suite = "crc32c_local"
    inproc_plan(o.LOCAL, suite, [
        (16 * S.MiB, 4 * S.KiB, "memory", 3), (16 * S.MiB, 64 * S.KiB, "memory", 3),
        (16 * S.MiB, S.ARQS_PT, "memory", 3), (16 * S.MiB, S.MiB, "memory", 3),
        (64 * S.MiB, S.ARQS_PT, "memory", 2),
        (1 * S.MiB, 4 * S.KiB, "durable", 2), (16 * S.MiB, 64 * S.KiB, "durable", 2),
        (16 * S.MiB, S.ARQS_PT, "durable", 2), (16 * S.MiB, PY_DURABLE_1M, "durable", 2),
    ])
    os.makedirs(os.path.dirname(S.SOCK.split(":", 1)[1]), exist_ok=True)
    plan = [(s, r, 16 * S.MiB, C, "memory", 3) for (s, r) in (("python", "python"), ("python", "kotlin"), ("kotlin", "python"))
            for C in (64 * S.KiB, S.ARQS_PT)]
    plan += [("python", "python", 64 * S.MiB, S.ARQS_PT, "memory", 2)]
    plan += [(s, r, 16 * S.MiB, S.ARQS_PT, "durable", 2) for (s, r) in (("python", "python"), ("python", "kotlin"), ("kotlin", "python"))]
    for si, ri, L, C, st, reps in plan:
        B = S.min_budget(L, C)
        key = f"obtuse/unix/{si}->{ri}/{st}/L{L}/C{C}"
        variants(suite, key, lambda t, si=si, ri=ri, L=L, C=C, B=B, st=st, reps=reps:
                 o.pair(o.LOCAL, si, o.LOCAL, ri, S.SOCK, S.SOCK, L, C, B, storage=st, reps=reps, suite=suite, tags=t))


def gateway():
    inproc_plan(o.GATEWAY, "crc32c_gateway", [
        (16 * S.MiB, 64 * S.KiB, "memory", 3), (16 * S.MiB, S.ARQS_PT, "memory", 3),
        (16 * S.MiB, S.ARQS_PT, "durable", 2),
    ])


def lan():
    suite = "crc32c_lan"
    plan = [(s, r, 64 * S.MiB, S.ARQS_PT, "memory", 2) for (s, r) in (("python", "python"), ("python", "kotlin"), ("kotlin", "python"))]
    plan += [(s, r, 16 * S.MiB, S.ARQS_PT, "durable", 2) for (s, r) in (("python", "python"), ("python", "kotlin"), ("kotlin", "python"))]
    with N.Monitors(suite):
        for s_name, r_name in (("obtuse", "gateway"), ("gateway", "obtuse")):
            sh_, rh = N.HOSTS[s_name], N.HOSTS[r_name]
            ep = f"{N.ADDR[('lan', r_name)]}:47440"
            for si, ri, L, C, st, reps in plan:
                B = S.min_budget(L, C)
                key = f"{s_name}->{r_name}/{si}->{ri}/{st}/L{L}/C{C}"
                variants(suite, key, lambda t, si=si, ri=ri, L=L, C=C, B=B, st=st, reps=reps, ep=ep, sh_=sh_, rh=rh:
                         o.pair(sh_, si, rh, ri, ep, ep, L, C, B, storage=st, reps=reps, link="lan", suite=suite,
                                tags={**t, "path": "lan"}, timeout=3 * 3600))


if __name__ == "__main__":
    for name in sys.argv[1:] or ["local"]:
        {"local": local, "gateway": gateway, "lan": lan}[name]()
