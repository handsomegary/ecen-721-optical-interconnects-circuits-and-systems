"""Two bounded variants of six sealed controls, with exact inverse."""
from hashlib import sha256
from bit_patch import _block, _one, _need, _B0

PINS = {'0': 'af4bfc6d108a6137fc3f3c97ea5e3e27f8baf4d18860a98cc7383930e2476d59', '1': 'e16b7ac9307ec3a4f6ecdd969584308798ddce5a8fb68702943297e2ded15f65', '2': '4980e182d09f06cda41b3384818dc7afd42223adedee5964d1ed4bd6d5d0a6cd', '3': '1d27f3eca09e7869c0987c1c6b74c950a7dd6329bbc95d2c11dadc513de81cc4', '4': 'aae49919a69ecccfe24237c6d6f8685d2b0afc87f5fbcae4f38f1b0b4b531f16', '5': 'ea4d467fa7adbeb71b9801ecdc036a5655eea0aacea12658c3533ab191305a3f'}
PREV = ('DECODETAP','LOCALRESET')
EQ_SHA = '260974557ccf605ecbff3ba9a677ea0714c98281f235d414b80d8a1975ed96ee'

def old_spec(mode):
    _need(mode in PREV, 'Unknown arm')
    return dict(b0_cross_p_units_per_side=1,b4_nor_source='decode',tapshift_base_array='857240',
                b0_xy_equalizer_units=int(mode==PREV[0]))

def transform(raw, mode, reverse=False):
    _need(type(raw)==bytes and raw.endswith(b'\n') and raw.isascii() and b'\r' not in raw,'Bad bytes')
    s=old_spec(mode)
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

"""Reversible b0 readout changes, bound to the six 857603 inputs."""
LOCAL={'0': '1de991b4208e126485cd11945c7aaee5cbbe67bfa6926411563d219046354e38', '1': '0adf206b7b8d8f47eefc9263c303998cd62945bb0400fa3a90fef3df1fa7bf1a', '2': 'c7dd3ed10d056bf89fdb97ba6728ea426bbfc3b16be7e4679e80ad09fca9e1a0', '3': '8dcf6c1e204b806f0677b79e15c88dc8262b07e9ef4cac7db5d22921a01aed9d', '4': '784c3f09f5b7b8d31a066644144cc426a69dd02c973107d67cd5e13169004fd8', '5': '4197b9bd07d282b5353bf4d1cdbb8f65a30d6250fbf4750f8c781bd0564b8dbd'}
ARMS=('SLIMBUF','BITFORK')
def spec(mode):
    _need(mode in ARMS,'Unknown arm')
    return dict(b0_cross_p_units_per_side=1,b4_nor_source='decode',tapshift_base_array='857240',
      b0_xy_equalizer_units=0,b0_buffer_p_nm=240,b0_buffer_n_nm=240,b0_nor_source=('raw','decode')[ARMS.index(mode)],
      localreset_base_array='857603')

def readout(data,mode,reverse=False):
    params=spec(mode)
    _need(type(data)==bytes and data.endswith(b'\n') and data.isascii() and b'\r' not in data,'Bad input')
    lines=data[:-1].split(b'\n')
    l,r=_block(lines,_B0)
    section=lines[l+1:r]
    _need(not any(x.startswith(b'MEQXY ') for x in section),'Unexpected b0 link')
    def suffix(label):
        return section[_one(section,label+b' ')].split(b') ',1)[1]
    for node in (b'x',b'y'):
        i=l+1+_one(section,b'BPb'+node+b' ')
        front,actual=lines[i].split(b') ',1)
        _need(front.split()[-3]==node and b'w=240.0n' in suffix(b'BNb'+node).split(),'Bad inverter')
        big,small=suffix(b'M5'),suffix(b'S'+node.upper())
        _need(big.split()[0]==small.split()[0] and b'w=500n' in big.split() and b'w=240.0n' in small.split(),'Bad reference size')
        orig=big
        _need(actual==(small if reverse else orig),'Noncanonical inverter geometry')
        lines[i]=front+b') '+(orig if reverse else small)
    for side,inst,output in ((b'p',b'XBitb0',b'bit0b'),(b'n',b'XQCOMPLOAD0',b'dqload0')):
        direct,mid,decode=[k+b'0'+side for k in (b'q',b'qmid',b'qdecode')]
        for label,n,m,gate in ((b'XQIN0',direct,mid,b'SAR_INV'),(b'XQOUT0',mid,decode,b'SAR_NDINV2')):
            lead=label+side+b' '
            _need(lines[_one(lines,lead)]==lead+b'('+n+b' '+m+b' vdd) '+gate,'Wrong decode path')
        i=_one(lines,inst+b' ')
        def mapped(node):
            return inst+b' (trial0 '+node+b' '+output+b' vdd) SAR_NOR'
        a,b=direct,decode if params['b0_nor_source']=='decode' else direct
        if reverse:a,b=b,a
        _need(lines[i]==mapped(a),'Wrong b0 fork')
        lines[i]=mapped(b)
    return b'\n'.join(lines)+b'\n'

def local(base):
    _need(sha256(base).hexdigest() in PINS.values(),'Wrong 857240 input')
    control=transform(base,'LOCALRESET')
    _need(sha256(control).hexdigest() in LOCAL.values() and transform(control,'LOCALRESET',True)==base,'Wrong 857603 input')
    return control

def apply(base,mode):
    control=local(base)
    trial=readout(control,mode)
    _need(readout(trial,mode,True)==control,'Failed inverse')
    return trial

def restore(trial,mode):
    control=readout(trial,mode,True)
    _need(sha256(control).hexdigest() in LOCAL.values(),'Invalid trial')
    base=transform(control,'LOCALRESET',True)
    _need(apply(base,mode)==trial,'Noncanonical intervention')
    return base
