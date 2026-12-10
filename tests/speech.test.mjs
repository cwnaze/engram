// Math-to-speech for question text (web/speech.js). Run: node tests/speech.test.mjs
import assert from "node:assert/strict";
import { toSpeech } from "../web/speech.js";

const cases = [
  ["Compute Aw. Is Aw = cw?", "Compute Ay w. Is Ay w equals c w?"],                       // two variables, not "aww"
  ["find ax + by and ax = by.", "find ay x plus b y and ay x equals b y."],               // "ax", "by" in math are products
  ["Let a1 = (1, 1, 1) and a₂ = (0, 1, 2).", "Let ay 1 equals (1, 1, 1) and ay 2 equals (0, 1, 2)."],
  ["A matrix is square. A has two eigenvalues.", "A matrix is square. Ay has two eigenvalues."],
  ["the point of Col A closest to b", "the point of the column space of Ay closest to b"],
  ["Expand (4 − λ)(3 − λ) − 2.", "Expand (4 minus lambda) (3 minus lambda) minus 2."],
  ["u − w = (−2, 4)", "u minus w equals (negative 2, 4)"],
  ["A = [[1, 2], [2, −1]]", "Ay equals the matrix with rows 1, 2; and 2, negative 1"],
  ["So Aᵀ(b − Ax̂) = 0.", "So Ay transpose (b minus Ay x hat) equals 0."],
  ["P⁻¹ and λ² and e^(3t)", "P inverse and lambda squared and e to the 3 t"],
  ["T reflects ℝ² across the x₁-axis.", "T reflects R 2 across the x 1-axis."],
  ["‖y − ŷ‖ ≈ 2.45", "the length of y minus y hat is about 2.45"],
  ["U is 6×3.", "U is 6 by 3."],
  ["Av_i = λ_i v_i", "Ay v sub i equals lambda sub i v sub i"],
  ["(λ − 1)(λ − ?)", "( lambda minus 1) ( lambda minus what?)"],
  ["Nonzero + orthogonal ⇒ independent.", "Nonzero plus orthogonal, so independent."],
  // LaTeX written for the page
  ["$A = \\begin{bmatrix} 1 & 2 \\\\ 2 & -1 \\end{bmatrix}$", "Ay equals the matrix with rows 1, 2; and 2, negative 1"],
  ["Is $A^{\\top} A = cI$?", "Is Ay transpose Ay equals c I?"],
  ["$\\|u - w\\| = \\sqrt{36} = 6$", "the length of u minus w equals the square root of (36) equals 6"],
  ["$(A - \\lambda I)\\mathbf{x} = \\mathbf{0}$", "(Ay minus lambda I) x equals 0"],
  ["$A\\mathbf x = \\lambda\\mathbf x$, $\\mathbf x \\ne \\mathbf 0$", "Ay x equals lambda x, x is not equal to 0"],  // unbraced: not "mathbf x"
  ["$\\hat y = \\hat x$", "y hat equals x hat"],
  ["$\\hat{x} = (A^T A)^{-1} A^T b$", "x hat equals (Ay transpose Ay) inverse Ay transpose b"],
  ["$v_1 \\cdot v_2 = 0$ in $\\mathbb{R}^3$", "v 1 dot v 2 equals 0 in R 3"],
  ["$\\dfrac{1}{3}$ of $\\operatorname{Col} A$", "1 over 3 of the column space of Ay"],
  ["Why is $\\mathbf{v}_2 = \\mathbf{x}_2 - \\operatorname{proj}_{\\mathbf{v}_1} \\mathbf{x}_2$ orthogonal?", "Why is v 2 equals x 2 minus the projection of x 2 onto v 1 orthogonal?"],
  ["$\\hat{\\mathbf{y}}$ and $c_1\\mathbf{u}_1$", "y hat and c 1 u 1"],
  ["$AP = \\begin{bmatrix} A\\mathbf{v}_1 & A\\mathbf{v}_2 \\end{bmatrix}$", "AP equals the matrix with columns Ay v 1, Ay v 2"],
  ["$A^k\\mathbf{v}_i = \\lambda_i^k\\mathbf{v}_i$", "Ay to the k v sub i equals lambda sub i to the k v sub i"],
  ["$\\mathbf{x}_k - \\operatorname{proj}_{W_{k-1}} \\mathbf{x}_k$", "x sub k minus the projection of x sub k onto W sub k minus 1"],
  // prose stays prose
  ["This is a dot plot, plus a little more.", "This is a dot plot, plus a little more."],
  ["A self-adjoint T-shirt: a well-known up-to-date result.", "A self-adjoint T-shirt: a well-known up-to-date result."],
  ["We write it as x = 2 or as y; do so by hand.", "We write it as x equals 2 or as y; do so by hand."],
  ["Gram–Schmidt", "Gram Schmidt"],
  // partials are "sub" a letter; vectors in angle brackets are read as vectors, not "langle"
  ["Is $P_y = Q_x$?", "Is P sub y equals Q sub x?"],
  ["$q_y$ and $f_{xy}$", "q sub y and f sub x y"],
  ["$\\mathbf{F} = \\langle 2x, -y, 3 \\rangle$", "F equals the vector 2 x, negative y, 3"],
  ["F = ⟨P, Q⟩", "F equals the vector P, Q"],
  // already called a vector: said once, not "the vector the vector"
  ["the vector ⟨1, 2⟩ points right", "the vector 1, 2 points right"],
  ["the vector $\\langle 3, 4 \\rangle$", "the vector 3, 4"],
  ["The vectors $\\langle 2, 6\\rangle$ and $\\langle 3, -1\\rangle$ are drawn.", "The vectors 2, 6 and 3, negative 1 are drawn."],
  // a new sentence names the next one again
  ["That is a vector. Now take ⟨1, 0⟩.", "That is a vector. Now take the vector 1, 0."],
  // calculus and transforms read as phrases, not command names ("int 0 to the t", "mathscrL", "nabla f")
  ["$\\int_0^t e^{t-v}\\,e^{2v}\\,dv$", "the integral from 0 to t of e to the t minus v e to the 2 v d v"],
  ["$\\int_C \\vec F\\cdot d\\vec r$", "the integral over C of F dot d r"],
  ["$\\oint_C P\\,dx + Q\\,dy$", "the integral around C of P d x plus Q d y"],
  ["$\\mathcal{L}^{-1}\\{\\frac{1}{s-2}\\}$", "the inverse Laplace transform of 1 over (s minus 2)"],
  ["$e^{-(t-v)}$", "e to the negative (t minus v)"],
  ["$\\log_2 n + 1$", "log base 2 of n plus 1"],
  ["$[2z + z^2]_0^2 = 8$", "(2 z plus z squared) evaluated from 0 to 2 equals 8"],
  ["$\\nabla\\cdot\\vec F = 0$", "the divergence of F equals 0"],
  ["$\\sum_{k=1}^{n} k$", "the sum from k equals 1 to n of k"],
  ["$1 \\le \\dim E_\\lambda$", "1 is at most the dimension of E sub lambda"],
  ["$\\langle 3\\cos u,\\ 3\\sin u,\\ v\\rangle$", "the vector 3 cosine u, 3 sine u, v"],
  // TeX's unbraced shorthand for a digit fraction
  ["$f=\\tfrac12x^2$", "f equals 1 over 2 x squared"],
];
let failed = 0;
for (const [input, want] of cases) {
  try { assert.equal(toSpeech(input), want); }
  catch { failed++; console.error(`✗ ${input}\n    got:  ${toSpeech(input)}\n    want: ${want}`); }
}
if (failed) { console.error(`${failed} of ${cases.length} failed`); process.exit(1); }
console.log(`speech: ${cases.length} cases ok`);
