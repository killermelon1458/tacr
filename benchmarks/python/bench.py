#!/usr/bin/env python3
"""Entry point: python bench.py {inproc|peer|null|objgen} ...  (imports `tacr` from the active environment)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    cmd = sys.argv.pop(1) if len(sys.argv) > 1 else ""
    if cmd == "inproc":
        from tacrbench import inproc as m
    elif cmd in ("peer", "null"):
        if cmd == "null":
            sys.argv.insert(1, "--engine=null")
        from tacrbench import peer as m
    elif cmd == "objgen":
        from tacrbench import common
        print(common.ensure_object(sys.argv[1], int(sys.argv[2])))
        sys.exit(0)
    else:
        sys.exit("usage: bench.py {inproc|peer|null|objgen} ...")
    m.main()
