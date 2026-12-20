// A quiet generated soundscape: water, a slow drone and sparse plucked notes. No audio files.
export function createSound() {
  const ac = new AudioContext(), out = ac.createGain(), wet = ac.createConvolver(), send = ac.createGain();
  out.gain.value = 0; out.connect(ac.destination);
  const len = ac.sampleRate * 4, ir = ac.createBuffer(2, len, ac.sampleRate);
  for (let c = 0; c < 2; c++) { const d = ir.getChannelData(c); for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / len) ** 3.2; }
  wet.buffer = ir; send.gain.value = .5; send.connect(wet); wet.connect(out);

  // water: filtered noise that swells slowly
  const noise = ac.createBuffer(1, ac.sampleRate * 6, ac.sampleRate), nd = noise.getChannelData(0);
  for (let i = 0, b = 0; i < nd.length; i++) { b = b * .97 + (Math.random() * 2 - 1) * .03; nd[i] = b * 6; }
  const water = ac.createBufferSource(), low = ac.createBiquadFilter(), wg = ac.createGain(), swell = ac.createOscillator(), sg = ac.createGain();
  water.buffer = noise; water.loop = true; low.type = 'lowpass'; low.frequency.value = 620; wg.gain.value = .07; swell.frequency.value = .09; sg.gain.value = .03;
  water.connect(low).connect(wg).connect(out); swell.connect(sg).connect(wg.gain); water.start(); swell.start();

  // drone: warmer by day, darker at night
  const drone = ac.createGain(), tone = ac.createBiquadFilter(); drone.gain.value = .028; tone.type = 'lowpass'; tone.frequency.value = 420;
  for (const [f, d] of [[110, -4], [110, 5], [164.81, 2], [220, -3]]) { const o = ac.createOscillator(); o.type = 'triangle'; o.frequency.value = f; o.detune.value = d; o.connect(tone); o.start(); }
  tone.connect(drone); drone.connect(out); drone.connect(send);

  const scale = [220, 246.94, 293.66, 329.63, 369.99, 440, 493.88, 587.33, 659.26];
  function pluck(f, v, when = ac.currentTime) {
    const g = ac.createGain(), o = ac.createOscillator(), o2 = ac.createOscillator(), g2 = ac.createGain();
    o.frequency.value = f; o2.frequency.value = f * 2.003; g2.gain.value = .25; o.type = 'triangle';
    g.gain.setValueAtTime(0, when); g.gain.linearRampToValueAtTime(v, when + .006); g.gain.exponentialRampToValueAtTime(1e-4, when + 2.8);
    o.connect(g); o2.connect(g2).connect(g); g.connect(out); g.connect(send); o.start(when); o2.start(when); o.stop(when + 3); o2.stop(when + 3);
  }
  let on = false, note = 4, timer = 0, lastTone = 0;
  function phrase() {
    if (!on) return;
    const n = Math.random() < .3 ? 2 : 1;
    for (let i = 0; i < n; i++) { note = Math.max(0, Math.min(scale.length - 1, note + Math.round((Math.random() - .5) * 5))); pluck(scale[note], .05 + Math.random() * .03, ac.currentTime + i * .34); }
    timer = setTimeout(phrase, 1400 + Math.random() * 3200);
  }
  return {
    async play(yes) { on = yes; clearTimeout(timer); if (yes) { await ac.resume(); timer = setTimeout(phrase, 900); } out.gain.setTargetAtTime(yes ? .9 : 0, ac.currentTime, yes ? .8 : .25); },
    bell() { if (on) { pluck(scale[5], .06); pluck(scale[8], .045, ac.currentTime + .12); } },
    set(mood) { const f = 260 + 420 * mood[0] + 260 * mood[1]; if (Math.abs(f - lastTone) > 4) { lastTone = f; tone.frequency.setTargetAtTime(f, ac.currentTime, 1); } },
  };
}
