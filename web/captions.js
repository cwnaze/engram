// A short's burned-in captions. Most of a feed is watched with the sound off, so every spoken word is
// on screen: one to three at a time, broken where the voice would pause, big and outlined, the word
// being said lit. A group stays until the next one, so the line never blinks. Everything is worked out
// from the film's clock (each frame of an export is a seek), never CSS animation.

const LEAD = 0.06; // a word shows this much before it's heard: a caption that trails the voice reads as late
const LINE = 17; // characters that fit on one line at full size
const LEANS = new Set("a an the of to in on at by for from with and or but so as is are was be it its it's that that's this these which what how your you my our we they if than then into not no".split(" "));

const clean = (w) => w.replace(/\*\*/g, "").replace(/^["“‘(]+(?![^(]*\))/, "").replace(/[.,;:"”]+$/, "");

/** The words of one line, broken into groups: the cheapest way through, where a cost is a group that
 * breaks a phrase, ends on a word that leans on the next ("the", "of"), is a lone word, or flashes by. */
export function captionGroups(words) {
  const groups = [];
  for (let a = 0; a < words.length; ) {
    let b = a;
    while (b < words.length && words[b].beat === words[a].beat) b++;
    const line = words.slice(a, b), n = line.length, best = [0], from = [0];
    const stop = (i) => (/[.?!:]["”]?$/.test(line[i].w) ? 2 : /[,;]["”]?$/.test(line[i].w) ? 1 : 0);
    for (let j = 1; j <= n; j++) {
      best[j] = Infinity;
      for (let k = Math.max(0, j - 3); k < j; k++) {
        const said = line.slice(k, j).map((x) => clean(x.w)).join(" ");
        let cost = 1;
        if (j - k > 1 && said.length > LINE) cost += 6 * (said.length - LINE);
        for (let i = k; i < j - 1; i++) cost += [0, 3, 12][stop(i)]; // runs on over a pause
        if (j < n && !stop(j - 1)) cost += LEANS.has(clean(line[j - 1].w).toLowerCase()) ? 3 : 0.4; // stops where the voice doesn't
        if (j < n && !stop(j - 1) && /^([B-HJ-Zb-z]|\d+|one|two)$/.test(clean(line[j].w)) && !LEANS.has(clean(line[j - 1].w).toLowerCase())) cost += 4; // a name and its letter or number stay together (Big O, loop two)
        if (j - k === 1 && said.length < 7 && !(stop(j - 1) && (k === 0 || stop(k - 1)))) cost += 1.6;
        const lasts = (j < n ? line[j].t : line[0].end) - line[k].t;
        if (lasts < 0.38) cost += 4;
        if (best[k] + cost < best[j]) { best[j] = best[k] + cost; from[j] = k; }
      }
    }
    const cuts = [];
    for (let j = n; j > 0; j = from[j]) cuts.unshift([from[j], j]);
    for (const [k, j] of cuts) groups.push({ beat: line[0].beat, words: line.slice(k, j).map((x) => ({ ...x, w: clean(x.w) })).filter((x) => x.w), start: line[k].t - LEAD, last: line[0].end });
    a = b;
  }
  const shown = groups.filter((g) => g.words.length);
  // (a second pass: a group's end is the next one's start, which has to be known first)
  shown.forEach((g, i) => {
    const next = shown[i + 1];
    g.end = next && (next.beat === g.beat || next.start - g.last < 0.9) ? next.start : g.last + 0.3;
  });
  return shown;
}

const out = (x) => 1 - (1 - x) ** 3;
const pop = (dt, d, from, over) => { // from a size, a little past full, back to full
  const x = Math.min(1, Math.max(0, dt / d));
  return x < 0.6 ? from + (over - from) * out(x / 0.6) : over + (1 - over) * out((x - 0.6) / 0.4);
};

export function captionOverlay(host, words) {
  const groups = captionGroups(words);
  const root = document.createElement("div"), line = document.createElement("div");
  root.className = "short-captions";
  root.append(line);
  host.append(root);
  let shown = null;
  return {
    groups,
    at(t) {
      const g = groups.find((x) => t >= x.start && t < x.end) || null;
      if (g !== shown) {
        shown = g;
        line.style.fontSize = "";
        line.replaceChildren(...(g ? g.words.map((w) => Object.assign(document.createElement("span"), { textContent: w.w })) : []));
        if (g && line.scrollWidth > root.clientWidth) line.style.fontSize = `${root.clientWidth / line.scrollWidth}em`; // one long word: the size that fits
      }
      if (!g) return;
      line.style.transform = `scale(${pop(t - g.start, 0.2, 0.8, 1.05).toFixed(4)})`;
      const now = g.words.findLastIndex((w) => t >= w.t - LEAD);
      g.words.forEach((w, i) => {
        const s = line.children[i], on = i === now;
        s.classList.toggle("on", on);
        s.style.transform = on && g.words.length > 1 ? `scale(${(1 + 0.05 * out(Math.min(1, (t - w.t + LEAD) / 0.12))).toFixed(4)})` : "";
      });
    },
  };
}
