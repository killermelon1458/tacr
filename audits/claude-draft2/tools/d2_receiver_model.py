#!/usr/bin/env python3
"""Randomized model of the PROPOSED Draft 2 receiver/sender (D2-DESIGN-01 direction).

A MODEL, not an implementation. Purpose: test design claims under faults.
Design choices modeled (from the proposal + reviewer recommendations under test):
  * no durable request-authorization bitmap A; DATA accepted for any missing index in
    RECEIVING (CRC) / REPAIR (CRC + recovery SHA)
  * receiver retry with no app selection = request ALL missing (~V)
  * no recovery-request flag: WAIT_RECOVERY phase alone gates RECOVERY_MANIFEST
  * repair invalidation published by ORDER (clear V bits, then commit REPAIR) and SCAN restore
    rescans all chunks  [variant 'repair_first' commits REPAIR before clearing V: expected unsafe
    for liveness, used as a negative control]
  * sender: pending bitmap + rotating cursor, control alternation, recovery list cached
    after one verifying source pass (CRC list + whole SHA compared to manifest)
Durable writes are individual steps; a crash may occur between any two of them.
Faults: loss, duplication, reordering (random delay), CRC-colliding substitution of chunk
bytes (frame CRC preserved => receiver sees valid frame), crashes of either side, unsolicited
DATA from a nonconforming sender. Fault window ends at T_FAULT; afterwards delivery is reliable.
Checks: SAFETY (VERIFIED => durable bytes == source; never VERIFIED via unverified path);
LIVENESS (CONFIRMED + SENT_COMPLETE within T_END after faults stop); request never empty in
RECEIVING/REPAIR; recovery list generated at most once per sender incarnation.
"""
import hashlib
import os
import random
import sys
import zlib  # noqa: F401  (not used for CRC; tacrlib CRC-32C is used)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tacrlib import crc32c, crc_preserving_mutation, layout_n, chunk

sha = lambda b: hashlib.sha256(b).digest()
STATS = {'repair_sha_reject': 0, 'unsolicited_accepted': 0, 'torn_neighbor': 0, 'revalidation_cleared': 0}


class Crash(Exception):
    pass


class Receiver:
    def __init__(self, man, rng, crash_p, variant, tear_p=0.0, revalidate=False):
        self.m, self.rng, self.crash_p, self.variant = man, rng, crash_p, variant
        self.tear_p, self.revalidate = tear_p, revalidate
        N = man['N']
        # durable
        self.d = dict(phase='RECEIVING', V=set(), list=None, bytes={}, verified_ok=None)
        self.out = []
        self.N = N
        self.restore()

    def dur(self, fn):
        """One durable step; crash possible BEFORE it takes effect."""
        if self.rng.random() < self.crash_p:
            raise Crash()
        fn()

    def restore(self):
        self.out = []
        self.wants_job = True
        d = getattr(self, 'd', None)
        if d is None or not self.revalidate:
            return
        for i in sorted(d['V']):
            b = d['bytes'].get(i, b'')
            if d['phase'] in ('REPAIR', 'SCAN'):
                bad = sha(b) != d['list'][i]
            elif d['phase'] in ('RECEIVING', 'WAIT_RECOVERY'):
                bad = crc32c(b) != self.m['crcs'][i]
            else:
                bad = False
            if bad:
                STATS['revalidation_cleared'] += 1
                d['V'].discard(i)     # modeled as part of the restore checkpoint

    # ---------------------------------------------------------------- jobs
    def step_job(self):
        d, N = self.d, self.N
        if d['phase'] in ('RECEIVING', 'REPAIR') and len(d['V']) == N:
            obj = b''.join(d['bytes'][i] for i in range(N))
            if sha(obj) == self.m['digest']:
                self.dur(lambda: d.update(phase='VERIFIED', verified_ok=obj == self.m['src']))
                self.out.append('COMPLETE')
            elif d['phase'] == 'RECEIVING':
                self.dur(lambda: d.update(phase='WAIT_RECOVERY'))
                self.out.append('REQUEST_RECOVERY')
            else:
                self.dur(lambda: d.update(phase='FAILED', why='repair verify'))
        elif d['phase'] == 'SCAN':
            lst = d['list']
            bad = [i for i in range(N) if sha(d['bytes'].get(i, b'')) != lst[i]]
            for i in bad:
                if crc32c(d['bytes'][i]) != self.m['crcs'][i] and sha(d['bytes'][i]) == lst[i]:
                    self.dur(lambda: d.update(phase='FAILED', why='inconsistency'))
                    return
            if not bad:
                # all chunk SHAs match but whole failed earlier: single repair-verify pass
                self.dur(lambda: d.update(phase='REPAIR'))
                return
            if self.variant == 'repair_first':
                self.dur(lambda: d.update(phase='REPAIR'))
                for i in bad:
                    self.dur(lambda i=i: d['V'].discard(i))
            else:
                for i in bad:
                    self.dur(lambda i=i: d['V'].discard(i))
                self.dur(lambda: d.update(phase='REPAIR'))
            self.out.append(('REQUEST_DATA', frozenset(set(range(N)) - d['V'])))

    # ---------------------------------------------------------------- inputs
    def on(self, msg):
        d, kind = self.d, (msg if isinstance(msg, str) else msg[0])
        if kind == 'DATA' and d['phase'] in ('RECEIVING', 'REPAIR'):
            i, b = msg[1], msg[2]
            if i in d['V'] or len(b) != len(chunk(self.m['src'], self.m['C'], i)):
                return
            if crc32c(b) != self.m['crcs'][i]:
                return
            if d['phase'] == 'REPAIR' and sha(b) != d['list'][i]:
                STATS['repair_sha_reject'] += 1
                return
            if not msg[3]:
                STATS['unsolicited_accepted'] += 1
            if self.rng.random() < self.crash_p:
                if self.rng.random() < self.tear_p:
                    j = i + self.rng.choice((-1, 1))
                    if j in d['bytes'] and d['bytes'][j]:
                        nb = bytearray(d['bytes'][j]); nb[0 if j > i else -1] ^= 0x5A
                        d['bytes'][j] = bytes(nb)       # shared write unit damaged
                        STATS['torn_neighbor'] += 1
                raise Crash()
            d['bytes'][i] = b                                 # bytes durable first
            self.dur(lambda: d['V'].add(i))                   # then V
        elif kind == 'RECOVERY_MANIFEST' and d['phase'] == 'WAIT_RECOVERY':
            self.dur(lambda: d.update(list=msg[1]))           # list durable, then phase
            self.dur(lambda: d.update(phase='SCAN'))
        elif kind == 'ACK' and d['phase'] == 'VERIFIED':
            self.dur(lambda: d.update(phase='CONFIRMED'))
        elif kind == 'MANIFEST' and d['phase'] == 'VERIFIED':
            self.out.append('COMPLETE')

    def retry(self):
        d, N = self.d, self.N
        if d['phase'] in ('RECEIVING', 'REPAIR'):
            missing = frozenset(set(range(N)) - d['V'])
            if missing:
                self.out.append(('REQUEST_DATA', missing))
            else:
                self.wants_job = True
        elif d['phase'] == 'WAIT_RECOVERY':
            self.out.append('REQUEST_RECOVERY')
        elif d['phase'] == 'VERIFIED':
            self.out.append('COMPLETE')


class Sender:
    def __init__(self, man, rng, crash_p, rogue_p):
        self.m, self.rng, self.crash_p, self.rogue_p = man, rng, crash_p, rogue_p
        self.d = dict(phase='OFFERED')
        self.list_passes_total = 0
        self.restore()

    def restore(self):
        self.pend, self.cur, self.ctl, self.last_ctl = set(), 0, [], False
        self.cache = None
        self.passes_this_inc = 0

    def on(self, msg):
        if self.d['phase'] == 'OFFERED':
            if msg[0] == 'REQUEST_DATA':
                self.pend |= msg[1]
            elif msg == 'REQUEST_RECOVERY':
                if self.cache is None:
                    src, C, N = self.m['src'], self.m['C'], self.m['N']
                    self.passes_this_inc += 1
                    self.list_passes_total += 1
                    lst = [sha(chunk(src, C, i)) for i in range(N)]
                    assert [crc32c(chunk(src, C, i)) for i in range(N)] == self.m['crcs']
                    assert sha(src) == self.m['digest']
                    self.cache = lst
                if 'RM' not in self.ctl:
                    self.ctl.append('RM')
            elif msg == 'COMPLETE':
                if self.rng.random() < self.crash_p:
                    raise Crash()
                self.d['phase'] = 'SENT_COMPLETE'
                self.pend, self.ctl = set(), ['ACK']
        elif self.d['phase'] == 'SENT_COMPLETE' and msg == 'COMPLETE':
            if 'ACK' not in self.ctl:
                self.ctl.append('ACK')

    def retry(self):
        if self.d['phase'] == 'OFFERED' and 'MAN' not in self.ctl:
            self.ctl.append('MAN')

    def pull(self):
        if self.ctl and (not self.last_ctl or not self.pend):
            c = self.ctl.pop(0)
            self.last_ctl = True
            return {'RM': ('RECOVERY_MANIFEST', self.cache), 'ACK': 'ACK', 'MAN': 'MANIFEST'}[c]
        self.last_ctl = False
        if self.pend:
            idx = sorted(self.pend)
            i = next((j for j in idx if j >= self.cur), idx[0])
            self.pend.discard(i)
            self.cur = (i + 1) % self.m['N']
            return ('DATA', i, chunk(self.m['src'], self.m['C'], i), True)
        if self.d['phase'] == 'OFFERED' and self.rng.random() < self.rogue_p:
            i = self.rng.randrange(self.m['N'])           # nonconforming unsolicited DATA
            return ('DATA', i, chunk(self.m['src'], self.m['C'], i), False)
        return None


def run(seed, variant='ordered', crash_p=0.02, rogue_p=0.0, T_FAULT=300, T_END=3000, tear_p=0.0, revalidate=False):
    rng = random.Random(seed)
    C = rng.choice([7, 9, 16, 33])
    L = rng.randint(1, 8 * C)
    src = bytes(rng.getrandbits(8) for _ in range(L))
    N = layout_n(L, C)
    man = dict(src=src, C=C, N=N, digest=sha(src), crcs=[crc32c(chunk(src, C, i)) for i in range(N)])
    # precompute CRC-colliding variants per chunk (only chunks >= 5 bytes have a 33+ bit range)
    coll = {}
    for i in range(N):
        b = chunk(src, C, i)
        if len(b) >= 5:
            coll[i] = bytes(x ^ y for x, y in zip(b, crc_preserving_mutation(b, 0, len(b))))
    R = Receiver(man, rng, crash_p, variant, tear_p, revalidate)
    S = Sender(man, rng, crash_p, rogue_p)
    net = []   # (deliver_time, dest, msg)
    t = 0
    max_inc_passes = 0
    empty_request = False

    def send(dest, msg):
        if t < T_FAULT:
            if rng.random() < 0.2:
                return
            delay = rng.randint(1, 30)
            if msg[0] == 'DATA' and msg[1] in coll and rng.random() < 0.15:
                msg = ('DATA', msg[1], coll[msg[1]], msg[3])      # CRC-colliding corruption
            net.append((t + delay, dest, msg))
            if rng.random() < 0.1:
                net.append((t + rng.randint(1, 60), dest, msg))   # duplicate, possibly very late
        else:
            net.append((t + 1, dest, msg))

    R.out.append(('REQUEST_DATA', frozenset(range(N))))   # app's first selection after accept
    while t < T_END:
        t += 1
        faults = t < T_FAULT
        # deliveries
        due = [x for x in net if x[0] <= t]
        net[:] = [x for x in net if x[0] > t]
        rng.shuffle(due)
        for _, dest, msg in due:
            try:
                (R if dest == 'R' else S).on(msg)
            except Crash:
                (R if dest == 'R' else S).restore()
        # jobs + app actions
        try:
            R.step_job()
        except Crash:
            R.restore()
        if t % 10 == 0:
            R.retry()
            S.retry()
        if faults and rng.random() < 0.01:
            R.restore()
        if faults and rng.random() < 0.01:
            S.restore()
        # pulls (one frame each per tick)
        while R.out:
            m = R.out.pop(0)
            if isinstance(m, tuple) and m[0] == 'REQUEST_DATA' and not m[1]:
                empty_request = True
                continue
            send('S', m)
        f = S.pull()
        if f is not None:
            send('R', f)
        max_inc_passes = max(max_inc_passes, S.passes_this_inc)
        if R.d.get('verified_ok') is False:
            return dict(safe=False)
        if R.d['phase'] == 'CONFIRMED' and S.d['phase'] == 'SENT_COMPLETE':
            break
    rec_used = R.d['list'] is not None
    return dict(safe=True, done=R.d['phase'] == 'CONFIRMED' and S.d['phase'] == 'SENT_COMPLETE',
                phase=R.d['phase'], why=R.d.get('why'), rec=rec_used, t=t,
                passes=max_inc_passes, empty=empty_request)


def summary(name, runs):
    safe = sum(r['safe'] for r in runs)
    done = sum(r.get('done', False) for r in runs)
    rec = sum(r.get('rec', False) for r in runs)
    fails = {}
    for r in runs:
        if not r.get('done', False):
            k = f"{r.get('phase')}:{r.get('why')}"
            fails[k] = fails.get(k, 0) + 1
    passes = max(r.get('passes', 0) for r in runs)
    empty = sum(r.get('empty', False) for r in runs)
    return (f'{name:38} runs={len(runs)} safe={safe} complete={done} recovery_used={rec} '
            f'max_list_passes_per_incarnation={passes} empty_requests={empty} not_complete={fails}')


if __name__ == '__main__':
    K = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    lines = []
    a = [run(s) for s in range(K)]
    lines.append(summary('ordered invalidation (proposed)', a) + f' stats={dict(STATS)}')
    for k in STATS: STATS[k] = 0
    b = [run(s, rogue_p=0.05) for s in range(K)]
    lines.append(summary('ordered + nonconforming unsolicited DATA', b) + f' stats={dict(STATS)}')
    c = [run(s, variant='repair_first', crash_p=0.05) for s in range(K)]
    lines.append(summary('NEGATIVE CONTROL: REPAIR before clearing V', c))
    for k in STATS: STATS[k] = 0
    d1 = [run(s, crash_p=0.05, tear_p=1.0) for s in range(K)]
    lines.append(summary('torn neighbour writes, NO revalidation', d1) + f' stats={dict(STATS)}')
    for k in STATS: STATS[k] = 0
    d2 = [run(s, crash_p=0.05, tear_p=1.0, revalidate=True) for s in range(K)]
    lines.append(summary('torn neighbour writes, restore revalidation', d2) + f' stats={dict(STATS)}')
    print('\n'.join(lines))
    tear_ok = all(r['safe'] and r['done'] for r in d2) and all(r['safe'] for r in d1)
    print('torn writes: always safe; revalidation restores completion:', tear_ok,
          '| no-revalidation non-completions:', sum(not r.get('done', False) for r in d1))
    ok = tear_ok and all(r['safe'] and r['done'] and not r['empty'] and r['passes'] <= 1 for r in a + b)
    neg = any(not r.get('done', False) for r in c)
    print('proposed design: all safe, all complete, no empty requests, <=1 list pass/incarnation:', ok)
    print('negative control exhibits non-completion:', neg)
    sys.exit(0 if ok and neg else 1)
