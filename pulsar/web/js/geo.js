// The map of the world Pulsar brings along, for the globe, your artists' countries and the places you were.

// world.json is a flat map (Natural Earth's shape, 1000 wide). These two turn a spot on it into a place on Earth and back.
const R = 177;
export const RAD = Math.PI / 180;
const wide = (p) => { const q = p * p, r = q * q; return 0.8707 - 0.131979 * q + r * (-0.013791 + r * (0.003971 * q - 0.001529 * r)); };
const tall = (p) => { const q = p * p, r = q * q; return p * (1.007226 + q * (0.015085 + r * (-0.044475 + 0.028874 * q - 0.005916 * r))); };
export const toFlat = (lon, lat) => [500 + R * lon * wide(lat), 250 - R * tall(lat)];
export function toEarth(x, y) {
  const want = (250 - y) / R;
  let lat = want;
  for (let i = 0; i < 12; i++) lat -= (tall(lat) - want) / ((tall(lat + 1e-4) - tall(lat - 1e-4)) / 2e-4);
  return [(x - 500) / R / wide(lat), lat];
}

let shapes = null;
/** {country: its outline as an SVG path, or [x, y] for a tiny one}. */
export const outlines = () => shapes ??= fetch("world.json").then((r) => r.json()).catch((e) => { shapes = null; throw e; });
