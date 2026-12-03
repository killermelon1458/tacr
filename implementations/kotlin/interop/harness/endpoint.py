"""Client for one M6 driver process (DRIVER.md v1, tab protocol).

Frames are opaque bytes: this module never decodes or re-encodes them.
Used for Claude's independent cross-checks of the M6 harness.
"""
import base64
import os
import signal
import subprocess


class DriverError(Exception):
    def __init__(self, op, reason):
        super().__init__(f"{op}: {reason}")
        self.reason = reason


STATUS_FIELDS = ("phase", "paused", "validated", "chunks", "budget", "progress",
                 "verified", "confirmed", "reason", "release_eligible")


class Endpoint:
    def __init__(self, name, argv, root, frame=None, max_object=None):
        self.name, self.argv, self.root = name, argv, root
        self.frame, self.max_object = frame, max_object
        self.proc = None
        self.incarnation = 0

    def start(self):
        os.makedirs(self.root, exist_ok=True)
        self.incarnation += 1
        args = list(self.argv) + [self.root]
        if self.frame:
            args += ["--frame", str(self.frame)]
        if self.max_object:
            args += ["--max-object", str(self.max_object)]
        err = open(os.path.join(self.root, f"stderr.{self.incarnation}"), "wb")
        self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err)
        line = self.proc.stdout.readline().decode().rstrip("\n")
        if line != "READY\t1":
            raise RuntimeError(f"{self.name}: bad handshake {line!r} rc={self.proc.poll()}")

    def raw(self, *fields):
        self.proc.stdin.write(("\t".join(map(str, fields)) + "\n").encode())
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise EOFError(f"{self.name}: driver exited rc={self.proc.wait()}")
        return line.decode().rstrip("\n").split("\t")

    def call(self, *fields):
        r = self.raw(*fields)
        if r[0] != "OK":
            raise DriverError(fields[0], r[1] if len(r) > 1 else "?")
        return r[1:]

    def write_only(self, *fields):
        self.proc.stdin.write(("\t".join(map(str, fields)) + "\n").encode())
        self.proc.stdin.flush()

    def kill(self):
        self.proc.send_signal(signal.SIGKILL)
        self.proc.wait()

    def close(self):
        self.call("CLOSE")
        self.proc.stdin.close()
        self.proc.wait(timeout=60)

    def alive(self):
        return self.proc.poll() is None

    # helpers
    def source(self, name, data):
        os.makedirs(os.path.join(self.root, "source"), exist_ok=True)
        with open(os.path.join(self.root, "source", name), "wb") as f:
            f.write(data)

    def send(self, ctx, tid, name, c, b):
        return self.call("SEND", ctx, tid, name, c, b)[0]

    def pull(self, ctx):
        r = self.call("PULL", ctx)
        return None if r == ["-"] else (r[0], base64.b64decode(r[1], validate=True))

    def inp(self, ctx, frame):
        h, diag = self.call("IN", ctx, base64.b64encode(frame).decode())
        return (None if h == "-" else h), (None if diag == "-" else diag)

    def status(self, ctx, tid):
        r = self.call("STATUS", ctx, tid)
        return None if r == ["-"] else dict(zip(STATUS_FIELDS, r))

    def drain(self, limit=1_000_000):
        n = 0
        while self.call("STEP")[0] == "1":
            n += 1
            if n > limit:
                raise RuntimeError("STEP never settles")
        return n

    def output(self, ctx, tid, fname):
        n = self.call("OUTPUT", ctx, tid, fname)[0]
        if n == "-":
            return None
        with open(os.path.join(self.root, "export", fname), "rb") as f:
            return f.read()
