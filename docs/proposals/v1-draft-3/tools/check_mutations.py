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
LIFE, STORE, RULES, LAYOUT = "check_lifecycle.py", "check_storage.py", "check_rules.py", "check_layout.py"
SUITES = {
    LIFE: [[RULES, "b1", "h2", "r4", "h3"], [RULES, "r1", "kreq", "h1", "older"], [LIFE, "600", "1"]],
    STORE: [[STORE]],
    LAYOUT: [[LAYOUT]],
}
MUTANTS = [
    # --- receiver
    ("validated chunk may be overwritten", LIFE, "if i in self.valid or not self.has(kind, i)", "if not self.has(kind, i)"),
    ("late DATA judged by the selection", LIFE, "if i in self.valid or not self.has(kind, i)", "if not self.wants(i) or not self.has(kind, i)"),
    ("uncertain chunk rechecked by CRC in repair", LIFE, "if self.passes(self.kind(), i, value):", 'if self.passes("crc", i, value):'),
    ("page checked by CRC in repair", LIFE, 'not self.passes("sha", i, self.read(i))', 'not self.passes("crc", i, self.read(i))'),
    ("repair DATA judged by CRC", LIFE, "or not self.passes(kind, i, value):", 'or not self.passes("crc", i, value):'),
    ("cached bytes trusted in a recheck", LIFE, "            if not self.durable_reads:\n                self.write(i, value)",
     "            if False:\n                self.write(i, value)"),
    ("failed payload flush ignored", LIFE, "        if not self.flush():\n            self.stop()  # nothing",
     "        if self.flush() is None:\n            self.stop()  # nothing"),
    ("sealed object judged by cached bytes", LIFE, "            if not self.durable_reads:\n                self.waiting = True",
     "            if False:\n                self.waiting = True"),
    ("sealed object goes on with bytes in doubt", LIFE, 'if phase == "PUBLISHING" and doubt:', "if False:"),
    ("sealed object reopened", LIFE, "                self.waiting = True  # pause: only the application can confirm its copy, or abandon\n",
     '                self.commit(phase="RECEIVING", valid=set(), uncertain=set(self.valid), damage=set(), restoring=False)\n'),
    ("failed whole check overruled by CRC", LIFE, "            if not self.whole([self.read(i) for i in range(self.n)]):\n                self.commit(phase=\"FAILED\", reason=\"STORAGE_LOST\"",
     "            if not all(self.passes(\"crc\", i, self.read(i)) for i in range(self.n)):\n                self.commit(phase=\"FAILED\", reason=\"STORAGE_LOST\""),
    ("verification goes on with bytes in doubt", LIFE, 'elif doubt and phase.startswith("VERIFY"):', "elif False:"),
    ("damage evidence dies with the process", LIFE, "        self.held, self.asked = dict.fromkeys(self.held, False), {}\n",
     "        self.held, self.asked, self.damage = dict.fromkeys(self.held, False), {}, set()\n"),
    ("damage evidence dropped before the commit", LIFE, '        self.at("restore")\n',
     '        self.damage = set()\n        self.at("restore")\n'),
    ("missing evidence taken as no damage", LIFE, "            doubt = set(self.valid)\n", "            doubt = set()\n"),
    ("no write outstanding: assumed while writing", LIFE, "elif self.quiet and self.phase not in WRITING:", "elif self.quiet:"),
    ("no write outstanding: assumed without the declaration", LIFE, "elif self.quiet and self.phase not in WRITING:", "elif self.phase not in WRITING:"),
    ("uncertain chunks forgotten", LIFE, "uncertain=self.uncertain | doubt", "uncertain=self.uncertain"),
    ("uncertain chunks shown as validated", LIFE, "(len(self.valid), len(self.uncertain))", "(len(self.valid | self.uncertain), 0)"),
    ("uncertain chunks requested before the recheck", LIFE, "if self.wants(i) and i not in self.uncertain and", "if self.wants(i) and"),
    ("progress shown while restoring", LIFE, "return None if self.restoring else (len", "return (len"),
    ("unselected page may enter", LIFE, "or (kind, p) in self.held or not self.needed(kind, p):", "or (kind, p) in self.held:"),
    ("unrequested page is pinned", LIFE, "return not self.needed(*key) and (key[0] != self.kind() or self.held[key] or not self.open(key))",
     "return not any(i not in self.valid for i in self.span(*key))"),
    ("page given up before it was useful", LIFE, "if key in self.held and (self.held[key] or self.droppable(key)):", "if key in self.held:"),
    ("owed answer is given up on a seek", LIFE, "{min(left)} if left and not self.held[key] and not supersede else set()", "set()"),
    ("supersede ignored", LIFE, "and not supersede else set()", "else set()"),
    ("outstanding work unlimited", LIFE, "if self.size(i) <= room:", "if True:"),
    ("outstanding limit counts chunks", LIFE, "room -= self.size(i)", "room -= 1"),
    ("window smaller than a chunk accepted", LIFE, "if n and self.limit < max(", "if n < 0 and self.limit < max("),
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
    ("unrepeatable name flush accepted", STORE, 'repeatable and (how != "rename" or strong)', '(how != "rename" or strong)'),
    ("rename accepted with a weak identity", STORE, 'repeatable and (how != "rename" or strong)', "repeatable"),
    ("failed payload flush only repeated", STORE, "if inode is not None and redo is not None:", "if False:"),
    ("name flush not awaited", STORE, "                yield from flush_until_done(fs)\n            flushed = True", "                pass\n            flushed = True"),
    ("existing staging file deleted", STORE, '        except Exists:\n            yield\n', '        except Exists:\n            fs.unlink(name)\n            yield\n'),
    ("staging name not recorded first", STORE, '        rec["intent"] = name\n', '        rec["intent"] = None\n'),
    ("intent deletes a file with content", STORE, "    if name in fs.vis and fs.vis[name].cache:", "    if False:"),
    ("equal bytes taken for ownership", STORE, '    return "unknown"', '    return "ours" if inode.cache == OBJECT else "other"'),
    ("reused number taken for ownership", STORE, '    return "unknown"', '    return "ours" if fs.ident(inode) == rec["id"] else "other"'),
    ("foreign final file replaced", STORE, '        elif final == "other":\n            if not spare', '        elif final == "other":\n            fs.unlink(rec["final"])\n            if not spare'),
    ("cancel always claims there is no output", STORE, 'note=None if certain else "output may exist"', "note=None"),
    ("cancel waits for unreadable storage", STORE, 'if cancel and rec["phase"] == "PUBLISHING":', "if False:"),
    ("cleanup without looking at the output", STORE, 'safe = whose(rec, fs) == "ours" if', "safe = True if"),
    ("only the last private copy protected", STORE, 'safe = whose(rec, fs) == "ours" if', 'safe = name != rec["stage"] or whose(rec, fs) == "ours" if'),
    ("failure deletes private copies", STORE, 'else rec["phase"] == "ABANDONED" and not rec["note"]', "else True"),
    ("unrecorded removal not flushed again", STORE, "yield from flush_until_done(fs)  # a removal", "pass  # a removal"),
    # --- in place, damage
    ("in-place file not checked when opened", STORE, 'if handle is None or fs.ident(handle) != rec["id"] or len(handle.cache) != rec["size"]:', "if handle is None:"),
    ("in-place name not checked at the end", STORE, 'if named is not handle or len(named.cache) != rec["size"]:', "if False:"),
    ("in-place replay does not look at the range", STORE, "elif replay and not fs.strong and", "elif False and"),
    ("evidence without the neighbours before", STORE, "start = offset // unit * unit", "start = offset"),
    ("evidence without the neighbours after", STORE, "end = min(length, -(-(offset + count) // unit) * unit)", "end = offset + count"),
    # --- hand-over, records, budgets
    ("own copy judged before asking the application", STORE, "durable_engine=True, ask_first=True,", "durable_engine=True, ask_first=False,"),
    ("No before the application has looked", STORE, "hasty=False,", "hasty=True,"),
    ("own copy deleted while the answer is pending", STORE, "eager=False)", "eager=True)"),
    ("late confirmation changes the outcome", STORE, 'go(known=True, late="too late")', 'go(known=True, late="too late", phase="VERIFIED")'),
    ("COMPLETE before the application confirms", STORE, 'if phase == "VERIFIED":\n                go(sender', 'if phase == "PUBLISHING":\n                go(sender'),
    ("unclear append ignored", STORE, 'if unclear and rule != "ignore-unclear":', "if False:"),
    ("older checkpoint used as it is", STORE, 'if rule != "silent-fallback":', "if False:"),
    ("older checkpoint used with everything uncertain", STORE, 'elif rule == "older":', "else:\n                    pass\n                if not readable:"),
    ("unclear decision dropped", STORE, 'seen, bad = explore("corrected")', 'seen, bad = explore("forget")'),
    ("reservation before the inventory is complete", STORE, "        if self.waiting:\n", "        if self.waiting and key not in self.held:\n"),
    ("restored storage not charged", STORE, "            self.held[key] = dict(amounts)", "            self.held[key] = {}"),
    ("unreconciled reservation returned", STORE, "        if reconciled:\n", "        if True:\n"),
    ("leftovers given up without the application", STORE, "        if not decided:\n            return False\n", ""),
    # --- arithmetic
    ("proof total off by a subtree", LAYOUT, "k * (k.bit_length() - 1)", "k * k.bit_length()"),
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
