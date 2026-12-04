"""One TACR endpoint (sender or receiver) exchanging frames over a stream socket.

Benchmark transport adapter (not part of TACR): each TACR frame is carried as
u32 big-endian length || frame bytes over TCP or a Unix-domain socket. Before the TACR
frames each side sends one hello record (same framing; JSON beginning with '{') so that a
run cannot be confused with another run. Everything after the hellos is TACR frames only.

--engine=null replaces TACR with a synthetic stream of the same frame sizes and counts to
measure the adapter's own ceiling (no TACR work at all).

The receiver is the listener by default; --listen/--connect choose either way.
"""

import argparse
import json
import os
import socket
import struct
import threading
import time
from collections import deque

from . import common

T = time.perf_counter
HDR = struct.Struct(">I")
MAX_RECORD = (1 << 31) - 1


class Link:
    """Length-prefixed frames; a reader thread parses into a deque; writes are coalesced."""

    def __init__(self, sock: socket.socket, max_frame: int):
        self.sock = sock
        self.max_frame = max_frame
        self.q = deque()
        self.cv = threading.Condition()
        self.eof = False
        self.error = None
        self.rx_bytes = 0
        self.tx_bytes = 0
        self.out = []
        self.out_len = 0
        self.flush_at = 1 << 18
        # Bounded receive queue: when the consumer falls behind, the reader stops reading so that TCP / socket
        # flow control pushes back on the peer, instead of buffering an unbounded backlog in this process.
        self.qbytes = 0
        self.qcap = max(8 << 20, 4 * max_frame)
        self.thread = threading.Thread(target=self._reader, daemon=True)

    def start(self):
        self.thread.start()

    def _reader(self):
        buf = bytearray(1 << 22)
        view = memoryview(buf)
        start = end = 0
        sock = self.sock
        try:
            while True:
                with self.cv:
                    while self.qbytes >= self.qcap:
                        self.cv.wait(0.5)
                if end == len(buf):
                    if start:
                        buf[: end - start] = buf[start:end]
                        end -= start
                        start = 0
                    else:
                        buf.extend(bytes(len(buf)))
                        view = memoryview(buf)
                got = sock.recv_into(view[end:])
                if not got:
                    break
                end += got
                self.rx_bytes += got
                frames = []
                while end - start >= 4:
                    (n,) = HDR.unpack_from(buf, start)
                    if n > self.max_frame + 65536:
                        raise ValueError(f"record length {n} exceeds limit")
                    if end - start - 4 < n:
                        if n + 4 > len(buf):
                            need = n + 4 - (len(buf) - start)
                            buf.extend(bytes(need))
                            view = memoryview(buf)
                        break
                    frames.append(bytes(view[start + 4: start + 4 + n]))
                    start += 4 + n
                if start == end:
                    start = end = 0
                if frames:
                    with self.cv:
                        self.q.extend(frames)
                        self.qbytes += sum(len(f) for f in frames)
                        self.cv.notify_all()
        except Exception as e:  # reported by the main loop
            self.error = repr(e)
        with self.cv:
            self.eof = True
            self.cv.notify_all()

    def take(self, timeout: float) -> list:
        with self.cv:
            if not self.q and not self.eof and timeout > 0:
                self.cv.wait(timeout)
            items = list(self.q)
            self.q.clear()
            self.qbytes = 0  # pushed-back barrier records are small and not counted
            self.cv.notify_all()
            return items

    def wait(self, timeout: float) -> None:
        """Block until a frame is queued, EOF, or timeout; consumes nothing."""
        with self.cv:
            if not self.q and not self.eof:
                self.cv.wait(timeout)

    def queue(self, frame: bytes):
        self.out.append(HDR.pack(len(frame)))
        self.out.append(frame)
        self.out_len += 4 + len(frame)
        if self.out_len >= self.flush_at:
            self.flush()

    def flush(self):
        if self.out:
            data = b"".join(self.out)
            self.sock.sendall(data)
            self.tx_bytes += len(data)
            self.out.clear()
            self.out_len = 0


def open_socket(a) -> socket.socket:
    spec = a.listen or a.connect
    if spec.startswith("unix:"):
        fam, addr = socket.AF_UNIX, spec[5:]
    else:
        host, port = spec.rsplit(":", 1)
        fam, addr = socket.AF_INET, (host, int(port))
    if a.listen:
        if fam == socket.AF_UNIX and os.path.exists(addr):
            os.unlink(addr)
        srv = socket.socket(fam, socket.SOCK_STREAM)
        if fam == socket.AF_INET:
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(addr)
        srv.listen(1)
        srv.settimeout(a.accept_timeout)
        s, _ = srv.accept()
        srv.close()
        if fam == socket.AF_UNIX:
            os.unlink(addr)
    else:
        deadline = time.time() + a.accept_timeout
        while True:
            s = socket.socket(fam, socket.SOCK_STREAM)
            try:
                s.connect(addr)
                break
            except OSError:
                s.close()
                if time.time() > deadline:
                    raise
                time.sleep(0.05)
    s.settimeout(None)
    if fam == socket.AF_INET:
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return s


def hello(link: Link, mine: dict) -> dict:
    link.queue(json.dumps(mine).encode())
    link.flush()
    deadline = T() + 60
    while T() < deadline:
        got = link.take(0.5)
        if got:
            theirs = json.loads(got[0])
            if len(got) > 1:  # put back anything that followed the hello
                with link.cv:
                    link.q.extendleft(reversed(got[1:]))
            for k in ("run_id", "L", "C", "B", "engine", "reps", "warmup"):
                if theirs.get(k) != mine.get(k):
                    raise SystemExit(f"hello mismatch on {k}: {theirs.get(k)} != {mine.get(k)}")
            return theirs
        if link.eof:
            raise SystemExit(f"peer closed before hello ({link.error})")
    raise SystemExit("hello timeout")


def take_tacr(link, timeout):
    """Take TACR frames only. A JSON control record (barrier) ends the batch and is pushed back for barrier();
    TACR frames start with the "TACR" magic, so a leading '{' cannot be a TACR frame."""
    got = link.take(timeout)
    for i, f in enumerate(got):
        if f[:1] == b"{":
            with link.cv:
                link.q.extendleft(reversed(got[i:]))
            return got[:i]
    return got


# ------------------------------------------------------------------------- TACR roles

def run_sender(a, link, stats_tx, stats_rx):
    from tacr import Phase
    from . import engines
    limits, why = engines.limits_for(a.storage, a.length, a.chunk, a.budget)
    if limits is None:
        raise SystemExit(f"unsupported: {why}")
    if a.storage == "durable" and a.cache == "cold":
        common.evict_from_page_cache(common.object_path(a.data_dir, a.length))
    ep = engines.PySender(a.storage, a.work, a.data_dir, a.length, a.chunk, a.budget, limits)
    m = {}
    common.reset_hwm()
    cpu0 = common.proc_cpu()
    t0 = T()
    ep.prepare()
    m["prepare"] = T() - t0
    cpu1 = common.proc_cpu()
    f = ep.pull()
    stats_tx.add(f)
    link.queue(f)
    link.flush()
    t_offer = T()
    last_progress = T()
    retries = 0
    while True:
        got = take_tacr(link, 0.0)
        for f in got:
            stats_rx.add(f)
            ep.receive(f)
        produced = 0
        while (f := ep.pull()) is not None:
            stats_tx.add(f)
            link.queue(f)
            produced += 1
        link.flush()
        ep.step_all()
        ph = ep.phase()
        if ph is Phase.SENT_COMPLETE:
            while (f := ep.pull()) is not None:   # COMPLETE_ACK
                stats_tx.add(f)
                link.queue(f)
            link.flush()
            break
        if ph in engines.FAILED:
            raise RuntimeError(f"sender failed: {ph}")
        if got or produced:
            last_progress = T()
            continue
        if link.eof:
            raise RuntimeError(f"peer closed early ({link.error})")
        if T() - last_progress > a.retry_after:
            ep.retry()
            retries += 1
            last_progress = T()
        link.wait(0.002)
    t_done = T()
    cpu2 = common.proc_cpu()
    m.update({"offer_to_sent_complete": t_done - t_offer, "total": t_done - t0, "retries": retries,
              "terminal": str(ep.phase())})
    m["cpu"] = {"prepare_user": cpu1[0] - cpu0[0], "prepare_sys": cpu1[1] - cpu0[1],
                "transfer_user": cpu2[0] - cpu1[0], "transfer_sys": cpu2[1] - cpu1[1]}
    m["peak_rss_kib"] = common.vm_hwm_kib()
    m["expected_sha256"] = ep.expected
    ep.close()
    return m


def run_receiver(a, link, stats_tx, stats_rx):
    from tacr import Phase
    from . import engines
    limits, why = engines.limits_for(a.storage, a.length, a.chunk, a.budget)
    if limits is None:
        raise SystemExit(f"unsupported: {why}")
    ep = engines.PyReceiver(a.storage, a.work, limits, (a.length, a.chunk, a.budget))
    n = common.chunk_count(a.length, a.chunk)
    m = {}
    common.reset_hwm()
    t_offer = t_accept = t_first = t_all = t_ver = None
    data = 0
    cpu0 = None
    retries = 0
    last_progress = T()
    while True:
        got = take_tacr(link, 0.05 if t_offer is None else 0.0)
        for f in got:
            t = stats_rx.add(f)
            if t == 3:
                data += 1
                if t_first is None:
                    t_first = T()
            res = ep.receive(f)
            if res.offer is not None and t_accept is None:
                t_offer = T()
                cpu0 = common.proc_cpu()
                ep.accept(res.offer)
                t_accept = T()
            if t == 3 and data >= n and t_all is None and ep.phase() is not Phase.RECEIVING:
                t_all = T()
        if t_accept is None:
            if link.eof:
                raise RuntimeError(f"no offer ({link.error})")
            continue
        steps = ep.step_all()
        produced = 0
        while (f := ep.pull()) is not None:
            stats_tx.add(f)
            link.queue(f)
            produced += 1
        link.flush()
        ph = ep.phase()
        if t_ver is None and ph in (Phase.VERIFIED, Phase.CONFIRMED):
            t_ver = T()
        if ph is Phase.CONFIRMED:
            break
        if ph in engines.FAILED:
            raise RuntimeError(f"receiver failed: {ph}")
        if got or produced or steps:
            last_progress = T()
            continue
        if link.eof:
            raise RuntimeError(f"peer closed early ({link.error})")
        if T() - last_progress > a.retry_after:
            ep.retry()
            retries += 1
            last_progress = T()
        link.wait(0.002)
    t_conf = T()
    cpu1 = common.proc_cpu()
    digest = ep.output_sha256()
    m.update({"offer_to_accept": t_accept - t_offer, "accept_to_first_data": (t_first or t_accept) - t_accept,
              "data_movement": (t_all or t_ver) - (t_first or t_accept), "verify": t_ver - (t_all or t_ver),
              "offer_to_verified": t_ver - t_offer, "verified_to_confirmed": t_conf - t_ver,
              "offer_to_confirmed": t_conf - t_offer, "retries": retries, "terminal": str(ep.phase()),
              "sha256": digest})
    m["cpu"] = {"transfer_user": cpu1[0] - cpu0[0], "transfer_sys": cpu1[1] - cpu0[1]}
    m["peak_rss_kib"] = common.vm_hwm_kib()
    ep.close()
    return m


# ------------------------------------------------------------------------- null adapter ceiling
# Sender waits for one request record, then sends N records of size C+36 (DATA-sized) and
# waits for one final record. The receiver sends the request, counts N records, replies.

def take_one(link):
    """Wait for one record and leave any that follow (e.g. the peer's barrier record) queued."""
    while True:
        got = link.take(0.05)
        if got:
            if len(got) > 1:
                with link.cv:
                    link.q.extendleft(reversed(got[1:]))
            return got[0]
        if link.eof:
            raise RuntimeError("eof")


def run_null(a, link, stats_tx, stats_rx):
    n = common.chunk_count(a.length, a.chunk)
    sizes = [min(a.chunk, a.length - i * a.chunk) + 36 for i in (0, n - 1)] if n else []
    full = bytearray(b"TACR\x01\x03" + bytes(a.chunk + 30))
    last = bytes(full[: sizes[-1]]) if n else b""
    full = bytes(full)
    m = {}
    cpu0 = common.proc_cpu()
    if a.role == "sender":
        take_one(link)
        t0 = T()
        for i in range(n):
            f = full if i < n - 1 else last
            stats_tx.frames += 1
            stats_tx.bytes += len(f)
            link.queue(f)
        link.flush()
        take_one(link)
        m["first_to_last"] = T() - t0
    else:
        link.queue(b"TACR\x01\x04req")
        link.flush()
        got = 0
        t_first = None
        while got < n:
            items = link.take(0.05)
            if items and t_first is None:
                t_first = T()
            for f in items:
                stats_rx.frames += 1
                stats_rx.bytes += len(f)
            got += len(items)
            if not items and link.eof:
                raise RuntimeError("eof")
        t_last = T()
        link.queue(b"TACR\x01\x08done")
        link.flush()
        m["first_to_last"] = t_last - (t_first or t_last)
    cpu1 = common.proc_cpu()
    m["cpu"] = {"transfer_user": cpu1[0] - cpu0[0], "transfer_sys": cpu1[1] - cpu0[1]}
    m["peak_rss_kib"] = common.vm_hwm_kib()
    return m


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--role", choices=("sender", "receiver"), required=True)
    ap.add_argument("--engine", choices=("tacr", "null"), default="tacr")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--listen", help="HOST:PORT or unix:/path")
    g.add_argument("--connect", help="HOST:PORT or unix:/path")
    ap.add_argument("--length", type=int, required=True)
    ap.add_argument("--chunk", type=int, required=True)
    ap.add_argument("--budget", type=int, required=True)
    ap.add_argument("--storage", choices=("memory", "durable"), default="memory")
    ap.add_argument("--cache", choices=("warm", "cold"), default="warm")
    ap.add_argument("--data-dir", required=True)
    ap.add_argument("--work-dir", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--retry-after", type=float, default=10.0)
    ap.add_argument("--accept-timeout", type=float, default=120.0)
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--warmup", type=int, default=0)
    ap.add_argument("--out")
    ap.add_argument("--tag", action="append", default=[], help="key=value recorded in the result")
    a = ap.parse_args()
    ok, why = common.valid_layout(a.length, a.chunk, a.budget)
    if not ok and a.engine == "tacr":  # the null adapter stream carries no TACR layout
        raise SystemExit(f"invalid layout: {why}")
    if a.role == "sender" and a.engine == "tacr":
        common.ensure_object(a.data_dir, a.length)
    sock = open_socket(a)
    link = Link(sock, a.budget)
    link.start()
    mine = {"run_id": a.run_id, "L": a.length, "C": a.chunk, "B": a.budget, "engine": a.engine,
            "impl": "python", "role": a.role, "reps": a.reps, "warmup": a.warmup}
    theirs = hello(link, mine)
    tags = dict(kv.split("=", 1) for kv in a.tag)
    lib = None
    if a.engine == "tacr":
        from . import engines
        lib = engines.library_info()
    for rep in range(a.warmup + a.reps):
        a.work = os.path.join(a.work_dir, f"peer-{a.role}-{a.run_id}-{rep}")
        stats_tx, stats_rx = common.FrameStats(), common.FrameStats()
        tx0, rx0 = link.tx_bytes, link.rx_bytes
        if a.engine == "null":
            m = run_null(a, link, stats_tx, stats_rx)
        elif a.role == "sender":
            m = run_sender(a, link, stats_tx, stats_rx)
        else:
            m = run_receiver(a, link, stats_tx, stats_rx)
        if a.engine == "tacr":
            engines.cleanup(a.work)
        barrier(link, rep)
        rec = {"run_id": a.run_id, "role": a.role, "impl": "python", "peer_impl": theirs.get("impl"),
               "engine": a.engine, "storage": a.storage, "cache": a.cache, "endpoint": a.listen or a.connect,
               "L": a.length, "C": a.chunk, "B": a.budget, "N": common.chunk_count(a.length, a.chunk),
               "rep": rep, "warmup": rep < a.warmup, "m": m, "tx": stats_tx.as_dict(), "rx": stats_rx.as_dict(),
               "link_bytes": {"tx": link.tx_bytes - tx0, "rx": link.rx_bytes - rx0}, "host": common.host_info(),
               "tags": tags}
        if lib:
            rec["lib"] = lib
        common.emit(a.out, rec)
    try:
        sock.shutdown(socket.SHUT_WR)
    except OSError:
        pass
    deadline = T() + 30
    while not link.eof and T() < deadline:
        link.take(0.1)
    sock.close()


def barrier(link: Link, rep: int) -> None:
    """Both sides send a control record after finishing a repetition and wait for the other's."""
    link.queue(json.dumps({"rep_done": rep}).encode())
    link.flush()
    deadline = T() + 600
    while T() < deadline:
        got = link.take(0.5)
        for i, f in enumerate(got):
            if f[:1] == b"{" and json.loads(f).get("rep_done") == rep:
                rest = got[i + 1:]
                if rest:  # frames of the next repetition that arrived in the same batch
                    with link.cv:
                        link.q.extendleft(reversed(rest))
                return
        if link.eof:
            raise RuntimeError(f"peer closed at barrier ({link.error})")
    raise RuntimeError("barrier timeout")


if __name__ == "__main__":
    main()
