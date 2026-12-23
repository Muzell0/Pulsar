// main: the page to fill. api: { ask(name, body), play(songs), toast(words), esc(text) }
export default async function (main, api) {
  const { songs, last } = await api.ask("count");
  main.innerHTML = `<p style="font-size:64px;font-weight:800;margin:0">${songs}</p>
    <p>songs started since you turned this on${last ? `. The last one: ${api.esc(last)}` : ""}.</p>`;
}
