"""Reproducer for K-01 / M6-P-01: the receiver's frame cap is lowered below B mid-transfer.

Usage: SCR=<scratch dir> python3 probe_k01.py [P|K]... (receiver implementation)
Paths default to the consolidated repository layout and can be overridden:
  TACR_KOTLIN_JAR     Kotlin driver jar (default implementations/kotlin/build/libs/tacr-interop-driver.jar)
  TACR_PYTHON_PATH    Python package dir (default implementations/python)
  TACR_PYTHON_DRIVER  Python driver (default implementations/interop/python_driver.py)
Observed 2026-12-03 (Python c317bd2, Kotlin dc986be):
  P: status stays RECEIVING with paused '-'; RETRY still emits REQUEST_DATA; DATA is then
     dropped as frame_size. The sender keeps serving frames the receiver always rejects.
  K: status shows paused RESOURCES; RETRY is refused (WRONG_STATE) and no request is
     emitted; once the cap is restored, RESUME continues the transfer.
Re-observed 2026-12-03 (Python 969d43d, Kotlin 32d9c04): both receivers pause for RESOURCES
  and emit no request after the cap drop; RESUME clears the pause (spec cbd975a, K-01).
"""
import sys, os, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
IMPL = os.path.normpath(os.path.join(HERE, "..", "..", ".."))  # <repo>/implementations
sys.path.insert(0, HERE)
from endpoint import Endpoint
K = ["java", "-jar", os.environ.get("TACR_KOTLIN_JAR", os.path.join(IMPL, "kotlin", "build", "libs", "tacr-interop-driver.jar"))]
P = ["env", "PYTHONPATH=" + os.environ.get("TACR_PYTHON_PATH", os.path.join(IMPL, "python")), "python3",
     os.environ.get("TACR_PYTHON_DRIVER", os.path.join(IMPL, "interop", "python_driver.py"))]
def run(rx_kind):
    tmp = tempfile.mkdtemp(dir=os.environ.get("SCR"))
    S = Endpoint("S", K if rx_kind == "P" else P, tmp + "/S"); R = Endpoint("R", P if rx_kind == "P" else K, tmp + "/R")
    S.start(); R.start()
    data = os.urandom(20 * 65500); S.source("a", data); tid = os.urandom(16).hex()
    S.send("c", tid, "a", 65500, 65536); S.drain()
    h, _ = R.inp("c", S.pull("c")[1]); R.call("ACCEPT", h, "d"); R.call("RETRY", "c", tid, "0,1,2")
    S.inp("c", R.pull("c")[1])
    for _ in range(3): R.inp("c", S.pull("c")[1])
    print(rx_kind, "before:", R.status("c", tid))
    R.call("LIMITS", 32768, 16 << 20)
    rr = R.raw("RETRY", "c", tid, "*"); print(rx_kind, "RETRY after LIMITS:", rr); req = R.pull("c")
    print(rx_kind, "after LIMITS 32768: request emitted:", req is not None)
    if req:
        S.inp("c", req[1]); f = S.pull("c")[1]; print(rx_kind, "DATA in:", R.inp("c", f))
    print(rx_kind, "status:", R.status("c", tid))
    R.call("LIMITS", 65536, 16 << 20)
    print(rx_kind, "RESUME:", R.raw("RESUME", "c", tid), R.status("c", tid)["paused"])
    S.kill(); R.kill()
for kind in (sys.argv[1:] or ["P", "K"]):
    run(kind)
