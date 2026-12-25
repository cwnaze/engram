// The questions a video stops to ask before its reveals: how far a skip may go, and marking a typed answer.
import { norm, toNumber, sameNumber } from "./util.js";

// Where a skip to `to` really lands: the first question on the way that hasn't been answered holds it, since
// the reveal after it would answer it. `flat` is the video's beats ({si, b}), `answered(si)` says whether that
// scene's question was, and questions before `from` (where a saved viewing picked up) were met last time.
export function heldAt(flat, answered, to, from = 0) {
  const k = flat.findIndex((x, i) => i >= from && x.b.predict && !answered(x.si));
  return k >= 0 && k < to ? k : to;
}

const ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(" ");
const TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split(" ");
function spelledNumber(t) {
  const [a, b, more] = t.split(/[\s-]+/), ten = TENS.indexOf(a), one = ONES.indexOf(b);
  if (more != null) return null;
  if (b == null) return ONES.includes(a) ? ONES.indexOf(a) : ten >= 0 ? 20 + ten * 10 : null;
  return ten >= 0 && one > 0 && one < 10 ? 20 + ten * 10 + one : null;
}

// "4", "four", "4 cars" (when the question says cars), "50%", "3/4" -> {n, percent}. Null when it's anything
// else ("4 or 5", "4k", "4 million"): what can't be read for sure isn't marked.
function readNumber(text, question) {
  const asked = new Set(norm(question).split(" ").map((w) => w.replace(/s$/, "")));
  let words = String(text ?? "").trim().toLowerCase().replace(/[.!]+$/, "").split(/\s+/);
  while (words.length > 1 && /^[a-z]+$/.test(words.at(-1)) && spelledNumber(words.at(-1)) == null && asked.has(words.at(-1).replace(/s$/, ""))) words.pop();
  const t = words.join(" "), percent = /%$/.test(t), bare = t.replace(/\s*%$/, "");
  const n = toNumber(bare) ?? spelledNumber(bare);
  return n == null ? null : { n, percent };
}

// A typed answer against the right one: true or false for numbers, and for words true when they're the same
// words, else null, since another wording may be just as right.
export function markTyped({ prompt = "", answer = "" }, given) {
  if (!answer) return null;
  const want = readNumber(answer, prompt), got = readNumber(given, prompt);
  if (!want) return norm(answer) === norm(given) ? true : null;
  if (!got) return null;
  // counting numbers are exact (99 isn't 100); others may be rounded, as in practice
  const same = (a, b) => (Number.isInteger(a) ? Math.abs(a - b) < 1e-9 : sameNumber(String(a), String(b)));
  const part = (x) => (x.percent ? x.n / 100 : x.n);
  return same(want.n, got.n) || (want.percent !== got.percent && same(part(want), part(got)));
}
