#!/usr/bin/env python3
"""Independent checks of checked-in math, integrity, frame encodings and selected invalid cases.
Not a transfer engine. Does not execute declarative lifecycle scenarios.
"""
from pathlib import Path
import json, hashlib, struct
ROOT=Path(__file__).resolve().parents[1]/'test-vectors'
MAX=(1<<32)-1

def load(n): return json.loads((ROOT/n).read_text())
def build_table():
    table=[]
    for i in range(256):
        x=i
        for _ in range(8): x=(x>>1)^(0x82f63b78 if x&1 else 0)
        table.append(x)
    return table
TABLE=build_table()
def crc(b):
    r=MAX
    for x in b:r=TABLE[(r^x)&255]^(r>>8)
    return r^MAX

def sha(b):return hashlib.sha256(b).hexdigest()
def decode(raw):
    if not 32<=len(raw)<=MAX: raise ValueError('length')
    if raw[:4]!=b'TACR' or raw[4]!=1 or raw[5] not in range(1,9) or raw[6:8]!=b'\0\0':raise ValueError('header')
    if int.from_bytes(raw[24:28],'big')!=len(raw)-32:raise ValueError('length')
    if int.from_bytes(raw[-4:],'big')!=crc(raw[:-4]):raise ValueError('crc')
    return raw[5],raw[8:24].hex(),raw[28:-4]

def parse_manifest(p):
    if len(p)<60:raise ValueError('short')
    L,C,N,B,d,s,k=struct.unpack('>QIII32sII',p[:60])
    if not 92<=B<=MAX or not 1<=C<=B-36 or L>=1<<61:raise ValueError('limits')
    if N!=(L+C-1)//C or s!=0 or k!=N or len(p)!=60+4*N:raise ValueError('layout')
    if max(92+4*N,40+32*N,36+C,32+(N+7)//8,64)>B:raise ValueError('budget')
    if not L and d.hex()!=sha(b''):raise ValueError('empty digest')
    return L,C,N,B,d.hex(),[p[i:i+4].hex() for i in range(60,len(p),4)]

def main():
    iv=load('integrity.json'); m=load('chunk-math.json'); w=load('wire-messages.json'); invalid=load('invalid-messages.json')['vectors']
    assert crc(b'123456789')==0xe3069283 and crc(b'')==0
    assert sha(b'abc')=='ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'
    for v in iv['vectors']:
        b=bytes.fromhex(v['input_hex']);assert f'{crc(b):08x}'==v['crc32c'] and sha(b)==v['sha256']
    coll=iv['collision']; a,b=map(bytes.fromhex,(coll['original_hex'],coll['modified_hex']));assert a!=b and len(a)==len(b) and crc(a)==crc(b) and sha(a)!=sha(b)
    for v in m['layouts']:
        L,C,N,bb=map(int,[v['L'],v['C'],v['N'],v['bitmap_bytes']]);assert N==(L+C-1)//C and bb==(N+7)//8
        for r in v['ranges']:
            i,o,n=map(int,[r['i'],r['offset'],r['length']]);assert 0<=i<N and o==i*C and n==min(C,L-o) and n>0
    for v in m['capacities']:
        B,C=int(v['B']),int(v['C']);valid=92<=B<=MAX and 1<=C<=B-36;assert valid==v['valid']
        if valid:
            N,L=int(v['Ncap']),int(v['Lcap']);assert 92+4*N<=B and 40+32*N<=B and N<=MAX
            assert N==MAX or 92+4*(N+1)>B or 40+32*(N+1)>B
            assert L==min((1<<61)-1,N*C)
    for v in m['admissions']:
        L,C,B=map(int,[v['L'],v['C'],v['B']]); ok=92<=B<=MAX and 1<=C<=B-36 and 0<=L<1<<61
        if ok:
            N=(L+C-1)//C;ok=N<=MAX and 92+4*N<=B and 40+32*N<=B
        assert ok==v['valid'],v
    sources={w['sample']['transfer_id']:bytes.fromhex(w['sample']['object_hex']),w['wide_sample']['transfer_id']:bytes.fromhex(w['wide_sample']['object_hex'])}
    manifests={}
    for v in w['vectors']:
        f=bytes.fromhex(v['frame_hex']);t,tid,p=decode(f);assert (t,tid,p.hex(),len(f))==(v['type'],v['transfer_id'],v['payload_hex'],v['length'])
        d=v['decoded']
        if t==1:
            L,C,N,B,digest,checks=parse_manifest(p);manifests[tid]=(L,C,N,B,digest,checks)
            obj=sources.get(tid,b'');assert len(obj)==L and sha(obj)==digest
            assert checks==[f'{crc(obj[i:i+C]):08x}' for i in range(0,L,C)]
            assert (L,C,N,B,digest,checks)==(d['L'],d['C'],d['N'],d['B'],d['whole_sha256'],d['crc32c'])
        elif t in (2,5):assert p==b''
        elif t==3:
            i=int.from_bytes(p[:4],'big');L,C,N,B,digest,checks=manifests[tid];assert i<N and len(p[4:])==min(C,L-i*C) and f'{crc(p[4:]):08x}'==checks[i] and i==d['index'] and p[4:].hex()==d['bytes_hex']
            if v['name']=='collision_data_0':assert p[4:]!=sources[tid][:C]
            else:assert p[4:]==sources[tid][i*C:i*C+C]
        elif t==4:
            N=manifests[tid][2];assert len(p)==(N+7)//8 and int.from_bytes(p,'little')>>N==0
            assert [i for i in range(N) if p[i//8]&(1<<(i%8))]==d['indexes']
        elif t==6:
            L,C,N,B,digest,checks=manifests[tid];assert struct.unpack('>II',p[:8])==(0,N) and len(p)==8+32*N
            assert [p[i:i+32].hex() for i in range(8,len(p),32)]==[sha(sources[tid][i:i+C]) for i in range(0,L,C)]==d['sha256']
        else:assert p.hex()==manifests[tid][4]==d['whole_sha256']
    count=0
    for v in invalid:
        if v['reject_stage'] not in ('envelope','manifest','payload'):continue
        try:
            t,tid,p=decode(bytes.fromhex(v['frame_hex']))
            if t==1:parse_manifest(p)
            elif t in (2,5) and p:raise ValueError('payload')
        except ValueError:count+=1
        else:raise AssertionError('invalid accepted: '+v['name'])
    print(f"Verified {len(iv['vectors'])} integrity vectors, {len(m['layouts'])} layouts, {len(m['capacities'])} capacities, {len(m['admissions'])} admissions, {len(w['vectors'])} wire frames, {count} structural invalid frames; {len(invalid)-count} contextual invalid cases and lifecycle scenarios require protocol implementation.")

if __name__=='__main__':main()
