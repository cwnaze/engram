// Turns written math into words for the voice. Questions, steps, hints and explanations are
// written to be read ("(A − λI)x = 0", "‖u − w‖ = √36", "A = [[1, 2], [2, −1]]"); read out as-is,
// a voice says the symbols literally or skips them. Video narration is already written to be
// spoken (and has its own `say` line), so this is for everything else. Rule-based, no tokens.

const WORDS = { λ: "lambda", μ: "mu", θ: "theta", π: "pi", σ: "sigma", Σ: "the sum of", α: "alpha", β: "beta", Δ: "delta", ε: "epsilon", ω: "omega", φ: "phi" };
const LATEX = { lambda: "λ", mu: "μ", theta: "θ", pi: "π", sigma: "σ", Sigma: "Σ", alpha: "α", beta: "β", Delta: "Δ", epsilon: "ε", omega: "ω", phi: "φ",
  cdot: "·", times: "×", le: "≤", leq: "≤", ge: "≥", geq: "≥", neq: "≠", ne: "≠", approx: "≈", to: "→", rightarrow: "→", infty: "∞", perp: "⊥", in: "∈", cap: "∩", cup: "∪", pm: "±", ldots: "…", dots: "…" };
const SUP = { "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9", "⁻": "-", "⁺": "+", "ⁿ": "n", "ᵏ": "k", "ᵀ": "T", "ᵗ": "t", "ⁱ": "i" };
const SUB = { "₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4", "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9", "ᵢ": "i", "ⱼ": "j", "ₖ": "k", "ₙ": "n", "₋": "-", "₊": "+", "ₜ": "t" };
const FRACTIONS = { "½": "one half", "⅓": "one third", "⅔": "two thirds", "¼": "one quarter", "¾": "three quarters" };
const PRECOMPOSED_HAT = { "ŷ": "y", "ŵ": "w", "ĉ": "c", "ĝ": "g", "ĥ": "h", "ĵ": "j", "ŝ": "s", "ẑ": "z", "â": "a", "ê": "e", "î": "i", "ô": "o", "û": "u" };
// words a capital letter is glued to in prose, never "A times x" ("At", "In", "Up", …)
const PROSE = new Set(["As", "At", "Be", "By", "Do", "Go", "He", "If", "In", "Is", "It", "Me", "My", "No", "Of", "Oh", "On", "Or", "So", "To", "Up", "Us", "We", "Ok", "An", "Am", "Ex"]);
// after the article "A", these words mean A was the matrix after all ("A has eigenvalue 2")
const MATRIX_VERBS = new Set(["has", "is", "times", "equals", "maps", "sends", "reflects", "rotates", "stretches", "acts", "and", "or", "must", "can",
  "would", "will", "does", "gives", "becomes", "applied", "transpose", "inverse", "squared", "cubed", "to", "plus", "minus", "dot", "is", "has", "hat"]);

// a subscript as said aloud: a letter or expression is "sub" ("q sub y", "W sub k minus 1"), a
// plain number isn't ("v 1")
const subscript = (d) => (/^\d+$/.test(d.trim()) ? d.trim() : `sub ${d.trim()}`);

// a letter spoken as a variable: "a" alone is the article "uh" to a voice, so a variable a is "ay"
// (and A is "Ay"; Kokoro's own spelling of that is handled on the server)
const vname = (c) => (c === "a" ? "ay" : c === "A" ? "Ay" : c);
// lowercase two-letter words; any other glued pair of letters is two variables ("cw" is c times w)
const TWO = new Set(["am", "an", "as", "at", "be", "by", "do", "go", "he", "if", "in", "is", "it", "me", "my", "no", "of", "oh", "on", "or",
  "so", "to", "up", "us", "we", "ok", "id", "ah", "eh", "hi", "ha", "lo", "ma", "pa", "ad", "ex", "ay"]);
// right next to an operator, even a real word is two variables: "ax + by" is b times y
// (not next to a number or bracket: "x = 2 or y" keeps its "or")
const MATHY = /[=+−*/·^×]/; // not the ASCII hyphen, which joins words ("up-to-date", "x₁-axis")

// a fraction's top or bottom is bracketed only when it's an expression: "1 over 3", "(b dot a) over (a dot a)"
const group = (x) => (/^\s*[\w.\\]+\s*$/.test(x) ? x.trim() : `(${x.trim()})`);

function exponent(e) {
  e = e.replace(/^\((.*)\)$/, "$1").replace(/−/g, "-").trim();
  if (e === "T") return " transpose ";
  if (e === "-1") return " inverse ";
  if (e === "2") return " squared ";
  if (e === "3") return " cubed ";
  if (e === "⊥") return " perp ";
  return ` to the ${e.replace(/^-/, "negative ").replace(/(\d)([a-zλ])/g, "$1 $2")} `;
}

export function toSpeech(text) {
  let s = String(text ?? "");
  s = s.replace(/\*\*|`|\$/g, "");
  s = s.replace(/[−–]\s*\?/g, " minus what?").replace(/(\p{L})[–‐](\p{L})/gu, "$1 $2").replace(/\s*⇒\s*/g, ", so ").replace(/\s*⇔\s*/g, " exactly when ");
  // LaTeX (questions write their math as $…$ for the page): matrices become [[…], […]] rows,
  // structure and spacing commands go, symbols become the characters the rules below speak
  // innermost first, until nothing changes: \hat{\mathbf{y}}, \dfrac{\mathbf{b} \cdot \mathbf{a}_j}{…}
  s = s.replace(/\\(?:left|right|big|Big|bigg|Bigg)(?=[()[\]|.\\])/g, "").replace(/\\left\.|\\right\./g, "")
    .replace(/\\[,;:!]|\\q?quad|~/g, " ").replace(/\\(?:lVert|rVert|\|)/g, "‖").replace(/\\(?:lvert|rvert|mid)/g, "|")
    .replace(/\\langle\b/g, "⟨").replace(/\\rangle\b/g, "⟩")
    .replace(/\\top\b|\\intercal\b/g, "T").replace(/\\[{}]/g, "").replace(/\\(?:dfrac|tfrac)/g, "\\frac")
    .replace(/(\\[A-Za-z]+)(?=\\[A-Za-z])/g, "$1 ") // \lambda\mathbf x: "lambda x", not "lambdax"
    // an unbraced argument ("\mathbf x", "\hat y") takes the braced path below; left alone, the
    // command name itself was read out ("mathbf x")
    .replace(/\\(mathbf|boldsymbol|mathrm|vec|text|textbf|operatorname|mathbb|mathit|hat|widehat|bar)\s+([A-Za-z0-9])/g, "\\$1{$2}");
  for (let k = 0, prev = ""; k < 6 && prev !== s; k++) {
    prev = s;
    s = s.replace(/\\(?:mathbf|boldsymbol|mathrm|vec|text|textbf|operatorname|mathbb|mathit)\{([^{}]*)\}/g, "$1")
      .replace(/\\(?:hat|widehat)\{([^{}]*)\}/g, "$1̂").replace(/\\bar\{([^{}]*)\}/g, "$1 bar")
      .replace(/_\{([^{}]*_[^{}]*)\}/g, (m, x) => `_{${x.replace(/_\{([^{}]*)\}/g, "_($1)")}}`).replace(/(_\{[^{}]*)_\{([^{}]*)\}/g, "$1_($2)")
      .replace(/\\frac\{([^{}]*)\}\{([^{}]*)\}/g, (m, a, b) => `${group(a)} over ${group(b)}`).replace(/\\sqrt\{([^{}]*)\}/g, "√($1)");
  }
  // matrices -> [[row], [row]]; a single row of vectors is a matrix of columns ([Av₁ Av₂])
  s = s.replace(/\\begin\{[bpvBV]?matrix\}([\s\S]*?)\\end\{[bpvBV]?matrix\}/g, (m, body) => {
    const rows = body.split(/\\\\/).map((r) => r.trim()).filter(Boolean).map((r) => r.split("&").map((c) => c.trim()));
    if (rows.length === 1 && rows[0].some((c) => /[A-Za-z]/.test(c))) return ` the matrix with columns ${rows[0].join(", ")} `;
    return `[${rows.map((r) => `[${r.join(", ")}]`).join(", ")}]`;
  });
  // proj_{v_1} x_2 -> "the projection of x_2 onto v_1" (before its subscript is unpacked)
  s = s.replace(/\bproj_\{([^{}]+)\}\s*(\\?[A-Za-z]+(?:_\{[^{}]*\}|_[A-Za-z0-9])?(?:\u0302)?)/g, "the projection of $2 onto $1");
  s = s.replace(/\\([A-Za-z]+)/g, (m, w) => LATEX[w] ?? w)
    .replace(/\^\{([^{}]*)\}/g, "^($1)").replace(/_\{([^{}]*)\}/g, "_$1");
  // inline matrices: [[1, 2], [2, −1]] -> "the matrix with rows 1, 2; and 2, −1"
  s = s.replace(/\[\s*\[([^\[\]]*)\](?:\s*,\s*\[([^\[\]]*)\])*\s*\]/g, (m) => {
    const rows = [...m.matchAll(/\[([^\[\]]*)\]/g)].map((r) => r[1].trim());
    return `the matrix with rows ${rows.slice(0, -1).join("; ")}${rows.length > 1 ? "; and " : ""}${rows[rows.length - 1]}`;
  });
  s = s.replace(/\[([^\[\]]*)\]/g, " ($1) ");
  // vectors in angle brackets: ⟨1, 2, 3⟩ -> "the vector 1, 2, 3" (the brackets themselves aren't said)
  s = s.replace(/[⟨〈]\s*([^⟨〈⟩〉]*?)\s*[⟩〉]/g, " the vector $1 ").replace(/[⟨⟩〈〉]/g, " ");
  // norms and absolute values
  s = s.replace(/(‖|\|\|)\s*([^‖|]+?)\s*\1/g, "the length of $2").replace(/\|\s*([^|]+?)\s*\|/g, "the absolute value of $1");
  // hats: x̂ (combining) and ŷ (precomposed) -> "x hat"
  s = s.normalize("NFC").replace(/[ŷŵĉĝĥĵŝẑâêîôû]/g, (c) => `${PRECOMPOSED_HAT[c]}̂`);
  s = s.replace(/([A-Za-z])̂/g, "$1 hat");
  // R², ℝ³, R^n: the space, said "R two" (not "R squared")
  s = s.replace(/[ℝR](?:\^\(?([0-9n]+)\)?|([⁰¹²³⁴⁵⁶⁷⁸⁹ⁿ]+))(?![A-Za-z])/g, (m, a, b) => `R ${a || [...b].map((c) => SUP[c]).join("")}`);
  s = s.replace(/ℝ/g, "R");
  // superscripts and ^: Aᵀ, P⁻¹, λ², e^(5t), W^⊥
  s = s.replace(/([⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺ⁿᵏᵀᵗⁱ]+)/g, (m) => exponent([...m].map((c) => SUP[c]).join("")));
  s = s.replace(/\^\(([^()]*)\)|\^([−-]?\d+(?:\.\d+)?|[A-Za-z⊥])/g, (m, a, b) => exponent(a ?? b));
  // subscripts: v₁ -> "v 1"; ASCII u1, a2, x0 likewise (a lone letter with digits)
  s = s.replace(/([A-Za-zλμθσαβωφ])([₀₁₂₃₄₅₆₇₈₉ᵢⱼₖₙₜ₋₊]+)/g, (m, v, d) => `${vname(v)} ${subscript([...d].map((c) => SUB[c]).join(""))}`);
  s = s.replace(/([A-Za-zλμθσαβωφ])_\(([^()]*)\)/g, (m, v, d) => `${vname(v)} ${subscript(d.replace(/\s*[-−]\s*/g, " minus ").replace(/\s*\+\s*/g, " plus "))} `);
  s = s.replace(/([A-Za-zλμθσαβωφ])_([A-Za-z0-9])/g, (m, v, d) => `${vname(v)} ${subscript(d)} `);
  s = s.replace(/(?<![A-Za-z])([a-zA-Z])(\d{1,2})(?=[a-zA-Z])/g, (m, v, d) => `${vname(v)} ${d} `); // c1u1
  s = s.replace(/\b([a-zA-Z])(\d{1,2})\b/g, (m, v, d) => `${vname(v)} ${d}`);
  // linear-algebra shorthand
  s = s.replace(/\bdim\s*(?=[A-Z(])/g, "the dimension of ")
    .replace(/\bproj_?\s*([A-Za-z])\s+([A-Za-z](?: hat)?)\b/g, "the projection of $2 onto $1")
    .replace(/\bdet\s*\(/g, "the determinant of (").replace(/\bdet\s+(?=[A-Z(])/g, "the determinant of ")
    .replace(/\bCol\s+(?=[A-Z])/g, "the column space of ").replace(/\bNul\s+(?=[A-Z])/g, "the null space of ")
    .replace(/\bRow\s+(?=[A-Z])/g, "the row space of ")
    .replace(/\bSpan\s*\{/g, "the span of {").replace(/\bproj(?:_|\s+|(?=\())(?=[A-Za-z(])/g, "the projection ")
    .replace(/\bdiag\s*\(/g, "the diagonal matrix (").replace(/\btr\s*\(/g, "the trace of (");
  s = s.replace(/[{}]/g, "");
  // glued variables: Ax, Aw, APy, (…)x, λI, 25I, cI
  s = s.replace(/\b([A-Z]{1,3})([a-z])(?=\b|\s|′|$)/g, (m, cap, v) => (PROSE.has(m) || !"xyzuvwbcpq".includes(v) ? m : `${cap.split("").join(" ")} ${v}`));
  s = s.replace(/\b([a-z])([a-z])\b/g, (m, x, y, at, all) => {  // cw, kv, ax: products of variables
    const before = all.slice(0, at).trimEnd().slice(-1), after = all.slice(at + 2).trimStart()[0] || "";
    const inMath = MATHY.test(before) || MATHY.test(after);
    return TWO.has(m) && !(inMath && m !== "ay") ? m : m === "ay" ? m : `${vname(x)} ${y}`;
  });
  s = s.replace(/(\d)([a-z])\b/g, (m, d, v) => `${d} ${vname(v)}`); // 2w, 3a
  s = s.replace(/\)(?=[A-Za-z(])/g, ") ").replace(/([λμθ0-9])(?=[A-Z])/g, "$1 ").replace(/\b([a-z])(?=[A-Z]\b)/g, "$1 ");
  // square roots and symbols
  s = s.replace(/√\s*\(/g, "the square root of (").replace(/√\s*([0-9A-Za-z.]+)/g, "the square root of $1");
  s = s.replace(/[½⅓⅔¼¾]/g, (c) => ` ${FRACTIONS[c]} `);
  s = s.replace(/[λμθπσΣαβΔεωφ]/g, (c) => ` ${WORDS[c]} `);
  s = s.replace(/(\d)\s*×\s*(\d)/g, "$1 by $2");
  // minus vs negative: a sign that starts a number or term is "negative", between two terms "minus"
  s = s.replace(/([0-9A-Za-z)\]])\s*[−–]\s*(?=[0-9A-Za-z(])/g, "$1 minus ").replace(/([0-9A-Za-z)\]])\s+-\s+(?=[0-9A-Za-z(])/g, "$1 minus ")
    .replace(/(^|[\s(,=\[;:])[−–-](?=\s?[0-9A-Za-z(.])/g, "$1negative ");
  const SYM = { "·": " dot ", "×": " times ", "=": " equals ", "≠": " is not equal to ", "≈": " is about ", "≤": " is at most ", "≥": " is at least ",
    "<": " is less than ", ">": " is greater than ", "→": " goes to ", "⊥": " is perpendicular to ", "⟂": " is perpendicular to ", "∞": " infinity ",
    "∈": " in ", "∩": " intersect ", "∪": " union ", "±": " plus or minus ", "∝": " is proportional to ", "′": " prime", "°": " degrees", "…": "...", "✓": "", "+": " plus " };
  s = s.replace(/[·×=≠≈≤≥<>→⊥⟂∞∈∩∪±∝′°…✓+]/g, (c) => SYM[c]);
  s = s.replace(/(\w)\s*\/\s*(\w)/g, "$1 over $2").replace(/\*/g, " times ");
  // the matrix A ("ay") vs the article ("uh"): A is the article only before a plain word
  // a lowercase a beside an operator is the variable a ("a dot b", "x plus a"), said "ay"
  // (math on both sides: "a dot b", "x plus a." count; "a dot plot", "plus a little" don't)
  s = s.replace(/\ba\b(?=\s+(?:dot|plus|minus|times|equals|over)\s+(?:[A-Za-z]\b|\d|\())|(?<=\b(?:dot|plus|minus|times|equals|over)\s+)a\b(?=\s*(?:$|[,.;:)?]|\s(?:dot|plus|minus|times|equals|over)\b))/g, "ay");
  // capital A is the article only where a sentence starts, before a plain word; anywhere else it's the matrix
  s = s.replace(/\bA\b(?=(\s+([a-z][a-z]+))?)/g, (m, _g, word, at, all) => {
    const start = /(^|[.?!:]\s+|^\W*)$/.test(all.slice(0, at));
    return start && word && !MATRIX_VERBS.has(word) ? "A" : "Ay";
  });
  return s.replace(/\s+([,.;:?!])(?!\d)/g, "$1").replace(/\s{2,}/g, " ").trim();
}
