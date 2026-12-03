"""Python->Python transfer with both engines in one process, frames handed over directly.

Each call performs warmup + measured repetitions and emits one JSON line per repetition.
Every repetition uses a fresh pair of engines (fresh stores) and verifies the reconstructed
digest and terminal phases (receiver CONFIRMED, sender SENT_COMPLETE).
"""

import argparse
import os
import time

from tacr import Phase

from . import common, engines

T = time.perf_counter


def one_transfer(a, rep, warm):
    n = common.chunk_count(a.length, a.chunk)
    limits, why = engines.limits_for(a.storage, a.length, a.chunk, a.budget)
    if limits is None:
        raise SystemExit(f"unsupported: {why}")
    work = os.path.join(a.work_dir, f"py-inproc-{os.getpid()}-{rep}")
    if a.storage == "durable" and a.cache == "cold":
        common.evict_from_page_cache(common.object_path(a.data_dir, a.length))
    snd = engines.PySender(a.storage, os.path.join(work, "s"), a.data_dir, a.length, a.chunk, a.budget, limits)
    rcv = engines.PyReceiver(a.storage, os.path.join(work, "r"), limits, (a.length, a.chunk, a.budget))
    s2r, r2s = common.FrameStats(), common.FrameStats()
    common.reset_hwm()
    rss0 = common.vm_rss_kib()
    cpu0 = common.proc_cpu()
    io0 = common.io_counters()
    t0 = T()
    snd.prepare()
    t_prep = T()
    cpu_prep = common.proc_cpu()
    frame = snd.pull()                      # MANIFEST
    t_offer = T()
    s2r.add(frame)
    res = rcv.receive(frame)
    rcv.accept(res.offer)
    t_accept = T()
    data_seen = 0
    t_first_data = t_all_valid = t_verified = None
    rphase = None
    deliveries = 0
    while True:
        moved = False
        while (f := rcv.pull()) is not None:
            r2s.add(f)
            snd.receive(f)
            moved = True
        while (f := snd.pull()) is not None:
            if s2r.add(f) == 3:
                data_seen += 1
                if t_first_data is None:
                    t_first_data = T()
            rcv.receive(f)
            moved = True
            if data_seen == n and t_all_valid is None:
                if rcv.phase() is not Phase.RECEIVING:
                    t_all_valid = T()
        if rcv.step_all():
            moved = True
        if snd.step_all():
            moved = True
        rphase = rcv.phase()
        if t_verified is None and rphase in (Phase.VERIFIED, Phase.CONFIRMED):
            t_verified = T()
        if rphase is Phase.CONFIRMED and snd.phase() is Phase.SENT_COMPLETE:
            break
        if rphase in engines.FAILED or snd.phase() in engines.FAILED:
            raise RuntimeError(f"transfer failed: r={rphase} s={snd.phase()}")
        if not moved:
            deliveries += 1
            if deliveries > 3:
                raise RuntimeError(f"stalled: r={rphase} s={snd.phase()}")
    t_confirmed = T()
    cpu1 = common.proc_cpu()
    io1 = common.io_counters()
    hwm = common.vm_hwm_kib()
    digest = rcv.output_sha256()
    ok = digest == snd.expected
    rec = {
        "suite": a.suite, "mode": "inproc", "transport": "direct", "link": "inproc",
        "sender": "python", "receiver": "python", "storage": a.storage, "cache": a.cache,
        "L": a.length, "C": a.chunk, "B": a.budget, "N": n, "rep": rep, "warmup": warm,
        "t": {"prepare": t_prep - t0, "offer_to_accept": t_accept - t_offer,
              "accept_to_first_data": (t_first_data or t_accept) - t_accept,
              "data_movement": (t_all_valid or t_verified) - (t_first_data or t_accept),
              "verify": t_verified - (t_all_valid or t_verified),
              "offer_to_verified": t_verified - t_offer, "verified_to_confirmed": t_confirmed - t_verified,
              "offer_to_confirmed": t_confirmed - t_offer, "total": t_confirmed - t0},
        "cpu": {"prepare_user": cpu_prep[0] - cpu0[0], "prepare_sys": cpu_prep[1] - cpu0[1],
                "total_user": cpu1[0] - cpu0[0], "total_sys": cpu1[1] - cpu0[1]},
        "mem": {"rss_before_kib": rss0, "peak_rss_kib": hwm},
        "io": {k: io1.get(k, 0) - io0.get(k, 0) for k in ("read_bytes", "write_bytes", "syscr", "syscw")},
        "s2r": s2r.as_dict(), "r2s": r2s.as_dict(),
        "digest_ok": ok, "sha256": digest,
        "terminal": {"receiver": str(rcv.phase()), "sender": str(snd.phase())},
    }
    snd.close()
    rcv.close()
    engines.cleanup(work)
    if not ok:
        raise RuntimeError("digest mismatch")
    return rec


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--length", type=int, required=True)
    ap.add_argument("--chunk", type=int, required=True)
    ap.add_argument("--budget", type=int, required=True)
    ap.add_argument("--storage", choices=("memory", "durable"), default="memory")
    ap.add_argument("--cache", choices=("warm", "cold"), default="warm")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--warmup", type=int, default=0)
    ap.add_argument("--data-dir", required=True)
    ap.add_argument("--work-dir", required=True)
    ap.add_argument("--suite", default="adhoc")
    ap.add_argument("--out")
    a = ap.parse_args()
    ok, why = common.valid_layout(a.length, a.chunk, a.budget)
    if not ok:
        raise SystemExit(f"invalid layout: {why}")
    common.ensure_object(a.data_dir, a.length)
    env = {"host": common.host_info(), "lib": engines.library_info()}
    for i in range(a.warmup + a.reps):
        rec = one_transfer(a, i, i < a.warmup)
        rec.update(env)
        common.emit(a.out, rec)


if __name__ == "__main__":
    main()
