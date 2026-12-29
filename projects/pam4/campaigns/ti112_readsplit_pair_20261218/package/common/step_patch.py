"""Bounded same-DC pair. Neither the trial nor its inverse uses measured outputs."""
from hashlib import sha256
import math
import ff_input as ff
import bridge_patch as bridge

K=6/7
OUT=.7893458881845794/K
MOVES={'DCMATCH':0.,'TAPSHIFT':1/64}

def taps(mode):
    d=MOVES[mode]
    return tuple(K*(a+b) for a,b in zip(ff.TAPS['FIR4'],(-d,d,0.,0.),strict=True))

def _check(ok):
    if not ok:
        raise ValueError('Input, topology or gain not in step-memory pair')

def edit(raw,mode,reverse=False):
    _check(mode in MOVES and ff.TAPS[mode]==taps(mode))
    _check(sum(map(abs,taps(mode)))<1 and abs(math.fsum(taps(mode))-K*math.fsum(ff.TAPS['FIR4']))<2e-16)
    source,target=(ff.TAPS['FIR4'],.7893458881845794),(taps(mode),OUT)
    if reverse:
        source,target=target,source
    def tag(gain):
        a=(1-gain)/2
        _check(1-2*a==gain)
        return f" gain={a!r}\n".encode("ascii")
    native=ff.restore(raw)
    _check(raw==ff.apply_fir(native,source[0]))
    lines=ff.apply_fir(native,target[0]).splitlines(keepends=True)
    for side,other in (('p','n'),('n','p')):
        branch=f'ETIScale{side.upper()} (ti_scale_adj_{side} 0 ti_xfer_{other}0 ti_xfer_{side}0) '.encode('ascii')
        i,=[j for j,row in enumerate(lines) if row.startswith(branch)]
        _check(lines[i].endswith(tag(source[1])))
        lines[i]=lines[i][:-len(tag(source[1]))]+tag(target[1])
    return b''.join(lines)

def apply(raw,mode):
    _check(sha256(raw).hexdigest() in bridge.OUTPUT_PINS['CROSS44'])
    out=edit(raw,mode)
    _check(edit(out,mode,True)==raw)
    return out

def restore(raw,mode):
    out=edit(raw,mode,True)
    _check(sha256(out).hexdigest() in bridge.OUTPUT_PINS['CROSS44'] and edit(out,mode)==raw)
    return out
