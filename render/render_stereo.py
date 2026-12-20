"""Render a glTF model as an off-axis stereo pair with PrismRT and pack it side by side.

    python render_stereo.py model.glb --eye-width 1280 --height 960 --spp 128 --dolly 0.72 --baseline 0.045

Writes <out>_L.png, <out>_R.png and <out>.png (left | right). With --jpg-dir, also writes
dragon_2x1.jpg (the side-by-side pair the page weaves) and dragon_L.jpg (its 2D fallback).
"""
import argparse, copy, os, time

import numpy as np
import prismrt as prism

ap = argparse.ArgumentParser()
ap.add_argument("model", help="a .gltf or .glb file")
ap.add_argument("--eye-width", type=int, default=480, help="width of each eye's image in px")
ap.add_argument("--height", type=int, default=360)
ap.add_argument("--spp", type=int, default=32, help="samples per pixel")
ap.add_argument("--baseline", type=float, default=1 / 30,
                help="eye separation as a fraction of the camera-to-subject distance (more = stronger 3D)")
ap.add_argument("--dolly", type=float, default=1.0,
                help="scale the camera-to-subject distance (< 1 moves the camera in)")
ap.add_argument("--style", default="light", choices=["light", "dark"], help="studio backdrop style")
ap.add_argument("--device", default="cpu", help="cpu, vulkan, metal or auto")
ap.add_argument("--out", default="out/pair_2x1", help="output path prefix for the PNGs")
ap.add_argument("--jpg-dir", help="also write dragon_2x1.jpg and dragon_L.jpg into this folder")
ap.add_argument("--mono", action="store_true", help="render only the centre view (a quick test)")
args = ap.parse_args()

os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)

r = prism.Renderer()
scene = r.create_scene()
prism.gltf.load(scene, args.model)
bounds = prism.scene_bounds(scene)
print("bounds", bounds)
prism.add_backdrop(scene, args.style, aspect_ratio=args.eye_width / args.height)
scene.commit()

# The backdrop adds a camera that frames the subject; start from it.
desc = scene._entries["backdrop.camera"].desc
m = np.array(desc.camera_to_world[0][1], dtype=float)  # [(time, 4x4)], row-vector convention
right, pos, fwd = m[0, :3], m[3, :3], -m[2, :3]
right = right / np.linalg.norm(right)
fwd = fwd / np.linalg.norm(fwd)


def place(p):
    n = m.copy()
    n[3, :3] = p
    return n


lo, hi = np.array(bounds[0]), np.array(bounds[1])
target = (lo + hi) / 2
pos = target + (pos - target) * args.dolly
desc = copy.copy(desc)
desc.camera_to_world = place(pos)

D = float(np.dot(target - pos, fwd))  # convergence distance along the view axis
b = args.baseline * D
print(f"convergence {D:.3f}  baseline {b:.4f}")


def eye(sign):
    """sign -1: left eye, +1: right eye. Parallel cameras with a shifted film (off-axis frustum),
    so the convergence plane through the subject has zero disparity: it sits on the glass."""
    d = copy.copy(desc)
    d.camera_to_world = place(pos + sign * (b / 2) * right)
    d.horizontal_aperture_offset = desc.horizontal_aperture_offset - sign * desc.focal_length * (b / 2) / D
    return d


views = [("mono", desc)] if args.mono else [("L", eye(-1)), ("R", eye(+1))]
imgs = []
for name, d in views:
    t = time.time()
    s = r.create_session(scene, device=args.device, width=args.eye_width, height=args.height, camera=d,
                         samples=args.spp, seed=1, denoise=True)
    img = np.asarray(s.render().aovs["color"]).copy()
    imgs.append(img)
    prism.io.write(f"{args.out}_{name}.png", prism.Image(img), r)
    print(f"{name}: {time.time() - t:.1f}s")

if not args.mono:
    prism.io.write(f"{args.out}.png", prism.Image(np.concatenate(imgs, axis=1)), r)
    print("wrote", f"{args.out}.png")
    if args.jpg_dir:
        from PIL import Image
        os.makedirs(args.jpg_dir, exist_ok=True)
        Image.open(f"{args.out}.png").convert("RGB").save(os.path.join(args.jpg_dir, "dragon_2x1.jpg"), quality=90)
        Image.open(f"{args.out}_L.png").convert("RGB").save(os.path.join(args.jpg_dir, "dragon_L.jpg"), quality=90)
        print("wrote", os.path.join(args.jpg_dir, "dragon_2x1.jpg"), "and dragon_L.jpg")
