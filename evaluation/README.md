# Testing and evaluation

Put this `evaluation` folder inside the project folder (next to `main.py`). Run every command from
the project folder. The project code itself is not changed.

| File | What it is |
|---|---|
| `test_offline.py` | 89 tests of each agent's tools and checks, the Research Manager, the guardrails and failure behaviour. No API key, no network. |
| `fixtures.py` | Three made-up test papers (not real papers) and helpers used by the tests. |
| `run_evaluation.py` | Live tests: tool integration (arXiv, Semantic Scholar) and the agent evaluation (E2E, IN-01, INJ-01, MISS-01). |

## 1. Offline tests (about 10 seconds, free)

```
pip install pytest playwright
python -m playwright install chromium
python -m pytest evaluation/test_offline.py -v
```

## 2. Tool integration tests (about 1 minute, no OpenAI key)

```
python evaluation/run_evaluation.py --stage integration
```

## 3. Agent evaluation (needs OPENAI_API_KEY in .env; uses API credit)

arXiv often answers "429 Rate exceeded" when it is busy. The runner uses the same patient search as the
web page: one arXiv search at a time, 3 seconds apart, with up to 3 retries. If a case still fails
with an arXiv error, wait 10 to 15 minutes and run the same command again: finished runs are kept.

```
python evaluation/run_evaluation.py --stage agents --repeats 3
```

This runs 7 cases, 4 of them in both static and dynamic mode, 3 times each (33 runs). Each run is
saved as soon as it finishes, so if the command stops, run it again and it continues where it
stopped. To try one case first:

```
python evaluation/run_evaluation.py --stage agents --case E2E-01 --mode dynamic --repeats 1
```

After the run, open `results/paper_relevance.csv` and write yes or no in the last column for each
paper (is it on topic for the question?). This gives the Paper relevance metric.

## What to send back

`results/evaluation_results.json`, `results/evaluation_summary.md` and the filled-in
`results/paper_relevance.csv`. They contain the metrics,
the trace steps and the reports. They never contain the API key. Do not send `.env`.
