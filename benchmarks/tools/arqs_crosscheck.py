"""Optional cross-check of arqs_capacity.py against the E2EE library's own CBOR encoders.

Run with the E2EE project's interpreter, read-only, e.g.:
  ~/git/arqs-e2ee/python/.venv/bin/python -I benchmarks/tools/arqs_crosscheck.py ~/git/arqs-e2ee/python
Uses only deterministic encoders (cbor.encode, wire.encode_sign1, wire.encode_envelope) and the strict
parse_envelope decoder. Signature, enc and ciphertext bytes are dummies of the exact lengths; no
encryption, signing or key handling is executed. Not a TACR or benchmark dependency.
"""
import os
import sys

e2ee_root = sys.argv[1]
sys.path.insert(0, e2ee_root)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from arqs_e2ee import cbor, wire  # noqa: E402
import arqs_capacity as cap  # noqa: E402

failures = 0
for ctx in ("dev.killermelon1458.pumping.synthetic-preview", "a" * 128, "a"):
    for p in (0, 23, 24, 255, 256, 65535, 65536, 183893, 183929, 195960, 196043, 196044, 1048576):
        message = cbor.encode(["arqs-e2ee.message", 1, "hpke-ed25519.v1", ctx, bytes(32), bytes(32),
                               bytes(32), bytes(16), bytes(p)])
        signed = wire.encode_sign1(message, bytes(64))
        env = wire.encode_envelope(bytes(32), bytes(32) + bytes(len(signed) + 16))
        parsed = wire.parse_envelope(env, max_envelope=len(env))
        ok = (len(env) == cap.envelope_length(p, len(ctx)) == len(cap.representative_envelope(bytes(p), ctx))
              and len(parsed.enc_ct) == 32 + len(signed) + 16)
        failures += not ok
        print(f"context={len(ctx):3d}B payload={p:8d} e2ee_lib_envelope={len(env):8d} formula={cap.envelope_length(p, len(ctx)):8d} ok={ok}")
print("cross-check failures:", failures)
sys.exit(1 if failures else 0)
