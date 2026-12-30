#!/usr/bin/env python3
"""Can the Draft 3 design checks fail? Break one rule at a time in a scratch copy and see which check notices.

Several copies run at a time, leaving some processors free. A mutant that hangs counts as noticed: the models have step limits and a fault-free end.
Every mutant must be noticed; one that survives is an error.
Usage: check_mutations.py [part of a name ...]
"""
import concurrent.futures
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

TOOLS = pathlib.Path(__file__).resolve().parent
REPO = TOOLS.parents[3]
LIFE, CRASH, RULES, LAYOUT = "check_lifecycle.py", "check_crash.py", "check_rules.py", "check_layout.py"
SUITES = {
    LIFE: [[RULES, "pages", "recovery_list", "starvation", "confirmation"], [LIFE, "1200", "1"], [RULES, "collision"]],
    CRASH: [[CRASH, "geometry", "repeated"]],  # check_crash.py breaks its own transition rules in "broken"
    RULES: [[RULES, "pages", "source", "confirmation", "budgets", "known_keys"]],
    LAYOUT: [[LAYOUT]],
}
MUTANTS = [
    # --- crash rule and saved progress
    ("neighbours of a gap kept", LIFE, "saved - doubt)", "saved)"),
    ("damage reaches one chunk less", LIFE, "range(i - self.reach, i + self.reach + 1)", "range(i - self.reach + 1, i + self.reach)"),
    ("unknown reach taken as none", LIFE, "doubt = saved if gone else frozenset()", "doubt = frozenset()"),
    ("write before the smaller set is saved", LIFE, "            if not self.save(self.saved):\n                return False\n", ""),
    ("unclear save ignored", LIFE, "            self.log_disk, self.log_seen = outcome\n            self.close()\n            return False",
     "            self.log_disk, self.log_seen = outcome\n            return True"),
    ("failed payload flush ignored", LIFE, "            self.hurt(hurt, visible=False)\n            self.close()\n            return False",
     "            self.hurt(hurt, visible=False)"),
    ("record saved without the payload flush", LIFE, "        self.bytes.flush()\n        self.at(\"after-flush\")", "        self.at(\"after-flush\")"),
    ("unsaved chunks kept over a restart", LIFE, "frozenset(saved - doubt), set(), True", "frozenset(saved - doubt), self.waiting, True"),
    ("unsaved chunks shown as saved", LIFE, "(len(self.saved), len(self.waiting))", "(len(self.saved | self.waiting), 0)"),
    ("unsaved chunks requested again", LIFE, "return self.every - self.saved - self.waiting", "return self.every - self.saved"),
    ("verification with unsaved chunks", LIFE, "            if self.checkpoint():\n                self.phase = \"VERIFY_NORMAL\"", "            self.phase = \"VERIFY_NORMAL\""),
    ("progress shown while closed", LIFE, "return None if self.closed else (len", "return (len"),
    ("reach compared with one octet less", CRASH, "start - b + 1 <= reach if j < i", "start - b + 1 < reach if j < i"),
    ("neighbour after the gap forgotten", CRASH, "else a - end + 1 <= reach", "else False"),
    ("only the nearest neighbour", CRASH, "far = -(-reach // chunk)  #", "far = min(1, reach)  #"),
    # --- receiver
    ("accepted chunk may be overwritten", LIFE, "if i not in self.missing() or not self.entry(i)", "if not self.entry(i)"),
    ("late DATA judged by the selection", LIFE, "if i not in self.missing() or not self.entry(i)",
     "if i not in self.missing() or self.selected is not None and i not in self.selected or not self.entry(i)"),
    ("DATA accepted without its entry", LIFE, "if i not in self.missing() or not self.entry(i) or", "if i not in self.missing() or"),
    ("selection ignored in requests", LIFE, "or self.selected is None or i in self.selected]", "or True]"),
    ("damaged stored page used", LIFE, "        if self.cache.get(p) is False:\n            del self.cache[p]", "        if False:\n            del self.cache[p]"),
    ("repair DATA judged by CRC", LIFE, "not self.passes(self.kind(), i, value):", 'not self.passes("crc", i, value):'),
    ("recovery page compared by CRC", LIFE, 'and not self.passes("sha", i, self.bytes.cache[i])', 'and not self.passes("crc", i, self.bytes.cache[i])'),
    ("recovery page skipped", LIFE, "self.page, self.have, self.checked = self.page + 1,", "self.page, self.have, self.checked = self.page + 2,"),
    ("any recovery page taken", LIFE, 'kind == "sha" and p == self.page and not self.have', 'kind == "sha" and not self.have'),
    ("recovery goes on where it was after a restart", LIFE, "        self.page, self.have, self.checked = 0, False, False\n        if self.phase == \"VERIFY_NORMAL\"",
     "        if self.phase == \"VERIFY_NORMAL\""),
    ("repaired object not verified after a restart", LIFE, '            self.phase = "REPAIR"\n        self.closed', '            self.phase = "VERIFIED"\n        self.closed'),
    ("recovery list lost in a restart", LIFE, "        self.closed = False\n        self.restores += 1", "        self.closed, self.rlist = False, None\n        self.restores += 1"),
    ("second recovery list ignored", LIFE, "and ident != self.rlist:", "and False:"),
    ("unusable recovery list accepted", LIFE, "            if not usable:\n                return\n", ""),
    ("whole-object mismatch accepted", LIFE, '            elif self.phase == "VERIFY_NORMAL":\n                self.commit(phase="WAIT_RECOVERY")',
     '            elif self.phase == "VERIFY_NORMAL":\n                self.commit(phase="VERIFIED")'),
    ("hold setting ignored", LIFE, 'phase="HELD" if self.hold else "VERIFIED"', 'phase="VERIFIED"'),
    ("late confirmation changes the outcome", LIFE, 'if self.phase == "HELD" and not self.closed:', "if not self.closed:"),
    # --- sender
    ("source not checked by the pass", LIFE, "if self.source == list(range(self.n)):", "if True:"),
    ("recalculated page not compared", LIFE, "if any(self.source[k] != k for k in", "if any(False for k in"),
    ("every request starts a pass", LIFE, 'if self.job == "none" and not self.used:', 'if self.job != "running":'),
    ("paused pass restarted by the wire", LIFE, 'if self.job == "none" and not self.used:', 'if self.job in ("none", "paused"):'),
    ("no rotation within a class", LIFE, "i = bits.find(1, self.cursor[c])", "i = bits.find(1)"),
    ("no rotation between classes", LIFE, "self.cursor[c], self.turn = i + 1, (self.turn + step + 1) % len(CLASSES)", "self.cursor[c] = i + 1"),
    ("completion keeps pending output", LIFE, "            self.restart()  # discards pending", "            pass  # discards pending"),
    # --- page store, recalculated pages, confirmation, budgets
    ("stored page not compared with its digest", RULES, " and slot[8:40] == leaf(1, entries) else None", " else None"),
    ("stored page not compared with its index", RULES, 'if slot[:8] == p.to_bytes(8, "big") and slot[8:40]', "if slot[8:40]"),
    ("block not compared with the kept tree", RULES, "if root(leaves) != self.kept[k]:", "if False:"),
    ("whole source not compared after a restart", RULES, "if whole.digest() != digest:", "if False:"),
    ("block read again for every page", RULES, "if self.hand[0] != k:", "if True:"),
    ("COMPLETE before the confirmation", RULES, 'if engine == "VERIFIED":\n                go(complete=True)', 'if engine in ("HELD", "VERIFIED"):\n                go(complete=True)'),
    ("confirmed before the file is durable", RULES, 'elif durable == "final" and not recorded:', "elif not recorded:"),
    ("offers accepted before everything is counted", RULES, "        if not self.ready:\n", "        if False:\n"),
    ("unreadable record not charged", RULES, 'record["state"] in ("active", None)', 'record["state"] == "active"'),
    ("unreadable record forgotten when disposed of", RULES, '        self.store["records"][key] = {"state": "terminal", "payload": 0, "metadata": 1}\n', '        del self.store["records"][key]\n'),
    ("active or unreadable record purged", RULES, 'if self.store["records"][key]["state"] != "terminal":', "if False:"),
    # --- arithmetic
    ("proof total off by a subtree", LAYOUT, "k * (k.bit_length() - 1)", "k * k.bit_length()"),
    ("page store without its index", LAYOUT, "4 * n + 40 * page_layout(CRC", "4 * n + 0 * page_layout(CRC"),
]


def attempt(mutant):
    name, file, old, new = mutant
    with tempfile.TemporaryDirectory() as scratch:
        tools = pathlib.Path(scratch) / TOOLS.relative_to(REPO)
        shutil.copytree(TOOLS, tools, ignore=shutil.ignore_patterns("__pycache__"))
        fixture = pathlib.Path("spec/v1/test-vectors/integrity.json")
        (pathlib.Path(scratch) / fixture).parent.mkdir(parents=True)
        shutil.copy(REPO / fixture, pathlib.Path(scratch) / fixture)
        text = (tools / file).read_text()
        if text.count(old) != 1:
            return name, f"BROKEN MUTANT: its text occurs {text.count(old)} times"
        text = text.replace(old, new)
        try:
            compile(text, file, "exec")
        except SyntaxError as error:
            return name, f"BROKEN MUTANT: {error}"
        (tools / file).write_text(text)
        for command in SUITES[file]:
            try:
                done = subprocess.run([sys.executable, "-B", *command], cwd=tools, capture_output=True, text=True, timeout=40)
            except subprocess.TimeoutExpired:
                return name, f"noticed: {' '.join(command)} hangs"
            if done.returncode:
                lines = [x for x in (done.stdout + done.stderr).strip().splitlines() if x.strip()]
                passed = done.stdout.count(": ok")
                where = command[1:][passed] if command[0] == RULES else ""
                return name, f"noticed by {command[0]} {where}: {lines[-1].strip()[:90]}"
    return name, "SURVIVED"


def main():
    chosen = [m for m in MUTANTS if not sys.argv[1:] or any(a in m[0] for a in sys.argv[1:])]
    wrong, survived = 0, []
    with concurrent.futures.ThreadPoolExecutor(max(2, (os.cpu_count() or 2) - 4)) as pool:
        for name, result in pool.map(attempt, chosen):
            if result == "SURVIVED":
                survived.append(name)
            wrong += "BROKEN" in result or result == "SURVIVED"
            print(f"{name}: {result}")
    print(f"check_mutations: {'FAILED' if wrong else 'ok'}, {len(chosen)} rules broken, "
          f"{len(chosen) - len(survived)} noticed, {len(survived)} survived")
    raise SystemExit(bool(wrong))


if __name__ == "__main__":
    main()
