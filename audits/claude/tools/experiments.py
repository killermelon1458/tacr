#!/usr/bin/env python3
"""Directed + randomized experiments on the audit model (sim.py). Usage: python3 -I experiments.py"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sim import run, Sender, Receiver, Stats, MAN, DATA, REQD, COMP, ACK, collide  # noqa


def obj_of(n, seed=1):
    r = random.Random(seed)
    return bytes(r.randrange(256) for _ in range(n))


def hdr(t):
    print('\n' + '=' * 78 + '\n' + t + '\n' + '=' * 78)


# ---------------------------------------------------------------- E1 randomized safety/liveness
def e1(runs=1500, gate_A=True):
    hdr(f'E1 randomized fault campaign: {runs} seeds, gate_A={gate_A}, app selects all missing')
    outcomes, recov = {}, 0
    for seed in range(runs):
        r = random.Random(seed)
        n = r.choice([0, 1, 5, 9, 33, 100, 257])
        C = r.choice([5, 7, 9, 16])
        o = obj_of(n, seed)
        N = -(-n // C)
        B = max(92 + 4 * N, 40 + 32 * N, 36 + C)
        coll = r.random() < 0.4 and n >= C
        st, _ = run(o, C, B, seed, policy=dict(gate_A=gate_A, retry_every=r.choice([3, 8, 20]), retry_on_dup_manifest=True),
                    net=dict(loss=r.choice([0, .1, .3, .6]), dup=r.choice([0, .2]), reorder=True, delay=r.choice([1, 3]), jitter=r.choice([0, 6])),
                    faults=dict(until=1500, crash_r=.01, crash_s=.01, tear=.02, collisions=1 if coll else 0,
                                collide_indexes=[r.randrange(N)] if N else [0]),
                    max_ticks=6000)
        key = (st['R'], st['S'], st['reason'])
        outcomes[key] = outcomes.get(key, 0) + 1
        recov += 1 if st.get('receiver_scan_passes') else 0
    for k, v in sorted(outcomes.items(), key=lambda x: -x[1]):
        print(f'  {v:5d} runs -> receiver={k[0]} sender={k[1]} reason={k[2]}')
    print(f'  runs that exercised exceptional recovery: {recov}')
    print('  safety assertions (no wrong verified bytes; no sender success without receiver verification; '
          'CONFIRMED implies SENT_COMPLETE) held in every run (assertion would abort otherwise)')
    return outcomes


# ---------------------------------------------------------------- E2 REPAIR stall under spec default retry
def e2():
    hdr('E2 REPAIR transition + spec "default prior requested missing only" retry policy')
    o = obj_of(27)
    for reselect in (False, True):
        st, log = run(o, 9, 136, 0,
                      policy=dict(select='spec_default_retry', app_reselect_on_repair=reselect, retry_every=5),
                      faults=dict(collisions=1, collide_indexes=[0]), max_ticks=400, trace=True)
        print(f'  app_reselect_on_repair={reselect}: receiver={st["R"]} V={st["V"]}/3 invalidated={st.get("invalidated")} '
              f'requests_sent={st.get("requests_sent")} ticks={st["ticks"]}')
        if not reselect:
            tail = [x for x in log if 'REQUEST' in x or 'RECOVERY' in x]
            print('   trace (requests):', '; '.join(tail[:8]), '...')


# ---------------------------------------------------------------- E3 goodput: ascending vs round-robin
def e3():
    hdr('E3 sender pending-index selection under RTT > retry interval (no loss)')
    o = obj_of(64 * 40)
    C = 64
    N = 40
    B = max(92 + 4 * N, 40 + 32 * N, 36 + C)
    print(f'  N={N}, 1 DATA frame/tick sender budget, one-way delay=20 ticks, receiver retries all-missing every T ticks')
    for T in (5, 10, 40, 80):
        row = []
        for order in ('ascending', 'roundrobin'):
            st, _ = run(o, C, B, 0, policy=dict(sender_order=order, retry_every=T),
                        net=dict(delay=20, sender_frames_per_tick=1), max_ticks=20000)
            row.append(f'{order}: done@{st.get("receiver_verified_at")} DATA sent={st.get("data_sent")}')
        print(f'  T={T:>3}: ' + ' | '.join(row))
    print('  with 10% loss:')
    for T in (5, 10, 40):
        row = []
        for order in ('ascending', 'roundrobin'):
            res = []
            for seed in range(20):
                st, _ = run(o, C, B, seed, policy=dict(sender_order=order, retry_every=T),
                            net=dict(delay=20, sender_frames_per_tick=1, loss=.1), max_ticks=50000)
                res.append((st.get('receiver_verified_at') or 50000, st.get('data_sent')))
            row.append(f'{order}: mean done@{sum(x for x, _ in res) / 20:.0f} mean DATA={sum(y for _, y in res) / 20:.0f}')
        print(f'  T={T:>3}: ' + ' | '.join(row))


# ---------------------------------------------------------------- E4 recovery list amplification
def e4():
    hdr('E4 REQUEST_RECOVERY handling: regenerate per request vs cache (RECOVERY_MANIFEST lossy)')
    o = obj_of(9 * 100)
    for cache in (False, True):
        res = []
        for seed in range(30):
            st, _ = run(o, 9, 40 + 32 * 100, seed, policy=dict(cache_recovery=cache, retry_every=6),
                        net=dict(loss_RECOVERY_MANIFEST=.7, delay=2),
                        faults=dict(collisions=1, collide_indexes=[3]), max_ticks=5000)
            res.append(st.get('sender_full_source_hash_passes', 0))
        print(f'  cache_recovery={cache}: sender full-source SHA passes per transfer: mean={sum(res) / len(res):.1f} max={max(res)}')
    print('  Note: the cache costs <= 32N <= B-40 bytes, i.e. less than one frame of the transfer budget.')
    # duplicate REQUEST_RECOVERY flood with no cache, sender-side only
    st = Stats()
    S = Sender(o, 9, 40 + 32 * 100, dict(cache_recovery=False), st)
    for _ in range(50):
        S.on('REQUEST_RECOVERY', None)
        S.pull()
        S.pull()
    print(f'  50 REQUEST_RECOVERY frames each pulled before the next -> {st.get("sender_full_source_hash_passes")} full-source hash passes '
          f'({st.get("sender_bytes_hashed_for_recovery")} bytes for a {len(o)}-byte object)')


# ---------------------------------------------------------------- E5 VUE ignores MANIFEST
def e5():
    hdr('E5 lost COMPLETEs + receiver confirmation expiry: sender knowledge')
    o = obj_of(27)
    for vue_ans in (False, True):
        st, _ = run(o, 9, 136, 3, policy=dict(retry_every=5, receiver_confirm_deadline=12, vue_answers_manifest=vue_ans),
                    net=dict(loss_COMPLETE=1.0), faults=dict(until=60), max_ticks=400,
                    )
        print(f'  VUE answers identical MANIFEST with COMPLETE={vue_ans}: receiver={st["R"]} sender={st["S"]} '
              f'(COMPLETE lost until t=60; receiver confirmation deadline 12 ticks after verify)')


# ---------------------------------------------------------------- E6 A gating redundancy
def e6():
    hdr('E6 role of request-authorization bitmap A (gate_A) under unsolicited/stale DATA')
    o = obj_of(27)
    for gate in (True, False):
        st = Stats()
        R = Receiver(dict(gate_A=gate, select='one_at_a_time'), st)
        S = Sender(o, 9, 136, {}, st)
        R.on(MAN, S.m)                     # accept, requests {0}
        # sender (buggy or stale) pushes every chunk incl. a CRC-colliding copy of chunk 2
        R.on(DATA, (2, collide(S.m.chunks[2])))
        R.on(DATA, (1, S.m.chunks[1]))
        R.on(DATA, (0, S.m.chunks[0]))
        R.on(DATA, (2, S.m.chunks[2]))
        R.step()
        print(f'  gate_A={gate}: V={sorted(R.V)} phase={R.phase} durable A commits={st.get("durable_A_commits")} '
              f'unrequested dropped={st.get("unrequested_dropped", 0)}')
    print('  -> without A, a CRC-colliding unsolicited chunk is admitted exactly as a solicited one would be; '
          'the whole-SHA + recovery path is what provides safety in both cases.')


if __name__ == '__main__':
    e1(1500, True)
    e1(1500, False)
    e2()
    e3()
    e4()
    e5()
    e6()
