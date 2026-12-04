"""Shared benchmark helpers: deterministic objects, V1 geometry, process metrics.

Benchmark tooling only. Independent of the TACR libraries: it never imports `tacr`.
"""

import hashlib
import json
import os
import platform
import socket
import struct
import sys
import time

# ---------------------------------------------------------------- deterministic objects
# Object bytes = a SplitMix64 base block of BASE_LEN bytes (odd length, so chunk contents do
# not repeat at power-of-two alignments), tiled to the requested length. Kotlin implements the
# identical generator (tacrbench.Objects) and both verify the SHA-256 recorded in the manifest.

BASE_LEN = 1_048_583  # prime
SEED = 0x7AC2_B3E5_C4D1_0F17
MASK = (1 << 64) - 1


def base_block() -> bytes:
    out = bytearray()
    x = SEED
    words = (BASE_LEN + 7) // 8
    pack = struct.Struct("<Q").pack
    for _ in range(words):
        x = (x + 0x9E3779B97F4A7C15) & MASK
        z = x
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
        out += pack(z ^ (z >> 31))
    return bytes(out[:BASE_LEN])


def object_path(data_dir: str, length: int) -> str:
    return os.path.join(data_dir, "objects", f"obj-{length}.bin")


def ensure_object(data_dir: str, length: int) -> dict:
    """Create (once) the deterministic object file and its SHA-256 sidecar; fsync both."""
    path = object_path(data_dir, length)
    meta_path = path + ".json"
    if os.path.exists(path) and os.path.exists(meta_path):
        meta = json.load(open(meta_path))
        if meta["length"] == length and os.path.getsize(path) == length:
            return meta
    os.makedirs(os.path.dirname(path), exist_ok=True)
    block = base_block()
    digest = hashlib.sha256()
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        left = length
        while left:
            part = block[: min(left, len(block))]
            f.write(part)
            digest.update(part)
            left -= len(part)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    meta = {"length": length, "sha256": digest.hexdigest(), "generator": "splitmix64-tiled-v1",
            "base_len": BASE_LEN, "seed": SEED}
    with open(meta_path, "w") as f:
        json.dump(meta, f)
        f.flush()
        os.fsync(f.fileno())
    dfd = os.open(os.path.dirname(path), os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)
    return meta


def load_object(data_dir: str, length: int) -> tuple[bytes, str]:
    meta = ensure_object(data_dir, length)
    with open(object_path(data_dir, length), "rb") as f:
        data = f.read()
    assert len(data) == length
    return data, meta["sha256"]


def evict_from_page_cache(path: str) -> None:
    """Per-file cold-cache preparation (no global cache drop): fsync, then POSIX_FADV_DONTNEED."""
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    finally:
        os.close(fd)


def resident_fraction(path: str) -> float | None:
    """Fraction of the file's pages in the page cache (mincore via mmap is not in stdlib; use fincore if present)."""
    return None


# ---------------------------------------------------------------- V1 geometry (RESOURCE_LIMITS)
# Re-derived here from the normative text, independently of both libraries.

def chunk_count(length: int, chunk: int) -> int:
    return length // chunk + (1 if length % chunk else 0)


def ncap(budget: int) -> int:
    return min((budget - 112) // 4, (budget - 64) // 32)


def valid_layout(length: int, chunk: int, budget: int) -> tuple[bool, str]:
    if not 112 <= budget <= 2**32 - 1:
        return False, "B outside [112, 2^32-1]"
    if not 1 <= chunk <= budget - 36:
        return False, "C outside [1, B-36]"
    n = chunk_count(length, chunk)
    if 112 + 4 * n > budget:
        return False, f"MANIFEST 112+4N={112 + 4 * n} > B"
    if 64 + 32 * n > budget:
        return False, f"RECOVERY_MANIFEST 64+32N={64 + 32 * n} > B"
    return True, "ok"


def minimum_budget(length: int, chunk: int) -> int:
    n = chunk_count(length, chunk)
    return max(112, chunk + 36, 112 + 4 * n, 64 + 32 * n)


# ---------------------------------------------------------------- process metrics (Linux)

def proc_cpu() -> tuple[float, float]:
    """(user, system) CPU seconds of this whole process, from /proc/self/stat."""
    fields = open("/proc/self/stat").read().rsplit(")", 1)[1].split()
    tick = os.sysconf("SC_CLK_TCK")
    return int(fields[11]) / tick, int(fields[12]) / tick


def rusage_cpu() -> tuple[float, float]:
    import resource
    r = resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime, r.ru_stime


def vm_hwm_kib() -> int | None:
    for line in open("/proc/self/status"):
        if line.startswith("VmHWM:"):
            return int(line.split()[1])
    return None


def vm_rss_kib() -> int | None:
    for line in open("/proc/self/status"):
        if line.startswith("VmRSS:"):
            return int(line.split()[1])
    return None


def reset_hwm() -> bool:
    """Reset this process's peak RSS (Linux >= 4.0: write 5 to /proc/self/clear_refs)."""
    try:
        with open("/proc/self/clear_refs", "w") as f:
            f.write("5")
        return True
    except OSError:
        return False


def io_counters() -> dict:
    out = {}
    try:
        for line in open("/proc/self/io"):
            k, v = line.split(":")
            out[k.strip()] = int(v)
    except OSError:
        pass
    return out


def now() -> float:
    return time.perf_counter()


def host_info() -> dict:
    info = {"hostname": socket.gethostname(), "python": sys.version.split()[0],
            "implementation": platform.python_implementation(), "machine": platform.machine(),
            "kernel": platform.release(), "cpus": os.cpu_count()}
    try:  # tacr >= 0.1.0a3.dev0 reports its CRC-32C backend; 0.1.0a2 has only the built-in one
        import tacr.integrity as integrity
        info["tacr_crc32c_backend"] = getattr(integrity, "crc32c_backend", lambda: "python (0.1.0a2)")()
    except ImportError:
        pass
    return info


def emit(path: str | None, record: dict) -> None:
    line = json.dumps(record, sort_keys=True)
    if path:
        with open(path, "a") as f:
            f.write(line + "\n")
    print(line, flush=True)


# ---------------------------------------------------------------- frame helpers (wire layout facts)
TYPE_NAMES = {1: "MANIFEST", 2: "REQUEST_MANIFEST", 3: "DATA", 4: "REQUEST_DATA", 5: "REQUEST_RECOVERY",
              6: "RECOVERY_MANIFEST", 7: "COMPLETE", 8: "COMPLETE_ACK"}


class FrameStats:
    """Counts frames/bytes per type and direction. Only REQUEST_DATA payloads are inspected (popcount)."""

    __slots__ = ("frames", "bytes", "by_type", "request_bits", "request_frames")

    def __init__(self):
        self.frames = 0
        self.bytes = 0
        self.by_type = [0] * 9
        self.request_bits = 0
        self.request_frames = 0

    def add(self, frame: bytes) -> int:
        t = frame[5]
        self.frames += 1
        self.bytes += len(frame)
        self.by_type[t if 0 < t < 9 else 0] += 1
        if t == 4:
            self.request_frames += 1
            self.request_bits += int.from_bytes(frame[28:-4], "little").bit_count()
        return t

    def as_dict(self) -> dict:
        d = {"frames": self.frames, "bytes": self.bytes,
             "by_type": {TYPE_NAMES[i]: c for i, c in enumerate(self.by_type) if i and c}}
        if self.request_frames:
            d["request_frames"] = self.request_frames
            d["requested_chunks"] = self.request_bits
            d["mean_request_batch"] = self.request_bits / self.request_frames
        return d
