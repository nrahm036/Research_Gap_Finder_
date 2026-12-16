"""Web page for the research team: ask a question, watch the agents work, read the gaps, download a report.

One page: a sidebar with the saved runs (the archive), the question, the agents at work, the results and
the report. The page always uses dynamic orchestration: the Research Manager decides which agent runs.
Static mode is only used by the tests in main.py, to compare the two.

Saved runs are only an archive for the user to reopen. No agent ever reads them: each run starts from a
fresh workspace, so one question never affects another (no memory across runs).

Run: python3 web_app.py   then open http://127.0.0.1:8780 (it opens by itself).
Same agents and orchestration as main.py; this file only adds the page.
"""
# %% 1. Imports
import asyncio
import concurrent.futures
import json
import os
import re
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import helpers
from helpers import HERE, Workspace
from main import make_report, run_dynamic

ADDRESS = ("127.0.0.1", 8780)
WEB = HERE / "web"
RUNS = HERE / "results" / "runs"  # the archive: one JSON file per finished run
TYPES = {".html": "text/html", ".css": "text/css", ".js": "application/javascript", ".json": "application/json",
         ".svg": "image/svg+xml", ".png": "image/png"}
RUN_ID = re.compile(r"^\d{8}-\d{6}(-\d{1,3})?$")  # e.g. 20261205-173012; nothing else can name a file


# %% 1b. A patient arXiv search
# Since 2026 arXiv often answers "429 Rate exceeded" or 503 when it is busy, even to a single request.
# Tanzir's search_arxiv() (agent1_search.py, unchanged) then fails at once, and Agent 1 finds no papers.
# The web page wraps it: one search at a time, 3 seconds apart, and up to 3 retries with longer waits
# when arXiv is busy. If arXiv still refuses, the page says so instead of "no papers found".
import agent1_search

_original_search_arxiv = agent1_search.search_arxiv
_search_lock = threading.Lock()
_last_search = [0.0]
BUSY_SIGNS = ("429", "503", "502", "504", "rate exceeded", "too many requests", "timed out", "timeout",
              "connection aborted", "connection reset", "could not parse")
RETRY_WAITS = (5, 12, 25)  # seconds before each retry
arxiv_problem = [None]     # the last refusal in this run, shown on the page


def patient_search_arxiv(query, max_results=5, sort_by="relevance"):
    with _search_lock:
        for attempt in range(len(RETRY_WAITS) + 1):
            time.sleep(max(0, 3 - (time.time() - _last_search[0])))  # arXiv asks for 3 seconds between requests
            try:
                return _original_search_arxiv(query, max_results=max_results, sort_by=sort_by)
            except RuntimeError as problem:
                busy = any(sign in str(problem).lower() for sign in BUSY_SIGNS)
                if not busy or attempt == len(RETRY_WAITS):
                    arxiv_problem[0] = str(problem)
                    if job.workspace is not None:
                        job.workspace.log("Python", f"arXiv refused the search: {problem}")
                    raise
                if job.workspace is not None:
                    job.workspace.log("Python", f"arXiv is busy, trying again in {RETRY_WAITS[attempt]} seconds")
                time.sleep(RETRY_WAITS[attempt])
            finally:
                _last_search[0] = time.time()


agent1_search.search_arxiv = patient_search_arxiv  # Agent 1 and the gap check both call it through the module


# %% 2. The archive: finished runs saved on this computer (the agents never read them)
def save_run(status):
    """Save a finished run so the user can reopen it from the sidebar. Returns its ID."""
    RUNS.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S")
    n = 1
    while (RUNS / f"{run_id}.json").exists():  # two runs in the same second get -2, -3...
        n += 1
        run_id = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{n}"
    numbers = [0] + [run["number"] for run in list_runs()]  # a book number never changes, even after older books are deleted
    record = dict(status, id=run_id, number=max(numbers) + 1, saved_at=datetime.now().strftime("%Y-%m-%d %H:%M"))
    (RUNS / f"{run_id}.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    return run_id


def run_path(run_id):
    """The file of a saved run, or None if the ID is not a valid run ID (so no other file can be read)."""
    if not run_id or not RUN_ID.match(run_id):
        return None
    path = RUNS / f"{run_id}.json"
    return path if path.is_file() else None


def list_runs():
    """Short entries for the sidebar, newest first."""
    entries = []
    last = 0  # runs saved before book numbers existed get the next number in date order
    def saved_order(path):  # 20261205-101500 comes before 20261205-101500-2
        stamp, _, extra = path.stem.partition("-")[2].partition("-")
        return path.stem[:8], stamp, int(extra or 0)
    for path in sorted(RUNS.glob("*.json"), key=saved_order) if RUNS.exists() else []:
        try:
            run = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue  # a damaged file is skipped, not shown
        report, verdict = run.get("gap_report"), run.get("verification")
        entries.append({
            "id": run["id"],
            "number": run.get("number") or last + 1,
            "question": run.get("question", ""),
            "seconds": run.get("seconds", 0),
            "stopped": bool(run.get("stopped")),
            "saved_at": run.get("saved_at", ""),
            "gaps": len(report["gaps"]) if report else 0,
            "papers": len(run.get("papers", [])),
            "verdict": verdict["verdict"] if verdict else None,
            "error": bool(run.get("error")),
        })
        last = entries[-1]["number"]
    return entries[::-1]  # newest first


# %% 3. One research run at a time, in a background thread, so the page can show live progress
class Job:
    def __init__(self):
        self.workspace = None  # the shared workspace of the current run
        self.done = True
        self.answer = None
        self.error = None
        self.started = None
        self.finished = None
        self.run_id = None
        self.stopped = False
        self.future = None  # the running search, so it can be stopped
        self.lock = threading.Lock()

    def start(self, question):
        with self.lock:  # two clicks at the same time cannot start two runs
            if not self.done:
                raise ValueError("A search is already running. Wait for it to finish, then ask again.")
            self.workspace = Workspace(research_question=question)  # fresh workspace: no memory of past runs
            self.done = False
            self.answer = None
            self.error = None
            self.run_id = None
            self.stopped = False
            self.future = None
            arxiv_problem[0] = None
            self.started = time.time()
            self.finished = None
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        try:
            # The page always uses dynamic orchestration; the steps also print in the terminal.
            # Same event loop for every run (helpers.py); the future lets the user stop the search.
            self.future = asyncio.run_coroutine_threadsafe(run_dynamic(self.workspace), helpers._loop)
            self.answer = self.future.result()
        except (concurrent.futures.CancelledError, asyncio.CancelledError):
            self.stopped = True
            self.answer = "You stopped this search."
            self.workspace.log("Python", "stopped by the user")
        except Exception as problem:  # shown on the page
            self.error = f"{type(problem).__name__}: {problem}"
        self.finished = time.time()
        try:
            # The full text report (with the technical details) goes to the terminal and to results/.
            report = make_report(self.workspace, self.answer or self.error)
            (HERE / "results").mkdir(exist_ok=True)
            (HERE / "results" / "web_dynamic_report.txt").write_text(report, encoding="utf-8")
            print(f"\n{report}")
            self.run_id = save_run(self.status(final=True))
        except Exception as problem:  # the page still shows the result; only the saved copy is missing
            print(f"Could not save the run in results/runs: {problem}")
        finally:
            self.done = True  # always, so the page never waits forever

    def stop(self):
        """Stop the running search after the step it is doing now (the user pressed Stop)."""
        with self.lock:
            if self.done or self.future is None:
                raise ValueError("There is no search to stop.")
            self.future.cancel()

    def status(self, final=False):
        """Everything the page needs: live steps while running, the full result at the end."""
        workspace = self.workspace
        if workspace is None:
            return {"started": False}
        end = self.finished or time.time()
        return {
            "started": True,
            "done": True if final else self.done,
            "id": self.run_id,
            "error": self.error,
            "stopped": self.stopped,
            "arxiv_problem": arxiv_problem[0] if not workspace.papers else None,
            "answer": self.answer,
            "question": workspace.research_question,
            "seconds": round(end - self.started) if self.started else 0,
            "runs": workspace.runs,
            "steps": list(workspace.steps),
            "step_times": list(workspace.step_times),
            "papers": workspace.paper_links(),
            "gap_report": workspace.gap_report,
            "verification": workspace.verification,
        }


job = Job()


# %% 4. Answers the browser's requests
class Handler(BaseHTTPRequestHandler):
    def reply(self, data, status=200, content_type="application/json", filename=None):
        if isinstance(data, bytes):  # a page file or a report
            body = data
        else:  # a Python dict for the page's script
            body = json.dumps(data).encode()
        self.send_response(status)
        charset = "; charset=utf-8" if content_type.startswith(("text/", "application/json", "application/javascript")) else ""
        self.send_header("Content-Type", content_type + charset)
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlparse(self.path)
        path, query = url.path, parse_qs(url.query)
        if path == "/api/status":
            return self.reply(job.status())
        if path == "/api/runs":
            return self.reply({"runs": list_runs()})
        if path.startswith("/api/runs/"):
            file = run_path(path.rsplit("/", 1)[-1])
            if file is None:
                return self.reply({"error": "This saved run no longer exists."}, 404)
            return self.reply(json.loads(file.read_text(encoding="utf-8")))
        if path == "/api/report":
            return self.report(query.get("run", [""])[0], query.get("format", [""])[0])
        # Page files from web/ only (no other folders), so the browser cannot read your .env file.
        name = path.lstrip("/") or "index.html"
        file = WEB / name
        if "/" in name or ".." in name or not file.is_file():
            return self.reply({"error": "Not found."}, 404)
        self.reply(file.read_bytes(), content_type=TYPES.get(file.suffix, "text/plain"))

    def report(self, run_id, fmt):
        """Report generation, only when the user asks for it (human approval). Python only, no LLM."""
        import report_export
        file = run_path(run_id)
        if file is None:
            return self.reply({"error": "Choose a finished run before creating a report."}, 404)
        if fmt not in ("pdf", "docx"):
            return self.reply({"error": "Choose PDF or Word for the report."}, 400)
        run = json.loads(file.read_text(encoding="utf-8"))
        try:
            data = report_export.to_pdf(run) if fmt == "pdf" else report_export.to_docx(run)
        except ValueError as problem:  # e.g. a run that stopped before any gaps were found
            return self.reply({"error": str(problem)}, 400)
        except ImportError:
            return self.reply({"error": "Report libraries are missing. Run: pip install -r requirements.txt"}, 500)
        kind = "application/pdf" if fmt == "pdf" else \
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        self.reply(data, content_type=kind, filename=f"research-gap-report-{run_id}.{fmt}")

    def do_POST(self):  # "Find gaps" and "Stop" buttons
        path = urlparse(self.path).path
        if path == "/api/stop":
            try:
                job.stop()
                return self.reply({"ok": True})
            except ValueError as problem:
                return self.reply({"error": str(problem)}, 409)
        if path != "/api/run":
            return self.reply({"error": "Not found."}, 404)
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            question = data.get("question", "").strip()
            if not question or len(question) > 500:
                raise ValueError("Enter a research question (up to 500 characters).")
            if not os.getenv("OPENAI_API_KEY"):
                print("No OPENAI_API_KEY found. Add it to the .env file in this folder.")
                raise ValueError("No OPENAI_API_KEY found. Add it to the .env file in this folder.")
            job.start(question)
            self.reply({"ok": True})
        except (ValueError, json.JSONDecodeError) as problem:
            self.reply({"error": str(problem)}, 400)

    def do_DELETE(self):  # remove a saved run from the archive (the page offers Undo before it sends this)
        path = urlparse(self.path).path
        file = run_path(path.rsplit("/", 1)[-1]) if path.startswith("/api/runs/") else None
        if file is None:
            return self.reply({"error": "This saved run no longer exists."}, 404)
        file.unlink()
        self.reply({"ok": True})

    def log_message(self, *args):  # keep the terminal for the agents' steps
        pass


# %% 5. Start the page
if __name__ == "__main__":
    url = f"http://{ADDRESS[0]}:{ADDRESS[1]}"
    print(f"Research Gap Finder running at {url}  (Ctrl+C to stop)")
    webbrowser.open(url)
    ThreadingHTTPServer(ADDRESS, Handler).serve_forever()
