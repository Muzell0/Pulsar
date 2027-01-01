// Pages and dialogs you open now and then. Their scripts aren't loaded when Pulsar starts, only when you first
// open one, so the window is there sooner and holds less. The service worker keeps them for when the PC is away.

import { toast } from "./ui.js";

/** Each of these has its own file, and nothing that's loaded at the start may import it. */
export const LATER = ["past", "story", "charts", "games", "quiz", "guess", "gifts", "scout", "records", "run", "blind", "clip", "booklet", "cards", "coverflow", "vinyl",
  "looks", "pad", "checkup", "debug", "customize", "tidy", "gadgets"];
const NEEDS = { story: ["past"], charts: ["past"], games: ["past", "quiz"], coverflow: ["vinyl"] };  // what has to be set up before it

const got = {}, here = {}, setups = {}, missed = {};
/** What to do with a script once it's loaded, before anything else uses it (its init). */
export function setup(name, fn) { (setups[name] ??= []).push(fn); if (here[name]) fn(here[name]); }
/** The script if it's loaded already, for what only matters while its page has been open. */
export const loaded = (name) => here[name];

/** The script of a page, loaded the first time. */
export const later = (name) => got[name] ??= load(name).catch((e) => { delete got[name]; throw e; });
async function load(name) {
  await Promise.all((NEEDS[name] ?? []).map(later));
  let m;
  // A browser may remember that an address failed. Another address would be a second copy of the script, next to the
  // one its neighbors use, so after two tries only opening Pulsar again helps.
  try { m = await import(`./${name}.js`); } catch (e) {
    missed[name] = (missed[name] ?? 0) + 1;
    throw new Error(missed[name] < 3 ? "This part of Pulsar didn't load. Check the connection to your PC and try again." : "This part of Pulsar still didn't load. Close Pulsar and open it again.", { cause: e });
  }
  for (const fn of setups[name] ?? []) fn(m);
  return here[name] = m;
}
/** For a button: does something with a script, or says why it can't. */
export const use = (name, fn) => later(name).then(fn, (e) => toast(e.message));

/** Once things are calm, a phone fetches the rest too, so every page also opens when the PC is out of reach. */
export async function keepAll() {
  if (!navigator.serviceWorker?.controller) return;
  for (const name of LATER) if (!here[name]) await fetch(new URL(`./${name}.js`, import.meta.url)).catch(() => {});
}
