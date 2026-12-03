#!/usr/bin/env python3
"""Audit simulation model of the TACR V1 sender/receiver state machines (NOT a production
implementation). Encodes the auditor's reading of STATE_MACHINE.md / STORAGE_AND_PERSISTENCE.md
with switchable policies so that suspected defects can be demonstrated and compared.

Durable vs volatile state is separated explicitly; crash() drops volatile state only.
Integrity uses real CRC-32C/SHA-256 over chunk bytes. Corruption is injected as CRC-colliding
chunk substitution (the only kind that reaches the recovery path).
"""
import random
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tacr_indep import crc32c, sha256

MAN, REQM, DATA, REQD, REQR, RECM, COMP, ACK = 'MANIFEST', 'REQUEST_MANIFEST', 'DATA', 'REQUEST_DATA', \
    'REQUEST_RECOVERY', 'RECOVERY_MANIFEST', 'COMPLETE', 'COMPLETE_ACK'


def collide(chunk: bytes) -> bytes:
    """Own GF(2) solver: change byte 0 and last 4 bytes so CRC-32C is preserved."""
    assert len(chunk) >= 5
    prefix = bytes([chunk[0] ^ 0x5A]) + chunk[1:-4]
    base = crc32c(prefix + bytes(4))
    cols = [crc32c(prefix + (1 << k).to_bytes(4, 'little')) ^ base for k in range(32)]
    target = crc32c(chunk) ^ base
    # gaussian elimination
    rows = [(cols[k], 1 << k) for k in range(32)]
    basis = {}
    for val, mask in rows:
        while val:
            p = val.bit_length() - 1
            if p not in basis:
                basis[p] = (val, mask)
                break
            val, mask = val ^ basis[p][0], mask ^ basis[p][1]
    sol = 0
    while target:
        p = target.bit_length() - 1
        target, sol = target ^ basis[p][0], sol ^ basis[p][1]
    out = prefix + sol.to_bytes(4, 'little')
    assert out != chunk and crc32c(out) == crc32c(chunk) and sha256(out) != sha256(chunk)
    return out


class Manifest:
    def __init__(self, obj, C, B):
        self.L, self.C, self.B = len(obj), C, B
        self.chunks = [obj[i:i + C] for i in range(0, len(obj), C)]
        self.N = len(self.chunks)
        self.crcs = [crc32c(x) for x in self.chunks]
        self.digest = sha256(obj)

    def key(self):
        return (self.L, self.C, self.N, self.B, self.digest, tuple(self.crcs))


class Stats(dict):
    def inc(self, k, n=1):
        self[k] = self.get(k, 0) + n


# ------------------------------------------------------------------ sender
class Sender:
    def __init__(self, obj, C, B, policy, stats):
        self.p, self.st = policy, stats
        self.src = bytearray(obj)                 # durable, immutable source
        self.m = Manifest(bytes(obj), C, B)       # durable manifest
        self.phase = 'OFFERED'                    # durable
        self.rec_cache = None                     # durable iff policy cache_recovery
        self.reset_volatile()
        self.flag_man = True                      # create completes -> schedule MANIFEST

    def reset_volatile(self):
        self.pending = set()
        self.flag_man = self.flag_rec = self.flag_ack = False
        self.cursor = 0
        if not self.p.get('cache_recovery_durable'):
            self.rec_cache = None

    def crash(self):
        self.reset_volatile()

    def retry(self):
        if self.phase == 'OFFERED':
            self.flag_man = True

    def on(self, typ, pl):
        if self.phase in ('ABANDONED', 'FAILED'):
            return
        if self.phase == 'SENT_COMPLETE':
            if typ == COMP and pl == self.m.digest:
                self.flag_ack = True
            return
        if typ == REQM:
            self.flag_man = True
        elif typ == REQD:
            self.pending |= pl
        elif typ == REQR:
            self.flag_rec = True
        elif typ == COMP and pl == self.m.digest:
            self.phase = 'SENT_COMPLETE'          # durable commit, then discard pending
            self.pending.clear()
            self.flag_man = self.flag_rec = False
            self.flag_ack = True
            self.st['sender_success_at'] = self.st.get('now')

    def pull(self):
        if self.flag_ack:
            self.flag_ack = False
            return (ACK, self.m.digest)
        if self.phase != 'OFFERED':
            return None
        if self.flag_man:
            self.flag_man = False
            return (MAN, self.m)
        if self.flag_rec:
            self.flag_rec = False
            if self.rec_cache is None:
                self.st.inc('sender_full_source_hash_passes')
                self.st.inc('sender_bytes_hashed_for_recovery', len(self.src))
                C = self.m.C
                self.rec_cache = [sha256(bytes(self.src[o:o + C])) for o in range(0, len(self.src), C)]
                if not self.p.get('cache_recovery', True) and not self.p.get('cache_recovery_durable'):
                    lst, self.rec_cache = self.rec_cache, None
                    return (RECM, lst)
            return (RECM, list(self.rec_cache))
        if self.pending:
            if self.p.get('sender_order', 'ascending') == 'ascending':
                i = min(self.pending)
            else:  # round-robin cursor
                after = [k for k in self.pending if k >= self.cursor]
                i = min(after) if after else min(self.pending)
                self.cursor = i + 1
            self.pending.discard(i)
            C = self.m.C
            b = bytes(self.src[i * C:(i + 1) * C])
            if crc32c(b) != self.m.crcs[i]:
                self.phase = 'FAILED'
                return None
            self.st.inc('data_sent')
            self.st.inc(f'data_sent_{i}')
            return (DATA, (i, b))
        return None


# ------------------------------------------------------------------ receiver
class Receiver:
    def __init__(self, policy, stats):
        self.p, self.st = policy, stats
        self.m = None                 # durable after accept
        self.phase = None             # durable: RECEIVING/WAIT_RECOVERY/SCAN_RECOVERY/REPAIR/VERIFIED/CONFIRMED/VUE/FAILED/ABANDONED
        self.store = None             # durable destination
        self.V, self.A = set(), set()  # durable
        self.rec_flag = False         # durable
        self.rec_list = None          # durable
        self.reason = None
        self.reset_volatile()

    def reset_volatile(self):
        self.out_req = set()
        self.flag_rec = self.flag_comp = False

    def crash(self):
        self.reset_volatile()
        # restore: derived jobs re-run in step()

    # --- app policy: what to request ---
    def missing(self):
        return set(range(self.m.N)) - self.V

    def app_select(self, reason):
        miss = self.missing()
        if not miss:
            return set()
        pol = self.p.get('select', 'all_missing')
        if pol == 'all_missing':
            return miss
        if pol == 'one_at_a_time':
            return {min(miss)}
        if pol == 'spec_default_retry':
            # STATE_MACHINE s3 retry matrix: "default prior requested missing only"
            return (self.A & miss) if reason == 'retry' else miss if reason == 'accept' else set()
        raise ValueError(pol)

    def request(self, sel):
        sel = set(sel) & self.missing()
        if not sel:
            return
        self.A |= sel                 # durable BEFORE handout (STORAGE 3.2)
        self.st.inc('durable_A_commits')
        self.out_req |= sel

    def retry(self):
        if self.phase in ('RECEIVING', 'REPAIR'):
            self.request(self.app_select('retry'))
        elif self.phase == 'WAIT_RECOVERY':
            self.flag_rec = True
        elif self.phase == 'VERIFIED':
            self.flag_comp = True

    def expire(self):
        if self.phase == 'VERIFIED':
            self.phase = 'VUE'
        elif self.phase in ('RECEIVING', 'WAIT_RECOVERY', 'SCAN_RECOVERY', 'REPAIR'):
            self.phase, self.reason = 'ABANDONED', 'TIMEOUT'

    def on(self, typ, pl):
        if typ == MAN:
            if self.m is None:
                if self.p.get('auto_accept', True):
                    self.m = pl
                    self.store = [None] * pl.N
                    self.phase = 'RECEIVING'
                    self.request(self.app_select('accept'))
                return
            same = pl.key() == self.m.key()
            if self.phase in ('RECEIVING', 'WAIT_RECOVERY', 'SCAN_RECOVERY', 'REPAIR'):
                if not same:
                    self.phase, self.reason = 'FAILED', 'MANIFEST_CONFLICT'
                elif self.p.get('retry_on_dup_manifest'):
                    self.retry()
            elif self.phase in ('VERIFIED', 'CONFIRMED') and same:
                self.flag_comp = True
            elif self.phase == 'VUE' and same and self.p.get('vue_answers_manifest'):
                self.flag_comp = True
            return
        if self.m is None:
            return
        if typ == DATA:
            i, b = pl
            if self.phase not in ('RECEIVING', 'REPAIR') or not 0 <= i < self.m.N:
                return
            if len(b) != len(self.m.chunks[i]):
                return
            if i in self.V:
                self.st.inc('dup_data_ignored')
                return
            if self.p.get('gate_A', True) and i not in self.A:
                self.st.inc('unrequested_dropped')
                return
            if crc32c(b) != self.m.crcs[i]:
                return
            if self.phase == 'REPAIR' and sha256(b) != self.rec_list[i]:
                self.st.inc('repair_sha_reject')
                return
            # write bytes durably, then V (crash between is modeled by 'torn' fault)
            self.store[i] = b
            if self.st.get('_tear_next'):
                self.st['_tear_next'] = False
                self.st.inc('torn_v_commit')
                return
            self.V.add(i)
        elif typ == RECM:
            if self.phase == 'WAIT_RECOVERY' and self.rec_flag:
                if len(pl) != self.m.N:
                    return
                self.rec_list = list(pl)
                self.phase = 'SCAN_RECOVERY'
            elif self.phase in ('SCAN_RECOVERY', 'REPAIR') and pl != self.rec_list:
                self.phase, self.reason = 'FAILED', 'RECOVERY_CONFLICT'
        elif typ == ACK:
            if pl == self.m.digest and self.phase in ('VERIFIED', 'VUE'):
                self.phase = 'CONFIRMED'

    def step(self):
        """Run derived local jobs (verification, scan)."""
        if self.m is None:
            return
        if self.phase == 'RECEIVING' and len(self.V) == self.m.N:
            obj = b''.join(self.store) if self.m.N else b''
            self.st.inc('receiver_full_hash_passes')
            if sha256(obj) == self.m.digest:
                self._verified(obj)
            else:
                self.phase = 'WAIT_RECOVERY'
                self.rec_flag = True       # durable together with phase (STORAGE 3.2)
                self.flag_rec = True
        elif self.phase == 'SCAN_RECOVERY':
            bad = set()
            self.st.inc('receiver_scan_passes')
            for i in range(self.m.N):
                s = sha256(self.store[i])
                if s == self.rec_list[i]:
                    if crc32c(self.store[i]) != self.m.crcs[i]:
                        self.phase, self.reason = 'FAILED', 'INTEGRITY_INCONSISTENCY'
                        return
                else:
                    bad.add(i)
            self.V -= bad
            self.A -= bad                  # atomic with REPAIR commit
            self.phase = 'REPAIR'
            self.st['invalidated'] = sorted(bad)
            if self.p.get('app_reselect_on_repair', True):
                # application notices the REPAIR transition and explicitly selects the invalidated indexes
                self.request(self.missing())
        elif self.phase == 'REPAIR' and len(self.V) == self.m.N:
            obj = b''.join(self.store)
            self.st.inc('receiver_full_hash_passes')
            if sha256(obj) == self.m.digest:
                self._verified(obj)
            else:
                self.phase, self.reason = 'FAILED', 'INTEGRITY_INCONSISTENCY'

    def _verified(self, obj):
        self.phase = 'VERIFIED'
        self.output = obj
        self.flag_comp = True
        self.st['receiver_verified_at'] = self.st.get('now')

    def pull(self):
        if self.flag_comp and self.phase == 'VERIFIED':
            self.flag_comp = False
            return (COMP, self.m.digest)
        if self.flag_comp and self.phase in ('CONFIRMED', 'VUE'):
            self.flag_comp = False
            return (COMP, self.m.digest)
        if self.flag_rec and self.phase == 'WAIT_RECOVERY':
            self.flag_rec = False
            return (REQR, None)
        if self.out_req and self.phase in ('RECEIVING', 'REPAIR'):
            sel, self.out_req = set(self.out_req), set()
            self.st.inc('requests_sent')
            return (REQD, sel)
        return None


# ------------------------------------------------------------------ network + driver
def run(obj, C, B, seed=0, policy=None, net=None, faults=None, max_ticks=20000, trace=False):
    policy, net, faults = dict(policy or {}), dict(net or {}), dict(faults or {})
    rng = random.Random(seed)
    st = Stats()
    S, R = Sender(obj, C, B, policy, st), Receiver(policy, st)
    wire = []  # (deliver_at, seq, dst, typ, payload)
    seq = 0
    rtt_half = net.get('delay', 1)
    jitter = net.get('jitter', 0)
    retry_every = policy.get('retry_every', 10)
    s_bw, r_bw = net.get('sender_frames_per_tick', 1), net.get('receiver_frames_per_tick', 4)
    fault_until = faults.get('until', 10 ** 9)
    collide_left = faults.get('collisions', 0)
    collide_idx = set(faults.get('collide_indexes', [0]))
    log = []

    def send(dst, f, now):
        nonlocal seq, collide_left
        typ, pl = f
        lossy = now < fault_until
        st.inc('frames_' + typ)
        if typ == DATA and collide_left > 0 and pl[0] in collide_idx and len(pl[1]) >= 5:
            collide_left -= 1
            pl = (pl[0], collide(pl[1]))
            st.inc('collisions_injected')
        drop_p = net.get('loss', 0) if lossy else 0
        drop_p = net.get('loss_' + typ, drop_p) if lossy else 0
        if rng.random() < drop_p:
            st.inc('dropped')
            if trace:
                log.append(f't={now} {typ} -> {dst} DROPPED')
            return
        copies = 2 if lossy and rng.random() < net.get('dup', 0) else 1
        for _ in range(copies):
            d = rtt_half + (rng.randint(0, jitter) if jitter else 0)
            wire.append((now + d, seq, dst, typ, pl))
            seq += 1
        if trace:
            log.append(f't={now} {typ} -> {dst}' + (f' idx={pl[0]}' if typ == DATA else f' {sorted(pl)}' if typ == REQD else ''))

    for now in range(max_ticks):
        st['now'] = now
        # deliveries
        due = [x for x in wire if x[0] <= now]
        wire[:] = [x for x in wire if x[0] > now]
        if net.get('reorder') and now < fault_until:
            rng.shuffle(due)
        for _, _, dst, typ, pl in due:
            (S if dst == 'S' else R).on(typ, pl)
        R.step()
        # faults
        if now < fault_until:
            if rng.random() < faults.get('crash_r', 0):
                R.crash(); st.inc('crash_r')
            if rng.random() < faults.get('crash_s', 0):
                S.crash(); st.inc('crash_s')
            if rng.random() < faults.get('tear', 0):
                st['_tear_next'] = True
        # app retries
        if now % retry_every == retry_every - 1:
            if not policy.get('no_sender_retry'):
                S.retry()
            if not policy.get('no_receiver_retry'):
                R.retry()
        exp = policy.get('receiver_confirm_deadline')
        if exp is not None and R.phase == 'VERIFIED' and now >= st.get('receiver_verified_at', 0) + exp:
            R.expire()
        # pulls
        for _ in range(s_bw):
            f = S.pull()
            if f:
                send('R', f, now)
        for _ in range(r_bw):
            f = R.pull()
            if f:
                send('S', f, now)
        # safety invariants
        if R.phase in ('VERIFIED', 'CONFIRMED', 'VUE'):
            assert R.output == obj, 'SAFETY: verified wrong bytes'
        if S.phase == 'SENT_COMPLETE':
            assert R.phase in ('VERIFIED', 'CONFIRMED', 'VUE'), 'SAFETY: sender success without receiver verification'
        if R.phase == 'CONFIRMED':
            assert S.phase == 'SENT_COMPLETE'
        done = R.phase in ('CONFIRMED', 'FAILED', 'ABANDONED', 'VUE') and (S.phase == 'SENT_COMPLETE' or R.phase != 'CONFIRMED')
        if done and not wire and R.phase == 'CONFIRMED':
            break
        if policy.get('stop_when') and policy['stop_when'](S, R, now):
            break
    st['ticks'] = now
    st['R'] = R.phase
    st['S'] = S.phase
    st['reason'] = R.reason
    st['V'] = len(R.V) if R.m else 0
    return st, log
