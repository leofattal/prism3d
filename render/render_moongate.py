"""Path trace the Moongate scene with PrismRT as a light field, one picture per light group.

    python render/render_moongate.py --preview            # centre view of each light, small
    python render/render_moongate.py --out moongate/views # all views

For each eye position it writes four pictures (sky, sun, fire and, as one grey channel, moon: light
adds up, so the page can mix them into any time of day) and one depth map. Mist, sun glow and bloom
are added here, in linear light, from the full-precision depth. The lake is a perfect mirror, and its depth is that of
the *reflected* point (found by tracing a mirrored copy of the scene), so reflections get correct
parallax. Pictures hold sRGB(v / (1 + v)); depth holds s = 1 - D / z, from S_MIN..1 to 0..255.
"""
import argparse, json, math, os, struct, time
import numpy as np
import prismrt as prism
from PIL import Image

ap = argparse.ArgumentParser()
ap.add_argument("--model", default="render/assets/DragonAttenuation.glb")
ap.add_argument("--width", type=int, default=1600)
ap.add_argument("--height", type=int, default=900)
ap.add_argument("--spp", type=int, default=256)
ap.add_argument("--views", type=int, default=17)
ap.add_argument("--range", type=float, default=0.2)
ap.add_argument("--device", default="vulkan")
ap.add_argument("--layers", default="sky,sun,fire,moon")
ap.add_argument("--out", default="moongate/views")
ap.add_argument("--preview", action="store_true")
ap.add_argument("--clamp", type=float, default=3.0)
ap.add_argument("--no-prefilter", action="store_true")
ap.add_argument("--caustics", action="store_true")
args = ap.parse_args()
S_MIN = -1.0
EYE = np.array([0.0, 1.55, 8.4]); D = 7.8; VFOV = 33.0
rng = np.random.default_rng(7)
os.makedirs(args.out, exist_ok=True)

# ---------- geometry (world space, y up, the lake is y = 0) ----------
meshes = []   # (points, triangles, normals, material)

def smooth(p, t):
    n = np.zeros_like(p); f = np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]])
    for k in range(3): np.add.at(n, t[:, k], f)
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)

def add(p, t, mat, flat=False, n=None):
    p = np.asarray(p, np.float32); t = np.asarray(t, np.int32).reshape(-1, 3)
    if flat: p = p[t].reshape(-1, 3); t = np.arange(len(p), dtype=np.int32).reshape(-1, 3)
    meshes.append((p, t, smooth(p, t) if n is None else n, mat))

def grid_tris(a, b, wrap_a=False, wrap_b=False):
    i, j = np.meshgrid(np.arange(a if wrap_a else a - 1), np.arange(b if wrap_b else b - 1), indexing="ij")
    i, j = i.ravel(), j.ravel(); i2, j2 = (i + 1) % a, (j + 1) % b
    v = lambda x, y: x * b + y
    return np.concatenate([np.stack([v(i, j), v(i2, j), v(i2, j2)], 1), np.stack([v(i, j), v(i2, j2), v(i, j2)], 1)])

def lathe(profile, seg, centre, mat, flat=False, wobble=None):
    pr = np.asarray(profile, float); a = np.linspace(0, 2 * np.pi, seg, endpoint=False)
    r = pr[None, :, 0] * (np.ones((seg, 1)) if wobble is None else wobble(a)[:, None])
    p = np.stack([r * np.cos(a)[:, None], np.broadcast_to(pr[:, 1], r.shape), r * np.sin(a)[:, None]], -1)
    t = grid_tris(seg, len(pr), wrap_a=True)
    add(p.reshape(-1, 3) + centre, t, mat, flat)

def tube(path, radii, mat, seg=9):
    path = np.asarray(path, float); tan = np.gradient(path, axis=0); tan /= np.linalg.norm(tan, axis=1, keepdims=True)
    s = np.cross(tan, [0.13, 0.21, 0.97]); s /= np.linalg.norm(s, axis=1, keepdims=True); u = np.cross(tan, s)
    a = np.linspace(0, 2 * np.pi, seg, endpoint=False)
    p = path[:, None] + np.asarray(radii)[:, None, None] * (np.cos(a)[None, :, None] * s[:, None] + np.sin(a)[None, :, None] * u[:, None])
    add(p.reshape(-1, 3), grid_tris(len(path), seg, wrap_b=True), mat)

def vnoise(x, y, seed=0):
    def h(i, j):
        v = np.sin(i * 127.1 + j * 311.7 + seed * 74.7) * 43758.5453
        return v - np.floor(v)
    i, j = np.floor(x), np.floor(y); f, g = x - i, y - j; f = f * f * (3 - 2 * f); g = g * g * (3 - 2 * g)
    return (h(i, j) * (1 - f) + h(i + 1, j) * f) * (1 - g) + (h(i, j + 1) * (1 - f) + h(i + 1, j + 1) * f) * g
def fbm(x, y, o=5, seed=0):
    return sum(vnoise(x * 2 ** k, y * 2 ** k, seed + k) * 0.5 ** (k + 1) for k in range(o))

# dragon, from the glb
b = open(args.model, "rb").read(); jn = struct.unpack("<I", b[12:16])[0]
g = json.loads(b[20:20 + jn]); bin0 = 20 + jn + 8
def acc(i):
    a = g["accessors"][i]; v = g["bufferViews"][a["bufferView"]]
    ty = {5123: "<u2", 5125: "<u4", 5126: "<f4"}[a["componentType"]]; c = {"SCALAR": 1, "VEC3": 3}[a["type"]]
    o = bin0 + v.get("byteOffset", 0) + a.get("byteOffset", 0); st = v.get("byteStride", 0); sz = int(ty[-1]) * c
    if st and st != sz:
        raw = np.frombuffer(b, np.uint8, st * (a["count"] - 1) + sz, o)
        idx = np.arange(a["count"])[:, None] * st + np.arange(sz)[None]
        return np.frombuffer(raw[idx].tobytes(), ty).reshape(-1, c)
    return np.frombuffer(b, ty, a["count"] * c, o).reshape(-1, c)
pr = g["meshes"][1]["primitives"][0]
P, N, T = acc(pr["attributes"]["POSITION"]), acc(pr["attributes"]["NORMAL"]), acc(pr["indices"]).reshape(-1, 3)
toY = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float).T          # rotate +90 deg about x (row vectors)
th = math.radians(14); rot = np.array([[math.cos(th), 0, -math.sin(th)], [0, 1, 0], [math.sin(th), 0, math.cos(th)]])
R = toY @ rot
DAIS = 0.34
dp = P @ R * 0.25; dp[:, 1] += DAIS - dp[:, 1].min() + 0.003
add(dp, T, "amber", n=(N @ R).astype(np.float32))
print("dragon", dp.min(0), dp.max(0))

# stepped dais
def step(r, y0, y1, e=0.03):
    return [(r, y0), (r, y1 - e), (r - e * 0.3, y1 - e * 0.3), (r - e, y1), (0.0, y1)]
lathe(step(2.55, -0.3, 0.12), 160, (0, 0, -0.1), "stone"); lathe(step(2.2, 0.1, 0.235), 160, (0, 0, -0.1), "stone")
lathe(step(2.0, 0.2, DAIS), 160, (0, 0, -0.1), "stone")
lathe([(2.005, 0.262), (2.02, 0.27), (2.02, 0.295), (2.005, 0.303)], 160, (0, 0, -0.1), "gold")

# moon gate: a stone ring standing in the lake, with gold inlays
def ring(R0, prof, centre, mat, seg=240):
    a = np.linspace(0, 2 * np.pi, seg, endpoint=False); pr = np.asarray(prof, float)
    r = np.repeat(R0 + pr[None, :, 0], seg, 0)
    p = np.stack([r * np.sin(a)[:, None], r * np.cos(a)[:, None], np.broadcast_to(pr[:, 1], r.shape)], -1) + centre
    add(p.reshape(-1, 3), grid_tris(seg, len(pr), wrap_a=True, wrap_b=True), mat)
def box(w, d, e=0.04):
    return [(-w + e, d), (w - e, d), (w - e * .3, d - e * .3), (w, d - e), (w, -d + e), (w - e * .3, -d + e * .3), (w - e, -d), (-w + e, -d), (-w + e * .3, -d + e * .3), (-w, -d + e), (-w, d - e), (-w + e * .3, d - e * .3)]
GATE = np.array([0.0, 1.75, -2.3])
ring(2.75, box(0.2, 0.3), GATE, "stone")
for rr in (2.63, 2.87): ring(rr, box(0.022, 0.31, 0.008), GATE, "gold")
for k in range(24):     # studs around the face
    a = 2 * np.pi * (k + .5) / 24; c = GATE + [2.75 * math.sin(a), 2.75 * math.cos(a), 0.3]
    q = np.linspace(0, np.pi / 2, 7); f = np.linspace(0, 2 * np.pi, 18, endpoint=False)
    p = np.stack([np.cos(q)[:, None] * np.cos(f) * .06, np.cos(q)[:, None] * np.sin(f) * .06, np.repeat(np.sin(q)[:, None] * .035, 18, 1)], -1)
    add(p.reshape(-1, 3) + c, grid_tris(7, 18, wrap_b=True), "gold")

# karst mountains rising out of the lake
nz, nx = 420, 900
zz = -13 - 95 * np.linspace(0, 1, nz) ** 1.5; xx = np.linspace(-1.05, 1.05, nx)
X = xx[None] * (np.abs(zz)[:, None] * 0.95 + 8); Z = np.broadcast_to(zz[:, None], X.shape)
H = np.full(X.shape, -0.6); wx = (fbm(X * .35, Z * .35, 4, 3) - .5) * 2.2
for k in range(120):
    z0 = -17 - 80 * rng.random() ** 1.2; x0 = rng.uniform(-1, 1) * (abs(z0) * .9 + 7); t = abs(x0) / abs(z0)
    if t < 0.2 and z0 > -62: continue                       # keep the valley to the sun open
    r = rng.uniform(0.8, 2.1) * (0.7 + abs(z0) / 45); h = rng.uniform(2.2, 5.2) * (0.5 + abs(z0) / 26) * (0.45 if t < .2 else 1)
    d = np.hypot(X + wx - x0, (Z - z0) * rng.uniform(.7, 1.2)) / r
    H = np.maximum(H, h * (1 - np.clip(d, 0, 1.6) ** rng.uniform(1.5, 2.8)))
H = np.where(H > -0.3, H + (fbm(X * .8, Z * .8, 6, 9) - .5) * np.clip(H + .3, 0, 2.2) * 1.1 + (np.abs(fbm(X * 2.6 + Z, Z * 2.6, 4, 21) - .47) * -2 + .25) * np.clip(H + .3, 0, 1.4) * .55, H)
add(np.stack([X, np.maximum(H, -0.6), Z], -1).reshape(-1, 3), grid_tris(nz, nx)[:, ::-1], "rock")

# blossom tree leaning in from the right, and a small branch top left
blooms = []
def branch(p, d, r, length, depth):
    n = 9; pts, rad = [np.array(p, float)], [r]; d = np.array(d, float)
    for i in range(1, n):
        d = d + rng.normal(0, .17, 3) + [0, 0.02 - 0.035 * (depth < 3), 0]; d /= np.linalg.norm(d)
        pts.append(pts[-1] + d * length / n); rad.append(r * (1 - .45 * i / (n - 1)))
        if depth <= 2:
            for _ in range(5 if depth else 7):
                if rng.random() < .8: blooms.append(pts[-1] + rng.normal(0, .075, 3))
    tube(pts, rad, "bark")
    if depth == 0: return
    for _ in range(3 if depth > 1 else 2):
        i = rng.integers(3, n); q = d + rng.normal(0, .62, 3) * [1, .8, .7]; q /= np.linalg.norm(q)
        branch(pts[i], q, rad[i] * .68, length * rng.uniform(.6, .85), depth - 1)
branch((5.3, 0.6, -0.9), (-.35, 1, .02), .17, 2.3, 5)
branch((5.0, 2.7, -0.7), (-1, .42, .12), .085, 1.9, 4)
branch((-5.3, 4.1, -1.2), (1, -.1, .1), .07, 1.6, 3)
def flowers(centres, size, mat):
    up, uv = [], []
    a = np.linspace(0, 1, 5)[1:]; V, F = [[0, 0, 0]], []
    for k in range(5):
        c = 2 * np.pi * k / 5; o = len(V)
        for rr, w, z in ((.55, .3, .12), (.9, .34, .3), (1.05, .12, .42)):
            for s_ in (-1, 1): V.append([rr * math.cos(c) - s_ * w * math.sin(c), rr * math.sin(c) + s_ * w * math.cos(c), z])
        F += [[0, o, o + 1], [o, o + 2, o + 3], [o, o + 3, o + 1], [o + 2, o + 4, o + 5], [o + 2, o + 5, o + 3]]
    V, F = np.array(V), np.array(F); C = np.asarray(centres); m = len(C)
    q = rng.normal(size=(m, 3)) + [0, -.1, .9]; q /= np.linalg.norm(q, axis=1, keepdims=True)
    s_ = np.cross(q, rng.normal(size=(m, 3))); s_ /= np.linalg.norm(s_, axis=1, keepdims=True); u = np.cross(q, s_)
    sz = size * rng.uniform(.7, 1.2, m)[:, None, None]
    p = C[:, None] + sz * (V[None, :, :1] * s_[:, None] + V[None, :, 1:2] * u[:, None] + V[None, :, 2:] * q[:, None])
    add(p.reshape(-1, 3), (F[None] + np.arange(m)[:, None, None] * len(V)).reshape(-1, 3), mat)
blooms = np.array(blooms); pick = rng.random(len(blooms)) < .55
flowers(blooms[pick], .052, "petal"); flowers(blooms[~pick], .048, "petal2"); print("blossoms", len(blooms))

# lily pads, lotus lights and lanterns
def pad(x, z, r):
    a = np.linspace(.18, 2 * np.pi - .18, 40) + rng.uniform(0, 6.28); rr = np.array([0, .5, .92, 1.0]) * r
    yy = np.array([.012, .014, .02, .045])
    p = np.stack([x + rr[:, None] * np.cos(a), np.repeat(yy[:, None], 40, 1) + .008 * np.sin(a * 9) * (rr / r)[:, None], z + rr[:, None] * np.sin(a)], -1)
    add(p.reshape(-1, 3), grid_tris(4, 40)[:, ::-1], "pad")
def lotus(x, z, s):
    for ring_, (n, tilt, L) in enumerate(((9, .35, 1.0), (8, .75, .9), (6, 1.15, .72))):
        for k in range(n):
            a = 2 * np.pi * (k + ring_ * .5) / n; u = np.linspace(0, 1, 7); w = np.linspace(-1, 1, 5)
            wid = .26 * np.sin(np.pi * np.clip(u, .04, .985) ** .8); e = tilt + u * .55
            rad = L * np.cumsum(np.cos(e)) / 7; hh = L * np.cumsum(np.sin(e)) / 7
            rr = rad[:, None] - .10 * (w ** 2)[None] * wid[:, None] * 3; hy = hh[:, None] + .25 * (w ** 2)[None] * wid[:, None]
            t = w[None] * wid[:, None]
            p = np.stack([x + s * (rr * math.cos(a) - t * math.sin(a)), .03 + s * hy, z + s * (rr * math.sin(a) + t * math.cos(a))], -1)
            add(p.reshape(-1, 3), grid_tris(7, 5), "petal")
    ball((x, .03 + s * .38, z), s * .17, "flame")
def ball(c, r, mat, sy=1.0, seg=24):
    q = np.linspace(0, np.pi, seg // 2 + 1); f = np.linspace(0, 2 * np.pi, seg, endpoint=False)
    p = np.stack([np.sin(q)[:, None] * np.cos(f), np.repeat(np.cos(q)[:, None] * sy, seg, 1), np.sin(q)[:, None] * np.sin(f)], -1)
    add(p.reshape(-1, 3) * r + c, grid_tris(len(q), seg, wrap_b=True)[:, ::-1], mat)
for x, z, r in ((-2.9, 1.9, .34), (-2.35, 2.25, .24), (-3.5, 1.3, .28), (2.75, 2.0, .3), (3.3, 1.5, .36), (2.2, 2.45, .2), (-3.3, .2, .3), (3.9, .5, .3), (-4.4, -1.5, .4), (-3.9, 2.3, .2)): pad(x, z, r)
lotus(-2.95, 1.5, .34); lotus(3.05, 1.95, .3); lotus(-4.0, -.6, .33); lotus(3.75, -.3, .26)
GLOW = 16
def lantern(x, y, z, s):     # a sky lantern: glowing paper, dark rim, a flame under it
    pr = np.array([(.36, -.1), (.45, .2), (.5, .6), (.46, .86), (.3, .98), (.02, 1.0)])
    q = np.linspace(0, 5, 41); pr = np.stack([np.interp(q, range(6), pr[:, k]) for k in (0, 1)], 1) * s
    a = np.linspace(0, 2 * np.pi, 48, endpoint=False); rr = pr[None, :, 0] * (1 + .03 * np.cos(a * 8))[:, None]
    p = np.stack([rr * np.cos(a)[:, None], np.broadcast_to(pr[:, 1], rr.shape), rr * np.sin(a)[:, None]], -1).reshape(-1, 3) + (x, y, z)
    t = grid_tris(48, 41, wrap_a=True)[:, ::-1]; n = smooth(p, t); band = (pr[(t % 41).min(1), 1] / s + .1) / 1.1 * GLOW
    for k in range(GLOW):       # the paper glows brightest just above the flame
        m = np.clip(band.astype(int), 0, GLOW - 1) == k
        if m.any(): add(p, t[m], f"paper{k:02d}", n=n)
    lathe([(.35 * s, -.13 * s), (.375 * s, -.13 * s), (.375 * s, -.08 * s), (.35 * s, -.08 * s), (.35 * s, -.13 * s)], 40, (x, y, z), "gold")
    ball((x, y + .02 * s, z), .09 * s, "flame", 1.5, 14)
for l in ((-3.15, 2.5, .3, .36), (3.0, 1.45, -3.6, .42), (-2.5, 3.55, -5, .5), (-4.6, 1.75, -5.5, .55), (1.9, 4.3, -9, .7), (-6.2, 4.6, -11, .75), (6.5, 3.4, -10, .75),
          (-2.0, 5.6, -17, .9), (3.4, 6.2, -20, 1.0), (-8.5, 7.6, -24, 1.1), (9.5, 7.5, -25, 1.1), (-4.5, 8.6, -32, 1.2), (6.0, 10.4, -38, 1.3), (1.6, 8.5, -44, 1.3), (-10, 12, -46, 1.4), (14, 13, -50, 1.5)):
    lantern(*l)
SUN = EYE + np.array([.62, 1.22, -8.4]) * (112 / 8.4)
ball(SUN, 9.6, "sun", seg=96)

# ---------- materials ----------
def std(noise=None, green=None, **kw):
    ty = lambda v: ("color3", ", ".join(map(str, v))) if isinstance(v, tuple) else ("boolean", str(v).lower()) if isinstance(v, bool) else ("float", str(v))
    ins, nodes = "", ""
    if noise:
        c0, c1, sc = noise
        nodes = f'''<position name="pos" type="vector3"><input name="space" type="string" value="world"/></position>
        <multiply name="ps" type="vector3"><input name="in1" type="vector3" nodename="pos"/><input name="in2" type="vector3" value="{sc}"/></multiply>
        <fractal3d name="fr" type="float"><input name="position" type="vector3" nodename="ps"/><input name="octaves" type="integer" value="5"/></fractal3d>
        <add name="fa" type="float"><input name="in1" type="float" nodename="fr"/><input name="in2" type="float" value="0.5"/></add>
        <clamp name="fc" type="float"><input name="in" type="float" nodename="fa"/></clamp>
        <mix name="base" type="color3"><input name="bg" type="color3" value="{', '.join(map(str, c0))}"/><input name="fg" type="color3" value="{', '.join(map(str, c1))}"/><input name="mix" type="float" nodename="fc"/></mix>'''
        ins = '<input name="base_color" type="color3" nodename="base"/>'
    if green:      # moss and trees where the rock is not too steep
        nodes = nodes.replace('name="base"', 'name="rockc"') + f'''<normal name="nw" type="vector3"><input name="space" type="string" value="world"/></normal>
        <dotproduct name="ny" type="float"><input name="in1" type="vector3" nodename="nw"/><input name="in2" type="vector3" value="0, 1, 0"/></dotproduct>
        <add name="nf" type="float"><input name="in1" type="float" nodename="ny"/><input name="in2" type="float" nodename="fr"/></add>
        <smoothstep name="gm" type="float"><input name="in" type="float" nodename="nf"/><input name="low" type="float" value="0.22"/><input name="high" type="float" value="0.6"/></smoothstep>
        <mix name="base" type="color3"><input name="bg" type="color3" nodename="rockc"/><input name="fg" type="color3" value="{', '.join(map(str, green))}"/><input name="mix" type="float" nodename="gm"/></mix>'''
    for k, v in kw.items(): t, s_ = ty(v); ins += f'<input name="{k}" type="{t}" value="{s_}"/>'
    return f'<?xml version="1.0"?><materialx version="1.38">{nodes}<standard_surface name="s" type="surfaceshader">{ins}</standard_surface><surfacematerial name="m" type="material"><input name="surfaceshader" type="surfaceshader" nodename="s"/></surfacematerial></materialx>'
MX = {
    "amber": std(base=0.0, specular=1.0, specular_roughness=0.0, specular_IOR=1.5, transmission=1.0, transmission_color=(.95, .62, .17), transmission_depth=.6),
    "stone": std(noise=((.34, .33, .34), (.60, .57, .54), "5, 7, 5"), base=1.0, specular=.5, specular_roughness=.42),
    "gold": std(base=1.0, base_color=(.95, .62, .24), metalness=1.0, specular_roughness=.24),
    "rock": std(noise=((.20, .19, .18), (.50, .47, .43), "1.1, 0.4, 1.1"), green=(.07, .15, .065), base=1.0, specular=.15, specular_roughness=.7),
    "bark": std(noise=((.10, .07, .06), (.24, .17, .14), "9, 3, 9"), base=1.0, specular=.2, specular_roughness=.6),
    "pad": std(noise=((.05, .17, .08), (.14, .33, .13), "3, 3, 3"), base=1.0, specular=.6, specular_roughness=.3),
    "lake": std(base=1.0, base_color=(.004, .012, .015), specular=1.0, specular_roughness=0.0, specular_IOR=1.75),
}
DIFF = {"petal": (.93, .62, .68), "petal2": (.95, .78, .80)}
EMIT = {"flame": ("fire", (1.0, .55, .18), 7.0), "sun": ("sun", (1.0, .52, .22), 4.0)}
for k in range(GLOW):
    t = (k + .5) / GLOW; g = .42 + 1.9 * math.exp(-((t - .12) / .34) ** 2)
    EMIT[f"paper{k:02d}"] = ("fire", (1.0, .30 + .13 * g / 2.3, .06 + .05 * g / 2.3), g)

r = prism.Renderer()
def dome(fn, path):     # lat-long sky painted by fn(direction) -> rgb
    h, w = 1024, 2048; v = (np.arange(h) + .5) / h * np.pi; u = (np.arange(w) + .5) / w * 2 * np.pi
    d = np.stack([np.sin(v)[:, None] * np.cos(u), np.repeat(np.cos(v)[:, None], w, 1), np.sin(v)[:, None] * np.sin(u)], -1)
    prism.io.write(path, prism.Image(fn(d).astype(np.float32)), r); return os.path.abspath(path)
def mix(a, b, t): return np.array(a) * (1 - t[..., None]) + np.array(b) * t[..., None]
def sky_fn(d):
    e = np.clip(d[..., 1], 0, 1) ** .55; return cloud(d, mix((.66, .76, .86), (.10, .22, .50), e), (1.05, 1.06, 1.1), .75)
def sun_fn(d):          # warm band around the whole horizon; the geometric sun gives the direction
    e = np.clip(d[..., 1], 0, 1); return cloud(d, np.ones(d.shape), (1.7, 1.15, 1.05), .9) * mix((1.0, .36, .14), (.26, .13, .30), np.clip(e * 2.2, 0, 1)) * (.25 + .75 * np.exp(-e * 3.0))[..., None] * .8
def cloud(d, c, col, k):   # thin streaky cloud on a high flat layer
    y = np.maximum(d[..., 1], 0); u, v = d[..., 0] / (y + .09), d[..., 2] / (y + .09)
    a = fbm(u * .9 + 5, v * .9 + fbm(u * .5, v * .5, 3, 40) * 2.2 + 9, 6, 31)
    q = (np.clip((a - .44) * 3.2, 0, 1) * np.clip(y * 9, 0, 1) * k)[..., None]; return c * (1 - q) + np.array(col) * q
os.makedirs("render/out", exist_ok=True)
DOMES = {"sky": dome(sky_fn, "render/out/dome_sky.exr"), "sun": dome(sun_fn, "render/out/dome_sun.exr")}

def build(layer):       # layer None: the depth scene, unlit, with a mirrored copy instead of the lake
    sc = r.create_scene(); mats = {}
    for m in {m[3] for m in meshes} | {"lake"}:
        if layer is None: mats[m] = sc.add_material(diffuse=(.5, .5, .5))
        elif m in MX: mats[m] = sc.add_material(mtlx_string=MX[m])
        elif m in DIFF: mats[m] = sc.add_material(diffuse=DIFF[m])
        elif m == "sun" and layer == "moon": mats[m] = sc.add_material(emissive=(1, 1, 1), intensity=1.5)
        elif EMIT[m][0] == layer: mats[m] = sc.add_material(emissive=EMIT[m][1], intensity=EMIT[m][2])
        else: mats[m] = sc.add_material(diffuse={"paper": (.80, .52, .34), "flame": (.5, .3, .2), "sun": (0, 0, 0)}[m[:5]])
    for p, t, n, m in meshes:
        if m == "sun" and layer not in ("sun", "moon", None): continue
        if layer is None:       # keep only what is above the water: the mirrored copy must not rise out of it
            t = t[(p[t][..., 1] > 0).any(1)]; p = p * np.array([1, 1, 1], np.float32); p[:, 1] = np.maximum(p[:, 1], 0)
        sc.add_instance(sc.add_mesh(p, t, normals=n, normals_interpolation="vertex"), materials=[mats[m]])
        if layer is None:
            f = np.array([1, -1, 1], np.float32); sc.add_instance(sc.add_mesh(p * f, t[:, ::-1].copy()), materials=[mats[m]])
    if layer is not None:
        L = 400.0; q = np.array([[-L, 0, 40], [L, 0, 40], [L, 0, -L], [-L, 0, -L]], np.float32)
        sc.add_instance(sc.add_mesh(q, np.array([[0, 1, 2], [0, 2, 3]], np.int32)), materials=[mats["lake"]])
    if layer in DOMES: sc.add_environment("lat_long", texture=DOMES[layer])
    else: sc.add_environment("constant", color={"fire": (0, 0, 0), "moon": (.05, .05, .05)}.get(layer, (1, 1, 1)))
    if layer == "sky":   # a broad soft key from the upper left
        sc.add_light("rect", transform=prism.look_at((-7, 8, 7), (0, 1.3, 0)), width=6, height=6, color=(.86, .93, 1.0), intensity=5.0)
    if layer == "sun":   # the low sun, as a directional rim from behind
        sc.add_light("distant", transform=prism.look_at((5.5, 4.2, -8.5), (0, 1.2, 0)), angle=3.0, color=(1.0, .56, .26), intensity=3.2)
    if layer == "moon":
        sc.add_light("distant", transform=prism.look_at((4.5, 6.5, -8.5), (0, 1.2, 0)), angle=2.0, color=(1, 1, 1), intensity=1.1)
        sc.add_light("rect", transform=prism.look_at((-6, 7, 6), (0, 1.3, 0)), width=6, height=6, color=(1, 1, 1), intensity=.5)
    # a soft disk behind the dragon, seen only through the glass, makes the amber glow
    glow = {"sky": ((.95, .97, 1.0), .34), "sun": ((1.0, .55, .25), .55), "fire": ((1.0, .50, .16), .85), "moon": ((1, 1, 1), .10)}.get(layer)
    if glow: sc.add_light("disk", transform=prism.look_at((.45, 1.95, -1.85), (0, 1.2, 1)), radius=1.15, color=glow[0], intensity=glow[1], camera_visible=False)
    if layer == "fire":  # warm pools on the dais and the gate
        for x, y, z, i in ((-2.6, 2.3, 2.6, 5), (2.9, 2.6, 2.2, 4)): sc.add_light("sphere", transform=prism.translate(x, y, z), radius=.45, color=(1.0, .46, .15), intensity=i, camera_visible=False)
    sc.commit(); return sc

FOCAL = 50.0; VA = 2 * FOCAL * math.tan(math.radians(VFOV) / 2); HA = VA * args.width / args.height
def cam(u):
    e = EYE + [u * D, 0, 0]
    return prism.CameraDesc(camera_to_world=prism.look_at(e, e + [0, 0, -1]), focal_length=FOCAL, vertical_aperture=VA,
                            horizontal_aperture=HA, horizontal_aperture_offset=-FOCAL * u, vertical_aperture_offset=VERT_SHIFT)
VERT_SHIFT = FOCAL * 0.048     # aim a little up without tilting, so verticals stay vertical

us = [0.0] if args.preview else list(np.linspace(-args.range, args.range, args.views))
def srgb(x): return np.where(x <= .0031308, x * 12.92, 1.055 * np.maximum(x, 1e-9) ** (1 / 2.4) - .055)
def session(sc, w=args.width, h=args.height, **kw): return r.create_session(sc, device=args.device, width=w, height=h, camera=cam(us[0]), **kw)

# ---------- air: mist, sun glow and bloom, per layer, in linear light ----------
FOG = {"sky": (.66, .76, .86), "sun": (.82, .31, .15), "fire": (.030, .012, .005), "moon": (.085, .085, .085)}
GLOW_SUN = {"sun": (1.0, .46, .18), "moon": (.16, .16, .16)}
BLOOM = {"sky": .04, "sun": .10, "fire": .14, "moon": .10}
def smoothstep(a, b, x): t = np.clip((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t)
def air(z, u):          # z at twice the size; returns mist amount, lake reflectance and sun glow at full size
    h, w = z.shape
    sx = ((np.arange(w) + .5) / w - .5) * HA / FOCAL - u; sy = (.5 - (np.arange(h) + .5) / h) * VA / FOCAL + VERT_SHIFT / FOCAL
    sx, sy = np.meshgrid(sx, sy); ex = EYE[0] + u * D
    lake_z = np.where(sy < -1e-4, EYE[1] / np.maximum(-sy, 1e-4), 1e9); lake = z > lake_z * 1.004
    Y = np.abs(EYE[1] + sy * np.minimum(z, 1e5)); X = ex + sx * np.minimum(z, 1e5)
    solid = z < 100
    haze = np.where(solid, 1 - np.exp(-np.maximum(z - 15, 0) / 62), 0)
    wisp = .55 + .9 * fbm(np.clip(X, -200, 200) * .22 + 50, Y * .9 + np.minimum(z, 200) * .07, 4, 60)
    low = 1 - np.exp(-np.maximum(np.minimum(z, 130) - 12, 0) / 17 * np.exp(-Y / 1.15) * wisp)
    f = 1 - (1 - haze) * (1 - low)
    cosv = np.abs(sy) / np.sqrt(1 + sx * sx + sy * sy); F = np.where(lake, .0744 + .9256 * (1 - cosv) ** 5, 1.0)
    sd = (SUN - [ex, EYE[1], EYE[2]]); ax = sd[0] / -sd[2]; ay = sd[1] / -sd[2]
    vy = np.where(lake, np.abs(sy), sy); rr = np.hypot(sx - ax, vy - ay)
    g = (.55 * np.exp(-(rr / .16) ** 1.3) + .22 * np.exp(-rr / .38)) * smoothstep(9, 60, z)
    down = lambda a: a.reshape(h // 2, 2, w // 2, 2).mean((1, 3))
    return down(f), down(F), down(g)
def bloom(c, k):
    h, w, _ = c.shape; P = 256; H, W = h + 2 * P, w + 2 * P; fy = np.fft.fftfreq(H)[:, None]; fx = np.fft.rfftfreq(W)[None]
    K = sum(a * np.exp(-2 * (np.pi * sg * w / 1600) ** 2 * (fy ** 2 + fx ** 2)) for a, sg in ((.5, 6), (.3, 22), (.2, 70)))
    out = np.empty_like(c)
    for j in range(3): out[..., j] = np.fft.irfft2(np.fft.rfft2(np.pad(np.minimum(c[..., j], 6), P, mode="edge")) * K, (H, W))[P:P + h, P:P + w]
    return c * (1 - k) + np.maximum(out, 0) * k

if __name__ == "__main__":
    W2, H2 = args.width * 2, args.height * 2; airs = []
    sc = build(None); s = session(sc, W2, H2, aovs=["color", "cameraDepth"], samples=1, seed=1)
    for i, u in enumerate(us):
        s.set_camera(cam(u)); z = np.abs(np.asarray(s.render().aovs["cameraDepth"], dtype=float)).reshape(H2, W2, -1)[..., 0]
        z = np.where(np.isfinite(z) & (z > 1e-6) & (z < 1e6), z, 1e9)
        airs.append([a.astype(np.float32) for a in air(z, u)])
        zn = z.reshape(args.height, 2, args.width, 2).min((1, 3)); sv = np.clip((1 - D / zn - S_MIN) / (1 - S_MIN), 0, 1)
        Image.fromarray(np.round(sv * 255).astype(np.uint8)).save(f"{args.out}/depth_{i:02d}.png", optimize=True)
    print("depth near", z.min(), flush=True); del s, sc
    json.dump({"views": len(us), "range": args.range, "width": args.width, "height": args.height, "sMin": S_MIN, "D": D, "eye": [float(v) for v in EYE],
               "fx": FOCAL / HA, "fy": FOCAL / VA, "shiftY": VERT_SHIFT / VA, "sun": [float(v) for v in SUN], "sunRadius": 9.6}, open(f"{args.out}/views.json", "w"), indent=1)
    lin = {}
    for layer in args.layers.split(","):
        t0 = time.time(); sc = build(layer); nee = {} if args.caustics else {"nee": prism.NeeSettings(mnee="off", caustic_pass="off")}
        s = session(sc, aovs=["color", "denoised"], samples=args.spp, seed=1, denoise=prism.DenoiseSettings(prefilter=not args.no_prefilter), max_depth=14, indirect_clamp=args.clamp, sample_clamp=args.clamp * 4, **nee)
        print(layer, "scene", f"{time.time() - t0:.1f}s", flush=True)
        for i, u in enumerate(us):
            t = time.time(); s.set_camera(cam(u))
            c = np.maximum(np.nan_to_num(np.asarray(s.render().aovs["denoised"]).astype(float)[..., :3]), 0); t1 = time.time() - t
            f, F, g = (a[..., None] for a in airs[i])
            c = c * (1 - f) + np.array(FOG[layer]) * (1 + (2.2 * g if layer in GLOW_SUN else 0)) * f * F + g * F * np.array(GLOW_SUN.get(layer, (0, 0, 0)))
            c = bloom(c, BLOOM[layer])
            if args.preview: lin[layer] = c
            im = Image.fromarray(np.round(srgb(c / (1 + c)) * 255).astype(np.uint8))
            (im.convert("L") if layer == "moon" else im).save(f"{args.out}/{layer}_{i:02d}.webp", quality=88, method=6)
            print(layer, i + 1, "/", len(us), f"mean {c.mean():.3f} max {c.max():.1f} {t1:.1f}s + {time.time() - t - t1:.1f}s", flush=True)
        del s, sc
    if args.preview:
        M = np.array([.62, .76, 1.0])
        for nm, w in (("dawn", (.35, .65, .25, .1)), ("day", (1, .22, 0, 0)), ("dusk", (.07, .95, .7, 0)), ("night", (.035, 0, 1.0, .9))):
            c = sum(lin[k] * a * (M if k == "moon" else 1) for k, a in zip(("sky", "sun", "fire", "moon"), w) if k in lin)
            c = c * (2.51 * c + .03) / (c * (2.43 * c + .59) + .14); Image.fromarray(np.round(srgb(np.clip(c, 0, 1)) * 255).astype(np.uint8)).save(f"{args.out}/mix_{nm}.png")
