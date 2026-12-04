#!/usr/bin/env python3
"""Two-machine network benchmarks: obtuse <-> gateway over the physical LAN and over Tailscale.

Usage: suite_network.py {paths|iperf|tacr|tailscale|all}
Listeners bind to the specific benchmark address only and exit after one connection.
"""

import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import orchestrate as o  # noqa: E402
import suites as S  # noqa: E402

ADDR = {  # physical LAN (1000BASE-T) and Tailscale addresses of the two benchmark hosts; override per environment.
    # The published results show the Tailscale addresses as 100.64.0.1 / 100.64.0.2 (consistent placeholders).
    ("lan", "obtuse"): os.environ.get("TACRBENCH_LAN_OBTUSE", "192.168.1.189"),
    ("lan", "gateway"): os.environ.get("TACRBENCH_LAN_GATEWAY", "192.168.1.52"),
    ("tailscale", "obtuse"): os.environ.get("TACRBENCH_TS_OBTUSE", "100.64.0.1"),
    ("tailscale", "gateway"): os.environ.get("TACRBENCH_TS_GATEWAY", "100.64.0.2"),
}
IFACE = {"obtuse": ["enp4s0f0", "tailscale0"], "gateway": ["enp3s0", "wlp6s0", "tailscale0"]}
DISK = {"obtuse": ["sdb"], "gateway": ["sda"]}
HOSTS = {"obtuse": o.LOCAL, "gateway": o.GATEWAY}
GW_IPERF = "LD_LIBRARY_PATH=/home/malachi/tacr-bench/tools/x/usr/lib/x86_64-linux-gnu /home/malachi/tacr-bench/tools/x/usr/bin/iperf3"
OUT = os.path.join(o.BENCH, "results", "network")
PORT = 47400


def sh(host, cmd, check=True, timeout=120):
    argv = ["ssh", "-o", "BatchMode=yes", host.ssh, cmd] if host.ssh else ["bash", "-c", cmd]
    p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    if check and p.returncode:
        raise RuntimeError(f"{host.name}: {cmd}: {p.stderr}")
    return p.stdout


def paths():
    os.makedirs(OUT, exist_ok=True)
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    for name, h in HOSTS.items():
        other = "gateway" if name == "obtuse" else "obtuse"
        cmds = {
            "route_lan": f"ip route get {ADDR[('lan', other)]}",
            "route_tailscale": f"ip route get {ADDR[('tailscale', other)]}",
            "addr": "ip -br addr",
            "routes": "ip route",
            "link": "for i in /sys/class/net/*; do n=$(basename $i); echo $n $(cat $i/speed 2>/dev/null) $(cat $i/mtu) $(cat $i/operstate); done",
            "ping_lan": f"ping -c 20 -i 0.2 -q {ADDR[('lan', other)]}",
            "ping_tailscale": f"ping -c 20 -i 0.2 -q {ADDR[('tailscale', other)]}",
            "tailscale_status": "tailscale status 2>&1 | head -20",
            "tailscale_ping": f"tailscale ping -c 3 {ADDR[('tailscale', other)]} 2>&1",
            "cpu": "lscpu", "mem": "free -b", "os": "cat /etc/os-release; uname -a",
            "java": "java -version 2>&1", "python": "python3 --version",
            "nic": "lspci | grep -i -E 'ether|network'",
            "cpufreq_governor": "cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null",
            "load": "uptime",
        }
        rec[name] = {k: sh(h, c, check=False) for k, c in cmds.items()}
    json.dump(rec, open(os.path.join(OUT, "paths.json"), "w"), indent=1)
    for name in HOSTS:
        print(name, rec[name]["route_lan"].strip(), "|", rec[name]["route_tailscale"].strip())
        print("  ", rec[name]["ping_lan"].strip().splitlines()[-1], "|", rec[name]["ping_tailscale"].strip().splitlines()[-1])
        print("  ", rec[name]["tailscale_ping"].strip().splitlines()[-1] if rec[name]["tailscale_ping"].strip() else "")


def iperf_cmd(host):
    return GW_IPERF if host.ssh else "iperf3"


def iperf(path, server, client, extra="", secs=10):
    """One iperf3 test: server bound to its path address (one-off), client connects."""
    sa = ADDR[(path, server.name)]
    srv = ["ssh", "-o", "BatchMode=yes", server.ssh, f"{iperf_cmd(server)} -s -1 -B {sa} -p {PORT} -J"] if server.ssh \
        else ["bash", "-c", f"iperf3 -s -1 -B {sa} -p {PORT} -J"]
    sp = subprocess.Popen(srv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    time.sleep(2)
    cj = json.loads(sh(client, f"{iperf_cmd(client)} -c {sa} -p {PORT} -t {secs} -J {extra}", timeout=secs + 60))
    sj = json.loads(sp.communicate(timeout=60)[0])
    e = cj["end"]
    rate = e["sum_received"]["bits_per_second"] / 1e6
    return {"path": path, "server": server.name, "client": client.name, "extra": extra, "secs": secs,
            "received_Mbps": rate, "sent_Mbps": e["sum_sent"]["bits_per_second"] / 1e6,
            "retransmits": e["sum_sent"].get("retransmits"),
            "cpu_client": e.get("cpu_utilization_percent"), "cpu_server": sj["end"].get("cpu_utilization_percent"),
            "client_json": cj, "server_json": sj}


def iperf_all():
    os.makedirs(OUT, exist_ok=True)
    rows = []
    for path in ("lan", "tailscale"):
        for server, client in ((o.GATEWAY, o.LOCAL), (o.LOCAL, o.GATEWAY)):
            for extra in ("", "-P 4"):
                for rep in range(3):
                    r = iperf(path, server, client, extra)
                    r["rep"] = rep
                    rows.append(r)
                    print(f"{path:9s} {client.name}->{server.name} {extra or '-P 1':5s} {r['received_Mbps']:7.1f} Mbit/s "
                          f"retr={r['retransmits']} cpu_c={r['cpu_client'] and round(r['cpu_client']['host_total'])}% "
                          f"cpu_s={r['cpu_server'] and round(r['cpu_server']['host_total'])}%", flush=True)
    with open(os.path.join(OUT, "iperf3.jsonl"), "a") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


class Monitors:
    """sysmon.py on both machines for the duration of a suite."""

    def __init__(self, label):
        self.label, self.procs = label, []

    def __enter__(self):
        for name, h in HOSTS.items():
            args = " ".join(f"--iface {i}" for i in IFACE[name]) + " " + " ".join(f"--disk {d}" for d in DISK[name])
            out = f"{h.root}/run/sysmon-{self.label}.jsonl"
            cmd = f"mkdir -p {h.root}/run && exec python3 -I {h.bench}/tools/sysmon.py {args} --out {out}"
            argv = ["ssh", "-o", "BatchMode=yes", h.ssh, cmd] if h.ssh else ["bash", "-c", cmd]
            self.procs.append((name, h, out, subprocess.Popen(argv)))
        time.sleep(1)
        return self

    def __exit__(self, *exc):
        for name, h, out, p in self.procs:
            if h.ssh:
                sh(h, "pkill -TERM -f '[s]ysmon.py.*sysmon-' || true", check=False)
            p.terminate()
            p.wait(timeout=30)
            dest = os.path.join(OUT, f"sysmon-{name}-{self.label}.jsonl")
            if h.ssh:
                subprocess.run(["scp", "-q", f"{h.ssh}:{out}", dest], check=False)
            else:
                subprocess.run(["cp", out, dest], check=False)


def tacr_runs(path="lan", plan=None):
    suite = f"network_{path}"
    port = 47410 if path == "lan" else 47420
    plan = plan or [
        # (sender impl, receiver impl, L, C, storage, reps)
        *[(s, r, L, C, st, reps)
          for (s, r) in (("kotlin", "kotlin"),)
          for (L, C) in ((1 * S.GiB, S.MiB), (1 * S.GiB, 256 * S.KiB), (1 * S.GiB, S.ARQS_PT), (1 * S.GiB, 64 * S.KiB), (256 * S.MiB, 16 * S.KiB))
          for st, reps in (("memory", 3), ("durable", 3))],
        *[(s, r, 16 * S.MiB, C, st, 2)
          for (s, r) in (("python", "python"), ("python", "kotlin"), ("kotlin", "python"))
          for C in (S.ARQS_PT, 64 * S.KiB)
          for st in ("memory", "durable")],
    ]
    with Monitors(suite):
        for s_name, r_name in (("obtuse", "gateway"), ("gateway", "obtuse")):
            sh_, rh = HOSTS[s_name], HOSTS[r_name]
            ep = f"{ADDR[(path, r_name)]}:{port}"
            for (si, ri, L, C, st, reps) in plan:
                B = S.min_budget(L, C)
                key = f"{s_name}->{r_name}/{si}->{ri}/{st}/L{L}/C{C}"
                S.run(suite, key, lambda t, si=si, ri=ri, L=L, C=C, B=B, st=st, reps=reps, ep=ep, sh_=sh_, rh=rh:
                      o.pair(sh_, si, rh, ri, ep, ep, L, C, B, storage=st, reps=reps, link=path, suite=suite,
                             tags={**t, "path": path}, timeout=6 * 3600))


def tailscale_runs():
    plan = [("kotlin", "kotlin", 256 * S.MiB, S.MiB, "memory", 3), ("kotlin", "kotlin", 256 * S.MiB, S.ARQS_PT, "memory", 3),
            ("kotlin", "kotlin", 256 * S.MiB, S.ARQS_PT, "durable", 2), ("python", "python", 16 * S.MiB, S.ARQS_PT, "memory", 1),
            ("python", "kotlin", 16 * S.MiB, S.ARQS_PT, "memory", 1), ("kotlin", "python", 16 * S.MiB, S.ARQS_PT, "memory", 1)]
    tacr_runs("tailscale", plan)


def null_runs(path="lan"):
    suite = f"network_null_{path}"
    port = 47430
    with Monitors(suite):
        for s_name, r_name in (("obtuse", "gateway"), ("gateway", "obtuse")):
            ep = f"{ADDR[(path, r_name)]}:{port}"
            for si, ri in S.PAIRS:
                for C in (S.ARQS_PT, S.MiB):
                    L = 512 * S.MiB if path == "lan" else 128 * S.MiB
                    key = f"{s_name}->{r_name}/{si}->{ri}/C{C}"
                    S.run(suite, key, lambda t, si=si, ri=ri, C=C, L=L, ep=ep, s_name=s_name, r_name=r_name:
                          o.pair(HOSTS[s_name], si, HOSTS[r_name], ri, ep, ep, L, C, C + 36, reps=3, warmup=1, engine="null",
                                 link=path, suite=suite, tags={**t, "path": path}))


if __name__ == "__main__":
    for what in sys.argv[1:]:
        {"paths": paths, "iperf": iperf_all, "tacr": tacr_runs, "tailscale": tailscale_runs,
         "null": null_runs, "null_tailscale": lambda: null_runs("tailscale")}[what]()
