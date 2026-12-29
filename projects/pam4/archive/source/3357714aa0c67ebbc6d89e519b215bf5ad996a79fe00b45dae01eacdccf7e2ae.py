"""Two bounded variants of six sealed controls, with exact inverse."""
from hashlib import sha256
from bit_patch import _block, _one, _need, _B0

PINS = {'0': 'af4bfc6d108a6137fc3f3c97ea5e3e27f8baf4d18860a98cc7383930e2476d59', '1': 'e16b7ac9307ec3a4f6ecdd969584308798ddce5a8fb68702943297e2ded15f65', '2': '4980e182d09f06cda41b3384818dc7afd42223adedee5964d1ed4bd6d5d0a6cd', '3': '1d27f3eca09e7869c0987c1c6b74c950a7dd6329bbc95d2c11dadc513de81cc4', '4': 'aae49919a69ecccfe24237c6d6f8685d2b0afc87f5fbcae4f38f1b0b4b531f16', '5': 'ea4d467fa7adbeb71b9801ecdc036a5655eea0aacea12658c3533ab191305a3f'}
ARMS = ('DECODETAP','LOCALRESET')
EQ_SHA = '260974557ccf605ecbff3ba9a677ea0714c98281f235d414b80d8a1975ed96ee'

def spec(mode):
    _need(mode in ARMS, 'Unknown arm')
    return dict(b0_cross_p_units_per_side=1,b4_nor_source='decode',tapshift_base_array='857240',
                b0_xy_equalizer_units=int(mode==ARMS[0]))

def transform(raw, mode, reverse=False):
    _need(type(raw)==bytes and raw.endswith(b'\n') and raw.isascii() and b'\r' not in raw,'Bad bytes')
    s=spec(mode)
    lines=raw[:-1].split(b'\n')
    l,r=_block(lines,_B0)
    _need(lines[_one(lines,b'XCMP0 ')].endswith(b' '+_B0),'Wrong comparator')
    body=lines[l+1:r]
    for idx,x,y in ((b'M5',b'x',b'y'),(b'M6',b'y',b'x')):
        p=body[_one(body,idx+b' ')]
        _need(p.startswith(idx+b' ('+x+b' '+y+b' avdd avdd) ') and b'w=500n' in p.split(),'Cross pair')
    for label,x in ((b'SX',b'x'),(b'SY',b'y')):
        p=body[_one(body,label+b' ')]
        _need(p.startswith(label+b' ('+x+b' clk avdd avdd) ') and b'w=240.0n' in p.split(),'Reset pair')
    pos=_one(body,b'MEQPQ ')
    pq=body[pos]
    _need(pq.startswith(b'MEQPQ (p clk q avdd) '),'PQ equalizer')
    xy=b'MEQXY (x clk y avdd) '+pq.split(b') ',1)[1]
    _need(sha256(xy).hexdigest()==EQ_SHA,'Unexpected equalizer geometry')
    loc=l+2+pos
    if reverse and not s['b0_xy_equalizer_units']:
        _need(not any(x.startswith(b'MEQXY ') for x in body),'Duplicate equalizer')
        lines.insert(loc,xy)
    else:
        _need(lines[loc]==xy and _one(body,b'MEQXY ')==pos+1,'XY equalizer position')
        if not s['b0_xy_equalizer_units']:del lines[loc]
    for side,inst,output in ((b'p',b'XBitb4',b'bit4b'),(b'n',b'XQCOMPLOAD4',b'dqload4')):
        direct,mid,decode=[k+b'4'+side for k in (b'q',b'qmid',b'qdecode')]
        for label,n,m,gate in ((b'XQIN4',direct,mid,b'SAR_INV'),(b'XQOUT4',mid,decode,b'SAR_NDINV2')):
            lead=label+side+b' '
            _need(lines[_one(lines,lead)]==lead+b'('+n+b' '+m+b' vdd) '+gate,'Wrong decode path')
        i=_one(lines,inst+b' ')
        def mapped(node):
            return inst+b' (trial4 '+node+b' '+output+b' vdd) SAR_NOR'
        a,b=direct,decode if s['b4_nor_source']=='decode' else direct
        if reverse:a,b=b,a
        _need(lines[i]==mapped(a),'Wrong b4 fork')
        lines[i]=mapped(b)
    return b'\n'.join(lines)+b'\n'

def apply(base,mode):
    _need(sha256(base).hexdigest() in PINS.values(),'Wrong 857240 input')
    new=transform(base,mode)
    _need(transform(new,mode,True)==base,'Unexpected intervention')
    return new

def restore(trial,mode):
    old=transform(trial,mode,True)
    _need(apply(old,mode)==trial,'Noncanonical intervention')
    return old
