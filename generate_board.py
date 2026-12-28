"""Generate the night map, the menu city and each route's exact curve.

    web/board.svg     map artwork for the browser (stations are drawn live)
    web/layout.json   route curves, so highlights sit exactly on printed routes
    assets/board.jpg  the same map for the Pygame desktop version
    assets/city.jpg   tilted city for the main menu in both versions

The SVG needs only Python. The two pictures are screenshots of SVGs, so they are
refreshed only if Google Chrome or Chromium is installed. Output is deterministic.
"""
import base64, json, math, random, re, shutil, subprocess, tempfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).parent
LAYOUT = ROOT / 'web/layout.json'
layout = json.loads(LAYOUT.read_text())
W, H = layout['width'], layout['height']
nodes = {int(k): v for k, v in layout['nodes'].items()}
rng = random.Random(2821)
out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}">']

# ---------------------------------------------------------------- geometry ---
def n(v):
    s = f'{v:.1f}'
    return s[:-2] if s.endswith('.0') else s

def path(d, fill='none', stroke='none', width=1, extra=''):
    out.append(f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{width}" '
               f'stroke-linecap="round" stroke-linejoin="round" {extra}/>')

def ring(p):
    """Compact relative path for one polygon."""
    pts = [(round(x, 1), round(y, 1)) for x, y in p]
    d = [f'M{n(pts[0][0])} {n(pts[0][1])}l']
    d.append(' '.join(f'{n(b[0]-a[0])} {n(b[1]-a[1])}' for a, b in zip(pts, pts[1:])))
    return ''.join(d) + 'z'

def clip(p, nx, ny, k):
    if not p: return []
    q = []; a = p[-1]; da = a[0]*nx+a[1]*ny-k
    for b in p:
        db = b[0]*nx+b[1]*ny-k
        if (da <= 0) != (db <= 0):
            t = da/(da-db); q.append((a[0]+t*(b[0]-a[0]), a[1]+t*(b[1]-a[1])))
        if db <= 0: q.append(b)
        a, da = b, db
    return q

def area(p):
    return abs(sum(a[0]*b[1]-b[0]*a[1] for a, b in zip(p, p[1:]+p[:1])))/2

def inset(p, d):
    q = p[:]
    for a, b in zip(p, p[1:]+p[:1]):
        dx, dy = b[0]-a[0], b[1]-a[1]; l = math.hypot(dx, dy)
        if l > 1e-5: q = clip(q, dy/l, -dx/l, (dy*a[0]-dx*a[1])/l-d)
    return q

# ------------------------------------------------------------------ routes ---
def curve(u, v, bend, shift=0):
    a, b = nodes[u], nodes[v]
    dx, dy = b['x']-a['x'], b['y']-a['y']; l = max(1, math.hypot(dx, dy))
    ox, oy = -dy/l, dx/l
    return ((a['x']+ox*shift, a['y']+oy*shift),
            (a['x']+dx/2+ox*(bend+shift), a['y']+dy/2+oy*(bend+shift)),
            (b['x']+ox*shift, b['y']+oy*shift))

def sample(c, steps=24):
    (x0, y0), (x1, y1), (x2, y2) = c
    for i in range(steps+1):
        t = i/steps; s = 1-t
        yield s*s*x0+2*s*t*x1+t*t*x2, s*s*y0+2*s*t*y1+t*t*y2

def best_bend(u, v):
    """Smallest bend that keeps a route visibly clear of stations it skips."""
    l = math.hypot(nodes[u]['x']-nodes[v]['x'], nodes[u]['y']-nodes[v]['y'])
    sign = 1 if (u+v) % 2 else -1
    def cost(bend):
        clear = min(math.hypot(x-s['x'], y-s['y']) for x, y in sample(curve(u, v, bend))
                    for k, s in nodes.items() if k not in (u, v))
        return max(0, 27-clear)*6 + abs(bend-sign*min(15, l*.1))*.35
    limit = int(min(130, l*.42))
    return min(range(-limit, limit+1, 3), key=cost)

pairs = defaultdict(list)
for e in layout['edges']:
    pairs[tuple(sorted((e['u'], e['v'])))].append(e)
ORDER = ['TAXI', 'BUS', 'METRO']
curves = defaultdict(list)
for (u, v), es in pairs.items():
    es.sort(key=lambda e: ORDER.index(e['transport']))
    bend = best_bend(u, v)
    for i, e in enumerate(es):
        # Parallel lanes when several networks join the same two stations.
        c = curve(u, v, bend, (i-(len(es)-1)/2)*6.4)
        e['d'] = f'M{n(c[0][0])} {n(c[0][1])}Q{n(c[1][0])} {n(c[1][1])} {n(c[2][0])} {n(c[2][1])}'
        curves[e['transport']].append((e['d'], c))
route_points = [p for cs in curves.values() for _, c in cs for p in sample(c)]

# --------------------------------------------------------------- buildings ---
# Quiet, slightly different roof tones give each district its own character.
ROOFS = {'West Harbor': ['#222936', '#1f2632', '#262e3c', '#1d2430'],
         'Central Business District': ['#282b38', '#242734', '#2d303e', '#212431'],
         'University Quarter': ['#262a31', '#22262d', '#2a2e36', '#1f232a'],
         'Old Town': ['#2b2931', '#27252d', '#302d36', '#24222a']}
def district(x, y):
    return min(nodes.values(), key=lambda s: math.hypot(s['x']-x, s['y']-y))['district']

yards, blocks = [], []
def block(p, angle):
    p = inset(p, .95)
    if len(p) < 3: return
    yards.append(ring(p))
    palette = ROOFS[district(sum(x for x, _ in p)/len(p), sum(y for _, y in p)/len(p))]
    c, s = math.cos(angle), math.sin(angle)
    local = [(x*c+y*s, -x*s+y*c) for x, y in p]
    lo, hi = min(x for x, y in local), max(x for x, y in local)
    y0, y1 = min(y for x, y in local), max(y for x, y in local)
    yy = y0+.9
    while yy < y1-.7:
        h = rng.uniform(8, 13); xx = lo+.8
        while xx < hi-.7:
            w = rng.uniform(8, 17)
            if rng.random() > .1:
                r = [(u*c-v*s, u*s+v*c) for u, v in [(xx, yy), (xx+w, yy), (xx+w, yy+h), (xx, yy+h)]]
                for a, b in zip(p, p[1:]+p[:1]):
                    dx, dy = b[0]-a[0], b[1]-a[1]
                    r = clip(r, dy, -dx, dy*a[0]-dx*a[1]-.6*math.hypot(dx, dy))
                    if not r: break
                if len(r) > 2 and area(r) > 5: blocks.append((r, rng.choice(palette), rng.random()))
            xx += w+1
        yy += h+1.1

def subdiv(p, angle, depth=0):
    if len(p) < 3: return
    if area(p) < rng.uniform(700, 1500) or depth > 12:
        block(p, angle+rng.uniform(-.1, .1)); return
    c, s = math.cos(angle), math.sin(angle)
    xs = [x*c+y*s for x, y in p]; ys = [-x*s+y*c for x, y in p]
    vertical = (max(xs)-min(xs)) > (max(ys)-min(ys))*rng.uniform(.8, 1.25)
    a = angle+(0 if vertical else math.pi/2)+rng.uniform(-.24, .24)
    nx, ny = math.cos(a), math.sin(a)
    vals = [x*nx+y*ny for x, y in p]
    k = min(vals)+(max(vals)-min(vals))*rng.uniform(.38, .62)
    gap = 2.6 if depth < 2 else .8
    l = clip(p, nx, ny, k-gap); r = clip(p, -nx, -ny, -k-gap)
    if area(l) < 100 or area(r) < 100: block(p, angle); return
    subdiv(l, angle, depth+1); subdiv(r, angle, depth+1)

STREET = '#12161d'
out.append(f'<rect width="{W}" height="{H}" fill="{STREET}"/>')
for x, y, w, h, a in [(0, 0, 365, 432, -.3), (365, 0, 395, 432, .42), (760, 0, 392, 432, -.18),
                      (0, 432, 365, 432, .3), (365, 432, 395, 432, -.4), (760, 432, 392, 432, .22)]:
    subdiv([(x+1, y+1), (x+w-1, y+1), (x+w-1, y+h-1), (x+1, y+h-1)], a)
path(''.join(yards), '#191e27')
# Quiet boulevards: plain pavement so they are never mistaken for a route.
for d in ['M-20 205Q130 170 250 195T520 126T830 96T1170 120', 'M290-20Q300 80 357 155T488 311',
          'M-20 715Q140 703 290 662T542 540T760 470', 'M462 884Q500 800 601 731T826 599L897 505',
          'M1044 884Q1015 780 994 690T1104 484']:
    path(d, stroke=STREET, width=6)

# ------------------------------------------------------------------- parks ---
parks = [('M12 18Q130-4 213 38Q276 76 230 130Q160 194 25 150Z', (12, 5, 245, 165)),
         ('M15 514Q115 486 201 535Q254 595 209 658Q110 716 23 660Z', (12, 498, 225, 190)),
         ('M831 39Q940-10 1050 27Q1130 67 1108 126Q1010 163 854 108Z', (831, 8, 285, 140)),
         ('M832 680Q930 645 990 690Q1044 751 976 797Q902 844 843 796Q812 745 832 680Z', (820, 660, 200, 165))]
for i, (d, (x, y, w, h)) in enumerate(parks):
    out.append(f'<clipPath id="p{i}"><path d="{d}"/></clipPath>')
    path(d, '#17291f', '#2a4434', 2)
    out.append(f'<g clip-path="url(#p{i})">')
    path(f'M{x-5} {y+h*.65:.0f}Q{x+w*.4:.0f} {y+h*.25:.0f} {x+w+5} {y+h*.5:.0f}'
         f'M{x+w*.5:.0f} {y-5}Q{x+w*.35:.0f} {y+h*.5:.0f} {x+w*.6:.0f} {y+h+5}', stroke='#25382c', width=3)
    trees = defaultdict(list)
    for _ in range(w*h//95):
        # Loose clumps look more natural than an even scatter.
        cx, cy = rng.uniform(x, x+w), rng.uniform(y, y+h)
        for _ in range(rng.randint(1, 3)):
            key = (rng.choice(['#234030', '#1f392b', '#284736']), rng.choice([5, 6.5, 8]))
            trees[key].append(f'M{n(cx+rng.uniform(-6, 6))} {n(cy+rng.uniform(-6, 6))}h0')
    for (_, size), ds in sorted(trees.items()):
        path(''.join(ds), stroke='#0c1711', width=size, extra='opacity=".45" transform="translate(.9 1.3)"')
    for (colour, size), ds in sorted(trees.items()):
        path(''.join(ds), stroke=colour, width=size)
    for (_, size), ds in sorted(trees.items()):
        path(''.join(ds), stroke='#3a5f49', width=size*.32, extra='opacity=".8" transform="translate(-.8 -1)"')
    out.append('</g>')
for d in ['M75 71Q105 39 157 49Q200 57 184 88Q156 111 100 102Q73 93 75 71Z',
          'M97 612Q118 590 148 597Q180 606 168 625Q150 640 118 636Q88 630 97 612Z']:
    path(d, '#13293d', '#2b5170', 1.6)

# ------------------------------------------------------------------- river ---
river = 'M-20 492C80 518 210 525 315 480S453 392 545 335S689 312 780 350S928 408 1040 412S1120 399 1175 382'
path(river, stroke='#0b0e13', width=66); path(river, stroke='#596476', width=62); path(river, stroke='#2a323f', width=58)
out.append('<g transform="translate(0 4)">')
for colour, width in [('#0a1623', 50), ('#13293d', 46), ('#173149', 28)]: path(river, stroke=colour, width=width)
out.append('</g>')
out.append(f'<mask id="water" maskUnits="userSpaceOnUse" x="0" y="0" width="{W}" height="{H}">'
           f'<path d="{river}" fill="none" stroke="#fff" stroke-width="44" transform="translate(0 4)"/></mask>'
           f'<mask id="span" maskUnits="userSpaceOnUse" x="0" y="0" width="{W}" height="{H}">'
           f'<path d="{river}" fill="none" stroke="#fff" stroke-width="68"/></mask><g mask="url(#water)">')
waves = defaultdict(list)
for _ in range(620):
    l = rng.uniform(5, 14)
    waves[rng.choice(['#2b5170', '#0f2234', '#234560'])].append(
        f'M{n(rng.uniform(0, W))} {n(rng.uniform(295, 540))}q{n(l/4)}-1.6 {n(l/2)} 0t{n(l/2)} 0')
for colour, ds in sorted(waves.items()):
    path(''.join(ds), stroke=colour, width=.8)
out.append('</g>')

# ------------------------------------------------------- raised buildings ---
def shade(c, k, to=(11, 14, 19)):
    v = [int(c[i:i+2], 16) for i in (1, 3, 5)]
    return '#%02x%02x%02x' % tuple(round(a+(b-a)*k) for a, b in zip(v, to))
def polyline(d, steps=14):
    """Points along a path made of M, Q, T, C, S and Z commands."""
    tok = re.findall(r'[A-Z]|-?\d+(?:\.\d+)?', d); k = 0; pts = []; cmd = ''; ctrl = None
    need = {'M': 1, 'Q': 2, 'T': 1, 'C': 3, 'S': 2}
    while k < len(tok):
        if tok[k].isalpha(): cmd = tok[k]; k += 1; continue
        g = [(float(tok[k+2*a]), float(tok[k+2*a+1])) for a in range(need[cmd])]; k += 2*need[cmd]
        if cmd == 'M': pts = [g[0]]; ctrl = g[0]; continue
        a = pts[-1]; mirror = (2*a[0]-ctrl[0], 2*a[1]-ctrl[1])
        if cmd == 'T': g = [mirror, *g]
        if cmd == 'S': g = [mirror, *g]
        ctrl = g[-2]; curve_pts = [a, *g]; n_ = len(g)
        for i in range(1, steps+1):
            t = i/steps
            pts.append(tuple(sum(math.comb(n_, j)*(1-t)**(n_-j)*t**j*p[axis] for j, p in enumerate(curve_pts)) for axis in (0, 1)))
    return pts
river_pts = polyline(river, 24)
park_pts = [polyline(d) for d, _ in parks]
def inside(p, x, y):
    hit = False
    for (a, b), (c, d) in zip(p, p[1:]+p[:1]):
        if (b > y) != (d > y) and x < (c-a)*(y-b)/(d-b)+a: hit = not hit
    return hit
dense = [p for cs in curves.values() for _, c in cs for p in sample(c, 60)]
grid = defaultdict(list)
for p in dense+[(v['x'], v['y']) for v in nodes.values()]: grid[int(p[0]//30), int(p[1]//30)].append(p)
def road_gap(x, y):
    g = [math.hypot(x-a, y-b) for i in (-1, 0, 1) for j in (-1, 0, 1) for a, b in grid[int(x//30)+i, int(y//30)+j]]
    return min(g, default=30)
CITY = []
for p, colour, z in blocks:
    cx, cy = sum(a for a, _ in p)/len(p), sum(b for _, b in p)/len(p)
    if min(math.hypot(cx-a, cy-b) for a, b in river_pts) < 37 or any(inside(q, cx, cy) for q in park_pts): continue
    gap = min(road_gap(*q) for q in p+[(cx, cy)])
    if gap < 6: continue                       # every route runs along an open avenue
    tall = 1.7 if district(cx, cy).startswith('Central') else 1
    CITY.append((p, colour, (4+z*z*12*tall)*min(1, gap/16+.25), z, cx, cy))
bands = defaultdict(lambda: defaultdict(list)); windows = []
def turn(p): return sum(a[0]*b[1]-b[0]*a[1] for a, b in zip(p, p[1:]+p[:1])) > 0
for p, colour, h, z, cx, cy in CITY:
    if not turn(p): p = p[::-1]
    b = bands[int(max(y for _, y in p)//5)]
    b[0, '#0b0e13'].append(ring([(x+h*.45, y+h*.25) for x, y in p]))
    for (x0, y0), (x1, y1) in zip(p, p[1:]+p[:1]):
        nx, ny = y1-y0, x0-x1; l = math.hypot(nx, ny)
        if l < 1.2 or ny/l < .12: continue
        b[1, shade(colour, .72 if nx > 0 else .42)].append(ring([(x0, y0), (x1, y1), (x1, y1-h), (x0, y0-h)]))
        if h > 5 and l > 5 and rng.random() < .3:
            t = rng.uniform(.25, .75); windows.append((int(max(y for _, y in p)//5), f'M{n(x0+(x1-x0)*t)} {n(y0+(y1-y0)*t-h*rng.uniform(.35, .7))}h1.500'))
    b[2, shade(colour, .01+z*.09, (150, 170, 205))].append(ring([(x, y-h) for x, y in p]))
lit = defaultdict(list)
for k, d in windows: lit[k].append(d)
for k in sorted(bands):
    for (layer, colour), ds in sorted(bands[k].items()):
        path(''.join(ds), colour, '#3a4455' if layer == 2 else 'none', .4, 'opacity=".6"' if layer == 0 else '')
    if lit[k]: path(''.join(lit[k]), stroke='#e6d3a3', width=1.5, extra='opacity=".75"')

# --------------------------------------------------------------- landmarks ---
def label_spot(name, lines):
    half_w, half_h = max(map(len, lines))*5.1, len(lines)*8.5
    own = [s for s in nodes.values() if s['district'] == name]
    cx, cy = sum(s['x'] for s in own)/len(own), sum(s['y'] for s in own)/len(own)
    def cost(p):
        x, y = p
        gap = lambda a, b: math.hypot(max(0, abs(a-x)-half_w), max(0, abs(b-y)-half_h))
        hits = sum(1 for a, b in route_points if gap(a, b) < 5)
        near = sum(1 for s in nodes.values() if gap(s['x'], s['y']) < 17)
        return near*60+hits*5+math.hypot(x-cx, y-cy)*.08
    spots = [(int(cx)+dx, int(cy)+dy) for dx in range(-150, 151, 10) for dy in range(-150, 151, 8)]
    return min(((x, y) for x, y in spots if half_w+14 < x < W-half_w-14 and 30 < y < H-30
                and district(x, y) == name), key=cost)
labels = {name: (name.upper().split(' ', 1), label_spot(name, name.upper().split(' ', 1))) for name in ROOFS}
obstacles = route_points+[(x+dx, y+dy) for lines, (x, y) in labels.values()
                          for dx in range(-90, 91, 15) for dy in (-14, 0, 14)]
def clearance(x, y):
    return min(math.hypot(x-a, y-b) for a, b in obstacles)
def open_spot(x, y, reach=70):
    """Nearest-to-(x, y) position that keeps artwork off the routes."""
    spots = [(x+dx, y+dy) for dx in range(-reach, reach+1, 10) for dy in range(-reach, reach+1, 10)]
    spots = [(a, b) for a, b in spots if 25 < a < W-25 and 25 < b < H-25]
    return max(spots, key=lambda s: min(clearance(*s), 30)-math.hypot(s[0]-x, s[1]-y)*.06)
for x, y in [(270, 225), (570, 215), (900, 225), (275, 700), (560, 740), (725, 610), (1025, 640)]:
    x, y = open_spot(x, y)
    out.append(f'<g transform="translate({n(x)} {n(y)})" stroke-linejoin="round">'
               '<ellipse cx="2" cy="1" rx="24" ry="17" fill="#0b0e13" opacity=".7"/>'
               '<path d="M-14 8V-4H14V8Z" fill="#5b6577" stroke="#8d98ab"/>'
               '<path d="M-17-4L0-14 17-4Z" fill="#7a859a" stroke="#a3adbf"/>'
               '<path d="M-9-1V6M-3-1V6M3-1V6M9-1V6" stroke="#2a313d" stroke-width="1.8"/>'
               '<path d="M-17 9H17" stroke="#566073" stroke-width="2"/></g>')

# -------------------------------------------------------- bridges and roads ---
roads = ''.join(d for t in ('TAXI', 'BUS') for d, _ in curves[t])
out.append('<g mask="url(#span)">')
path(roads, stroke='#0b0e13', width=15); path(roads, stroke='#39424f', width=12.6)
out.append('</g>')
# The coloured lines are drawn by the game, which dulls, lights or hides them.

# --------------------------------------------------------------- lettering ---
STYLE = ('text-anchor="middle" font-family="Avenir Next Condensed,Arial Narrow,Arial,sans-serif" font-weight="bold" '
         'paint-order="stroke" stroke-linejoin="round"')
for lines, (x, y) in labels.values():
    for i, line in enumerate(lines):
        out.append(f'<text x="{x}" y="{n(y+4+(i-(len(lines)-1)/2)*15)}" {STYLE} font-size="13" '
                   f'letter-spacing="1.8" fill="#c3cad6" stroke="#12161d" stroke-width="4.5">{line}</text>')
out.append(f'<path id="flow" d="{river}" fill="none"/><text {STYLE} font-size="12" font-style="italic" '
           'letter-spacing="1.2" fill="#8fb6d6" stroke="#173149" stroke-width="3" dy="4">'
           '<textPath href="#flow" startOffset="21.6%">River Veridian</textPath></text>')
x, y = open_spot(1035, 760, 60)
out.append(f'<g transform="translate({n(x)} {n(y)})"><circle r="21" fill="#1a1f29" stroke="#566073" stroke-width="1.2"/>'
           '<circle r="17.5" fill="none" stroke="#566073" stroke-width=".7"/>'
           '<path d="M0-16L4-4 16 0 4 4 0 16-4 4-16 0-4-4Z" fill="#aeb6c4" stroke="#566073" stroke-width=".7"/>'
           '<path d="M0-16L4-4 0 0-4-4Z" fill="#f3f0e8"/></g>')
out.append(f'<rect x="3" y="3" width="{W-6}" height="{H-6}" fill="none" stroke="#0b0e13" stroke-width="6"/>'
           f'<rect x="8.5" y="8.5" width="{W-17}" height="{H-17}" fill="none" stroke="#39424f" stroke-width="1.5"/></svg>')

BOARD = ROOT / 'web/board.svg'
BOARD.write_text(''.join(out))
LAYOUT.write_text(json.dumps(layout, separators=(',', ':')))
served = defaultdict(set)
for e in layout['edges']:
    served[e['u']].add(e['transport']); served[e['v']].add(e['transport'])

# ------------------------------------------------ tilted city for the menu ---
VW, VH = 840, 900; yaw, pitch = math.radians(-24), math.radians(41); D, F = 560, 1010; TX, TY = 560, 470
cyw, syw, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
def cam(x, y, z=0):
    x -= TX; y -= TY; X = x*cyw-y*syw; v = -(x*syw+y*cyw)
    f = max(40, D+v*cp-z*sp); return VW/2+F*X/f, VH*.56-F*(v*sp+z*cp)/f, f
fog = lambda c, f: shade(c, max(0, min(.93, (f-620)/620)), (16, 19, 26))
m = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {VW} {VH}" width="{VW}" height="{VH}"><rect width="{VW}" height="{VH}" fill="#10131a"/>']
pts = lambda ps: ' '.join(f'{x:.1f},{y:.1f}' for x, y, *_ in ps)
def poly(ps, c, z=0, extra=''):
    q = [cam(x, y, z) for x, y in ps]; m.append(f'<polygon points="{pts(q)}" fill="{fog(c, sum(a[2] for a in q)/len(q))}" {extra}/>')
def ribbon(ps, w, c, z=0, op=1):
    for a, b in zip(ps, ps[1:]):
        p, q = cam(*a, z), cam(*b, z); f = (p[2]+q[2])/2
        if f < 90: continue
        m.append(f'<path d="M{p[0]:.1f} {p[1]:.1f}L{q[0]:.1f} {q[1]:.1f}" stroke="{fog(c, f)}" stroke-width="{w*F/f:.1f}" stroke-linecap="round" opacity="{op}"/>')
gs = 48
for gx in range(-10, 34):
    for gy in range(-12, 28): poly([(gx*gs, gy*gs), (gx*gs+gs+1, gy*gs), (gx*gs+gs+1, gy*gs+gs+1), (gx*gs, gy*gs+gs+1)], '#151a23')
far = [(-300, 430), (-150, 455)]+river_pts+[(1330, 330), (1500, 300)]
ribbon(far, 62, '#4a5568'); ribbon(far, 57, '#13293d'); ribbon(far, 30, '#1b3a56')
for p in park_pts: poly(p, '#1c3226')
for w, k in ((20, .95), (16, .91), (13, .86), (11, .8)):
    for t, c in [('TAXI', '#f4c542'), ('BUS', '#35c2b4'), ('METRO', '#f2553d')]:
        for _, cv in curves[t]:
            wet = lambda q: min(math.hypot(q[0]-a, q[1]-b) for a, b in river_pts) < 29
            ps = list(sample(cv, 18))
            for a, b in zip(ps, ps[1:]): ribbon([a, b], w, shade(c, k, (19, 41, 61) if wet(a) else (21, 26, 35)))
for t, c in [('TAXI', '#f4c542'), ('BUS', '#35c2b4'), ('METRO', '#f2553d')]:
    for _, cv in curves[t]:
        ps = list(sample(cv, 18)); ribbon(ps, 8, '#0b0e13'); ribbon(ps, 3.8, c)
for k, v in nodes.items():
    x, y, f = cam(v['x'], v['y']); R = 11*F/f; e = .66
    m.append(f'<ellipse cx="{x:.1f}" cy="{y+3:.1f}" rx="{R:.1f}" ry="{R*e:.1f}" fill="#0b0e13"/><ellipse cx="{x:.1f}" cy="{y:.1f}" rx="{R:.1f}" ry="{R*e:.1f}" fill="{fog("#f4c542" if served[k]=={"TAXI"} else "#f2553d" if "METRO" in served[k] else "#35c2b4", f)}"/><ellipse cx="{x:.1f}" cy="{y:.1f}" rx="{R*.7:.1f}" ry="{R*e*.7:.1f}" fill="{fog("#f3f0e8", f)}"/>')
city = list(CITY)
r2 = random.Random(5)                       # the city carries on past the edge of the board
for gx in range(-28, 88):
    for gy in range(-34, 74):
        x, y = gx*17+r2.uniform(-1, 1), gy*17+r2.uniform(-1, 1)
        if -6 < x < W+4 and -6 < y < H+4 or gx % 5 == 0 or gy % 6 == 0: continue
        if min(math.hypot(x-a, y-b) for a, b in far) < 42: continue
        z = r2.random(); city.append(([(x-6.5, y-6), (x+6.500, y-6), (x+6.500, y+6), (x-6.500, y+6)], r2.choice(ROOFS['West Harbor']), 3+z*z*9, z, x, y))
items = []
for p, c, h, z, cx, cy in city:
    f = cam(cx, cy)[2]
    if f > 130: items.append((f, p, c, h, z))
pieces = [(cam(nodes[k]['x'], nodes[k]['y'])[2]-6, k, c, t, tc) for k, c, t, tc in [(20, '#C9305E', '1', '#fff'), (29, '#5B9BFF', '2', '#10131A'), (31, '#F08A24', '3', '#10131A')]]
items += [(q[0], q) for q in pieces]
for it in sorted(items, key=lambda q: -q[0]):
    if len(it) == 2:
        f, k, c, t, tc = it[1]; x, y, f = cam(nodes[k]['x'], nodes[k]['y']); R = 17*F/f; e = .66; T = R*.75
        m.append(f'<ellipse cx="{x+R*.35:.1f}" cy="{y+R*.2:.1f}" rx="{R*1.25:.1f}" ry="{R*e*1.2:.1f}" fill="#05070a" opacity=".6"/><path d="M{x-R:.1f} {y-T:.1f}V{y:.1f}A{R:.1f} {R*e:.1f} 0 0 0 {x+R:.1f} {y:.1f}V{y-T:.1f}Z" fill="{shade(c, .5)}"/><ellipse cx="{x:.1f}" cy="{y-T:.1f}" rx="{R:.1f}" ry="{R*e:.1f}" fill="#f3f0e8"/><ellipse cx="{x:.1f}" cy="{y-T:.1f}" rx="{R*.86:.1f}" ry="{R*e*.86:.1f}" fill="{c}"/><text transform="translate({x:.1f} {y-T+R*.33:.1f}) scale(1 .78)" text-anchor="middle" font-family="Barlow Condensed,Arial Narrow,Arial" font-weight="700" font-size="{R*1.2:.0f}" fill="{tc}">{t}</text>')
        continue
    f, p, c, h, z = it; h = h*2.3*(1 if road_gap(sum(a for a, _ in p)/len(p), sum(b for _, b in p)/len(p)) > 18 else .55)
    if not turn(p): p = p[::-1]
    base = [cam(x, y) for x, y in p]; top = [cam(x, y, h) for x, y in p]
    for i in range(len(p)):
        a, b, c1, d = base[i], base[(i+1) % len(p)], top[(i+1) % len(p)], top[i]
        if (b[0]-a[0]) >= -.6: continue
        m.append(f'<polygon points="{pts([a, b, c1, d])}" fill="{fog(shade(c, .5 if (b[1]-a[1]) > 0 else .2), f)}"/>')
        w = a[0]-b[0]; tallpx = a[1]-d[1]
        if w > 7 and tallpx > 9 and f < 1050:
            for u in range(1, int(w//6)+1):
                for q in range(1, int(tallpx//8)+1):
                    if r2.random() < .2:
                        s_ = u/(int(w//6)+1); g = q/(int(tallpx//8)+1)
                        wx = a[0]+(b[0]-a[0])*s_; wy = a[1]+(b[1]-a[1])*s_-tallpx*g
                        m.append(f'<rect x="{wx-1:.1f}" y="{wy-1.500:.1f}" width="2" height="3" fill="{fog("#e6d3a3", f)}"/>')
    m.append(f'<polygon points="{pts(top)}" fill="{fog(shade(c, .16, (150, 170, 205)), f)}" stroke="{fog("#4a5568", f)}" stroke-width=".6"/>')
m.append('</svg>')

# ---------------------------------------------------------------- pictures ---
def find_chrome():
    mac = Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
    if mac.exists(): return str(mac)
    return next(filter(None, map(shutil.which, ('google-chrome', 'chromium', 'chromium-browser', 'chrome'))), None)

def photograph(chrome, svg, size, target, folder):
    """Save an SVG as a JPEG at twice its size."""
    page = folder/f'{target.stem}.html'
    # The page turns its own canvas into a JPEG, so no image library is needed.
    page.write_text(f"""<body style="margin:0;background:#10131a"><pre id=o></pre><script>
const i=new Image();i.onload=()=>{{const c=document.createElement('canvas');c.width={size[0]*2};c.height={size[1]*2};
const g=c.getContext('2d');g.fillStyle='#10131a';g.fillRect(0,0,c.width,c.height);g.drawImage(i,0,0,c.width,c.height);
document.getElementById('o').textContent=c.toDataURL('image/jpeg',.88);document.title='done'}};
i.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent({json.dumps(svg).replace('</', '<\\/')});</script>""")
    dom = subprocess.run([chrome, '--headless=new', '--disable-gpu', f'--user-data-dir={folder}/profile-{target.stem}',
                          '--virtual-time-budget=20000', '--dump-dom', page.as_uri()], capture_output=True, text=True, timeout=120).stdout
    data = re.search(r'data:image/jpeg;base64,([A-Za-z0-9+/=]+)', dom)
    if not data: raise SystemExit(f'Chrome could not draw {target.name}.')
    target.write_bytes(base64.b64decode(data.group(1)))

chrome = find_chrome()
if chrome:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        svg = ''.join(out).replace('<svg ', f'<svg width="{W}" height="{H}" ', 1)
        photograph(chrome, svg, (W, H), ROOT/'assets/board.jpg', Path(tmp))
        photograph(chrome, ''.join(m), (VW, VH), ROOT/'assets/city.jpg', Path(tmp))
    print('Updated web/board.svg, web/layout.json, assets/board.jpg and assets/city.jpg')
else:
    print('Updated web/board.svg and web/layout.json. Install Chrome to refresh the two pictures in assets/.')
