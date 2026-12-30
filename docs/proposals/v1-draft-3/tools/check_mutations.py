#!/usr/bin/env python3
"""Can the Draft 3 design checks fail? Break one rule at a time in a scratch copy and see which check notices.

Four copies run at a time. A mutant that hangs counts as noticed: the models have step limits and a fault-free end.
EQUIVALENT lists rules whose removal changes no outcome, with the reason; anything else that survives is an error.
Usage: check_mutations.py [part of a name ...]
"""
import concurrent.futures
import pathlib
import shutil
import subprocess
import sys
import tempfile

TOOLS = pathlib.Path(__file__).resolve().parent
REPO = TOOLS.parents[3]
LIFE, STORE, RULES, LAYOUT = "check_lifecycle.py", "check_storage.py", "check_rules.py", "check_layout.py"
SUITES = {
    LIFE: [[RULES, "b1", "h2", "r4", "h3"], [RULES, "r1", "kreq", "h1"], [LIFE, "600", "1"]],
    STORE: [[STORE]],
    LAYOUT: [[LAYOUT]],
}
MUTANTS = [
    # --- receiver
    ("validated chunk may be overwritten", LIFE, "if i in self.valid or not self.has(kind, i)", "if not self.has(kind, i)"),
    ("uncertain chunk rechecked by CRC in repair", LIFE, "if self.passes(self.kind(), i, value):", 'if self.passes("crc", i, value):'),
    ("page checked by CRC in repair", LIFE, 'not self.passes("sha", i, self.read(i))', 'not self.passes("crc", i, self.read(i))'),
    ("repair DATA judged by CRC", LIFE, "or not self.passes(kind, i, value):", 'or not self.passes("crc", i, value):'),
    ("cached bytes trusted in a recheck", LIFE, "            if not self.durable_reads:\n                self.write(i, value)",
     "            if False:\n                self.write(i, value)"),
    ("cached bytes trusted in a whole check", LIFE, "if not self.durable_reads:  # the bytes read", "if False:  # the bytes read"),
    ("failed payload flush ignored", LIFE, "        if not self.flush():\n            self.stop()  # nothing",
     "        if self.flush() is None:\n            self.stop()  # nothing"),
    ("failed whole check overruled by CRC", LIFE, "if self.whole(values := [self.read(i) for i in range(self.n)]):",
     'values = [self.read(i) for i in range(self.n)]\n            if all(self.passes("crc", i, v) for i, v in enumerate(values)):'),
    ("reopens an object that is already visible", LIFE, "            elif self.exposed:", "            elif False:"),
    ("damage evidence dies with the process", LIFE, "        self.held, self.asked = dict.fromkeys(self.held, False), {}\n",
     "        self.held, self.asked, self.damage = dict.fromkeys(self.held, False), {}, set()\n"),
    ("damage evidence dropped before the commit", LIFE, '        self.at("restore")\n',
     '        self.damage = set()\n        self.at("restore")\n'),
    ("missing evidence taken as no damage", LIFE, "if self.evidence else set(self.valid)", "if True else set(self.valid)"),
    ("uncertain chunks forgotten", LIFE, "uncertain=self.uncertain | doubt", "uncertain=self.uncertain"),
    ("uncertain chunks shown as validated", LIFE, "(len(self.valid), len(self.uncertain))", "(len(self.valid | self.uncertain), 0)"),
    ("uncertain chunks requested before the recheck", LIFE, "if self.wants(i) and i not in self.uncertain and", "if self.wants(i) and"),
    ("progress shown while restoring", LIFE, "return None if self.restoring else (len", "return (len"),
    ("unselected page may enter", LIFE, "or (kind, p) in self.held or not self.needed(kind, p):", "or (kind, p) in self.held:"),
    ("unrequested page is pinned", LIFE, "return not self.needed(*key) and (key[0] != self.kind() or self.held[key] or not self.open(key))",
     "return not any(i not in self.valid for i in self.span(*key))"),
    ("owed answer is given up on a seek", LIFE, "{min(left)} if left and not self.held[key] and not supersede else set()", "set()"),
    ("supersede ignored", LIFE, "and not supersede else set()", "else set()"),
    ("outstanding work unlimited", LIFE, "batch = (again + fresh[:size])[:self.limit]", "batch = again + fresh[:size]"),
    ("unchecked recovery pages not fetched", LIFE, 'return kind == self.kind() and ((kind == "sha" and p not in self.checked) or any',
     "return kind == self.kind() and (any"),
    ("verification with unchecked pages", LIFE, 'and self.checked >= set(self.all_pages("sha")):', ":"),
    ("second recovery list ignored", LIFE, "and ident != self.rlist:", "and False:"),
    ("unusable recovery list accepted", LIFE, "            if not usable:\n                return\n", ""),
    ("repair DATA before its page is checked", LIFE, 'return kind == "crc" or self.page_of("sha", i) in self.checked', "return True"),
    # --- sender
    ("stored recovery list not checked", LIFE, 'if self.job == "ready" and not self.intact:', "if False:"),
    ("every request starts a pass", LIFE, 'if self.job == "none" and not self.used:', 'if self.job != "running":'),
    ("paused pass restarted by the wire", LIFE, 'if self.job == "none" and not self.used:', 'if self.job in ("none", "paused"):'),
    ("no rotation within a class", LIFE, "i = bits.find(1, self.cursor[c])", "i = bits.find(1)"),
    ("no rotation between classes", LIFE, "self.cursor[c], self.turn = i + 1, (self.turn + step + 1) % len(CLASSES)",
     "self.cursor[c] = i + 1"),
    ("completion keeps pending output", LIFE, "            self.restart()  # discards pending", "            pass  # discards pending"),
    # --- publication
    ("failed name flush only repeated", STORE, "            if not published and not old:", "            if False:"),
    ("failed payload flush only repeated", STORE, "                    if not old:\n                        fs.write(inode, inode.cache)",
     "                    if False:\n                        fs.write(inode, inode.cache)"),
    ("failed flush of a copy only repeated", STORE, "                    except FlushError:\n                        fs.write(second, inode.cache)",
     "                    except FlushError:\n                        pass"),
    ("existing staging file deleted", STORE, '        except Exists:\n            rec["intent"] = None\n            continue',
     '        except Exists:\n            fs.unlink(name)\n            rec["intent"] = None\n            continue'),
    ("staging name not recorded first", STORE, '        rec["intent"] = name\n', '        rec["intent"] = None\n'),
    ("ambiguous staging file deleted", STORE, "    if private:\n        yield from remove(rec, fs, name)\n    else:",
     "    if name in fs.vis:\n        fs.unlink(name)\n    else:"),
    ("ambiguous staging file not reported", STORE, '        rec["report"].add(name)  # may be ours', "        pass  # may be ours"),
    ("cleanup without an ownership check", STORE, '            elif state == "ours":\n                rec["removing"]',
     '            elif name in fs.vis:\n                rec["removing"]'),
    ("removal not recorded first", STORE, '                rec["removing"] = True', '                rec["removing"] = False'),
    ("last copy deleted by cleanup", STORE, 'and state == "ours" and mine(rec["final"]) != "ours" \\\n                    and not old:', "and False:"),
    ("weak identity trusted without a rehash", STORE, 'return "ours" if inode.cache == "object" else "other"', 'return "ours"'),
    ("foreign final file replaced", STORE, '        elif final == "other":\n', '        elif final == "other":\n            fs.unlink(rec["final"])\n'),
    ("cancel ignores a visible output", STORE, 'if rec["cancel"] and final != "ours":', 'if rec["cancel"]:'),
    ("cancel during a repeat claims there is no output", STORE, 'note="output may exist" if rec["redo"] else None', "note=None"),
    ("cancel waits for unreadable storage", STORE, 'if cancel and rec["phase"] == "PUBLISHING":', "if False:"),
    # --- hand-over, records, budgets
    ("own copy judged before asking the application", STORE, "explore(True, True, by_rename)", "explore(True, False, by_rename)"),
    ("late confirmation changes the outcome", STORE, 'go(known=True, late="too late")', 'go(known=True, late="too late", phase="VERIFIED")'),
    ("COMPLETE before the application confirms", STORE, 'if phase == "VERIFIED":\n                go(wire=True)', 'if phase == "PUBLISHING":\n                go(wire=True)'),
    ("unclear append ignored", STORE, 'if unclear and rule != "ignore-unclear":', "if False:"),
    ("older checkpoint used as it is", STORE, 'if rule == "silent-fallback":', "if True:"),
    ("admission before the inventory", STORE, "if self.waiting and key not in self.held:", "if False:"),
    ("restored storage not charged", STORE, "            self.held[key] = dict(amounts)", "            self.held[key] = {}"),
    ("unreconciled reservation returned", STORE, "        if reconciled:\n", "        if True:\n"),
    ("reachable cleanup written off", STORE, "        if not storage_gone:\n            return False\n", ""),
    # --- arithmetic
    ("proof total off by a subtree", LAYOUT, "k * (k.bit_length() - 1)", "k * k.bit_length()"),
]
EQUIVALENT = {
    "unselected page may enter":
        "such a page is droppable at once, so it never holds a slot against a selected one; ignoring it saves a copy",
    "repair DATA before its page is checked":
        "safe either way (check_rules kreq); kept so that no chunk is written while its page is being checked",
}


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
                done = subprocess.run([sys.executable, "-B", *command], cwd=tools, capture_output=True, text=True, timeout=90)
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
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for name, result in pool.map(attempt, chosen):
            expected = name in EQUIVALENT
            if result == "SURVIVED":
                survived.append(name)
                result += f", as expected: {EQUIVALENT[name]}" if expected else " UNEXPECTEDLY"
            wrong += "BROKEN" in result or "UNEXPECTEDLY" in result or (expected and "SURVIVED" not in result)
            print(f"{name}: {result}")
    print(f"check_mutations: {'FAILED' if wrong else 'ok'}, {len(chosen)} rules broken, "
          f"{len(chosen) - len(survived)} noticed, {len(survived)} survived")
    raise SystemExit(bool(wrong))


if __name__ == "__main__":
    main()
