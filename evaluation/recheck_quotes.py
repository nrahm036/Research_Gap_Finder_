"""Human-review helper: why were some quotes "not found"?

For every saved run with quotes that Agent 3 could not find, this script downloads the same papers
again from arXiv (abstract + PDF text) and checks each quote three ways:

  1. the current checker (word for word, after the usual clean-up)
  2. a checker that also evens out PDF typography: ligatures (ﬁ -> fi), hyphen and dash characters,
     words split by a hyphen, and LaTeX escapes from arXiv abstracts (59\\% -> 59%)
  3. the other papers of the same run (was the quote given the wrong paper ID?)

and sorts each quote into a type:
  A  typography only   - the sentence is in the paper; only characters differ (checker too strict)
  C  wrong paper ID    - the sentence is in another paper of the same run
  B/D not in the text  - reworded (B) or not in any paper (D): the closest sentence is shown so a
                          person can decide which

No AI is used. Usage (from the project folder):
  python3 evaluation/recheck_quotes.py                       # results/evaluation
  python3 evaluation/recheck_quotes.py results_first_33/evaluation
Writes results/quote_review.md.
"""
import difflib
import json
import re
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
sys.path.insert(0, str(PROJECT))

import requests  # noqa: E402

import helpers  # noqa: E402

RUNS = Path(sys.argv[1]) if len(sys.argv) > 1 else PROJECT / "results" / "evaluation"
OUT = PROJECT / "results" / "quote_review.md"
ATOM = "{http://www.w3.org/2005/Atom}"


# %% The two checkers
def strict(text):
    """The checker used in the evaluation runs (same rules as helpers.normalize at the time)."""
    text = text.lower().replace("’", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"\s+", " ", text).strip().strip('"').strip()
    return re.sub(r"^(\.\.\.|…)\s*|\s*(\.\.\.|…)$", "", text)


def tolerant(text):
    """Also evens out PDF and LaTeX typography; the words themselves must still match in order."""
    text = unicodedata.normalize("NFKC", text)              # ligatures: "ﬁ" -> "fi", "ﬀ" -> "ff"
    text = text.replace("\\%", "%").replace("$", "")         # LaTeX in arXiv abstracts: 59\% -> 59%
    text = text.replace("‘", "'").replace("‚", "'").replace("„", '"')
    text = re.sub(r"[­​]", "", text)               # soft hyphen, zero-width space
    text = re.sub(r"\s*[-‐‑‒–—−]\s*", "", text)  # hyphens and dashes
    return strict(text)


def found(quote, text, clean):
    """True if every part of the quote (split at "...") appears in the text, in order."""
    text = clean(text)
    position = 0
    parts = [p.strip() for p in re.split(r"\.\.\.|…", clean(quote)) if p.strip()]
    for part in parts:
        position = text.find(part, position)
        if position == -1:
            return False
        position += len(part)
    return len(parts) > 0


def closest_sentence(quote, texts):
    """The sentence in the paper that looks most like the quote, and how alike they are (0-100%)."""
    best, score = "", 0.0
    q = tolerant(quote)
    for text in texts.values():
        for sentence in re.split(r"(?<=[.!?])\s+", text):
            ratio = difflib.SequenceMatcher(None, q, tolerant(sentence)).ratio()
            if ratio > score:
                best, score = sentence, ratio
    return best.strip()[:300], round(score * 100)


# %% Getting the papers again (the runs saved links, not text)
CACHE = {}


def paper_texts(link):
    """{"abstract": ..., section: ...} for one arXiv link, downloaded once."""
    if link in CACHE:
        return CACHE[link]
    arxiv_id = link.rstrip("/").split("/abs/")[-1]
    texts = {}
    for attempt in range(4):  # arXiv is often busy: wait longer each time
        try:
            with helpers._arxiv_lock:
                helpers.wait_for_arxiv()
                response = requests.get("https://export.arxiv.org/api/query",
                                        params={"id_list": arxiv_id}, timeout=30)
                helpers._last_arxiv_request[0] = time.time()
            response.raise_for_status()
            entry = ET.fromstring(response.text).find(f"{ATOM}entry")
            if entry is not None:
                texts["abstract"] = entry.findtext(f"{ATOM}summary", "")
            break
        except Exception:  # noqa: BLE001
            time.sleep(5 * (attempt + 1))
    try:
        texts.update(helpers.fetch_sections(link))
    except Exception as problem:  # noqa: BLE001
        print(f"  could not download the PDF of {arxiv_id}: {problem}")
    CACHE[link] = texts
    return texts


# %% Review every run
def main():
    rows, counts = [], {"A": 0, "C": 0, "B/D": 0, "found now": 0, "no paper text": 0}
    files = sorted(RUNS.glob("*.json"))
    for f in files:
        record = json.loads(f.read_text(encoding="utf-8"))
        verification = record.get("verification") or {}
        quotes = verification.get("unverified_quotes") or []
        if not quotes:
            continue
        print(f"{f.stem}: {len(quotes)} quote(s) to check")
        links = {p["paper_id"]: p["link"] for p in record.get("papers", [])}
        for q in quotes:
            pid, quote = q["paper_id"], q["quote"]
            texts = paper_texts(links[pid]) if pid in links else {}
            if not texts:
                kind, note = "no paper text", "paper could not be downloaded"
            elif any(found(quote, t, strict) for t in texts.values()):
                kind, note = "found now", "found word for word this time (the saved text may have differed)"
            elif any(found(quote, t, tolerant) for t in texts.values()):
                kind, note = "A", "in the paper; only typography differs"
            else:
                others = [o for o, link in links.items() if o != pid
                          and any(found(quote, t, tolerant) for t in paper_texts(link).values())]
                if others:
                    kind, note = "C", f"found in {', '.join(others)}, not {pid}"
                else:
                    sentence, score = closest_sentence(quote, texts)
                    kind = "B/D"
                    note = f"closest sentence ({score}% alike): \"{sentence}\""
            counts[kind] += 1
            rows.append((f.stem, pid, quote, kind, note))
            print(f"  {pid} {kind}: {note[:110]}")

    lines = ["# Quotes not found: review", "",
             f"Runs read from `{RUNS}`. Type A = typography only, C = wrong paper ID, "
             "B/D = reworded or not in the paper (decide by hand from the closest sentence).", "",
             "| Type | Quotes |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in counts.items() if v]
    lines += ["", "| Run | Paper | Quote | Type | Note |", "|---|---|---|---|---|"]
    for run, pid, quote, kind, note in rows:
        cell = lambda s: s.replace("|", "/").replace("\n", " ")  # noqa: E731
        lines.append(f"| {run} | {pid} | {cell(quote[:160])} | {kind} | {cell(note)} |")
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\nTotals:", ", ".join(f"{k} {v}" for k, v in counts.items() if v))
    print(f"Saved {OUT}")


if __name__ == "__main__":
    main()
