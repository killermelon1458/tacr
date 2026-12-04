#!/usr/bin/env python3
"""Summaries, tables and figures from benchmarks/results (matplotlib for PNG figures).

Usage: python3 analyze.py   -> writes report/figures/*.png, report/summary.json, report/tables.md
Metric definitions (all from raw records; medians over measured, non-warmup repetitions):
  goodput            L / (receiver: offer received -> VERIFIED)          [MiB/s, MiB = 2^20 B]
  confirmed_goodput  L / (receiver: offer received -> CONFIRMED)
  end_to_end         L / (sender prepare + offer -> CONFIRMED)           (in-process only; pair: sender prepare + sender offer->SENT_COMPLETE)
  encoded_rate       all encoded TACR bytes in both directions / (offer -> CONFIRMED)
  overhead_pct       (encoded bytes both directions - L) / L * 100
  cpu_s_per_GiB      process CPU (user+sys) seconds per GiB of payload, per side where separable
"""

import json
import os
import textwrap
import statistics as st
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(os.path.dirname(HERE), "results")
FIG = os.path.join(HERE, "figures")
MiB, KiB, GiB = 1 << 20, 1 << 10, 1 << 30

# Reference categorical palette (dataviz skill references/palette.md), fixed order by entity.
COL = {"kotlin->kotlin": "#257de0", "python->python": "#f47230", "python->kotlin": "#00b894", "kotlin->python": "#f2a600",
       "aux1": "#ee7fac", "aux2": "#008a17", "aux3": "#6a4ce2"}
MARK = {"kotlin->kotlin": "o", "python->python": "s", "python->kotlin": "^", "kotlin->python": "v"}
DASH = {"kotlin->kotlin": "-", "python->python": "--", "python->kotlin": "-.", "kotlin->python": ":"}
SHORT = {"kotlin->kotlin": "Kt→Kt", "python->python": "Py→Py", "python->kotlin": "Py→Kt", "kotlin->python": "Kt→Py"}
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"


def load(name, sub="obtuse"):
    path = os.path.join(RES, sub, f"{name}.jsonl")
    if not os.path.exists(path):
        return []
    return [json.loads(l) for l in open(path)]


def pair_name(r):
    return f"{r['sender']}->{r['receiver']}"


def norm(r):
    """Flatten in-process and two-process records into one metric dict."""
    L = r["L"]
    d = {"suite": r.get("suite"), "pair": pair_name(r), "mode": r["mode"], "storage": r["storage"], "cache": r.get("cache", "warm"),
         "L": L, "C": r["C"], "B": r["B"], "N": r["N"], "warmup": r.get("warmup", False), "link": r.get("link"),
         "transport": r.get("transport"), "engine": r.get("engine", "tacr"), "key": r.get("tags", {}).get("key"),
         "sender_host": r.get("sender_host", "obtuse"), "receiver_host": r.get("receiver_host", "obtuse")}
    if r["mode"] == "inproc":
        t = r["t"]
        d.update(prepare=t["prepare"], offer_to_verified=t["offer_to_verified"], offer_to_confirmed=t["offer_to_confirmed"],
                 data_movement=t["data_movement"], verify=t["verify"], verified_to_confirmed=t["verified_to_confirmed"],
                 accept=t["offer_to_accept"], total=t["total"])
        enc = r["s2r"]["bytes"] + r["r2s"]["bytes"]
        d.update(s2r_bytes=r["s2r"]["bytes"], r2s_bytes=r["r2s"]["bytes"], s2r_frames=r["s2r"]["frames"], r2s_frames=r["r2s"]["frames"],
                 requests=r["r2s"].get("request_frames", 0), mean_request_batch=r["r2s"].get("mean_request_batch"))
        cpu = r["cpu"]
        d["cpu_total"] = cpu["total_user"] + cpu["total_sys"]
        d["cpu_prepare"] = cpu["prepare_user"] + cpu["prepare_sys"]
        d["peak_rss_kib"] = r["mem"]["peak_rss_kib"]
        d["rss_before_kib"] = r["mem"]["rss_before_kib"]
        d["heap_peak_mib"] = r["mem"].get("heap_peak_mib")
        d["e2e"] = t["total"]
    else:
        s, rr = r["s"]["m"], r["r"]["m"]
        if r.get("engine") == "null":
            d.update(null_time=s["first_to_last"], null_recv_time=rr["first_to_last"],
                     s2r_bytes=r["s"]["tx"]["bytes"], s2r_frames=r["s"]["tx"]["frames"],
                     cpu_sender=s["cpu"]["transfer_user"] + s["cpu"]["transfer_sys"],
                     cpu_receiver=rr["cpu"]["transfer_user"] + rr["cpu"]["transfer_sys"])
            return d
        d.update(prepare=s["prepare"], offer_to_verified=rr["offer_to_verified"], offer_to_confirmed=rr["offer_to_confirmed"],
                 data_movement=rr["data_movement"], verify=rr["verify"], verified_to_confirmed=rr["verified_to_confirmed"],
                 accept=rr["offer_to_accept"], sender_offer_to_sent_complete=s["offer_to_sent_complete"])
        enc = r["s"]["tx"]["bytes"] + r["r"]["tx"]["bytes"]
        d.update(s2r_bytes=r["s"]["tx"]["bytes"], r2s_bytes=r["r"]["tx"]["bytes"], s2r_frames=r["s"]["tx"]["frames"],
                 r2s_frames=r["r"]["tx"]["frames"], requests=r["r"]["tx"].get("request_frames", 0),
                 mean_request_batch=r["r"]["tx"].get("mean_request_batch"),
                 retries=s.get("retries", 0) + rr.get("retries", 0))
        d["cpu_sender"] = s["cpu"]["prepare_user"] + s["cpu"]["prepare_sys"] + s["cpu"]["transfer_user"] + s["cpu"]["transfer_sys"]
        d["cpu_sender_transfer"] = s["cpu"]["transfer_user"] + s["cpu"]["transfer_sys"]
        d["cpu_receiver"] = rr["cpu"]["transfer_user"] + rr["cpu"]["transfer_sys"]
        d["peak_rss_kib_sender"] = s.get("peak_rss_kib")
        d["peak_rss_kib_receiver"] = rr.get("peak_rss_kib")
        d["heap_peak_mib_sender"] = s.get("heap_peak_mib")
        d["heap_peak_mib_receiver"] = rr.get("heap_peak_mib")
        d["e2e"] = s["prepare"] + s["offer_to_sent_complete"]
        d["digest_ok"] = r.get("digest_ok")
    d["encoded_bytes"] = enc
    d["overhead_pct"] = (enc - L) / L * 100 if L else None
    return d


def group(rows, keys):
    g = defaultdict(list)
    for r in rows:
        if not r["warmup"]:
            g[tuple(r[k] for k in keys)].append(r)
    return g


def med(xs):
    xs = [x for x in xs if x is not None]
    return st.median(xs) if xs else None


def summarize_group(rs):
    L = rs[0]["L"]
    out = {k: rs[0][k] for k in ("suite", "pair", "mode", "storage", "cache", "L", "C", "B", "N", "link", "transport", "engine",
                                 "sender_host", "receiver_host")}
    out["n"] = len(rs)
    if rs[0]["engine"] == "null":
        rates = [L / r["null_time"] / MiB for r in rs]
        out.update(rate_med=st.median(rates), rate_min=min(rates), rate_max=max(rates),
                   frames_per_s=med([r["s2r_frames"] / r["null_time"] for r in rs]),
                   cpu_s_per_GiB_sender=med([r["cpu_sender"] / L * GiB for r in rs]),
                   cpu_s_per_GiB_receiver=med([r["cpu_receiver"] / L * GiB for r in rs]))
        return out
    g = [L / r["offer_to_verified"] / MiB for r in rs]
    out.update(goodput_med=st.median(g), goodput_min=min(g), goodput_max=max(g),
               goodput_cv=(st.pstdev(g) / st.fmean(g)) if len(g) > 1 else 0.0,
               confirmed_goodput_med=med([L / r["offer_to_confirmed"] / MiB for r in rs]),
               e2e_med=med([L / r["e2e"] / MiB for r in rs]),
               encoded_rate_med=med([r["encoded_bytes"] / r["offer_to_confirmed"] / MiB for r in rs]),
               overhead_pct=med([r["overhead_pct"] for r in rs]),
               prepare_s=med([r["prepare"] for r in rs]), offer_to_verified_s=med([r["offer_to_verified"] for r in rs]),
               data_movement_s=med([r["data_movement"] for r in rs]), verify_s=med([r["verify"] for r in rs]),
               completion_s=med([r["verified_to_confirmed"] for r in rs]),
               s2r_frames=rs[0]["s2r_frames"], r2s_frames=rs[0]["r2s_frames"], encoded_bytes=rs[0]["encoded_bytes"],
               requests=rs[0]["requests"], mean_request_batch=rs[0]["mean_request_batch"])
    if rs[0]["mode"] == "inproc":
        out.update(cpu_s_per_GiB=med([r["cpu_total"] / L * GiB for r in rs]),
                   cpu_util=med([r["cpu_total"] / r["total"] for r in rs]),
                   peak_rss_mib=med([r["peak_rss_kib"] / 1024 for r in rs]),
                   rss_before_mib=med([r["rss_before_kib"] / 1024 for r in rs]),
                   heap_peak_mib=med([r["heap_peak_mib"] for r in rs]))
    else:
        out.update(cpu_s_per_GiB_sender=med([r["cpu_sender"] / L * GiB for r in rs]),
                   cpu_s_per_GiB_receiver=med([r["cpu_receiver"] / L * GiB for r in rs]),
                   sender_cpu_util=med([r["cpu_sender_transfer"] / r["sender_offer_to_sent_complete"] for r in rs]),
                   receiver_cpu_util=med([r["cpu_receiver"] / r["offer_to_confirmed"] for r in rs]),
                   peak_rss_mib_sender=med([(r["peak_rss_kib_sender"] or 0) / 1024 for r in rs]),
                   peak_rss_mib_receiver=med([(r["peak_rss_kib_receiver"] or 0) / 1024 for r in rs]),
                   heap_peak_mib_sender=med([r["heap_peak_mib_sender"] for r in rs]),
                   heap_peak_mib_receiver=med([r["heap_peak_mib_receiver"] for r in rs]),
                   retries=sum(r.get("retries", 0) for r in rs))
    return out


SUITES = ["fixed_budget", "representative", "large", "adapter_null", "cross_local", "focused",
          "network_lan", "network_tailscale", "network_null_lan", "network_null_tailscale"]


def build():
    rows = []
    for s in SUITES:
        rows += [norm(r) for r in load(s)]
    keys = ("suite", "pair", "mode", "storage", "cache", "L", "C", "B", "link", "transport", "engine", "sender_host", "receiver_host")
    groups = [summarize_group(rs) for rs in group(rows, keys).values()]
    return rows, groups


# ------------------------------------------------------------------------------ figures

def setup():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 10, "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2, "ytick.color": INK2,
                         "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.spines.top": False,
                         "axes.spines.right": False, "legend.frameon": False, "figure.dpi": 110, "savefig.bbox": "tight",
                         "lines.linewidth": 2, "lines.markersize": 6})
    return plt


def chunk_label(c):
    if c == 183893:
        return "ARQS-PT\n183893"
    if c == 196007:
        return "ARQS\n196007"
    if c >= MiB - 64:
        return "1 MiB" if c == MiB else "1 MiB-36"
    return f"{c // KiB} KiB" if c >= KiB else f"{c} B"


def line_chart(plt, path, title, series, xlabel, ylabel, logy=True, note=None, xticks=None, legend_loc="upper left"):
    fig, ax = plt.subplots(figsize=(8.4, 4.6))
    for name, pts in series.items():
        pts = sorted(p for p in pts if p[1] is not None)
        if not pts:
            continue
        xs, ys = zip(*[(p[0], p[1]) for p in pts])
        base = name.split(" ")[0]
        dash = "--" if " durable" in name else ("-" if " memory" in name else DASH.get(base, "-"))
        marker = "^" if "L=16MiB" in name else ("D" if "L=4MiB" in name and "B=4MiB" in name else MARK.get(base, "o"))
        ax.plot(xs, ys, dash, marker=marker, color=COL.get(base, COL.get(name, INK2)),
                label=name, markeredgecolor="white", markeredgewidth=1)
        lo = [p[2] for p in pts if len(p) > 2]
        hi = [p[3] for p in pts if len(p) > 3]
        if lo and hi and len(lo) == len(xs):
            ax.fill_between(xs, lo, hi, color=COL.get(base, INK2), alpha=0.12, linewidth=0)
        ax.annotate(name, (xs[-1], ys[-1]), xytext=(6, 0), textcoords="offset points", va="center", fontsize=8.5, color=INK)
    ax.set_xscale("log", base=2)
    if logy:
        ax.set_yscale("log")
    if xticks:
        arqs = [x for x in xticks if x in (183893, 196007)]
        xticks = [x for x in xticks if x not in (183893, 196007)]
        if MiB in xticks:
            xticks = [x for x in xticks if not (MiB - 64 <= x < MiB)]
        ax.set_xticks(xticks)
        ax.set_xticklabels([chunk_label(x) for x in xticks], fontsize=7.5)
        if arqs:
            ax.axvline(183893, color=INK2, linewidth=1, linestyle=":")
            ax.annotate("ARQS-compatible C", (183893, 1), xycoords=("data", "axes fraction"), xytext=(-4, -4),
                        textcoords="offset points", rotation=90, ha="right", va="top", fontsize=7.5, color=INK2)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.set_title(title, loc="left", color=INK, fontsize=11)
    ax.legend(loc=legend_loc, fontsize=8.5)
    if note:
        fig.text(0.01, -0.02, textwrap.fill(note, 140), fontsize=7.5, color=INK2, ha="left", va="top", wrap=True)
    fig.savefig(path)
    plt.close(fig)


def bar_chart(plt, path, title, labels, values, ylabel, colors=None, note=None, errs=None, logy=False, rotate=20):
    fig, ax = plt.subplots(figsize=(max(6, 0.75 * len(labels) + 2), 4.6))
    xs = range(len(labels))
    bars = ax.bar(xs, values, color=colors or COL["kotlin->kotlin"], width=0.7, edgecolor="white", linewidth=2)
    if errs:
        lo = [v - e[0] for v, e in zip(values, errs)]
        hi = [e[1] - v for v, e in zip(values, errs)]
        ax.errorbar(xs, values, yerr=[lo, hi], fmt="none", ecolor=INK2, elinewidth=1, capsize=3)
    for b, v in zip(bars, values):
        ax.annotate(f"{v:.3g}", (b.get_x() + b.get_width() / 2, b.get_height()), xytext=(0, 3), textcoords="offset points",
                    ha="center", fontsize=8, color=INK)
    ax.set_xticks(list(xs))
    ax.set_xticklabels(labels, rotation=rotate, ha="right" if rotate else "center", fontsize=8)
    if logy:
        ax.set_yscale("log")
    ax.set_ylabel(ylabel)
    ax.set_title(title, loc="left", color=INK, fontsize=11)
    ax.grid(axis="x", visible=False)
    if note:
        fig.text(0.01, -0.02, textwrap.fill(note, 140), fontsize=7.5, color=INK2, ha="left", va="top", wrap=True)
    fig.savefig(path)
    plt.close(fig)


def pick(groups, **kw):
    return [g for g in groups if all(g.get(k) == v for k, v in kw.items())]


def figures(groups):
    plt = setup()
    os.makedirs(FIG, exist_ok=True)
    made = []
    chunks = sorted({g["C"] for g in pick(groups, suite="fixed_budget")})

    # 1. throughput vs chunk size, fixed budget
    ser = {}
    for impl in ("kotlin", "python"):
        for B, L, st_ in ((MiB, 4 * MiB, "memory"), (4 * MiB, 16 * MiB, "memory"), (MiB, MiB, "durable")):
            pts = [(g["C"], g["goodput_med"], g["goodput_min"], g["goodput_max"])
                   for g in pick(groups, suite="fixed_budget", pair=f"{impl}->{impl}", B=B, L=L, storage=st_)]
            if pts:
                ser[f"{impl}->{impl} {st_} B={B // MiB}MiB L={L // MiB}MiB"] = pts
    if ser:
        p = os.path.join(FIG, "fig1_throughput_vs_chunk_fixed_budget.png")
        line_chart(plt, p, "Goodput vs chunk size at a fixed frame budget (in-process)", ser, "chunk size C (bytes, log2)",
                   "goodput, offer -> VERIFIED (MiB/s, log)", xticks=chunks,
                   note="Median of measured repetitions; band = min..max. Same B and L within each line isolates C. "
                        "C = 1,048,540 is the largest chunk at B = 1 MiB.")
        made.append(p)

    # 2. memory vs durable, representative budgets
    ser = {}
    for impl in ("kotlin", "python"):
        for L in (MiB, 16 * MiB):
            for st_ in ("memory", "durable"):
                pts = [(g["C"], g["goodput_med"], g["goodput_min"], g["goodput_max"])
                       for g in pick(groups, suite="representative", pair=f"{impl}->{impl}", L=L, storage=st_)]
                if pts and not (impl == "python" and L == 16 * MiB):
                    ser[f"{impl}->{impl} {st_} L={L // MiB}MiB"] = pts
    if ser:
        p = os.path.join(FIG, "fig2_memory_vs_durable.png")
        line_chart(plt, p, "Memory-only vs durable SSD storage (smallest valid B per point, in-process)", ser,
                   "chunk size C (bytes, log2)", "goodput (MiB/s, log)", xticks=chunks, legend_loc="lower right",
                   note="Durable: Python SQLiteStore (synchronous=EXTRA) and Kotlin FileStateStore+DirectoryStorage on the "
                        "obtuse SATA SSD (ext4). Colour = implementation, solid = memory, dashed = durable, triangle = 16 MiB object.")
        made.append(p)

    # 3. protocol overhead vs chunk size
    ser = {}
    for L in (64 * KiB, MiB, 16 * MiB):
        pts = [(g["C"], g["overhead_pct"]) for g in pick(groups, suite="representative", pair="kotlin->kotlin", L=L, storage="memory")]
        if pts:
            ser[f"measured L={L // KiB if L < MiB else L // MiB}{'KiB' if L < MiB else 'MiB'}"] = pts
    if ser:
        ser["36/C (DATA framing only)"] = [(c, 3600 / c) for c in chunks]
        fig_ser = {}
        cols = [COL["aux3"], COL["kotlin->kotlin"], COL["aux2"], INK2]
        p = os.path.join(FIG, "fig3_protocol_overhead.png")
        fig, ax = plt.subplots(figsize=(8.4, 4.6))
        for (name, pts), c in zip(ser.items(), cols):
            pts = sorted(pts)
            ax.plot([x for x, _ in pts], [y for _, y in pts], "--" if name.startswith("36") else "-",
                    marker=None if name.startswith("36") else "o", color=c, label=name, markeredgecolor="white")
            ax.annotate(name, pts[-1], xytext=(6, 0), textcoords="offset points", fontsize=8.5, va="center")
        ax.set_xscale("log", base=2); ax.set_yscale("log")
        tk = [c for c in chunks if c not in (183893, 196007) and not (MiB - 64 <= c < MiB and MiB in chunks)]
        ax.set_xticks(tk); ax.set_xticklabels([chunk_label(x) for x in tk], fontsize=7.5)
        ax.set_xlabel("chunk size C (bytes, log2)"); ax.set_ylabel("encoded bytes beyond payload, % of L (log)")
        ax.set_title("Protocol overhead vs chunk size (both directions, smallest valid B)", loc="left", fontsize=11)
        ax.legend(loc="upper right", fontsize=8.5)
        fig.text(0.01, -0.02, "Includes MANIFEST (112+4N), REQUEST_DATA bitmap, DATA framing (36 B/chunk), COMPLETE, COMPLETE_ACK. "
                 "At small L the fixed control frames dominate; at small C the per-chunk framing and the N-proportional manifest dominate.",
                 fontsize=7.5, color=INK2, ha="left", va="top", wrap=True)
        fig.savefig(p); plt.close(fig)
        made.append(p)

    # 4. cross-language local (two processes)
    rows = []
    for tr in ("unix", "tcp"):
        for pr in ("kotlin->kotlin", "python->python", "python->kotlin", "kotlin->python"):
            for g in pick(groups, suite="cross_local", pair=pr, transport=tr, storage="memory", L=16 * MiB, C=64 * KiB):
                rows.append((f"{SHORT[pr]}\n{tr}", g["goodput_med"], (g["goodput_min"], g["goodput_max"]), COL[pr]))
    if rows:
        p = os.path.join(FIG, "fig4_cross_language_local.png")
        bar_chart(plt, p, "Language pairings, two processes on one host (L=16 MiB, C=64 KiB, memory)", [r[0] for r in rows],
                  [r[1] for r in rows], "goodput (MiB/s, log)", colors=[r[3] for r in rows], errs=[r[2] for r in rows], logy=True,
                  rotate=0, note="unix = Unix-domain socket, tcp = localhost TCP; same length-prefixed adapter. Error bars: min..max.")
        made.append(p)

    # 5. CPU per GiB and memory (two-process local runs give per-side CPU)
    rows = []
    for pr in ("kotlin->kotlin", "python->python", "python->kotlin", "kotlin->python"):
        for g in pick(groups, suite="cross_local", pair=pr, transport="unix", storage="memory", L=16 * MiB, C=64 * KiB):
            rows.append((pr, g["cpu_s_per_GiB_sender"], g["cpu_s_per_GiB_receiver"], g["peak_rss_mib_sender"], g["peak_rss_mib_receiver"]))
    if rows:
        p = os.path.join(FIG, "fig5_cpu_and_memory.png")
        fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 4.4))
        import numpy as np
        x = np.arange(len(rows))
        for ax, (i, j), ylabel, ttl in ((a1, (1, 2), "CPU seconds per GiB (log)", "Processor cost"),
                                        (a2, (3, 4), "peak RSS (MiB)", "Peak resident memory")):
            ax.bar(x - 0.18, [r[i] for r in rows], 0.34, color=COL["aux3"], label="sender", edgecolor="white", linewidth=2)
            ax.bar(x + 0.18, [r[j] for r in rows], 0.34, color=COL["aux1"], label="receiver", edgecolor="white", linewidth=2)
            for k, r in enumerate(rows):
                for off, v in ((-0.18, r[i]), (0.18, r[j])):
                    ax.annotate(f"{v:.3g}", (k + off, v), xytext=(0, 3), textcoords="offset points", ha="center", fontsize=7.5)
            ax.set_xticks(x); ax.set_xticklabels([r[0] for r in rows], fontsize=8)
            ax.set_ylabel(ylabel); ax.set_title(ttl, loc="left", fontsize=11); ax.legend(fontsize=8.5); ax.grid(axis="x", visible=False)
            if i == 1:
                ax.set_yscale("log")
        fig.text(0.01, -0.02, "Two processes over a Unix socket, L=16 MiB, C=64 KiB, memory storage. Whole-process CPU incl. JVM GC/JIT "
                 "threads and the adapter reader thread. RSS includes the in-memory object (16 MiB) on each side.",
                 fontsize=7.5, color=INK2, ha="left", va="top", wrap=True)
        fig.savefig(p); plt.close(fig)
        made.append(p)

    # 6. network comparison
    rows = []
    for (label, kw) in (
            ("in-process\nobtuse", dict(suite="large", pair="kotlin->kotlin", storage="memory", L=GiB, C=MiB)),
            ("Unix socket\nobtuse", dict(suite="cross_local", pair="kotlin->kotlin", transport="unix", storage="memory", L=GiB, C=MiB)),
            ("localhost TCP\nobtuse", dict(suite="cross_local", pair="kotlin->kotlin", transport="tcp", storage="memory", L=GiB, C=MiB)),
            ("LAN\nobtuse→\ngateway", dict(suite="network_lan", pair="kotlin->kotlin", storage="memory", L=GiB, C=MiB, sender_host="obtuse")),
            ("LAN\ngateway→\nobtuse", dict(suite="network_lan", pair="kotlin->kotlin", storage="memory", L=GiB, C=MiB, sender_host="gateway")),
            ("Tailscale\nobtuse→\ngateway", dict(suite="network_tailscale", pair="kotlin->kotlin", storage="memory", C=MiB, sender_host="obtuse")),
            ("Tailscale\ngateway→\nobtuse", dict(suite="network_tailscale", pair="kotlin->kotlin", storage="memory", C=MiB, sender_host="gateway"))):
        g = pick(groups, **kw)
        if g:
            rows.append((label, g[0]["goodput_med"], (g[0]["goodput_min"], g[0]["goodput_max"])))
    if len(rows) > 2:
        p = os.path.join(FIG, "fig6_local_vs_network.png")
        bar_chart(plt, p, "Kotlin->Kotlin goodput by path (C=1 MiB, memory storage)", [r[0] for r in rows], [r[1] for r in rows],
                  "goodput (MiB/s)", errs=[r[2] for r in rows], rotate=0,
                  note="LAN = physical 1000BASE-T (TCP payload ceiling ~112 MiB/s, null adapter 111-112 MiB/s). Tailscale: direct "
                       "WireGuard path over the same Ethernet NICs. Goodput includes the receiver's whole-object SHA-256 "
                       "(7.9 s/GiB on gateway, 0.6 s/GiB on obtuse). L = 1 GiB except Tailscale (256 MiB).")
        made.append(p)

    # 7. network by chunk size and direction
    ser = {}
    for sh in ("obtuse", "gateway"):
        for st_ in ("memory", "durable"):
            pts = [(g["C"], g["goodput_med"], g["goodput_min"], g["goodput_max"])
                   for g in pick(groups, suite="network_lan", pair="kotlin->kotlin", storage=st_, sender_host=sh)]
            if pts:
                ser[f"{sh}->{'gateway' if sh == 'obtuse' else 'obtuse'} {st_}"] = pts
    if ser:
        p = os.path.join(FIG, "fig7_lan_by_chunk.png")
        fig, ax = plt.subplots(figsize=(8.4, 4.6))
        cols = {"obtuse->gateway memory": COL["kotlin->kotlin"], "obtuse->gateway durable": COL["aux3"],
                "gateway->obtuse memory": COL["aux2"], "gateway->obtuse durable": COL["aux1"]}
        ends = []
        for name, pts in ser.items():
            pts = sorted(pts)
            ax.plot([q[0] for q in pts], [q[1] for q in pts], "-" if "memory" in name else "--", marker="o", color=cols[name],
                    label=name, markeredgecolor="white")
            ends.append([pts[-1][1], pts[-1][0], name])
        ends.sort()
        for k in range(1, len(ends)):  # keep end labels at least 6 MiB/s apart
            ends[k][0] = max(ends[k][0], ends[k - 1][0] + 6)
        for y, x, name in ends:
            ax.annotate(name, (x, y), xytext=(6, 0), textcoords="offset points", fontsize=8.5, va="center")
        ax.axhline(1e9 / 8 * (1448 / 1538) / MiB, color=INK2, linewidth=1, linestyle=":")
        ax.annotate("1 GbE TCP payload ceiling (~112 MiB/s)", (16 * KiB, 1e9 / 8 * (1448 / 1538) / MiB), xytext=(0, 4),
                    textcoords="offset points", fontsize=8, color=INK2)
        ax.set_xscale("log", base=2)
        cs = sorted({q[0] for v in ser.values() for q in v})
        ax.set_xticks(cs); ax.set_xticklabels([chunk_label(c) for c in cs], fontsize=7.5)
        ax.set_xlabel("chunk size C"); ax.set_ylabel("goodput (MiB/s)")
        ax.set_title("Kotlin->Kotlin over the physical LAN, by chunk size and direction", loc="left", fontsize=11)
        ax.legend(fontsize=8.5, loc="center left", bbox_to_anchor=(0.02, 0.72))
        fig.savefig(p); plt.close(fig)
        made.append(p)

    # 8. large objects: memory vs durable warm/cold (Kotlin), grouped bars
    groups8, vals = [], {("memory", "warm"): [], ("durable", "warm"): [], ("durable", "cold"): []}
    for L in (100 * MiB, GiB):
        for C in (64 * KiB, 183893, 256 * KiB, MiB):
            row = {k: pick(groups, suite="large", pair="kotlin->kotlin", L=L, C=C, storage=k[0], cache=k[1]) for k in vals}
            if all(row.values()):
                groups8.append(f"{'1 GiB' if L == GiB else '100 MiB'}\nC={chunk_label(C).replace(chr(10), ' ').replace('ARQS-PT ', '')}")
                for k in vals:
                    vals[k].append(row[k][0])
    if groups8:
        import numpy as np
        p = os.path.join(FIG, "fig8_large_objects_storage.png")
        fig, ax = plt.subplots(figsize=(11, 4.8))
        x = np.arange(len(groups8)); w = 0.27
        for off, (k, col) in zip((-w, 0, w), ((("memory", "warm"), COL["kotlin->kotlin"]), (("durable", "warm"), COL["aux3"]),
                                              (("durable", "cold"), COL["aux1"]))):
            ys = [g["goodput_med"] for g in vals[k]]
            ax.bar(x + off, ys, w, color=col, edgecolor="white", linewidth=2, label=f"{k[0]}, {k[1]} source cache")
            ax.errorbar(x + off, ys, yerr=[[y - g["goodput_min"] for y, g in zip(ys, vals[k])],
                                           [g["goodput_max"] - y for y, g in zip(ys, vals[k])]],
                        fmt="none", ecolor=INK2, elinewidth=1, capsize=2)
            for xi, y in zip(x + off, ys):
                ax.annotate(f"{y:.3g}", (xi, y), xytext=(0, 3), textcoords="offset points", ha="center", fontsize=7.5)
        ax.set_yscale("log"); ax.set_ylim(top=max(g["goodput_max"] for v in vals.values() for g in v) * 4)
        ax.set_xticks(x); ax.set_xticklabels(groups8, fontsize=8.5)
        ax.set_ylabel("goodput (MiB/s, log)"); ax.grid(axis="x", visible=False)
        ax.set_title("Sustained Kotlin in-process goodput: memory vs durable, warm vs cold source", loc="left", fontsize=11)
        ax.legend(fontsize=8.5, loc="upper left", ncol=3)
        fig.text(0.01, -0.04, "Smallest valid B per (L, C); for 1 GiB at C=183893 that is B=186912, above the ARQS limit (B=183929). "
                 "Durable = FileStateStore + DirectoryStorage on the obtuse SATA SSD. Median of 3; bars = min..max.",
                 fontsize=7.5, color=INK2, ha="left", va="top")
        fig.savefig(p); plt.close(fig)
        made.append(p)
    return made


def table(groups, path):
    cols = ["suite", "pair", "link", "transport", "storage", "cache", "sender_host", "L", "C", "B", "n", "goodput_med", "goodput_min",
            "goodput_max", "confirmed_goodput_med", "e2e_med", "encoded_rate_med", "overhead_pct", "prepare_s", "data_movement_s",
            "verify_s", "completion_s", "mean_request_batch", "cpu_s_per_GiB", "cpu_s_per_GiB_sender", "cpu_s_per_GiB_receiver",
            "peak_rss_mib", "peak_rss_mib_sender", "peak_rss_mib_receiver", "heap_peak_mib", "rate_med", "frames_per_s"]

    def f(v):
        if v is None:
            return ""
        if isinstance(v, float):
            return f"{v:.4g}"
        return str(v)
    with open(path, "w") as out:
        out.write("# Benchmark summary table (generated by analyze.py)\n\nMedians over measured repetitions. Units: MiB/s, seconds, "
                  "MiB, CPU s/GiB. `rate_med`/`frames_per_s` are for null-adapter runs.\n\n")
        for suite in SUITES:
            gs = sorted(pick(groups, suite=suite), key=lambda g: (g["pair"], g.get("link") or "", g.get("transport") or "", g["storage"],
                                                                   g["cache"], g.get("sender_host") or "", g["L"], g["C"], g["B"]))
            if not gs:
                continue
            use = [c for c in cols if any(g.get(c) is not None for g in gs)]
            out.write(f"## {suite}\n\n| " + " | ".join(use) + " |\n|" + "---|" * len(use) + "\n")
            for g in gs:
                out.write("| " + " | ".join(f(g.get(c)) for c in use) + " |\n")
            out.write("\n")


def main():
    rows, groups = build()
    json.dump(groups, open(os.path.join(HERE, "summary.json"), "w"), indent=1, sort_keys=True)
    table(groups, os.path.join(HERE, "tables.md"))
    for p in figures(groups):
        print("figure", os.path.relpath(p, HERE))
    print(len(rows), "records,", len(groups), "groups")


if __name__ == "__main__":
    main()
