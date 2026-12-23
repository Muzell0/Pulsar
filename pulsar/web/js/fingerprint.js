// A few seconds of sound as a fingerprint Shazam understands (pulsar/hear.py). No microphone and no network in
// here, so it can be tested. Written from the format's public description: loud spots ("peaks") of the sound
// in time and pitch, in four bands, packed with a checksum.

export const RATE = 16000;
const SIZE = 2048, STEP = 128, BINS = 1025, KEEP = 256;
const BANDS = [[250, 520], [520, 1450], [1450, 3500], [3500, 5500]];

const HANN = Float64Array.from({ length: SIZE }, (_, i) => 0.5 - 0.5 * Math.cos((2 * Math.PI * (i + 1)) / (SIZE + 1)));
const COS = Float64Array.from({ length: SIZE / 2 }, (_, i) => Math.cos((2 * Math.PI * i) / SIZE));
const SIN = Float64Array.from({ length: SIZE / 2 }, (_, i) => Math.sin((2 * Math.PI * i) / SIZE));
const FLIP = Uint16Array.from({ length: SIZE }, (_, i) => { let r = 0; for (let b = 0; b < 11; b++) if (i & (1 << b)) r |= 1 << (10 - b); return r; });

/** How strong each pitch is, in 2048 samples that start at `from`. Before the beginning is silence. */
export function spectrum(samples, from) {
  const re = new Float64Array(SIZE), im = new Float64Array(SIZE);
  for (let i = 0; i < SIZE; i++) re[FLIP[i]] = (samples[from + i] ?? 0) * HANN[i];
  for (let half = 1; half < SIZE; half *= 2) {
    const jump = SIZE / (half * 2);
    for (let a = 0; a < SIZE; a += half * 2) {
      for (let k = 0; k < half; k++) {
        const c = COS[k * jump], s = -SIN[k * jump], x = a + k, y = x + half;
        const tr = re[y] * c - im[y] * s, ti = re[y] * s + im[y] * c;
        re[y] = re[x] - tr; im[y] = im[x] - ti; re[x] += tr; im[x] += ti;
      }
    }
  }
  const out = new Float64Array(BINS);
  for (let i = 0; i < BINS; i++) out[i] = Math.max((re[i] * re[i] + im[i] * im[i]) / 131072, 1e-10);
  return out;
}

/** samples: 16-bit numbers, 16,000 a second. Returns, per band, [[moment, loudness, pitch], …]. */
export function peaks(samples) {
  const plain = [], spread = [], found = [[], [], [], []];
  const at = (ring, i) => ring[((i % KEEP) + KEEP) % KEEP];
  const none = new Float64Array(BINS);
  for (let i = 0; i < KEEP; i++) { plain.push(none); spread.push(new Float64Array(BINS)); }
  const steps = Math.floor(samples.length / STEP);
  for (let n = 0; n < steps; n++) {
    const now = spectrum(samples, (n + 1) * STEP - SIZE);
    plain[n % KEEP] = now;
    const wide = new Float64Array(BINS);
    for (let i = 0; i < BINS; i++) wide[i] = i < BINS - 3 ? Math.max(now[i], now[i + 1], now[i + 2]) : now[i];
    const most = Float64Array.from(wide);
    for (const back of [1, 3, 6]) { const old = at(spread, n - back); for (let i = 0; i < BINS; i++) old[i] = most[i] = Math.max(most[i], old[i]); }
    spread[n % KEEP] = wide;
    const w = n + 1;  // where the next one goes
    if (w < 46) continue;
    const f46 = at(plain, w - 46), f49 = at(spread, w - 49);
    for (let b = 10; b < 1015; b++) {
      const v = f46[b];
      if (v < 1 / 64 || v < f49[b - 1]) continue;
      let top = 0;
      for (const o of [-10, -7, -4, -3, 1, 2, 5, 8]) top = Math.max(top, f49[b + o]);
      if (v <= top) continue;
      for (const o of [-53, -45, 165, 172, 179, 186, 193, 200, 214, 221, 228, 235, 242, 249]) top = Math.max(top, at(spread, w + o)[b - 1]);
      if (v <= top) continue;
      const loud = (x) => Math.log(Math.max(1 / 64, x)) * 1477.3 + 6144;
      const mid = loud(v), before = loud(f46[b - 1]), after = loud(f46[b + 1]), bend = mid * 2 - before - after;
      if (bend <= 0) continue;
      const pitch = b * 64 + ((after - before) * 32) / bend, hz = (pitch * RATE) / 2 / 1024 / 64;
      const band = BANDS.findIndex(([lo, hi]) => hz >= lo && hz < hi);
      if (band >= 0) found[band].push([w - 46, Math.trunc(mid), Math.trunc(pitch)]);
    }
  }
  return found;
}

const CRC = Uint32Array.from({ length: 256 }, (_, n) => { for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1; return n >>> 0; });
export const crc32 = (bytes) => { let c = 0xffffffff; for (const b of bytes) c = CRC[(c ^ b) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };

export function pack(found, count) {
  const body = [];
  const u16 = (v) => body.push(v & 255, (v >>> 8) & 255), u32 = (v) => { u16(v & 65535); u16(v >>> 16); };
  found.forEach((list, band) => {
    if (!list.length) return;
    const start = body.length;
    u32(0x60030040 + band);
    u32(0);
    let last = 0;
    for (const [moment, loud, pitch] of list) {
      if (moment - last >= 255) { body.push(255); u32(moment); last = moment; }
      body.push(moment - last);
      u16(loud);
      u16(pitch);
      last = moment;
    }
    const size = body.length - start - 8;
    for (let i = 0; i < 4; i++) body[start + 4 + i] = (size >>> (8 * i)) & 255;
    while (body.length % 4) body.push(0);
  });
  const all = new Uint8Array(56 + body.length), v = new DataView(all.buffer);
  const put = (at, x) => v.setUint32(at, x >>> 0, true);
  put(0, 0xcafe2580); put(8, body.length + 8); put(12, 0x94119c00); put(28, 3 << 27); put(40, count + RATE * 0.24); put(44, (15 << 19) + 0x40000);
  put(48, 0x40000000); put(52, body.length + 8);
  all.set(body, 56);
  put(4, crc32(all.subarray(8)));
  let text = "";
  for (const b of all) text += String.fromCharCode(b);
  return `data:audio/vnd.shazam.sig;base64,${btoa(text)}`;
}

/** parts: what the microphone gave (-1 to 1) at `rate`. As 16-bit numbers at 16,000 a second. */
export function resample(parts, rate) {
  const all = new Float32Array(parts.reduce((n, p) => n + p.length, 0));
  let o = 0;
  for (const p of parts) { all.set(p, o); o += p.length; }
  const step = rate / RATE, out = new Int16Array(Math.floor(all.length / step));
  for (let i = 0; i < out.length; i++) {
    const a = Math.floor(i * step), b = Math.max(a + 1, Math.floor((i + 1) * step));
    let sum = 0;
    for (let k = a; k < b; k++) sum += all[k] ?? 0;
    out[i] = Math.max(-32768, Math.min(32767, Math.round((sum / (b - a)) * 32767)));
  }
  return out;
}

export function fingerprint(samples) {
  const found = peaks(samples);
  return { uri: pack(found, samples.length), ms: Math.round((samples.length / RATE) * 1000), peaks: found.reduce((n, l) => n + l.length, 0) };
}
