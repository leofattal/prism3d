"""Render a row of off-axis views (colour + depth) with PrismRT for lookaround.html.

    python render/render_lookaround.py render/assets/DragonAttenuation.glb --device vulkan

Writes <out>/NN.jpg, <out>/NN_d.png and <out>/views.json. All cameras are parallel and share the
convergence plane through the subject, like render_stereo.py. The depth PNG stores
s = 1 - D / z (0 on the glass, 1 at infinity, negative in front) mapped from [S_MIN, 1] to 0..255:
a pixel moves by du * focal / aperture * s image widths when the eye moves by du * D.
"""
import argparse, copy, json, os, time

import numpy as np
import prismrt as prism
from PIL import Image

S_MIN = -1.5
ap = argparse.ArgumentParser()
ap.add_argument("model")
ap.add_argument("--width", type=int, default=1920)
ap.add_argument("--height", type=int, default=1080)
ap.add_argument("--spp", type=int, default=256)
ap.add_argument("--views", type=int, default=17)
ap.add_argument("--range", type=float, default=0.24, help="eye travel to each side, as a fraction of the distance D")
ap.add_argument("--dolly", type=float, default=0.6)
ap.add_argument("--style", default="light", choices=["light", "dark"])
ap.add_argument("--device", default="auto")
ap.add_argument("--out", default="views")
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)

r = prism.Renderer()
scene = r.create_scene()
prism.gltf.load(scene, args.model)
lo, hi = map(np.array, prism.scene_bounds(scene))
prism.add_backdrop(scene, args.style, aspect_ratio=args.width / args.height)
scene.commit()

base = copy.copy(scene._entries["backdrop.camera"].desc)
m = np.array(base.camera_to_world[0][1], dtype=float)
right = m[0, :3] / np.linalg.norm(m[0, :3])
fwd = -m[2, :3] / np.linalg.norm(m[2, :3])
target = (lo + hi) / 2
pos = target + (m[3, :3] - target) * args.dolly
D = float(np.dot(target - pos, fwd))

us = np.linspace(-args.range, args.range, args.views)
for i, u in enumerate(us):
    t = time.time()
    d = copy.copy(base)
    n = m.copy()
    n[3, :3] = pos + u * D * right
    d.camera_to_world = n
    d.horizontal_aperture_offset = base.horizontal_aperture_offset - base.focal_length * u
    s = r.create_session(scene, device=args.device, width=args.width, height=args.height, camera=d,
                         aovs=["color", "cameraDepth"], samples=args.spp, seed=1, denoise=True)
    aovs = s.render().aovs
    png = f"{args.out}/tmp.png"
    prism.io.write(png, prism.Image(np.asarray(aovs["color"]).copy()), r)
    Image.open(png).convert("RGB").save(f"{args.out}/{i:02d}.jpg", quality=92, subsampling=0)
    os.remove(png)
    z = np.abs(np.asarray(aovs["cameraDepth"], dtype=float)).reshape(args.height, args.width, -1)[..., 0]
    z = np.where(np.isfinite(z) & (z > 1e-6), z, 1e9)
    sv = np.clip((1 - D / z - S_MIN) / (1 - S_MIN), 0, 1)
    Image.fromarray(np.round(sv * 255).astype(np.uint8)).save(f"{args.out}/{i:02d}_d.png")
    print(f"view {i + 1}/{args.views} u={u:+.3f} z {z.min():.2f}..{np.median(z):.2f} (D {D:.2f}) {time.time() - t:.1f}s", flush=True)

json.dump({"views": args.views, "range": args.range, "width": args.width, "height": args.height,
           "focalOverAperture": base.focal_length / base.horizontal_aperture, "sMin": S_MIN},
          open(f"{args.out}/views.json", "w"), indent=1)
