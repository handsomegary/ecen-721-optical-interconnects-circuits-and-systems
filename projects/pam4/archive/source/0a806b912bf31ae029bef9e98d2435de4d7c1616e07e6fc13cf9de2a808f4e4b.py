"""Lane 0 output trial. Rebuild the complete reference before editing its transfer."""
from hashlib import sha256
import readsplit_patch as prev

PINS, LOCAL = prev.PINS, prev.LOCAL
BITFORK = {'0': '7f4c66e3c6ed34e0774e727ea6d49b8c0b2865fc95c13d625aa0acbcfa322e93', '1': '720d6073136e7c793231f765bd7c5a9254bbd2ccbf29eff9f26135d16adc3c91', '2': '2c669ecfb5e244098b0ec90365fc6084588a5e906cc19a514f066cb550557cd9', '3': '901b1a6c9f7eba9c394ea0d08ceda2336604b59c2ea770485c0a2b788bdaa92e', '4': 'ad9c9fc06c66627b5611826583662ed1072bcef55a433d2c98f0dea230b1b658', '5': '8dff2f7f276a955faa20823881a9a7f99bc0d0a85985e7ef88f3aef27003a59b'}
ORIGINAL = {'ETIXfer0p': b'ETIXfer0p (ti_history_p ti_scale_adj_p ti_xfer_p0 0) vcvs gain=1', 'ETIXfer0n': b'ETIXfer0n (ti_history_n ti_scale_adj_n ti_xfer_n0 0) vcvs gain=1', 'BTIZerop': b'BTIZerop (inp 0) bsource v=v(ti_history_p)-0.5*(v(ti_zero)/0.9)*(v(ti_history_p)-v(ti_history_n))', 'BTIZeron': b'BTIZeron (inn 0) bsource v=v(ti_history_n)+0.5*(v(ti_zero)/0.9)*(v(ti_history_p)-v(ti_history_n))', 'ETIScaleP': b'ETIScaleP (ti_scale_adj_p 0 ti_xfer_n0 ti_xfer_p0) vcvs gain=0.039548231892328645', 'ETIScaleN': b'ETIScaleN (ti_scale_adj_n 0 ti_xfer_p0 ti_xfer_n0) vcvs gain=0.039548231892328645'}
ARMS = ('PADISO','PADWIRE')
SHUNT = 6400.0
digest = lambda b: sha256(b).hexdigest()

def check(ok):
    if not ok:
        raise ValueError('Unexpected BITFORK output, input hash or return connection')

def spec(mode):
    check(mode in ARMS)
    return dict(prev.spec('BITFORK'),bitfork_base_array='858007',
                output_isolated=(mode==ARMS[0]),shunt_location='bank0_differential_drains')

def mapping(mode):
    isolated=spec(mode)['output_isolated']
    edits={}
    for s in ('p','n'):
        # The old history probe is now a through connection in both arms.
        edits['ETIXfer0'+s]=f'VTIpad{s} (ti_history_{s} ti_xfer_{s}0) vsource type=dc dc=0'
        edits['BTIZero'+s]=(f'ETIunit{s} (in{s} 0 ti_history_{s} 0) vcvs gain=1' if isolated
                            else f'VTIlink{s} (in{s} ti_history_{s}) vsource type=dc dc=0')
    edits['ETIScaleP']='RTIpad0 (ti_xfer_p0 ti_xfer_n0) resistor r=6400'
    edits['ETIScaleN']='// end bank 0 passive differential load'
    return {ORIGINAL[k]:v.encode('ascii') for k,v in edits.items()}

def edit(data,mode,reverse=False):
    changes=mapping(mode)
    if reverse:
        changes={v:k for k,v in changes.items()}
    lines=data.split(b'\n')
    check(len(changes)==6 and all(lines.count(l)==1 for l in changes))
    check(not set(lines).intersection(changes.values()))
    result=b'\n'.join(changes.get(l,l) for l in lines)
    if not reverse:
        check(result.count(b'\nRTIpad0 ')==1 and result.count(b'\nVTIpad')==2)
        check(all(x not in result for x in (b'ti_scale_adj_',b'\nETIXfer0',b'\nBTIZero',b'\nETIScale')))
        check(result.count(b'\nETIunit')==(2 if mode==ARMS[0] else 0))
        check(result.count(b'\nVTIlink')==(0 if mode==ARMS[0] else 2))
    return result

def apply(base,mode):
    check(digest(base) in PINS.values())
    i=next(k for k,v in PINS.items() if v==digest(base))
    ref=prev.apply(base,'BITFORK')
    check(digest(ref)==BITFORK[i])
    trial=edit(ref,mode)
    check(edit(trial,mode,True)==ref)
    return trial

def bitfork(trial,mode):
    ref=edit(trial,mode,True)
    check(digest(ref) in BITFORK.values() and edit(ref,mode)==trial)
    return ref

def restore(trial,mode):
    base=prev.restore(bitfork(trial,mode),'BITFORK')
    check(apply(base,mode)==trial)
    return base
