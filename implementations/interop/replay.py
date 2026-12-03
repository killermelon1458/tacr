"""Replay a recorded M6 control stream against fresh native endpoint stores."""

import argparse
import json
from pathlib import Path
import shlex
import tempfile

from harness import Case, DriverDied


def replay(trace, out, overrides):
    origin = trace.parent
    rows = [json.loads(line) for line in trace.open(encoding="utf-8")]
    starts = {}
    for row in rows:
        if row["event"] == "start":
            starts.setdefault(row["endpoint"], row["args"][:-3])
    commands = [shlex.split(override) if override else starts[side]
                for side, override in zip(("python", "peer"), overrides)]
    case = Case(out, "replay", *commands, keep=True)
    endpoints = {endpoint.name: endpoint for endpoint in case.endpoints}
    pending = {}
    try:
        for row in rows:
            event = row["event"]
            endpoint = endpoints.get(row.get("endpoint"))
            if event == "start":
                endpoint.start(int(row["args"][-1]))
            elif event == "request":
                try:
                    kind, fields = endpoint.request(*row["control"].split("\t"))
                    pending[endpoint.name] = "\t".join((kind, *fields))
                except DriverDied as error:
                    pending[endpoint.name] = error
            elif event == "response":
                actual = pending.pop(endpoint.name)
                assert actual == row["control"], (row["n"], row["control"], actual)
            elif event == "eof":
                actual = pending.pop(endpoint.name)
                assert isinstance(actual, DriverDied), (row["n"], actual)
                assert endpoint.process.returncode == row["status"], row
            elif event == "kill":
                endpoint.stop(abrupt=True)
            elif event == "exit":
                if endpoint.process is not None:
                    assert endpoint.process.wait(timeout=20) == row["code"], row
                    endpoint.stop(abrupt=row["code"] != 0)
            elif event == "source":
                endpoint.put(row["name"], (origin / "inputs" / row["sha256"]).read_bytes())
            elif event == "remove_source":
                endpoint.remove_source(row["name"])
    finally:
        import sys

        case.__exit__(*sys.exc_info())
    assert not pending
    return case.directory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--out", type=Path, default=Path(tempfile.gettempdir()))
    parser.add_argument("--python-command")
    parser.add_argument("--kotlin-command")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    print(replay(args.trace, args.out, (args.python_command, args.kotlin_command)))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run replay with Python assertions enabled")
    main()
