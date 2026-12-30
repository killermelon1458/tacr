#!/usr/bin/env python3
"""Storage-side models for the PROPOSED V1 Draft 3: publication, hand-over, records, lifecycle authority and budgets.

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
OBJECT = ("object",)


class Inode:
    """Content is a tuple of parts. A staged file has one part; a caller's container may have more."""

    def __init__(self, num, gen, owner, data=()):
        self.num, self.gen, self.owner, self.cache, self.disk, self.dirty = num, gen, owner, data, data, False


class FS:
    """Names and contents as readers see them, and as a power loss would leave them.
    repeatable: a later successful name flush covers every change still visible; otherwise a failed one drops changes.
    intruder: (n, name, data): another program replaces `name` immediately before the engine's n-th name operation,
    after every check the engine made. It never touches the private names (tmp*): that is the ownership contract."""

    def __init__(self, strong, failing, repeatable=True, intruder=None):
        self.vis, self.dur, self.queue, self.strong, self.repeatable = {}, {}, [], strong, repeatable
        self.gen, self.calls, self.failing, self.offline = 0, 0, dict(failing), False
        self.ops, self.intruder, self.intruded, self.writes = 0, intruder, None, 0

    def new(self, owner, data=()):
        self.gen += 1
        used = {i.num for i in self.vis.values()}
        return Inode(next(k for k in itertools.count() if k not in used), self.gen, owner, data)  # numbers are reused

    def ident(self, inode):
        return (inode.num, inode.gen) if self.strong else inode.num

    def boundary(self):
        self.ops += 1
        if self.intruder and self.ops == self.intruder[0]:
            self.foreign(*self.intruder[1:])

    def change(self, **names):
        self.apply(self.vis, names)
        self.queue.append(names)

    @staticmethod
    def apply(table, names):
        for k, v in names.items():
            table.pop(k, None) if v is None else table.update({k: v})

    def put(self, name, inode):
        self.boundary()
        if name in self.vis:
            raise Exists(name)
        self.change(**{name: inode})

    def rename(self, old, new):
        self.boundary()
        if new in self.vis:
            raise Exists(new)
        assert self.vis[old].owner == "engine", "a foreign file was renamed"
        self.change(**{new: self.vis[old], old: None})

    def unlink(self, name):
        self.boundary()
        assert self.vis[name].owner == "engine", "a file the engine did not create was deleted"
        self.change(**{name: None})

    def fault(self):
        self.calls += 1
        return self.failing.pop(self.calls, None)

    def flush_names(self):
        kept = self.fault()
        left = [names for k, names in enumerate(self.queue) if kept is not None and not kept >> k & 1]
        for names in self.queue:
            if names not in left:
                self.apply(self.dur, names)
        self.queue = left if self.repeatable else []
        if kept is not None:
            raise FlushError

    def flush_data(self, inode):
        kept = self.fault()
        if inode.dirty and (kept is None or kept & 1):
            inode.disk = inode.cache
        inode.dirty = False
        if kept is not None:
            raise FlushError

    def write(self, inode, data, part=None):
        assert inode.owner in ("engine", "app"), "a foreign file was written"
        inode.cache = data if part is None else inode.cache[:part] + data + inode.cache[part + 1:]
        inode.dirty, self.writes = True, self.writes + 1

    def power_loss(self, kept):
        for k, names in enumerate(self.queue):
            if kept >> k & 1:
                self.apply(self.dur, names)
        self.queue, self.vis = [], dict(self.dur)
        for i in self.vis.values():
            i.cache, i.dirty = i.disk, False

    def foreign(self, name, data=("foreign",)):
        """Another program puts a durable file under this name, replacing whatever was there."""
        self.vis.pop(name, None)
        self.vis[name] = self.dur[name] = self.intruded = self.new("foreign", data)
        self.queue = [{k: v for k, v in names.items() if k != name} for names in self.queue]


def supported(how, strong=True, private=True, repeatable=True, quiet=True):
    """May the engine itself guarantee the result with this adapter? `private` is the exclusive-use contract."""
    return bool(private and quiet and (how == "inplace" or repeatable and (how != "rename" or strong)))


def new_record():
    return {"phase": "NEW", "intent": None, "tries": 0, "stage": None, "id": None, "copy": None, "final": "final",
            "extra": [], "report": set(), "COMPLETE": False, "note": None, "closed": False, "size": 0}


def flush_until_done(fs, redo=None, inode=None):
    """Names: with a repeatable flush the flush is enough. Payload: the checked bytes are written again first."""
    while True:
        try:
            fs.flush_names() if inode is None else fs.flush_data(inode)
            return
        except FlushError:
            yield
            if inode is not None and redo is not None:
                fs.write(inode, *redo)


def make_private(rec, fs):
    """Create one engine-owned file. The name is committed first; an existing file is never deleted or reused.
    Nothing is written to it before its identity is committed, so a file left by an intent is empty."""
    while True:
        name = f"tmp{rec['tries']}"
        rec["tries"] += 1
        rec["intent"] = name
        yield
        inode = fs.new("engine")
        try:
            fs.put(name, inode)
        except Exists:
            yield
            rec["intent"] = None
            continue
        yield
        yield from flush_until_done(fs)
        return name, inode


def resolve_intent(rec, fs):
    """After a stop between recording a name and recording the file's identity."""
    name = rec["intent"]
    if name is None:
        return
    if name in fs.vis and fs.vis[name].cache:
        rec["report"].add(name)  # not empty, so it is not what this intent created
    else:
        yield from remove(rec, fs, name)
    rec["intent"] = None
    yield


def remove(rec, fs, name):
    if name in fs.vis:
        fs.unlink(name)
        yield
    yield from flush_until_done(fs)


def whose(rec, fs):
    """Is the final name the recorded file? Content never answers this. It is asked again before every use."""
    inode, stage = fs.vis.get(rec["final"]), fs.vis.get(rec["stage"])
    if inode is None:
        return "absent"
    if fs.strong:
        return "ours" if fs.ident(inode) == rec["id"] else "other"
    if stage is not None:
        return "ours" if inode is stage else "other"  # both names exist now and can be compared
    return "unknown"


def engine(rec, fs, how, cancel=False, spare=False, discard=False):
    """One incarnation, resumed from the durable record `rec`. Each yield is a possible stop.
    how: link | rename | copy (staged elsewhere first, then linked). In-place output is inplace() below.
    cancel: False, "early", True (before publishing), "late" (once the final name is visible) or "force" (when a flush
    keeps failing). discard: the application explicitly gives up what the engine kept."""
    if fs.offline:
        if cancel and rec["phase"] == "PUBLISHING":
            rec.update(phase="ABANDONED", note="output may exist")
        return
    if rec["phase"] in ("NEW", "RECEIVING"):
        yield from resolve_intent(rec, fs)
    if rec["phase"] == "NEW":
        name, inode = yield from make_private(rec, fs)
        rec.update(phase="RECEIVING", stage=name, id=fs.ident(inode), intent=None)
        yield
    if rec["phase"] == "RECEIVING":
        if rec["stage"] not in fs.vis:
            rec.update(phase="FAILED", note="staging lost")
        elif cancel == "early":
            rec["phase"] = "ABANDONED"
        else:
            inode = fs.vis[rec["stage"]]
            fs.write(inode, OBJECT)
            yield
            yield from flush_until_done(fs, (OBJECT,), inode)
            yield
            if how == "copy":  # a second recorded private file; the hash covers the flushed copy
                if rec["copy"] is None or rec["copy"] not in fs.vis:
                    name, second = yield from make_private(rec, fs)
                    rec.update(copy=name, intent=None)
                    yield
                second = fs.vis[rec["copy"]]
                fs.write(second, inode.cache)
                yield
                yield from flush_until_done(fs, (inode.cache,), second)
                rec.update(extra=[rec["stage"]], stage=rec["copy"], id=fs.ident(second), phase="PUBLISHING")
            else:
                rec["phase"] = "PUBLISHING"
        yield

    flushed = False  # by this process, with the final name visible: an earlier flush is not on record
    while rec["phase"] == "PUBLISHING":
        stage, final = rec["stage"] in fs.vis, whose(rec, fs)
        if final == "ours":
            if flushed:
                rec["phase"] = "VERIFIED"
                yield
                break
            if cancel == "force":
                try:
                    fs.flush_names()
                except FlushError:
                    rec.update(phase="ABANDONED", note="output exists, not confirmed durable")
                    yield
                    break
            else:
                yield from flush_until_done(fs)
            flushed = True
            yield
        elif cancel in (True, "late"):
            certain = final == "other" or final == "absent" and stage
            rec.update(phase="ABANDONED", note=None if certain else "output may exist")
            yield
        elif final == "unknown":
            rec["note"] = "ownership unknown"  # pause: neither adopted nor touched
            return
        elif final == "other":
            if not spare or rec["final"] != "final":
                rec["note"] = "name conflict"
                return
            rec["final"] = "final2"  # committed before it is used
            yield
        elif stage:
            flushed = False
            try:
                fs.rename(rec["stage"], rec["final"]) if how == "rename" else fs.put(rec["final"], fs.vis[rec["stage"]])
            except Exists:
                pass  # somebody was faster; look again
            yield
        else:
            rec.update(phase="FAILED", note="output lost")
            yield
    if rec["phase"] == "VERIFIED" and not rec["COMPLETE"]:
        rec["COMPLETE"] = True
        yield
    if rec["phase"] in ("VERIFIED", "ABANDONED", "FAILED") and (discard or not rec["closed"]):
        # Copies on other volumes go first: the last private name is what the final name is compared with.
        copies = rec["extra"] + [n for n in (rec["copy"], rec["stage"]) if n and n not in rec["extra"]]
        for name in dict.fromkeys(copies):
            if name not in fs.vis:
                yield from flush_until_done(fs)  # a removal that is not on record may still return
                continue
            safe = whose(rec, fs) == "ours" if rec["phase"] == "VERIFIED" else rec["phase"] == "ABANDONED" and not rec["note"]
            if safe or discard:
                yield from remove(rec, fs, name)
                rec["report"].discard(name)
            else:
                rec["report"].add(name)  # kept and charged until the application decides
        rec["closed"] = True
        yield


def drive(fs, rec, run, script):
    """Stops at the given steps, each a process death or a power loss, then two undisturbed incarnations."""
    for stop, kind in script + ((None, None), (None, 0), (None, 0)):
        for step, _ in enumerate(run(), 1):
            if step == stop:
                break
            assert step < 300, "no end"
        if kind is not None:
            fs.power_loss(kind)
        yield


def trace(script, failing, how, strong, repeatable=True, foreign=(), intruder=None, usurp=None, **options):
    """Run one schedule of stops and failed flushes, then lose power, then finish without faults."""
    fs, rec = FS(strong, failing, repeatable, intruder), new_record()
    for name in foreign:
        fs.foreign(name)

    def run():
        nonlocal usurp
        for _ in engine(rec, fs, how, **options):
            if usurp and rec["phase"] == usurp[0]:
                fs.foreign(*usurp[1:])
                usurp = None
            yield
    for _ in drive(fs, rec, run, script):
        target = fs.vis.get(rec["final"])
        if rec["COMPLETE"] and not fs.intruded and not (target and target.cache == OBJECT):
            return "LOST", rec, fs
    if fs.intruded:
        assert fs.intruded in fs.vis.values(), "a foreign file was removed"
        assert not any(i is fs.intruded for n, i in fs.vis.items() if n not in foreign + ("final", "final2")), "or moved"
    left = {n for n, i in fs.dur.items() if i.owner == "engine" and n != rec["final"]}
    if rec["phase"] in ("VERIFIED", "ABANDONED", "FAILED"):
        assert left <= rec["report"], f"unreported leftover {left}"
        if rec["phase"] == "ABANDONED" and not rec["note"]:
            assert not any(i.owner == "engine" for i in fs.dur.values()), "claimed no output"
    return rec["phase"], rec, fs


CAPABLE = [("link", 0), ("link", 1), ("rename", 1), ("copy", 1), ("copy", 0)]
STOPS = [(s, k) for s in range(1, 19) for k in (None, 0, 1, 2)]
FAILS = [{}] + [{c: m} for c in range(1, 8) for m in (0, 1)] + [{a: 0, a + 1: 0} for a in range(1, 6)]


def publish():
    """Every method and capability set against stops, power losses and failed flushes."""
    assert all(supported(how, strong) for how, strong in CAPABLE) and not supported("rename", False)
    assert not supported("link", repeatable=False) and not supported("link", private=False) and not supported("link", quiet=False)
    # Why a repeatable name flush is required: without it one failed flush loses a file that was reported complete.
    assert trace((), {3: 0}, "link", 1, repeatable=False)[0] == "LOST"
    assert trace((), {3: 0}, "link", 1)[0] == trace((), {2: 0}, "link", 1)[0] == "VERIFIED"
    # Why rename needs a strong identity: after an ordinary stop nothing is left to compare the final name with.
    assert any(trace(((s, None),), {}, "rename", 0)[1]["note"] == "ownership unknown" for s in range(1, 12))

    runs = 0
    for how, strong in CAPABLE:
        for cancel in (False, "early", True, "late", "force"):
            done = {"VERIFIED"} | ({"ABANDONED"} if cancel else set())
            pairs = [(a, b) for a in STOPS[::3] for b in STOPS[1::3]]
            for script in [()] + [(a,) for a in STOPS] + pairs:
                for failing in FAILS if len(script) < 2 else FAILS[:9:2]:
                    end, rec, _ = trace(script, failing, how, strong, cancel=cancel)
                    assert end in done, (end, how, script, failing)
                    runs += 1
            for script in itertools.product(STOPS[4::4], STOPS[1::9], STOPS[1::9]):  # three stops, the middle ones thinned
                assert trace(script, {}, how, strong, cancel=cancel)[0] in done, (how, script)
                runs += 1
    return f"{runs:,} traces with stops, power loss and failed flushes lose no completed file"


def foreign():
    """Other programs' files: already there, arriving in a phase, or replacing a name between a check and an action."""
    # The review's trace: a file with identical bytes and a reused number takes the final name while PUBLISHING.
    end, rec, fs = trace((), {}, "rename", 0, usurp=("PUBLISHING", "final", OBJECT))
    assert end == "PUBLISHING" and fs.vis["final"] is fs.intruded, "equal bytes are not ownership"
    runs = last = gap = 0
    for how, strong in CAPABLE:
        for script in [()] + [(a,) for a in STOPS]:
            for failing in FAILS[:6]:
                end, rec, _ = trace(script, failing, how, strong, foreign=("final",))
                assert end == "PUBLISHING" and rec["note"] == "name conflict"
                end, rec, _ = trace(script, failing, how, strong, foreign=("final",), spare=True)
                assert end == "VERIFIED" and rec["final"] == "final2"
                for data in (("foreign",), OBJECT):
                    schedules = [dict(usurp=(p, "final", data)) for p in ("RECEIVING", "PUBLISHING", "VERIFIED")]
                    if not failing:
                        schedules += [dict(intruder=(n, "final", data)) for n in range(1, 9)]
                    for schedule in schedules:
                        end, rec, fs = trace(script, failing, how, strong, **schedule)
                        assert end in ("VERIFIED", "PUBLISHING")
                        last += bool(end == "VERIFIED" and rec["report"])  # foreign at cleanup: private copies stay
                        # Replaced after the last check, just before the removal: the same as a moment after it.
                        gap += bool(end == "VERIFIED" and "intruder" in schedule and fs.intruded and not rec["report"])
                        assert not rec["report"] - set(fs.dur), "reported, but gone"
                        runs += 1
                runs += 2
    # A file that is already there under a staging name is neither used nor deleted, wherever the engine stops.
    for script in [()] + [(a,) for a in STOPS]:
        fs, rec = FS(True, {}), new_record()
        fs.vis["tmp0"] = fs.dur["tmp0"] = other = fs.new("foreign", ("older",))
        for _ in drive(fs, rec, lambda: engine(rec, fs, "link"), script):
            pass
        assert rec["phase"] == "VERIFIED" and fs.dur["tmp0"] is other
        runs += 1
    assert last, "the last-copy rule was never needed"
    return (f"{runs:,} intruder traces: none moved, replaced or deleted; {last:,} kept a private copy; "
            f"{gap:,} replaced the output after the last check")


def names():
    """Every combination of the two names in PUBLISHING, unreadable storage, cancellation, and the surviving copies."""
    result = {}
    for stage, final, strong in itertools.product((True, False), ("ours", "absent", "other"), (True, False)):
        fs, rec = FS(strong, {}), new_record()
        own = fs.new("engine", OBJECT)
        rec.update(phase="PUBLISHING", stage="tmp0", id=fs.ident(own), tries=1)
        if stage:
            fs.vis["tmp0"] = fs.dur["tmp0"] = own
        if final == "ours":
            fs.vis["final"] = fs.dur["final"] = own
        elif final == "other":
            fs.foreign("final", OBJECT)
        start = set(fs.vis.items())
        list(engine(rec, fs, "link"))
        result[stage, final, strong] = rec["note"] or rec["phase"]
        if rec["phase"] != "VERIFIED":
            assert set(fs.vis.items()) == start and not rec["COMPLETE"], "a pause or failure changes nothing"
        else:
            assert fs.dur["final"] is own
    for strong in (True, False):
        assert result[True, "ours", strong] == result[True, "absent", strong] == "VERIFIED"
        assert result[True, "other", strong] == "name conflict" and result[False, "absent", strong] == "output lost"
    assert result[False, "ours", True] == "VERIFIED" and result[False, "other", True] == "name conflict"
    assert result[False, "ours", False] == result[False, "other", False] == "ownership unknown"

    # Cancelling claims "no output" only when that is certain, and otherwise deletes nothing.
    for stage, final, certain in ((True, "absent", True), (True, "other", True), (False, "absent", False), (False, "other", False)):
        fs, rec = FS(False, {}), new_record()
        own = fs.new("engine", OBJECT)
        rec.update(phase="PUBLISHING", stage="tmp0", id=fs.ident(own), tries=1)
        if stage:
            fs.vis["tmp0"] = fs.dur["tmp0"] = own
        if final == "other":
            fs.foreign("final")
        list(engine(rec, fs, "link", cancel=True))
        assert (rec["phase"], rec["note"]) == ("ABANDONED", None if certain else "output may exist")
        assert "tmp0" not in fs.vis and ("final" in fs.vis) == (final == "other")

    # A failure deletes nothing: the copy on the other volume stays when the output cannot be found any more.
    fs, rec = FS(True, {}), new_record()
    for _ in engine(rec, fs, "copy"):
        if rec["phase"] == "PUBLISHING":
            break
    fs.vis.pop("tmp1"), fs.dur.pop("tmp1")
    list(engine(rec, fs, "copy"))
    assert (rec["phase"], rec["report"]) == ("FAILED", {"tmp0"}) and fs.dur["tmp0"].disk == OBJECT
    list(engine(rec, fs, "copy", discard=True))
    assert not fs.dur and not rec["report"]

    # Cancel while the volume cannot be read: it ends and claims nothing. The private copy stays until it is given up.
    for shown in (False, True):
        fs, rec = FS(True, {}), new_record()
        own = fs.new("engine", OBJECT)
        rec.update(phase="PUBLISHING", stage="tmp0", id=fs.ident(own), tries=1)
        fs.vis["tmp0"] = fs.dur["tmp0"] = own
        if shown:
            fs.vis["final"] = fs.dur["final"] = own
        fs.offline = True
        list(engine(rec, fs, "link"))
        assert rec["phase"] == "PUBLISHING", "without a cancel it waits"
        list(engine(rec, fs, "link", cancel=True))
        assert (rec["phase"], rec["note"], rec["COMPLETE"], rec["closed"]) == ("ABANDONED", "output may exist", False, False)
        fs.offline = False
        list(engine(rec, fs, "link"))
        assert "tmp0" in fs.dur and rec["report"] == {"tmp0"}, "an uncertain outcome deletes nothing"
        list(engine(rec, fs, "link", discard=True))
        assert "tmp0" not in fs.dur and not rec["report"] and ("final" in fs.dur) == shown

    # After VERIFIED the output is taken away. Every surviving private copy stays, on either volume (the review's trace).
    for lost in (("final",), ("final", "tmp1")):
        fs, rec = FS(True, {}), new_record()
        for _ in engine(rec, fs, "copy"):
            if rec["phase"] == "VERIFIED":
                break
        for name in lost:
            fs.vis.pop(name), fs.dur.pop(name)
        list(engine(rec, fs, "copy"))
        kept = {"tmp0", "tmp1"} - set(lost)
        assert rec["report"] == kept <= set(fs.dur), (lost, rec["report"])
    return "12 name combinations, unreadable storage with and without cancel, surviving copies kept on both volumes"


# --- In-place output (section 5.4) ------------------------------------------------------------------------------
HEAD, BLANK, TAIL = "head", "blank", "tail"


def inplace(rec, fs):
    """The application supplied part 1 of a longer file under the exclusive-use contract. The engine opens it once per
    incarnation, checks what it opened, and uses only that handle."""
    handle = fs.vis.get("final")
    if rec["phase"] == "NEW":
        rec.update(phase="RECEIVING", id=fs.ident(handle), size=len(handle.cache))
        yield
    if rec["phase"] not in ("RECEIVING", "PUBLISHING"):
        return
    if handle is None or fs.ident(handle) != rec["id"] or len(handle.cache) != rec["size"]:
        rec.update(phase="FAILED", note="binding lost")  # nothing was written
        yield
        return
    replay = rec["phase"] == "PUBLISHING"
    if rec["phase"] == "RECEIVING":
        fs.write(handle, OBJECT, 1)
        yield
        yield from flush_until_done(fs, (OBJECT, 1), handle)
        yield
        rec["phase"] = "PUBLISHING"
        yield
    named = fs.vis.get("final")
    if named is not handle or len(named.cache) != rec["size"]:  # an open file can be compared whatever its identity
        rec.update(phase="FAILED", note="binding lost")
    elif replay and not fs.strong and handle.cache[1:2] != OBJECT:
        rec.update(phase="FAILED", note="output damaged")
    else:
        rec.update(phase="VERIFIED", COMPLETE=True)
    yield


def in_place():
    fresh, runs, ends = (HEAD, BLANK, TAIL), 0, {}
    others = {"different": (HEAD, "different", TAIL), "same bytes": (HEAD, "object", TAIL), "moved": ("object", HEAD, TAIL),
              "short": (HEAD,), "gone": None}

    def swap(fs, change):
        del fs.vis["final"], fs.dur["final"]
        if others[change]:
            fs.foreign("final", others[change])
    scripts = [()] + [(a,) for a in STOPS] + [(a, b) for a in STOPS[:20:3] for b in STOPS[1:20:3]]
    for strong, script, failing in itertools.product((True, False), scripts, FAILS[:4]):
        for change, phase in [(None, None)] + list(itertools.product(others, ("RECEIVING", "PUBLISHING"))):
            if change and phase == "RECEIVING" and not strong and len(others[change] or ()) == 3:
                continue  # a broken contract that a weak identity cannot show: the documented limit
            fs, rec, swapped = FS(strong, failing), new_record(), False
            fs.vis["final"] = fs.dur["final"] = own = fs.new("app", fresh)
            for _ in drive(fs, rec, lambda: inplace(rec, fs), script):
                if change and not swapped and rec["phase"] == phase:  # between two incarnations
                    swap(fs, change)
                    swapped = True
            assert own.cache[0::2] == (HEAD, TAIL), "bytes outside the range were changed"
            if not swapped:
                assert rec["phase"] == "VERIFIED" and own.disk == (HEAD, "object", TAIL), (script, failing)
            elif strong or change != "same bytes":
                assert rec["phase"] == "FAILED" and not rec["COMPLETE"], (strong, change)
            ends[rec["phase"]] = ends.get(rec["phase"], 0) + 1
            runs += 1

    # Replaced while the engine has the file open: it goes on writing to its own handle, then sees that the name moved.
    for strong, change, stop in itertools.product((True, False), others, range(2, 5)):
        fs, rec = FS(strong, {}), new_record()
        fs.vis["final"] = fs.dur["final"] = fs.new("app", fresh)
        for step, _ in enumerate(inplace(rec, fs), 1):
            if step == stop:
                swap(fs, change)
        assert rec["phase"] == "FAILED" and not rec["COMPLETE"], (strong, change, stop)
        runs += 1

    # The review's trace, with each identity strength: replaced while PUBLISHING, then resumed.
    for strong, change in itertools.product((True, False), others):
        fs, rec = FS(strong, {}), new_record()
        fs.vis["final"] = fs.dur["final"] = fs.new("app", fresh)
        for _ in inplace(rec, fs):
            if rec["phase"] == "PUBLISHING":
                break
        swap(fs, change)
        before = fs.writes
        list(inplace(rec, fs))
        accepted = change == "same bytes" and not strong  # breaks the contract, but the bytes are the verified ones
        assert (rec["phase"] == "VERIFIED") == accepted and fs.writes == before, (strong, change, rec)
    return f"{runs:,} traces on a range inside a longer file; replaced, moved, short or missing files are never completed"


# --- Which stored bytes a write can put in doubt (sections 5.1 and 6.4) ------------------------------------------
def affected(offset, count, unit, length, chunk):
    """Chunks that share a damage unit with the written range."""
    start = offset // unit * unit
    end = min(length, -(-(offset + count) // unit) * unit)
    return range(start // chunk, (end - 1) // chunk + 1)


def ranges():
    """Exact comparison with a byte-by-byte count, and evidence that names only the written chunk."""
    cases = short = 0
    for length, chunk, unit in itertools.product(range(1, 40), range(1, 9), range(1, 10)):
        for i in range(-(-length // chunk)):
            offset, count = i * chunk, min(chunk, length - i * chunk)
            units = {b // unit for b in range(offset, offset + count)}
            brute = sorted({b // chunk for b in range(length) if b // unit in units})
            assert list(affected(offset, count, unit, length, chunk)) == brute
            short += brute != [i]
            cases += 1
    assert list(affected(196021, 196021, 4096, 10**6, 196021)) == [0, 1, 2], "a real chunk size reaches both neighbours"
    return f"{cases:,} writes; in {short:,} the written chunk alone would have hidden a neighbour"


# --- Application hand-over (section 5.6) ------------------------------------------------------------------------
def handover():
    """Every interleaving of engine, application and messages, by exhaustive search of a small state machine.

    app: none | holding (copied or renamed, not yet durable and recorded) | lost track (the file is there after a restart,
    but nothing records why) | durable (file and reference). ask: after a restart the engine needs an answer first.
    Edges marked as faults are stops, losses, failed commits, second thoughts and cancellations."""
    names = ("phase", "copy", "app", "known", "wire", "sender", "lives", "late", "ask")

    def explore(durable_engine=True, ask_first=True, by_rename=False, hasty=False, eager=False):
        start = ("PUBLISHING", True, "none", False, False, "OFFERED", 2, None, False)
        seen, todo, edges = {start}, deque([start]), {}
        while todo:
            state = todo.popleft()
            phase, copy, app, known, wire, sender, lives, late, ask = state
            out = []

            def go(fault=False, **kw):
                out.append((fault, tuple(kw.get(k, v) for k, v in zip(names, state))))
            if phase == "PUBLISHING":
                if not ask and app == "none" and copy:         # offered, perhaps again: taking is repeatable
                    go(app="holding", copy=not by_rename)
                if ask and (app == "none" or hasty and app == "lost track"):  # No. Hasty: before looking for the file
                    go(ask=False) if copy else go(phase="FAILED", ask=False)
                # Only a certain "nothing was taken", or a durable copy, lets the engine delete its own.
                certain = eager or app == "durable" or app == "none" and not ask
                go(True, phase="ABANDONED", copy=copy and not certain, late=None if certain else "may be held")
            if app == "lost track":                            # the answer is "pending" until the application has looked
                go(app="durable")
            if app == "holding":
                go(app="durable")                              # file flushed, reference recorded
                go(True)                                       # its own commit failed: it still holds the file and retries
            if app in ("lost track", "holding") and not by_rename:
                go(True, app="none")                           # it drops its own copy
            if app == "durable" and not known:
                if phase == "PUBLISHING":
                    go(phase="VERIFIED", known=True, ask=False)
                elif phase in ("ABANDONED", "FAILED"):
                    go(known=True, late="too late")            # nothing changes; the sender was not told
                else:
                    go(known=True, late="unknown" if phase == "GONE" else late)
            if phase == "VERIFIED":
                go(sender == "SENT_COMPLETE", wire=True)       # COMPLETE, retried
            if wire:
                go(True, wire=False)                           # lost
                go(wire=False, sender="SENT_COMPLETE")
            if sender == "SENT_COMPLETE" and phase == "VERIFIED":
                go(phase="CONFIRMED")                          # its ACK arrived
            if lives:                                          # both processes stop; power may be lost
                for a, c in {"holding": (("none", copy or by_rename), ("lost track", copy))}.get(app, ((app, copy),)):
                    if not durable_engine:
                        go(True, phase="GONE", copy=False, app=a, lives=lives - 1, known=False)
                    elif phase == "PUBLISHING" and not c and not ask_first:
                        go(True, phase="FAILED", app=a, copy=c, lives=lives - 1)  # looks at its own copy first
                    else:
                        waits = phase == "PUBLISHING"
                        go(True, app=a, copy=c, lives=lives - 1, known=known and not waits, ask=waits)
            edges[state] = out
            for _, s in out:
                if s not in seen:
                    seen.add(s)
                    todo.append(s)
        return seen, edges

    def can_reach(edges, goal):
        back, good = {}, {s for s in edges if goal(s)}
        for s, out in edges.items():
            for _, t in out:
                back.setdefault(t, []).append(s)
        todo = list(good)
        while todo:
            for s in back.get(todo.pop(), ()):
                if s not in good:
                    good.add(s)
                    todo.append(s)
        return good

    def early_deletes(edges):
        """The engine drops its copy while the application may still be taking it."""
        return sum(s[1] and not t[1] and t[0] == "ABANDONED" and (s[2] in ("holding", "lost track") or s[8] and s[2] == "none")
                   for s, out in edges.items() for _, t in out)

    total = 0
    for by_rename in (False, True):
        seen, edges = explore(by_rename=by_rename)
        total += len(seen)
        for phase, copy, app, known, wire, sender, lives, late, ask in seen:
            if wire or sender == "SENT_COMPLETE" or phase in ("VERIFIED", "CONFIRMED"):
                assert app == "durable", "COMPLETE without a durable copy at the application"
            assert phase not in ("FAILED", "GONE") and (late is None or phase == "ABANDONED")
        assert not early_deletes(edges)
        # A path to an end exists from every state. That alone says nothing about schedules.
        assert can_reach(edges, lambda s: s[0] in ("CONFIRMED", "ABANDONED")) == seen, "a state from which nothing can finish"
        verified = {s for s in seen if s[0] == "VERIFIED"}
        assert verified <= can_reach(edges, lambda s: s[0] == "CONFIRMED"), "a lost COMPLETE can always be repeated"
        # Schedules: without further faults there is no cycle, and every dead end is an end. So each one finishes.
        calm = {s: {t for fault, t in out if not fault and t != s} for s, out in edges.items()}
        waiting = {s: 0 for s in calm}
        for out in calm.values():
            for t in out:
                waiting[t] += 1
        todo, sorted_out = [s for s in calm if not waiting[s]], 0
        while todo:
            s = todo.pop()
            sorted_out += 1
            for t in calm[s]:
                waiting[t] -= 1
                if not waiting[t]:
                    todo.append(t)
        assert sorted_out == len(calm), "a fault-free schedule that never ends"
        assert all(s[0] in ("CONFIRMED", "ABANDONED") for s in seen if not calm[s]), "a fault-free dead end"
    for wrong in ({"ask_first": False}, {"hasty": True}):
        seen, _ = explore(by_rename=True, **wrong)
        assert any(s[0] == "FAILED" and s[2] != "none" for s in seen), "this rule should fail an object that is held"
    assert early_deletes(explore(eager=True)[1])
    seen, _ = explore(durable_engine=False)
    assert any(s[0] == "GONE" and s[2] == "durable" and s[5] == "OFFERED" for s in seen), \
        "a volatile engine forgets a finished transfer; the text must say so"
    assert all(s[2] == "durable" for s in seen if s[4] or s[5] == "SENT_COMPLETE"), "but it never lies"
    return f"{total} states: COMPLETE only for a durable copy; every fault-free schedule ends; volatile mode can forget, never lie"


# --- Progress records (section 6) -------------------------------------------------------------------------------
def records():
    """Two chunks, a journal that only adds, and checkpoints. Appends can fail and still reach the disk; the newest
    header or one of its progress segments can be damaged. Oracle: a chunk reported valid has good bytes."""
    CHUNK_OPS = [(op, i, how) for op in ("receive",) for i in (0, 1)
                 for how in ("ok", "torn", "unclear-absent", "unclear-present")]
    OPS = CHUNK_OPS + [("damage", 0, ""), ("fold", 0, ""), ("fold", 0, "unclear")]

    def run(script, broken, rule):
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
        base = newest
        if broken == "header" and newest > 1:
            if rule != "silent-fallback":
                return "refused", set(), set(), data                   # authority() shows why nothing older will do
            base = newest - 1
        if base not in gens:
            return "refused", set(), set(), data
        # Sequence numbers are not needed for safety: lose any one record and apply the rest backwards.
        for lost in range(-1, len(journal)) if rule == "corrected" else (-1,):
            v, u = map(set, gens[base])
            if broken == "segment":                                    # the header is intact: only progress is lost
                v, u = set(), {0, 1}
                break
            for k, (g, i) in reversed(list(enumerate(journal))):
                if g == base and k != lost:
                    v.add(i)
                    u.discard(i)
            if any(data[i] != "good" for i in v):
                break
        return "restored", v, u, data

    bad, traces = {}, 0
    for script in itertools.product(OPS, repeat=4):
        for broken in ("", "header", "segment"):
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


# --- Lifecycle authority (section 6.1) ----------------------------------------------------------------------------
def authority():
    """Lifecycle decisions against unclear commits, a damaged header and stops at every point, also while an unclear
    commit is being settled. Exhaustive search. A header is (phase, recovery list, offered, reservation held).

    memory: what the running engine acts on, None when stopped or closed. owed: a decision whose commit is unclear.
    Rules: corrected | older (e50c85c: start again from the older checkpoint) | forget (an unclear commit did not happen)."""
    first = ("WAIT_RECOVERY", None, False, True)

    def decisions(h):
        phase, ident, offered, charged = h
        if phase == "WAIT_RECOVERY":
            yield from (("REPAIR", x, False, True) for x in "AB")
        if phase == "REPAIR":
            yield ("PUBLISHING", ident, False, True)
            yield ("FAILED", ident, False, True)                       # a different valid list arrived
        if phase == "PUBLISHING":
            yield ("PUBLISHING", ident, True, True) if not offered else ("VERIFIED", ident, True, True)
        if phase in ("WAIT_RECOVERY", "REPAIR", "PUBLISHING"):
            yield ("ABANDONED", ident, offered, True)
        elif charged:
            yield (phase, ident, offered, False)                       # cleanup finished: the reservation is returned

    ENDED = ("VERIFIED", "ABANDONED", "FAILED", "SET ASIDE")

    def explore(rule):
        # (newest header, older header, readable, memory, owed, refused, history) with history = (list, ended, offered)
        # as far as the engine has ever acknowledged them.
        start = (first, first, True, first, None, False, (None, None, False))
        seen, todo, bad = {start}, deque([start]), {}

        def blame(what):
            bad[what] = bad.get(what, 0) + 1

        def acknowledge(history, h):
            return history[0] or h[1], history[1] or (h[0] if h[0] in ENDED else None), history[2] or h[2]

        while todo:
            new, old, readable, memory, owed, refused, history = todo.popleft()
            out = []

            def commit(h):
                if history[0] and h[1] != history[0]:
                    blame("another recovery list")
                if history[1] and h[0] != history[1]:
                    blame("a finished transfer continues")
                if history[2] and not h[2]:
                    blame("an offer is forgotten")
                if owed and h != owed:
                    blame("an unclear decision is dropped")
                out.append((h, new, True, h, None, False, acknowledge(history, h)))
                for disk in ((new, old), (h, new)):                    # an error, or a stop: written or not
                    running = memory if rule == "forget" else None
                    out.append((*disk, True, running, h, False, history))
                    out.append((*disk, True, None, None, False, history))
            if memory and rule == "forget" or memory and not owed:
                for h in decisions(memory):
                    commit(h)
            if owed and rule != "forget":
                commit(owed)                                           # the same decision again, nothing else
            if (memory or owed) and not refused:
                out.append((new, old, readable, None, None, False, history))        # stop
            if readable and new != old and not (memory or owed or refused):
                out.append((new, old, False, None, None, False, history))           # the acknowledged header is damaged
            if not (memory or owed or refused):                        # open the store
                if readable:
                    out.append((new, old, True, new, None, False, acknowledge(history, new)))
                elif rule == "older":
                    if not old[2] and old[0] != "PUBLISHING" and old[0] not in ENDED:  # its test for "nothing published"
                        h = ("REPAIR" if old[1] else "WAIT_RECOVERY", old[1], False, True)
                        out.append((h, h, True, h, None, False, history))
                else:
                    out.append((new, old, False, None, None, True, history))
            if refused:                                                # closed until the application sets it aside
                h = ("SET ASIDE", history[0], history[2], True)
                out.append((h, h, True, h, None, False, (history[0], "SET ASIDE", history[2])))
            for s in out:
                if s not in seen:
                    seen.add(s)
                    todo.append(s)
        return seen, bad

    seen, bad = explore("corrected")
    assert not bad, bad
    assert any(s[5] for s in seen) and any(s[4] and s[4][0] == "ABANDONED" for s in seen), "the hard cases were reached"
    older, forget = explore("older")[1], explore("forget")[1]
    assert {"another recovery list", "a finished transfer continues"} <= set(older), older
    assert "an unclear decision is dropped" in forget, forget
    return f"{len(seen)} states: nothing decided is undone. The older checkpoint gives {sorted(older)}"


# --- Shared budgets (section 2) ----------------------------------------------------------------------------------
class Budget:
    """`held` is what each key occupies or may occupy. It is charged whether or not it fits. Until every context that
    shares the budget has been inventoried, nothing more is reserved for anyone: only observing and zero-cost steps."""

    def __init__(self, limits, contexts=("main",)):
        self.limits, self.held, self.waiting, self.given_up = limits, {}, set(contexts), set()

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
        if not any(more.values()):
            return True
        if self.waiting:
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

    def join(self, context):
        """A context opened later. It closes the budget again until it has been inventoried."""
        self.waiting.add(context)

    def dispose(self, key, decided):
        """The application explicitly takes over whatever is left. The engine will not touch it again."""
        if not decided:
            return False
        self.held.pop(key)
        self.given_up.add(key)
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

    # The third review's trace: hidden occupancy in the same dimension as an existing transfer's further need.
    for order in itertools.permutations(("A", "B", "reserve")):
        b, found, granted = Budget({"payload": 100}, ("A", "B")), {"A": {"a": {"payload": 10}}, "B": {"b": {"payload": 50}}}, None
        for step in order:
            if step == "reserve":
                granted = b.reserve("a", {"payload": 50})
                assert b.reserve("a", {"payload": 0}), "observing is free"
            else:
                b.inventory(step, found[step])
        assert not granted and b.used("payload") == 60, order
        assert not b.reserve("a", {"payload": 41}) and b.reserve("a", {"payload": 40}) and b.used("payload") == 100

    # Any order of restoring, two contexts, an unclear acceptance and cleanup that waits for storage.
    items = {"a": ("one", {"payload": 60, "metadata": 5}), "b": ("two", {"payload": 50, "metadata": 5}),
             "unclear": ("one", {"payload": 20, "metadata": 1}), "cleanup": ("two", {"payload": 5, "metadata": 1})}
    orders = 0
    for order in itertools.permutations([("find", "one"), ("find", "two"), ("offer", "x"), ("resume", "a"),
                                         ("resume", "b"), ("offer", "y")]):
        b, disk, resumed = Budget(limits, ("one", "two")), 135, set()  # disk: what is really there already
        for act, name in order:
            if act == "find":
                b.inventory(name, {k: v for k, (c, v) in items.items() if c == name})
            elif act == "resume":
                assert b.reserve(name, {"memory": 4}) == (not b.waiting), "even memory waits for the whole inventory"
                resumed |= {name} if not b.waiting else set()
            elif act == "offer":
                assert not b.reserve(name, {"payload": 1, "metadata": 1, "memory": 1}), "over the limit: nothing new"
        for name in {"a", "b"} - resumed:
            assert b.reserve(name, {"memory": 4}), "resuming needs only memory, and that fits"
        assert b.used("payload") == disk > limits["payload"]
        b.release("unclear", reconciled=False)
        assert b.used("payload") == disk
        b.release("unclear", reconciled=True)          # the commit turned out not to have happened; file deleted
        b.release("a", reconciled=True)
        assert b.used("payload") == 55 and b.reserve("x", {"payload": 45, "metadata": 1, "memory": 1})
        assert not b.dispose("cleanup", decided=False), "nothing is given up without the application"
        assert b.dispose("cleanup", decided=True) and "cleanup" in b.given_up
        assert b.reserve("y", {"payload": 5, "metadata": 1, "memory": 1})
        orders += 1
    # A context opened later is charged too, even though that takes the total over the limit.
    b = Budget(limits, ("one",))
    b.inventory("one", {})
    assert b.reserve("x", {"payload": 60, "metadata": 1, "memory": 1})
    b.join("late")
    assert not b.reserve("x", {"payload": 40}), "closed again, also for transfers that are already running"
    b.inventory("late", {"z": {"payload": 70}})
    assert b.used("payload") == 130 and not b.reserve("y", {"payload": 1})
    return f"190 of 100 and 110 of 100 no longer possible; {orders} restore orders over two contexts"


TESTS = {"publish": publish, "foreign": foreign, "names": names, "in_place": in_place, "ranges": ranges, "handover": handover,
         "records": records, "authority": authority, "budgets": budgets}

if __name__ == "__main__":
    for name in sys.argv[1:] or TESTS:
        print(f"check_storage {name}: ok, {TESTS[name]()}")
