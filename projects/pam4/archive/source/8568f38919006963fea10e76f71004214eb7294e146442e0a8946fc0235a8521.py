"""Read only verified slots. A missing case can never receive a score."""
"""Read-only reporting. Partial evidence is diagnostic and never becomes a complete family."""
from pathlib import Path
import sys,json,hashlib,math
HERE=Path(__file__).resolve().parent
MODES=('DECODETAP','LOCALRESET')
CMP=(504,453.5,396,324.5,258,188.5,108)
READ=(552,497.5,440,364.5,298,232.5,143)
TARGET=(64,0,127,31,96,63,65,85,42,1,126,64)
EPS=.01*.78125  # mV. Descriptive only.

PINS={'DECODETAP': {'0': '13b4fc0b13c37e10c8dc5ccde5ecdd7d027e14894ebd768c12d0dc8bf47a0dde', '1': '39fb24b5474803be74d8fbc13b67480377fa56c50d2354b8ac58b7fd3cd8ec32', '2': '86982ac511522360516234169528627b728497560130535ac7396ca1d3c10273', '3': 'ece88905ab4f789a0accde523240df7bc94d80b8129b34144f99b0e5c9a29c2c', '4': 'e92a0e5e3c3f43dc865aa622a1e981f9efde6e89a2f730e89d21555eb395395f', '5': 'e0ccf302ae662e1b17fe942704f7db3c62dc5ef4ceb5c1d039289dc58835791c'}, 'LOCALRESET': {'0': '1de991b4208e126485cd11945c7aaee5cbbe67bfa6926411563d219046354e38', '1': '0adf206b7b8d8f47eefc9263c303998cd62945bb0400fa3a90fef3df1fa7bf1a', '2': 'c7dd3ed10d056bf89fdb97ba6728ea426bbfc3b16be7e4679e80ad09fca9e1a0', '3': '8dcf6c1e204b806f0677b79e15c88dc8262b07e9ef4cac7db5d22921a01aed9d', '4': '784c3f09f5b7b8d31a066644144cc426a69dd02c973107d67cd5e13169004fd8', '5': '4197b9bd07d282b5353bf4d1cdbb8f65a30d6250fbf4750f8c781bd0564b8dbd'}}
BASE={'0/0': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.9163920445693, 'mX_mV': 173.87678263592346, 'register': 64, 'compare': -0.9615000542049756, 'plus5': -1.0725869215031025}, '0/1': {'prefix': [0, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.43705505160108, 'mX_mV': 172.21825305231977, 'register': 0, 'compare': -0.5258717538773681, 'plus5': -0.6953816367721402}, '0/2': {'prefix': [1, 1, 1, 1, 1, 1], 'q': 0, 'internal': 0, 'mQ_mV': 60.14599555080429, 'mX_mV': 64.67949032294162, 'register': 126, 'compare': 0.2563729586804584, 'plus5': 0.48975474975623}, '0/3': {'prefix': [0, 0, 1, 1, 1, 1], 'q': 1, 'internal': 1, 'mQ_mV': 166.1140833671073, 'mX_mV': 158.46665843353054, 'register': 31, 'compare': 0.8547894868867161, 'plus5': 1.0016156516953743}, '0/4': {'prefix': [1, 1, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.62320416024568, 'mX_mV': 172.8840140951908, 'register': 96, 'compare': -0.6833579745816678, 'plus5': -0.8101022403645857}, '0/5': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 176.13930573172752, 'mX_mV': 174.52323354232064, 'register': 64, 'compare': -1.1239389420612724, 'plus5': -1.2104966546752394}, '0/6': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 174.6533785253203, 'mX_mV': 170.6944953039103, 'register': 64, 'compare': -0.3045617618919323, 'plus5': -0.49795588544191105}, '0/7': {'prefix': [1, 0, 1, 0, 1, 1], 'q': 0, 'internal': 0, 'mQ_mV': 172.9702070578071, 'mX_mV': 168.14060323513576, 'register': 86, 'compare': -0.578222844533002, 'plus5': -0.25085085012563013}, '0/8': {'prefix': [0, 1, 0, 1, 0, 1], 'q': 0, 'internal': 0, 'mQ_mV': 154.83541020879017, 'mX_mV': 143.979763514394, 'register': 42, 'compare': -0.010636767960932048, 'plus5': 0.30302070258073854}, '0/9': {'prefix': [0, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.3680744324389, 'mX_mV': 171.96791786822348, 'register': 0, 'compare': -0.4819371779926769, 'plus5': -0.6577679410645487}, '0/10': {'prefix': [1, 1, 1, 1, 1, 1], 'q': 0, 'internal': 0, 'mQ_mV': 167.70669661182882, 'mX_mV': 160.62550513796702, 'register': 126, 'compare': -0.23677175833643105, 'plus5': 0.06311851475231833}, '0/11': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.36964455947486, 'mX_mV': 171.97433374204778, 'register': 64, 'compare': -0.4946863484510686, 'plus5': -0.6591005688462701}, '1/0': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.77142378416602, 'mX_mV': 173.40540921940132, 'register': 64, 'compare': -0.8519147850015543, 'plus5': -0.9595536422554005}, '1/1': {'prefix': [0, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 176.0091092901455, 'mX_mV': 174.14685648987145, 'register': 0, 'compare': -0.9591834154765593, 'plus5': -1.0975219562146776}, '1/2': {'prefix': [1, 1, 1, 1, 1, 1], 'q': 1, 'internal': 1, 'mQ_mV': 166.63788648470305, 'mX_mV': 159.16965365685525, 'register': 127, 'compare': 0.8168781921796153, 'plus5': 1.0160747255239357}, '1/3': {'prefix': [0, 0, 1, 1, 1, 1], 'q': None, 'internal': None, 'mQ_mV': -267.864537784792, 'mX_mV': -205.41280540242042, 'register': 30, 'compare': 0.37809127106265805, 'plus5': 0.5527990183488782}, '1/4': {'prefix': [1, 1, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 173.87322303493977, 'mX_mV': 169.4990746513896, 'register': 96, 'compare': -0.20363641890298823, 'plus5': -0.3834468641243802}, '1/5': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 176.4458684360717, 'mX_mV': 175.30724372693948, 'register': 64, 'compare': -1.4334089763030988, 'plus5': -1.5056806441975823}, '1/6': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 172.39154452368226, 'mX_mV': 167.27583775127343, 'register': 64, 'compare': 0.007112672480957372, 'plus5': -0.22563621830795455}, '1/7': {'prefix': [1, 0, 1, 0, 1, 1], 'q': 0, 'internal': 0, 'mQ_mV': 174.7033129638274, 'mX_mV': 170.77457796718375, 'register': 86, 'compare': -0.8410948389137047, 'plus5': -0.47753677484081436}, '1/8': {'prefix': [0, 1, 0, 1, 0, 1], 'q': 0, 'internal': 0, 'mQ_mV': 92.68182097296426, 'mX_mV': 87.31472351752213, 'register': 42, 'compare': 0.18173161936670112, 'plus5': 0.4717264992724495}, '1/9': {'prefix': [0, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.91446010764412, 'mX_mV': 173.8552457004423, 'register': 0, 'compare': -0.8719686898367627, 'plus5': -1.0203237597029329}, '1/10': {'prefix': [1, 1, 1, 1, 1, 1], 'q': 1, 'internal': 1, 'mQ_mV': 11.543986217179167, 'mX_mV': 33.75692995563969, 'register': 127, 'compare': 0.3599641627524761, 'plus5': 0.6047063133178199}, '1/11': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.91811314722963, 'mX_mV': 173.86898757892862, 'register': 64, 'compare': -0.8941429374650625, 'plus5': -1.0227252423815116}, '3/0': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.9158509836584, 'mX_mV': 173.8749893990398, 'register': 64, 'compare': -0.9610183269973049, 'plus5': -1.0721480926985123}, '3/1': {'prefix': [0, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.53026759529246, 'mX_mV': 172.55350246469393, 'register': 0, 'compare': -0.5883239362505037, 'plus5': -0.7501226575529927}, '3/2': {'prefix': [1, 1, 1, 1, 1, 1], 'q': None, 'internal': None, 'mQ_mV': -178.28950306292825, 'mX_mV': -107.63594658487818, 'register': 126, 'compare': 0.3141621940536652, 'plus5': 0.5417764504418301}, '3/3': {'prefix': [0, 0, 1, 1, 1, 1], 'q': 1, 'internal': 1, 'mQ_mV': 165.1456391808351, 'mX_mV': 157.1721626480897, 'register': 31, 'compare': 0.8264087238372895, 'plus5': 0.9754641635565804}, '3/4': {'prefix': [1, 1, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.58007158433873, 'mX_mV': 172.73165084674383, 'register': 96, 'compare': -0.6516900646655586, 'plus5': -0.7822079846831684}, '3/5': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 176.13923032502748, 'mX_mV': 174.52292839632267, 'register': 64, 'compare': -1.1238699530609892, 'plus5': -1.2104321098736364}, '3/6': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 174.64572576741045, 'mX_mV': 170.68236143075367, 'register': 64, 'compare': -0.3030562205565275, 'plus5': -0.496665548889041}, '3/7': {'prefix': [1, 0, 1, 0, 1, 1], 'q': 0, 'internal': 0, 'mQ_mV': 172.75181074096398, 'mX_mV': 167.81443945535176, 'register': 86, 'compare': -0.5522415929231101, 'plus5': -0.22933468193218687}, '3/8': {'prefix': [0, 1, 0, 1, 0, 1], 'q': 0, 'internal': 0, 'mQ_mV': 157.26958746303902, 'mX_mV': 147.01252272424165, 'register': 42, 'compare': -0.04112863537625344, 'plus5': 0.2776219750982136}, '3/9': {'prefix': [0, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.4663991041632, 'mX_mV': 172.3231832033065, 'register': 0, 'compare': -0.544387400629148, 'plus5': -0.7122857529022895}, '3/10': {'prefix': [1, 1, 1, 1, 1, 1], 'q': 0, 'internal': 0, 'mQ_mV': 165.99465471680986, 'mX_mV': 158.30516563078302, 'register': 126, 'compare': -0.17365854738761755, 'plus5': 0.11743252075802957}, '3/11': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.36684460365973, 'mX_mV': 171.96406846661884, 'register': 64, 'compare': -0.4929645799483069, 'plus5': -0.6576159728110724}, '4/0': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 176.19268660517105, 'mX_mV': 174.68618136290425, 'register': 64, 'compare': -1.2559020301408736, 'plus5': -1.3200799240855758}, '4/1': {'prefix': [0, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 174.71564098312743, 'mX_mV': 170.78925617866048, 'register': 0, 'compare': -0.2814524968063097, 'plus5': -0.5076173420427494}, '4/2': {'prefix': [1, 1, 1, 1, 1, 1], 'q': 0, 'internal': 0, 'mQ_mV': 111.18002630160163, 'mX_mV': 101.61592540614454, 'register': 126, 'compare': 0.18442488524260625, 'plus5': 0.4477633946738706}, '4/3': {'prefix': [0, 0, 1, 1, 1, 1], 'q': 1, 'internal': 1, 'mQ_mV': 166.6044040889017, 'mX_mV': 159.12727837087309, 'register': 31, 'compare': 0.8923931020199234, 'plus5': 1.0164853922915427}, '4/4': {'prefix': [1, 1, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.72460471996885, 'mX_mV': 173.23540640706543, 'register': 96, 'compare': -0.7838712162553065, 'plus5': -0.879588749981508}, '4/5': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 176.07585759736457, 'mX_mV': 174.34248853542354, 'register': 64, 'compare': -1.0438959337371898, 'plus5': -1.1535388879566426}, '4/6': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.30259784866917, 'mX_mV': 171.73129934999133, 'register': 64, 'compare': -0.47136164843004735, 'plus5': -0.625863792139512}, '4/7': {'prefix': [1, 0, 1, 0, 1, 1], 'q': 0, 'internal': 0, 'mQ_mV': 171.57469686015668, 'mX_mV': 166.08044626837855, 'register': 86, 'compare': -0.41894399694740514, 'plus5': -0.1304324114304336}, '4/8': {'prefix': [0, 1, 0, 1, 0, 1], 'q': 0, 'internal': 0, 'mQ_mV': 167.48045271984478, 'mX_mV': 160.31315381198812, 'register': 42, 'compare': -0.2921199787451769, 'plus5': 0.07223593115861604}, '4/9': {'prefix': [0, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 174.20036239030253, 'mX_mV': 169.99595494904526, 'register': 0, 'compare': -0.18486774216114554, 'plus5': -0.42661720970681927}, '4/10': {'prefix': [1, 1, 1, 1, 1, 1], 'q': 0, 'internal': 0, 'mQ_mV': 168.84628097959268, 'mX_mV': 162.19879598062707, 'register': 126, 'compare': -0.3141336536181143, 'plus5': 0.01856122243361824}, '4/11': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.38066547213805, 'mX_mV': 172.0138065967193, 'register': 64, 'compare': -0.48474409295738496, 'plus5': -0.6637448862479687}, '5/0': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.88342197666293, 'mX_mV': 173.7720607965324, 'register': 64, 'compare': -0.9474175392074358, 'plus5': -1.046565350705805}, '5/1': {'prefix': [0, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.69777118267007, 'mX_mV': 173.14189499200785, 'register': 0, 'compare': -0.7012816460090789, 'plus5': -0.859927251562226}, '5/2': {'prefix': [1, 1, 1, 1, 1, 1], 'q': 1, 'internal': 1, 'mQ_mV': 136.9579240009233, 'mX_mV': 124.14607049617086, 'register': 127, 'compare': 0.48937017873333843, 'plus5': 0.7179899949759374}, '5/3': {'prefix': [0, 0, 1, 1, 1, 1], 'q': 1, 'internal': 1, 'mQ_mV': 130.9278398773497, 'mX_mV': 118.53602039472257, 'register': 31, 'compare': 0.5347680948605102, 'plus5': 0.7015592992773918}, '5/4': {'prefix': [1, 1, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.38384001524605, 'mX_mV': 172.02586183678702, 'register': 96, 'compare': -0.5368755018059801, 'plus5': -0.6674855382898386}, '5/5': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 176.45464859577487, 'mX_mV': 175.3278096345243, 'register': 64, 'compare': -1.4560774490270205, 'plus5': -1.5153330893613202}, '5/6': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 174.0951292550143, 'mX_mV': 169.836285264898, 'register': 64, 'compare': -0.21967133052487497, 'plus5': -0.41295662843640457}, '5/7': {'prefix': [1, 0, 1, 0, 1, 1], 'q': 0, 'internal': 0, 'mQ_mV': 175.3115708885574, 'mX_mV': 171.76496458729542, 'register': 86, 'compare': -0.9906141295148245, 'plus5': -0.6011229023694113}, '5/8': {'prefix': [0, 1, None, 1, 0, 1], 'q': None, 'internal': None, 'mQ_mV': -126.06673958186002, 'mX_mV': -60.740053314718864, 'register': 43, 'compare': 0.32969852934229493, 'plus5': 0.5823641457865278}, '5/9': {'prefix': [0, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.3340521777992, 'mX_mV': 171.84483501327196, 'register': 0, 'compare': -0.4379492628844446, 'plus5': -0.6404296726240091}, '5/10': {'prefix': [1, 1, 1, 1, 1, 1], 'q': 0, 'internal': 0, 'mQ_mV': 119.44756807943236, 'mX_mV': 108.45981114371821, 'register': 126, 'compare': 0.1803998418891979, 'plus5': 0.43671587832182013}, '5/11': {'prefix': [1, 0, 0, 0, 0, 0], 'q': 0, 'internal': 0, 'mQ_mV': 175.6821584808231, 'mX_mV': 173.08931091935474, 'register': 64, 'compare': -0.6963509842148596, 'plus5': -0.8483152004433805}}
B4={'prefix': [0, 1], 'q': None, 'internal': 0, 'mQ_mV': -10.194287936101318, 'mX_mV': 36.66009825841883, 'register': 43, 'compare': 1.4406465433669382, 'plus5': -0.6810455144797061}

sha=lambda b:hashlib.sha256(b).hexdigest()

def need(ok,message):
    if not ok: raise ValueError(message)

def margin(p, n):
    # mV. For internal evidence use (y,x), reversing the buffer inversion.
    m0, m1 = min(180-p, n-720), min(p-720, 180-n)
    return (0 if m0 >= 0 else 1 if m1 >= 0 else None), max(m0, m1)


def extract_point(w, bit, conv, ps):
    t = w['time_s']
    lo, hi = w['trace_bracket_s']
    need(abs(t - conv/1.75e9 - ps*1e-12) <= 1e-18 and lo <= t <= hi and
         hi-lo <= 1.01*2.5e-13, 'Decision time or bracket')
    fraction = 0.0 if lo == hi else (t-lo)/(hi-lo)

    def v(node):
        a, b = w['bracket_voltage_V'][node]
        x = w['voltage_V'][node]
        need(all(math.isfinite(z) for z in (a,b,x)) and (lo != hi or a == b)
             and abs(x-(a+fraction*(b-a))) < 1e-10, 'Decision endpoint')
        return x * 1e3

    z = dict(x=v(f'XCMP{bit}.x'), y=v(f'XCMP{bit}.y'), qp=v(f'q{bit}p'), qn=v(f'q{bit}n'),
             sense=v('sensep')-v('sensen'), bottom=v(f'b{bit}p')-v(f'b{bit}n'),
             main=v('mp')-v('mn'), low=v('lp')-v('ln'), clk=v(f'clk{bit}'),
             mid=v(f'qmid{bit}p')-v(f'qmid{bit}n'), decode=v(f'qdecode{bit}p')-v(f'qdecode{bit}n'))
    for k, value in [('x_minus_y_V',z['x']-z['y']), ('rawp_minus_rawn_V',z['qp']-z['qn']),
                     ('sensep_minus_sensen_V',z['sense']), ('bottomp_minus_bottomn_V',z['bottom']),
                     ('mp_minus_mn_V',z['main']), ('lp_minus_ln_V',z['low'])]:
        need(abs(w[k]*1e3-value) < 1e-7, 'Stored differential')
    return z




def observation(prefix,reg,bit,points):
    p=points['read']
    x,mx=margin(p['y'],p['x'])
    q,mq=margin(p['qp'],p['qn'])
    return dict(prefix=prefix,register=reg,bit=bit,q=q,internal=x,mX_mV=mx,mQ_mV=mq,
                read_diff_q_mV=p['qp']-p['qn'],absXY_mV=abs(p['x']-p['y']),samples_mV=points)

def collect(root,job):
    import study_run as core, bridge_direct as bridge
    need(root.resolve(strict=True)==root and job.isdecimal(),'Invalid location or ID')
    report=core.report(root)
    mode=core.design.MODES[0]
    need(report['accepted_arrays']=={'A':job} and report['diagnostic_only'] and
         report['stage_frontend_pass'] is report['full_112gs_adc_pass'] is None and
         not report['passing_hardware_groups'],'Receipt or status')
    cases={}
    for i,c in enumerate(report['cases']):
        if c['state']!='measured': continue
        need(c['array_id']==job and c['case_index']==i and c['design']==core.design.case_spec(i)
             and c['portable_sha256']==PINS[mode][str(i)],'Wrong trial')
        slots=[bridge.slot(c['rows'][j],c['raw_decisions'][j],c['codes'][j],j) for j in range(12)]
        result=dict(budget=bridge.budget(c,slots),sha256={k:c[k] for k in
                    ('phase_sha256','retirement_sha256','measurements_sha256','portable_sha256')}, slots=[])
        for j,s in enumerate(slots):
            bits=s['bits']
            checks=[]
            for h,b in enumerate(range(6,-1,-1)):
                w=c['rows'][j]['decision_witness']['b'+str(b)]
                pts={k:extract_point(w[k],b,j,ps) for k,ps in zip(('pre','compare','plus5','read'),
                     (CMP[b]-.5,CMP[b],CMP[b]+5,READ[b]),strict=True)}
                obs=observation(bits[:h],s['registered_565_code'],b,pts)
                need(obs['q']==bits[h],'Read polarity')
                if b in (4,3,0) or bits[h] is None: checks.append(obs)
            result['slots'].append(dict(conversion=j,target=TARGET[j],bits=bits,register=s['registered_565_code'],
                handoff_lsb=[s['values']['handoff'+p+'_lsb'] for p in ('55','65')],checks=checks))
        cases[str(i)]=result
    need(0<len(cases)==report['completed_cases']<=6,'No verified measurements')
    return dict(mode=mode,job=job,cases=cases,missing=[i for i in range(6) if str(i) not in cases],
                source={k:report[k] for k in ('submission_sha256','manifest_sha256','authorization_sha256','approval_sha256')},
                diagnostic_only=True,stage_frontend_pass=None,full_112gs_adc_pass=None)

def registered(r):
    reg=r['register']
    return reg is not None and all(bit==((reg>>(6-h))&1) for h,bit in enumerate(r['prefix']+[r['q']]))


def checks(slot,b):
    return next(x for x in slot['checks'] if x['bit']==b)

def compact(r):
    return {k:r[k] for k in ('prefix','q','internal','mQ_mV','mX_mV','register')} | {
        k:r['samples_mV'][k]['sense'] for k in ('compare','plus5')}

def compare(old,new):
    x,y=compact(new),old
    delta={k:x[k]-y[k] for k in ('compare','plus5')}
    return dict(same_drive_and_prefix=None not in y['prefix'] and x['prefix']==y['prefix'] and
        max(map(abs,delta.values()))<=EPS, sense_delta_mV=delta,
        dMX_mV=x['mX_mV']-y['mX_mV'],dMQ_mV=x['mQ_mV']-y['mQ_mV'])

def b4_check(r):
    diff=compare(B4,r)
    if not diff['same_drive_and_prefix']:label='confounded'
    elif r['internal']!=0 or r['register'] is None or r['register']>>4!=2: label='direction_or_register_changed'
    elif r['q'] is None:label='q_missing'
    elif r['q']==0:label='restored'
    else:label='inconsistent'
    return dict(**diff,verdict=label,trial=compact(r))

def xy(r,k):
    p=r['samples_mV'][k]
    return p['y']-p['x']

def reset_check(a,b):
    d=compare(compact(a),b)
    pre=[r['samples_mV']['pre'] for r in (a,b)]
    d.update(pre_yx_mV=[xy(r,'pre') for r in (a,b)],cmp_yx_mV=[xy(r,'compare') for r in (a,b)],
             plus5_yx_mV=[xy(r,'plus5') for r in (a,b)],
             delta_abs_yx5_mV=abs(xy(b,'plus5'))-abs(xy(a,'plus5')),
             pre_high=all(min(p['x'],p['y'])>=720 for p in pre),
             pre_delta_yx_mV=xy(b,'pre')-xy(a,'pre'),
             reference=compact(a),trial=compact(b))
    if not d['same_drive_and_prefix']:label='confounded'
    elif not d['pre_high'] or abs(d['pre_delta_yx_mV'])>EPS:label='reset_changed'
    elif a['q'] is not None:
        if b['q'] is None:label='new_miss'
        elif not registered(a) or not registered(b) or b['internal']!=b['q']:label='inconsistent'
        elif b['q']!=a['q']:label='flip'
        else:label='preserved'
    elif b['q'] is not None:
        label='restored' if registered(b) and b['q']==b['internal'] else 'inconsistent'
    elif b['internal'] is None:label='internal_still_weak'
    else:label='q_still_missing'
    return dict(d,verdict=label)

def observation_summary(a,b):
    rows=[]
    recovery=[]
    for i in range(6):
        ca,cb=[d['cases'].get(str(i)) for d in (a,b)]
        if not ca and not cb:continue
        for j in range(12):
            sa,sb=[c['slots'][j] if c else None for c in (ca,cb)]
            key=f'{i}/{j}'
            if sa and key in BASE:
                r=checks(sa,0)
                ref=BASE[key]
                score=compare(ref,r)
                recovery.append(dict(case=i,conversion=j,target=TARGET[j],**score,
                  was_q=ref['q'],now_q=r['q'],now_internal=r['internal'],register_ok=registered(r)))
            if sa and sb:
                rows.append(dict(case=i,conversion=j,target=TARGET[j],**reset_check(checks(sa,0),checks(sb,0))))
    def keyrow(i,j):
        return next((r for r in rows if r['case']==i and r['conversion']==j),
                    dict(case=i,conversion=j,target=TARGET[j],verdict='unavailable'))
    focal=[keyrow(i,j) for i,j in ((1,3),(3,2),(5,8))]
    for row in focal:
        if row['verdict']!='unavailable':
            row['common_missing']=row['reference']['q'] is None
    primary=focal[:2]
    if any(row['verdict'] in ('unavailable','confounded','reset_changed') or not row.get('common_missing') for row in primary):
        decision='inconclusive'
    elif all(row['verdict']=='restored' for row in primary):
        decision='both_restored'
    else:
        decision='not_sufficient'
    b4={}
    for d in (a,b):
        c=d['cases'].get('5')
        if not c:
            b4[d['mode']]=dict(verdict='unavailable')
            continue
        slot=c['slots'][8]
        pts=checks(slot,3)['samples_mV']
        b4[d['mode']]=dict(**b4_check(checks(slot,4)),bits=slot['bits'],
            b4_read=checks(slot,4)['samples_mV']['read'],
            b3_pre_cmp_plus5={k:{node:pts[k][node] for node in ('main','sense')} for k in ('pre','compare','plus5')})
    return dict(focal=focal,b0_decision=decision,b4_vs_857240=b4,matched_rows=rows,
         first_vs_857240=recovery,missing={d['mode']:d['missing'] for d in (a,b)},
         diagnostic_only=True,stage_frontend_pass=None,full_112gs_adc_pass=None)
def joined(a,b):
    for trial,mode in zip((a,b),MODES,strict=True):
        need(trial['mode']==mode and trial['diagnostic_only'] is True and
             trial['stage_frontend_pass'] is trial['full_112gs_adc_pass'] is None and
             trial['job'].isdecimal() and trial['job'] not in ('857234','857240','857403','857409'),'Wrong arm')
        need(trial['cases'] and set(trial['cases'])=={str(i) for i in range(6) if i not in trial['missing']},'Inventory')
        need(trial['missing']==[i for i in range(6) if str(i) not in trial['cases']],'Invalid missing list')
        for i,c in trial['cases'].items():
            need(c['sha256']['portable_sha256']==PINS[mode][i] and len(c['slots'])==12,'Wrong input')
            for j,s in enumerate(c['slots']):
                need(s['conversion']==j and s['target']==TARGET[j] and len(s['bits'])==7,'Slot key')
                need([r['bit'] for r in s['checks']]==[6-h for h,x in enumerate(s['bits']) if x is None or 6-h in (4,3,0)],'Coverage')
                for r in s['checks']:
                    h=6-r['bit']
                    need(set(r['samples_mV'])=={'pre','compare','plus5','read'} and
                         all(set(p)=={'x','y','qp','qn','sense','bottom','main','low','clk','mid','decode'} and
                         all(type(v) in (int,float) and math.isfinite(v) for v in p.values()) for p in r['samples_mV'].values()),'Bad observation')
                    need(r==observation(s['bits'][:h],s['register'],r['bit'],r['samples_mV']) and r['q']==s['bits'][h],'Inconsistent bit')
    need(a['job']!=b['job'],'Repeated job')
    return observation_summary(a,b)

def load(path,h):
    p=Path(path)
    need(p.is_file() and not p.is_symlink(),'File required')
    data=p.read_bytes()
    need(sha(data)==h.lower(),'Fingerprint mismatch')
    return json.loads(data)

if __name__=='__main__':
    cmd,*args=sys.argv[1:]
    if cmd=='collect' and len(args)==2:
        result=collect(Path(args[0]),args[1])
    elif cmd=='join' and len(args)==4:
        result=joined(load(*args[:2]),load(*args[2:]))
        result['inputs_sha256']=args[1::2]
    else:
        sys.exit('collect ROOT ARRAY_ID | join FIRST_FILE FIRST_SHA SECOND_FILE SECOND_SHA')
    print(json.dumps(result,indent=1,sort_keys=True,allow_nan=False))

