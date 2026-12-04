#!/usr/bin/env python3
"""Benchmark orchestrator (stdlib only; never imports tacr).

Launches the Python and Kotlin benchmark programs locally or on a remote host over SSH,
merges sender/receiver records of two-process runs and appends JSON lines to
benchmarks/results/<host>/<suite>.jsonl with provenance (git revision, timestamps, command).
"""

import json
import os
import shlex
import subprocess
import sys
import threading
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
BENCH = os.path.dirname(HERE)
REPO = os.path.dirname(BENCH)


class Host:
    def __init__(self, name, ssh=None, bench=BENCH, root=os.path.expanduser("~/tacr-bench"), java_heap="3g"):
        self.name, self.ssh, self.bench, self.root = name, ssh, bench, root
        self.java_heap = java_heap

    @property
    def data(self):
        return f"{self.root}/data"

    @property
    def work(self):
        return f"{self.root}/work"

    def argv(self, impl, args):
        if impl == "python":  # TACRBENCH_VENV selects another venv under root (e.g. one with a newer tacr)
            cmd = [f"{self.root}/{os.environ.get('TACRBENCH_VENV', 'venv')}/bin/python", f"{self.bench}/python/bench.py", *args]
        elif impl == "kotlin":
            cmd = ["java", f"-Xmx{self.java_heap}", "-cp", f"{self.bench}/kotlin/build/install/tacr-bench/lib/*",
                   "tacrbench.MainKt", *args]
        else:
            cmd = list(args)
        if self.ssh:
            return ["ssh", "-o", "BatchMode=yes", self.ssh, shlex.join(cmd)]
        return cmd

    def run(self, argv, timeout=None, check=True):
        p = subprocess.run(self.argv(None, argv) if self.ssh else argv, capture_output=True, text=True, timeout=timeout)
        if check and p.returncode:
            raise RuntimeError(f"{self.name}: {argv} failed: {p.stderr[-2000:]}")
        return p.stdout


LOCAL = Host("obtuse")
GATEWAY = Host("gateway", ssh="gateway", bench="/home/malachi/tacr-bench/repo/benchmarks",
               root="/home/malachi/tacr-bench")


def git_rev():
    try:
        rev = subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", REPO, "status", "--porcelain", "benchmarks"], capture_output=True, text=True).stdout.strip()
        return rev + ("+dirty-benchmarks" if dirty else "")
    except Exception:
        return None


GIT = git_rev()


def results_path(suite):
    d = os.path.join(BENCH, "results", "obtuse")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{suite}.jsonl")


def log_path(suite):
    d = os.path.join(BENCH, "results", "obtuse", "logs")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{suite}.log")


def append(suite, rec):
    rec.setdefault("orchestrator", {}).update({"git": GIT, "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
    with open(results_path(suite), "a") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")


def _parse(stdout):
    out = []
    for line in stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            out.append(json.loads(line))
    return out


def _log(suite, text):
    with open(log_path(suite), "a") as f:
        f.write(text if text.endswith("\n") else text + "\n")


_OBJECTS = set()


def ensure_object(host, L):
    """Generate the deterministic object file on the host once (outside any timing)."""
    if (host.name, L) not in _OBJECTS:
        subprocess.run(host.argv("python", ["objgen", host.data, str(L)]), check=True, capture_output=True, timeout=3600)
        _OBJECTS.add((host.name, L))


def inproc(host, impl, L, C, B, storage="memory", cache="warm", reps=3, warmup=None, suite="adhoc",
           timeout=7200, tags=None):
    if warmup is None:
        warmup = 2 if impl == "kotlin" else 0
    args = ["inproc", "--length", str(L), "--chunk", str(C), "--budget", str(B), "--storage", storage,
            "--cache", cache, "--reps", str(reps), "--warmup", str(warmup), "--data-dir", host.data,
            "--work-dir", host.work, "--suite", suite]
    argv = host.argv(impl, args)
    ensure_object(host, L)
    t0 = time.time()
    p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    _log(suite, f"$ {shlex.join(argv)}\n{p.stderr}")
    if p.returncode:
        raise RuntimeError(f"inproc {impl} L={L} C={C} B={B} {storage}: rc={p.returncode} {p.stderr[-1500:]}")
    recs = _parse(p.stdout)
    for r in recs:
        r["orchestrator"] = {"argv": argv, "wall_start": t0, "wall_end": time.time(), "host_role": host.name}
        r["tags"] = dict(tags or {})
        append(suite, r)
    return recs


def pair(s_host, s_impl, r_host, r_impl, listen, connect, L, C, B, storage="memory", cache="warm", reps=3,
         warmup=None, suite="adhoc", engine="tacr", link="local", transport=None, timeout=7200, tags=None,
         s_wrap=(), r_wrap=()):
    """Receiver listens on `listen` (on r_host); sender connects to `connect` (from s_host).

    s_wrap/r_wrap prefix the local argv (e.g. strace) for separate instrumented runs only."""
    if warmup is None:
        warmup = 2 if "kotlin" in (s_impl, r_impl) else 0
    run_id = uuid.uuid4().hex[:12]
    common = ["--length", str(L), "--chunk", str(C), "--budget", str(B), "--storage", storage, "--cache", cache,
              "--run-id", run_id, "--reps", str(reps), "--warmup", str(warmup), "--retry-after", "20"]
    rargs = ["peer", "--role", "receiver", "--engine", engine, "--listen", listen,
             "--data-dir", r_host.data, "--work-dir", r_host.work, *common]
    sargs = ["peer", "--role", "sender", "--engine", engine, "--connect", connect,
             "--data-dir", s_host.data, "--work-dir", s_host.work, *common]
    if engine == "tacr":
        ensure_object(s_host, L)
    rargv, sargv = [*r_wrap, *r_host.argv(r_impl, rargs)], [*s_wrap, *s_host.argv(s_impl, sargs)]
    t0 = time.time()
    rp = subprocess.Popen(rargv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    time.sleep(0.3 if not r_host.ssh else 1.5)
    sp = subprocess.Popen(sargv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    outs = {}

    procs = {"r": rp, "s": sp}

    def collect(name, proc):
        try:
            outs[name] = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            outs[name] = proc.communicate()
        if proc.returncode:  # a failed side can never complete the transfer: stop its peer after a short grace
            other = procs["s" if name == "r" else "r"]
            try:
                other.wait(timeout=15)
            except subprocess.TimeoutExpired:
                other.terminate()
    th = [threading.Thread(target=collect, args=("r", rp)), threading.Thread(target=collect, args=("s", sp))]
    for t in th:
        t.start()
    for t in th:
        t.join()
    t1 = time.time()
    _log(suite, f"$ {shlex.join(rargv)}\n{outs['r'][1]}\n$ {shlex.join(sargv)}\n{outs['s'][1]}")
    if rp.returncode or sp.returncode:
        raise RuntimeError(f"pair {s_impl}->{r_impl} {link} L={L} C={C} B={B} {storage}: rc r={rp.returncode} s={sp.returncode}\n"
                           f"R: {outs['r'][1][-1200:]}\nS: {outs['s'][1][-1200:]}")
    srecs, rrecs = _parse(outs["s"][0]), _parse(outs["r"][0])
    assert len(srecs) == len(rrecs) == warmup + reps, (len(srecs), len(rrecs))
    merged = []
    for s, r in zip(srecs, rrecs):
        assert s["rep"] == r["rep"]
        rec = {"suite": suite, "mode": "pair", "engine": engine, "transport": transport or ("unix" if listen.startswith("unix:") else "tcp"),
               "link": link, "sender": s_impl, "receiver": r_impl, "sender_host": s_host.name, "receiver_host": r_host.name,
               "storage": storage, "cache": cache, "L": L, "C": C, "B": B, "N": s["N"], "rep": s["rep"], "warmup": s["warmup"],
               "s": s, "r": r, "tags": dict(tags or {}),
               "orchestrator": {"sender_argv": sargv, "receiver_argv": rargv, "wall_start": t0, "wall_end": t1}}
        if engine == "tacr":
            rec["digest_ok"] = r["m"]["sha256"] == s["m"]["expected_sha256"]
            rec["terminal_ok"] = r["m"]["terminal"] == "CONFIRMED" and s["m"]["terminal"] == "SENT_COMPLETE"
            assert rec["digest_ok"] and rec["terminal_ok"], rec
        append(suite, rec)
        merged.append(rec)
    return merged


# ------------------------------------------------------------------------------ summaries

def gbps(L, t):
    return L / t / 2**20 if t else float("nan")


def summarize(recs):
    """One-line human summary (medians over measured reps)."""
    import statistics as st
    meas = [r for r in recs if not r.get("warmup")]
    if not meas:
        return "no measured reps"
    r0 = meas[0]
    if r0.get("mode") == "pair":
        if r0["engine"] == "null":
            ts = [r["r"]["m"]["first_to_last"] for r in meas]
        else:
            ts = [r["r"]["m"]["offer_to_verified"] for r in meas]
    else:
        ts = [r["t"]["offer_to_verified"] for r in meas]
    rates = [gbps(r0["L"], t) for t in ts]
    return (f"{r0.get('sender')}->{r0.get('receiver')} {r0.get('link', '')} {r0['storage']} L={r0['L']} C={r0['C']} B={r0['B']}: "
            f"median {st.median(rates):.1f} MiB/s (min {min(rates):.1f}, max {max(rates):.1f}, n={len(rates)})")


if __name__ == "__main__":
    sys.exit("import this module from a suite script (see benchmarks/run/suites.py)")
