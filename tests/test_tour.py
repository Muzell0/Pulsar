"""The first few minutes (js/tour.js)."""
from tests.test_out import WEB, node


def test_leaving_to_import_keeps_a_way_back():
    got = node("""const kept = {}, spot = [], out = [];
    localStorage.getItem = (k) => kept[k] ?? null; localStorage.setItem = (k, v) => { kept[k] = v; };
    const made = () => ({ dataset: {}, querySelector: () => null, querySelectorAll: () => [], classList: { toggle() {}, add() {}, remove() {} }, setAttribute() {}, append() {}, showModal() { this.open = true; }, close() { this.onclose(); }, addEventListener() {}, remove() { spot.length = 0; } });
    const dialog = made();
    document.createElement = made; document.getElementById = () => dialog;
    document.querySelector = (q) => q === '.top-right' ? { prepend: (b) => spot.push(b) } : q === '#tour-back' ? spot[0] ?? null : q.includes('dialog[open]') ? null : dialog;
    const tap = (what) => ({ target: { closest: (q) => q === what ? { dataset: { go: '1' } } : null } });
    const tour = await import('""" + (WEB / "js" / "tour.js").as_uri() + """');
    tour.maybe(true);
    const d = document.querySelector('.tour') ?? dialog;
    d.onclick(tap('[data-go]'));
    d.onclick(tap('a'));
    out.push(kept['pulsar.tour'], spot.length);
    spot.length = 0;
    tour.maybe(false);  // Pulsar opened again, with songs in it by now
    out.push(spot.length);
    spot[0].onclick(tap('[data-back]'));
    out.push(/Your phone/.test(d.innerHTML), spot.length);
    d.close();
    out.push(kept['pulsar.tour'], spot.length);
    console.log(JSON.stringify(out));""")
    assert got == ["at:2", 1, 1, True, 0, "1", 0]
