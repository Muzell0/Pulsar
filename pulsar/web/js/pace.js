// How often moving things are drawn. A browser draws as often as the screen can show, which on a 240 Hz
// screen is 240 times a second, for things that look the same at 60 or even 10. Everything that moves
// all the time goes through here: it's drawn as often as it needs, less when you're in another window,
// and hardly ever while a game is on.

const doc = globalThis.document;
export const gaming = () => !!doc?.documentElement?.hasAttribute?.("data-gaming");
/** You're in this window (a window behind another, or on your second screen, isn't). */
export const inFront = () => doc?.hasFocus?.() ?? true;

/** How many times a second something that wants `most` gets. */
export function rate(most, { away = 15, game = 2, front = inFront(), playing = gaming() } = {}) {
  return playing ? Math.min(most, game) : front ? most : Math.min(most, away);
}

/** Calls draw(now) up to `most` times a second until the function it returns is called: keep it and call it.
 *  most: a number, or a function that says it each time. how: { away, game }, the most in those cases (0: wait). */
export function frames(draw, most = 60, how = {}) {
  let on = true;
  const next = (began) => {
    if (!on) return;
    const often = rate(typeof most === "function" ? most() : most, how);
    if (!often) return setTimeout(next, 1000, began);  // nothing to draw for now: look again in a second
    // a little early, so it lands on the screen's next turn instead of just missing it
    const wait = 1000 / often - (performance.now() - began) - 5;
    if (wait > 3) setTimeout(() => { if (on) requestAnimationFrame(go); }, wait);
    else requestAnimationFrame(go);
  };
  const go = (now) => {
    if (!on) return;
    const began = performance.now();
    try { draw(now); } finally { next(began); }
  };
  requestAnimationFrame(go);
  return () => { on = false; };
}

// <html data-away>: the styles stop what only drifts (extras.css) while you're in another window
const say = () => doc.documentElement.toggleAttribute("data-away", !inFront());
if (doc?.documentElement?.toggleAttribute && globalThis.addEventListener) {
  addEventListener("focus", say);
  addEventListener("blur", () => setTimeout(say));  // a frame inside the page taking over isn't leaving
  say();
}
