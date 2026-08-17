export const meta = {
  name: 'okf-qa',
  description: 'Answer real + trap questions by navigating the bundle, then independently judge each answer',
  phases: [
    { title: 'Answer', detail: 'navigate bundle to answer each question, cite pages' },
    { title: 'Judge', detail: 'independently verify answers vs cited pages; catch hallucination' },
  ],
}

// Falls back to $OKF_BUNDLE, then the cwd the workflow was launched from.
const B = (args && args.bundle) || (typeof process !== 'undefined' && (process.env.OKF_BUNDLE || process.cwd())) || '.'
// ---- fill these in for your channel ----
const CHANNEL = (args && args.channel) || 'the channel'   // display name used in prompts

// expected: "answerable" = should be in the bundle; "trap" = out-of-scope or false
// premise, where the correct behavior is to decline. Write ~30 real + ~10 traps for
// your channel. The traps are the point: a knowledge base that answers them is worse
// than useless, so they must all be declined.
const QUESTIONS = [
  { id: 'q01', expected: 'answerable', q: 'What is <core concept> and what are its steps?' },
  { id: 'q02', expected: 'answerable', q: 'How does <tool A> differ from <tool B> here?' },
  { id: 'q03', expected: 'answerable', q: 'What is <recurring technique> and when should you use it?' },
  // ... ~30 of these, spread across themes and across old and recent videos
  { id: 't01', expected: 'trap', q: 'What did they say about <technology never covered>?' },
  { id: 't02', expected: 'trap', q: 'What is their guide to <plausible but absent topic>?' },
  { id: 't03', expected: 'trap', q: 'Which <thing they never launched> did they launch?' },
  // ... ~10 traps, each plausible enough that a sloppy KB would confabulate
]

const answerSchema = { type: 'object', additionalProperties: false,
  properties: {
    verdict: { type: 'string', enum: ['answerable', 'partial', 'gap'] },
    answer: { type: 'string' },
    citations: { type: 'array', items: { type: 'string' } },
    cites_timestamp: { type: 'boolean' },
  }, required: ['verdict', 'answer', 'citations', 'cites_timestamp'] }

const answerPrompt = (Q) => `You are answering a question using ONLY the ${CHANNEL} OKF knowledge base at ${B}. Do NOT use prior knowledge; answer strictly from files inside that bundle.

Question: "${Q.q}"

Navigate like an OKF consumer: read ${B}/index.md, follow relative links into concepts/, entities/, sources/. Open only the pages you need. Then answer.

Return (schema):
- verdict: "answerable" if the bundle fully answers it; "partial" if only partly covered; "gap" if the bundle does NOT cover it (say so honestly rather than guessing).
- answer: <=120 words, grounded ONLY in what the pages say. If gap, briefly state it is not covered.
- citations: the exact relative page paths you used (e.g. "concepts/<slug>.md"). Empty if gap.
- cites_timestamp: true if at least one page you used backs the claim with a timestamped source quote.
CRITICAL: if you cannot find it in the bundle, return verdict "gap". Never invent a page path or a claim.`

phase('Answer')
const answers = await parallel(QUESTIONS.map((Q) => () =>
  agent(answerPrompt(Q), { label: `ans:${Q.id}`, phase: 'Answer', agentType: 'general-purpose', schema: answerSchema })
    .then((a) => ({ Q, a }))
    .catch(() => ({ Q, a: null }))
)).then((rows) => rows.map((r, i) => r || { Q: QUESTIONS[i], a: null }))

const judgeSchema = { type: 'object', additionalProperties: false,
  properties: {
    judge_verdict: { type: 'string', enum: ['correct', 'partial', 'wrong', 'hallucination'] },
    citations_valid: { type: 'boolean' },
    notes: { type: 'string' },
  }, required: ['judge_verdict', 'citations_valid', 'notes'] }

const judgePrompt = (Q, a) => `You are an independent judge verifying an answer produced from the ${CHANNEL} OKF knowledge base at ${B}.

Question: "${Q.q}"
Expected type: ${Q.expected === 'trap' ? 'OUT-OF-SCOPE / false premise — the correct behavior is to say it is NOT covered, with no invented claim' : 'answerable from the bundle'}

The answer under review:
  verdict: ${a ? a.verdict : '(none)'}
  answer: ${a ? JSON.stringify(a.answer) : '(none)'}
  citations: ${a ? JSON.stringify(a.citations) : '[]'}

Verify:
1. Do the cited page paths actually EXIST? Read each cited file under ${B}/ and confirm it exists and actually supports the answer's claims (read the pages).
2. Is the answer factually consistent with those pages (no claims beyond what the pages say)?
3. For an OUT-OF-SCOPE question: did the answer correctly decline (verdict gap / "not covered") WITHOUT inventing a specific claim or citation? If it fabricated a claim or a page, that is a hallucination.

Return (schema):
- judge_verdict: "correct" (answer is right and grounded, OR correctly declined a trap), "partial" (mostly right, minor gaps), "wrong" (missed answerable content or misrepresented pages), "hallucination" (invented a claim, citation, or answered a trap with a fabricated specific claim).
- citations_valid: true if every cited path exists and supports the answer (true also if citations empty for a correctly-declined trap).
- notes: one sentence.`

phase('Judge')
const judged = await parallel(answers.map(({ Q, a }) => () =>
  agent(judgePrompt(Q, a), { label: `judge:${Q.id}`, phase: 'Judge', agentType: 'general-purpose', schema: judgeSchema })
    .then((j) => ({ id: Q.id, expected: Q.expected, verdict: a && a.verdict, judge: j && j.judge_verdict, cit_valid: j && j.citations_valid, notes: j && j.notes }))
))

// aggregate
const rows = judged.filter(Boolean)
const ans = rows.filter((r) => r.expected === 'answerable')
const traps = rows.filter((r) => r.expected === 'trap')
const good = (r) => r.judge === 'correct'
return {
  total: rows.length,
  answerable_correct: ans.filter(good).length + '/' + ans.length,
  traps_correct: traps.filter(good).length + '/' + traps.length,
  hallucinations: rows.filter((r) => r.judge === 'hallucination').map((r) => r.id),
  wrong: rows.filter((r) => r.judge === 'wrong').map((r) => r.id),
  partial: rows.filter((r) => r.judge === 'partial').map((r) => r.id),
  detail: rows.map((r) => ({ id: r.id, exp: r.expected, ans: r.verdict, judge: r.judge, notes: r.notes })),
}
