// GLSL for Moongate. Every pass shares COMMON: the camera model of the rendered light field and the
// depth lookups, so live objects land in the pictures at the right place and go behind things.
const COMMON = `#version 300 es
precision highp float; precision highp int; precision highp sampler2DArray;
uniform sampler2DArray depthT;
uniform float pos, stepU, sMin, D, t, views;
uniform vec2 f, e, crop;         // focal in picture sizes; eye offset (x, y) as a fraction of D
uniform float shiftY; uniform vec3 eye;
uniform vec4 mixW;               // sky, sun, fire, moon
const vec3 MOON = vec3(.62, .76, 1.);
float S(vec2 p, float v) { return mix(sMin, 1., texture(depthT, vec3(p, v)).r); }
vec2 warp(vec2 uv, float v) {    // where this view saw the point that the eye sees at uv: the nearest surface wins
  vec2 k = vec2(-(pos - v) * stepU, e.y) * f;
  float a = -.55, b = 1.;        // search from near to far, then close in on the crossing
  for (int i = 1; i <= 10; i++) { float s = -.55 + .155 * float(i); if (S(uv + k * s, v) <= s) { b = s; break; } a = s; }
  for (int i = 0; i < 4; i++) { float m = (a + b) * .5; if (S(uv + k * m, v) <= m) b = m; else a = m; }
  // A jump in depth at the crossing: the eye looks behind an edge, where no picture was taken.
  // Take the background just before the edge instead of smearing the edge itself.
  vec2 q = uv + k * b; float px = length(k * vec2(1600., 900.)); vec2 d = k / max(px, 1e-4) * min(px, 1.);   // one pixel along the search
  return b - min(S(q + d, v), S(q + d * 2., v)) > .03 ? q - d * 2.5 : q;
}
float sceneS(vec2 uv) { float v = floor(pos + .5); return S(warp(uv, v), v); }
vec2 ray(vec2 uv) { return vec2((uv.x - .5) / f.x - e.x, (.5 - uv.y + shiftY) / f.y - e.y); }
float lakeZ(vec2 r) { return r.y < -1e-4 ? (eye.y + e.y * D) / -r.y : 1e6; }
float waterAt(vec2 uv, float s) { return smoothstep(1.015, 1.07, D / max(1. - s, 1e-3) / lakeZ(ray(uv))); }
vec3 fogCol() { return vec3(.66,.76,.86) * mixW.x + vec3(.82,.31,.15) * mixW.y + vec3(.03,.012,.005) * mixW.z + .085 * MOON * mixW.w; }
float haze(float z) { return 1. - exp(-max(z - 15., 0.) / 62.); }
vec3 tone(vec3 c) { c = c * (2.51 * c + .03) / (c * (2.43 * c + .59) + .14); c = clamp(c, 0., 1.);
  return mix(c * 12.92, 1.055 * pow(max(c, 1e-5), vec3(1. / 2.4)) - .055, step(.0031308, c)); }
float hash(vec2 p) { vec3 q = fract(vec3(p.xyx) * .1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
`;

export const SCENE_VS = `#version 300 es
precision highp float;
uniform vec2 crop; out vec2 uv;
void main() { vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2); uv = .5 + (vec2(p.x, 1. - p.y) - .5) * crop; gl_Position = vec4(p * 2. - 1., 0., 1.); }`;

export const SCENE_FS = COMMON + `
uniform sampler2DArray skyT, sunT, fireT, moonT;
uniform vec4 rings[8];           // x, z, age, strength
uniform float stars;
in vec2 uv; out vec4 o;
vec3 lin(vec3 c) { c = mix(c / 12.92, pow((c + .055) / 1.055, vec3(2.4)), step(.04045, c)); return c / max(1. - c, .02); }
vec4 view(vec2 q, float v) {
  float near = 1. - abs(pos - v); if (near <= 0.) return vec4(0.);
  vec2 p = warp(q, v), k = vec2(-(pos - v) * stepU, e.y) * f;
  float miss = length((p - k * S(p, v) - q) * vec2(1600., 900.));      // large where this view cannot see the point
  float w = near * exp(-miss) + 1e-4 * near;
  vec3 c = vec3(p, v);
  vec3 sky = lin(texture(skyT, c).rgb), tint = sky / max(dot(sky, vec3(.3, .5, .2)), 1e-3);   // moonlight is one channel: borrow colour
  vec3 col = sky * mixW.x + lin(texture(sunT, c).rgb) * mixW.y + lin(texture(fireT, c).rgb) * mixW.z
           + lin(texture(moonT, c).rrr) * MOON * mix(vec3(1.), min(tint, 2.), .6) * mixW.w;
  return vec4(col * w, w);
}
vec2 wave(vec2 p, vec2 d, float k, float w) { return d * cos(dot(p, d) * k + t * w); }
void main() {
  float s = sceneS(uv); vec2 r = ray(uv), q = uv; float lz = lakeZ(r), water = waterAt(uv, s), glint = 0.;
  if (water > .001 && lz < 90.) {          // the lake: bend the mirror image with moving waves
    vec2 p0 = vec2(eye.x + e.x * D + r.x * lz, eye.z - lz), g = vec2(0.);
    vec2 p = p0 + .35 * vec2(sin(p0.y * .7 + t * .3), cos(p0.x * .6 - t * .23));
    g += wave(p, vec2(.28, .96), 5.1, 1.5) * .8 + wave(p, vec2(-.5, .866), 7.9, -2.) * .55 + wave(p, vec2(.8, .6), 12.7, 2.7) * .35 + wave(p, vec2(-.2, .98), 21., 3.6) * .2;
    g *= .0021 * (.55 + .45 * sin(p.x * .31 + t * .12) * cos(p.y * .23));
    for (int i = 0; i < 8; i++) if (rings[i].w > 0.) {
      vec2 d = p0 - rings[i].xy; float l = length(d) + 1e-3, a = rings[i].z, x = l - a * .85;
      g += d / l * cos(x * 15.) * exp(-x * x * 5.) * exp(-a * .6) * rings[i].w / (1. + l * .7);
    }
    g *= water * exp(-lz / 30.);
    vec2 c = uv + vec2(g.x * f.x * .5, g.y * f.y) * 2.;
    float ok = step(.5, waterAt(c, sceneS(c))); q = mix(uv, c, ok); glint = g.y * ok;
  }
  float a = clamp(floor(pos), 0., views - 2.);
  vec4 c = view(q, a) + view(q, a + 1.); vec3 col = c.rgb / max(c.a, 1e-9);
  col *= 1. + clamp(glint * 34., -.18, .5);
  if (stars > .01 && s > .985) {           // stars sit at infinity, so they follow the ray
    vec2 d = vec2(r.x, abs(r.y)) * 62., id = floor(d); float h = hash(id);
    vec2 c0 = vec2(hash(id + 7.3), hash(id + 3.1)) * .6 + .2;
    float b = pow(smoothstep(.62, 1., h), 3.), tw = .7 + .3 * sin(t * (1. + 2. * hash(id + 1.7)) + h * 40.), dd = length(d - id - c0);
    col += vec3(.85, .92, 1.) * b * tw * stars * exp(-dd * dd * mix(420., 190., b)) * smoothstep(.02, .22, abs(r.y)) * mix(1.1, .3, step(r.y, 0.));
  }
  o = vec4(tone(col) + (hash(gl_FragCoord.xy + fract(t) * 61.) - .5) / 255., 1.);
}`;

const PROJECT = COMMON + `
uniform float flip;              // -1 draws the mirror image in the lake
out vec2 suv; out float dz;
void place(vec3 P) {
  P.y *= flip; dz = eye.z - P.z;
  suv = vec2(.5 + f.x * ((P.x - eye.x - e.x * D) / dz + e.x), .5 - f.y * ((P.y - eye.y - e.y * D) / dz + e.y) + shiftY);
  vec2 n = (suv - .5) / crop * 2.; gl_Position = dz > .5 ? vec4(n.x, -n.y, 0., 1.) : vec4(9., 9., 9., 1.);
}`;
const SEEN = COMMON + `
uniform float flip;
in vec2 suv; in float dz; out vec4 o;
float seen() {                   // 1 where nothing in the rendered scene is in front
  float s = sceneS(suv), v = smoothstep(-.016, -.002, s - (1. - D / dz));
  if (flip < 0.) { float lz = lakeZ(ray(suv)), c = clamp(-ray(suv).y, 0., 1.); v *= waterAt(suv, s) * step(lz, dz) * (.0744 + .9256 * pow(1. - c, 5.)); }
  return v;
}`;

export const BITS_VS = PROJECT + `         // petals (kind 0) and glows (kind 1)
layout(location = 0) in vec3 at; layout(location = 1) in vec4 ax; layout(location = 2) in vec4 ay;
out vec2 q; out vec4 prm;
void main() {
  q = vec2(gl_VertexID & 1, gl_VertexID >> 1) * 2. - 1.;
  vec3 n = cross(ax.xyz, ay.xyz); prm = vec4(ax.w, ay.w, n.yz / max(length(n), 1e-9)); place(at + ax.xyz * q.x + ay.xyz * q.y);
}`;
export const BITS_FS = SEEN + `
in vec2 q; in vec4 prm; uniform float kind; uniform vec3 glowCol;
void main() {
  if (kind > .5) {
    float d = dot(q, q), a = (exp(-d * 5.) + .8 * exp(-d * 40.)) * smoothstep(1., .6, d) * prm.x * seen(); if (a < .002) discard;
    o = vec4(1. - exp(-glowCol * a), 0.); return;
  }
  float y = q.y * .5 + .5, w = .78 * sqrt(max(y, 0.)) * sqrt(max(1.02 - y * y * .92, 0.)), notch = .12 * exp(-q.x * q.x * 60.);
  float a = smoothstep(0., .16, w - abs(q.x)) * smoothstep(0., .08, 1. - notch - y) * prm.x; if (a < .01) discard;
  vec3 alb = mix(vec3(.93, .50, .60), vec3(.97, .78, .82), y);
  float up = .62 + .38 * abs(prm.z), back = .6 + .6 * abs(prm.w);
  vec3 c = alb * (vec3(.80,.88,.95) * mixW.x * up + vec3(1., .5, .28) * mixW.y * .75 * back + vec3(1., .45, .16) * mixW.z * .20 * up + MOON * mixW.w * .22 * back);
  a *= seen(); o = vec4(tone(mix(c, fogCol(), haze(dz))) * a, a);
}`;

export const LAMP_VS = PROJECT + `
layout(location = 0) in vec4 at; layout(location = 1) in vec4 st;    // place, size; lean, turn, glow, fade
out vec3 nrm; out float h; flat out vec2 lit; out vec3 toEye;
const vec2 P[7] = vec2[7](vec2(.36, -.1), vec2(.45, .2), vec2(.5, .5), vec2(.485, .74), vec2(.42, .9), vec2(.25, .985), vec2(.01, 1.));
void main() {
  int cell = gl_VertexID / 6, i = cell / 28, j = cell % 28;
  const ivec2 K[6] = ivec2[6](ivec2(0,0), ivec2(1,1), ivec2(0,1), ivec2(0,0), ivec2(1,0), ivec2(1,1));
  ivec2 k = K[gl_VertexID % 6]; int ii = i + k.x; float a = (float(j + k.y) / 28.) * 6.2831853 + st.y;
  vec2 p = P[ii], tn = P[min(ii + 1, 6)] - P[max(ii - 1, 0)];
  float r = p.x * (1. + .03 * cos(a * 8.)); vec3 v = vec3(r * cos(a), p.y, r * sin(a)) * at.w;
  nrm = normalize(vec3(cos(a) * tn.y, -tn.x, sin(a) * tn.y)); v.x += v.y * st.x; h = (p.y + .1) / 1.1; lit = st.zw;
  vec3 W = at.xyz + v; toEye = vec3(eye.x + e.x * D, (eye.y + e.y * D) * flip, eye.z) - W; place(W);
}`;
export const LAMP_FS = SEEN + `
in vec3 nrm; in float h; flat in vec2 lit; in vec3 toEye; uniform float inside;
void main() {
  float nv = dot(normalize(nrm), normalize(toEye)); if (inside > .5 ? nv > 0. : nv <= 0.) discard;
  float g = .42 + 1.9 * exp(-pow((h - .12) / .34, 2.)); if (inside > .5) g *= 1.5;
  vec3 c = vec3(1., .30 + .057 * g, .06 + .022 * g) * g * (.78 + .22 * abs(nv)) * lit.x * max(mixW.z, .35);
  c += vec3(.80, .52, .34) * (vec3(.8,.88,.95) * mixW.x * .7 + vec3(1.,.5,.28) * mixW.y * .35);
  c = mix(c, vec3(.25, .15, .05) * (mixW.x + mixW.y + mixW.z * .6), smoothstep(.045, .03, h) * step(inside, .5));
  float a = seen() * lit.y * (inside > .5 ? 1. : smoothstep(0., .22, abs(nv)));
  o = vec4(tone(mix(c, fogCol(), haze(dz))) * a, a);
}`;
