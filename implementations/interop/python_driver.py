"""M6 test-only stdio adapter around the public Python API and SQLite storage."""

import argparse
from base64 import b64decode, b64encode
from dataclasses import replace
import os
from pathlib import Path
import signal
import sys

from tacr import Engine, FileSource, Limits, Phase, TransferError
from tacr.sqlite_store import SQLiteStore
from tacr.wire import indexes

_ARITY = {
    "SEND": 5, "IN": 2, "ACCEPT": 2, "REJECT": 1, "STEP": 0, "PULL": 1,
    "LIMITS": 2, "CLOSE": 0, "STATUS": 2, "MISSING": 2, "RETRY": 3,
    "OUTPUT": 3, "PURGE": 2, "DAMAGE": 4, "PASSES": 2, "PENDING": 2,
    "SOLICIT": 2, "RESUME": 2, "CANCEL": 2, "EXPIRE": 2,
}


class FaultStore(SQLiteStore):
    """Inject only the explicitly requested durable cut or storage fault."""

    armed = None
    armed_skip = 0

    def save(self, key, record):
        if ((self.armed == "CHUNK_DURABLE"
             and record.phase in {Phase.RECEIVING, Phase.REPAIR, Phase.VERIFY_NORMAL, Phase.VERIFY_REPAIR})
            or (self.armed == "SCAN_CHECKPOINT"
                and record.phase in {Phase.REPAIR, Phase.VERIFY_REPAIR})):
            if self.armed_skip == 0:
                self.kill()
            self.armed_skip -= 1
        super().save(key, record)

    @staticmethod
    def kill():
        os.kill(os.getpid(), signal.SIGKILL)

    def damage(self, key, offset, raw):
        record = self.load()[key]
        destination = self.destination(record)
        with self._transaction():
            rowid, _ = destination._row()
            with destination._blob(rowid, readonly=False) as blob:
                blob.seek(offset)
                blob.write(raw)


class Driver:
    def __init__(self, root, store, cap):
        self.root = root
        self.store = store
        self.limits = replace(Limits(), frame=cap)
        self.engine = Engine(store, self.limits, id_factory=lambda _: self.send_id)
        self.offers = {}
        self.handle_count = 0
        self.send_id = None
        (root / "source").mkdir(exist_ok=True)
        (root / "export").mkdir(exist_ok=True)

    @staticmethod
    def key(context, identifier):
        raw = bytes.fromhex(identifier)
        if len(identifier) != 32 or len(raw) != 16:
            raise ValueError("invalid transfer ID")
        return context, raw

    def operation(self, operation, args):
        if operation != "ARM" and _ARITY.get(operation) != len(args):
            raise ValueError("unknown operation or invalid field count")
        if operation == "SEND":
            context, identifier, source, size, budget = args
            _, self.send_id = self.key(context, identifier)
            return (self.engine.create_send(context, FileSource(self.root / "source" / source),
                                            int(size), int(budget)).hex(),)
        if operation == "IN":
            context, data = args
            result = self.engine.receive(context, b64decode(data, validate=True))
            handle = "-"
            if result.offer is not None:
                self.handle_count += 1
                handle = str(self.handle_count)
                self.offers[handle] = result.offer
            return handle, result.reason or "-"
        if operation in {"ACCEPT", "REJECT"}:
            offer = self.offers.get(args[0])
            if offer is None:
                raise TransferError("STALE_OFFER")
            if operation == "ACCEPT":
                self.engine.accept(offer)
            else:
                self.engine.reject(offer)
            return ()
        if operation == "STEP":
            return (int(self.engine.step() is not None),)
        if operation == "PULL":
            outgoing = self.engine.pull()
            if outgoing is None:
                return ("-",)
            context, frame = outgoing
            return context, b64encode(frame).decode("ascii")
        if operation == "LIMITS":
            frame, max_object = map(int, args)
            self.limits = replace(self.limits, frame=frame, object=max_object)
            self.engine.set_limits(self.limits)
            return ()
        if operation == "ARM":
            cut, *rest = args
            if cut not in {"CHUNK_DURABLE", "SCAN_CHECKPOINT"}:
                raise ValueError("unknown cut")
            if len(rest) > 1 or (rest and int(rest[0]) < 0):
                raise ValueError("invalid cut skip")
            self.store.armed_skip = int(rest[0]) if rest else 0
            self.store.armed = cut
            return ()
        if operation == "CLOSE":
            return ()
        key = self.key(*args[:2])
        if operation == "STATUS":
            status = self.engine.status(*key)
            if status is None:
                return ("-",)
            pause = {"checkpoint": "IO", "io": "IO", "restore": "RESTORE",
                     "resources": "RESOURCES", None: "-"}[status.paused]
            return (status.phase, pause, "-" if status.validated is None else status.validated,
                    status.chunks, status.budget, status.progress, int(status.verified),
                    int(status.confirmed), status.reason or "-", int(status.release_eligible))
        if operation == "MISSING":
            return (",".join(map(str, self.engine.missing(*key))) or "-",)
        if operation == "RETRY":
            selected = args[2]
            selection = None if selected == "*" else (
                [] if selected == "-" else list(map(int, selected.split(","))))
            self.engine.retry(*key, selection)
            return ()
        if operation == "OUTPUT":
            output = self.engine.verified_output(*key)
            if output is None:
                return ("-",)
            with (self.root / "export" / args[2]).open("wb") as destination:
                for offset in range(0, output.length, 65536):
                    destination.write(output.read(offset, min(output.length - offset, 65536)))
            return (output.length,)
        if operation == "PURGE":
            self.engine.purge(*key, release_output=True)
            return ()
        if operation == "DAMAGE":
            self.store.damage(key, int(args[2]), b64decode(args[3], validate=True))
            return ()
        if operation == "PASSES":
            status = self.engine.status(*key)
            if status is None or not status.sender:
                raise TransferError("WRONG_STATE")
            return (status.completed_recovery_passes,)
        if operation == "PENDING":
            runtime = self.engine._states[key]
            if not runtime.record.sender or runtime.record.phase is not Phase.OFFERED:
                raise TransferError("WRONG_STATE")
            return (",".join(map(str, indexes(runtime.pending))) or "-",)
        action = {"SOLICIT": self.engine.request_manifest, "RESUME": self.engine.resume,
                  "CANCEL": self.engine.cancel, "EXPIRE": self.engine.expire}.get(operation)
        if action is None:
            raise ValueError("unknown operation " + operation)
        action(*key)
        return ()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--frame", type=int, default=65536)
    args = parser.parse_args()
    args.root.mkdir(parents=True, exist_ok=True)
    with FaultStore(args.root / "state.db") as store:
        driver = Driver(args.root, store, args.frame)
        print("READY\t1", flush=True)
        for line in sys.stdin:
            operation, *arguments = line.rstrip("\r\n").split("\t")
            try:
                response = ("OK", *driver.operation(operation, arguments))
            except (TransferError, KeyError) as error:
                response = ("ERR", str(error) if isinstance(error, TransferError) else "NOT_FOUND")
            except (IndexError, ValueError):
                response = ("ERR", "INVALID_ARGUMENT")
            except OSError as error:
                print(f"{operation}: {error}", file=sys.stderr, flush=True)
                response = ("ERR", "IO")
            print("\t".join(map(str, response)), flush=True)
            if operation == "CLOSE":
                break


if __name__ == "__main__":
    main()
