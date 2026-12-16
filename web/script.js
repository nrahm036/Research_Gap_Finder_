// Research Gap Finder page: the crew works on your question; saved searches in the sidebar; a report on request.
// Read top to bottom: helpers -> the crew -> the book -> the bookshelf (sidebar) -> views -> report -> start.

// ---------- 1. Helpers ----------
const $ = id => document.getElementById(id);
const SAFE = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'};
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => SAFE[c]);
const endLabel = s => `${s.stopped ? 'Stopped after' : s.error ? 'Ended after' : 'Finished in'} ${clock(s.seconds || 0)}`;
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : /(s|sh|ch|x)$/.test(word) ? 'es' : 's'}`;
const clock = s => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
const store = {  // remembers small page preferences only (never research content)
  get(key) { try { return localStorage.getItem(key); } catch { return null; } },
  set(key, value) { try { localStorage.setItem(key, value); } catch { /* private mode */ } },
};
const CHEVRON = '<svg class="chev" viewBox="0 0 16 16" aria-hidden="true"><path d="M6 3l5 5-5 5" fill="none" stroke="currentColor" stroke-width="2"/></svg>';

const GAP_TYPES = {
  conflict_between_papers: 'Papers disagree',
  inferred_across_papers: 'Weakness the papers share',
  stated_by_authors: 'Stated by the authors',
};
const COVERS = {addressed: 'Addresses the question', partially_addressed: 'Partly addresses it', not_addressed: 'Does not address it'};
const COVERAGE = {addressed: 'addressed', partially_addressed: 'partly addressed', unaddressed: 'not addressed'};
const STRENGTH = {high: 0, medium: 1, low: 2};

// "How to read this page": a key on the Gaps and Papers pages. Each line shows the real element next to its meaning.
function keyRows(page) {
  const row = (sample, meaning) => `<div class="key-row"><div class="key-sample">${sample}</div><div>${meaning}</div></div>`;
  const rows = page === 'gaps' ? [
    row('<span class="gnum">1</span> <b>The gap</b>', 'What is still unsolved, written by the Comparison & Gap Analysis agent. Still-open gaps come first.'),
    row('<span class="tag open">Still open</span>', 'The References & Verification agent searched arXiv and Semantic Scholar for other papers, and none seems to solve this gap.'),
    row('<span class="tag maybe">Possibly addressed</span>', 'Another paper may already solve it. Its link is in the orange box under the gap.'),
    row('<span class="tag">Stated by the authors</span> <span class="tag">medium confidence</span>', 'Grey tags: what kind of gap it is, and how sure the Comparison & Gap Analysis agent is. Hover a tag for more.'),
    row('<div class="quote"><p>“Exact words”</p></div>', 'A quote copied word for word from the paper, as evidence for the gap.'),
    row('<span class="key-grey">P1: Paper title (2024)</span>', 'Which paper the quote comes from. P1, P2… are the numbers on page 3.'),
    row('<span class="key-red">Not found in this paper</span>', 'The References & Verification agent could not find this quote in the paper. Do not cite it.'),
    row('<span class="check">Still open: …</span>', 'The References & Verification agent’s check: how many other papers it read for this gap.'),
  ] : [
    row('<span class="cov addressed">Addresses the question</span>', 'The paper studies your question directly.'),
    row('<span class="cov partially_addressed">Partly addresses it</span>', 'The paper covers part of your question.'),
    row('<span class="cov not_addressed">Does not address it</span>', 'Related, but it does not study your question.'),
    row('<span class="pub">published (DOI)</span>', 'Published in a journal or conference; the link opens the published version.'),
    row('<span class="pre">preprint</span>', 'Only on arXiv, so it may not be peer-reviewed yet.'),
    row('<span class="key-grey">Full paper read / Abstract only</span>', 'Whether the Paper Searching & Indexing agent could read the whole paper, or only its summary.'),
  ];
  return `<div class="key-rows">${rows.join('')}</div>`;
}
const keyButton = page => `<button type="button" class="key-btn" data-key="${page}" aria-haspopup="dialog">How to read this page</button>`;
document.addEventListener('click', event => {  // open the key for this page in a pop-up
  const button = event.target.closest('.key-btn');
  if (!button) return;
  $('key-body').innerHTML = keyRows(button.dataset.key);
  $('key-dialog').showModal();
});
['key-dialog', 'help'].forEach(id => $(id).addEventListener('click', event => {  // a click outside the pop-up closes it
  if (event.target === $(id)) $(id).close();
}));
const CHECK_ORDER = {still_open: 0, possibly_addressed: 1};

// ---------- 2. The crew: one pixel toy per agent ----------
const CREW = [
  {key: 'mira', name: 'Research Manager', role: 'Coordinator', intro: 'Decides who works next', color: '#4C5FD5', agent: null,
   about: 'Plans the search and decides which agent works next.'},
  {key: 'scout', name: 'Paper Searching & Indexing', role: 'Agent 1', intro: 'Searches arXiv and reads the full text', color: '#11807F', agent: 'agent_1',
   about: 'Searches arXiv and reads the relevant papers.'},
  {key: 'sage', name: 'Comparison & Gap Analysis', role: 'Agent 2', intro: 'Compares the papers, quotes every gap', color: '#C98A00', agent: 'agent_2',
   about: 'Compares the papers and lists what is still unsolved, with quotes.'},
  {key: 'vera', name: 'References & Verification', role: 'Agent 3', intro: 'Checks quotes, looks for newer papers', color: '#B83C70', agent: 'agent_3',
   about: 'Checks every quote and looks for papers that may already solve a gap.'},
];
const BODY = [
  '....KKKK....', '..KKBBBBKK..', '.KBBLLBBBBK.', '.KBLWBBBBBK.', 'KBBBBBBBBBBK', 'KBBWEBBWEBBK',
  'KBBBBBBBBBBK', 'KBBBBKKBBBBK', '.KBBBBBBBBK.', '..KKBBBBKK..', '...KB..BK...', '...KK..KK...',
];
const EXTRAS = {  // what makes each toy recognisable: [x, y, colour key]
  mira: [[0, 4, 'A'], [0, 5, 'A'], [1, 3, 'A'], [11, 4, 'A'], [11, 5, 'A'], [10, 3, 'A'], [2, 2, 'A'], [9, 2, 'A'],
         [3, 1, 'A'], [8, 1, 'A'], [4, 0, 'A'], [5, 0, 'A'], [6, 0, 'A'], [7, 0, 'A'], [1, 6, 'A'], [2, 7, 'A'], [3, 7, 'D']],
  scout: [...[2, 3, 4, 5, 6, 7, 8, 9].map(x => [x, 0, 'A']), ...[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map(x => [x, 1, 'A']),
          ...[0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11].map(x => [x, 2, 'D']), [4, 1, 'D'], [5, 1, 'D']],
  sage: [[2, 4, 'G'], [3, 4, 'G'], [4, 4, 'G'], [5, 4, 'G'], [6, 4, 'G'], [7, 4, 'G'], [8, 4, 'G'], [9, 4, 'G'],
         [2, 5, 'G'], [5, 5, 'G'], [6, 5, 'G'], [9, 5, 'G'], [2, 6, 'G'], [3, 6, 'G'], [4, 6, 'G'], [7, 6, 'G'], [8, 6, 'G'], [9, 6, 'G']],
  vera: [...[2, 3, 4, 5, 6, 7, 8, 9].map(x => [x, 5, 'V']), [4, 5, 'C'], [7, 5, 'C'], [5, 8, 'W'], [6, 9, 'W'], [7, 8, 'W'], [8, 7, 'W']],
};
function mix(hex, amount) {  // lighter shade of a colour, for the toy's glossy highlight
  const n = parseInt(hex.slice(1), 16);
  const ch = s => Math.round(((n >> s) & 255) + (255 - ((n >> s) & 255)) * amount);
  return `rgb(${ch(16)},${ch(8)},${ch(0)})`;
}
function darker(hex) {
  const n = parseInt(hex.slice(1), 16);
  const ch = s => Math.round(((n >> s) & 255) * 0.55);
  return `rgb(${ch(16)},${ch(8)},${ch(0)})`;
}
function toy(member, cls = 'avatar') {
  const grid = BODY.map(row => row.split(''));
  for (const [x, y, c] of EXTRAS[member.key]) grid[y][x] = c;
  const colors = {K: '#1B2A4A', E: '#1B2A4A', G: '#1B2A4A', W: '#FFFFFF', B: member.color, L: mix(member.color, 0.45),
                  A: '#F2C14E', D: '#9C7424', V: darker(member.color), C: '#9FF3E9'};
  let rects = '';
  grid.forEach((row, y) => row.forEach((c, x) => {
    if (c !== '.') rects += `<rect x="${x}" y="${y}" width="1.02" height="1.02" fill="${colors[c]}"/>`;
  }));
  return `<svg class="${cls}" viewBox="0 0 12 12" shape-rendering="crispEdges" role="img" aria-label="${esc(member.name)}">${rects}</svg>`;
}

const CHAPTERS = [
  {label: 'Find papers', member: 'scout', agent: 'agent_1'},
  {label: 'Compare and find gaps', member: 'sage', agent: 'agent_2'},
  {label: 'Check every quote', member: 'vera', agent: 'agent_3'},
  {label: 'Create your report', member: null, agent: null},
];

// Who is working now, from the last step of the log.
// The log is written for developers; the page tells the same story in plain words.
// Each rule: [pattern, who is speaking, plain sentence]. The raw log stays in the Steps tab.
const PLAIN = [
  [/^\[Python\] (dynamic|static) mode/, 'mira', () => 'Reading your question and planning the search'],
  [/^\[Manager\] (.*)/, 'mira', m => m[1]],
  [/^\[Agent 1\] searched arXiv for "(.*)": (\d+) new papers?/, 'scout', m => `Searched arXiv for \u201c${m[1]}\u201d and found ${plural(+m[2], 'new paper')}`],
  [/^\[Agent 1\] dropped P\d+: (.*)/, 'scout', m => `Set aside a paper: ${m[1]}`],
  [/^\[Agent 1\] read the full text of P\d+: (.*)/, 'scout', m => `Read a paper in full (${m[1]})`],
  [/^\[Agent 1\] could not download P\d+/, 'scout', () => 'Could not open one paper in full, so only its abstract will be used'],
  [/^\[Python\] kept (\d+) papers/, 'scout', m => `Kept the ${m[1]} strongest papers`],
  [/^\[Python\] Agent 1 is done: (\d+) papers?, (\d+) with full text/, 'scout', m => `Finished: ${plural(+m[1], 'paper')}, ${m[2]} read in full`],
  [/^\[Agent 2\] read the (\w+) of P\d+: (.*)/, 'sage', m => `Reading the ${m[1]} section of a paper${m[2] === 'ok' ? '' : ` (${m[2]})`}`],
  [/^\[Agent 2\] searched all papers for (.*): (\d+) sentences?/, 'sage', m => `Looked for \u201c${m[1]}\u201d across all the papers (${plural(+m[2], 'match')})`],
  [/^\[Agent 2\] used Code Interpreter/, 'sage', () => 'Counting across the papers with a small calculation'],
  [/^\[Python\] Agent 2's report passed the checks: (\d+) gaps?/, 'sage', m => `Draft passed the checks: ${plural(+m[1], 'gap')}`],
  [/^\[Python\] Agent 2's report broke a rule/, 'sage', () => 'Draft missed a rule, so the Comparison & Gap Analysis agent is fixing it'],
  [/^\[Agent 3\] checked (\d+) quotes?: (\d+) not found/, 'vera', m => `Checked ${plural(+m[1], 'quote')} word for word${+m[2] ? ` (${m[2]} not found)` : ''}`],
  [/^\[Agent 3\] gap check for Gap (\d+): (\d+) other papers?/, 'vera', m => `Searched for other papers that may solve gap ${m[1]} (${m[2]} read)`],
  [/^\[Agent 3\] built the references/, 'vera', () => 'Wrote the references from the paper records'],
  [/^\[Python\] rechecked all (\d+) quotes/, 'vera', m => `Double-checked all ${plural(+m[1], 'quote')}`],
  [/^\[Python\] (\d+) of (\d+) gaps? still open/, 'vera', m => `${m[1]} of ${m[2]} gaps are still open`],
  [/^\[Python\] Agent 3's verdict: accept/, 'vera', () => 'Accepted the draft: every quote was found'],
  [/^\[Python\] Agent 3's verdict: revise/, 'vera', () => 'Asked the Comparison & Gap Analysis agent to fix the draft'],
  [/^\[Python\] Agent 3 said revise/, 'mira', () => 'Sending the draft back to the Comparison & Gap Analysis agent'],
  [/^\[Python\] Agent 3 skipped the gap check for Gap (\d+)/, 'vera', m => `Going back to check gap ${m[1]}`],
  [/^\[Python\] the manager did not verify/, 'mira', () => 'Making sure the References & Verification agent checks the draft'],
  [/^\[Python\] the manager used all/, 'mira', () => 'Reached the step limit and is wrapping up'],
  [/^\[Python\] stopped by the user/, 'mira', () => 'Stopped, as you asked'],
  [/^\[Python\] arXiv is busy, trying again in (\d+) seconds/, 'scout', m => `arXiv is busy, trying again in ${m[1]} seconds`],
  [/^\[Python\] arXiv refused the search/, 'scout', () => 'arXiv refused the search (it is busy)'],
];
const stepTime = (status, i) => (status.step_times || [])[i] || '';  // searches saved before times existed have none
const WHO = {'Agent 1': 'scout', 'Agent 2': 'sage', 'Agent 3': 'vera', Manager: 'mira', Python: 'mira'};
function plainStep(step) {
  for (const [pattern, who, say] of PLAIN) {
    const m = step.match(pattern);
    if (m) return {who, text: say(m)};
  }
  const m = step.match(/^\[([^\]]+)\]\s*(.*)$/);  // anything new: keep the words, hide the system names
  return {who: m ? WHO[m[1]] || 'mira' : 'mira', text: (m ? m[2] : step)};
}

function activeMember(status) {
  if (!status || !status.started || status.done) return null;
  return status.steps.length ? plainStep(status.steps[status.steps.length - 1]).who : 'mira';
}

function memberState(member, status) {
  if (!status) return {cls: '', text: member.intro};
  const active = activeMember(status);
  const runs = status.runs || {};
  if (active === member.key) {
    const last = status.steps.length ? plainStep(status.steps[status.steps.length - 1]).text : 'Reading your question';
    return {cls: 'working', text: shorten(last, 90)};
  }
  const report = status.gap_report, verdict = status.verification;
  if (member.key === 'mira') {
    if (status.stopped) return {cls: '', text: 'Stopped, as you asked'};
    if (status.error) return {cls: '', text: 'Could not finish'};
    if (status.done) return {cls: 'done', text: `Finished in ${clock(status.seconds || 0)}`};
    return {cls: '', text: 'Waiting for the agents'};
  }
  if (!runs[member.agent]) return {cls: '', text: !status.done ? 'Waiting' : status.stopped ? 'Stopped before this step'
    : status.error ? 'Not reached' : 'Not needed for this question'};
  if (member.key === 'scout') {
    const full = status.papers.filter(p => p.availability === 'full_text').length;
    return {cls: 'done', text: status.papers.length ? `Kept ${plural(status.papers.length, 'paper')}, ${full} with full text` : 'No papers found'};
  }
  if (member.key === 'sage') {
    if (!report) return {cls: 'done', text: 'Report did not pass the checks'};
    const again = runs.agent_2 > 1 ? `, revised ${runs.agent_2 - 1}x` : '';
    return {cls: 'done', text: `Found ${plural(report.gaps.length, 'gap')}${again}`};
  }
  if (!verdict) return {cls: 'done', text: 'Check not finished'};
  const open = verdict.gap_checks.filter(c => c.status === 'still_open').length;
  return {cls: 'done', text: verdict.verdict === 'accept' ? `All quotes found; ${open} still open`
                                                          : `Some quotes not found; ${open} still open`};
}

const shorten = (text, n) => (text.length > n ? text.slice(0, n - 1) + '…' : text);

// ---------- 2b. The book: a closed hardcover for a new question, an open book for a search ----------
let shownRun = null;  // the run the open book shows now
// bookbinding cloths, each with a text colour that reads on it (4.5:1 or more)
const SPINES = [['#A8432F', '#fff'], ['#2F6B4F', '#fff'], ['#EFE4C8', '#3B271A'], ['#D9A441', '#2A1B05'], ['#2B7471', '#fff'], ['#A9541F', '#fff'], ['#7A8C3A', '#fff']];

function sortedGaps(status) {
  const report = status.gap_report, verdict = status.verification;
  if (!report) return [];
  const checks = Object.fromEntries((verdict ? verdict.gap_checks : []).map(c => [c.gap_number, c]));
  const rank = n => CHECK_ORDER[(checks[n] || {}).status] ?? 2;
  return report.gaps.map((gap, i) => ({...gap, number: i + 1, check: checks[i + 1]}))
    .sort((a, b) => rank(a.number) - rank(b.number) || STRENGTH[a.confidence] - STRENGTH[b.confidence]);
}

function volumeNumber(status) {  // like an issue number, saved with the book so it never changes
  if (status && status.number) return status.number;
  const saved = status && status.id ? savedRuns.find(r => r.id === status.id) : null;
  if (saved && saved.number) return saved.number;
  return Math.max(0, ...savedRuns.map(r => r.number || 0)) + 1;
}

function typicalTime() {  // from this computer's own saved searches
  const times = savedRuns.filter(r => r.gaps && r.seconds > 20).map(r => r.seconds);
  if (times.length < 2) return 'A search usually takes a few minutes.';
  const minutes = Math.max(1, Math.round(times.reduce((a, b) => a + b, 0) / times.length / 60));
  return `Searches on this computer take about ${plural(minutes, 'minute')}.`;
}

function coverHtml(question, status) {
  const empty = !question.trim();
  return `<div class="cover-top"><span>Research Gap Finder</span><span>No. ${volumeNumber(status)}</span></div>
    <p class="cover-title${empty ? ' empty' : ''}">${empty ? 'Your question becomes the title of this book.' : esc(question)}</p>
    <div class="cover-crew">${CREW.map(m => toy(m, '')).join('')}</div>
    <div class="cover-foot">Written by the four agents from real arXiv papers</div>`;
}

function ribbonsHtml(status) {
  const active = activeMember(status);
  const reportReady = status && status.done && status.gap_report;
  return CHAPTERS.map(ch => {
    const member = CREW.find(m => m.key === ch.member);
    let cls = '';
    if (ch.member && status) cls = active === ch.member ? 'active' : status.runs && status.runs[ch.agent] ? 'done' : '';
    if (!ch.member && reportReady) cls = reportMade.has(status.id) ? 'done' : '';
    return `<span class="ribbon ${cls}" style="--c:${member ? member.color : '#D9D9D9'}"></span>`;
  }).join('');
}

const runningHead = (left, right) => `<header class="rh"><span>${left}</span><span>${right}</span></header>`;

function agentBoxes(status) {  // one box per agent, as on the Lab 4 page: waiting, working or done
  return `<div class="agents">${CREW.slice(1).map(member => {
    const state = memberState(member, status);
    const cls = state.cls === 'working' ? 'running' : state.cls === 'done' ? 'done' : 'idle';
    return `<div class="agent ${cls}"><span class="an">${cls === 'done' ? 'Done ✓' : cls === 'running' ? 'Working now' : 'Not started'}</span>
      <b>${esc(member.name)}</b>${esc(state.text)}</div>`;
  }).join('')}</div>
  <p class="coord">${esc(CREW[0].name)}: ${esc(memberState(CREW[0], status).text)}</p>`;
}

function leftPageHtml(status) {  // page 1, the overview: progress, verdict, list of gaps
  const report = status.gap_report, verdict = status.verification;
  const stat = (number, label) => `<div class="stat"><b>${number}</b><span>${label}</span></div>`;
  let html = status.done && report ? `<div class="stats">${stat(report.gaps.length, 'Research gaps found')}${stat(status.papers.length, 'Papers compared')}
    ${stat(verdict ? verdict.gap_checks.filter(c => c.status === 'still_open').length : '?', 'Still open after a wider search')}</div>` : '';
  html += `<h3>Progress</h3>${agentBoxes(status)}`;
  if (status.done && report) {
    const open = verdict ? verdict.gap_checks.filter(c => c.status === 'still_open').length : 0;
    const kind = !verdict ? 'none' : verdict.verdict === 'accept' ? 'ok' : 'partial';
    const heading = {ok: 'Quotes verified: every quote was found in its paper', partial: 'Not fully verified: some quotes could not be found',
                     none: 'Not verified: the check did not finish'}[kind];
    html += `<div class="verdict ${kind === 'ok' ? '' : kind}"><span class="seal" aria-hidden="true">${kind === 'ok' ? '✓' : '!'}</span>
      <div><b>${heading}</b><p>${plural(report.gaps.length, 'gap')} in ${plural(status.papers.length, 'paper')}, ${open} still open after a wider search.
      Whether each gap matters is the agents' judgment, so read its quotes before citing it.</p></div></div>`;
    html += `<h3>Gaps found <span class="h-note">Click one to open it on page 2</span></h3><ol class="toc">${sortedGaps(status).map((g, i) => {
      const [cls, label] = !g.check || g.check.status === 'not_checked' ? ['', 'Not checked']
        : g.check.status === 'still_open' ? ['open', 'Still open'] : ['maybe', 'Possibly addressed'];
      return `<li><button type="button" data-goto="${i}"><span class="tn">${i + 1}</span><span class="tt">${esc(shorten(g.description, 110))}</span><span class="tag ${cls}">${label}</span></button></li>`;
    }).join('')}</ol>`;
  }
  return html;
}

// While a search runs: the four toys in a row (the one working hops), then their steps as a chat.
function crewStageHtml(status) {
  const active = activeMember(status);
  return `<div class="crew-stage" aria-hidden="true">${CREW.map(m =>
    `<div class="m ${m.key === active ? 'on' : ''}" style="--c:${m.color}"><span class="say"><i></i><i></i><i></i></span>${toy(m, '')}<span>${esc(m.role)}</span></div>`
  ).join('')}</div>`;
}

let chatSeen = {question: null, steps: 0};  // so only messages that are new since the last draw pop in
function chatHtml(status) {
  if (chatSeen.question !== status.question || chatSeen.steps > status.steps.length) chatSeen = {question: status.question, steps: 0};
  const said = status.steps.map(plainStep);
  const message = (who, body, cls, time = '') => {
    const m = CREW.find(c => c.key === who);
    return `<li class="msg ${who} ${cls}" style="--c:${m.color}">${toy(m, '')}<div><span class="who">${esc(m.name)} <time>${esc(time)}</time></span><span class="bubble">${body}</span></div></li>`;
  };
  const rows = said.map((step, i) => message(step.who, esc(step.text),
    `${i >= chatSeen.steps ? 'pop' : ''}`, stepTime(status, i)));
  chatSeen.steps = said.length;
  const active = activeMember(status);
  if (active) rows.push(message(active, '<i></i><i></i><i></i>', `typing ${said.length && said[said.length - 1].who === active ? 'cont' : ''}`));
  return `<ol class="chat">${rows.join('')}</ol>`;
}

let currentTab = 'overview';  // which page is shown

function rightPageHtml(status) {  // the crew writing; then, by tab: gaps, papers, sources, steps
  const title = esc(shorten(status.question, 60));
  if (!status.done) {
    return `<div class="live-card">${leftPageHtml(status)}${crewStageHtml(status)}</div>
      <div class="live-card"><h3>Steps so far</h3><p class="sub"><span data-clock>${clock(status.seconds || 0)}</span> so far. ${esc(typicalTime())} You can open a saved search while you wait.</p>
        <div class="chat-scroll" tabindex="0" role="region" aria-label="Steps so far">${chatHtml(status)}</div></div>`;
  }
  if (!status.gap_report) return leftPageHtml(status) + stoppedHtml(status);
  if (currentTab === 'overview') return leftPageHtml(status);
  const report = status.gap_report, verdict = status.verification;
  if (currentTab === 'papers') {
    return `<div class="page-title"><h2>The papers</h2>${keyButton('papers')}</div><p class="sub">Found on arXiv by the Paper Searching & Indexing agent, oldest first, with what each one covers.</p>${papersHtml(status.papers, report.papers)}`;
  }
  if (currentTab === 'sources') {
    return `<h2>Notes &amp; references</h2><p class="sub">What could not be read, what was ignored, and the references.</p>
      <h3>Missing data <span class="badge">${report.missing_data.length}</span></h3>
      <p class="hint">Papers that could not be read in full. Their limitations were not guessed.</p>${listHtml(report.missing_data, 'Nothing missing.')}
      <h3>Security flags <span class="badge">${report.security_flags.length}</span></h3>
      <p class="hint">Sentences inside papers that tried to give the agents orders. They were ignored.</p>${listHtml(report.security_flags, 'None found.')}
      <h3>References <span class="badge">${verdict ? verdict.references.length : 0}</span></h3>
      <p class="hint">Built by the References & Verification agent from the arXiv records, not written by the AI.</p>${listHtml(verdict ? verdict.references : [], 'None yet.')}`;
  }
  if (currentTab === 'steps') {
    return `<h2>Every step</h2><p class="sub">What the agents did, in order. Use it to see how each result was reached.</p>
      <ol class="steps">${status.steps.map((s, i) => {
        const step = plainStep(s);
        return `<li title="${esc(s)}"><time>${esc(stepTime(status, i))}</time> <b>${esc(CREW.find(m => m.key === step.who).name)}:</b> ${esc(step.text)}</li>`;
      }).join('')}</ol>`;
  }
  const gaps = sortedGaps(status);
  const open = gaps.filter(g => g.check && g.check.status === 'still_open').length;
  const byId = Object.fromEntries(status.papers.map(p => [p.paper_id, p]));
  const wrong = new Set((verdict ? verdict.unverified_quotes : []).map(q => `${q.paper_id}|${q.quote}`));
  const body = gaps.map((gap, i) => {
    const check = gap.check;
    const quotes = gap.evidence.map(e => quoteHtml(e, byId, wrong)).join(gap.type === 'conflict_between_papers' ? '<p class="vs">versus</p>' : '');
    return `<section class="gap" id="gap-${i}"><div class="gap-head"><span class="gnum">${i + 1}</span><div><h4>${esc(gap.description)}</h4>
      <div class="tags">${tagsHtml(gap)}</div></div></div>
      <div class="gap-body">${quotes}${checkHtml(check)}</div></section>`;
  }).join('');
  return `<div class="page-title"><h2>The gaps</h2>${keyButton('gaps')}</div><p class="sub">${plural(gaps.length, 'gap')}, ${open} still open. Still-open gaps come first, then the strongest evidence.</p>${body}`;
}

const TAG_HELP = {
  open: 'The References & Verification agent searched arXiv and Semantic Scholar for other papers, and none seems to solve this gap.',
  maybe: 'Another paper may already solve this gap. Its link is below so you can check.',
  none: 'The References & Verification agent could not search for other papers on this gap.',
  stated_by_authors: 'The authors of a paper say this themselves, usually in their limitations.',
  inferred_across_papers: 'Several papers share this weakness; the Comparison & Gap Analysis agent inferred it by comparing them.',
  conflict_between_papers: 'The papers report different findings on this point.',
  high: 'Strong evidence: clear quotes from more than one paper or a direct statement.',
  medium: 'Some evidence: a clear quote, but from one paper or one setting.',
  low: 'Weak evidence: an indirect hint. Read the quotes carefully.',
};
function tagsHtml(gap) {
  const check = gap.check;
  const state = !check || check.status === 'not_checked' ? ['none', 'Not checked'] : check.status === 'still_open' ? ['open', 'Still open'] : ['maybe', 'Possibly addressed'];
  const tag = (cls, label, help) => `<span class="tag ${cls}" title="${esc(help)}" tabindex="0" aria-label="${esc(label)}: ${esc(help)}">${esc(label)}</span>`;
  return tag(state[0] === 'none' ? '' : state[0], state[1], TAG_HELP[state[0]]) +
    tag('', GAP_TYPES[gap.type] || gap.type, TAG_HELP[gap.type] || '') +
    tag('', `${gap.confidence} confidence`, TAG_HELP[gap.confidence] || '');
}

// Errors in plain words, with what to do next; the technical text stays in the Steps tab.
function friendlyError(error) {
  const rules = [
    [/arXiv.*(429|rate exceeded|too many|503)/i, 'arXiv is busy and refused the search. This is on arXiv\'s side: wait a few minutes, then ask again.'],
    [/AuthenticationError|Incorrect API key|401/, 'OpenAI did not accept the API key. Check OPENAI_API_KEY in the .env file, then try again.'],
    [/RateLimit|429|quota/i, 'OpenAI\'s usage limit was reached. Wait a minute (or check your credit), then try again.'],
    [/APIConnection|ConnectError|Connection(Reset|Refused)|timed? ?out/i, 'The app could not reach OpenAI or arXiv. Check your internet connection, then try again.'],
    [/arXiv/, 'arXiv did not respond. It is sometimes busy; try again in a minute.'],
    [/Semantic Scholar/, 'Semantic Scholar did not respond. Try again in a minute.'],
    [/MaxTurnsExceeded/, 'The search took more steps than allowed. Try a shorter or more focused question.'],
  ];
  for (const [pattern, text] of rules) if (pattern.test(error)) return text;
  return 'Something went wrong during the search. Try again; if it keeps happening, the Steps tab shows the details.';
}

function stoppedHtml(status) {  // the right page when the run ended without gaps
  let title, text, action;
  if (status.stopped) {
    title = 'You stopped this search';
    text = 'Nothing was lost: you can ask the same question again, or change it first.';
    action = 'Ask again';
  } else if (status.error) {
    title = 'The search could not finish';
    text = `${esc(friendlyError(status.error))}<br><br><span class="tech">Details: ${esc(shorten(status.error, 160))}</span>`;
    action = 'Ask again';
  } else if (!status.runs.agent_1) {
    title = `${esc(CREW[0].name)} needs a research question`;
    text = `${esc(status.answer || '')}<br><br>Ask about a topic studied in research papers, for example a method, a tool or an effect.`;
    action = 'Ask a research question';
  } else if (status.arxiv_problem) {
    title = 'arXiv is busy right now';
    text = `arXiv refused the search, so the Paper Searching & Indexing agent could not find any papers. This is on arXiv's side, not your question: it limits how often it can be searched, and lately it is often busy. Wait a few minutes, then ask again.<br><br><span class="tech">Details: ${esc(shorten(status.arxiv_problem, 160))}</span>`;
    action = 'Ask again';
  } else {
    title = 'No relevant papers were found';
    text = 'arXiv had no papers that match this question closely. Try broader or more common words, or a shorter question.';
    action = 'Edit the question';
  }
  return `<div class="stopped"><h2>${title}</h2><p>${text}</p><button class="primary" type="button" id="retry">${action}</button></div>`;
}

const TAB_ORDER = ['overview', 'gaps', 'papers', 'sources', 'steps'];
let turning = null;  // the page that is turning now, if any
let lastTurn = 0;

function showTab(tab, focus) {
  if (tab === currentTab || !shownRun) return;
  const forward = TAB_ORDER.indexOf(tab) > TAB_ORDER.indexOf(currentTab);
  const page = $('right-page').closest('.page');
  const quick = Date.now() - lastTurn < 700;  // several quick clicks: switch at once, no animation
  lastTurn = Date.now();
  const canTurn = false && !quick && !window.matchMedia('(prefers-reduced-motion: reduce), (max-width: 960px)').matches;
  if (turning) turning.finish();
  const before = canTurn ? leafCopy(page) : null;  // the page as it is now
  currentTab = tab;
  $('right-page').scrollTop = 0;
  renderBook(shownRun);
  if ($('spread').getBoundingClientRect().top < 0) $('spread').scrollIntoView();
  if (focus) $(`tab-${tab}`).focus();
  if (canTurn) turnPage(page, before, forward);
  if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {  // the new page slides in from the side it comes from
    const box = $('right-page');
    box.classList.remove('slide-fwd', 'slide-back');
    void box.offsetWidth;
    box.classList.add(forward ? 'slide-fwd' : 'slide-back');
  }
}

function leafCopy(page) {  // a picture of the right page (no IDs, not read by screen readers)
  const copy = page.cloneNode(true);
  copy.querySelectorAll('[id]').forEach(el => el.removeAttribute('id'));
  copy.removeAttribute('aria-label');
  copy.classList.add('leaf-face');
  const scroll = copy.querySelector('.page-scroll');
  copy.dataset.scroll = $('right-page').scrollTop;
  if (scroll) scroll.style.setProperty('--scroll', `-${$('right-page').scrollTop}px`);
  return copy;
}

// Turn the right page like a real book. Forward: the old page lifts at the outer edge and turns over
// the spine to the left. Backward: a page comes from the left and lands on the right with the new content.
function turnPage(page, before, forward) {
  const spread = $('spread');
  const leaf = document.createElement('div');
  leaf.className = `leaf ${forward ? 'forward' : 'backward'}`;
  leaf.setAttribute('aria-hidden', 'true');
  Object.assign(leaf.style, {left: `${page.offsetLeft}px`, top: `${page.offsetTop}px`,
                             width: `${page.offsetWidth}px`, height: `${page.offsetHeight}px`});
  const front = forward ? before : leafCopy(page);   // what the turning page shows on its front
  const back = document.createElement('div');
  back.className = 'leaf-face leaf-back';
  leaf.append(front, back);
  let under = null;
  if (!forward) {  // the old page stays still underneath until the new page lands on it
    under = document.createElement('div');
    under.className = 'leaf-under';
    under.setAttribute('aria-hidden', 'true');
    under.style.cssText = leaf.style.cssText;
    under.append(before);
    spread.append(under);
    page.style.visibility = 'hidden';
  }
  spread.append(leaf);
  const finish = () => {
    leaf.remove();
    if (under) under.remove();
    page.style.visibility = '';
    turning = null;
  };
  leaf.addEventListener('animationend', event => { if (event.target === leaf) finish(); });
  turning = {finish};
}
$('prev-page').addEventListener('click', () => showTab(TAB_ORDER[TAB_ORDER.indexOf(currentTab) - 1]));
$('next-page').addEventListener('click', () => {
  const at = TAB_ORDER.indexOf(currentTab);
  if (at === TAB_ORDER.length - 1) $('download').click();  // last page: create the report in the format chosen at the top
  else showTab(TAB_ORDER[at + 1]);
});
$('tabs').addEventListener('click', event => {
  const tab = event.target.closest('[role="tab"]');
  if (tab) showTab(tab.dataset.tab);
});
$('tabs').addEventListener('keydown', event => {  // arrow keys move between tabs (ARIA tabs pattern)
  const order = TAB_ORDER;
  const step = {ArrowRight: 1, ArrowLeft: -1}[event.key];
  if (!step) return;
  event.preventDefault();
  showTab(order[(order.indexOf(currentTab) + step + order.length) % order.length], true);
});
$('right-page').addEventListener('click', event => {  // overview: jump to a gap on page 2
  const item = event.target.closest('[data-goto]');
  if (!item) return;
  if (currentTab !== 'gaps') showTab('gaps');
  const target = $(`gap-${item.dataset.goto}`);
  if (target) target.scrollIntoView({block: 'center', behavior: 'smooth'});
});

function listHtml(items, empty) {
  return `<ul>${items && items.length ? items.map(i => `<li>${esc(i)}</li>`).join('') : `<li class="empty">${empty}</li>`}</ul>`;
}

function quoteHtml(e, byId, wrong) {
  const paper = byId[e.paper_id];
  const bad = wrong.has(`${e.paper_id}|${e.quote}`);
  const source = paper ? `<a href="${esc(paper.link)}" target="_blank" rel="noopener">${esc(paper.title)}</a> (${esc(paper.year || 'n.d.')})` : '';
  return `<blockquote class="quote${bad ? ' wrong' : ''}"><p>“${esc(e.quote)}”</p>
    <cite>${esc(e.paper_id)}: ${source}${bad ? ' <span class="bad">Not found in this paper</span>' : ''}</cite></blockquote>`;
}

function checkHtml(check) {
  if (!check || check.status === 'not_checked') return '<p class="check maybe">The References & Verification agent could not search for other papers on this gap.</p>';
  if (check.status === 'still_open') {
    return `<p class="check">Still open: the References & Verification agent read the ${check.papers_checked} most relevant other papers on arXiv and Semantic Scholar, and none seems to solve it.</p>`;
  }
  const links = check.may_address.map(p => `<br><a href="${esc(p.link)}" target="_blank" rel="noopener">${esc(p.title)}</a> (${esc(p.year || 'n.d.')}), ${esc(p.venue || p.source)}`).join('');
  return `<p class="check maybe">Possibly addressed: ${esc(check.reason)}${links}</p>`;
}

function papersHtml(papers, trail) {
  const covered = Object.fromEntries(trail.map(t => [t.paper_id, t]));
  return [...papers].sort((a, b) => (a.year || 0) - (b.year || 0)).map(p => {
    const t = covered[p.paper_id];
    const kind = p.published ? `<a class="pub" href="https://doi.org/${esc(p.doi)}" target="_blank" rel="noopener">published (DOI)</a>`
                             : '<span class="pre">preprint, may not be peer-reviewed</span>';
    const cover = t ? `<p class="pcov"><span class="cov ${esc(t.covers)}">${COVERS[t.covers] || ''}:</span> ${esc(t.covered_part)}</p>
      <blockquote class="quote"><p>“${esc(t.quote)}”</p><cite>From the ${esc(t.section)} section</cite></blockquote>` : '';
    return `<div class="paper"><div class="ptitle">${esc(p.paper_id)}. <a href="${esc(p.link)}" target="_blank" rel="noopener">${esc(p.title)}</a></div>
      <div class="pmeta">${esc(p.year || 'n.d.')}, ${esc((p.authors || []).join(', '))}. ${p.availability === 'full_text' ? 'Full paper read' : 'Abstract only'}; ${kind}.</div>${cover}</div>`;
  }).join('');
}

function renderBook(status, animate) {
  const page = $('right-page');
  const justFinished = shownRun && !shownRun.done && status.done;  // the book was just finished: start at the top
  shownRun = status;
  const keepScroll = status.done && !justFinished ? page.scrollTop : 0;
  $('left-page').innerHTML = leftPageHtml(status);
  const withTabs = status.done && !!status.gap_report;
  $('tabs').hidden = !withTabs;
  $('pager').hidden = !withTabs;
  if (withTabs) {
    $('n-gaps').textContent = status.gap_report.gaps.length;
    $('n-papers').textContent = status.papers.length;
    $('n-steps').textContent = status.steps.length;
    document.querySelectorAll('#tabs [role="tab"]').forEach(tab => {
      const on = tab.dataset.tab === currentTab;
      tab.setAttribute('aria-selected', on);
      tab.tabIndex = on ? 0 : -1;
    });
    const at = TAB_ORDER.indexOf(currentTab);
    const last = at === TAB_ORDER.length - 1;
    $('page-no').textContent = last ? `Page ${at + 1} of ${TAB_ORDER.length}. That's everything.` : `Page ${at + 1} of ${TAB_ORDER.length}`;
    $('prev-page').disabled = at === 0;
    $('next-page').disabled = false;  // on the last page it becomes Create report (same as the button at the top)
    $('next-page').className = last ? 'primary' : 'ghost';
    $('next-page').textContent = last ? 'Create report' : `Next: ${$(`tab-${TAB_ORDER[at + 1]}`).dataset.name}`;
    page.setAttribute('aria-labelledby', `tab-${currentTab}`);
  }
  // The steps box follows the newest message, unless the user has scrolled up to read older ones.
  const before = page.querySelector('.chat-scroll');
  const follow = animate || !before || before.scrollHeight - before.scrollTop - before.clientHeight < 40;
  const readingAt = before ? before.scrollTop : 0;
  $('spread').classList.toggle('searching', !status.done);
  page.innerHTML = rightPageHtml(status);
  const chat = page.querySelector('.chat-scroll');
  if (chat) chat.scrollTop = follow ? chat.scrollHeight : readingAt;
  if (status.done) page.scrollTop = animate ? 0 : keepScroll;
  $('ribbons').innerHTML = ribbonsHtml(status);
  const retry = $('retry');
  if (retry) retry.addEventListener('click', () => { showNew(); $('question').value = status.question; updateComposer(); });
  if (animate) {  // the cover swings open
    const spread = $('spread');
    spread.querySelector('.flap').innerHTML = coverHtml(status.question, status);
    spread.classList.remove('opening');
    void spread.offsetWidth;
    spread.classList.add('opening');
    setTimeout(() => spread.classList.remove('opening'), 1400);
  }
}

// ---------- 3. Saved searches (sidebar archive) ----------
let savedRuns = [];
const hiddenRuns = new Set();  // deleted on the page, waiting for the Undo time to pass
const reportMade = new Set();  // runs whose report was created in this visit

async function loadRuns() {
  try {
    savedRuns = (await (await fetch('/api/runs')).json()).runs;
  } catch {
    savedRuns = [];
  }
  renderRuns();
}

function renderRuns() {
  const filter = $('filter').value.trim().toLowerCase();
  const now = new Date(), today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;  // local date, like saved_at
  const items = savedRuns.filter(r => !hiddenRuns.has(r.id) && r.question.toLowerCase().includes(filter));
  let html = '';
  if (live && live.started && !live.done) {
    html += `<div class="shelf"><span class="group-label">Running now</span><div class="run-item run-live${view.kind === 'live' ? ' current' : ''}"><button class="run-link" data-live="1" title="Writing now" aria-label="${esc(live.question)}. Writing now">
      <span><span class="run-q"><span class="pulse" aria-hidden="true"></span>${esc(live.question)}</span>
      </span></button></div></div>`;
  }
  let group = '';
  for (const run of items) {
    const label = run.saved_at.startsWith(today) ? 'Today' : 'Earlier';
    if (label !== group) { html += `${group ? '</div>' : ''}<div class="shelf"><span class="group-label">${label}</span>`; group = label; }
    const state = run.stopped ? 'stopped by you' : run.error ? 'could not finish'
      : !run.gaps ? 'no gaps, ended early'
      : `${plural(run.gaps, 'gap')}, ${run.verdict === 'accept' ? 'quotes verified' : 'not fully verified'}`;
    const sub = `No. ${run.number || '?'}: ${state}`;
    const current = view.kind === 'saved' && view.id === run.id ? ' current' : '';
    const ended = run.stopped || run.error ? '<span class="rdot" aria-hidden="true"></span>' : '';
    html += `<div class="run-item${current}"><button class="run-link" data-id="${esc(run.id)}" title="${esc(`${sub}, ${run.saved_at.slice(11)}`)}" aria-label="${esc(`${run.question}. ${sub}, saved ${run.saved_at}`)}">
      <span><span class="run-q">${ended}${esc(run.question)}</span></span></button>
      <button class="run-del" data-del="${esc(run.id)}" aria-label="Delete saved search: ${esc(shorten(run.question, 60))}" title="Delete">
      <svg viewBox="0 0 20 20" width="14" height="14" aria-hidden="true"><path d="M5 5l10 10M15 5L5 15" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg></button></div>`;
  }
  if (group) html += '</div>';
  if (!html) {
    html = filter ? `<p class="side-empty">No saved question matches "${esc(filter)}".</p>`
                  : '<p class="side-empty">Your finished searches appear here, so you can reopen them and create a report later.</p>';
  }
  $('run-list').innerHTML = html;
}

$('run-list').addEventListener('click', event => {
  const del = event.target.closest('[data-del]');
  if (del) return deleteRun(del.dataset.del);
  const link = event.target.closest('.run-link');
  if (!link) return;
  if (link.dataset.live) showLive();
  else showSaved(link.dataset.id);
  if (window.matchMedia('(max-width: 760px)').matches) toggleSidebar(false);
});

function deleteRun(id) {  // Undo first: the file is only removed when the Undo time is over
  hiddenRuns.add(id);
  renderRuns();
  if (view.kind === 'saved' && view.id === id) showNew();
  const timer = setTimeout(async () => {
    hiddenRuns.delete(id);
    await fetch(`/api/runs/${encodeURIComponent(id)}`, {method: 'DELETE'}).catch(() => {});
    savedRuns = savedRuns.filter(r => r.id !== id);
    renderRuns();
  }, 6000);
  toast('Saved search deleted.', 'Undo', () => { clearTimeout(timer); hiddenRuns.delete(id); renderRuns(); });
}

$('filter').addEventListener('input', renderRuns);

function toggleSidebar(open) {
  const app = $('app');
  if (window.matchMedia('(max-width: 760px)').matches) {
    app.classList.toggle('side-open', open ?? !app.classList.contains('side-open'));
    return;
  }
  const closed = open === undefined ? !app.classList.contains('side-closed') : !open;
  app.classList.toggle('side-closed', closed);
  store.set('sidebar', closed ? 'closed' : 'open');
}
$('hide-side').addEventListener('click', () => toggleSidebar(false));
$('show-side').addEventListener('click', () => toggleSidebar(true));


// ---------- 4. Views: new question, the running search, a saved search ----------
let view = {kind: 'new'};
let live = null;   // the latest status of the current run
let timer = null;
let failures = 0;

function setView(kind, id) {
  view = {kind, id};
  const isNew = kind === 'new';
  $('stage').hidden = !isNew;
  $('run-view').hidden = isNew;
  $('crumb').textContent = '';
  renderRuns();
}

function showNew() {
  setView('new');
  shownRun = null;
  document.title = 'Research Gap Finder';
  const running = live && live.started && !live.done;
  $('note').innerHTML = running ? 'A search is running. You can ask a new question when it finishes. <a href="#" id="see-live">See the running search</a>' : '';
  updateComposer();
  $('question').focus();
}

function showLive() {
  if (!live || !live.started) return showNew();
  const opening = view.kind !== 'live';
  setView('live');
  renderRun(live, live.done ? endLabel(live) : 'Searching now', opening);
}

async function showSaved(id) {
  setView('saved', id);
  try {
    const response = await fetch(`/api/runs/${encodeURIComponent(id)}`);
    const run = await response.json();
    if (!response.ok) throw new Error(run.error);
    if (view.id !== id) return;  // the user already opened something else
    renderRun({...run, done: true}, `Saved ${run.saved_at}`, true);
    window.scrollTo({top: 0});
  } catch (problem) {
    showNew();
    $('note').textContent = problem.message || 'This saved search could not be opened.';
  }
}

let lastDrawn = '';  // what the book showed last time, so a poll only redraws when something changed
function renderRun(status, meta, animate) {
  if (status.gap_report) meta += `, ${plural(status.gap_report.gaps.length, 'gap')} in ${plural(status.papers.length, 'paper')}`;
  const signature = [status.id, status.done, status.steps.length, JSON.stringify(status.runs), currentTab].join('|');
  if (!animate && signature === lastDrawn) {  // nothing new: only the clocks move
    $('run-meta').textContent = meta;
    document.querySelectorAll('[data-clock]').forEach(el => (el.textContent = clock(status.seconds || 0)));
    return;
  }
  lastDrawn = signature;
  announce(status);
  $('run-question').textContent = status.question;
  $('run-meta').textContent = meta;
  document.title = `${shorten(status.question, 50)} | Research Gap Finder`;
  if (animate) currentTab = 'overview';
  renderBook(status, animate);
  showReport(status);
  $('stop').hidden = status.done || view.kind !== 'live';
}

// Screen readers hear when the work moves to another crew member or the book is finished, not every step.
let lastAnnounced = '';
function announce(status) {
  const who = activeMember(status);
  const message = status.done
    ? (status.gap_report ? `The search is finished: ${plural(status.gap_report.gaps.length, 'gap')} found.` : 'The search has ended.')
    : who ? `${CREW.find(m => m.key === who).name} is working.` : '';
  if (message && message !== lastAnnounced) $('announce').textContent = lastAnnounced = message;
}

$('stop').addEventListener('click', async () => {
  $('stop').disabled = true;
  $('stop').textContent = 'Stopping\u2026';
  try {
    const reply = await (await fetch('/api/stop', {method: 'POST'})).json();
    if (reply.error) toast(reply.error);
  } catch {
    toast('The app is not responding. Check that web_app.py is still running.');
  } finally {
    setTimeout(() => { $('stop').disabled = false; $('stop').textContent = 'Stop search'; }, 1500);
  }
});

// The question box: counter, enable/disable, examples, submit. The question is written on the cover as you type.
function updateComposer() {
  const length = $('question').value.trim().length;
  const running = live && live.started && !live.done;
  $('count').textContent = `${$('question').value.length} of 500 characters`;
  $('count').classList.toggle('near', $('question').value.length > 450);
  $('run').disabled = !length || running;
  const words = $('question').value.trim().split(/\s+/).filter(Boolean).length;
  $('hint-short').hidden = !(words > 0 && words < 4);
  $('cover-front').innerHTML = coverHtml($('question').value);
}
document.querySelector('.closed-wrap').addEventListener('click', () => $('question').focus());
$('question').addEventListener('input', () => { if (!(live && live.started && !live.done)) $('note').textContent = ''; updateComposer(); });
// Example questions: three picked at random each time the page opens. All are well-studied topics on arXiv,
// so a demo click is unlikely to end with "no papers found".
const EXAMPLES = [
  'How well do LLM-based code review tools work in practice?',
  'What are the limitations of using LLMs to generate unit tests?',
  'Does chain-of-thought prompting improve code generation?',
  'How often do LLMs hallucinate when generating code, and how is it detected?',
  'How effective are LLMs at automated program repair?',
  'Does GitHub Copilot improve developer productivity?',
  'How reliable are LLMs as judges for evaluating other models?',
  'How vulnerable are LLM agents to prompt injection attacks?',
  'Does retrieval-augmented generation reduce hallucinations in question answering?',
  'How secure is code generated by large language models?',
  'How well do LLM agents solve real GitHub issues (SWE-bench)?',
  'Can LLMs write correct SQL queries from natural language?',
];
function showExamples() {
  const pool = [...EXAMPLES];
  for (let i = pool.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [pool[i], pool[j]] = [pool[j], pool[i]]; }
  document.querySelector('.ex-list').innerHTML = pool.slice(0, 3).map(q => `<button type="button" class="chip">${esc(q)}</button>`).join('');
}
showExamples();
document.querySelector('.ex-list').addEventListener('click', event => {
  const chip = event.target.closest('.chip');
  if (!chip) return;
  $('question').value = chip.textContent;
  updateComposer();
  $('question').focus();
});
$('note').addEventListener('click', event => {
  if (event.target.id === 'see-live') { event.preventDefault(); showLive(); }
});

$('ask').addEventListener('submit', async event => {
  event.preventDefault();
  const question = $('question').value.trim();
  if (!question) return;
  $('run').disabled = true;
  $('run').textContent = 'Starting…';
  try {
    const response = await fetch('/api/run', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({question}),
    });
    const reply = await response.json();
    if (reply.error) throw new Error(reply.error);
    live = {started: true, done: false, question, steps: [], runs: {agent_1: 0, agent_2: 0, agent_3: 0}, papers: [], seconds: 0};
    $('question').value = '';
    showLive();
    timer = setInterval(poll, 1000);
  } catch (problem) {
    $('note').textContent = problem.message === 'Failed to fetch'
      ? 'The app is not responding. Check that web_app.py is still running in the terminal, then try again.'
      : problem.message;
  } finally {
    $('run').textContent = 'Find gaps';
    updateComposer();
  }
});

async function poll() {
  try {
    const status = await (await fetch('/api/status')).json();
    failures = 0;
    if (!status.started) return;
    live = status;
    if (view.kind === 'live') renderRun(status, status.done ? endLabel(status) : 'Searching now');
    else if (!document.querySelector('.run-live')) renderRuns();  // show the running search in the sidebar
    if (status.done) {
      clearInterval(timer);
      timer = null;
      await loadRuns();
      if (view.kind === 'live' && status.id) { view = {kind: 'saved', id: status.id}; renderRuns(); renderBook(status); }
      if (view.kind === 'new') updateComposer();
      if (view.kind !== 'saved' || view.id !== status.id) toast('Your search is finished.', 'Open it', () => showSaved(status.id));
    }
  } catch {
    failures += 1;
    if (failures === 3) toast('Lost contact with the app. Check that web_app.py is still running; this page reconnects by itself.');
  }
}

// ---------- 6. Report: created only when the user asks (human approval) ----------
function showReport(status) {
  const ready = status.done && status.gap_report && status.id;
  $('report').hidden = !ready;
  if (!ready) return;
  const verdict = status.verification;
  const warn = !verdict ? 'The report will be marked Not verified.'
    : verdict.verdict !== 'accept' ? 'The report will be marked Not fully verified.' : '';
  $('report-warn').textContent = warn;
  $('report-warn').hidden = !warn;
  $('download').dataset.id = status.id;
}

$('download').addEventListener('click', async () => {
  const id = $('download').dataset.id;
  const format = document.querySelector('input[name="format"]:checked').value;
  const button = $('download');
  button.disabled = true;
  button.textContent = 'Creating…';
  try {
    const response = await fetch(`/api/report?run=${encodeURIComponent(id)}&format=${format}`);
    if (!response.ok) throw new Error((await response.json()).error);
    const blob = await response.blob();
    const name = `research-gap-report-${id}.${format}`;
    const link = Object.assign(document.createElement('a'), {href: URL.createObjectURL(blob), download: name});
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 2000);
    reportMade.add(id);
    $('ribbons').innerHTML = ribbonsHtml(shownRun);
    toast(`Report created: ${name}`);
  } catch (problem) {
    toast(problem.message === 'Failed to fetch' ? 'The app is not responding. Check that web_app.py is still running.' : problem.message);
  } finally {
    button.disabled = false;
    button.textContent = 'Create report';
  }
});

// ---------- 7. Help, toast, keyboard ----------
$('help-crew').innerHTML = CREW.slice(1).map(m => `<li><div class="agent-art">${toy(m, '')}</div><b>${esc(m.name)}</b><span>${esc(m.about)}</span></li>`).join('');
// the three agents under the question, each toy on its own artwork
$('agent-cards').innerHTML = CREW.slice(1).map(m => `<article class="agent-card"><div class="agent-art">${toy(m, '')}</div>
  <div><h3>${esc(m.name)}</h3><p>${esc(m.about)}</p></div></article>`).join('');
$('help-btn').addEventListener('click', () => $('help').showModal());

let toastTimer = null;
function toast(message, action, onAction) {
  const box = $('toast');
  box.innerHTML = `<span>${esc(message)}</span>${action ? `<button type="button">${esc(action)}</button>` : ''}`;
  box.hidden = false;
  if (action) box.querySelector('button').addEventListener('click', () => { onAction(); box.hidden = true; });
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (box.hidden = true), action ? 6000 : 4000);
}

document.addEventListener('keydown', event => {
  const typing = ['INPUT', 'TEXTAREA'].includes(document.activeElement.tagName) || document.querySelector('dialog[open]');
  if ((event.ctrlKey || event.metaKey) && event.key === 'Enter' && document.activeElement === $('question')) {
    event.preventDefault();
    if (!$('run').disabled) $('ask').requestSubmit();
  } else if (event.key === '/' && !typing) {
    event.preventDefault();
    toggleSidebar(true);
    $('filter').focus();
  } else if (event.key === '[' && !typing) {
    toggleSidebar();
  } else if (event.key === 'Escape' && $('app').classList.contains('side-open')) {
    toggleSidebar(false);
  }
});
$('new-run').addEventListener('click', () => { showNew(); if (window.matchMedia('(max-width: 760px)').matches) toggleSidebar(false); });

// ---------- 8. Start ----------
(async function start() {
  if (store.get('sidebar') === 'closed' && !window.matchMedia('(max-width: 760px)').matches) $('app').classList.add('side-closed');
  await loadRuns();
  updateComposer();
  try {  // a search may already be running (e.g. after a page refresh)
    const status = await (await fetch('/api/status')).json();
    if (status.started && !status.done) {
      live = status;
      showLive();
      timer = setInterval(poll, 1000);
      return;
    }
  } catch { /* the app will report problems when the user asks */ }
  showNew();
})();
