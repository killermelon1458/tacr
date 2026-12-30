#!/usr/bin/env python3
"""Arithmetic checks and size tables for the PROPOSED V1 Draft 3 (docs/proposals/v1-draft-3).

This is a design calculator, not a TACR implementation: it has no engine, storage or frame codec.
Usage: check_layout.py          run the checks
       check_layout.py --tables print the Markdown tables of message sizes used in DESIGN.md
       check_layout.py --needs  print the table of memory and storage used in STORAGE_AND_RESOURCES.md
"""
import hashlib
import itertools
import random
import sys

ENVELOPE, PREFIX = 32, b"TACR-V1-D3\0"
L_MAX = 2**61 - 1
CRC, SHA = 1, 2
WIDTH = {CRC: 4, SHA: 32}
BUDGETS = (255, 512, 1024, 4096, 65536, 183929, 1048576)


def ceil_div(a, b):
    return a // b + (1 if a % b else 0)


def chunk_count(length, chunk):
    return ceil_div(length, chunk)


def inline(kind, n, budget):
    return n <= ((budget - 112) // 4 if kind == CRC else (budget - 64) // 32)


def page_layout(kind, n, budget):
    """Smallest d with E(d) >= 1 and ceil(n / E(d)) <= 2^d. Returns (d, E, P) or None."""
    d = 0
    while True:
        room = budget - 41 - 32 * d
        if room < WIDTH[kind]:
            return None
        entries = room // WIDTH[kind]
        pages = ceil_div(n, entries)
        if pages <= 1 << d:
            return d, entries, pages
        d += 1


def feasible(length, chunk, budget):
    if not (112 <= budget < 2**32 and 1 <= chunk <= budget - 40 and 0 <= length <= L_MAX):
        return False
    n = chunk_count(length, chunk)
    if not inline(CRC, n, budget) and (budget < 144 or page_layout(CRC, n, budget) is None):
        return False
    return inline(SHA, n, budget) or page_layout(SHA, n, budget) is not None


def max_count(kind, budget):
    """Largest N with an inline or paged form (before the 2^61-1 length bound)."""
    best = max(0, (budget - 112) // 4 if kind == CRC else (budget - 64) // 32)
    d = 0
    while (kind == SHA or budget >= 144) and (room := budget - 41 - 32 * d) >= WIDTH[kind] and d <= 61:
        best = max(best, (room // WIDTH[kind]) << d)
        d += 1
    return best


# --- Merkle tree: leaf = H(prefix 00 kind entries), node = H(prefix 01 left right), RFC 9162 shape ---
def leaf(kind, entries):
    return hashlib.sha256(PREFIX + b"\0" + bytes([kind]) + entries).digest()


def node(left, right):
    return hashlib.sha256(PREFIX + b"\1" + left + right).digest()


def split(n):
    return 1 << ((n - 1).bit_length() - 1)


def root(leaves):
    if len(leaves) == 1:
        return leaves[0]
    k = split(len(leaves))
    return node(root(leaves[:k]), root(leaves[k:]))


def proof(i, leaves):
    if len(leaves) == 1:
        return []
    k = split(len(leaves))
    if i < k:
        return proof(i, leaves[:k]) + [root(leaves[k:])]
    return proof(i - k, leaves[k:]) + [root(leaves[:k])]


def proof_length(i, pages):
    count, last = 0, pages - 1
    while last:
        if i & 1 or i < last:
            count += 1
        i, last = i >> 1, last >> 1
    return count


def fold(i, pages, digest, siblings):
    """The iterative verification written in PROTOCOL.md section 4.3."""
    last, used = pages - 1, 0
    while last:
        if i & 1:
            digest, used = node(siblings[used], digest), used + 1
        elif i < last:
            digest, used = node(digest, siblings[used]), used + 1
        i, last = i >> 1, last >> 1
    return digest if used == len(siblings) else None


def page_frame(kind, n, budget, i):
    d, entries, pages = page_layout(kind, n, budget)
    count = min(entries, n - i * entries)
    return 41 + 32 * proof_length(i, pages) + WIDTH[kind] * count


def proof_total(pages):
    """Sum of proof_length over all pages: one step per bit of the page count, and nothing is remembered."""
    total = 0
    while pages > 1:
        k = split(pages)  # a perfect left subtree of k pages needs k*log2(k) siblings inside itself
        total += pages + k * (k.bit_length() - 1)
        pages -= k
    return total


def list_wire(kind, n, budget):
    """(form, d, E, P, exact response bytes) for one complete list, including its manifest message."""
    if inline(kind, n, budget):
        return "inline", 0, n, 1, (112 + 4 * n if kind == CRC else 64 + 32 * n)
    if (layout := page_layout(kind, n, budget)) is None:
        return "none", 0, 0, 0, 0
    d, entries, pages = layout
    total = WIDTH[kind] * n + 41 * pages + 32 * proof_total(pages)
    return "paged", d, entries, pages, total + (144 if kind == CRC else 96)


def tree_bytes(kind, n, budget):
    """All tree digests of a paged list, enough to serve any proof."""
    return 0 if inline(kind, n, budget) else 32 * (2 * page_layout(kind, n, budget)[2] - 1)


def page_store(n, budget):
    """Octets the receiver keeps for CRC-32C pages until the download ends: a page index, the leaf digest and the
    entries of each page. An inline list is part of the stored MANIFEST."""
    return 0 if inline(CRC, n, budget) else 4 * n + 40 * page_layout(CRC, n, budget)[2]


def recovery_memory(n, budget):
    """(h, octets): what a sender needs to serve recovery pages without storing the list. It keeps the tree above
    blocks of 2^h pages, and the digests and entries of one block. The h that needs least is used."""
    if inline(SHA, n, budget):
        return 0, 32 * n
    _, entries, pages = page_layout(SHA, n, budget)
    return min(((h, 64 * ceil_div(pages, 1 << h) + min(pages, 1 << h) * (64 + 32 * entries))
                for h in range(pages.bit_length() + 1)), key=lambda x: x[1])


def plan(length, chunk, budget, role, payload_in_memory=False, interval=1, native=0):
    """Conservative reservation for one transfer (STORAGE_AND_RESOURCES.md section 3). None: no valid layout.
    native: what the library measured for its own objects and adapter buffers; the format cannot tell.
    recovery: memory a sender needs only if recovery happens. Nothing is reserved on disk for it."""
    if not feasible(length, chunk, budget):
        return None
    n = chunk_count(length, chunk)
    count = {k: 0 if inline(k, n, budget) else page_layout(k, n, budget)[2] for k in (CRC, SHA)}
    offer = 112 + 4 * n if inline(CRC, n, budget) else 144
    if role == "sender":
        bits = n + count[CRC] + count[SHA]
        return {"payload": 0, "pending_bits": bits, "recovery": budget + recovery_memory(n, budget)[1],
                "memory": 3 * budget + ceil_div(bits, 8) + native,  # input, output, the page DATA is checked against
                "metadata": offer + 4 * n + tree_bytes(CRC, n, budget)}
    recovery = 64 + 32 * n if inline(SHA, n, budget) else 96
    bitmap = ceil_div(n, 8)
    unsaved = min(n, ceil_div(interval, chunk))
    # Memory: input, output, one page or recovery frame, one bit per chunk, and the indexes of the unsaved chunks.
    memory = 3 * budget + bitmap + 8 * unsaved + native
    # Metadata: MANIFEST, RECOVERY_MANIFEST, pages, the saved bitmap with additions up to its own size, and its successor.
    return {"payload": length, "memory": memory + (length if payload_in_memory else 0),
            "metadata": offer + recovery + 3 * max(4096, bitmap) + page_store(n, budget)}


def checks():
    rng = random.Random(20261229)
    for pages in list(range(1, 70)) + [127, 128, 129, 255, 257]:
        leaves = [leaf(CRC, bytes([i & 255, i >> 8])) for i in range(pages)]
        top = root(leaves)
        for i in range(pages):
            siblings = proof(i, leaves)
            assert len(siblings) == proof_length(i, pages) <= (pages - 1).bit_length()
            assert fold(i, pages, leaves[i], siblings) == top
            other = rng.randrange(pages)
            if other != i:  # a genuine page presented at a different index must fail
                if len(siblings) == proof_length(other, pages):
                    assert fold(other, pages, leaves[i], siblings) != top
            if siblings:
                bad = list(siblings)
                bad[rng.randrange(len(bad))] = bytes(32)
                assert fold(i, pages, leaves[i], bad) != top
    assert leaf(CRC, bytes(64)) != leaf(SHA, bytes(64)) != node(bytes(32), bytes(32))
    # Two full pages with equal entries have equal leaves and proofs. Accepting either position is correct (L1).
    assert page_layout(CRC, 474, 1024) == (1, 237, 2)
    twin = [leaf(CRC, bytes(948))] * 2
    assert proof(0, twin) == proof(1, twin) and fold(0, 2, *(twin[0], proof(1, twin))) == root(twin)
    for pages in range(1, 1200):
        assert proof_total(pages) == sum(proof_length(i, pages) for i in range(pages))
    assert proof_total(2**61 - 1) > 2**63  # still immediate at the largest count, and needs a checked "too large"
    trials = 0
    for _ in range(200000):
        budget = rng.choice((rng.randrange(112, 400), rng.randrange(112, 5000), rng.randrange(112, 2**32)))
        n = rng.randrange(0, 1 << rng.randrange(1, 62))
        for kind in (CRC, SHA):
            if kind == CRC and budget < 144:
                continue  # a paged MANIFEST is 144 bytes
            if n and (got := page_layout(kind, n, budget)):
                d, entries, pages = got
                assert (pages - 1) * entries < n <= pages * entries and pages <= 1 << d
                assert 41 + 32 * d + WIDTH[kind] * entries <= budget
                for i in {0, pages - 1, rng.randrange(pages)}:
                    assert page_frame(kind, n, budget, i) <= budget
                assert n <= max_count(kind, budget)
                trials += 1
    for budget in (*BUDGETS, 144, 145, 300, 2048):  # exact selection and capacity boundaries
        for kind in (CRC, SHA):
            edge = (budget - 112) // 4 if kind == CRC else (budget - 64) // 32
            assert inline(kind, edge, budget) and not inline(kind, edge + 1, budget)
            top = max_count(kind, budget)
            if top < 2**61 and not inline(kind, top, budget):
                assert page_layout(kind, top, budget) and not page_layout(kind, top + 1, budget)
    # First budgets that can carry each paged form, and combinations that must be rejected (M1).
    paged_crc = [(b, n) for b in range(112, 234) for n in range((b - 112) // 4 + 1, 80) if feasible(n, 1, b)]
    assert paged_crc[0] == (233, 31) and {b for b, _ in paged_crc} == {233}
    assert page_layout(CRC, 31, 233) == (0, 48, 1) and page_layout(SHA, 31, 233) == (4, 2, 16)
    paged_sha = [(b, n) for b in range(112, 121) for n in range(2, 40) if feasible(n, 1, b) and not inline(SHA, n, b)]
    assert paged_sha[0] == (120, 2) and page_layout(SHA, 2, 120) == (0, 2, 1)
    assert not feasible(9, 1, 144) and not feasible(17, 1, 232) and feasible(16, 1, 232)
    for b in range(144, 3000):  # a paged CRC-32C list always comes with a paged recovery list
        assert (b - 112) // 4 >= (b - 64) // 32
    assert page_frame(SHA, 2, 120, 0) == 105 and page_frame(CRC, 57, 265, 1) == 109
    exact = {1024: (1431183477, 21627567837), 4096: (121273721, 997852544), 65536: (6584129, 52749014),
             183929: (2337909, 18711734), 1048576: (409728, 3277444)}  # Codex's independent totals, 100 GiB
    for b, totals in exact.items():
        n = chunk_count(100 * 2**30, b - 40)
        assert (list_wire(CRC, n, b)[4], list_wire(SHA, n, b)[4]) == totals
    # A larger chunk is not always cheaper to keep: it can switch the offer from a root to a full list (M3).
    size = 1071252576
    assert [112 + 4 * n if inline(CRC, n, 65536) else 144 for n in (chunk_count(size, c) for c in (65496, 65495))] \
        == [65536, 144]
    assert 32 * L_MAX > 2**64 and L_MAX + 40 * L_MAX > 2**64  # estimates need a checked "too large" answer
    assert feasible(100 * 2**30, 984, 1024) and feasible(0, 1, 112) and not feasible(L_MAX, 1, 143)
    assert feasible(L_MAX, 2008, 2048) and feasible(L_MAX, 65496, 65536)
    # Pages are kept until the download ends. Keeping the proofs as well would store what was sent.
    n = chunk_count(100 * 2**30, 984)
    assert page_store(n, 1024) == 4 * 109120105 + 40 * 1417145 < exact[1024][0] / 2
    # No geometry needs much memory for recovery: the sender chooses how much of the tree it keeps.
    for size, b in itertools.product((2**20, 2**30, 100 * 2**30, 10 * 2**40), BUDGETS[2:]):
        n = chunk_count(size, b - 40)
        if feasible(size, b - 40, b):
            h, octets = recovery_memory(n, b)
            assert octets < 3 * b + 8 * 2**20, (size, b, octets)
    print(f"check_layout: ok ({trials} paged layouts, proofs for 1..69 pages plus power-of-two edges)")


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB", "PB", "EB"):
        if n < 1000 or unit == "EB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.3g} {unit}"
        n /= 1000


def rolling_requests(n, budget):
    """Fewest chunk requests when the receiver holds one CRC-32C page at a time (ignores 8-chunk alignment)."""
    if inline(CRC, n, budget) or (layout := page_layout(CRC, n, budget)) is None:
        return ceil_div(n, 8 * (budget - 41))
    _, entries, pages = layout
    last = n - (pages - 1) * entries
    return (pages - 1) * ceil_div(entries, 8 * (budget - 41)) + ceil_div(last, 8 * (budget - 41))


def tables():
    print("| B | Largest C | Draft 2 cap (C = B−36) | Draft 3 cap | What binds |\n|---:|---:|---:|---:|---|")
    for b in BUDGETS:
        old = max(0, min((b - 112) // 4, (b - 64) // 32)) * (b - 36)
        n = min(max_count(CRC, b), max_count(SHA, b))
        cap = min(n * (b - 40), L_MAX)
        print(f"| {b:,} | {b-40:,} | {human(old)} | {human(cap)} | "
              f"{'2^61−1 length bound' if cap == L_MAX else 'recovery page proof depth'} |")
    print("\n| Object | B | N | CRC-32C list (form, pages, wire) | SHA-256 list (form, pages, wire) | "
          "DATA framing | Chunk requests, dense / one page at a time | V bitmap |\n|---|---:|---:|---|---|---:|---:|---:|")
    for name, size in (("1 MiB", 2**20), ("1 GiB", 2**30), ("100 GiB", 100 * 2**30), ("10 TiB", 10 * 2**40)):
        for b in BUDGETS[2:]:
            c, n = b - 40, chunk_count(size, b - 40)
            cells = []
            for kind in (CRC, SHA):
                form, d, e, p, wire = list_wire(kind, n, b)
                cells.append("does not fit" if form == "none" else f"inline, {human(wire)}" if form == "inline"
                             else f"{p:,} × {e:,} (d={d}), {human(wire)} = {100*wire/size:.2g} %")
            print(f"| {name} | {b:,} | {n:,} | {cells[0]} | {cells[1]} | {100*40/c:.2g} % | "
                  f"{ceil_div(n, 8*(b-41)):,} / {rolling_requests(n, b):,} | {human(ceil_div(n, 8))} |")


def needs():
    print("| Object, B | Receiver memory | Receiver metadata | of which pages | Sender memory | Sender metadata | "
          "Sender memory in recovery | Source read again for one page |\n|---|---:|---:|---:|---:|---:|---:|---:|")
    for name, size in (("1 GiB", 2**30), ("100 GiB", 100 * 2**30)):
        for b in BUDGETS[2:]:
            c, n = b - 40, chunk_count(size, b - 40)
            r, s = plan(size, c, b, "receiver"), plan(size, c, b, "sender")
            h, _ = recovery_memory(n, b)
            again = "none, inline" if inline(SHA, n, b) else human(min(size, (page_layout(SHA, n, b)[1] << h) * c))
            print(f"| {name}, {b:,} | {human(r['memory'])} | {human(r['metadata'])} | {human(page_store(n, b))} | "
                  f"{human(s['memory'])} | {human(s['metadata'])} | {human(s['recovery'])} | {again} |")


if __name__ == "__main__":
    needs() if "--needs" in sys.argv else tables() if "--tables" in sys.argv else checks()
