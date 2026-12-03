import math, json, os, datetime

OUT = '/home/claude/canvas/project'
TT = 11560          # flight duration s (03:12:40)
TC = 6157           # cursor (01:42:37)

def hms(t):
    t = int(round(t)); return f"{t//3600:02d}:{t%3600//60:02d}:{t%60:02d}"
def hm(t):
    t = int(round(t)); return f"{t//3600:02d}:{t%3600//60:02d}"
def f1(v, plus=False):
    s = f"{v:.1f}"
    if s == '-0.0': s = '0.0'
    if plus and v > 0: s = '+' + s
    return s.replace('-', '−')
def rgba(h, a):
    h = h.lstrip('#')
    if len(h) == 3: h = ''.join(c*2 for c in h)
    return f"rgba({int(h[0:2],16)},{int(h[2:4],16)},{int(h[4:6],16)},{a})"

# ---------------------------------------------------------------- data
def _base(t):
    x = t / TT
    m = 8 + 3.5*math.sin(2*math.pi*x*5.3+0.7) + 2.0*math.sin(2*math.pi*x*13.1+1.9) + 1.2*math.sin(2*math.pi*x*31+0.3)
    for c, w, d in [(2390,140,11),(8720,260,14),(10700,40,9),(4300,300,5)]:
        m -= d*math.exp(-((t-c)/w)**2)
    return m
_adj = 2.4 - _base(TC)
def margin(t): return _base(t) + _adj*math.exp(-((t-TC)/500)**2)
def pr_pred(t): return margin(t) - 121.0
def noise_h(t):
    return (math.sin(t*12.9898)*43758.5453) % 1.0
def pr_meas(t):
    if 7400 <= t <= 7900: return None
    return pr_pred(t) - 0.6 + 2.2*(noise_h(t)-0.5) + 0.8*math.sin(t/210)
def state(m): return 'good' if m >= 3.0 else ('marg' if m >= 0 else 'fail')

NS = 1200
TS = [TT*i/NS for i in range(NS+1)]
MS = [margin(t) for t in TS]
MMIN, MMAX = min(MS), max(MS)
def runs(t0=0, t1=TT, n=900):
    ts = [t0+(t1-t0)*i/n for i in range(n+1)]
    out = []; cur = None; st = None
    for t in ts:
        s = state(margin(t))
        if s != st:
            if cur: cur[2] = t; out.append(cur)
            cur = [s, t, t]; st = s
    cur[2] = t1; out.append(cur)
    return out
OUTAGES = [(a, b) for s, a, b in runs() if s == 'fail']

FLAGS = [
    dict(id='F1', t0=5700, t1=6680, kind='Model validity', at=True,
         text='Propagation model used outside its validity range',
         detail='ITM 1.2.2: building clutter on path not represented; diffraction from P.526 Deygout added separately.', row='btl'),
    dict(id='F2', t0=6130, t1=6235, kind='Input data', at=True,
         text='Attitude data missing for this interval',
         detail='UA-01 log: no attitude samples 01:42:10–01:43:55. Tx gain uses interpolated attitude.', row='gtx'),
    dict(id='F3', t0=725, t1=760, kind='Input data', at=False, text='Attitude data missing', detail='', row='gtx'),
    dict(id='F4', t0=7400, t1=7900, kind='Measured data', at=False, text='Measured RSSI log gap', detail='', row=None),
    dict(id='F5', t0=8400, t1=8910, kind='Model validity', at=False, text='Propagation model outside validity range', detail='', row='btl'),
]

ROWS = [
    dict(k='tx',  label='Transmit power',          v=10.0,   u='dBW', src='UA-01 radio config: 10.0 W', mn=10.0, mx=10.0, lvl=10.0),
    dict(k='feed',label='Feeder loss',             v=-2.1,   u='dB',  src='Tx cable assembly datasheet, 2450 MHz', mn=-2.1, mx=-2.1, lvl=7.9),
    dict(k='gtx', label='Transmit antenna gain',   v=2.0,    u='dBi', src='AP-UA-1 pattern, az 213.4° el −4.1° (body)', flag='F2', mn=-14.8, mx=4.1, lvl=9.9, lvlname='EIRP'),
    dict(k='btl', label='Basic transmission loss', v=-142.0, u='dB',  src='ITM 1.2.2 + ITU-R P.526-15 Deygout', flag='F1', mn=-151.3, mx=-118.2, lvl=-132.1, exp=True),
    dict(k='fs',  label='Free-space',              v=-131.9, u='dB',  src='d = 38.4 km, f = 2450.0 MHz', sub=True, mn=-138.1, mx=-118.2),
    dict(k='dif', label='Diffraction',             v=-9.9,   u='dB',  src='2 edges: ridge 4.2 km, building 1.1 km', sub=True, flag='F1', mn=-18.6, mx=0.0),
    dict(k='gas', label='Atmospheric gases',       v=-0.2,   u='dB',  src='ITU-R P.676-13, 15 °C, 7.5 g/m³', sub=True, mn=-0.3, mx=0.0, last=True),
    dict(k='pol', label='Polarisation loss',       v=-0.5,   u='dB',  src='V/V, 7.2° relative tilt', mn=-3.0, mx=-0.1, lvl=-132.6),
    dict(k='grx', label='Receive antenna gain',    v=14.0,   u='dBi', src='AP-GS-1 sector, 3.2° off boresight', mn=-2.0, mx=14.6, lvl=-118.6),
    dict(k='pr',  label='Received power',          v=-118.6, u='dBW', res=True, src='Sum of terms above', mn=MMIN-121, mx=MMAX-121),
    dict(k='n',   label='Noise',                   v=-133.0, u='dBW', src='kTB, B = 5.0 MHz, NF = 4.0 dB', mn=-133.0, mx=-133.0),
    dict(k='snr', label='SNR',                     v=14.4,   u='dB',  res=True, src='Received power − noise', mn=MMIN+12, mx=MMAX+12),
    dict(k='req', label='Required SNR',            v=12.0,   u='dB',  src='QPSK r=1/2, BER 10⁻⁶, 2.0 dB impl. loss', mn=12.0, mx=12.0),
    dict(k='m',   label='Margin',                  v=2.4,    u='dB',  res=True, state=True, src='SNR − required SNR', mn=MMIN, mx=MMAX),
]

# term series for sparklines (consistent: Pr = sum of terms)
def s_gtx(t): return 2.0 + 1.6*math.sin((t-TC)/95) - 1.6*math.sin(0) + 0.7*math.sin((t-TC)/37)
def s_fs(t): return -131.9 + 0.9*math.sin((t-TC)/400)
def s_series(k, t):
    if k in ('tx',): return 10.0
    if k == 'feed': return -2.1
    if k == 'gtx': return s_gtx(t)
    if k == 'fs': return s_fs(t)
    if k == 'gas': return -0.2
    if k == 'pol': return -0.5 + 0.25*math.sin((t-TC)/150)
    if k == 'grx': return 14.0 - 0.4*math.sin((t-TC)/300)**2
    rest = 10.0-2.1+s_gtx(t)+s_fs(t)-0.2+(-0.5+0.25*math.sin((t-TC)/150))+(14.0-0.4*math.sin((t-TC)/300)**2)
    pr = pr_pred(t)
    dif = pr - rest
    if k == 'dif': return dif
    if k == 'btl': return s_fs(t) + dif - 0.2
    if k == 'pr': return pr
    if k == 'n': return -133.0
    if k == 'snr': return pr + 133.0
    if k == 'req': return 12.0
    if k == 'm': return margin(t)

# ---------------------------------------------------------------- themes
FONT_MONO = "'JetBrains Mono','IBM Plex Mono','SF Mono','Cascadia Mono',Menlo,Consolas,'DejaVu Sans Mono',monospace"
FONT_SANS = "'Inter','Segoe UI','Helvetica Neue',Arial,'Noto Sans','DejaVu Sans',sans-serif"
FONT_PLEX = "'IBM Plex Sans','Segoe UI',system-ui,'Noto Sans','DejaVu Sans',sans-serif"
FONT_PLEXM = "'IBM Plex Mono','JetBrains Mono',Menlo,Consolas,'DejaVu Sans Mono',monospace"

# Globe always uses the on-imagery palette (imagery does not change with theme)
G = dict(good='#5aa6f5', marg='#f2c14e', fail='#e2508a', flag='#c2b3f7', casing='#0b0e11',
         bg='#1b2329', bg2='#222c33', grid='#2f3b44', grid2='#28333b', bld='#6b7782', bldtop='#8a96a1',
         label='#e9edf1', fut='#9aa5af')

TH = {
 'A_dark':  dict(name='Dark', bg='#0a0c0f', panel='#0f1317', panel2='#141a20', head='#0c1014', rule='#232b34', rule2='#1a2128', text='#d3dae2', dim='#8b97a4', faint='#4f5a66', good='#5aa6f5', marg='#f2c14e', fail='#d6467c', flag='#b9a8f5', meas='#7fd1c1', cursor='#ffffff', sel='#16222e', selb='#2c4a66', btn='#151b21', dark=True),
 'A_light': dict(name='Light', bg='#e6e9ec', panel='#f6f7f8', panel2='#eceff2', head='#e0e4e8', rule='#c3cad1', rule2='#d8dde2', text='#12171d', dim='#4c5864', faint='#9aa4ae', good='#1f5fbf', marg='#a66300', fail='#9c1a4e', flag='#5b43b8', meas='#0f7365', cursor='#000000', sel='#d7e3f0', selb='#7fa3cc', btn='#e9edf0', dark=False),
 'B_light': dict(name='Light', bg='#f2f3f5', panel='#ffffff', panel2='#f7f8fa', head='#ffffff', rule='#dde1e6', rule2='#eceff2', text='#1a1e23', dim='#59636e', faint='#aab2bb', good='#1f5fbf', marg='#a66300', fail='#9c1a4e', flag='#5b43b8', meas='#0f7365', cursor='#1a1e23', sel='#eaf1fb', selb='#9dbbe3', btn='#ffffff', dark=False),
 'B_dark':  dict(name='Dark', bg='#14171b', panel='#1c2025', panel2='#21262c', head='#1c2025', rule='#2e353d', rule2='#262c33', text='#e4e8ec', dim='#9ca6b1', faint='#56606a', good='#5aa6f5', marg='#f2c14e', fail='#e2558a', flag='#b9a8f5', meas='#7fd1c1', cursor='#ffffff', sel='#22324a', selb='#3d5f8c', btn='#242a31', dark=True),
 'C_dusk':  dict(name='Dusk', bg='#1f242a', panel='#262c33', panel2='#2c333b', head='#232930', rule='#3a434d', rule2='#323a43', text='#dfe4e9', dim='#a5afba', faint='#5f6a76', good='#62aef7', marg='#f0c25a', fail='#e8608f', flag='#c2b3f7', meas='#86d4c5', cursor='#ffffff', sel='#33404e', selb='#6d8299', btn='#2f363f', trace='#ffffff', dark=True),
 'C_light': dict(name='Light', bg='#eceef1', panel='#fafbfc', panel2='#f1f3f5', head='#f4f6f8', rule='#d3d8de', rule2='#e3e7eb', text='#171b20', dim='#525c67', faint='#a0a9b2', good='#1f5fbf', marg='#a66300', fail='#9c1a4e', flag='#5b43b8', meas='#0f7365', cursor='#000000', sel='#e1e8f1', selb='#8aa3bf', btn='#ffffff', trace='#000000', dark=False),
}
DIR = {
 'A': dict(ui=FONT_MONO, num=FONT_MONO, fs=11.5, lfs=10, row=21, r=0, upper=True),
 'B': dict(ui=FONT_SANS, num=FONT_SANS, fs=14, lfs=13, row=33, r=8, upper=False),
 'C': dict(ui=FONT_PLEX, num=FONT_PLEX, fs=13, lfs=12, row=27, r=4, upper=False, idf=FONT_PLEXM),
}

# ---------------------------------------------------------------- primitives
ICONS = {
 'play':  '<path d="M5 3l8 5-8 5z" fill="{c}" stroke="none"/>',
 'pause': '<rect x="4" y="3" width="3" height="10" fill="{c}" stroke="none"/><rect x="9" y="3" width="3" height="10" fill="{c}" stroke="none"/>',
 'stepb': '<path d="M4 3v10M13 3L6 8l7 5z"/>',
 'stepf': '<path d="M12 3v10M3 3l7 5-7 5z"/>',
 'eye':   '<path d="M1.5 8s2.5-4.5 6.5-4.5S14.5 8 14.5 8 12 12.5 8 12.5 1.5 8 1.5 8z"/><circle cx="8" cy="8" r="2"/>',
 'eyeoff':'<path d="M1.5 8s2.5-4.5 6.5-4.5S14.5 8 14.5 8 12 12.5 8 12.5 1.5 8 1.5 8z"/><path d="M2.5 13.5l11-11"/>',
 'chevd': '<path d="M4 6l4 4 4-4"/>',
 'chevr': '<path d="M6 4l4 4-4 4"/>',
 'chevu': '<path d="M4 10l4-4 4 4"/>',
 'full':  '<path d="M2 6V2h4M10 2h4v4M14 10v4h-4M6 14H2v-4"/>',
 'plane': '<path d="M8 1.5v13M2 9l6-2.2L14 9M5.5 14.5L8 13.5l2.5 1"/>',
 'tower': '<path d="M8 5v9.5M5.5 14.5L8 7l2.5 7.5M4.6 2.6a4.8 4.8 0 0 0 0 4.8M11.4 2.6a4.8 4.8 0 0 1 0 4.8"/><circle cx="8" cy="5" r="1"/>',
 'ant':   '<path d="M8 7v7.5M4.5 2.5L8 7l3.5-4.5"/>',
 'link':  '<path d="M3.5 12.5l9-9"/><circle cx="3" cy="13" r="1.6"/><circle cx="13" cy="3" r="1.6"/>',
 'file':  '<path d="M4 1.5h5l3 3v10H4z"/><path d="M9 1.5v3h3"/>',
 'layers':'<path d="M8 2l6 3-6 3-6-3z"/><path d="M2 8l6 3 6-3"/><path d="M2 11l6 3 6-3"/>',
 'target':'<circle cx="8" cy="8" r="4.5"/><path d="M8 1v3M8 12v3M1 8h3M12 8h3"/>',
 'pr':    '<rect x="2" y="2.5" width="12" height="11"/><path d="M10 2.5v11"/>',
 'pl':    '<rect x="2" y="2.5" width="12" height="11"/><path d="M6 2.5v11"/>',
 'pb':    '<rect x="2" y="2.5" width="12" height="11"/><path d="M2 10h12"/>',
 'search':'<circle cx="7" cy="7" r="4.5"/><path d="M10.5 10.5L14 14"/>',
 'gear':  '<circle cx="8" cy="8" r="2.2"/><path d="M8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2M3.4 3.4l1.4 1.4M11.2 11.2l1.4 1.4M3.4 12.6l1.4-1.4M11.2 4.8l1.4-1.4"/>',
 'tree':  '<path d="M3 2.5v11M3 5h4M3 10h4"/><rect x="7" y="3.5" width="6" height="3"/><rect x="7" y="8.5" width="6" height="3"/>',
 'db':    '<ellipse cx="8" cy="4" rx="5" ry="2"/><path d="M3 4v8c0 1.1 2.2 2 5 2s5-.9 5-2V4M3 8c0 1.1 2.2 2 5 2s5-.9 5-2"/>',
 'flag':  '<path d="M8 1.8L14.2 8 8 14.2 1.8 8z"/><circle cx="8" cy="8" r="1.3" fill="{c}" stroke="none"/>',
 'compass':'<circle cx="8" cy="8" r="6.5"/><path d="M8 3l2 5H6z" fill="{c}" stroke="none"/><path d="M8 13l-2-5h4z"/>',
 'top':   '<rect x="3" y="3" width="10" height="10"/><circle cx="8" cy="8" r="1.5"/>',
 'follow':'<path d="M8 2v4M8 10v4M2 8h4M10 8h4"/><circle cx="8" cy="8" r="2"/>',
 'orbit': '<ellipse cx="8" cy="8" rx="6.5" ry="3"/><circle cx="8" cy="8" r="1.5"/>',
 'grip':  '<circle cx="6" cy="4" r=".9"/><circle cx="10" cy="4" r=".9"/><circle cx="6" cy="8" r=".9"/><circle cx="10" cy="8" r=".9"/><circle cx="6" cy="12" r=".9"/><circle cx="10" cy="12" r=".9"/>',
 'ruler': '<path d="M2 11L11 2l3 3-9 9z"/><path d="M5 8l1.5 1.5M7 6l1.5 1.5M9 4l1.5 1.5"/>',
 'sigma': '<path d="M12 3H4l4.5 5L4 13h8"/>',
 'check': '<path d="M3 8.5l3 3 7-7"/>',
}
def icon(name, sz=14, c='currentColor', sw=1.4):
    body = ICONS[name].replace('{c}', c)
    return f'<svg width="{sz}" height="{sz}" viewBox="0 0 16 16" fill="none" stroke="{c}" stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="display: block; flex: none">{body}</svg>'

def glyph(st, c, sz=10, bg=None):
    """Shape-coded margin state: good=circle, marginal=triangle, failed=square with cross."""
    if st == 'good':
        b = f'<circle cx="6" cy="6" r="4.6" fill="{c}"/>'
    elif st == 'marg':
        b = f'<path d="M6 1.2L11 10.5H1z" fill="{c}"/>'
    else:
        b = f'<rect x="1.4" y="1.4" width="9.2" height="9.2" fill="none" stroke="{c}" stroke-width="1.6"/><path d="M3.6 3.6l4.8 4.8M8.4 3.6L3.6 8.4" stroke="{c}" stroke-width="1.6"/>'
    return f'<svg width="{sz}" height="{sz}" viewBox="0 0 12 12" aria-hidden="true" style="display: block; flex: none">{b}</svg>'

STN = {'good': 'Good', 'marg': 'Marginal', 'fail': 'Failed'}

def flagbadge(fid, T, D, small=False):
    fs = D['lfs'] - (1 if small else 0)
    return (f'<span style="display: inline-flex; align-items: center; gap: 3px; padding: 0 4px; height: {fs+5}px; border: 1px dashed {T["flag"]}; '
            f'border-radius: {min(D["r"],3)}px; color: {T["flag"]}; font-family: {D.get("idf", D["num"])}; font-size: {fs}px; line-height: 1; white-space: nowrap">'
            f'{icon("flag", fs, T["flag"], 1.3)}{fid}</span>')

def lbl(text, T, D, extra=''):
    if D['upper']:
        return f'<span style="font-size: {D["lfs"]}px; letter-spacing: 0.08em; text-transform: uppercase; color: {T["dim"]}; {extra}">{text}</span>'
    return f'<span style="font-size: {D["lfs"]}px; font-weight: 600; color: {T["dim"]}; {extra}">{text}</span>'

def ibtn(name, T, D, label, sz=28, active=False, isz=14):
    bg = T['sel'] if active else 'transparent'
    bd = T['selb'] if active else 'transparent'
    return (f'<button type="button" aria-label="{label}" title="{label}" style="width: {sz}px; height: {sz}px; display: inline-flex; align-items: center; justify-content: center; '
            f'background: {bg}; border: 1px solid {bd}; border-radius: {D["r"]//2 if D["r"] else 0}px; color: {T["text"] if active else T["dim"]}; padding: 0; cursor: pointer">{icon(name, isz)}</button>')

# ---------------------------------------------------------------- SVG pieces
def svg_open(w, h, label, font):
    return f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{label}" style="display: block; font-family: {font}">'

def hatch_defs(uid, T):
    return (f'<defs>'
            f'<pattern id="hf{uid}" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="6" height="6" fill="{rgba(T["fail"],0.16)}"/><path d="M0 0V6" stroke="{T["fail"]}" stroke-width="1.6" stroke-opacity="0.75"/></pattern>'
            f'<pattern id="hm{uid}" width="5" height="5" patternUnits="userSpaceOnUse"><rect width="5" height="5" fill="{T["marg"]}"/><circle cx="2.5" cy="2.5" r="1" fill="{T["panel"]}" fill-opacity="0.75"/></pattern>'
            f'<pattern id="hx{uid}" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="5" height="5" fill="{T["fail"]}"/><path d="M0 0V5M0 0H5" stroke="{T["panel"]}" stroke-width="1.4" stroke-opacity="0.8"/></pattern>'
            f'<pattern id="hg{uid}" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(-45)"><rect width="6" height="6" fill="{rgba(T["flag"],0.10)}"/><path d="M0 0V6" stroke="{T["flag"]}" stroke-width="1" stroke-opacity="0.22"/></pattern>'
            f'</defs>')

def ribbon(T, D, W, H, uid, t0v=None, t1v=None, cursor=True):
    """Overview scrub ribbon for the whole flight, margin state as fill + pattern."""
    font = D['num']
    s = svg_open(W, H, 'Flight overview: margin state over the whole flight', font) + hatch_defs(uid, T)
    x = lambda t: t / TT * W
    for st, a, b in runs():
        fill = {'good': T['good'], 'marg': f'url(#hm{uid})', 'fail': f'url(#hx{uid})'}[st]
        s += f'<rect x="{x(a):.1f}" y="3" width="{max(0.8, x(b)-x(a)):.1f}" height="{H-6}" fill="{fill}" fill-opacity="{0.55 if st=="good" else 1}"/>'
    if t0v is not None:
        s += f'<rect x="{x(t0v):.1f}" y="0.5" width="{x(t1v)-x(t0v):.1f}" height="{H-1}" fill="none" stroke="{T["text"]}" stroke-width="1.2"/>'
    if cursor:
        cx = x(TC)
        s += f'<path d="M{cx:.1f} 0V{H}" stroke="{T["cursor"]}" stroke-width="2"/><path d="M{cx-4:.1f} 0h8l-4 4z" fill="{T["cursor"]}"/>'
    return s + '</svg>'

def timeline_svg(T, D, W, H, uid, t0=0, t1=TT, fs=10, padL=56, show_terms=False):
    font = D['num']
    padR = 14; axH = 18; gap = 10
    vis = [f for f in FLAGS if not (f['t1'] < t0 or f['t0'] > t1)]
    rows_end = []; frow = {}
    for f in sorted(vis, key=lambda f: f['t0']):
        x0 = padL + (max(f['t0'], t0) - t0) / (t1 - t0) * (W - padL - padR)
        xe = x0 + 40 + (min(f['t1'], t1) - max(f['t0'], t0)) / (t1 - t0) * (W - padL - padR)
        for ri, e in enumerate(rows_end):
            if x0 > e + 4: rows_end[ri] = xe; frow[f['id']] = ri; break
        else:
            frow[f['id']] = len(rows_end); rows_end.append(xe)
    nrows = max(1, len(rows_end)); flagH = 6 + 13 * nrows
    avail = H - flagH - axH - gap - 6
    mh = avail * (0.6 if not show_terms else 0.5); ph = avail - mh
    yM0 = flagH + 4; yP0 = yM0 + mh + gap
    X = lambda t: padL + (t - t0) / (t1 - t0) * (W - padL - padR)
    mlo, mhi = -10, 20
    YM = lambda m: yM0 + (mhi - max(mlo, min(mhi, m))) / (mhi - mlo) * mh
    plo, phi = -135, -100
    YP = lambda p: yP0 + (phi - max(plo, min(phi, p))) / (phi - plo) * ph
    s = svg_open(W, H, 'Link margin and received power against time, with threshold, outages and flags', font) + hatch_defs(uid, T)
    # lane frames + grid
    for v in (-10, 0, 10, 20):
        y = YM(v)
        s += f'<path d="M{padL} {y:.1f}H{W-padR}" stroke="{T["rule2"]}" stroke-width="1"/>'
        s += f'<text x="{padL-6}" y="{y+3.5:.1f}" text-anchor="end" font-size="{fs}" fill="{T["dim"]}" style="font-variant-numeric: tabular-nums">{f1(v).replace(".0","")}</text>'
    for v in (-130, -120, -110):
        y = YP(v)
        s += f'<path d="M{padL} {y:.1f}H{W-padR}" stroke="{T["rule2"]}" stroke-width="1"/>'
        s += f'<text x="{padL-6}" y="{y+3.5:.1f}" text-anchor="end" font-size="{fs}" fill="{T["dim"]}" style="font-variant-numeric: tabular-nums">{f1(v).replace(".0","")}</text>'
    # outages
    for a, b in OUTAGES:
        if b < t0 or a > t1: continue
        a2, b2 = max(a, t0), min(b, t1)
        s += f'<rect x="{X(a2):.1f}" y="{yM0}" width="{max(1.5, X(b2)-X(a2)):.1f}" height="{mh:.1f}" fill="url(#hf{uid})"/>'
        s += f'<rect x="{X(a2):.1f}" y="{yP0:.1f}" width="{max(1.5, X(b2)-X(a2)):.1f}" height="{ph:.1f}" fill="url(#hf{uid})" opacity="0.6"/>'
    # flags lane
    for f in FLAGS:
        if f['t1'] < t0 or f['t0'] > t1: continue
        a, b = X(max(f['t0'], t0)), X(min(f['t1'], t1))
        w = max(2, b - a)
        s += f'<rect x="{a:.1f}" y="{yM0}" width="{w:.1f}" height="{mh:.1f}" fill="url(#hg{uid})"/>'
        ry = 1 + 13 * frow[f['id']]
        s += f'<path d="M{a:.1f} {yM0}V{ry+5}H{a+w:.1f}V{yM0}" fill="none" stroke="{T["flag"]}" stroke-width="1.2" stroke-dasharray="3 2"/>'
        s += f'<path d="M{a:.1f} {ry}l5 5-5 5-5-5z" fill="{T["panel"]}" stroke="{T["flag"]}" stroke-width="1.2"/>'
        s += f'<text x="{a+8:.1f}" y="{ry+9:.1f}" font-size="{fs}" fill="{T["flag"]}" style="paint-order: stroke; stroke: {T["panel"]}; stroke-width: 3px">{f["id"]}</text>'
    # thresholds
    s += f'<path d="M{padL} {YM(3):.1f}H{W-padR}" stroke="{T["marg"]}" stroke-width="1" stroke-dasharray="2 3"/>'
    s += f'<path d="M{padL} {YM(0):.1f}H{W-padR}" stroke="{T["fail"]}" stroke-width="1.4"/>'
    s += f'<text x="{W-padR-2}" y="{YM(0)+fs+3:.1f}" text-anchor="end" font-size="{fs}" fill="{T["dim"]}">Threshold 0.0 dB</text>'
    s += f'<text x="{W-padR-2}" y="{YM(3)-4:.1f}" text-anchor="end" font-size="{fs}" fill="{T["dim"]}">Marginal 3.0 dB</text>'
    # margin curve
    n = 700
    pts = [(X(t0+(t1-t0)*i/n), YM(margin(t0+(t1-t0)*i/n))) for i in range(n+1)]
    s += f'<polyline points="{" ".join(f"{a:.1f},{b:.1f}" for a,b in pts)}" fill="none" stroke="{T["text"]}" stroke-width="1.4" stroke-linejoin="round"/>'
    # Pr predicted + measured
    pts = [(X(t0+(t1-t0)*i/n), YP(pr_pred(t0+(t1-t0)*i/n))) for i in range(n+1)]
    s += f'<polyline points="{" ".join(f"{a:.1f},{b:.1f}" for a,b in pts)}" fill="none" stroke="{T["text"]}" stroke-width="1.3"/>'
    nm = 260 if (t1-t0) > 5000 else 180
    dots = ''
    for i in range(nm+1):
        t = t0 + (t1-t0)*i/nm
        v = pr_meas(t)
        if v is None: continue
        dots += f'<circle cx="{X(t):.1f}" cy="{YP(v):.1f}" r="1.4"/>'
    s += f'<g fill="{T["meas"]}">{dots}</g>'
    # lane titles
    s += f'<text x="{padL+6}" y="{yM0+12:.1f}" font-size="{fs}" fill="{T["dim"]}">Link margin (dB)</text>'
    s += f'<text x="{padL+6}" y="{yP0+12:.1f}" font-size="{fs}" fill="{T["dim"]}">Received power (dBW)</text>'
    # legend for Pr lane
    lx = padL + 10 + fs * 12
    s += f'<path d="M{lx} {yP0+8:.1f}h16" stroke="{T["text"]}" stroke-width="1.3"/><text x="{lx+20}" y="{yP0+12:.1f}" font-size="{fs}" fill="{T["dim"]}">Predicted</text>'
    s += f'<g fill="{T["meas"]}"><circle cx="{lx+86}" cy="{yP0+8:.1f}" r="1.6"/><circle cx="{lx+92}" cy="{yP0+8:.1f}" r="1.6"/><circle cx="{lx+98}" cy="{yP0+8:.1f}" r="1.6"/></g><text x="{lx+106}" y="{yP0+12:.1f}" font-size="{fs}" fill="{T["dim"]}">Measured (GCS RSSI log)</text>'
    # axis
    span = t1 - t0
    step = 1800 if span > 5000 else (300 if span > 1500 else 60)
    k = math.ceil(t0/step)*step
    yA = H - axH + 12
    s += f'<path d="M{padL} {H-axH:.1f}H{W-padR}" stroke="{T["rule"]}" stroke-width="1"/>'
    while k <= t1:
        xx = X(k)
        s += f'<path d="M{xx:.1f} {H-axH:.1f}v4" stroke="{T["rule"]}"/><text x="{xx:.1f}" y="{yA:.1f}" text-anchor="{"end" if xx > W-padR-20 else "middle"}" font-size="{fs}" fill="{T["dim"]}" style="font-variant-numeric: tabular-nums">{hm(k) if step>=300 else hms(k)}</text>'
        k += step
    # cursor
    if t0 <= TC <= t1:
        cx = X(TC)
        s += f'<path d="M{cx:.1f} 2V{H-axH:.1f}" stroke="{T["cursor"]}" stroke-width="1.2"/>'
        s += f'<circle cx="{cx:.1f}" cy="{YM(margin(TC)):.1f}" r="3.2" fill="{T["panel"]}" stroke="{T["cursor"]}" stroke-width="1.4"/>'
        s += f'<circle cx="{cx:.1f}" cy="{YP(pr_pred(TC)):.1f}" r="3.2" fill="{T["panel"]}" stroke="{T["cursor"]}" stroke-width="1.4"/>'
        tx = cx + 7 if cx < W - 150 else cx - 7
        anc = 'start' if cx < W - 150 else 'end'
        s += f'<text x="{tx:.1f}" y="{YM(margin(TC))+14:.1f}" text-anchor="{anc}" font-size="{fs}" fill="{T["text"]}" style="font-variant-numeric: tabular-nums">{f1(margin(TC),True)} dB</text>'
        s += f'<text x="{tx:.1f}" y="{YP(pr_pred(TC))-6:.1f}" text-anchor="{anc}" font-size="{fs}" fill="{T["text"]}" style="font-variant-numeric: tabular-nums">{f1(pr_pred(TC))} dBW</text>'
    return s + '</svg>'

def sparkline(T, k, W=96, H=18, win=900):
    t0, t1 = TC - win, TC + win
    n = 48
    vals = [s_series(k, t0 + (t1-t0)*i/n) for i in range(n+1)]
    lo, hi = min(vals), max(vals)
    if hi - lo < 0.05:
        y = H/2
        return f'<svg width="{W}" height="{H}" viewBox="0 0 {W} {H}" aria-hidden="true" style="display: block"><path d="M1 {y}H{W-1}" stroke="{T["faint"]}" stroke-width="1"/><circle cx="{W/2}" cy="{y}" r="2" fill="{T["text"]}"/></svg>'
    pad = (hi - lo) * 0.1
    Y = lambda v: 2 + (hi + pad - v) / (hi - lo + 2*pad) * (H - 4)
    Xs = lambda i: 1 + i/n*(W-2)
    s = f'<svg width="{W}" height="{H}" viewBox="0 0 {W} {H}" aria-hidden="true" style="display: block">'
    if k == 'gtx':
        # gap: attitude missing (F2) drawn dashed
        a = (6130 - t0)/(t1-t0)*(W-2)+1; b = (6235-t0)/(t1-t0)*(W-2)+1
        s += f'<rect x="{a:.1f}" y="0" width="{b-a:.1f}" height="{H}" fill="{rgba(T["flag"],0.18)}"/>'
    pts = " ".join(f"{Xs(i):.1f},{Y(v):.1f}" for i, v in enumerate(vals))
    s += f'<polyline points="{pts}" fill="none" stroke="{T["dim"]}" stroke-width="1.2"/>'
    s += f'<path d="M{W/2} 0V{H}" stroke="{T["faint"]}" stroke-width="1"/><circle cx="{W/2}" cy="{Y(s_series(k, TC)):.1f}" r="2.2" fill="{T["text"]}"/>'
    return s + '</svg>'

# ---------------------------------------------------------------- path profile
PROF = [(0,610),(0.5,612),(1.1,615),(2.0,630),(3.0,660),(3.8,672),(4.2,691.7),(4.7,668),(6,600),(8,540),(10,520),(13,560),(16,610),(19,580),(22,500),(25,470),(28,520),(31,590),(34,560),(36,530),(38.4,520)]
D_KM = 38.4; H_TX = 625.0; H_RX = 1180.0; LAM = 0.12236
def ray_h(x): return H_TX + (H_RX - H_TX) * x / D_KM
def fres(x):
    d1 = x*1000; d2 = (D_KM-x)*1000
    return math.sqrt(LAM*d1*d2/(D_KM*1000)) if 0 < x < D_KM else 0
def terr(x):
    for (a, ha), (b, hb) in zip(PROF, PROF[1:]):
        if a <= x <= b: return ha + (hb-ha)*(x-a)/(b-a)
    return PROF[-1][1]

def profile_svg(T, D, W, H, uid, fs=10, trace=False, linkst='marg', padL=48):
    font = D['num']
    padR = 14; padT = 26; padB = 22
    X = lambda x: padL + x / D_KM * (W - padL - padR)
    lo, hi = 450, 1250
    Y = lambda h: padT + (hi - h) / (hi - lo) * (H - padT - padB)
    s = svg_open(W, H, 'Path profile: terrain cross-section between antennas with ray, first Fresnel zone and obstacles', font)
    for v in (500, 700, 900, 1100):
        s += f'<path d="M{padL} {Y(v):.1f}H{W-padR}" stroke="{T["rule2"]}"/><text x="{padL-6}" y="{Y(v)+3.5:.1f}" text-anchor="end" font-size="{fs}" fill="{T["dim"]}" style="font-variant-numeric: tabular-nums">{v}</text>'
    s += f'<text x="{padL-6}" y="14" text-anchor="end" font-size="{fs}" fill="{T["dim"]}">m</text>'
    s += f'<text x="{padL}" y="14" font-size="{fs}" fill="{T["dim"]}" style="font-variant-numeric: tabular-nums"><tspan fill="{T["text"]}">Tx</tspan> GCS-North ANT-GS-1 · 625.0 m AMSL     <tspan fill="{T["text"]}">Rx</tspan> UA-01 ANT-UA-1 · 1180.0 m AMSL</text>'
    for v in range(0, 40, 5):
        s += f'<text x="{X(v):.1f}" y="{H-6}" text-anchor="middle" font-size="{fs}" fill="{T["dim"]}" style="font-variant-numeric: tabular-nums">{v}</text>'
    s += f'<text x="{W-padR}" y="{H-6}" text-anchor="end" font-size="{fs}" fill="{T["dim"]}">km</text>'
    # terrain
    pts = [(X(x), Y(h)) for x, h in PROF]
    poly = f"{X(0):.1f},{Y(lo):.1f} " + " ".join(f"{a:.1f},{b:.1f}" for a, b in pts) + f" {X(D_KM):.1f},{Y(lo):.1f}"
    tfill = rgba(T['text'], 0.13 if T['dark'] else 0.10)
    s += f'<polygon points="{poly}" fill="{tfill}" stroke="{T["dim"]}" stroke-width="1.2" stroke-linejoin="round"/>'
    # building at 1.1 km
    bx0, bx1 = X(1.02), X(1.18)
    s += f'<rect x="{bx0:.1f}" y="{Y(636):.1f}" width="{bx1-bx0:.1f}" height="{Y(615)-Y(636):.1f}" fill="{rgba(T["text"],0.35)}" stroke="{T["text"]}" stroke-width="1"/>'
    # fresnel
    n = 120
    up = [(X(D_KM*i/n), Y(ray_h(D_KM*i/n) + fres(D_KM*i/n))) for i in range(n+1)]
    dn = [(X(D_KM*i/n), Y(ray_h(D_KM*i/n) - fres(D_KM*i/n))) for i in range(n, -1, -1)]
    s += f'<polygon points="{" ".join(f"{a:.1f},{b:.1f}" for a,b in up+dn)}" fill="{rgba(T["good"] if T["dark"] else T["good"],0.10)}" stroke="{T["dim"]}" stroke-width="1" stroke-dasharray="3 2"/>'
    # ray
    col = T[linkst]
    dash = {'good': 'none', 'marg': '9 4', 'fail': '2 3'}[linkst]
    s += f'<path d="M{X(0):.1f} {Y(H_TX):.1f}L{X(D_KM):.1f} {Y(H_RX):.1f}" stroke="{col}" stroke-width="2" stroke-dasharray="{dash}"/>'
    # antennas
    s += f'<path d="M{X(0):.1f} {Y(610):.1f}V{Y(H_TX):.1f}" stroke="{T["text"]}" stroke-width="1.5"/><circle cx="{X(0):.1f}" cy="{Y(H_TX):.1f}" r="3" fill="{T["text"]}"/>'
    s += f'<path d="M{X(D_KM)-5:.1f} {Y(H_RX):.1f}h10M{X(D_KM):.1f} {Y(H_RX)-5:.1f}v10" stroke="{T["text"]}" stroke-width="1.5"/>'
    # obstacle markers
    rx, ry = X(4.2), Y(691.7)
    oc = T.get('trace', T['text']) if trace else T['text']
    s += f'<circle cx="{rx:.1f}" cy="{ry:.1f}" r="{7 if trace else 4}" fill="none" stroke="{oc}" stroke-width="{2 if trace else 1.4}"/>'
    if trace:
        s += f'<path d="M{rx-12:.1f} {ry-8:.1f}v-4h4M{rx+12:.1f} {ry-8:.1f}v-4h-4M{bx0-6:.1f} {Y(636)-6:.1f}v-4h4M{bx1+6:.1f} {Y(636)-6:.1f}v-4h-4" stroke="{oc}" stroke-width="1.5" fill="none"/>'
    lx = rx + 14
    ly = Y(1060)
    s += f'<path d="M{rx:.1f} {ry-7:.1f}L{lx-4:.1f} {ly+4:.1f}" stroke="{T["dim"]}" stroke-width="1"/>'
    s += f'<text x="{lx:.1f}" y="{ly:.1f}" font-size="{fs}" fill="{T["text"]}">Edge 1 · ridge 4.2 km · 9.5 dB</text>'
    s += f'<text x="{lx:.1f}" y="{ly+fs+3:.1f}" font-size="{fs}" fill="{T["dim"]}" style="font-variant-numeric: tabular-nums">clearance −6.0 m · ν 0.40</text>'
    s += f'<path d="M{bx1:.1f} {Y(625):.1f}L{X(7.8):.1f} {Y(492):.1f}" stroke="{T["dim"]}" stroke-width="1"/>'
    s += f'<text x="{X(8):.1f}" y="{Y(480):.1f}" font-size="{fs}" fill="{T["dim"]}">Edge 2 · building 1.1 km · 0.4 dB</text>'
    return s + '</svg>'

# ---------------------------------------------------------------- globe
def proj(u, v, alt, w, h):
    hy = h * 0.05
    depth = 1 + (v + 18) / 62
    K = h * 0.97 - hy
    X = w * 0.5 + u * (w / 64) / depth
    Y = hy + K / depth - alt * 70 / depth
    return X, Y
GS = (-14.0, 0.0)
OC = (6.0, 26.0); OR = 13.0
def track_pos(t):
    f = t / TT
    if f < 0.14:
        k = f / 0.14
        ent = (OC[0] - OR, OC[1])
        u = GS[0] + (ent[0] - GS[0]) * k; v = GS[1] + (ent[1] - GS[1]) * k
        alt = 0.06 + 0.6 * min(1, k * 2.5)
    elif f < 0.86:
        k = (f - 0.14) / 0.72
        a = math.pi - k * 2.5 * 2 * math.pi
        u = OC[0] + OR * math.cos(a) * 1.25; v = OC[1] + OR * math.sin(a) * 0.9
        alt = 0.66 + 0.04 * math.sin(k * 20)
    else:
        k = (f - 0.86) / 0.14
        st = (OC[0] + OR * math.cos(math.pi - 2.5*2*math.pi) * 1.25, OC[1] + OR * math.sin(math.pi - 2.5*2*math.pi)*0.9)
        u = st[0] + (GS[0] - st[0]) * k; v = st[1] + (GS[1] - st[1]) * k
        alt = 0.66 * (1 - k) + 0.06 * k
    return u, v, alt

def globe(T, D, w, h, variant='A', trace=False):
    fsz = D['fs']
    num = D['num']
    uid = 'g' + variant
    s = svg_open(w, h, 'Globe placeholder with aircraft track, ground station, buildings and link line coloured by margin', num)
    s += f'<rect width="{w}" height="{h}" fill="{G["bg"]}"/>'
    s += f'<rect width="{w}" height="{h*0.05+2:.0f}" fill="{G["bg2"]}"/>'
    # graticule
    for u in range(-80, 81, 10):
        a = proj(u, -18, 0, w, h); b = proj(u, 140, 0, w, h)
        s += f'<path d="M{a[0]:.1f} {a[1]:.1f}L{b[0]:.1f} {b[1]:.1f}" stroke="{G["grid"]}" stroke-width="1"/>'
    for v in range(-10, 141, 10):
        a = proj(-200, v, 0, w, h); b = proj(200, v, 0, w, h)
        s += f'<path d="M{a[0]:.1f} {a[1]:.1f}L{b[0]:.1f} {b[1]:.1f}" stroke="{G["grid2"]}" stroke-width="1"/>'
    # ridge line (terrain hint)
    rp = [proj(-60 + i*3, -4 + 2.2*math.sin(i*0.5) + i*0.15, 0.03, w, h) for i in range(41)]
    s += f'<polyline points="{" ".join(f"{a:.1f},{b:.1f}" for a,b in rp)}" fill="none" stroke="{G["grid"]}" stroke-width="2" stroke-dasharray="1 4" stroke-linecap="round"/>'
    # buildings near GS
    for (bu, bv, bw, bd, bh) in [(GS[0]+1.4, GS[1]+0.8, 0.9, 0.6, 0.06), (GS[0]+0.6, GS[1]+2.0, 0.6, 0.6, 0.09), (GS[0]+2.6, GS[1]+2.2, 1.1, 0.5, 0.05), (GS[0]-1.2, GS[1]+1.4, 0.7, 0.8, 0.07), (GS[0]-0.6, GS[1]+2.8, 0.8, 0.5, 0.04)]:
        base = [proj(bu, bv, 0, w, h), proj(bu+bw, bv, 0, w, h), proj(bu+bw, bv+bd, 0, w, h), proj(bu, bv+bd, 0, w, h)]
        top = [proj(bu, bv, bh, w, h), proj(bu+bw, bv, bh, w, h), proj(bu+bw, bv+bd, bh, w, h), proj(bu, bv+bd, bh, w, h)]
        front = [base[0], base[1], top[1], top[0]]
        s += f'<polygon points="{" ".join(f"{a:.1f},{b:.1f}" for a,b in front)}" fill="{G["bld"]}" stroke="{G["casing"]}" stroke-width="0.8"/>'
        s += f'<polygon points="{" ".join(f"{a:.1f},{b:.1f}" for a,b in top)}" fill="{G["bldtop"]}" stroke="{G["casing"]}" stroke-width="0.8"/>'
    # track
    n = 900
    pts = [(TT*i/n,) + proj(*track_pos(TT*i/n), w, h) for i in range(n+1)]
    # ground shadow
    shadow = [proj(*track_pos(TT*i/n)[:2], 0, w, h) for i in range(0, n+1, 3)]
    s += f'<polyline points="{" ".join(f"{a:.1f},{b:.1f}" for a,b in shadow)}" fill="none" stroke="{G["casing"]}" stroke-opacity="0.45" stroke-width="1.5"/>'
    fut = [p[1:] for p in pts if p[0] >= TC]
    s += f'<polyline points="{" ".join(f"{a:.1f},{b:.1f}" for a,b in fut)}" fill="none" stroke="{G["fut"]}" stroke-width="1.3" stroke-dasharray="1.5 4" stroke-linecap="round"/>'
    seg = []; cur = None
    for p in pts:
        if p[0] > TC: break
        st = state(margin(p[0]))
        if cur is None or cur[0] != st:
            if cur: cur[1].append(p[1:]); seg.append(cur)
            cur = [st, [p[1:]]]
        else:
            cur[1].append(p[1:])
    if cur: seg.append(cur)
    for st, pp in seg:
        ptxt = " ".join(f"{a:.1f},{b:.1f}" for a, b in pp)
        s += f'<polyline points="{ptxt}" fill="none" stroke="{G["casing"]}" stroke-width="5" stroke-linejoin="round" stroke-linecap="round"/>'
    for st, pp in seg:
        ptxt = " ".join(f"{a:.1f},{b:.1f}" for a, b in pp)
        dash = {'good': 'none', 'marg': '8 4', 'fail': '2 3'}[st]
        s += f'<polyline points="{ptxt}" fill="none" stroke="{G[st]}" stroke-width="2.4" stroke-dasharray="{dash}" stroke-linejoin="round"/>'
    # F2 halo
    f2 = [p[1:] for p in pts if 6130 - 120 <= p[0] <= 6235 + 40]
    if f2:
        s += f'<polyline points="{" ".join(f"{a:.1f},{b:.1f}" for a,b in f2)}" fill="none" stroke="{G["flag"]}" stroke-opacity="0.45" stroke-width="11" stroke-linecap="round"/>'
    # positions
    ua = proj(*track_pos(TC), w, h)
    ug = proj(*track_pos(TC)[:2], 0, w, h)
    gs = proj(GS[0], GS[1], 0, w, h); gsa = (gs[0], gs[1] - 26)
    s += f'<path d="M{ug[0]:.1f} {ug[1]:.1f}L{ua[0]:.1f} {ua[1]:.1f}" stroke="{G["label"]}" stroke-opacity="0.6" stroke-width="1" stroke-dasharray="2 2"/>'
    # link line
    s += f'<path d="M{gsa[0]:.1f} {gsa[1]:.1f}L{ua[0]:.1f} {ua[1]:.1f}" stroke="{G["casing"]}" stroke-width="6" stroke-linecap="round"/>'
    s += f'<path d="M{gsa[0]:.1f} {gsa[1]:.1f}L{ua[0]:.1f} {ua[1]:.1f}" stroke="{G["marg"]}" stroke-width="3" stroke-dasharray="12 5"/>'
    if trace:
        # trace highlight on the diffraction edge near GS (ridge at 4.2 km along path)
        k = 4.2 / D_KM
        tx = gsa[0] + (ua[0]-gsa[0])*k; ty = gsa[1] + (ua[1]-gsa[1])*k + 8
        s += f'<path d="M{tx-14:.1f} {ty-10:.1f}v-4h4M{tx+14:.1f} {ty-10:.1f}v-4h-4M{tx-14:.1f} {ty+10:.1f}v4h4M{tx+14:.1f} {ty+10:.1f}v4h-4" stroke="#ffffff" stroke-width="1.6" fill="none"/>'
        s += f'<text x="{tx+20:.1f}" y="{ty+4:.1f}" font-size="{fsz}" fill="#ffffff" style="paint-order: stroke; stroke: {G["casing"]}; stroke-width: 3px">Edge 1 · ridge</text>'
    # GS mast
    s += f'<path d="M{gs[0]:.1f} {gs[1]:.1f}V{gsa[1]:.1f}" stroke="{G["label"]}" stroke-width="2"/>'
    s += f'<path d="M{gs[0]-7:.1f} {gs[1]:.1f}h14" stroke="{G["label"]}" stroke-width="2"/>'
    s += f'<rect x="{gsa[0]-4:.1f}" y="{gsa[1]-4:.1f}" width="8" height="8" fill="{G["label"]}" stroke="{G["casing"]}"/>'
    # aircraft marker
    s += f'<g transform="translate({ua[0]:.1f} {ua[1]:.1f}) rotate(-35)"><path d="M0 -9L6 7 0 3.5-6 7z" fill="{G["label"]}" stroke="{G["casing"]}" stroke-width="1.2"/></g>'
    # link midpoint label
    mx = (gsa[0] + ua[0]) / 2; my = (gsa[1] + ua[1]) / 2
    s += f'<g transform="translate({mx+10:.1f} {my-10:.1f})"><rect x="0" y="-15" width="156" height="22" rx="{min(D["r"],4)}" fill="{G["casing"]}" fill-opacity="0.88" stroke="{G["marg"]}" stroke-width="1"/>'
    s += f'<path d="M10 -9.5L15 -0.5H5z" fill="{G["marg"]}"/>'
    s += f'<text x="21" y="0" font-size="{fsz}" fill="{G["label"]}" style="font-variant-numeric: tabular-nums">L1  +2.4 dB  Marginal</text></g>'
    # F1 tag on link
    s += f'<g transform="translate({mx+10:.1f} {my+18:.1f})"><rect x="0" y="-13" width="42" height="18" rx="2" fill="{G["casing"]}" fill-opacity="0.85" stroke="{G["flag"]}" stroke-dasharray="3 2"/><path d="M10 -9.5l5 5-5 5-5-5z" fill="none" stroke="{G["flag"]}" stroke-width="1.2"/><text x="19" y="0" font-size="{fsz-1}" fill="{G["flag"]}">F1</text></g>'
    # F2 tag at aircraft
    s += f'<g transform="translate({ua[0]-150:.1f} {ua[1]+38:.1f})"><rect x="0" y="-13" width="134" height="18" rx="2" fill="{G["casing"]}" fill-opacity="0.85" stroke="{G["flag"]}" stroke-dasharray="3 2"/><path d="M10 -9.5l5 5-5 5-5-5z" fill="none" stroke="{G["flag"]}" stroke-width="1.2"/><text x="19" y="0" font-size="{fsz-1}" fill="{G["flag"]}">F2 attitude missing</text></g>'
    s += f'<text x="{gs[0]+10:.1f}" y="{gs[1]+16:.1f}" font-size="{fsz}" fill="{G["label"]}" style="paint-order: stroke; stroke: {G["casing"]}; stroke-width: 3px">GCS-North</text>'
    s += f'<text x="14" y="{h-12}" font-size="{fsz-1}" fill="{G["fut"]}">Placeholder: 3D globe render (terrain, imagery, buildings). Overlays shown are the design.</text>'
    s += '</svg>'
    return s, ua, gs

def globe_overlays(T, D, w, h, ua, variant):
    """HTML overlay chrome on the globe: themed panels."""
    r = D['r']; fs = D['fs']; lfs = D['lfs']; num = D['num']
    pbg = rgba(T['panel'], 0.94); bd = T['rule']
    def card(x, y, inner, ww=None, anchor='tl', extra=''):
        pos = {'tl': f'left: {x}px; top: {y}px', 'tr': f'right: {x}px; top: {y}px', 'bl': f'left: {x}px; bottom: {y}px', 'br': f'right: {x}px; bottom: {y}px'}[anchor]
        wd = f'width: {ww}px;' if ww else ''
        return f'<div style="position: absolute; {pos}; {wd} background: {pbg}; border: 1px solid {bd}; border-radius: {r}px; color: {T["text"]}; {extra}">{inner}</div>'
    o = ''
    # top-left: layers
    lay = ''
    for nm, on in [('Imagery', True), ('Terrain', True), ('Buildings', True), ('Track', True), ('Coverage', False)]:
        ck = (f'<span style="width: 12px; height: 12px; border: 1px solid {T["dim"]}; border-radius: {2 if r else 0}px; display: inline-flex; align-items: center; justify-content: center; background: {T["text"] if on else "transparent"}">'
              + (icon('check', 10, T['panel'], 2.2) if on else '') + '</span>')
        lay += f'<label style="display: flex; align-items: center; gap: 6px; font-size: {lfs}px; color: {T["text"] if on else T["dim"]}; padding: 2px 0">{ck}{nm}</label>'
    pad = 8 if variant == 'A' else 12
    o += card(12, 12, f'<div style="padding: {pad}px {pad+2}px; display: flex; flex-direction: column; gap: 2px"><div style="margin-bottom: 4px">{lbl("Layers", T, D)}</div>{lay}</div>')
    # top-right: camera
    cam = ''.join(ibtn(n, T, D, l, 30 if variant != 'A' else 26, a) for n, l, a in [('follow', 'Follow aircraft', True), ('top', 'Top-down view', False), ('orbit', 'Free orbit', False), ('compass', 'Reset north', False), ('ruler', 'Measure', False), ('full', 'Globe full screen (timeline stays)', False)])
    o += card(12, 12, f'<div style="display: flex; gap: 2px; padding: 3px">{cam}</div>', anchor='tr')
    # aircraft callout
    rows = [('Time', 'T+01:42:37'), ('Range', '38.4 km'), ('Alt', '1180.0 m AMSL'), ('Elev', '0.8°'), ('Az from GCS', '33.4°'), ('Hdg', '304.6°'), ('Margin', '+2.4 dB')]
    if variant == 'A':
        rws = ''.join(f'<div style="display: flex; justify-content: space-between; gap: 14px; font-size: {fs-0.5}px"><span style="color: {T["dim"]}">{a}</span><span style="font-variant-numeric: tabular-nums">{b}</span></div>' for a, b in rows)
        o += f'<div style="position: absolute; left: {ua[0]+22:.0f}px; top: {ua[1]-120:.0f}px; width: 196px; background: {pbg}; border: 1px solid {bd}; color: {T["text"]}; padding: 6px 8px; font-family: {num}"><div style="display: flex; justify-content: space-between; margin-bottom: 4px">{lbl("UA-01", T, D, "color: " + T["text"])}{flagbadge("F2", T, D, True)}</div>{rws}</div>'
    else:
        rws = ''.join(f'<div style="display: flex; justify-content: space-between; gap: 14px; font-size: {fs-1}px; line-height: 1.5"><span style="color: {T["dim"]}">{a}</span><span style="font-variant-numeric: tabular-nums; font-family: {num}">{b}</span></div>' for a, b in rows[1:6])
        o += f'<div style="position: absolute; left: {ua[0]+22:.0f}px; top: {ua[1]-118:.0f}px; width: 200px; background: {pbg}; border: 1px solid {bd}; border-radius: {r}px; color: {T["text"]}; padding: 10px 12px"><div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px"><span style="font-weight: 600; font-size: {fs}px">UA-01</span>{flagbadge("F2", T, D, True)}</div>{rws}</div>'
    # legend bottom-left
    leg = ''
    for st, dash in [('good', ''), ('marg', '8 4'), ('fail', '2 3')]:
        rng = {'good': '≥ 3.0 dB', 'marg': '0.0 to 3.0 dB', 'fail': '< 0.0 dB'}[st]
        line = f'<svg width="30" height="8" aria-hidden="true" style="display: block"><path d="M1 4H29" stroke="{G["casing"]}" stroke-width="5"/><path d="M1 4H29" stroke="{G[st]}" stroke-width="2.4" stroke-dasharray="{dash or "none"}"/></svg>'
        leg += f'<div style="display: flex; align-items: center; gap: 7px; font-size: {lfs}px">{glyph(st, G[st] if T["dark"] else T[st], 10)}{line}<span style="min-width: 62px">{STN[st]}</span><span style="color: {T["dim"]}; font-family: {num}; font-variant-numeric: tabular-nums">{rng}</span></div>'
    leg += f'<div style="display: flex; align-items: center; gap: 7px; font-size: {lfs}px; margin-top: 2px">{icon("flag", 10, T["flag"], 1.4)}<span style="width: 30px; border-top: 1px dashed {T["flag"]}"></span><span>Flagged result</span></div>'
    o += card(12, 30, f'<div style="padding: {pad}px {pad+2}px; display: flex; flex-direction: column; gap: 4px"><div style="margin-bottom: 2px">{lbl("Link margin", T, D)}</div>{leg}</div>', anchor='bl')
    # bottom-right scale + coords
    sc = (f'<div style="padding: {pad-2}px {pad+2}px; display: flex; align-items: center; gap: 14px; font-family: {num}; font-size: {lfs}px; font-variant-numeric: tabular-nums">'
          f'<div style="display: flex; flex-direction: column; gap: 2px"><span style="width: 100px; height: 5px; border: 1px solid {T["text"]}; border-top: none"></span><span>5 km</span></div>'
          f'<span style="color: {T["dim"]}">Cursor</span><span>33.6412°S 150.2785°E</span><span>1031 m</span><span style="color: {T["dim"]}">WGS 84</span></div>')
    o += card(12, 30, sc, anchor='br')
    return o

def globe_block(T, D, w, h, variant, trace=False):
    s, ua, gs = globe(T, D, w, h, variant, trace)
    return f'<div style="position: relative; width: {w}px; height: {h}px; overflow: hidden; flex: none">{s}{globe_overlays(T, D, w, h, ua, variant)}</div>'

# ---------------------------------------------------------------- budget table
def budget_table(T, D, variant, width, big=False):
    num = D['num']; fs = D['fs'] + (2 if big else 0); row = D['row'] + (6 if big else 0); lfs = D['lfs'] + (1 if big else 0)
    rule = T['rule']; rule2 = T['rule2']
    cols = {'A': ['Parameter', 'Value', 'Unit', 'Min', 'Max', ''],
            'B': ['Parameter', 'Value', 'Unit', 'Derivation'],
            'C': ['Parameter', '±15 min', 'Value', 'Unit', 'Level', '']}[variant]
    if variant == 'A':
        tmpl = f'minmax(0,1fr) 74px 36px 64px 64px 46px'
    elif variant == 'B':
        tmpl = f'minmax(0,0.95fr) 76px 40px minmax(0,1.15fr)'
    else:
        tmpl = f'minmax(0,1fr) 100px 76px 38px 84px 42px'
    right = {'Value', 'Min', 'Max', 'Level'}
    h = f'<div role="table" aria-label="Link budget for L1 at T+01:42:37" style="width: {width}px; font-family: {D["ui"]}; font-size: {fs}px; color: {T["text"]}">'
    h += f'<div role="row" style="display: grid; grid-template-columns: {tmpl}; column-gap: 10px; align-items: end; height: {row-2}px; border-bottom: 1px solid {rule}; padding: 0 {4 if variant=="A" else 8}px">'
    for c in cols:
        al = 'right' if c in right else 'left'
        h += f'<div role="columnheader" style="text-align: {al}">{lbl(c, T, D, "font-size: " + str(lfs) + "px") if c else ""}</div>'
    h += '</div>'
    for rw in ROWS:
        res = rw.get('res'); sub = rw.get('sub')
        isres_top = rw['k'] in ('pr', 'snr', 'm')
        bt = f'border-top: 1px solid {rule};' if isres_top else ''
        sel = rw['k'] == 'dif' and variant == 'C'
        bg = T['sel'] if sel else ('transparent')
        outline = f'box-shadow: inset 2px 0 0 {T.get("trace", T["text"])};' if sel else ''
        fw = 600 if res else 400
        if variant == 'A':
            fw = 700 if res else 400
        rh = row - (4 if sub and variant != 'B' else 0)
        if variant == 'B' and sub: rh = row - 4
        h += f'<div role="row" style="display: grid; grid-template-columns: {tmpl}; column-gap: 10px; align-items: center; min-height: {rh}px; padding: 0 {4 if variant=="A" else 8}px; border-bottom: 1px solid {rule2}; {bt} background: {bg}; {outline}">'
        # label cell
        ind = ''
        if rw.get('exp'):
            ind = f'<span style="color: {T["dim"]}; width: 14px; display: inline-flex">{icon("chevd", 12)}</span>'
        elif sub:
            ind = f'<span style="width: 14px; display: inline-block"></span><span style="color: {T["faint"]}; font-family: {FONT_MONO}; margin-right: 4px">{"└" if rw.get("last") else "├"}</span>'
        else:
            ind = '<span style="width: 14px; display: inline-block"></span>'
        lab = rw['label']
        if variant == 'A' and not sub:
            lab = lab.upper() if False else lab
        lc = T['dim'] if sub else T['text']
        h += f'<div role="cell" style="display: flex; align-items: center; min-width: 0; font-weight: {fw}; color: {lc}; white-space: nowrap; overflow: hidden">{ind}{lab}</div>'
        val = f1(rw['v'])
        vstyle = f'text-align: right; font-family: {num}; font-variant-numeric: tabular-nums lining-nums; font-weight: {fw};'
        flagged = rw.get('flag') in ('F1', 'F2')
        if flagged:
            vstyle += f' text-decoration: underline dotted {T["flag"]}; text-underline-offset: 3px;'
        if variant == 'C':
            h += f'<div role="cell" style="display: flex; justify-content: center">{sparkline(T, rw["k"], 92, row-10)}</div>'
        if rw.get('state'):
            st = state(rw['v'])
            h += f'<div role="cell" style="{vstyle} display: flex; justify-content: flex-end; align-items: center; gap: 6px">{glyph(st, T[st], 10)}{val}</div>'
        else:
            h += f'<div role="cell" style="{vstyle}">{val}</div>'
        h += f'<div role="cell" style="color: {T["dim"]}; font-family: {num}">{rw["u"]}</div>'
        if variant == 'A':
            for v in (rw.get('mn'), rw.get('mx')):
                h += f'<div role="cell" style="text-align: right; font-family: {num}; font-variant-numeric: tabular-nums; color: {T["dim"]}">{f1(v) if v is not None else ""}</div>'
            h += f'<div role="cell" style="display: flex; justify-content: flex-end">{flagbadge(rw["flag"], T, D, True) if flagged else ""}</div>'
        elif variant == 'B':
            extra = f' {flagbadge(rw["flag"], T, D, True)}' if flagged else ''
            src = rw['src']
            if rw.get('state'):
                src = f'<span style="color: {T["text"]}; font-weight: 600">{STN["marg"]}</span> · ' + src
            h += f'<div role="cell" style="color: {T["dim"]}; font-size: {lfs-1}px; line-height: 1.35; padding: 6px 0; display: flex; align-items: center; gap: 6px; flex-wrap: wrap">{src}{extra}</div>'
        else:
            lv = rw.get('lvl')
            lvt = ''
            if lv is not None:
                lvt = f'<span style="color: {T["dim"]}; font-size: {lfs-1}px; margin-right: 4px">{rw.get("lvlname","")}</span>{f1(lv)}'
            if rw['k'] in ('pr', 'snr', 'm'):
                lvt = ''
            h += f'<div role="cell" style="text-align: right; font-family: {num}; font-variant-numeric: tabular-nums; color: {T["dim"]}">{lvt}</div>'
            h += f'<div role="cell" style="display: flex; justify-content: flex-end">{flagbadge(rw["flag"], T, D, True) if flagged else ""}</div>'
        h += '</div>'
    h += '</div>'
    return h

def margin_banner(T, D, big=False):
    st = 'marg'
    fs = D['fs'] + (2 if big else 0)
    return (f'<div style="display: inline-flex; align-items: center; gap: 6px; padding: 2px 8px; border: 1px solid {T[st]}; border-radius: {min(D["r"],4)}px; font-size: {fs-1}px; color: {T["text"]}">'
            f'{glyph(st, T[st], 10)}<span>Marginal</span><span style="font-family: {D["num"]}; font-variant-numeric: tabular-nums">+2.4 dB</span></div>')

# ---------------------------------------------------------------- shared chrome bits
def panel_head(T, D, title, right='', h=28, collapse=True, extra_style=''):
    btns = ''
    if collapse:
        btns = (f'<button type="button" aria-label="Collapse {title}" title="Collapse" style="width: 22px; height: 22px; border: none; background: transparent; color: {T["dim"]}; display: inline-flex; align-items: center; justify-content: center; padding: 0">{icon("chevu", 12)}</button>')
    return (f'<div style="height: {h}px; flex: none; display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 0 {6 if D["upper"] else 12}px 0 {8 if D["upper"] else 14}px; border-bottom: 1px solid {T["rule"]}; background: {T["head"]}; {extra_style}">'
            f'<div style="display: flex; align-items: center; gap: 8px; min-width: 0">{lbl(title, T, D, "color: " + T["text"] + ("; font-size: " + str(D["fs"]) + "px" if not D["upper"] else ""))}</div>'
            f'<div style="display: flex; align-items: center; gap: 6px">{right}{btns}</div></div>')

def splitter(T, vertical=True, size=5):
    if vertical:
        return f'<div aria-hidden="true" style="width: {size}px; flex: none; background: {T["bg"]}; display: flex; align-items: center; justify-content: center; cursor: col-resize"><div style="width: 1px; height: 28px; background: {T["faint"]}"></div></div>'
    return f'<div aria-hidden="true" style="height: {size}px; flex: none; background: {T["bg"]}; display: flex; align-items: center; justify-content: center; cursor: row-resize"><div style="height: 1px; width: 28px; background: {T["faint"]}"></div></div>'

def tree(T, D, variant, width):
    fs = D['fs'] - (0 if variant != 'B' else 0.5); row = D['row'] - (2 if variant == 'A' else 4)
    items = [
        (0, 'tree', 'UA-01 sortie 2026-10-21', None, False, 'sect'),
        (0, None, 'Platforms', None, False, 'head'),
        (1, 'plane', 'UA-01', 'aircraft', True, ''),
        (2, 'ant', 'ANT-UA-1', 'C2 blade, ventral', True, ''),
        (2, 'ant', 'ANT-UA-2', 'Video blade, dorsal', False, ''),
        (1, 'tower', 'GCS-North', 'ground station', True, ''),
        (2, 'ant', 'ANT-GS-1', 'Sector 14 dBi', True, ''),
        (2, 'ant', 'ANT-GS-2', 'Omni 6 dBi', True, ''),
        (0, None, 'Links', None, False, 'head'),
        (1, 'link', 'L1 C2 downlink', 'ANT-UA-1 → ANT-GS-1', True, 'active'),
        (1, 'link', 'L2 C2 uplink', 'ANT-GS-1 → ANT-UA-1', True, 'link'),
        (1, 'link', 'L3 Video downlink', 'ANT-UA-2 → ANT-GS-2', False, 'link'),
        (0, None, 'Data sources', None, False, 'head'),
        (1, 'file', 'UA-01 flight log', '11 560 samples, 1 Hz', True, 'data'),
        (1, 'file', 'GCS-North RSSI log', '10 980 samples', True, 'data'),
        (1, 'db', 'Terrain + buildings', 'DEM 1″, OSM footprints', True, 'data'),
    ]
    h = f'<div role="tree" aria-label="Scenario" style="font-size: {fs}px; color: {T["text"]}; padding: 4px 0">'
    for lv, ic, name, sub, vis, kind in items:
        if kind == 'head':
            h += f'<div style="padding: {10 if variant != "A" else 8}px {10}px 4px {12}px">{lbl(name, T, D)}</div>'
            continue
        if kind == 'sect':
            h += f'<div style="display: flex; align-items: center; gap: 8px; padding: 6px 12px; font-weight: 600">{icon(ic, 14, T["dim"])}<span style="white-space: nowrap; overflow: hidden; text-overflow: ellipsis">{name}</span></div>'
            continue
        active = kind == 'active'
        bg = T['sel'] if active else 'transparent'
        bl = f'box-shadow: inset 2px 0 0 {T["selb"]};' if active else ''
        pad = 10 + lv * 14
        radio = ''
        if kind in ('active', 'link'):
            radio = (f'<span role="radio" aria-checked="{"true" if active else "false"}" aria-label="Set {name} as active link" style="width: 12px; height: 12px; border-radius: 50%; border: 1.5px solid {T["text"] if active else T["dim"]}; display: inline-flex; align-items: center; justify-content: center; flex: none">'
                     + (f'<span style="width: 6px; height: 6px; border-radius: 50%; background: {T["text"]}"></span>' if active else '') + '</span>')
        caret = ''
        if ic in ('plane', 'tower'):
            caret = f'<span style="color: {T["dim"]}">{icon("chevd", 11)}</span>'
        else:
            caret = '<span style="width: 11px; display: inline-block; flex: none"></span>'
        sub_html = ''
        if sub and variant != 'A':
            sub_html = f'<div style="font-size: {D["lfs"]-1}px; color: {T["dim"]}; white-space: nowrap; overflow: hidden; text-overflow: ellipsis">{sub}</div>'
        elif sub:
            sub_html = ''
        tail = ''
        if active:
            tail = flagbadge("2", T, D, True)
        eye = (f'<button type="button" aria-label="{"Hide" if vis else "Show"} {name}" style="width: 22px; height: 22px; border: none; background: transparent; color: {T["dim"] if vis else T["faint"]}; display: inline-flex; align-items: center; justify-content: center; padding: 0; flex: none">{icon("eye" if vis else "eyeoff", 13)}</button>')
        name_c = T['text'] if vis else T['dim']
        rh = row + (10 if (sub and variant != 'A') else 0)
        h += (f'<div role="treeitem" aria-selected="{"true" if active else "false"}" style="display: flex; align-items: center; gap: 7px; min-height: {rh}px; padding: 0 6px 0 {pad}px; background: {bg}; {bl}">'
              f'{caret}{radio}<span style="color: {T["dim"]}">{icon(ic, 14)}</span>'
              f'<div style="flex: 1; min-width: 0"><div style="white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: {name_c}; font-weight: {600 if active else 400}">{name}'
              + (f' <span style="color: {T["dim"]}; font-weight: 400">{sub}</span>' if (sub and variant == 'A' and lv == 1 and kind not in ('active','link','data')) else '')
              + f'</div>{sub_html}</div>{tail}{eye}</div>')
    h += '</div>'
    return h

def tl_controls(T, D, variant, compact=False):
    r = D['r']; fs = D['fs']; num = D['num']
    bsz = 26 if variant == 'A' else 32
    def b(n, l, primary=False):
        bg = T['text'] if primary else T['btn']
        c = T['panel'] if primary else T['text']
        return f'<button type="button" aria-label="{l}" title="{l}" style="width: {bsz}px; height: {bsz}px; display: inline-flex; align-items: center; justify-content: center; background: {bg}; border: 1px solid {T["rule"] if not primary else T["text"]}; border-radius: {r//2 if r else 0}px; color: {c}; padding: 0">{icon(n, 13, c)}</button>'
    btns = b('stepb', 'Step back one sample') + b('pause', 'Pause', True) + b('stepf', 'Step forward one sample')
    speed = ''.join(
        f'<button type="button" aria-pressed="{"true" if s=="10×" else "false"}" style="height: {bsz-6}px; padding: 0 {6 if variant=="A" else 9}px; border: 1px solid {T["selb"] if s=="10×" else "transparent"}; background: {T["sel"] if s=="10×" else "transparent"}; color: {T["text"] if s=="10×" else T["dim"]}; border-radius: {r//2 if r else 0}px; font-family: {num}; font-size: {D["lfs"]}px; font-variant-numeric: tabular-nums">{s}</button>'
        for s in ['1×', '10×', '60×', '300×'])
    time = (f'<div style="display: flex; align-items: baseline; gap: 10px; font-family: {num}; font-variant-numeric: tabular-nums">'
            f'<span style="font-size: {fs+ (3 if variant != "A" else 1)}px; font-weight: 600">T+01:42:37</span>'
            f'<span style="color: {T["dim"]}; font-size: {D["lfs"]}px">2026-10-21 03:14:37 UTC</span>'
            f'<span style="color: {T["dim"]}; font-size: {D["lfs"]}px">of 03:12:40</span></div>')
    flags = (f'<div style="display: flex; align-items: center; gap: 6px; font-size: {D["lfs"]}px; color: {T["dim"]}">'
             f'{icon("flag", 12, T["flag"])}<span style="color: {T["text"]}">2 flags at cursor</span><span>· 5 in flight</span></div>')
    stats = (f'<div style="display: flex; gap: 14px; font-family: {num}; font-size: {D["lfs"]}px; font-variant-numeric: tabular-nums; color: {T["dim"]}">'
             f'<span>Outage <span style="color: {T["text"]}">{sum(b-a for a,b in OUTAGES)/60:.1f} min</span></span>'
             f'<span>Availability <span style="color: {T["text"]}">{100*(1-sum(b-a for a,b in OUTAGES)/TT):.2f} %</span></span>'
             f'<span>Min margin <span style="color: {T["text"]}">{f1(MMIN)} dB</span></span></div>')
    zoom = (f'<button type="button" style="height: {bsz-4}px; padding: 0 10px; border: 1px solid {T["rule"]}; background: {T["btn"]}; color: {T["text"]}; border-radius: {r//2 if r else 0}px; font-size: {D["lfs"]}px; display: inline-flex; align-items: center; gap: 6px">Fit flight{icon("chevd", 11)}</button>')
    return btns, speed, time, flags, stats, zoom

def board(title, w, h, body, T, D):
    props = json.dumps({"$preview": {"width": w, "height": h}})
    return f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{title}</title>
<script src="./support.js"></script>
</head>
<body>
<x-dc>
<helmet>
<style>
body{{margin:0}}
a{{color:{T["text"]}}}a:hover{{color:{T["dim"]}}}
button{{font:inherit;cursor:pointer}}
</style>
</helmet>
<div style="width: {w}px; height: {h}px; overflow: hidden; position: relative; background: {T["bg"]}; color: {T["text"]}; font-family: {D["ui"]}; font-size: {D["fs"]}px; line-height: 1.3; font-variant-numeric: tabular-nums">
{body}
</div>
</x-dc>
<script type="text/x-dc" data-dc-script data-props='{props}'>
class Component extends DCLogic {{
  renderVals() {{
    return {{}};
  }}
}}
</script>
</body>
</html>
'''
