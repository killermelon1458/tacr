"""Python TACR endpoints for the benchmarks, using only the public `tacr` package API."""

import hashlib
import os
import shutil

import tacr
from tacr import BytesSource, Engine, FileSource, Limits, Phase
from tacr.sqlite_store import SQLiteStore

from . import common

CONTEXT = "bench"
DONE_SENDER = {Phase.SENT_COMPLETE}
FAILED = {Phase.FAILED, Phase.ABANDONED}


def library_info() -> dict:
    root = os.path.dirname(tacr.__file__)
    files = sorted(f for f in os.listdir(root) if f.endswith(".py"))
    h = hashlib.sha256()
    for f in files:
        h.update(f.encode() + b"\0" + open(os.path.join(root, f), "rb").read())
    return {"tacr_path": root, "tacr_version": _dist_version(), "tacr_source_tree_sha256": h.hexdigest()}


def _dist_version():
    try:
        from importlib.metadata import version
        return version("tacr")
    except Exception:
        return None


def limits_for(storage: str, length: int, chunk: int, budget: int) -> tuple[Limits | None, str]:
    """Application resource policy sized for one transfer; capped by published store capabilities."""
    n = common.chunk_count(length, chunk)
    want = dict(frame=max(budget, 65536), chunk=max(chunk, 65500), object=max(length, 1),
                chunks=max(n, 2046), storage=max(4 * length + (1 << 20), 128 << 20),
                metadata=max(4 * budget + 96 * n + (4 << 20), 16 << 20))  # engine reserves 4*B + bitmaps per transfer
    if storage == "durable":
        caps = dict(frame=SQLiteStore.max_frame, object=SQLiteStore.max_object,
                    storage=SQLiteStore.max_storage, metadata=SQLiteStore.max_metadata)
        for k, cap in caps.items():
            if k in ("frame", "object") and want[k] > cap:
                return None, f"Python SQLiteStore capability: {k} {want[k]} > {cap}"
            want[k] = min(want[k], cap)
        want["chunk"] = min(want["chunk"], want["frame"] - 36)
    return Limits(**want), "ok"


class _Endpoint:
    def __init__(self, storage, workdir, limits):
        self.storage = storage
        self.workdir = workdir
        self.store = None
        if storage == "durable":
            os.makedirs(workdir, exist_ok=True)
            self.store = SQLiteStore(os.path.join(workdir, self.db_name))
            self.engine = Engine(self.store, limits)
        else:
            self.engine = Engine(None, limits)
        self.tid = None

    def receive(self, frame):
        return self.engine.receive(CONTEXT, frame)

    def pull(self):
        item = self.engine.pull()
        return None if item is None else item[1]

    def step_all(self) -> int:
        n = 0
        while self.engine.step() is not None:
            n += 1
        return n

    def phase(self):
        return self.engine.status(CONTEXT, self.tid).phase

    def retry(self):
        self.engine.retry(CONTEXT, self.tid)

    def close(self):
        if self.store is not None:
            self.store.close()
            self.store = None


class PySender(_Endpoint):
    db_name = "sender.db"

    def __init__(self, storage, workdir, data_dir, length, chunk, budget, limits):
        super().__init__(storage, workdir, limits)
        if storage == "durable":
            self.source = FileSource(common.object_path(data_dir, length))
            self.expected = common.ensure_object(data_dir, length)["sha256"]
        else:
            data, self.expected = common.load_object(data_dir, length)
            self.source = BytesSource(data)
        self.length, self.chunk, self.budget = length, chunk, budget

    def prepare(self):
        self.tid = self.engine.create_send(CONTEXT, self.source, self.chunk, self.budget)
        self.step_all()
        assert self.phase() is Phase.OFFERED, self.phase()


class PyReceiver(_Endpoint):
    db_name = "receiver.db"

    def __init__(self, storage, workdir, limits, expect=None):
        super().__init__(storage, workdir, limits)
        self.expect = expect

    def accept(self, offer):
        m = offer.manifest
        if self.expect is not None:
            assert (m.layout.length, m.layout.chunk_size, m.budget) == self.expect, "unexpected offer geometry"
        self.engine.accept(offer)
        self.tid = m.transfer_id
        self.engine.retry(CONTEXT, self.tid)  # request all missing chunks

    def chunks(self):
        return self.engine.status(CONTEXT, self.tid).chunks

    def output_sha256(self) -> str:
        out = self.engine.verified_output(CONTEXT, self.tid)
        h = hashlib.sha256()
        step = 1 << 20
        for off in range(0, out.length, step):
            h.update(out.read(off, min(step, out.length - off)))
        return h.hexdigest()


def cleanup(workdir):
    shutil.rmtree(workdir, ignore_errors=True)
