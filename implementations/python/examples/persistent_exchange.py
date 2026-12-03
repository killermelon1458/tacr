"""Persistent TACR integration example: two SQLite-backed engines, no network.

Run with the installed package (``pip install tacr-0.1.0a2-py3-none-any.whl``)
or from the repository root with ``PYTHONPATH=implementations/python``:

    python3 persistent_exchange.py [WORKDIR]

It shows the integration points an application owns: an unreliable transport
(here a lossy in-memory queue), explicit admission of an offer, application
retries, a receiver restart in the middle of the transfer, verified-output
handoff, completion acknowledgment, source release and terminal cleanup.
The optional ``seal``/``open_`` hooks mark where external encryption or
authentication would wrap each opaque TACR frame; TACR itself never needs it.
"""

import hashlib
import os
import sys
import tempfile
from pathlib import Path

from tacr import Engine, FileSource, Limits, Phase
from tacr.sqlite_store import SQLiteStore

CONTEXT = "peer-a/peer-b"   # stable routing context chosen by the application
CHUNK = 4060                # raw chunk bytes C
BUDGET = 4096               # maximum encoded TACR frame B (C + 36)


def seal(frame: bytes) -> bytes:
    """Application security layer goes here (e.g. AEAD); identity in this demo."""
    return frame


def open_(envelope: bytes) -> bytes:
    return envelope


class LossyLink:
    """One-direction queue that drops every ``drop_every``-th message."""

    def __init__(self, drop_every=0):
        self.queue, self.drop_every, self.sent = [], drop_every, 0

    def send(self, envelope):
        self.sent += 1
        if self.drop_every and self.sent % self.drop_every == 0:
            return  # lost in transit
        self.queue.append(envelope)

    def drain(self):
        items, self.queue = self.queue, []
        return items


def pump(engine, link):
    """Run bounded local work, then hand every outgoing frame to the transport."""
    while engine.step() is not None:
        pass
    while (item := engine.pull()) is not None:
        context, frame = item
        assert context == CONTEXT
        link.send(seal(frame))


def deliver(engine, link):
    """Feed every received message to the engine and return new offers."""
    offers = []
    for envelope in link.drain():
        result = engine.receive(CONTEXT, open_(envelope))
        if result.offer is not None:
            offers.append(result.offer)
    return offers


def main(workdir: Path):
    payload = os.urandom(200_000)
    source_path = workdir / "outbound.bin"
    source_path.write_bytes(payload)
    to_receiver, to_sender = LossyLink(drop_every=5), LossyLink(drop_every=7)

    sender_store = SQLiteStore(str(workdir / "sender.db"))
    receiver_store = SQLiteStore(str(workdir / "receiver.db"))
    sender = Engine(sender_store, Limits())
    receiver = Engine(receiver_store, Limits())

    transfer_id = sender.create_send(CONTEXT, FileSource(str(source_path)), CHUNK, BUDGET)
    restarted = False
    for tick in range(10_000):
        pump(sender, to_receiver)
        for offer in deliver(receiver, to_receiver):
            # Application admission policy: inspect the offer before accepting.
            manifest = offer.manifest
            assert manifest.transfer_id == transfer_id
            assert manifest.layout.length <= 1 << 20 and manifest.budget <= BUDGET
            receiver.accept(offer)
        pump(receiver, to_sender)
        deliver(sender, to_sender)

        rstat = receiver.status(CONTEXT, transfer_id)
        if not restarted and rstat is not None and (rstat.validated or 0) > 20:
            # Simulate a process restart: drop the engine, reopen the same database.
            receiver_store.close()
            receiver_store = SQLiteStore(str(workdir / "receiver.db"))
            receiver = Engine(receiver_store, Limits())
            restarted = True
            print("receiver restarted at", rstat.validated, "of", rstat.chunks, "chunks")

        sstat = sender.status(CONTEXT, transfer_id)
        if sstat.phase is Phase.SENT_COMPLETE and rstat is not None and rstat.confirmed:
            break
        # Application pacing: every few ticks, retry whatever is outstanding.
        if tick % 3 == 2:
            if rstat is None:
                sender.retry(CONTEXT, transfer_id)            # re-offer the manifest
            else:
                receiver.retry(CONTEXT, transfer_id)          # request missing chunks
    else:
        raise SystemExit("transfer did not finish")

    rstat = receiver.status(CONTEXT, transfer_id)
    sstat = sender.status(CONTEXT, transfer_id)
    assert rstat.verified and rstat.confirmed and sstat.release_eligible

    # Verified completion: copy out, make the hand-off idempotent, then release.
    output = receiver.verified_output(CONTEXT, transfer_id)
    received = output.read(0, output.length)
    assert hashlib.sha256(received).digest() == hashlib.sha256(payload).digest()
    receiver.release_output(CONTEXT, transfer_id)

    # The sender may now delete or reuse its source; the terminal records are kept
    # for duplicate recognition until the application purges them.
    source_path.unlink()
    sender.purge(CONTEXT, transfer_id)
    receiver.purge(CONTEXT, transfer_id)
    sender_store.close()
    receiver_store.close()
    print(f"transferred {len(received)} bytes in {tick + 1} ticks; "
          f"restart={restarted}; messages sent {to_receiver.sent} / {to_sender.sent}, "
          f"every 5th / 7th dropped")
    print("OK sha256", hashlib.sha256(received).hexdigest())


if __name__ == "__main__":
    if len(sys.argv) > 1:
        path = Path(sys.argv[1])
        path.mkdir(parents=True, exist_ok=True)
        main(path)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            main(Path(tmp))
