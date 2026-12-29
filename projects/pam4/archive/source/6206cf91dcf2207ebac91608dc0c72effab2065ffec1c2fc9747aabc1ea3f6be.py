"""Causal diagnostic at the differential input. No symbol or score information."""
from bisect import bisect_right
from math import fsum, isfinite

UI=1/112e9
TAPS={'FIR2':(1.039050448939695,-0.11381722753094344),
      'FIR4':(1.039050448939695,-0.0996008282574347,-0.018720624733725696,0.004504225460216966)}

TAPS.update({'DCMATCH': (0.8906146705197385, -0.0853721385063726, -0.016046249771764883, 0.0038607646801859705), 'TAPSHIFT': (0.8772218133768814, -0.07197928136351546, -0.016046249771764883, 0.0038607646801859705)})

TAPS.update({'DECODETAP': (0.8772218133768814, -0.07197928136351546, -0.016046249771764883, 0.0038607646801859705), 'LOCALRESET': (0.8772218133768814, -0.07197928136351546, -0.016046249771764883, 0.0038607646801859705)})

def require(ok):
    if not ok:
        raise ValueError("Unexpected differential input or FIR")

def read_wave(lines,name):
    i,=[i for i,line in enumerate(lines) if line.startswith(name+b' ')]
    end=next((j for j in range(i,len(lines)) if b']' in lines[j]),None)
    require(end is not None and lines[end].strip().endswith(b']'))
    wave=b' '.join(lines[i:end+1]).split(b'wave=[')
    require(len(wave)==2 and b'type=pwl' in wave[0])
    values=list(map(float,wave[1].split(b']')[0].replace(b'\\',b' ').split()))
    t,v=values[::2],values[1::2]
    require(2<=len(t)==len(v) and t[0]==0 and all(isfinite(x) for x in values)
            and all(a<b for a,b in zip(t,t[1:])))
    return i,end+1,t,v

def correction(t,x,taps):
    require(taps in TAPS.values() and len(x)==len(t))
    def at(a):
        if a<=0: return x[0]
        if a>=t[-1]: return x[-1]
        j=bisect_right(t,a)
        return x[j-1]+(x[j]-x[j-1])*((a-t[j-1])/(t[j]-t[j-1]))
    # Both arms have the same knots. Merge only round-off in coincident times.
    grid=[]
    for a in sorted(k+j*UI for j in range(4) for k in t if j==0 or k>0):
        if not grid or a-grid[-1]>1e-19: grid.append(a)
    delta=[fsum(c*at(a-j*UI) for j,c in enumerate(taps))-at(a) for a in grid]
    require(all(isfinite(z) and abs(z)<0.02 for z in delta))
    return grid,delta

def series(side,t,delta,scale):
    # Positive terminal toward the resistor. Keep independent source probes intact.
    pairs=[('%.17g %.17g'%(a,scale*b)).encode('ascii') for a,b in zip(t,delta)]
    body=b' \\\n    '.join(b' '.join(pairs[j:j+12]) for j in range(0,len(pairs),12))
    return b'VTIff'+side+b' (ti_ff'+side+b' src'+side+b') vsource type=pwl wave=['+body+b']\n'

def apply_fir(raw,taps):
    require(b'ti_ff' not in raw and b'VTIff' not in raw)
    lines=raw.splitlines(keepends=True)
    _,_,t,p=read_wave(lines,b'V_srcp')
    _,_,u,n=read_wave(lines,b'V_srcn')
    require(t==u)
    grid,d=correction(t,[a-b for a,b in zip(p,n)],taps)
    for s,k in ((b'p',.5),(b'n',-.5)):
        i,=[i for i,l in enumerate(lines) if l.startswith(b'RTIin'+s+b' ')]
        row=lines[i]
        require(row.count(b'src'+s)==1 and row.count(b'ti_bus'+s)==1 and row.rstrip().endswith(b'r=1'))
        lines[i]=series(s,grid,d,k)+row.replace(b'src'+s,b'ti_ff'+s)
    return b''.join(lines)

def restore(raw):
    lines=raw.splitlines(keepends=True)
    for s in (b'p',b'n'):
        i,j,_,_=read_wave(lines,b'VTIff'+s)
        require(lines[j].startswith(b'RTIin'+s+b' ') and lines[j].count(b'ti_ff'+s)==1)
        lines[i:j+1]=[lines[j].replace(b'ti_ff'+s,b'src'+s)]
    return b''.join(lines)
