// Moongate: a path traced light field, relit and brought to life in the browser.
// The pictures come from render/render_moongate.py: 17 eye positions, four lights each, plus depth.
import { createSound } from './sound.js';
import { SCENE_VS, SCENE_FS, BITS_VS, BITS_FS, LAMP_VS, LAMP_FS } from './shaders.js';

const $ = (id) => document.getElementById(id);
const canvas = $('scene'), cover = $('cover'), bar = $('bar');
const query = new URLSearchParams(location.search);
const base = new URL('views/', import.meta.url);
const gl = canvas.getContext('webgl2', { alpha: false, antialias: false, depth: false, preserveDrawingBuffer: true, powerPreference: 'high-performance' });
const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;

// How far the rendered eye moves per unit of real movement: more is deeper. Up / Down change it.
let strength = Number(query.get('depth')) || 0.65;

function program(vs, fs) {
  const p = gl.createProgram();
  for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
    const sh = gl.createShader(type); gl.shaderSource(sh, src); gl.compileShader(sh); gl.attachShader(p, sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(sh));
  }
  gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
  const u = {}, n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS);
  for (let i = 0; i < n; i++) { const name = gl.getActiveUniform(p, i).name.replace('[0]', ''); u[name] = gl.getUniformLocation(p, name); }
  return { p, u };
}

// ---------- pictures ----------
const LAYERS = [['skyT', 'sky', 'webp', 'RGBA'], ['sunT', 'sun', 'webp', 'RGBA'], ['fireT', 'fire', 'webp', 'RGBA'], ['moonT', 'moon', 'webp', 'RED'], ['depthT', 'depth', 'png', 'RED']];
let info, scene, bits, lamp;
let lo = 0, hi = -1, softLo = 0, softHi = 0;      // the run of loaded views around the middle, and its eased copy
async function loadViews() {
  const res = await fetch(new URL('views.json', base));
  if (!res.ok) throw new Error(`views.json: ${res.status}`);
  const meta = await res.json();
  scene = program(SCENE_VS, SCENE_FS); bits = program(BITS_VS, BITS_FS); lamp = program(LAMP_VS, LAMP_FS);
  info = meta;
  const small = matchMedia('(pointer: coarse)').matches ? 0.75 : 1;      // tablets and phones: less memory
  const w = info.width * small, h = info.height * small;
  LAYERS.forEach(([, , , fmt], unit) => {
    gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(gl.TEXTURE_2D_ARRAY, gl.createTexture());
    gl.texStorage3D(gl.TEXTURE_2D_ARRAY, 1, fmt === 'RED' ? gl.R8 : gl.RGBA8, w, h, info.views);
    for (const k of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D_ARRAY, k, gl.CLAMP_TO_EDGE);
    for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D_ARRAY, k, gl.LINEAR);
  });
  gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
  const mid = (info.views - 1) >> 1, order = [...Array(info.views).keys()].sort((a, b) => Math.abs(a - mid) - Math.abs(b - mid));
  const ready = new Set(), enough = Math.min(7, info.views);
  let files = 0, next = 0, started = false, begin, gate = Promise.resolve();
  const first = new Promise((r) => { begin = r; });
  const one = async (i, unit) => {
    const [, name, ext, fmt] = LAYERS[unit], file = `${name}_${String(i).padStart(2, '0')}.${ext}`;
    let blob;
    for (let tries = 0; ; tries++) {
      try { const r = await fetch(new URL(file, base)); if (!r.ok) throw new Error(`${file}: ${r.status}`); blob = await r.blob(); break; }
      catch (err) { if (tries > 2) throw err; await new Promise((r) => setTimeout(r, 600 * (tries + 1))); }
    }
    const bmp = await createImageBitmap(blob, { colorSpaceConversion: 'none', premultiplyAlpha: 'none', ...(small < 1 && { resizeWidth: w, resizeHeight: h }) });
    if (started) { gate = gate.then(() => new Promise((r) => { requestAnimationFrame(r); setTimeout(r, 60); })); await gate; }   // one upload a frame
    gl.activeTexture(gl.TEXTURE0 + unit);
    gl.texSubImage3D(gl.TEXTURE_2D_ARRAY, 0, 0, 0, i, w, h, 1, gl[fmt], gl.UNSIGNED_BYTE, bmp); bmp.close();
    cover.style.setProperty('--p', `${Math.min(100, 100 * ++files / (enough * LAYERS.length))}%`);
  };
  const worker = async () => {
    while (next < order.length) {
      const i = order[next++];
      await Promise.all(LAYERS.map((_, unit) => one(i, unit))); ready.add(i);
      if (!ready.has(mid)) continue;
      let a = mid, b = mid; while (ready.has(a - 1)) a--; while (ready.has(b + 1)) b++;
      lo = a; hi = b;
      if (!started) { softLo = a; softHi = b; if (b - a + 1 >= enough) { started = true; begin(); } }
    }
  };
  const all = Promise.all([worker(), worker(), worker()]);
  all.catch((err) => console.warn('some views did not load', err));
  await Promise.race([first, all]);
}

// ---------- time of day ----------
//              sky   sun  fire moon stars flies
const MOODS = [[.36, .62, .24, .06, 0, .1], [1, .20, 0, 0, 0, 0], [.07, .95, .72, 0, 0, .55], [.030, 0, 1, .9, 1, 1]];
let hour = query.has('t') ? Math.abs(Number(query.get('t')) || 0) % 4 : 1.75, passing = !query.has('t') && !calm, glide = null;
const mood = new Array(6).fill(0);
function setMood(time) {
  const i = Math.floor(hour) % 4, k = hour - Math.floor(hour), x = Math.min(Math.max((k - .18) / .64, 0), 1), m = x * x * (3 - 2 * x);
  for (let j = 0; j < 6; j++) mood[j] = MOODS[i][j] * (1 - m) + MOODS[(i + 1) % 4][j] * m;
  if (!calm) mood[2] *= 1 + .035 * (Math.sin(time * 2.3) + Math.sin(time * 5.1 + 1) * .6);        // the flames breathe
}

// ---------- things that move ----------
const rnd = (a, b) => a + Math.random() * (b - a);
function newPetal(p, anywhere) {
  return Object.assign(p, { x: rnd(-3, 9), y: anywhere ? rnd(0, 6) : rnd(5.2, 7), z: rnd(-7.5, 2.2), r: rnd(.05, .085), a: rnd(0, 6.3), b: rnd(0, 6.3), wa: rnd(.8, 2.2), wb: rnd(.5, 1.6), v: rnd(.28, .5), ph: rnd(0, 6.3), rest: 0, fade: 0 });
}
const petals = Array.from({ length: calm ? 0 : 110 }, () => newPetal({}, true));
const flies = Array.from({ length: 46 }, () => ({ x: rnd(-5.5, 5.5), y: rnd(.25, 2.6), z: rnd(-6, 2), a: rnd(0, 6.3), b: rnd(0, 6.3), s: rnd(.5, 1.2) }));
const lamps = [], MAX_LAMPS = 14, rings = Array.from({ length: 8 }, () => ({ x: 0, z: 0, age: 99, w: 0 }));
const bitData = new Float32Array(11 * 200), lampData = new Float32Array(8 * MAX_LAMPS), ringData = new Float32Array(32);
let nextLamp = 5, nextRing = 0;
function ripple(x, z, w) { Object.assign(rings[nextRing++ % 8], { x, z, age: 0, w }); }
function release(x, z) {
  if (lamps.length >= MAX_LAMPS) lamps.splice(lamps.reduce((m, l, i) => (l.age > lamps[m].age ? i : m), 0), 1);
  lamps.push({ x, y: .05, z, s: rnd(.4, .52), v: rnd(.34, .46), age: 0, ph: rnd(0, 6.3), drift: rnd(-.05, .05) });
  ripple(x, z, .008);
}
function step(dt, time) {
  const wind = .32 + .22 * Math.sin(time * .21) + .12 * Math.sin(time * .57 + 2);
  for (const p of petals) {
    if (p.rest > 0) { p.rest -= dt; p.x -= wind * .12 * dt; p.fade = Math.min(p.fade, Math.max(p.rest, 0)); if (p.rest <= 0) newPetal(p); continue; }
    p.a += p.wa * dt; p.b += p.wb * dt; p.fade = Math.min(1, p.fade + dt * 1.5);
    p.x -= (wind + .28 * Math.sin(time * 1.1 + p.ph)) * dt; p.y -= p.v * (1 + .45 * Math.sin(p.a)) * dt; p.z += .1 * Math.cos(time * .7 + p.ph) * dt;
    if (p.x < -8) newPetal(p);
    else if (p.y < .02) {
      if (Math.hypot(p.x, p.z + .1) < 2.6) newPetal(p);                    // inside the dais
      else { p.y = .02; p.rest = rnd(3, 7); if (Math.random() < .5) ripple(p.x, p.z, .0028); }
    }
  }
  for (const r of rings) r.age += dt;
  for (let i = lamps.length - 1; i >= 0; i--) {
    const l = lamps[i], k = Math.min((l.age += dt) / 4, 1);
    l.y += l.v * k * dt; l.z -= .22 * k * dt; l.x += (l.drift + .1 * Math.sin(time * .4 + l.ph)) * dt;
    if (l.y > 3.4 + (8.4 - l.z) * .5) lamps.splice(i, 1);                  // above the picture
  }
  if (mood[2] > .4 && !calm) nextLamp -= dt;
  if (nextLamp < 0) { nextLamp = rnd(7, 13); const side = Math.random() < .5 ? -1 : 1, z = rnd(-11, -3); release(side * rnd(2.9, 4.6) * (1 - z * .03), z); }
}

const BIT = 44;      // bytes per petal or glow
let bitBuf, lampBuf, bitVao, lampVao, noVao, nPetals = 0, nGlows = 0, nLamps = 0;
const aim = (from) => [[3, 0], [4, 12], [4, 28]].forEach(([n, at], i) => gl.vertexAttribPointer(i, n, gl.FLOAT, false, BIT, from + at));
function makeBuffers() {
  noVao = gl.createVertexArray(); bitVao = gl.createVertexArray(); lampVao = gl.createVertexArray(); bitBuf = gl.createBuffer(); lampBuf = gl.createBuffer();
  gl.bindVertexArray(bitVao); gl.bindBuffer(gl.ARRAY_BUFFER, bitBuf); gl.bufferData(gl.ARRAY_BUFFER, bitData.byteLength, gl.DYNAMIC_DRAW);
  for (let i = 0; i < 3; i++) { gl.enableVertexAttribArray(i); gl.vertexAttribDivisor(i, 1); } aim(0);
  gl.bindVertexArray(lampVao); gl.bindBuffer(gl.ARRAY_BUFFER, lampBuf); gl.bufferData(gl.ARRAY_BUFFER, lampData.byteLength, gl.DYNAMIC_DRAW);
  for (let i = 0; i < 2; i++) { gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, 4, gl.FLOAT, false, 32, i * 16); gl.vertexAttribDivisor(i, 1); }
  gl.bindVertexArray(null);
}
function pack(time) {
  let o = 0;
  const put = (...v) => { bitData.set(v, o); o += 11; };
  petals.sort((a, b) => a.z - b.z);
  for (const p of petals) {
    const ca = Math.cos(p.a), sa = Math.sin(p.a), cb = Math.cos(p.b), sb = Math.sin(p.b), r = p.r;
    if (p.rest > 0) put(p.x, .02, p.z, r * .8, 0, r * .3, p.fade, -r * .3, 0, r, 0);      // afloat on the lake
    else put(p.x, p.y, p.z, r * .8 * cb, r * .8 * sb * sa, r * .8 * sb * ca, p.fade, -r * sb, r * cb * sa, r * cb * ca, 0);
  }
  nPetals = petals.length; nGlows = 0;
  const glow = (x, y, z, r, a) => { put(x, y, z, r, 0, 0, a, 0, r, 0, 0); nGlows++; };
  if (mood[5] > .02) for (const b of flies) {
    const k = Math.max(0, Math.sin(time * b.s * .9 + b.a * 3)) ** 2 * mood[5];
    glow(b.x + .5 * Math.sin(time * .31 * b.s + b.a) + .2 * Math.sin(time * .9 + b.b), b.y + .25 * Math.sin(time * .43 * b.s + b.b), b.z + .5 * Math.cos(time * .27 * b.s + b.b), .11, k);
  }
  lamps.sort((a, b) => a.z - b.z);
  lamps.forEach((l, i) => {
    const s = l.s * Math.min(1, .25 + l.age / 2), fade = Math.min(1, l.age * 1.5);
    lampData.set([l.x, l.y, l.z, s, .05 * Math.sin(time * .8 + l.ph), l.ph + time * .12, 1 + .06 * Math.sin(time * 7 + l.ph), fade], i * 8);
    glow(l.x, l.y + s * .3, l.z, s * 2.3, .17 * fade * Math.max(mood[2], .1));
  });
  nLamps = lamps.length;
  gl.bindBuffer(gl.ARRAY_BUFFER, bitBuf); gl.bufferSubData(gl.ARRAY_BUFFER, 0, bitData, 0, o);
  if (nLamps) { gl.bindBuffer(gl.ARRAY_BUFFER, lampBuf); gl.bufferSubData(gl.ARRAY_BUFFER, 0, lampData, 0, nLamps * 8); }
  rings.forEach((r, i) => ringData.set([r.x, r.z, r.age, r.age < 7 ? r.w : 0], i * 4));
}

// ---------- one eye ----------
const crop = [1, 1]; let now = 0, res = 1;      // res: picture sharpness, lowered when frames come late
function size(eyes) {
  const w0 = canvas.clientWidth, h0 = canvas.clientHeight, k = Math.min(devicePixelRatio, 1920 / w0) * res;
  const w = Math.max(2, Math.round(w0 * k)), h = Math.max(2, Math.round(h0 * k)), a = w / h * 9 / 16;
  crop[0] = Math.min(1, a); crop[1] = Math.min(1, 1 / a);      // fill the window, cutting the longer side
  if (canvas.width !== w * eyes || canvas.height !== h) { canvas.width = w * eyes; canvas.height = h; }
}
function use({ p, u }, ev) {
  gl.useProgram(p);
  LAYERS.forEach(([name], unit) => { if (u[name]) gl.uniform1i(u[name], unit); });
  const n = info.views - 1, pos = Math.min(Math.max((ev.u / info.range + 1) / 2 * n, softLo), softHi - .001);
  gl.uniform1f(u.pos, pos); gl.uniform1f(u.stepU, 2 * info.range / n); gl.uniform1f(u.sMin, info.sMin); gl.uniform1f(u.D, info.D);
  gl.uniform2f(u.f, info.fx, info.fy); gl.uniform2f(u.e, (pos / n * 2 - 1) * info.range, ev.v); gl.uniform1f(u.shiftY, info.shiftY); gl.uniform3fv(u.eye, info.eye);
  gl.uniform2fv(u.crop, crop); gl.uniform4f(u.mixW, mood[0], mood[1], mood[2], mood[3]);
  if (u.t) gl.uniform1f(u.t, now);
  if (u.views) gl.uniform1f(u.views, info.views);
}
function drawEye(ev) {
  gl.viewport(ev.x, ev.y, ev.width, ev.height); gl.disable(gl.BLEND);
  use(scene, ev); gl.uniform4fv(scene.u.rings, ringData); gl.uniform1f(scene.u.stars, mood[4]);
  gl.bindVertexArray(noVao); gl.drawArrays(gl.TRIANGLES, 0, 3);
  gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
  if (nLamps) {
    use(lamp, ev); gl.bindVertexArray(lampVao);
    for (const flip of [-1, 1]) for (const inside of [1, 0]) { gl.uniform1f(lamp.u.flip, flip); gl.uniform1f(lamp.u.inside, inside); gl.drawArraysInstanced(gl.TRIANGLES, 0, 6 * 28 * 6, nLamps); }
  }
  use(bits, ev); gl.bindVertexArray(bitVao); gl.bindBuffer(gl.ARRAY_BUFFER, bitBuf); gl.uniform1f(bits.u.flip, 1);
  if (nPetals) { aim(0); gl.uniform1f(bits.u.kind, 0); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, nPetals); }
  if (nGlows) { aim(nPetals * BIT); gl.uniform1f(bits.u.kind, 1); gl.uniform3f(bits.u.glowCol, 1.5, .85, .28); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, nGlows); }
  gl.bindVertexArray(null);
}

// ---------- frame ----------
let lastMs = 0, lastUi = -1, sound = null;
function tick() {
  const ms = performance.now(), dt = Math.min((ms - (lastMs || ms)) / 1000, .1); lastMs = ms; now += dt;
  if (glide !== null) { const d = glide - hour; hour += d * Math.min(1, dt * 2.2); if (Math.abs(d) < .004) { hour = glide; glide = null; } }
  else { if (passing) hour += dt / 26; hour %= 4; }
  softLo += (lo - softLo) * Math.min(1, dt * 1.5); softHi += (hi - softHi) * Math.min(1, dt * 1.5);      // widen gently as views arrive
  setMood(now); step(dt, now); pack(now); sound?.set(mood);
  if (!bar.hidden && Math.abs(hour - lastUi) > .004) { lastUi = hour; $('hour').value = hour; }
}

const look = { x: 0, y: 0, sx: 0, sy: 0 };
let mono = false, shown = null;      // shown: the views in the buffer now, to redraw after a resize
// While the canvas has a 3D layer the browser always takes it as a left | right pair, even with no 3D
// running, so the flat picture must then fill both halves. One wide picture would show only its left half.
function drawFlat(eyes) {
  size(eyes); tick();
  look.sx += (look.x - look.sx) * .06; look.sy += (look.y - look.sy) * .06;
  const sway = calm || eyes > 1 ? 0 : .12 * Math.sin(now * .25);
  const u = Math.max(-1, Math.min(1, look.sx + sway)) * info.range * .92, w = canvas.width / eyes;
  shown = Array.from({ length: eyes }, (_, i) => ({ u, v: look.sy * .03, x: i * w, y: 0, width: w, height: canvas.height }));
  shown.forEach(drawEye);
}
function start2D() {
  if (mono) return; mono = true;
  const loop = () => { drawFlat(1); requestAnimationFrame(loop); }; loop();
}
let last = null, flat = 0, level = null;
function onFrame(views, layer) {
  if (mono) return;
  // One view instead of two: no 3D right now. A short gap repeats the last pair.
  flat = views.length >= 2 ? 0 : flat + 1;
  if (flat && (!last || flat > 30)) return drawFlat(2);
  size(2); tick();
  const vps = views.length >= 2 ? [layer.getViewport(views[0]), layer.getViewport(views[1])] : [];
  if (vps[0] && vps[1]) {
    // Eye directions from the middle of the picture, in display space (the glass is z = 0).
    const m = [0, 1].map((i) => views[i].transform.matrix), a = m.map((q) => strength * q[12] / q[14]);
    const up = strength * (m[0][13] / m[0][14] + m[1][13] / m[1][14]) / 2;
    level = level === null ? up : level + (up - level) * .004;               // your usual height counts as level
    const v = .045 * Math.tanh((up - level) / .045);
    // At the edge of the rendered range the pair stops together, so the depth stays the same.
    const n = info.views - 1, from = (softLo / n * 2 - 1) * info.range, to = (softHi / n * 2 - 1) * info.range;
    const mid = (a[0] + a[1]) / 2, half = Math.min((a[1] - a[0]) / 2, (to - from) / 2);
    // Slow down towards the edge instead of stopping dead.
    const c = (from + to) / 2, lim = (to - from) / 2 - half, d = mid - c, knee = lim * .55, over = Math.abs(d) - knee;
    const at = over <= 0 ? mid : c + Math.sign(d) * (knee + (lim - knee) * Math.tanh(over / Math.max(lim - knee, 1e-6)));
    last = vps.map((p, i) => ({ u: at + (i ? half : -half), v, x: p.x, y: p.y, width: p.width, height: p.height }));
  }
  shown = last;
  if (last) for (const ev of last) drawEye(ev);
}
function onResize() {            // refill the new buffer at once, so no empty frame shows
  if (mono || !shown) return;
  size(2); const w = canvas.width / 2;
  shown.forEach((ev, i) => drawEye(Object.assign(ev, { x: i * w, y: 0, width: w, height: canvas.height })));
}

// ---------- controls ----------
let hide = 0;
function wake() {
  if (cover.isConnected) return;
  bar.hidden = false; clearTimeout(hide);
  hide = setTimeout(() => { if (bar.matches(':hover') || bar.querySelector(':focus-visible')) wake(); else bar.hidden = true; }, 3500);
}
function setPassing(on) { passing = on; glide = null; $('play').setAttribute('aria-pressed', on); }
function goTo(v) { setPassing(false); hour %= 4; if (v - hour > 2) hour += 4; else if (hour - v > 2) v += 4; glide = v; }
async function toggleSound() {
  sound ??= createSound(); const on = $('sound').getAttribute('aria-pressed') !== 'true';
  $('sound').setAttribute('aria-pressed', on); await sound.play(on);
}
const full = () => (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen?.())?.catch?.(() => {});
$('play').onclick = () => setPassing(!passing);
$('hour').oninput = (ev) => { setPassing(false); hour = Number(ev.target.value) % 4; };
$('names').onclick = (ev) => { const v = ev.target.dataset.t; if (v) goTo(Number(v) % 4); };
$('sound').onclick = toggleSound;
$('full').onclick = full;
addEventListener('pointermove', (ev) => { look.x = ev.clientX / innerWidth * 2 - 1; look.y = 1 - ev.clientY / innerHeight * 2; wake(); });
canvas.addEventListener('pointerdown', (ev) => {
  wake(); if (!info || cover.isConnected) return;
  const b = canvas.getBoundingClientRect(), u = .5 + ((ev.clientX - b.left) / b.width - .5) * crop[0], w = .5 + ((ev.clientY - b.top) / b.height - .5) * crop[1];
  const rx = (u - .5) / info.fx, ry = (.5 - w + info.shiftY) / info.fy;
  let z = ry < -.02 ? Math.min(Math.max(info.eye[1] / -ry, 6.2), 24) : 13;
  if (Math.hypot(rx * z, info.eye[2] - z + .1) < 3) z = 11.8;                // behind the gate, not through the stone
  release(rx * z, info.eye[2] - z); sound?.bell();
});
addEventListener('keydown', (ev) => {
  if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
  const free = !ev.target.closest?.('#bar'), k = ev.key; wake();
  if (k === 'ArrowUp' && free) strength = Math.min(1.2, strength + .05);
  else if (k === 'ArrowDown' && free) strength = Math.max(.1, strength - .05);
  else if ((k === 'ArrowLeft' || k === 'ArrowRight') && free) { setPassing(false); hour = (hour + (k === 'ArrowRight' ? .06 : 3.94)) % 4; }
  else if (k === ' ' && free) { ev.preventDefault(); setPassing(!passing); }
  else if (k === 'Enter' && free) { release(rnd(3, 4.6) * (Math.random() < .5 ? -1 : 1), -4.5); sound?.bell(); }
  else if (k === 'm' || k === 'M') toggleSound();
  else if (k === 'f' || k === 'F') full();
});

// ---------- start ----------
async function start() {
  if (!gl) throw new Error('WebGL 2 is not available');
  makeBuffers();
  await loadViews();
  window.__moongate = { release, set res(v) { res = v; }, get state() { return { res, mono, hour, strength, softLo, softHi, lamps: lamps.length, eyes: last, mood: [...mood], error: gl.getError() }; } };
  $('play').setAttribute('aria-pressed', passing);
  let wall = null;
  if (!query.has('flat')) try {
    const { createInline3D } = await import('https://cdn.jsdelivr.net/npm/@displayxr/inline3d@1.56.1/js/inline3d.js');
    wall = await createInline3D();
  } catch (err) { console.warn('no 3D display, showing 2D', err); }
  if (wall?.supported) {
    size(2); await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    addEventListener('pagehide', () => wall.close(), { once: true });
    const handle = wall.addScene(canvas, onFrame, { onLayerLost: start2D, rectCover: 'auto', onResize });
    window.__moongate.handle = handle;
    await Promise.race([handle.firstWoven, new Promise((r) => setTimeout(r, 6000))]);
  } else start2D();
  cover.remove(); wake();
}
start().catch((err) => {
  console.error('Moongate could not start', err);
  if (info && hi >= 0) { start2D(); cover.remove(); wake(); } else $('status').textContent = gl ? 'The pictures could not be loaded. Reload the page to try again.' : 'This browser has no WebGL 2, which Moongate needs.';
});
