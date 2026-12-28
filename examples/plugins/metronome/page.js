// A metronome that runs on this device. The clicks are planned a little ahead on the sound card's own clock,
// so they stay even when the page is busy.
export default function (main, api) {
  let bpm = 100, beats = 4, sound = null, timer = 0, next = 0, beat = 0, taps = [];
  main.innerHTML = `<p style="font-size:72px;font-weight:800;margin:0;font-variant-numeric:tabular-nums"><span data-bpm></span> <small style="font-size:20px;font-weight:500">beats a minute</small></p>
    <input type="range" min="40" max="220" aria-label="Beats a minute" style="appearance:auto;accent-color:var(--beam);height:24px;background:none;width:min(420px,100%);margin:14px 0">
    <div data-dots aria-hidden="true" style="display:flex;gap:10px;height:22px;margin:8px 0 18px"></div>
    <div class="settings-row"><button class="pill" data-go>Start</button><button class="ghost" data-tap>Tap the beat</button>
      <label>Beats in a bar <select>${[2, 3, 4, 5, 6, 7].map((n) => `<option${n === beats ? " selected" : ""}>${n}</option>`).join("")}</select></label></div>`;
  const $ = (q) => main.querySelector(q), slider = $("input"), dots = $("[data-dots]");
  const draw = () => {
    $("[data-bpm]").textContent = bpm; slider.value = bpm;
    dots.innerHTML = Array.from({ length: beats }, (_, i) => `<i style="width:${i ? 14 : 20}px;height:${i ? 14 : 20}px;border-radius:50%;background:currentColor;opacity:.25"></i>`).join("");
  };
  const set = (n) => { bpm = Math.max(40, Math.min(220, Math.round(n))); draw(); };
  const click = (at, first) => {
    const o = sound.createOscillator(), g = sound.createGain();
    o.frequency.value = first ? 1500 : 1000;
    g.gain.setValueAtTime(0.4, at); g.gain.exponentialRampToValueAtTime(0.001, at + 0.05);
    o.connect(g).connect(sound.destination); o.start(at); o.stop(at + 0.06);
  };
  const stop = () => { clearInterval(timer); timer = 0; sound?.close(); sound = null; if ($("[data-go]")) $("[data-go]").textContent = "Start"; };
  const plan = () => {
    if (!api.alive() || !main.isConnected) return stop();  // you went to another page
    while (next < sound.currentTime + 0.15) {
      const now = beat++ % beats;
      click(next, now === 0);
      setTimeout(() => [...dots.children].forEach((d, i) => { d.style.opacity = i === now ? 1 : 0.25; }), Math.max(0, (next - sound.currentTime) * 1000));
      next += 60 / bpm;
    }
  };
  $("[data-go]").onclick = () => {
    if (timer) return stop();
    sound = new AudioContext(); next = sound.currentTime + 0.08; beat = 0;
    timer = setInterval(plan, 40); $("[data-go]").textContent = "Stop";
  };
  $("[data-tap]").onclick = () => {
    const now = performance.now();
    taps = [...taps.filter((t) => now - t < 6000), now].slice(-8);
    if (taps.length > 2) set(60000 / ((taps.at(-1) - taps[0]) / (taps.length - 1)));
  };
  slider.oninput = () => set(Number(slider.value));
  $("select").onchange = (e) => { beats = Number(e.target.value); beat = 0; draw(); };
  draw();
}
