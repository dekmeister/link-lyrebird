from gen import *

def topbar(T, D, variant, h):
    r = D['r']
    menus = ''.join(f'<span style="color: {T["dim"]}">{m}</span>' for m in ['File', 'Scenario', 'View', 'Analysis', 'Help'])
    seg = ''
    for i, nm in enumerate(['Analysis', 'Globe + timeline', 'Review']):
        on = i == 0
        seg += f'<button type="button" aria-pressed="{"true" if on else "false"}" style="height: {h-12}px; padding: 0 {8 if variant=="A" else 12}px; border: none; background: {T["sel"] if on else "transparent"}; color: {T["text"] if on else T["dim"]}; border-radius: {r//2 if r else 0}px; font-size: {D["lfs"]}px">{nm}</button>'
    seg = f'<div role="group" aria-label="Layout" style="display: flex; gap: 2px; padding: 2px; border: 1px solid {T["rule"]}; border-radius: {r if r else 0}px">{seg}</div>'
    toggles = ibtn('pl', T, D, 'Toggle scenario panel', h-8, True) + ibtn('pr', T, D, 'Toggle inspector panels', h-8, True) + ibtn('pb', T, D, 'Toggle timeline', h-8, True)
    if variant == 'A':
        name = f'<span style="font-weight: 700; letter-spacing: 0.08em">RF LINK ANALYSIS</span><span style="color: {T["dim"]}">[TOOL NAME]</span>'
        scen = f'<span style="color: {T["dim"]}">SCENARIO</span><span>UA-01 sortie 2026-10-21</span><span style="color: {T["dim"]}">· 2450.0 MHz · 3 links</span>'
        return (f'<div style="height: {h}px; display: flex; align-items: center; gap: 22px; padding: 0 10px; border-bottom: 1px solid {T["rule"]}; background: {T["head"]}; font-size: {D["lfs"]+0.5}px">'
                f'<div style="display: flex; gap: 10px; align-items: center">{name}</div><div style="display: flex; gap: 14px">{menus}</div>'
                f'<div style="display: flex; gap: 8px; margin-left: 20px">{scen}</div><div style="flex: 1"></div>{seg}<div style="display: flex; gap: 2px">{toggles}</div></div>')
    if variant == 'B':
        return (f'<div style="height: {h}px; display: flex; align-items: center; gap: 28px; padding: 0 20px; border-bottom: 1px solid {T["rule"]}; background: {T["head"]}">'
                f'<div style="display: flex; flex-direction: column"><span style="font-size: 12px; color: {T["dim"]}">[Tool name] · RF link analysis</span><span style="font-size: 17px; font-weight: 600">UA-01 sortie 2026-10-21</span></div>'
                f'<div style="display: flex; gap: 18px; font-size: 14px">{menus}</div><div style="flex: 1"></div>'
                f'<span style="font-size: 13px; color: {T["dim"]}">Computed 14:02 · offline</span>{seg}<div style="display: flex; gap: 4px">{toggles}</div></div>')
    # C
    return (f'<div style="height: {h}px; display: flex; align-items: center; gap: 22px; padding: 0 14px; border-bottom: 1px solid {T["rule"]}; background: {T["head"]}">'
            f'<span style="font-weight: 600; font-size: 14px">[Tool name]</span><div style="display: flex; gap: 16px; font-size: 13px">{menus}</div>'
            f'<div style="display: flex; align-items: center; gap: 8px; padding: 0 10px; height: {h-12}px; border: 1px solid {T["rule"]}; border-radius: {r}px; color: {T["dim"]}; font-size: 13px; width: 320px">{icon("search", 13)}<span>Find a platform, link, flag or value</span></div>'
            f'<div style="flex: 1"></div><span style="font-size: 12px; color: {T["dim"]}; font-family: {D["idf"]}">UA-01 sortie 2026-10-21 · 2450.0 MHz</span>{seg}<div style="display: flex; gap: 2px">{toggles}</div></div>')

def statusbar(T, D, variant, h):
    num = D['num']
    items = ['Ready', 'Computed 14:02:11', '11 560 samples × 3 links', 'ITM 1.2.2 · P.526-15 · P.676-13', 'DEM 1″ · k = 4/3', 'Offline']
    sep = f'<span style="color: {T["faint"]}">|</span>'
    left = sep.join(f'<span>{i}</span>' for i in items)
    right = f'<span style="display: flex; align-items: center; gap: 6px; color: {T["text"]}">{icon("flag", 11, T["flag"])}F1 model validity · F2 attitude missing</span>'
    return (f'<div style="height: {h}px; display: flex; align-items: center; justify-content: space-between; padding: 0 {10 if variant=="A" else 16}px; border-top: 1px solid {T["rule"]}; background: {T["head"]}; '
            f'font-family: {num if variant=="A" else D["ui"]}; font-size: {D["lfs"]-(0 if variant=="A" else 1)}px; color: {T["dim"]}"><div style="display: flex; gap: 10px">{left}</div>{right}</div>')

def link_header(T, D, variant, big=False):
    fs = D['fs']
    if variant == 'A':
        return (f'<div style="display: flex; align-items: center; justify-content: space-between; padding: 6px 8px; border-bottom: 1px solid {T["rule"]}; font-size: {D["lfs"]+0.5}px">'
                f'<div style="display: flex; flex-direction: column; gap: 2px"><span><span style="font-weight: 700">L1 C2 DOWNLINK</span> <span style="color: {T["dim"]}">ANT-UA-1 → ANT-GS-1</span></span>'
                f'<span style="color: {T["dim"]}">T+01:42:37 · d 38.4 km · f 2450.0 MHz · B 5.0 MHz</span></div>{margin_banner(T, D)}</div>')
    if variant == 'B':
        return (f'<div style="padding: 18px 20px 12px; display: flex; flex-direction: column; gap: 8px">'
                f'<div style="display: flex; align-items: center; justify-content: space-between"><span style="font-size: 20px; font-weight: 600">L1 · C2 downlink</span>{margin_banner(T, D, True)}</div>'
                f'<div style="font-size: 14px; color: {T["dim"]}; line-height: 1.5">ANT-UA-1 (UA-01, ventral blade) to ANT-GS-1 (GCS-North sector) at <span style="color: {T["text"]}; font-variant-numeric: tabular-nums">T+01:42:37</span>. Distance 38.4 km, 2450.0 MHz, 5.0 MHz bandwidth.</div></div>')
    sel = (f'<button type="button" style="display: inline-flex; align-items: center; gap: 8px; height: 30px; padding: 0 10px; border: 1px solid {T["rule"]}; background: {T["btn"]}; color: {T["text"]}; border-radius: {D["r"]}px; font-size: 14px; font-weight: 600">'
           f'{icon("link", 13)}L1 C2 downlink{icon("chevd", 12)}</button>')
    return (f'<div style="display: flex; align-items: center; justify-content: space-between; padding: 10px 12px; border-bottom: 1px solid {T["rule"]}">'
            f'<div style="display: flex; align-items: center; gap: 10px">{sel}<span style="font-size: 12px; color: {T["dim"]}; font-family: {D["idf"]}">ANT-UA-1 → ANT-GS-1 · 38.4 km</span></div>{margin_banner(T, D)}</div>')

# ================================================================ A  Instrument
def main_A(T):
    D = DIR['A']; W, H = 1920, 1080
    top, tl, sb = 30, 238, 22
    mid = H - top - tl - sb
    treeW, rightW = 250, 548
    gW = W - treeW - rightW - 10
    gH = mid - 24
    budH = 446
    profH = mid - budH - 5
    left = (f'<div style="width: {treeW}px; flex: none; display: flex; flex-direction: column; background: {T["panel"]}">'
            + panel_head(T, D, 'Scenario', ibtn('search', T, D, 'Filter', 20, False, 12), 24) + tree(T, D, 'A', treeW) + '</div>')
    ghead = panel_head(T, D, 'Globe', f'<span style="font-size: {D["lfs"]}px; color: {T["dim"]}">FOLLOW UA-01 · EXAG ×1.0</span>', 24, False)
    centre = f'<div style="width: {gW}px; flex: none; display: flex; flex-direction: column; background: {T["panel"]}">{ghead}{globe_block(T, D, gW, gH, "A")}</div>'
    bud = (f'<div style="height: {budH}px; flex: none; display: flex; flex-direction: column; background: {T["panel"]}">'
           + panel_head(T, D, 'Link budget', f'<span style="font-size: {D["lfs"]}px; color: {T["dim"]}">MIN/MAX OVER FLIGHT</span>', 24)
           + link_header(T, D, 'A') + f'<div style="padding: 2px 0">{budget_table(T, D, "A", rightW)}</div></div>')
    prof = (f'<div style="flex: 1; display: flex; flex-direction: column; background: {T["panel"]}; min-height: 0">'
            + panel_head(T, D, 'Path profile', f'<span style="font-size: {D["lfs"]}px; color: {T["dim"]}">k 4/3 · VERT ×25 · 1ST FRESNEL</span>', 24)
            + f'<div style="padding: 4px 0 0">{profile_svg(T, D, rightW, profH-30, "pa", 10)}</div></div>')
    right = f'<div style="width: {rightW}px; flex: none; display: flex; flex-direction: column">{bud}{splitter(T, False)}{prof}</div>'
    middle = f'<div style="height: {mid}px; display: flex">{left}{splitter(T)}{centre}{splitter(T)}{right}</div>'
    btns, speed, time, flags, stats, zoom = tl_controls(T, D, 'A')
    tlbar = (f'<div style="height: 32px; display: flex; align-items: center; gap: 14px; padding: 0 10px; border-bottom: 1px solid {T["rule2"]}">'
             f'{lbl("Timeline", T, D, "color: " + T["text"])}<div style="display: flex; gap: 3px">{btns}</div><div style="display: flex; gap: 2px">{speed}</div>{time}<div style="flex: 1"></div>{stats}{flags}{zoom}'
             f'<button type="button" aria-label="Collapse timeline" style="width: 22px; height: 22px; border: none; background: transparent; color: {T["dim"]}; display: inline-flex; align-items: center; justify-content: center; padding: 0">{icon("chevd", 12)}</button></div>')
    rib = f'<div style="padding: 5px 14px 3px 56px">{ribbon(T, D, W-70, 12, "ra")}</div>'
    timeline = (f'<div style="height: {tl}px; background: {T["panel"]}; border-top: 1px solid {T["rule"]}">{tlbar}{rib}'
                f'{timeline_svg(T, D, W, tl-32-20-4, "ta", fs=10)}</div>')
    body = topbar(T, D, 'A', top) + middle + splitter(T, False, 0) + timeline + statusbar(T, D, 'A', sb)
    return board(f'A Instrument, {T["name"].lower()}', W, H, body, T, D)

# ================================================================ B  Analyst workbench
def main_B(T):
    D = DIR['B']; W, H = 1920, 1080
    top, sb = 56, 28
    mid = H - top - sb
    sideW, inspW = 300, 620
    cW = W - sideW - inspW - 10
    tlH = 318
    gH = mid - tlH - 5
    side = (f'<div style="width: {sideW}px; flex: none; display: flex; flex-direction: column; background: {T["panel"]}; border-right: 1px solid {T["rule"]}">'
            + panel_head(T, D, 'Scenario', ibtn('search', T, D, 'Filter', 26, False, 13), 44) + tree(T, D, 'B', sideW) + '</div>')
    globe_card = f'<div style="height: {gH}px; flex: none; display: flex; flex-direction: column; background: {T["panel"]}; border-bottom: 1px solid {T["rule"]}">{globe_block(T, D, cW, gH, "B")}</div>'
    btns, speed, time, flags, stats, zoom = tl_controls(T, D, 'B')
    tlhead = (f'<div style="display: flex; align-items: center; gap: 16px; padding: 12px 16px 8px">{btns}<div style="display: flex; gap: 2px">{speed}</div>{time}<div style="flex: 1"></div>{zoom}'
              f'<button type="button" aria-label="Collapse timeline" style="width: 26px; height: 26px; border: none; background: transparent; color: {T["dim"]}; display: inline-flex; align-items: center; justify-content: center; padding: 0">{icon("chevd", 13)}</button></div>')
    tlsub = f'<div style="display: flex; align-items: center; justify-content: space-between; padding: 0 16px 6px">{stats}{flags}</div>'
    rib = f'<div style="padding: 2px 18px 6px 62px">{ribbon(T, D, cW-80, 14, "rb")}</div>'
    tlsvg = timeline_svg(T, D, cW, tlH - 52 - 24 - 22, 'tb', fs=11.5, padL=60)
    tlcard = f'<div style="flex: 1; background: {T["panel"]}; display: flex; flex-direction: column">{tlhead}{tlsub}{rib}{tlsvg}</div>'
    centre = f'<div style="width: {cW}px; flex: none; display: flex; flex-direction: column">{globe_card}{splitter(T, False)}{tlcard}</div>'
    profH = 262
    insp = (f'<div style="width: {inspW}px; flex: none; display: flex; flex-direction: column; background: {T["panel"]}; border-left: 1px solid {T["rule"]}">'
            + panel_head(T, D, 'Link budget', f'<span style="font-size: 13px; color: {T["dim"]}">Signed contributions</span>', 44)
            + link_header(T, D, 'B')
            + f'<div style="padding: 0 12px">{budget_table(T, D, "B", inspW-24)}</div>'
            + f'<div style="flex: 1"></div>'
            + panel_head(T, D, 'Path profile', f'<span style="font-size: 13px; color: {T["dim"]}">k = 4/3, vertical ×25</span>', 44, True, f'border-top: 1px solid {T["rule"]}')
            + f'<div style="padding: 8px 10px 10px">{profile_svg(T, D, inspW-20, profH-60, "pb", 11.5, padL=52)}</div></div>')
    middle = f'<div style="height: {mid}px; display: flex">{side}{splitter(T)}{centre}{splitter(T)}{insp}</div>'
    body = topbar(T, D, 'B', top) + middle + statusbar(T, D, 'B', sb)
    return board(f'B Analyst workbench, {T["name"].lower()}', W, H, body, T, D)

# ================================================================ C  Traceable console
def flags_inbox(T, D, width):
    h = ''
    for f in FLAGS:
        at = f['at']
        bg = T['sel'] if f['id'] == 'F1' else 'transparent'
        h += (f'<div style="display: flex; gap: 8px; padding: 7px 12px; background: {bg}; border-bottom: 1px solid {T["rule2"]}">'
              f'<span style="padding-top: 2px">{icon("flag", 12, T["flag"])}</span>'
              f'<div style="flex: 1; min-width: 0"><div style="display: flex; justify-content: space-between; gap: 6px; font-size: 12px"><span style="font-family: {D["idf"]}; color: {T["flag"]}">{f["id"]} · {f["kind"]}</span>'
              f'<span style="font-family: {D["idf"]}; color: {T["dim"]}">{hms(f["t0"])}</span></div>'
              f'<div style="font-size: 12.5px; color: {T["text"] if at else T["dim"]}; line-height: 1.35">{f["text"]}</div>'
              + (f'<div style="font-size: 11.5px; color: {T["dim"]}; line-height: 1.35; margin-top: 2px">{f["detail"]}</div>' if (at and f['detail']) else '')
              + '</div></div>')
    return h

def main_C(T):
    D = DIR['C']; W, H = 1920, 1080
    top, sb = 44, 24
    mid = H - top - sb
    railW, treeW, inspW = 44, 250, 610
    cW = W - railW - treeW - inspW - 10
    tlH = 262
    upper = mid - tlH - 5
    rail = ''.join(ibtn(n, T, D, l, 34, a, 15) for n, l, a in [('tree', 'Scenario', True), ('flag', 'Flags', False), ('db', 'Data sources', False), ('sigma', 'Models', False), ('gear', 'Settings', False)])
    rail = f'<div style="width: {railW}px; flex: none; display: flex; flex-direction: column; align-items: center; gap: 4px; padding-top: 8px; background: {T["head"]}; border-right: 1px solid {T["rule"]}">{rail}</div>'
    treeH = 470
    leftp = (f'<div style="width: {treeW}px; flex: none; display: flex; flex-direction: column; background: {T["panel"]}">'
             + panel_head(T, D, 'Scenario', '', 32) + f'<div style="height: {treeH}px; overflow: hidden">{tree(T, D, "C", treeW)}</div>'
             + panel_head(T, D, 'Flags', f'<span style="font-size: 12px; color: {T["dim"]}">2 at cursor · 5 total</span>', 32, True, f'border-top: 1px solid {T["rule"]}')
             + f'<div style="flex: 1; overflow: hidden">{flags_inbox(T, D, treeW)}</div></div>')
    gHead = (f'<div style="height: 32px; display: flex; align-items: center; justify-content: space-between; padding: 0 12px; background: {T["head"]}; border-bottom: 1px solid {T["rule"]}">'
             f'<span style="font-size: 12px; color: {T["dim"]}">Tracing <span style="color: {T["text"]}">Diffraction − 9.9 dB</span> · highlighted on globe, path profile and budget</span>'
             f'<button type="button" style="border: 1px solid {T["rule"]}; background: {T["btn"]}; color: {T["text"]}; border-radius: {D["r"]}px; height: 22px; font-size: 12px; padding: 0 8px">Clear trace</button></div>')
    centre = f'<div style="width: {cW}px; flex: none; display: flex; flex-direction: column; background: {T["panel"]}">{gHead}{globe_block(T, D, cW, upper-32, "C", True)}</div>'
    profH = upper - 0
    insp = (f'<div style="width: {inspW}px; flex: none; display: flex; flex-direction: column; background: {T["panel"]}">'
            + panel_head(T, D, 'Link inspector', f'<span style="font-size: 12px; color: {T["dim"]}">Trend ±15 min · running level dBW</span>', 32)
            + link_header(T, D, 'C')
            + f'<div style="padding: 2px 4px">{budget_table(T, D, "C", inspW-8)}</div><div style="flex: 1"></div></div>')
    upperrow = f'<div style="height: {upper}px; display: flex">{centre}{splitter(T)}{insp}</div>'
    # bottom: path profile strip + timeline side by side? -> timeline full under centre+insp, profile docked in timeline row left
    profW = 560
    tlW = cW + inspW + 5 - profW - 5
    btns, speed, time, flags, stats, zoom = tl_controls(T, D, 'C')
    tlhead = (f'<div style="height: 44px; display: flex; align-items: center; gap: 12px; padding: 0 12px; border-bottom: 1px solid {T["rule2"]}">{btns}<div style="display: flex; gap: 2px">{speed}</div>{time}<div style="flex: 1"></div>{zoom}</div>')
    rib = f'<div style="padding: 6px 16px 2px 56px">{ribbon(T, D, tlW-72, 12, "rc")}</div>'
    tl = (f'<div style="width: {tlW}px; flex: none; display: flex; flex-direction: column; background: {T["panel"]}">{tlhead}{rib}'
          f'{timeline_svg(T, D, tlW, tlH-44-20, "tc", fs=10.5)}</div>')
    prof = (f'<div style="width: {profW}px; flex: none; display: flex; flex-direction: column; background: {T["panel"]}">'
            + panel_head(T, D, 'Path profile', f'<span style="font-size: 12px; color: {T["dim"]}">k 4/3 · ×25</span>', 32)
            + f'<div style="padding: 4px 0">{profile_svg(T, D, profW, tlH-40, "pc", 10.5, trace=True)}</div></div>')
    lower = f'<div style="height: {tlH}px; display: flex">{prof}{splitter(T)}{tl}</div>'
    rightcol = f'<div style="flex: 1; display: flex; flex-direction: column; min-width: 0">{upperrow}{splitter(T, False)}{lower}</div>'
    middle = f'<div style="height: {mid}px; display: flex">{rail}{leftp}{splitter(T)}{rightcol}</div>'
    body = topbar(T, D, 'C', top) + middle + statusbar(T, D, 'C', sb)
    return board(f'C Traceable console, {T["name"].lower()}', W, H, body, T, D)

# ================================================================ close-ups with spec notes
NOTES = {
 'A': dict(
    title='A · Instrument',
    pov='The screen is a test set. Every pixel carries a reading; the eye learns fixed positions and scans them.',
    type=[('Everything', 'Monospace (JetBrains Mono / IBM Plex Mono, bundled locally), 11.5 px; labels 10 px upper case, +0.08 em tracking.'),
          ('Numerals', 'Monospace digits align by construction; minus is U+2212 so signed columns line up.'),
          ('Hierarchy', 'Weight and position only. No size changes inside panels.')],
    colors=[('Ground', 'bg'), ('Panel', 'panel'), ('Rule', 'rule'), ('Text', 'text'), ('Label', 'dim'), ('Good', 'good'), ('Marginal', 'marg'), ('Failed', 'fail'), ('Flag', 'flag'), ('Measured', 'meas')],
    trade='Fastest to read for an expert who knows where to look, and Min/Max columns put the whole flight in the table. Costs: monospace labels are wide, so names truncate; a newcomer finds it terse; small type is tiring on long sessions unless the user zooms.'),
 'B': dict(
    title='B · Analyst workbench',
    pov='The screen is a notebook page. Each number sits next to a sentence that says where it came from.',
    type=[('UI and text', 'Inter (bundled locally), 14 px body, 17 to 20 px headings, sentence case.'),
          ('Numerals', 'Inter with tabular, lining figures (tnum, lnum), right-aligned; minus is U+2212.'),
          ('Hierarchy', 'Size and weight; generous line height (1.35 to 1.5) and white space instead of rules.')],
    colors=[('Ground', 'bg'), ('Surface', 'panel'), ('Rule', 'rule'), ('Text', 'text'), ('Secondary', 'dim'), ('Good', 'good'), ('Marginal', 'marg'), ('Failed', 'fail'), ('Flag', 'flag'), ('Measured', 'meas')],
    trade='Easiest to learn, easiest to review with someone else, and the derivation column answers "where did this come from" without a click. Costs: about 30 % less on screen than A, the globe gets less area, and the light primary theme is harsh in a dim room (the dark variant fixes that).'),
 'C': dict(
    title='C · Traceable console (my proposal)',
    pov='Organised around tracing: pick any term and see how it moved over time and where it lives on the globe and the path. Mid-tone "dusk" ground because the globe is used in dim rooms for hours.',
    type=[('UI', 'IBM Plex Sans (bundled locally), 13 px; labels 12 px semibold, sentence case.'),
          ('Numerals', 'Plex Sans tabular figures for values; Plex Mono for IDs, timestamps and flag codes so they read as references.'),
          ('Hierarchy', 'Medium density: between A and B. One neutral trace highlight (brackets, inset bar) for the selected term.')],
    colors=[('Ground', 'bg'), ('Panel', 'panel'), ('Rule', 'rule'), ('Text', 'text'), ('Label', 'dim'), ('Good', 'good'), ('Marginal', 'marg'), ('Failed', 'fail'), ('Flag', 'flag'), ('Trace', 'trace')],
    trade='Better than A or B at the question users will actually ask ("why did the margin drop here?"): per-term trend sparklines, running level, a flags inbox and a cross-view trace. Costs: more moving parts to build and test; sparklines need careful scaling (each row is self-scaled, so slopes are not comparable between rows); a mid-tone ground gives a little less contrast than pure black or white.'),
}

def spec_note(T, D, key, width):
    n = NOTES[key]
    fs = 14
    h = f'<div style="width: {width}px; display: flex; flex-direction: column; gap: 18px; font-family: {FONT_SANS}; color: {T["text"]}">'
    h += f'<div><div style="font-size: 22px; font-weight: 600; margin-bottom: 8px">{n["title"]}</div><div style="font-size: {fs}px; line-height: 1.5; color: {T["dim"]}">{n["pov"]}</div></div>'
    h += f'<div><div style="font-size: 12px; font-weight: 600; color: {T["dim"]}; margin-bottom: 8px">Typography</div>'
    for a, b in n['type']:
        h += f'<div style="display: grid; grid-template-columns: 96px minmax(0,1fr); gap: 10px; font-size: 13px; line-height: 1.45; padding: 5px 0; border-top: 1px solid {T["rule2"]}"><span style="color: {T["dim"]}">{a}</span><span>{b}</span></div>'
    spec = f'<div style="margin-top: 10px; padding: 10px 12px; border: 1px solid {T["rule"]}; border-radius: {D["r"]}px; font-family: {D["num"]}; font-variant-numeric: tabular-nums; font-size: 18px; display: flex; flex-direction: column; gap: 4px; align-items: flex-end"><span>−118.6 dBW</span><span>−142.0 dB</span><span>14.0 dBi</span><span style="font-size: 12px; color: {T["dim"]}; font-family: {D.get("idf", D["num"])}">T+01:42:37 · F1</span></div>'
    h += spec + '</div>'
    h += f'<div><div style="font-size: 12px; font-weight: 600; color: {T["dim"]}; margin-bottom: 8px">Colour roles ({T["name"].lower()} theme)</div><div style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px 14px">'
    for nm, k in n['colors']:
        c = T.get(k, '#000')
        h += f'<div style="display: flex; align-items: center; gap: 8px; font-size: 12.5px"><span style="width: 22px; height: 16px; background: {c}; border: 1px solid {T["rule"]}; border-radius: 2px; flex: none"></span><span style="flex: 1">{nm}</span><span style="font-family: {FONT_MONO}; font-size: 11.5px; color: {T["dim"]}">{c}</span></div>'
    h += '</div>'
    h += (f'<div style="margin-top: 10px; font-size: 12.5px; line-height: 1.45; color: {T["dim"]}">Margin states use shape and line pattern as well as hue: '
          f'<span style="display: inline-flex; align-items: center; gap: 4px; color: {T["text"]}">{glyph("good", T["good"], 10)} solid</span>, '
          f'<span style="display: inline-flex; align-items: center; gap: 4px; color: {T["text"]}">{glyph("marg", T["marg"], 10)} dashed</span>, '
          f'<span style="display: inline-flex; align-items: center; gap: 4px; color: {T["text"]}">{glyph("fail", T["fail"], 10)} dotted / cross-hatched</span>. '
          f'Hues are blue / amber / magenta-red with distinct lightness. Flags are a dashed lavender diamond with an ID, never a fill. The globe keeps one on-imagery palette with dark casing in both themes.</div></div>')
    h += f'<div><div style="font-size: 12px; font-weight: 600; color: {T["dim"]}; margin-bottom: 8px">Trade-off</div><div style="font-size: 13.5px; line-height: 1.5">{n["trade"]}</div></div>'
    h += '</div>'
    return h

def closeup(key, T):
    D = DIR[key]; W, H = 1440, 1520
    pad = 40
    noteW = 440
    tblW = W - pad*3 - noteW
    variant = key
    big = key != 'A'
    head = f'<div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px">{lbl("Link budget · close-up at 1:1", T, D, "color: " + T["text"])}<span style="font-size: 12px; color: {T["dim"]}">{"Basic transmission loss expanded" if key != "C" else "Diffraction row traced"}</span></div>'
    tbl_scale = 'A'
    tbox = (f'<div style="background: {T["panel"]}; border: 1px solid {T["rule"]}; border-radius: {D["r"]}px; overflow: hidden">'
            + link_header(T, D, variant) + f'<div style="padding: 4px {0 if key=="A" else 8}px 8px">{budget_table(T, D, variant, tblW - (0 if key=="A" else 16), big=(key=="A"))}</div></div>')
    tlh = 400 if key != 'B' else 330
    zt0, zt1 = 5400, 7500
    btns, speed, time, flags, stats, zoom = tl_controls(T, D, key)
    zoomlbl = f'<span style="font-size: {D["lfs"]}px; color: {T["dim"]}; font-family: {D["num"]}">Zoomed 01:30:00 – 02:05:00</span>'
    tl = (f'<div style="background: {T["panel"]}; border: 1px solid {T["rule"]}; border-radius: {D["r"]}px; overflow: hidden">'
          f'<div style="display: flex; align-items: center; gap: 14px; padding: 10px 12px; border-bottom: 1px solid {T["rule2"]}">{btns}{time}<div style="flex: 1"></div>{zoomlbl}</div>'
          f'<div style="padding: 8px 16px 4px 60px">{ribbon(T, D, W - pad*2 - 80, 14, "rz" + key, zt0, zt1)}</div>'
          f'{timeline_svg(T, D, W - pad*2 - 2, tlh, "tz" + key, zt0, zt1, fs=12, padL=60)}'
          f'<div style="display: flex; justify-content: space-between; padding: 6px 16px 10px; border-top: 1px solid {T["rule2"]}">{stats}{flags}</div></div>')
    upperH = H - pad*2 - tlh - 120
    body = (f'<div style="position: absolute; inset: {pad}px; display: flex; flex-direction: column; gap: 24px">'
            f'<div style="display: flex; gap: {pad}px; align-items: flex-start"><div style="width: {tblW}px; flex: none">{head}{tbox}</div>{spec_note(T, D, key, noteW)}</div>'
            f'<div>{lbl("Timeline plot · close-up", T, D, "color: " + T["text"] + "; display: block; margin-bottom: 10px")}{tl}</div></div>')
    return board(f'{key} close-up: link budget and timeline', W, H, body, T, D)

# ================================================================ comparison
def comparison():
    T = TH['B_light']; D = DIR['B']; W, H = 1920, 1080
    pad = 48
    colW = (W - pad*2 - 32*2) // 3
    cols = ''
    spec = [('A', 'Instrument', TH['A_dark'], 'Dark primary', 'Maximum readings per pixel. For the expert who already knows where to look.'),
            ('B', 'Analyst workbench', TH['B_light'], 'Light primary', 'Every number explained in place. For review, reporting and new users.'),
            ('C', 'Traceable console', TH['C_dusk'], 'Dusk primary', 'Built around "why did this number change?". For long diagnostic sessions in a dim room.')]
    for key, name, TT_, prim, pov in spec:
        Dk = DIR[key]
        sample_rows = ''
        for k in ('btl', 'pr', 'm'):
            rw = [r for r in ROWS if r['k'] == k][0]
            st = glyph('marg', TT_['marg'], 10) if k == 'm' else ''
            fl = flagbadge('F1', TT_, Dk, True) if k == 'btl' else ''
            sample_rows += (f'<div style="display: grid; grid-template-columns: minmax(0,1fr) 90px 40px 44px; gap: 10px; align-items: center; height: {Dk["row"]+2}px; border-bottom: 1px solid {TT_["rule2"]}; padding: 0 10px; font-family: {Dk["ui"]}; font-size: {Dk["fs"]}px">'
                            f'<span style="white-space: nowrap; overflow: hidden; font-weight: {600 if rw.get("res") else 400}">{rw["label"]}</span>'
                            f'<span style="display: flex; justify-content: flex-end; align-items: center; gap: 6px; font-family: {Dk["num"]}; font-variant-numeric: tabular-nums; font-weight: {600 if rw.get("res") else 400}">{st}{f1(rw["v"])}</span>'
                            f'<span style="color: {TT_["dim"]}; font-family: {Dk["num"]}">{rw["u"]}</span><span style="display: flex; justify-content: flex-end">{fl}</span></div>')
        swatch = ''.join(f'<span style="flex: 1; height: 18px; background: {TT_[k]}"></span>' for k in ('bg', 'panel', 'rule', 'dim', 'text', 'good', 'marg', 'fail', 'flag'))
        cols += (f'<div style="width: {colW}px; flex: none; display: flex; flex-direction: column; gap: 14px">'
                 f'<div><div style="font-size: 13px; color: {T["dim"]}; font-weight: 600">Direction {key} · {prim}</div><div style="font-size: 26px; font-weight: 600; margin: 2px 0 6px">{name}</div>'
                 f'<div style="font-size: 15px; line-height: 1.5; color: {T["dim"]}; min-height: 46px">{pov}</div></div>'
                 f'<div style="background: {TT_["panel"]}; color: {TT_["text"]}; border: 1px solid {TT_["rule"]}; border-radius: {Dk["r"]}px; padding: 8px 0 4px">{sample_rows}'
                 f'<div style="display: flex; gap: 0; margin: 10px 10px 6px; border: 1px solid {TT_["rule"]}">{swatch}</div></div></div>')
    crit = [
        ('Information on screen', ['Highest. Min/Max columns, full-width timeline, thin chrome.', 'Lowest. Derivation column and white space cost roughly a third of the density.', 'Middle. Trend and running-level columns add data, not chrome.']),
        ('Reading numbers for hours', ['Small mono type; relies on user zoom.', 'Best: large proportional tabular figures.', 'Good: 13 to 15 px tabular figures on a lower-contrast ground.']),
        ('Dim room, globe in use', ['Good (black). Glare-free, highest contrast.', 'Weak in light primary; dark variant needed.', 'Best: dusk ground matches typical globe imagery luminance.']),
        ('Tracing a number to inputs', ['Flag codes and min/max; source needs a click.', 'Derivation text in every row.', 'Trend per term, running level, flags inbox, cross-view trace.']),
        ('Learning curve', ['Steep. Terse upper-case labels.', 'Gentle. Reads like a report.', 'Moderate.']),
        ('Build and test effort', ['Low to moderate.', 'Low.', 'Highest: sparklines, linked highlight, flags inbox.']),
    ]
    rows = ''
    for i, (c, vals) in enumerate(crit):
        rows += f'<div style="display: grid; grid-template-columns: 220px repeat(3, minmax(0,1fr)); column-gap: 32px; padding: 10px 0; border-top: 1px solid {T["rule"]}; font-size: 14px; line-height: 1.45"><span style="font-weight: 600">{c}</span>' + ''.join(f'<span style="color: {T["dim"]}">{v}</span>' for v in vals) + '</div>'
    shared = ('Shared across all three: same six regions, same flag IDs (F1 to F5) on globe, timeline and table; margin states coded by shape and line pattern as well as hue; '
              'tabular figures with U+2212 minus; units in every row; fonts bundled locally (all OFL); panels collapse to globe plus timeline.')
    body = (f'<div style="position: absolute; inset: {pad}px; display: flex; flex-direction: column; gap: 28px; font-family: {FONT_SANS}">'
            f'<div style="display: flex; justify-content: space-between; align-items: flex-end"><div><div style="font-size: 32px; font-weight: 600">Three directions, side by side</div>'
            f'<div style="font-size: 15px; color: {T["dim"]}; margin-top: 6px; max-width: 1100px; line-height: 1.5">{shared}</div></div></div>'
            f'<div style="display: flex; gap: 32px; padding-left: 252px">{cols}</div>'
            f'<div>{rows}</div></div>')
    return board('Comparison of directions A, B and C', W, H, body, T, D)

FILES = {
    'Main.dc.html': lambda: main_A(TH['A_dark']),
    'A-light.dc.html': lambda: main_A(TH['A_light']),
    'A-closeup.dc.html': lambda: closeup('A', TH['A_dark']),
    'B-light.dc.html': lambda: main_B(TH['B_light']),
    'B-dark.dc.html': lambda: main_B(TH['B_dark']),
    'B-closeup.dc.html': lambda: closeup('B', TH['B_light']),
    'C-dusk.dc.html': lambda: main_C(TH['C_dusk']),
    'C-light.dc.html': lambda: main_C(TH['C_light']),
    'C-closeup.dc.html': lambda: closeup('C', TH['C_dusk']),
    'Comparison.dc.html': comparison,
}

if __name__ == '__main__':
    for fn, f in FILES.items():
        s = f()
        assert '{{' not in s, fn
        open(os.path.join(OUT, fn), 'w').write(s)
        print(fn, len(s))
