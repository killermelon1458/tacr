#!/usr/bin/env python3
"""Deterministic test fixtures, not a production codec or state machine."""
import argparse
import hashlib
import json
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parents[1] / 'test-vectors'
ID = bytes(range(16))
EMPTY_ID = bytes(range(16, 32))
WIDE_ID = bytes(range(32, 48))
U32 = (1 << 32) - 1
LMAX = (1 << 61) - 1


def crc(data):
    r = 0xffffffff
    for b in data:
        r ^= b
        for _ in range(8):
            r = (r >> 1) ^ (0x82f63b78 if r & 1 else 0)
    return r ^ 0xffffffff


def sha(data):
    return hashlib.sha256(data).digest()


def u32(n):
    return struct.pack('>I', n)


def frame(t, payload=b'', tid=ID, version=1, reserved=0, magic=b'TACR', declared=None):
    b = struct.pack('>4sBBH16sI', magic, version, t, reserved, tid,
                    len(payload) if declared is None else declared) + payload
    return b + u32(crc(b))


def chunks(data, c):
    return [data[i:i+c] for i in range(0, len(data), c)]


def manifest(data, c, b, **overrides):
    xs = chunks(data, c)
    d = dict(L=len(data), C=c, N=len(xs), B=b, digest=sha(data), start=0, count=len(xs), checks=[crc(x) for x in xs])
    d.update(overrides)
    return struct.pack('>QIII32sII', d['L'], d['C'], d['N'], d['B'], d['digest'], d['start'], d['count']) + b''.join(u32(v) for v in d['checks'])


def recovery(data, c):
    xs = chunks(data, c)
    return struct.pack('>II', 0, len(xs)) + b''.join(sha(x) for x in xs)


def collision(original):
    """Solve a 32-bit linear system for a four-byte test-fixture suffix."""
    prefix = bytes([original[0] ^ 1]) + original[1:-4]
    base = crc(prefix + bytes(4))
    basis = {}
    for i in range(32):
        x = (1 << i).to_bytes(4, 'little')
        v, mask = crc(prefix + x) ^ base, 1 << i
        while v:
            p = v.bit_length() - 1
            if p not in basis:
                basis[p] = (v, mask)
                break
            q, m = basis[p]
            v, mask = v ^ q, mask ^ m
    v, mask = crc(original) ^ base, 0
    while v:
        q, m = basis[v.bit_length() - 1]
        v, mask = v ^ q, mask ^ m
    result = prefix + mask.to_bytes(4, 'little')
    assert result != original and crc(result) == crc(original) and sha(result) != sha(original)
    return result


def cap(b, c):
    if not 92 <= b <= U32 or not 1 <= c <= b-36:
        return None
    n = min(U32, (b-92)//4, (b-40)//32)
    return n, min(LMAX, c*n)


def fixture_sets():
    data = b'abcdefghijklmnopqrstu'
    c, b = 9, 160
    xs = chunks(data, c)
    bad = collision(xs[0])
    values = [b'', b'abc', b'123456789', bytes(range(32)), xs[0], bad]
    integrity = {'algorithm': 'CRC-32C and SHA-256', 'vectors': [
        dict(input_hex=x.hex(), crc32c=f'{crc(x):08x}', sha256=sha(x).hex()) for x in values],
        'collision': {'original_hex': xs[0].hex(), 'modified_hex': bad.hex(), 'crc32c': f'{crc(bad):08x}', 'sha256_equal': False}}
    assert crc(b'123456789') == 0xe3069283 and crc(b'') == 0
    layouts = []
    for L,C in [(0,1),(1,1),(8,9),(9,9),(10,9),(21,9),(100,17),(2**32+1,17),(2**63-1,65537),(2**64-1,2**32-1),(2**64-1,1)]:
        n = L//C+bool(L%C)
        indexes = sorted(set([0,n//2,n-1])) if n else []
        layouts.append(dict(L=str(L),C=str(C),N=str(n),bitmap_bytes=str((n+7)//8),ranges=[dict(i=str(i),offset=str(i*C),length=str(min(C,L-i*C))) for i in indexes]))
    capacities = []
    for B,C in [(91,1),(92,1),(95,59),(96,60),(96,61),(100,1),(160,9),(160,124),(159,124),(135,9),(136,9),(4096,4060),(65536,65500),(1048576,1048540),(U32,U32-36),(U32+1,1),(128,0)]:
        r=cap(B,C)
        capacities.append(dict(B=str(B),C=str(C),valid=r is not None,Ncap=None if r is None else str(r[0]),Lcap=None if r is None else str(r[1])))
    admissions=[]
    for L,C,B in [(0,1,92),(1,1,92),(1,1,96),(21,9,136),(21,9,135),(27,9,136),(28,9,136),(60,60,96),(61,60,96),(2**32,1,2**32-1),(LMAX+1,1,U32),(0,0,160),(0,125,160),(343,17,1024)]:
        r=cap(B,C); n=(L//C+bool(L%C)) if C>0 else None
        admissions.append(dict(L=str(L),C=str(C),B=str(B),N=None if n is None else str(n),valid=r is not None and 0<=L<=r[1]))
    math = dict(layouts=layouts,capacities=capacities,admissions=admissions, invalid_layouts=[{'L':'0','C':'0'},{'L':'-1','C':'1'},{'L':'1','C':'-1'}])
    wire=[]
    def add(name,t,p=b'',tid=ID,**decoded):
        f=frame(t,p,tid)
        wire.append(dict(name=name,type=t,transfer_id=tid.hex(),payload_hex=p.hex(),frame_hex=f.hex(),length=len(f),decoded=decoded))
    add('manifest',1,manifest(data,c,b),L=len(data),C=c,N=len(xs),B=b,whole_sha256=sha(data).hex(),crc32c=[f'{crc(x):08x}' for x in xs])
    add('request_manifest',2)
    for i,x in enumerate(xs): add(f'data_{i}',3,u32(i)+x,index=i,bytes_hex=x.hex())
    add('request_0_2',4,b'\x05',indexes=[0,2]);add('request_1',4,b'\x02',indexes=[1]);add('request_all',4,b'\x07',indexes=[0,1,2]);add('request_0',4,b'\x01',indexes=[0]);add('request_2',4,b'\x04',indexes=[2])
    add('request_recovery',5)
    add('recovery_manifest',6,recovery(data,c),start=0,count=len(xs),sha256=[sha(x).hex() for x in xs])
    add('complete',7,sha(data),whole_sha256=sha(data).hex());add('complete_ack',8,sha(data),whole_sha256=sha(data).hex())
    add('collision_data_0',3,u32(0)+bad,index=0,bytes_hex=bad.hex(),note='valid frame and chunk CRC, wrong object')
    add('empty_manifest',1,manifest(b'',1,92),EMPTY_ID,L=0,C=1,N=0,B=92,whole_sha256=sha(b'').hex(),crc32c=[])
    add('empty_complete',7,sha(b''),EMPTY_ID,whole_sha256=sha(b'').hex());add('empty_complete_ack',8,sha(b''),EMPTY_ID,whole_sha256=sha(b'').hex())
    wd=bytes(range(10)); add('wide_manifest',1,manifest(wd,1,360),WIDE_ID,L=10,C=1,N=10,B=360,whole_sha256=sha(wd).hex(),crc32c=[f'{crc(bytes([i])):08x}' for i in wd]);add('wide_request_0_3_8',4,b'\x09\x01',WIDE_ID,indexes=[0,3,8])
    wirefile={'sample':{'object_hex':data.hex(),'transfer_id':ID.hex(),'C':c,'B':b,'N':len(xs)},'wide_sample':{'object_hex':wd.hex(),'transfer_id':WIDE_ID.hex()},'vectors':wire}
    invalid=[]
    def inv(name,f,stage,context='none'):
        invalid.append(dict(name=name,frame_hex=f.hex(),reject_stage=stage,context=context))
    valid=frame(1,manifest(data,c,b)); flipped=bytearray(valid);flipped[-1]^=1
    inv('short',valid[:31],'envelope');inv('truncated',valid[:-1],'envelope');inv('extra',valid+b'\x00','envelope');inv('bad_crc',bytes(flipped),'envelope');inv('magic',frame(2,magic=b'BAD!'),'envelope');inv('version',frame(2,version=2),'envelope');inv('type',frame(99),'envelope');inv('reserved',frame(2,reserved=1),'envelope');inv('false_length',frame(2,declared=0xffffffff),'envelope')
    for name,opts in [('zero_C',{'C':0}),('wrong_N',{'N':4}),('wrong_start',{'start':1}),('wrong_count',{'count':2}),('oversize_object',{'L':2**64-1}),('B_too_small_for_recovery',{'B':135}),('missing_crc',{'checks':[crc(xs[0])]}),('chunk_exceeds_B',{'C':125,'N':1,'count':1,'checks':[crc(data)]})]:
        inv(name,frame(1,manifest(data,c,b,**opts)),'manifest')
    inv('wrong_empty_digest',frame(1,manifest(b'',1,92,digest=bytes(32)),EMPTY_ID),'manifest')
    inv('manifest_request_payload',frame(2,b'\x00'),'payload','sender_offered');inv('bad_bitmap_zero',frame(4,b'\x00'),'context','sender_offered');inv('bad_bitmap_unused_bits',frame(4,b'\x80'),'context','sender_offered');inv('bad_bitmap_length',frame(4,b'\x07\x00'),'context','sender_offered');inv('bad_index',frame(3,u32(3)+b'abc'),'context','receiver_requested_all');inv('bad_tail',frame(3,u32(2)+b'abcde'),'context','receiver_requested_all');inv('bad_chunk_crc',frame(3,u32(0)+b'123456789'),'context','receiver_requested_all');inv('unknown_data',frame(3,u32(0)+xs[0]),'context','unknown');inv('unrequested_data',frame(3,u32(1)+xs[1]),'context','receiver_requested_0');inv('recovery_request_payload',frame(5,b'\x01'),'payload','sender_offered');inv('bad_recovery_count',frame(6,u32(0)+u32(2)+b''.join(sha(x) for x in xs)),'context','receiver_wait_recovery_requested');inv('recovery_before_request',frame(6,recovery(data,c)),'context','receiver_receiving');inv('wrong_complete_digest',frame(7,bytes(32)),'context','sender_offered');inv('early_ack',frame(8,sha(data)),'context','receiver_receiving');inv('wrong_ack_digest',frame(8,bytes(32)),'context','receiver_verified')
    transfer={'format':'Declarative scripts; action strings are ordered harness operations, not protocol messages. Frame names refer to wire-messages.json. App controls request selections and retry.', 'scenarios':[
      {'name':'normal_subset_loss_and_completion','steps':['create sender sample; pull manifest; drop','sender retry; deliver manifest; receiver explicitly accepts','receiver request indexes 0,2; deliver request_0_2','pull data_0; drop; pull data_2; deliver twice','assert V={2}; receiver retry index 0; deliver request_0; deliver data_0','receiver request index 1; deliver request_1; deliver data_1','receiver verifies; deliver complete; sender commits success and releases source','drop complete_ack; restart both; receiver retry; deliver complete; deliver complete_ack'],'expected':['receiver CONFIRMED','sender SENT_COMPLETE','exact sample bytes','no duplicate writes','no source required for second ACK']},
      {'name':'unrequested_unknown_and_context','steps':['deliver data_0 to UNKNOWN; discard','deliver manifest; do not accept; deliver data_0; discard','accept manifest; request index 0; deliver data_1; discard','deliver data_0 in wrong context; discard','deliver data_0 in correct context','request remaining indexes and complete'],'expected':['no state from unknown DATA','V={0} before remaining requests','exact bytes after completion']},
      {'name':'restart_lost_request_and_write','steps':['accept manifest; durably authorize all; drop request_all','restart receiver; retry request_all; deliver to sender','deliver data_0; crash receiver after durable bytes before V commit','restart receiver; retry missing; deliver all requested chunks; verify','complete handshake'],'expected':['uncommitted bit not treated as received','exact bytes','no false progress']},
      {'name':'empty','steps':['create empty; deliver empty_manifest; explicitly accept','verify; deliver empty_complete; deliver empty_complete_ack'],'expected':['no REQUEST_DATA or DATA','verified empty object']},
      {'name':'expiry_and_late_frames','steps':['accept sample; request all; expire receiver before complete','deliver data_0; deliver identical manifest; ignore','expire sender; deliver complete; ignore','retain tombstones; purge only by application action'],'expected':['no success','no resurrection while retained']},
      {'name':'confirmation_expiry','steps':['complete sample reconstruction; deliver complete; drop ACK','expire receiver confirmation wait; query output','deliver matching late ACK if implementation supports late confirmation'],'expected':['verified bytes remain available unless app released them','VERIFIED_UNCONFIRMED_EXPIRED or CONFIRMED if late ACK supported','sender success unchanged']}
    ]}
    rec={'format':transfer['format'],'scenarios':[
      {'name':'crc_collision_repair','steps':['accept sample; request all; deliver collision_data_0,data_1,data_2','assert normal CRC passes; final SHA fails; no COMPLETE','pull request_recovery; drop; retry; deliver request_recovery','deliver recovery_manifest; scan','assert V={1,2}, A excludes 0; request index 0','deliver collision_data_0; reject stronger hash','deliver data_0; final SHA passes; complete handshake'],'expected':['only index 0 replaced','exact sample bytes','one recovery phase','no unverified output']},
      {'name':'restart_during_scan_and_repair','steps':['enter recovery with collision_data_0; request and accept recovery_manifest','crash before scan commit; restore and rescan','commit repair invalidation; crash before request; restore','request index 0; deliver data_0; verify; complete'],'expected':['recovery state survives','no return to ordinary verification','exact bytes']},
      {'name':'inconsistent_recovery','steps':['construct manifest with incorrect whole SHA but correct per-chunk CRC; accept; deliver all original chunks','normal verification fails; request recovery; deliver correct per-chunk SHA list','scan finds no mismatch; final repair verification fails'],'expected':['FAILED(INTEGRITY_INCONSISTENCY)','no second recovery','no COMPLETE']}
    ]}
    return {'integrity.json':integrity,'chunk-math.json':math,'wire-messages.json':wirefile,'invalid-messages.json':{'vectors':invalid},'transfer-scenarios.json':transfer,'recovery-scenarios.json':rec}


def main():
    p=argparse.ArgumentParser();p.add_argument('--check',action='store_true');a=p.parse_args()
    ROOT.mkdir(exist_ok=True)
    for name,data in fixture_sets().items():
        content=json.dumps(data,indent=2,ensure_ascii=True)+'\n'; path=ROOT/name
        if a.check:
            assert path.read_text()==content, f'fixture drift: {name}'
        else: path.write_text(content)
    print('6 fixture files '+('match generator' if a.check else 'generated'))

if __name__=='__main__': main()
