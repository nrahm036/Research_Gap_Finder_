# INSE 691 Lab 4: Multi-Agent Research Team

Three agents and a Research Manager, built with the OpenAI Agents SDK. For a research question, it finds real
papers on arXiv, reports what each paper covers and what is still unsolved (the gaps), and
verifies every quote. One OpenAI key is used for all agents.

## Setup

Use Python 3.10 or newer. Open a terminal in this folder and install the packages:

~~~shell
pip install -r requirements.txt
~~~

Copy .env.example to .env and paste your OPENAI_API_KEY. Each run costs a few cents.

## Run

~~~shell
python web_app.py                  # web page: ask a question, watch the crew, read the gaps, download a report
python main.py                     # list the 7 test prompts
python main.py --test T1_static    # run one test
python main.py --all               # run all tests
python main.py --question "..." --mode static
~~~

## Code

- main.py: entry point, read top to bottom: static orchestration, dynamic orchestration, report generation, run.
- agent1_search.py: Agent 1, Paper Search. Tanzir's search_arxiv() (section 2, copied unchanged from his arxiv_tool.py), drop_paper, fetch_full_text.
- agent2_gaps.py: Agent 2, Comparison & Gap Analysis (my Lab 3 agent): read_paper_section, find_in_paper_set, the built-in code_interpreter, the output contract.
- agent3_verify.py: Agent 3, Verification (the critic): check_quotes, check_gap_is_open, get_references, verdict accept or revise.
- manager.py: Research Manager, the orchestrator in dynamic mode (agents as tools).
- helpers.py: settings, shared workspace, PDF sections, contract checks.
- web_app.py and web/: the web page for users. It always uses dynamic orchestration (the manager decides); static mode is only used by the tests in main.py. Opens at http://127.0.0.1:8780.
- report_export.py: report generation. Builds the PDF or Word report from a finished run, only when the user asks for it. Python only, no LLM.
- evaluation/: the tests and the evaluation script (see evaluation/README.md).
- test_prompts.json: the 7 test prompts.

## Verification (Agent 3)

- Quotes: every quote is checked word for word against the paper it is credited to (plain text
  matching, no LLM). After Agent 3 runs, Python rechecks every quote itself, so none can be skipped;
  a wrong quote makes the verdict "revise".
- Gaps: Agent 3 judges whether each gap's quotes really support it (LLM judgment).
- Papers: they only come from arXiv search results, so none can be invented. Each paper is shown as
  "published (DOI)" or "preprint: may not be peer-reviewed".
- References: built from the arXiv records, not written by the model.

## Gap check

Agent 2 compares only a few arXiv papers, so a gap could already be solved by a paper it never saw.
For every gap, Agent 3 searches again (1-2 searches per gap, up to 20 papers per search from each
source) and reads those abstracts:
- arXiv, with Tanzir's search_arxiv()
- Semantic Scholar, which also covers ACM, IEEE and Springer papers that are not on arXiv. It works
  without a key; an optional free key (SEMANTIC_SCHOLAR_API_KEY in .env) gives a steadier limit.

Each gap is then marked "still open" or "possibly addressed", with links to the papers that may solve
it. The searches return the most relevant papers first, so only the top results are read; the page
shows the search words, how many papers came from each source and, for Semantic Scholar, how many
matched in total. Agent 2 keeps at most 8 gaps (MAX_GAPS in helpers.py), because each gap costs
2-4 more searches. Python only accepts papers the searches really returned, and the same paper found in both sources
counts once. If one source is down, the check continues with the other. This lowers the risk of
reporting a solved gap, but it cannot prove that no paper anywhere solves it.

## Orchestration

- static (code-directed): Python always runs Agent 1, then Agent 2, then Agent 3. If Agent 3 says "revise", Agent 2 fixes its report once.
- dynamic (LLM-directed): the Research Manager decides which agent to call, for example to search again, to stop early, or to call no agent at all.
  If the manager finishes without verifying the final report, Python runs Agent 3 itself, so every report is verified.

In both modes Python checks every agent's result before it is used, and the manager's tools only
appear when they can be used (is_enabled), because prompts alone cannot enforce the order.

## Trace and results

The trace is printed in the terminal: every step, which agent did it, its tool calls and the
Python checks. At the end of each run the research gaps report is printed, starting with the
papers found on arXiv and their links. Both are also saved in results/:

- results/<test>_report.txt: the readable gaps report.
- results/<test>_result.json: the papers (with links), gap report, Agent 3's verdict and every step.

## The web page

One page, with:

- **Saved searches** in the sidebar on the left. Every finished run is saved in results/runs/ so you
  can reopen it and create its report later. This is only an archive for the user: no agent reads it,
  and every new question starts from a fresh workspace (no memory across runs). Delete a saved search
  with its x button; you can undo for 6 seconds.
- **The research crew**: Mira (Research Manager), Scout (Agent 1), Sage (Agent 2) and Vera (Agent 3),
  with live progress while they work.
- **The results**: the gaps (still-open gaps first, each with its quotes and gap check), the papers,
  missing data, security flags, references and every step taken.
- **Your report**: choose PDF (to share or print) or Word (to edit later), then Create report. The
  report is only created when you ask for it (human approval) and keeps a "Not fully verified" label
  when Agent 3 did not accept every quote.

The page follows Nielsen's 10 usability heuristics, for example: live status of each agent, plain
words instead of system terms, Undo for deletions, the Find gaps button disabled until a question is
typed, example questions to start from, keyboard shortcuts (Ctrl+Enter, /, [), errors that say what to
do next, and a "How it works" window.

## Running the tests

```
pip3 install pytest playwright
python3 -m playwright install chromium
python3 -m pytest evaluation/test_offline.py -q
```

## Project structure

```
manager.py          Research Manager (orchestrator)
agent1_search.py    Paper Searching & Indexing
agent2_gaps.py      Comparison & Gap Analysis
agent3_verify.py    References & Verification
helpers.py          shared workspace, limits and checks
main.py             runs the agents (static or dynamic mode)
web_app.py, web/    the web page
report_export.py    Create report (PDF or Word, no AI)
test_prompts.json   the 7 test questions
evaluation/         tests and the evaluation script
results/            evaluation results
```
