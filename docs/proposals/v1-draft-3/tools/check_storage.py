#!/usr/bin/env python3
"""Storage-side models for the PROPOSED V1 Draft 3: publication, hand-over, progress records and shared budgets.

The file system, journal and application here are small abstractions with explicit faults: a flush can fail, drop what
was queued, keep showing it to readers and then succeed. Nothing here is evidence about a real disk or platform.
Usage: check_storage.py [name ...]     names: see TESTS at the end; the default is all of them
"""
import itertools
import sys
from collections import deque


class Exists(Exception):
    pass


class FlushError(Exception):
    pass


class Offline(Exception):
    pass


# --- Publication (STORAGE_AND_RESOURCES.md sections 5.1 to 5.5) ------------------------------------
class Inode:
    def __init__(self, num, gen, owner, data=None):
        self.num, self.gen, self.owner, self.cache, self.disk, self.dirty = num, gen, owner, data, data, False


class FS:
    """Names and contents as readers see them, and as a power loss would leave them."""

    def __init__(self, strong, failing):
        self.vis, self.dur, self.queue, self.strong = {}, {}, [], strong
        self.gen, self.calls, self.failing, self.offline = 0, 0, dict(failing), False

    def new(self, owner, data=None):
        self.gen += 1
        used = {i.num for i in self.vis.values()}
        return Inode(next(k for k in itertools.count() if k not in used), self.gen, owner, data)  # numbers are reused

    def ident(self, inode):
        return (inode.num, inode.gen) if self.strong else inode.num

    def change(self, **names):
        for table in (self.vis,):
            self.apply(table, names)
        self.queue.append(names)

    @staticmethod
    def apply(table, names):
        for k, v in names.items():
            table.pop(k, None) if v is None else table.update({k: v})

    def put(self, name, inode):
        if name in self.vis:
            raise Exists(name)
        self.change(**{name: inode})

    def rename(self, old, new):
        if new in self.vis:
            raise Exists(new)
        self.change(**{new: self.vis[old], old: None})

    def unlink(self, name):
        assert self.vis[name].owner == "engine", "a file the engine did not create was deleted"
        self.change(**{name: None})

    def fault(self):
        self.calls += 1
        return self.failing.pop(self.calls, None)

    def flush_names(self):
        kept = self.fault()
        for k, names in enumerate(self.queue):
            if kept is None or kept >> k & 1:
                self.apply(self.dur, names)
        self.queue = []
        if kept is not None:
            raise FlushError

    def flush_data(self, inode):
        kept = self.fault()
        if inode.dirty and (kept is None or kept & 1):
            inode.disk = inode.cache
        inode.dirty = False
        if kept is not None:
            raise FlushError

    def write(self, inode, data):
        assert inode.owner == "engine" or inode.owner == "app", "a foreign file was written"
        inode.cache, inode.dirty = data, True

    def power_loss(self, kept):
        for k, names in enumerate(self.queue):
            if kept >> k & 1:
                self.apply(self.dur, names)
        self.queue, self.vis = [], dict(self.dur)
        for i in self.vis.values():
            i.cache, i.dirty = i.disk, False

    def foreign(self, name, data="foreign"):
        """Another program puts a durable file under this name, replacing whatever was there."""
        self.vis.pop(name, None)
        self.vis[name] = self.dur[name] = self.new("foreign", data)


def new_record():
    return {"phase": "NEW", "intent": None, "tries": 0, "stage": None, "id": None, "final": "final", "extra": [],
            "report": set(), "removing": False, "redo": False, "cancel": False, "COMPLETE": False, "note": None, "closed": False}


def make_private(rec, fs, private):
    """Create one engine-owned file. The name is committed first; an existing file is never deleted or reused."""
    while True:
        name = f"tmp{rec['tries']}"
        rec["tries"] += 1
        rec["intent"] = name
        yield
        inode = fs.new("engine")
        try:
            fs.put(name, inode)
        except Exists:
            rec["intent"] = None
            continue
        yield
        try:
            fs.flush_names()
            return name, inode
        except FlushError:
            yield
            fs.unlink(name)  # created a moment ago by this very process
            try:
                fs.flush_names()
            except FlushError:
                rec["report"].add(name)
            rec["intent"] = None


def resolve_intent(rec, fs, private):
    """After a stop between recording a name and recording the file's identity."""
    name = rec["intent"]
    if name is None:
        return
    if private:
        yield from remove(rec, fs, name)
    else:
        rec["report"].add(name)  # may be ours or not: never deleted, stays charged until the application decides
    rec["intent"] = None
    yield


def remove(rec, fs, name):
    """Repeatable removal inside the private namespace. After a failed flush the change itself is made again."""
    if name not in fs.vis:
        fs.put(name, fs.new("engine"))
    while True:
        fs.unlink(name)
        yield
        try:
            fs.flush_names()
            return
        except FlushError:
            yield
            fs.put(name, fs.new("engine"))


def engine(rec, fs, how, private, cancel=False, spare=False, old=False):
    """One incarnation, resumed from the durable record `rec`. Each yield is a possible stop.
    cancel: False, True (before publishing) or "late" (once the final name is visible).
    how: link | rename | copy (staged elsewhere first) | inplace. old: the rule of revision ee48927, or of 4607a47."""
    if fs.offline:
        if cancel and rec["phase"] == "PUBLISHING":
            rec.update(phase="ABANDONED", note="output may exist")
        return
    if rec["phase"] == "NEW":
        yield from resolve_intent(rec, fs, private)
        if how == "inplace":
            rec.update(phase="RECEIVING", stage="final", id=fs.ident(fs.vis["final"]))
        else:
            name, inode = yield from make_private(rec, fs, private)
            rec.update(phase="RECEIVING", stage=name, id=fs.ident(inode), intent=None)
        yield

    def mine(name):
        """Is this name the recorded file? Weak identity needs help from a live comparison or the content."""
        inode = fs.vis.get(name)
        if inode is None:
            return "absent"
        if fs.ident(inode) != rec["id"]:
            return "other"
        if fs.strong or (private and name.startswith("tmp")):
            return "ours"
        if private and fs.vis.get(rec["stage"]) is inode:
            return "ours"  # both names exist now and are the same file
        return "ours" if inode.cache == "object" else "other"  # rehash: enough to go on, never enough to delete

    if rec["phase"] == "RECEIVING":
        yield from resolve_intent(rec, fs, private)
        if mine(rec["stage"]) != "ours" and how != "inplace":
            rec.update(phase="FAILED", note="staging lost")
        elif cancel == "early":
            rec["phase"] = "ABANDONED"
        else:
            inode = fs.vis[rec["stage"]]
            fs.write(inode, "object")
            yield
            while True:
                try:
                    fs.flush_data(inode)
                    break
                except FlushError:
                    if not old:
                        fs.write(inode, inode.cache)  # write the checked bytes again, then flush again
                    yield
            assert inode.cache == "object"
            yield
            if how == "copy":  # the copy is a second recorded private file; the hash covers the flushed copy
                name, second = yield from make_private(rec, fs, private)
                fs.write(second, inode.cache)
                yield
                while True:
                    try:
                        fs.flush_data(second)
                        break
                    except FlushError:
                        fs.write(second, inode.cache)
                        yield
                rec.update(extra=[rec["stage"]], stage=name, id=fs.ident(second), intent=None, phase="PUBLISHING")
            else:
                rec["phase"] = "PUBLISHING"
        yield

    published = False  # the name was changed by this process, and no flush has failed since
    while rec["phase"] == "PUBLISHING":
        if how == "inplace":
            rec["phase"] = "ABANDONED" if cancel else "VERIFIED"
            yield
            break
        stage, final = mine(rec["stage"]), mine(rec["final"])
        rec["cancel"] |= cancel is True or (cancel == "late" and final == "ours")
        if rec["cancel"] and final != "ours":
            # A name taken back for a repeat may still be on the disk, so its absence proves nothing.
            rec.update(phase="ABANDONED", note="output may exist" if rec["redo"] else None)
            yield
        elif final == "ours":
            if old == "4607a47" and not published:
                rec["phase"] = "VERIFIED"  # the first version took a visible name for a durable one
                yield
                continue
            if not published and not old:
                # No successful flush is recorded. A repeated flush may cover nothing, so change the name again.
                if not rec["redo"]:
                    rec["redo"] = True  # committed before the name is touched
                    yield
                if stage == "ours":
                    fs.unlink(rec["final"])
                elif stage == "absent":
                    fs.rename(rec["final"], rec["stage"])
                else:
                    name = f"tmp{rec['tries']}"
                    rec["tries"] += 1
                    rec.update(stage=name)  # the old staging name belongs to someone else: leave it alone
                    yield
                    continue
                yield
                continue
            try:
                fs.flush_names()
            except FlushError:
                published = False
                yield
                continue
            yield
            rec["phase"] = "VERIFIED"
            yield
        elif final == "other":
            if not spare or rec["final"] != "final":
                rec["note"] = "name conflict"
                return
            rec["final"] = "final2"  # committed before it is used
            yield
        elif stage == "ours":
            if how == "rename":
                fs.rename(rec["stage"], rec["final"])
            else:
                fs.put(rec["final"], fs.vis[rec["stage"]])
            published = True
            yield
        else:
            rec.update(phase="FAILED", note="output lost")
            yield
    if rec["phase"] == "VERIFIED":
        rec["COMPLETE"] = True
        yield
    if rec["phase"] in ("VERIFIED", "ABANDONED", "FAILED") and not rec["closed"] and how != "inplace":
        yield from resolve_intent(rec, fs, private)
        for name in rec["extra"] + [rec["stage"]]:
            state = "ours" if private and name in fs.vis else mine(name) if name == rec["stage"] else "absent"
            if rec["phase"] == "VERIFIED" and name == rec["stage"] and state == "ours" and mine(rec["final"]) != "ours" \
                    and not old:
                rec["report"].add(name)  # perhaps the last copy: the application decides
            elif private and (state == "ours" or not old):
                yield from remove(rec, fs, name)
            elif state == "ours":
                rec["removing"] = True  # committed before the name changes
                yield
                fs.unlink(name)
                yield
                try:
                    fs.flush_names()
                except FlushError:
                    rec["report"].add(name)
            elif rec["removing"]:
                rec["report"].add(name)  # removed, but no flush is recorded: it may return after a power loss
        rec["closed"] = True
        yield


def trace(script, failing, how, strong, private, foreign=(), usurp=None, **options):
    """Run one schedule of stops and failed flushes, then lose power, then finish without faults."""
    fs, rec = FS(strong, failing), new_record()
    for name in foreign:
        fs.foreign(name)
    if how == "inplace":
        fs.vis["final"] = fs.dur["final"] = fs.new("app")
    for stop, kind in script + ((None, None), (None, 0), (None, 0)):
        for step, _ in enumerate(engine(rec, fs, how, private, **options), 1):
            if usurp and (rec["phase"] == usurp[0] or (usurp[0] == "published" and rec["phase"] == "PUBLISHING" and
                                                       fs.vis.get("final") and fs.vis["final"].owner == "engine")):
                fs.foreign(usurp[1], usurp[2])
                usurp = None
            if step == stop:
                break
            assert step < 200, "no end"
        if kind is not None:
            fs.power_loss(kind)
        target = fs.vis.get(rec["final"])
        if rec["COMPLETE"] and not (target and target.cache == "object") and not foreign:
            return "LOST", rec, fs
    for name in foreign:
        assert fs.vis[name].owner == "foreign", "a foreign file was replaced"
    left = {n for n, i in fs.dur.items() if i.owner == "engine" and n != rec["final"]}
    if rec["phase"] in ("VERIFIED", "ABANDONED", "FAILED"):
        assert left <= rec["report"], f"unreported orphan {left}"
        if rec["phase"] != "VERIFIED" and how != "inplace":
            assert rec["note"] or not any(i.owner == "engine" for n, i in fs.dur.items() if n not in rec["report"])
    return rec["phase"], rec, fs


CAPABLE = [("link", 0, 1), ("link", 1, 0), ("link", 1, 1), ("rename", 1, 1), ("rename", 1, 0), ("rename", 0, 1),
           ("copy", 1, 1), ("copy", 0, 1), ("inplace", 1, 0)]


def publish():
    """Every method and capability set against stops, power losses and failed flushes."""
    # A1: the flush of the final name fails, drops the change, and its repetition succeeds.
    assert trace((), {3: 0}, "link", 1, 1, old=True)[0] == "LOST", "the earlier rule should lose the file"
    assert trace((), {2: 0}, "link", 1, 1, old=True)[0] == "LOST", "and also after a failed payload flush"
    assert any(trace(((s, None), (99, 0)), {}, "rename", 1, 1, old="4607a47")[0] == "LOST" for s in range(1, 12)), "B2"
    assert trace((), {3: 0}, "link", 1, 1)[0] == trace((), {2: 0}, "link", 1, 1)[0] == "VERIFIED"

    stops = [(s, k) for s in range(1, 17) for k in (None, 0, 1, 2)]
    fails = [{}] + [{c: m} for c in range(1, 8) for m in (0, 1)] + [{a: 0, a + 1: 0} for a in range(1, 6)]
    runs = 0
    for how, strong, private in CAPABLE:
        for cancel in (False, True, "late"):
            for script in [()] + [(a,) for a in stops] + [(a, b) for a in stops[::3] for b in stops[1::3]]:
                for failing in fails if len(script) < 2 else fails[:9:2]:
                    end = trace(script, failing, how, strong, private, cancel=cancel)[0]
                    assert end == "VERIFIED" or (cancel and end == "ABANDONED"), (end, how, script, failing)
                    runs += 1
            for script in itertools.product(stops[4::4], stops[1::9], stops[1::9]):  # three stops, the middle ones thinned
                end = trace(script, {}, how, strong, private, cancel=cancel)[0]
                assert end == "VERIFIED" or (cancel and end == "ABANDONED"), (end, how, script)
                runs += 1

    # Someone else's files: under the staging names, under the final name, or arriving in the middle.
    ends = set()
    for how, strong, private in [c for c in CAPABLE if c[0] != "inplace"]:
        for script in [()] + [(a,) for a in stops]:
            for failing in fails[:6]:
                if not private:  # in a private namespace this would break the adapter's own promise
                    end, rec, _ = trace(script, failing, how, strong, private, foreign=("tmp0", "tmp1"))
                    assert end == "VERIFIED", (end, script)
                end, rec, _ = trace(script, failing, how, strong, private, foreign=("final",))
                assert end == "PUBLISHING" and rec["note"] == "name conflict"
                end, rec, _ = trace(script, failing, how, strong, private, foreign=("final",), spare=True)
                assert end == "VERIFIED" and rec["final"] == "final2"
                for phase in ("RECEIVING", "PUBLISHING", "published"):
                    for name in ("final",) if private else ("final", "tmp0"):
                        end, rec, fs = trace(script, failing, how, strong, private, usurp=(phase, name, "foreign"))
                        ends.add(end)
                        assert end != "LOST" and (end != "VERIFIED" or fs.vis["final"].cache == "object")
                runs += 6
    return f"earlier rule loses a completed file after one failed flush; {runs:,} traces lose none; intruder ends {sorted(ends)}"


def names():
    """Every combination of the two names in PUBLISHING, including storage that cannot be read."""
    result = {}
    for stage, final in itertools.product(("ours", "absent", "other"), repeat=2):
        for how in ("link", "rename"):
            fs, rec = FS(True, {}), new_record()
            own = fs.new("engine", "object")
            rec.update(phase="PUBLISHING", stage="tmp0", id=fs.ident(own), tries=1)
            for name, state in (("tmp0", stage), ("final", final)):
                if state == "ours":
                    fs.vis[name] = fs.dur[name] = own
                elif state == "other":
                    fs.foreign(name)
            list(engine(rec, fs, how, private=False))
            result[stage, final] = rec["phase"] if not rec["note"] else rec["note"]
            for name, state in (("tmp0", stage), ("final", final)):
                if state == "other":
                    assert fs.vis[name].owner == "foreign"
            if rec["COMPLETE"]:
                assert fs.dur["final"] is own
    assert {k: v for k, v in result.items() if v == "VERIFIED"} == dict.fromkeys(
        [("ours", "absent"), ("ours", "ours"), ("absent", "ours"), ("other", "ours")], "VERIFIED")
    assert result["ours", "other"] == "name conflict"
    assert all(result[a, b] in ("output lost", "name conflict") for a in ("absent", "other") for b in ("absent", "other"))

    # Cancel while the volume cannot be read: it ends, claims nothing, and later cleans up only what is the engine's.
    for shown in (False, True):
        fs, rec = FS(True, {}), new_record()
        own = fs.new("engine", "object")
        rec.update(phase="PUBLISHING", stage="tmp0", id=fs.ident(own), tries=1)
        fs.vis["tmp0"] = fs.dur["tmp0"] = own
        if shown:
            fs.vis["final"] = fs.dur["final"] = own
        fs.offline = True
        list(engine(rec, fs, "link", private=True))
        assert rec["phase"] == "PUBLISHING", "without a cancel it waits"
        list(engine(rec, fs, "link", private=True, cancel=True))
        assert (rec["phase"], rec["note"], rec["COMPLETE"], rec["closed"]) == ("ABANDONED", "output may exist", False, False)
        fs.offline = False
        list(engine(rec, fs, "link", private=True))
        assert rec["closed"] and "tmp0" not in fs.dur and ("final" in fs.dur) == shown
    # The last copy: after VERIFIED the final name was taken away, so the staging name is kept and reported.
    fs, rec = FS(True, {}), new_record()
    own = fs.new("engine", "object")
    rec.update(phase="VERIFIED", stage="tmp0", id=fs.ident(own), tries=1)
    fs.vis["tmp0"] = fs.dur["tmp0"] = own
    list(engine(rec, fs, "link", private=True))
    assert "tmp0" in fs.vis and rec["report"] == {"tmp0"}

    return "nine name combinations, unreadable storage with and without cancel, last copy kept"


# --- Application hand-over (section 5.6) ------------------------------------------------------------------------
def handover():
    """Every interleaving of engine, application and messages, by exhaustive search of a small state machine.

    State: engine phase, engine copy, application copy (none, taken, durable), what the application has on record,
    COMPLETE in flight, sender phase, restarts left, engine phase before power loss is durable by commit."""
    def explore(durable_engine, ask_first, by_rename):
        start = ("PUBLISHING", True, "none", False, False, "OFFERED", 2, None)
        seen, todo, edges = {start}, deque([start]), {}
        while todo:
            state = todo.popleft()
            phase, copy, app, known, wire, sender, lives, late = state
            out = []

            def go(**kw):
                out.append(tuple(kw.get(k, v) for k, v in zip(
                    ("phase", "copy", "app", "known", "wire", "sender", "lives", "late"), state)))
            if phase == "PUBLISHING":
                if app == "none" and copy:                     # notified, perhaps again: taking is repeatable
                    go(app="taken", copy=not by_rename)
                go(phase="ABANDONED", copy=False)              # cancel or expiry
            if app == "taken":
                go(app="durable")                              # flushed and recorded under the transfer's token
            if app == "durable" and not known:
                if phase == "PUBLISHING":
                    go(phase="VERIFIED", known=True)           # the confirmation commits VERIFIED
                elif phase == "ABANDONED":
                    go(known=True, late="too late")            # nothing changes; the sender was not told
                elif phase in ("VERIFIED", "CONFIRMED"):
                    go(known=True)                             # idempotent
                elif phase == "GONE":
                    go(known=True, late="unknown")
            if phase == "VERIFIED":
                go(wire=True)                                  # COMPLETE, retried
            if wire:
                go(wire=False)                                 # lost
                go(wire=False, sender="SENT_COMPLETE")
            if sender == "SENT_COMPLETE" and phase == "VERIFIED":
                go(phase="CONFIRMED")                          # its ACK arrived
            if lives:                                          # both processes stop; power may be lost
                a = "none" if app == "taken" and not by_rename else app
                c = copy
                if app == "taken" and by_rename:               # the rename was not durable, or it was
                    for a, c in (("none", True), ("taken", False)):
                        go(app=a, copy=c, lives=lives - 1, known=False if app != "durable" else known)
                elif not durable_engine:
                    go(phase="GONE", copy=False, app=a, lives=lives - 1, known=False)
                elif phase == "PUBLISHING" and not copy and not ask_first:
                    go(phase="FAILED", lives=lives - 1)        # the earlier rule: looks at its own copy first
                else:
                    go(app=a, copy=c, lives=lives - 1, known=False if phase == "PUBLISHING" else known)
            edges[state] = out
            for s in out:
                if s not in seen:
                    seen.add(s)
                    todo.append(s)
        return seen, edges

    def can_reach(edges, goal):
        back, good = {}, {s for s in edges if goal(s)}
        for s, out in edges.items():
            for t in out:
                back.setdefault(t, []).append(s)
        todo = list(good)
        while todo:
            for s in back.get(todo.pop(), ()):
                if s not in good:
                    good.add(s)
                    todo.append(s)
        return good

    total = 0
    for by_rename in (False, True):
        seen, edges = explore(True, True, by_rename)
        total += len(seen)
        for phase, copy, app, known, wire, sender, lives, late in seen:
            if wire or sender == "SENT_COMPLETE" or phase in ("VERIFIED", "CONFIRMED"):
                assert app == "durable", "COMPLETE without a durable copy at the application"
            assert phase not in ("FAILED", "GONE")
            assert late is None or phase == "ABANDONED"
        done = can_reach(edges, lambda s: s[0] in ("CONFIRMED", "ABANDONED"))
        assert done == seen, "a state from which nothing can finish"
        verified = {s for s in seen if s[0] == "VERIFIED"}
        assert verified <= can_reach(edges, lambda s: s[0] == "CONFIRMED"), "a lost COMPLETE can always be repeated"
    seen, _ = explore(True, False, True)
    assert any(s[0] == "FAILED" and s[2] == "durable" for s in seen), "the earlier rule should fail a held object"
    seen, _ = explore(False, True, False)
    stuck = [s for s in seen if s[0] == "GONE" and s[2] == "durable" and s[5] == "OFFERED"]
    assert stuck, "a volatile engine forgets a finished transfer; the text must say so"
    assert all(s[2] == "durable" for s in seen if s[4] or s[5] == "SENT_COMPLETE"), "but it never lies"
    return f"{total} states: COMPLETE only for a durable copy, every state can finish; volatile mode can forget, never lie"


# --- Progress records (section 6) -------------------------------------------------------------------------------
def records():
    """Two chunks, a journal that only adds, and checkpoints. Appends can fail and still reach the disk; the newest
    acknowledged checkpoint can be damaged. Oracle: a chunk reported valid has good bytes."""
    CHUNK_OPS = [(op, i, how) for op in ("receive",) for i in (0, 1)
                 for how in ("ok", "torn", "unclear-absent", "unclear-present")]
    OPS = CHUNK_OPS + [("damage", 0, ""), ("fold", 0, ""), ("fold", 0, "unclear")]

    def run(script, break_header, rule):
        data, valid, unclear = [None, None], set(), False
        gens, journal, gen = {1: (frozenset(), frozenset())}, [], 1    # generation -> (V, U)
        doubt = set()

        def checkpoint():
            nonlocal gen, unclear, journal
            gens[gen + 1] = (frozenset(valid), frozenset(doubt))       # segments, flush, header, flush
            gen += 1
            for g in [g for g in gens if g < gen - 1]:
                del gens[g]
            unclear = False

        for op, i, how in script:
            if op == "receive":
                if i in valid:
                    continue
                if unclear and rule != "ignore-unclear":
                    checkpoint()                                       # settles the unclear record before any write
                data[i] = "torn"
                if how == "torn":
                    break                                              # the process dies in the middle of the write
                data[i] = "good"
                doubt.discard(i)
                if how != "unclear-absent":
                    journal.append((gen, i))
                if how == "ok":
                    valid.add(i)
                else:
                    unclear = True                                     # the engine saw an error
            elif op == "damage" and 0 in valid:
                data[0] = "torn"
                valid.discard(0)
                checkpoint()                                           # a clear is always a checkpoint
            elif op == "fold":
                if how == "unclear":
                    unclear = True                                     # nothing new reached the disk
                else:
                    checkpoint()
        # Restart.
        newest = max(gens)
        if break_header and newest > 1:
            if rule == "silent-fallback":
                base = newest - 1
            else:
                return "restored", set(), {0, 1}, data                 # older generation: everything is uncertain
        else:
            base = newest
        if base not in gens:
            return "refused", set(), set(), data
        # Sequence numbers are not needed for safety: lose any one record and apply the rest backwards.
        for lost in range(-1, len(journal)) if rule == "corrected" else (-1,):
            v, u = map(set, gens[base])
            for k, (g, i) in reversed(list(enumerate(journal))):
                if g == base and k != lost:
                    v.add(i)
                    u.discard(i)
            if any(data[i] != "good" for i in v):
                break
        return "restored", v, u, data

    bad, traces = {}, 0
    for script in itertools.product(OPS, repeat=4):
        for broken in (False, True):
            for rule in ("corrected", "ignore-unclear", "silent-fallback"):
                _, v, u, data = run(script, broken, rule)
                if any(data[i] != "good" for i in v):
                    bad[rule] = bad.get(rule, 0) + 1
                    assert rule != "corrected", (script, broken)
                traces += rule == "corrected"
    assert bad["ignore-unclear"] and bad["silent-fallback"], bad

    # Order of a checkpoint. Any prefix of unflushed writes may be missing after a power loss, so a header may only be
    # written after its segments are flushed, and the old generation reclaimed only after the header is flushed.
    def survives(order):
        flushed, queued = {"old"}, []
        for step in order:
            for r in range(len(queued) + 1):
                for kept in itertools.combinations(queued, r):
                    disk = set(flushed)
                    for k in kept:
                        disk.add(k) if k != "reclaim" else disk.discard("old")
                    if not ("old" in disk and "header" not in disk) and not {"header", "segments"} <= disk:
                        return False
            if step == "flush":
                for k in queued:
                    flushed.add(k) if k != "reclaim" else flushed.discard("old")
                queued = []
            else:
                queued.append(step)
        return True
    good = ("segments", "flush", "header", "flush", "reclaim", "flush")
    assert survives(good + ("end",))
    for wrong in (("segments", "header", "flush", "reclaim", "flush"), ("segments", "flush", "header", "reclaim", "flush")):
        assert not survives(wrong + ("end",))

    return (f"{traces:,} traces hold, also with any journal record lost and the rest reversed; ignoring an unclear append "
            f"fails {bad['ignore-unclear']}, silent fallback {bad['silent-fallback']}")


# --- Shared budgets (section 2) ----------------------------------------------------------------------------------
class Budget:
    """`held` is what each key occupies or may occupy. It is charged whether or not it fits. Only new or additional
    amounts are refused. Admission stays closed until every context using the budget has been inventoried."""

    def __init__(self, limits, contexts=("main",)):
        self.limits, self.held, self.waiting, self.written_off = limits, {}, set(contexts), set()

    def used(self, k):
        return sum(v.get(k, 0) for v in self.held.values())

    def inventory(self, context, found):
        """found: {key: amounts occupied} for every record, unresolved intent and unfinished cleanup."""
        for key, amounts in found.items():
            assert key not in self.held
            self.held[key] = dict(amounts)
        self.waiting.discard(context)

    def reserve(self, key, more):
        """A new transfer, or what a restored one needs in addition to what it already occupies."""
        if self.waiting and key not in self.held:
            return False
        if any(more.get(k, 0) and self.used(k) + more[k] > self.limits[k] for k in self.limits):
            return False
        old = self.held.setdefault(key, {})
        for k, v in more.items():
            old[k] = old.get(k, 0) + v
        return True

    def release(self, key, reconciled):
        if reconciled:
            self.held.pop(key)

    def write_off(self, key, storage_gone):
        """Explicit application decision for an obligation that can never finish. The engine will not touch it again."""
        if not storage_gone:
            return False
        self.held.pop(key)
        self.written_off.add(key)
        return True


def budgets():
    limits = {"payload": 100, "metadata": 100, "memory": 10}

    # The re-review's trace: a restored transfer that no longer fits, then a new offer.
    old_used = {"payload": 0}
    restored_fits = 11 <= limits["memory"]
    if restored_fits:
        old_used["payload"] += 90
    assert old_used["payload"] + 100 <= limits["payload"], "the earlier rule admits 190 of 100"

    b = Budget(limits)
    assert not b.reserve("new", {"payload": 10, "metadata": 1, "memory": 1}), "closed until the inventory is done"
    b.inventory("main", {"old": {"payload": 90, "metadata": 1}})
    assert not b.reserve("old", {"memory": 11}), "the restored transfer waits"
    assert not b.reserve("new", {"payload": 100, "metadata": 1, "memory": 1}) and b.used("payload") == 90
    assert b.reserve("small", {"payload": 10, "metadata": 1, "memory": 1})

    # Any order of restoring, two contexts, an unclear acceptance and cleanup that waits for storage.
    items = {"a": ("one", {"payload": 60, "metadata": 5}), "b": ("two", {"payload": 50, "metadata": 5}),
             "unclear": ("one", {"payload": 20, "metadata": 1}), "cleanup": ("two", {"payload": 5, "metadata": 1})}
    orders = 0
    for order in itertools.permutations([("find", "one"), ("find", "two"), ("offer", "x"), ("resume", "a"),
                                         ("resume", "b"), ("offer", "y")]):
        b, disk = Budget(limits, ("one", "two")), 135  # what is really on the disk already
        for act, name in order:
            if act == "find":
                b.inventory(name, {k: v for k, (c, v) in items.items() if c == name})
            elif act == "resume" and name in b.held:
                assert b.reserve(name, {"memory": 4}), "resuming needs only memory, and that fits"
            elif act == "offer":
                assert not b.reserve(name, {"payload": 1, "metadata": 1, "memory": 1}), "over the limit: nothing new"
        assert b.used("payload") == disk > limits["payload"]
        b.release("unclear", reconciled=False)
        assert b.used("payload") == disk
        b.release("unclear", reconciled=True)          # the commit turned out not to have happened; file deleted
        b.release("a", reconciled=True)
        assert b.used("payload") == 55 and b.reserve("x", {"payload": 45, "metadata": 1, "memory": 1})
        assert not b.write_off("cleanup", storage_gone=False), "a reachable volume is cleaned, not written off"
        assert b.write_off("cleanup", storage_gone=True) and "cleanup" in b.written_off
        assert b.reserve("y", {"payload": 5, "metadata": 1, "memory": 1})
        orders += 1
    # A context opened later is charged too, even though that takes the total over the limit.
    b = Budget(limits, ("one",))
    b.inventory("one", {})
    assert b.reserve("x", {"payload": 100, "metadata": 1, "memory": 1})
    b.inventory("late", {"z": {"payload": 30}})
    assert b.used("payload") == 130 and not b.reserve("y", {"payload": 1})
    return f"190 of 100 no longer possible; {orders} restore orders over two contexts, with unclear commit and waiting cleanup"


TESTS = {"publish": publish, "names": names, "handover": handover, "records": records, "budgets": budgets}

if __name__ == "__main__":
    for name in sys.argv[1:] or TESTS:
        print(f"check_storage {name}: ok, {TESTS[name]()}")
