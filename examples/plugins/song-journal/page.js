export default async function (main, api) {
  const draw = ({ pages, playing }) => {
    if (!api.alive()) return;
    main.innerHTML = `<form><p>${playing ? `Playing: <b>${api.esc(playing.title)}</b> by ${api.esc(playing.artists.join(", "))}` : "Play a song, then write something about it."}</p>
      <textarea rows="3" maxlength="2000" aria-label="A line about this song" placeholder="Where are you? What does it make you think of?" style="width:100%;font:inherit;padding:12px;border-radius:8px"${playing ? "" : " disabled"}></textarea>
      <div class="settings-row" style="margin:12px 0 26px"><button class="pill"${playing ? "" : " disabled"}>Write it down</button></div></form>
      ${pages.map((p, i) => `<article style="padding:18px 0;border-top:1px solid var(--line)"><p style="margin:0 0 6px;font-size:18px;white-space:pre-wrap;overflow-wrap:anywhere">${api.esc(p.words)}</p>
        <small>${api.esc(p.song.title)} by ${api.esc(p.song.artists.join(", "))}, ${new Date(p.at * 1000).toLocaleDateString(undefined, { dateStyle: "long" })}</small>
        <div class="settings-row" style="margin-top:10px"><button class="ghost small" data-play="${i}">Play</button><button class="ghost small" data-tear="${i}">Delete</button></div></article>`).join("")}`;
    main.querySelector("form").onsubmit = async (e) => {
      e.preventDefault();
      const words = main.querySelector("textarea").value;
      if (words.trim()) draw(await api.ask("write", { words }));
    };
    main.querySelectorAll("[data-play]").forEach((b) => { b.onclick = () => api.play([pages[b.dataset.play].song]); });
    main.querySelectorAll("[data-tear]").forEach((b) => { b.onclick = async () => { if (confirm("Delete this one?")) draw(await api.ask("tear", { at: pages[b.dataset.tear].at })); }; });
  };
  draw(await api.ask("read"));
}
