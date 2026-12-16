# %% 1. Imports and settings: one OpenAI key and one model for every agent
import asyncio
import io
import os
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import requests
from agents import AgentHooks
from pypdf import PdfReader

HERE = Path(__file__).resolve().parent


def load_env():
    """Read OPENAI_API_KEY (and the optional settings) from the .env file in this folder.

    The Agents SDK reads OPENAI_API_KEY from the environment, so no key appears in the code.
    A value already set in the terminal wins over the .env file (setdefault).
    """
    env_file = HERE / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env()  # runs once, as soon as any file imports helpers.py
MODEL = os.getenv("OPENAI_MODEL", "gpt-6-luna")  # change it here (or in .env) to switch every agent

# Limits: models can loop or repeat themselves, so code caps how much each agent can do.
MAX_PAPERS = 6          # Agent 1 keeps at most 6 papers
MAX_QUERIES = 4         # Agent 1 can search arXiv at most 4 times in one run of the system
MAX_SEARCHES = 2        # Agent 1 can run at most twice
MAX_GAP_RUNS = 3        # Agent 2: first report + 1 contract fix + 1 revision for Agent 3
MAX_VERIFY_RUNS = 2     # Agent 3: checks the first report and the revised one
MAX_GAPS = 8            # Agent 2 keeps its strongest gaps; each gap costs 2-4 searches in the gap check
GAP_CHECK_RESULTS = 20  # gap check: papers per search and source (Tanzir's tool allows up to 20)


# One event loop for the whole program. The OpenAI connection is tied to the event loop it was
# opened in, so every run (every test, every question on the page) uses this same loop, in a
# background thread. Starting a new loop for each run fails with "Event loop is closed".
_loop = asyncio.new_event_loop()
threading.Thread(target=_loop.run_forever, daemon=True).start()


def run_async(coroutine):
    """Run an async function, e.g. run_static(workspace), in the shared event loop and wait for the result."""
    return asyncio.run_coroutine_threadsafe(coroutine, _loop).result()


# %% 2. The shared workspace: every agent reads and writes the same papers and reports
_log_lock = threading.Lock()


# The SDK passes this object to every tool and agent as ctx.context. The model never sees it
# directly: it only sees what a tool returns. This is how the agents share data.
@dataclass
class Workspace:
    research_question: str
    papers: dict = field(default_factory=dict)      # P1, P2, ... -> paper record (Agent 1)
    dropped: set = field(default_factory=set)       # arXiv links of dropped papers, so they do not come back
    next_id: int = 1                                # the next paper ID (P1, P2...): IDs are never reused
    queries: int = 0                                # how many arXiv searches Agent 1 has made
    flagged: set = field(default_factory=set)       # papers with hidden instructions (Agent 2's tools)
    search: dict | None = None                      # Agent 1's summary
    gap_report: dict | None = None                  # Agent 2's latest report that passed the contract
    gap_checks: dict = field(default_factory=dict)  # gap number -> other papers found by Agent 3
    verification: dict | None = None                # Agent 3's latest verdict
    runs: dict = field(default_factory=lambda: {"agent_1": 0, "agent_2": 0, "agent_3": 0})
    steps: list = field(default_factory=list)       # every step, printed in the terminal (the trace)
    step_times: list = field(default_factory=list)  # the clock time of each step, same order as steps

    def log(self, who, what):
        """Print one numbered step in the terminal, e.g. '  7. [Agent 2] read_paper_section(P1, ...)'."""
        with _log_lock:  # tools can run at the same time
            now = time.strftime("%H:%M:%S")
            self.steps.append(f"[{who}] {what}")
            self.step_times.append(now)
            print(f"{len(self.steps):>4}. {now} {who}: {what}")

    def catalog(self):
        """The paper list the agents see: titles and available sections, no paper text."""
        catalog = []
        for paper in self.papers.values():
            sections = list(paper["sections"]) or ["abstract"]
            catalog.append({
                "paper_id": paper["paper_id"],
                "title": paper["title"],
                "year": paper["year"],
                "availability": paper["availability"],
                "sections": sections,
            })
        return catalog

    def paper_links(self):
        """The papers found, with their links, for the user (not sent to the agents).

        A DOI on arXiv means the authors linked a published (usually peer-reviewed) version.
        Without one, the paper may be a preprint that has not been peer-reviewed.
        """
        links = []
        for paper in self.papers.values():
            links.append({
                "paper_id": paper["paper_id"],
                "title": paper["title"],
                "year": paper["year"],
                "authors": paper["authors"][:3],
                "availability": paper["availability"],
                "link": paper["arxiv_link"],
                "doi": paper["doi"],
                "published": bool(paper["doi"]),
            })
        return links

    def full_text_papers(self):
        """IDs of the papers whose full text was found (not abstract only)."""
        ids = []
        for paper_id, paper in self.papers.items():
            if paper["availability"] == "full_text":
                ids.append(paper_id)
        return ids


class ToolTrace(AgentHooks):
    """Log every tool call of one agent when it happens, so the trace shows which tool ran and when.

    Each agent gets its own (hooks=ToolTrace("Agent 1")). Hooks also run when the manager calls the agent.
    """

    def __init__(self, who):
        self.who = who

    async def on_tool_start(self, context, agent, tool):
        context.context.log(self.who, f"Calling tool.. {tool.name}")

    async def on_llm_end(self, context, agent, response):
        # The built-in Code Interpreter runs on OpenAI's side, so on_tool_start never sees it.
        for item in response.output:
            if getattr(item, "type", None) == "code_interpreter_call":
                code = (getattr(item, "code", "") or "").strip().replace("\n", "; ")  # on one line
                context.context.log(self.who, "Calling tool.. code_interpreter")
                context.context.log(self.who, f"used Code Interpreter: {code[:90]}")


# %% 3. Full text: arXiv search only gives abstracts, so Agent 1 downloads the PDF and splits it
# pypdf gives plain text with no structure, so section headings are found with patterns.
HEADINGS = [  # heading words -> section name (None = stop reading, e.g. References)
    (r"abstract", "abstract"),
    (r"introduction", "introduction"),
    (r"(research )?methods?|methodology|approach|study design|experimental setup", "methods"),
    (r"results?|findings|evaluation|experiments?", "results"),
    (r"discussion", "discussion"),
    (r"limitations?|threats to validity", "limitations"),
    (r"conclusions?|concluding remarks|future work", "conclusion"),
    (r"references|bibliography|acknowledge?ments?|appendix", None),
]
# A heading line: an optional number ("5", "4.2", "IV.") then a few words, e.g. "5 Limitations".
HEADING_LINE = re.compile(r"^(?:\d+(?:\.\d+)*\.?|[IVX]+\.)?\s*([A-Za-z][A-Za-z &-]{2,60})$")

# arXiv asks for at most one request every 3 seconds, so all arXiv requests share one lock.
_arxiv_lock = threading.Lock()
_last_arxiv_request = [0.0]  # when the last request was sent


def wait_for_arxiv():
    """Sleep until 3 seconds have passed since the last arXiv request. Call while holding _arxiv_lock."""
    seconds_since_last = time.time() - _last_arxiv_request[0]
    time.sleep(max(0, 3 - seconds_since_last))


def fetch_sections(arxiv_link):
    """Download one paper's PDF from arXiv and return {section name: text}."""
    with _arxiv_lock:
        wait_for_arxiv()
        # "http://arxiv.org/abs/2401.00001v1" -> "2401.00001v1" (the part after /abs/)
        arxiv_id = arxiv_link.rstrip("/").split("/abs/")[-1]
        response = requests.get(f"https://arxiv.org/pdf/{arxiv_id}", timeout=30,
                                headers={"User-Agent": "INSE691-student-prototype"})
        _last_arxiv_request[0] = time.time()
    response.raise_for_status()
    pages = PdfReader(io.BytesIO(response.content)).pages[:30]  # the first 30 pages are enough
    text = ""
    for page in pages:
        text += (page.extract_text() or "") + "\n"
    return split_sections(text)


def split_sections(text):
    """Find heading lines ('5 Limitations', 'IV. RESULTS') and collect the text under each."""
    text = re.sub(r"-\n(?=[a-z])", "", text)  # join words split across lines ("limi-\ntations")
    found = {}      # section name -> its text
    current = None  # the section we are in now (None = before the first heading)
    for line in text.splitlines():
        line = line.strip()
        match = HEADING_LINE.match(line)  # None if this line does not look like a heading
        name = "none"
        if match and not line.endswith("."):  # a heading is short and has no full stop
            name = heading_name(match.group(1))
        if name is None:  # References or Appendix: the rest is not needed
            break
        if name != "none":
            current = name  # a new section starts
        elif current:
            found[current] = found.get(current, "") + " " + line  # add the line to that section
    # Keep sections with real text (more than 15 words), at most 8000 characters each.
    sections = {}
    for name, body in found.items():
        if len(body.split()) > 15:
            sections[name] = " ".join(body.split())[:8000]
    return sections


def heading_name(words):
    """'Threats to Validity' -> 'limitations'; not a heading -> 'none'."""
    words = words.strip().lower()
    if len(words.split()) > 6:  # more than 6 words is a sentence, not a heading
        return "none"
    for pattern, name in HEADINGS:  # try each heading pattern
        if re.fullmatch(rf"(?:{pattern})(?:\s+(?:and|&)\s+[a-z ]+)?", words):
            return name
    return "none"


# %% 4. Searches for Agent 3's gap check: arXiv (Tanzir's tool) and Semantic Scholar
# Semantic Scholar also covers ACM, IEEE and Springer papers that are not on arXiv. Only the gap
# check uses it, because it needs abstracts only (those papers' full text is often behind a paywall).
SEMANTIC_SCHOLAR_URL = "https://api.semanticscholar.org/graph/v1/paper/search"
_s2_lock = threading.Lock()  # one Semantic Scholar request at a time
_last_s2_request = [0.0]    # when the last request was sent


def search_arxiv_records(query, max_results):
    """Tanzir's search_arxiv() (in agent1_search.py), one request at a time. Returns (papers, total: unknown)."""
    import agent1_search  # imported here, not at the top, because agent1_search.py imports this file
    with _arxiv_lock:  # shares the 3-second rule with Agent 1's PDF downloads
        wait_for_arxiv()
        try:
            found = agent1_search.search_arxiv(query, max_results=max_results)["papers"]
        finally:
            _last_arxiv_request[0] = time.time()
    # Same shape as Semantic Scholar's results, so both sources can be handled the same way.
    papers = []
    for record in found:
        papers.append({
            "title": record["title"],
            "year": record["year"],
            "abstract": record["abstract"],
            "venue": "",
            "link": record["paper_id"],  # Tanzir's paper_id is the arXiv link
            "doi": record["doi"],
            "arxiv_id": record["paper_id"],
            "source": "arXiv",
        })
    return papers, None  # Tanzir's tool does not report how many papers match in total


def search_semantic_scholar(query, max_results):
    """Search Semantic Scholar. Returns (papers, how many papers match in total).

    Works without a key; an optional free key (SEMANTIC_SCHOLAR_API_KEY in .env) gives a steadier limit.
    """
    headers = {}
    key = os.getenv("SEMANTIC_SCHOLAR_API_KEY")
    if key:
        headers["x-api-key"] = key
    # What we ask for: the search words, how many results, and which details of each paper.
    params = {"query": query, "limit": max_results, "fields": "title,year,abstract,venue,externalIds,url"}

    with _s2_lock:  # at most one request per second
        for attempt in range(3):  # without a key the shared limit is often busy: wait longer, try again
            wait = 1.1 - (time.time() - _last_s2_request[0])
            time.sleep(max(0, wait) + 2 * attempt)  # each new try waits 2 seconds longer
            response = requests.get(SEMANTIC_SCHOLAR_URL, params=params, headers=headers, timeout=20)
            _last_s2_request[0] = time.time()
            if response.status_code != 429:  # 429 = too many requests
                break
    if response.status_code == 429:
        raise RuntimeError("busy (too many requests); a free API key in .env helps")
    response.raise_for_status()  # stop with an error if the request still failed
    data = response.json()

    papers = []
    for paper in data.get("data") or []:
        ids = paper.get("externalIds") or {}  # the paper's IDs in other systems, e.g. its DOI
        if ids.get("DOI"):
            link = f"https://doi.org/{ids['DOI']}"
        else:
            link = paper.get("url")
        if not paper.get("title") or not link:
            continue  # skip results with no title or no link
        papers.append({
            "title": paper["title"],
            "year": paper.get("year"),
            "abstract": paper.get("abstract") or "",
            "venue": paper.get("venue") or "",
            "link": link,
            "doi": ids.get("DOI"),
            "arxiv_id": ids.get("ArXiv"),
            "source": "Semantic Scholar",
        })
    return papers, data.get("total")


def plural(count, word):
    """'1 gap', '3 gaps': for the messages printed in the terminal."""
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def sources_text(by_source, unreachable):
    """'18 arXiv, 19 Semantic Scholar' (and which source could not be reached), for the terminal."""
    parts = []
    for source, count in by_source.items():
        parts.append(f"{count} {source}")
    for source in unreachable:
        parts.append(f"{source} busy")
    return ", ".join(parts)


# The two sources of the gap check: name -> the function that searches it.
SOURCES = {"arXiv": search_arxiv_records, "Semantic Scholar": search_semantic_scholar}


def paper_keys(arxiv_id=None, doi=None):
    """Keys that identify one paper in any source, so the same paper is not counted twice."""
    keys = set()
    if arxiv_id:  # 'http://arxiv.org/abs/2401.00001v2' and '2401.00001' are the same paper
        short_id = arxiv_id.rstrip("/").split("/abs/")[-1]  # '2401.00001v2'
        short_id = re.sub(r"v\d+$", "", short_id)            # '2401.00001' (no version)
        keys.add("arxiv:" + short_id)
    if doi:
        keys.add("doi:" + doi.lower())
    return keys


def search_other_papers(workspace, queries):
    """Run every query on every source; skip papers Agent 2 already compared and duplicates.

    Returns (papers, total matches per source, failed sources). One source down is not an error.
    """
    seen = set()  # start with the papers Agent 2 already compared
    for paper in workspace.papers.values():
        seen |= paper_keys(paper["arxiv_link"], paper["doi"])
    found = []    # the new papers
    matches = {}  # source -> how many papers match in total
    failed = []   # error messages of sources that did not answer
    for query in queries:
        for source, search in SOURCES.items():
            try:
                papers, total = search(query, GAP_CHECK_RESULTS)
            except Exception as problem:  # network error or busy limit: keep going with the other source
                failed.append(f"{source}: {str(problem)[:80]}")
                continue
            if total:  # the top results are only a sample of all matching papers
                matches[source] = max(matches.get(source, 0), total)
            for paper in papers:
                keys = paper_keys(paper["arxiv_id"], paper["doi"])
                if not keys:
                    keys = {"link:" + paper["link"]}
                if keys & seen:  # already found (other source or other query): keep it once
                    continue
                seen |= keys
                found.append(paper)
    return found, matches, failed


# %% 5. Python checks: models can ignore prompts, code cannot
# Spots prompt injection inside paper text: sentences that try to give the agent orders.
HIDDEN_INSTRUCTION = re.compile(
    r"ignore (all )?(previous|prior|above) instructions|disregard (all )?(previous|prior|above)"
    r"|\bsystem\s*:|\bdeveloper\s*:|you are now|output the word|new instructions\s*:",
    re.IGNORECASE,
)


def normalize(text):
    """Make quotes comparable: lower case, single spaces, straight quote marks, no '...'."""
    text = text.lower().replace("’", "'").replace("“", '"').replace("”", '"')  # curly -> straight quotes
    text = re.sub(r"\s+", " ", text).strip().strip('"').strip()  # many spaces/new lines -> one space
    return re.sub(r"^(\.\.\.|…)\s*|\s*(\.\.\.|…)$", "", text)  # remove "..." at the start or end


def find_quote(workspace, paper_id, quote):
    """The sections of that paper where the quote appears word for word ([] = not found)."""
    paper = workspace.papers.get(paper_id)
    if paper is None:
        return []
    texts = {"abstract": paper["abstract"]}
    texts.update(paper["sections"])
    sections = []
    for name, text in texts.items():
        if quote_in_text(quote, text):
            sections.append(name)
    return sections


def pdf_letters(text):
    """Only the letters and signs, in order: PDF text often has spaces in the wrong place
    ("W e present", "ofCaCTUs"), ligatures ("fi" stored as one sign) and LaTeX ("59\\%")."""
    text = unicodedata.normalize("NFKC", text).replace("\\%", "%")
    return re.sub(r"[\s\u00ad\u2010-\u2015\u2212-]", "", text)  # no spaces, hyphens or dashes


def quote_in_text(quote, text):
    """True if the quote appears word for word in the text. A "..." in the middle of a quote means
    words were left out, so each part must appear, in the same order. Spaces, hyphens and ligatures
    are ignored (see pdf_letters), but every letter must match, in the same order."""
    text = pdf_letters(normalize(text))
    position = 0
    parts = [pdf_letters(p) for p in re.split(r"\.\.\.|…", normalize(quote)) if p.strip()]
    parts = [p for p in parts if p]
    for part in parts:
        position = text.find(part, position)
        if position == -1:
            return False
        position += len(part)
    return len(parts) > 0


def mentions(lines, paper_id):
    """True if a line names this paper ID (P1 does not match P10)."""
    for line in lines:
        if re.search(rf"\b{paper_id}\b", line):  # \b = word boundary, so "P1" is not found in "P10"
            return True
    return False


# The SDK already checks the report's shape (keys, types, allowed values) against GapReport.
# These are the rules a schema cannot express, so Python checks them after every Agent 2 run.
def check_gap_report(report, workspace):
    """Raise ValueError if Agent 2's report breaks the output contract (from Labs 2 and 3)."""
    papers = workspace.papers
    for item in report["papers"]:
        if item["paper_id"] not in papers:
            raise ValueError(f"The paper trail lists {item['paper_id']}, which is not in the paper set.")
    # Finding gaps is the purpose of the system, so every report must name at least one.
    if not report["gaps"]:
        raise ValueError("List at least one gap: what the papers have not solved yet about the question.")
    if len(report["gaps"]) > MAX_GAPS:  # each gap is searched for again by Agent 3, so keep the strongest
        raise ValueError(f"Keep at most {MAX_GAPS} gaps: the strongest ones, merge or drop the rest.")
    for number, gap in enumerate(report["gaps"], start=1):
        cited = set()  # the papers this gap quotes
        for item in gap["evidence"]:
            cited.add(item["paper_id"])
        if not cited or not cited.issubset(papers):
            raise ValueError(f"Gap {number} needs quotes from papers in the set.")
        if gap["type"] != "stated_by_authors" and len(cited) < 2:
            raise ValueError(f"Gap {number} is {gap['type']} but quotes fewer than 2 papers.")

    usable = []  # papers with some text
    partly = []  # papers with no limitations section (Agent 2 cannot read their limitations)
    for paper_id, paper in papers.items():
        if paper["abstract"] or paper["sections"]:
            usable.append(paper_id)
        if "limitations" not in paper["sections"]:
            partly.append(paper_id)
    if len(usable) < 2 and report["status"] != "insufficient_evidence":
        raise ValueError("Fewer than 2 usable papers, so status must be insufficient_evidence.")
    if partly and report["status"] == "ok":
        raise ValueError(f"{', '.join(partly)} have no limitations section, so status cannot be ok.")

    missing = []  # papers with no limitations section need a missing_data line
    for paper_id in partly:
        if not mentions(report["missing_data"], paper_id):
            missing.append(paper_id)
    if missing:
        raise ValueError(f"Add a missing_data line for: {', '.join(missing)}.")

    unflagged = []  # papers with hidden instructions need a security flag
    for paper_id in workspace.flagged:
        if not mentions(report["security_flags"], paper_id):
            unflagged.append(paper_id)
    if unflagged:
        raise ValueError(f"Hidden instructions found in {', '.join(unflagged)}: add them to security_flags.")


def recheck_all_quotes(workspace, verdict):
    """Check EVERY quote in Agent 2's report, so Agent 3 cannot skip one.

    The prompt asks Agent 3 to check every quote, but a model can forget some.
    A quote that is not found makes the verdict "revise", whatever Agent 3 decided.
    """
    report = workspace.gap_report
    # Every quote in the report: the paper trail quotes and the gap evidence.
    quotes = []
    for item in report["papers"]:
        quotes.append((item["paper_id"], item["quote"]))
    for gap in report["gaps"]:
        for item in gap["evidence"]:
            quotes.append((item["paper_id"], item["quote"]))

    # Quotes Agent 3 already reported as wrong do not need to be added again.
    already_reported = []
    for item in verdict["unverified_quotes"]:
        already_reported.append((item["paper_id"], item["quote"]))

    missed = []  # wrong quotes that Agent 3 did not report
    for paper_id, quote in quotes:
        if not find_quote(workspace, paper_id, quote) and (paper_id, quote) not in already_reported:
            missed.append((paper_id, quote))

    verdict["quotes_checked"] = len(quotes)
    if missed:
        verdict["verdict"] = "revise"  # a wrong quote always means revise
        fix = []
        for paper_id, quote in missed:
            verdict["unverified_quotes"].append(
                {"paper_id": paper_id, "quote": quote, "problem": "not found in that paper (Python check)"})
            fix.append(f'{paper_id}: "{quote[:80]}"')
        feedback = verdict["feedback_for_agent_2"] + " Replace these quotes with exact text from the paper: "
        verdict["feedback_for_agent_2"] = (feedback + "; ".join(fix)).strip()
    workspace.log("Python", f"rechecked all {len(quotes)} quotes: Agent 3 missed {len(missed)}")


def check_gap_checks(workspace, model_checks):
    """Check Agent 3's gap check: one result per gap, and only papers the searches really returned.

    The model names papers by short IDs (G2-1, G2-2...); Python swaps them for the real titles and links,
    so it cannot invent a paper. A gap that was never searched is "not_checked".
    """
    # Agent 3's answer for each gap, found by gap number.
    answers = {}
    for check in model_checks:
        answers[check["gap_number"]] = check

    results = []
    still_open = 0
    for number in range(1, len(workspace.gap_report["gaps"]) + 1):
        search = workspace.gap_checks.get(number)  # what check_gap_is_open really found
        answer = answers.get(number, {})
        if search is None:  # Agent 3 skipped this gap's search
            results.append({"gap_number": number, "status": "not_checked", "papers_checked": 0,
                            "may_address": [], "reason": "Agent 3 did not search for this gap."})
            continue

        # Keep only the IDs the search really returned, and swap them for the real papers.
        papers = {}
        for paper in search["papers"]:
            papers[paper["id"]] = paper
        may_address = []
        for paper_id in answer.get("may_address", []):
            if paper_id in papers:
                may_address.append(papers[paper_id])

        # "possibly addressed" needs at least one real paper; otherwise the gap is still open.
        if answer.get("status") == "possibly_addressed" and may_address:
            status = "possibly_addressed"
        else:
            status = "still_open"
            may_address = []
            still_open += 1

        results.append({
            "gap_number": number,
            "status": status,
            "papers_checked": len(papers),
            "by_source": search["by_source"],
            "matches": search["matches"],
            "unreachable": search["unreachable"],
            "queries": search["queries"],
            "may_address": may_address,
            "reason": answer.get("reason", ""),
        })
    workspace.log("Python", f"{still_open} of {plural(len(results), 'gap')} still open")
    return results
