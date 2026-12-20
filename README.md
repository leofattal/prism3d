# PrismRT in 3D

A glass dragon path traced by [PrismRT](https://github.com/joaovbs96/prism-rt) from two eye
positions, then shown in glasses-free 3D on a spatial display with
[`@displayxr/inline3d`](https://www.npmjs.com/package/@displayxr/inline3d).

![The stereo pair: left eye | right eye](dragon_2x1.jpg)

- **`moongate/`**: Moongate, the full experience (see below). It is the home page of the Vercel site.
- **`lookaround.html`**: the glass dragon from 17 eye positions, so you can look around it.
- **`index.html`**: the original stereo photo page. In the DisplayXR Browser it weaves `dragon_2x1.jpg` (left | right)
  into 3D. Any other browser shows `dragon_L.jpg` in 2D.
- **`render/render_stereo.py`**: renders the stereo pair with PrismRT's Python API.
- **`render/render.sh`**: runs that script in a Linux container and writes the two JPGs the page uses.

The rendered JPGs are committed, so you only need the render step to change the picture.

## Moongate

A glass dragon on a misty lake, framed by a stone moon gate. The scene is path traced by PrismRT from
17 eye positions. Each position has one picture per light (sky, sun, fire, moon) plus depth, so the
page can give each eye the picture for where it really is, and mix the lights into any time of day.
Petals, fireflies, ripples and the lanterns you release are drawn live and go behind the rendered
scene by its depth. Without a 3D display, the mouse looks around instead.

| Control | Effect |
|---|---|
| Move your head (or the mouse, in 2D) | look around |
| Click, or Enter | release a lantern |
| Left / Right, or the slider | time of day |
| Space | let time pass, or stop it |
| Up / Down | more or less depth |
| M, F | sound, full screen |

Live at https://prism3d-moongate.vercel.app. Or open `http://localhost:3000/moongate/` after `npm run serve`. Add `?t=2` to start at a time (0 dawn,
1 day, 2 dusk, 3 night) and `?depth=0.8` to change the depth.

To render the views again (needs a GPU; about 30 minutes on an RTX 3080 laptop):

```sh
python render/render_moongate.py --preview --out render/out/preview   # one view, all four moods
python render/render_moongate.py                                      # all views, into moongate/views
```

## View the page

Needs Node 18 or later.

```sh
npm install        # installs the pinned SDK, for its docs and types (the page loads it from the CDN)
npm run serve      # serves this folder, http://localhost:3000
```

Open the URL in the **DisplayXR Browser** on a spatial display to see it in 3D.

## Render the stereo pair

Needs Docker, or Rancher Desktop (containerd works too: the script falls back to `nerdctl`).

```sh
npm run render:quick   # 320x240 per eye, 16 spp: about 10 s, to check the setup
npm run render         # 1280x960 per eye, 128 spp: about 20 min on 2 CPU cores
```

The script:

1. Downloads `DragonAttenuation.glb` from the Khronos glTF Sample Assets into `render/assets/`.
2. Builds a small image with `prismrt==1.0.1` (Python 3.12).
3. Renders the left and right eyes on the CPU device and writes `dragon_2x1.jpg` and
   `dragon_L.jpg` here. The PNGs go to `render/out/`.

Pass extra options after `--`, for example `./render/render.sh -- --baseline 0.06 --style dark`:

| Option | Default in `render.sh` | Effect |
|---|---|---|
| `--baseline` | 0.045 | eye separation as a fraction of the camera-to-subject distance: more is stronger 3D |
| `--dolly` | 0.72 | camera distance scale: below 1 moves the camera in |
| `--style` | light | studio backdrop, `light` or `dark` |
| `--device` | cpu | `cpu`, `vulkan`, `metal` or `auto` |

### Why a container

PrismRT ships wheels for Apple-silicon macOS, x86_64 Linux and Windows, but not for Intel Macs.
The container uses the Linux wheel, so the same command works on any machine with Docker.
On Apple silicon (M3 or later has hardware ray tracing) you can skip the container:

```sh
python3.12 -m venv .venv && . .venv/bin/activate
pip install prismrt==1.0.1 numpy pillow
python render/render_stereo.py render/assets/DragonAttenuation.glb --device metal \
  --eye-width 1280 --height 960 --spp 128 --dolly 0.72 --baseline 0.045 \
  --out render/out/dragon_2x1 --jpg-dir .
```

(Download the model first, as in step 1 above.)

## How the stereo works

The script starts from the camera that PrismRT's studio backdrop frames the subject with. It moves
that camera half the baseline to each side, keeping both cameras parallel. It also shifts each
camera's film (`horizontal_aperture_offset`) by `focal × (baseline / 2) / distance`, which gives an
off-axis frustum. The plane through the dragon's centre then has zero disparity, so the dragon sits
on the glass, the back wall behind it and the front of the floor in front.

## Check the page

```sh
npm run check
```

This runs the DisplayXR checker in headless Chrome, which simulates the DisplayXR Browser with two
eye views and also loads the page in plain 2D. It needs a local Chrome. A passing check is not a
look on real hardware.

## Credits

- Renderer: [PrismRT](https://github.com/joaovbs96/prism-rt), Apache 2.0.
- Model: [Dragon Attenuation](https://github.com/KhronosGroup/glTF-Sample-Assets/tree/main/Models/DragonAttenuation),
  Khronos glTF Sample Assets. The original dragon is from the Stanford University Computer
  Graphics Laboratory (1996), with conversion and clean-up by Morgan McGuire's Computer Graphics
  Archive (2017), under the [Stanford Graphics licence](https://github.com/KhronosGroup/glTF-Sample-Assets/blob/main/LICENSES/LicenseRef-Stanford-Graphics.txt).
  The cloth backdrop is by Adobe (CC0). The model is not in this repository: the render script
  downloads it.
