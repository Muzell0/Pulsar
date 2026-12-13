// Left and right arrows on the sideways shelves (Home, artist pages), like Spotify's.
// They show when you point at a shelf, only when there's more to see that way, and move
// it one screenful of cards at a time. Phones and tablets swipe the shelf instead.

const EDGE_PX = 2;  // this close to an end counts as the end (scroll positions aren't exact)

// Which arrows make sense for a shelf scrolled this far.
export function arrowState(scrollLeft, scrollWidth, clientWidth) {
  return {
    prev: scrollLeft > EDGE_PX,
    next: scrollLeft + clientWidth < scrollWidth - EDGE_PX,
  };
}

// How far one press moves the shelf: as many whole cards as fit on screen, at least one.
export function shelfStep(clientWidth, cardWidth, gap = 0) {
  const card = cardWidth + gap;
  if (!(card > 0)) return Math.max(1, Math.round(clientWidth * 0.8));
  return Math.max(1, Math.floor((clientWidth + gap) / card)) * card;
}

const arrow = (dir, title) => `<button class="shelf-arrow ${dir} off" data-shelf-arrow="${dir}" tabindex="-1"
  aria-label="${dir === "prev" ? "Scroll back" : "Scroll forward"}${title ? ` in ${title}` : ""}"><svg><use href="#i-chev-${dir === "prev" ? "left" : "right"}"/></svg></button>`;

// The arrows that go around a shelf. title is already escaped.
export const shelfArrowsHTML = (title = "") => [arrow("prev", title), arrow("next", title)];

// One watcher for every shelf on screen: arrows come and go as the window is resized.
const watched = new Map();  // shelf -> its update()
let resizes = null;

// Brings every shelf in `root` to life. Safe to call again on the same page.
export function wireShelves(root) {
  if (!resizes && typeof ResizeObserver !== "undefined") {
    resizes = new ResizeObserver((entries) => entries.forEach((e) => watched.get(e.target)?.()));
  }
  for (const shelf of [...watched.keys()]) {  // shelves from pages you've left
    if (!shelf.isConnected) { resizes?.unobserve(shelf); watched.delete(shelf); }
  }
  for (const wrap of root.querySelectorAll(".shelf-wrap")) {
    if (wrap.dataset.wired) continue;
    wrap.dataset.wired = "1";
    const shelf = wrap.querySelector(".shelf");
    const prev = wrap.querySelector('[data-shelf-arrow="prev"]');
    const next = wrap.querySelector('[data-shelf-arrow="next"]');
    if (!shelf || !prev || !next) continue;
    const update = () => {
      const s = arrowState(shelf.scrollLeft, shelf.scrollWidth, shelf.clientWidth);
      for (const [btn, on] of [[prev, s.prev], [next, s.next]]) {
        btn.classList.toggle("off", !on);
        btn.tabIndex = on ? 0 : -1;  // keyboard users reach only the arrows that do something
      }
    };
    const go = (dir) => {
      const card = shelf.querySelector(".card");
      const gap = parseFloat(getComputedStyle(shelf).columnGap) || 0;
      const by = shelfStep(shelf.clientWidth, card?.offsetWidth ?? 0, gap);
      const smooth = !matchMedia("(prefers-reduced-motion: reduce)").matches;
      shelf.scrollBy({ left: dir === "prev" ? -by : by, behavior: smooth ? "smooth" : "auto" });
    };
    prev.addEventListener("click", () => go("prev"));
    next.addEventListener("click", () => go("next"));
    shelf.addEventListener("scroll", update, { passive: true });
    watched.set(shelf, update);
    resizes?.observe(shelf);
    update();
  }
}
