#!/usr/bin/env python3
"""Show: for an error confined to DATA chunk bytes, frame-CRC and chunk-CRC detection are identical
(CRC is affine; same generator; error positions relative to the end differ only by the trailer-free tail)."""
import random, struct, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from tacr_indep import crc32c, encode
from sim import collide
r = random.Random(7)
agree = same_miss = 0
for t in range(3000):
    chunk = bytes(r.randrange(256) for _ in range(r.randrange(5, 200)))
    frame = encode(3, struct.pack('>I', 5) + chunk)
    if t % 3 == 0:
        bad = collide(chunk)                      # chunk-CRC-preserving error
    else:
        bad = bytearray(chunk); bad[r.randrange(len(bad))] ^= 1 << r.randrange(8); bad = bytes(bad)
    f2 = frame[:32] + bad + frame[-4:]            # in-transit corruption, trailer NOT recomputed
    frame_ok = struct.unpack('>I', f2[-4:])[0] == crc32c(f2[:-4])
    chunk_ok = crc32c(bad) == crc32c(chunk)
    agree += frame_ok == chunk_ok
    same_miss += frame_ok and chunk_ok
print(f'{agree}/3000 trials: frame-CRC verdict == chunk-CRC verdict; {same_miss} errors escaped BOTH '
      f'(every chunk-CRC-colliding transit error also passes the unrecomputed frame CRC)')
