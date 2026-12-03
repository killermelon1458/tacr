"""Compare native CRC and SHA on identical in-memory 100 MiB workloads."""

import argparse
from pathlib import Path
import json
import subprocess
from time import perf_counter

from tacr.integrity import crc32c, sha256


def run(block, passes):
    start = perf_counter()
    crc = 0
    for _ in range(passes):
        crc = crc32c(block, crc)
    crc_seconds = perf_counter() - start
    start = perf_counter()
    digest = sha256()
    for _ in range(passes):
        digest.update(block)
    whole = digest.hexdigest()
    whole_seconds = perf_counter() - start
    start = perf_counter()
    for _ in range(passes):
        chunk = sha256(block).digest()
    chunk_seconds = perf_counter() - start
    return {
        "crc_s": crc_seconds, "whole_sha_s": whole_seconds, "chunk_sha_s": chunk_seconds,
        "crc": f"{crc:08x}", "whole_sha": whole, "last_chunk_sha": chunk.hex(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kotlin_driver_jar", type=Path)
    args = parser.parse_args()
    block = bytes(range(256)) * 256
    run(block, 16)
    python = run(block, 1600)
    peer = json.loads(subprocess.check_output([
        "java", "-XX:-UsePerfData", "-Xmx256m", "--class-path",
        str(args.kotlin_driver_jar), str(Path(__file__).with_name("PrimitiveBench.java")),
    ], text=True, timeout=60))
    for field in ("crc", "whole_sha", "last_chunk_sha"):
        if python[field] != peer[field]:
            raise RuntimeError(f"hash output mismatch: {field}")
    print(json.dumps({"bytes": len(block) * 1600, "buffer": len(block),
                      "python": python, "kotlin": peer}, indent=2))


if __name__ == "__main__":
    main()
