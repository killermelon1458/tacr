#!/usr/bin/env python3
"""Largest TACR frame budget and chunk size that fit one default ARQS packet.

Read-only derivation; executes no encryption, contacts no ARQS server and
imports neither ARQS nor the E2EE library. Sources (inspected read-only):

* ARQS server  ~/git/arqs/arqs-server/app/config.py: ``max_packet_bytes = 256 * 1024``;
  app/services.py ``payload_size_bytes``: UTF-8 length of
  ``json.dumps({"headers","body","data","meta"}, separators=(",", ":"), ensure_ascii=False)``;
  app/main.py rejects ``packet_bytes > max_packet_bytes``. packet_id, endpoint IDs,
  version and ttl are NOT counted.
* ARQS E2EE    ~/git/arqs-e2ee/docs/ARQS_INTEGRATION.md: standard padded Base64 of the
  complete ``wire_bytes`` in ``body``; six fixed headers; ``data`` and ``meta`` empty.
  docs/PROTOCOL_V1.md §4.2, §7, §8 and Appendix A: deterministic CBOR COSE_Sign1 inner
  message, HPKE base mode (enc 32 B, AES-256-GCM tag 16 B), outer envelope.
* Pumping Tracker ~/Documents/Syncthing-Git/pumping-tracker,
  app/src/arqsTransport/.../ArqsCarrier.kt: ``packetBodyBudget`` default 180 KiB applied to
  ``wire_bytes`` before Base64, same six headers; context string from SecurePreview.kt.

The TACR frame is assumed to be the E2EE ``application_payload`` byte string with no
additional application wrapper. Any application wrapper must be subtracted as well.
"""

import argparse
import base64
import json
import os
import sys

ARQS_DEFAULT_MAX_PACKET_BYTES = 256 * 1024
PUMPING_TRACKER_WIRE_BUDGET = 180 * 1024
PUMPING_TRACKER_CONTEXT = "dev.killermelon1458.pumping.synthetic-preview"
E2EE_HEADERS = {
    "arqs_envelope": "v1",
    "arqs_type": "encrypted.v1",
    "content_type": "application/octet-stream",
    "content_transfer_encoding": "base64",
    "content_encoding": "identity",
    "encryption": "hpke-ed25519.v1",
}
TACR_DATA_OVERHEAD = 36  # 32-byte envelope + 4-byte chunk index (TACR WIRE_FORMAT §1, §3.3)


def cbor_head(major: int, n: int) -> bytes:
    """Shortest-form CBOR head (RFC 8949 §4.2.1)."""
    if n < 24:
        return bytes([major << 5 | n])
    for ai, width in ((24, 1), (25, 2), (26, 4), (27, 8)):
        if n < 1 << (8 * width):
            return bytes([major << 5 | ai]) + n.to_bytes(width, "big")
    raise ValueError(n)


def bstr(b: bytes) -> bytes:
    return cbor_head(2, len(b)) + b


def tstr(s: str) -> bytes:
    b = s.encode("utf-8")
    return cbor_head(3, len(b)) + b


def arr(*items: bytes) -> bytes:
    return cbor_head(4, len(items)) + b"".join(items)


def representative_envelope(payload: bytes, context: str, filler: bytes = b"\xa5") -> bytes:
    """Structurally exact E2EE V1 envelope with dummy IDs, signature, enc and ciphertext.

    Lengths are exact; contents are not a valid encryption (no crypto is executed).
    """
    f = lambda n: (filler * n)[:n]
    message = arr(tstr("arqs-e2ee.message"), cbor_head(0, 1), tstr("hpke-ed25519.v1"), tstr(context),
                  bstr(f(32)), bstr(f(32)), bstr(f(32)), bstr(f(16)), bstr(payload))
    signed = b"\xd2" + arr(bstr(bytes.fromhex("a10132")), b"\xa0", bstr(message), bstr(f(64)))
    enc_ct = f(32) + f(len(signed) + 16)  # enc || (ciphertext of equal length || 16-byte GCM tag)
    outer_header = arr(cbor_head(0, 1), tstr("hpke-ed25519.v1"), bstr(f(32)))
    return arr(outer_header, bstr(enc_ct))


def envelope_length(payload_len: int, context_len: int) -> int:
    """Closed-form wire_bytes length for an application payload of payload_len bytes."""
    h = lambda n: len(cbor_head(0, n))
    message = 1 + 18 + 1 + 16 + h(context_len) + context_len + 3 * 34 + 17 + h(payload_len) + payload_len
    signed = 1 + 1 + 4 + 1 + h(message) + message + 66
    e = 32 + signed + 16
    return 1 + 52 + h(e) + e


def arqs_packet_bytes(wire: bytes) -> int:
    """Exact ARQS server accounting (services.payload_size_bytes)."""
    envelope = {"headers": E2EE_HEADERS, "body": base64.b64encode(wire).decode("ascii"), "data": {}, "meta": {}}
    return len(json.dumps(envelope, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def arqs_json_fixed_overhead() -> int:
    return arqs_packet_bytes(b"") - 0  # body "" -> everything except the Base64 characters


def max_payload(fits) -> int:
    lo, hi = 0, 1 << 22
    assert fits(lo) and not fits(hi)
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (mid, hi) if fits(mid) else (lo, mid)
    return lo


def check_fixtures(root: str) -> list[dict]:
    """Compare the closed form with every envelope in the E2EE valid.json fixtures."""
    path = os.path.join(root, "test-vectors", "v1", "valid.json")
    data = json.load(open(path))
    context = data["context"]
    rows = []
    msgs = list(data["messages"]) + list(data["extra_messages"].values())
    for m in msgs:
        payload = bytes.fromhex(m["application_payload"])
        env = bytes.fromhex(m["envelope"])
        predicted = envelope_length(len(payload), len(context.encode()))
        rep = representative_envelope(payload, context)
        rows.append({"payload": len(payload), "fixture_envelope": len(env), "formula": predicted,
                     "representative": len(rep), "match": predicted == len(env) == len(rep),
                     "prefix_match": env[:20] == rep[:20]})
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--e2ee-root", default=os.path.expanduser("~/git/arqs-e2ee"))
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    out = {"arqs_default_max_packet_bytes": ARQS_DEFAULT_MAX_PACKET_BYTES,
           "arqs_json_fixed_bytes_with_e2ee_headers": arqs_packet_bytes(b""),
           "pumping_tracker_wire_budget": PUMPING_TRACKER_WIRE_BUDGET}
    if os.path.isdir(a.e2ee_root):
        out["fixture_check"] = check_fixtures(a.e2ee_root)
    cases = {}
    for label, ctx_len in (("pumping_tracker_context_45B", len(PUMPING_TRACKER_CONTEXT)),
                           ("worst_case_context_128B", 128), ("min_context_1B", 1)):
        ctx = (PUMPING_TRACKER_CONTEXT if ctx_len == 45 else "a" * ctx_len)
        # Constraint 1: ARQS server default packet limit (JSON incl. Base64 body).
        b_server = max_payload(lambda p: arqs_packet_bytes(representative_envelope(bytes(p), ctx)) <= ARQS_DEFAULT_MAX_PACKET_BYTES)
        # Constraint 2: Pumping Tracker carrier wire budget (pre-Base64), which also satisfies the server limit.
        b_pt = max_payload(lambda p: envelope_length(p, ctx_len) <= PUMPING_TRACKER_WIRE_BUDGET)
        for name, b in (("server_default", b_server), ("pumping_tracker_carrier", b_pt)):
            wire = representative_envelope(bytes(b), ctx)
            assert len(wire) == envelope_length(b, ctx_len)
            nxt = representative_envelope(bytes(b + 1), ctx)
            cases[f"{label}/{name}"] = {
                "context_bytes": ctx_len, "tacr_budget_B": b, "tacr_chunk_C": b - TACR_DATA_OVERHEAD,
                "e2ee_overhead": len(wire) - b, "wire_bytes": len(wire),
                "base64_chars": len(base64.b64encode(wire)), "arqs_packet_bytes": arqs_packet_bytes(wire),
                "arqs_packet_bytes_at_B_plus_1": arqs_packet_bytes(nxt), "wire_bytes_at_B_plus_1": len(nxt),
                "tacr_Ncap": (b - 64) // 32, "tacr_Lcap_at_tight_C": (b - TACR_DATA_OVERHEAD) * ((b - 64) // 32),
            }
    out["cases"] = cases
    if a.json:
        print(json.dumps(out, indent=2))
        return
    print(f"ARQS default max_packet_bytes = {ARQS_DEFAULT_MAX_PACKET_BYTES}; fixed JSON bytes with E2EE headers and empty body = {out['arqs_json_fixed_bytes_with_e2ee_headers']}")
    for r in out.get("fixture_check", []):
        print("fixture", r)
    for k, v in cases.items():
        print(k, v)
    ok = all(r["match"] for r in out.get("fixture_check", [])) if "fixture_check" in out else None
    print("fixture formula check:", ok)
    if ok is False:
        sys.exit(1)


if __name__ == "__main__":
    main()
