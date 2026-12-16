# %% 1. Imports
import argparse
import json
import os

from agents import MaxTurnsExceeded, Runner  # Runner executes the agent loop: model call -> tool calls -> output

# Each agent lives in its own file; accept_* is the Python check that runs after that agent.
from agent1_search import accept_search, search_agent
from agent2_gaps import accept_gap_report, gap_agent
from agent3_verify import accept_verification, verify_agent
from helpers import HERE, MAX_GAP_RUNS, MODEL, Workspace, run_async, sources_text
from manager import manager


# %% 2. STATIC orchestration (code-directed): Python fixes the order 1 -> 2 -> 3 for every question
async def run_static(workspace):
    """Python, not an LLM, decides the order. Predictable and easy to test, but it cannot adapt.

    The same workspace is passed to every agent as context, so they share papers and reports.
    """
    workspace.log("Python", "static mode: Agent 1, then Agent 2, then Agent 3")

    # Step 1: Agent 1 finds papers. Runner.run gives it the question; accept_search checks the result.
    result = await Runner.run(search_agent, workspace.research_question, context=workspace)
    await accept_search(result)
    if not workspace.papers:  # fixed rule: stop only if there is nothing to analyse
        return "Stopped: no relevant papers were found on arXiv for this question."

    # Step 2: Agent 2 compares the papers (it reads them from the shared workspace).
    await run_agent_2(workspace, "start")

    # Step 3: Agent 3 checks the report. Its verdict decides the only branch in the static plan.
    verdict = await run_agent_3(workspace)
    if verdict["verdict"] == "revise":  # fixed rule: one revision when Agent 3 rejects the report
        workspace.log("Python", "Agent 3 said revise, so Agent 2 fixes its report")
        await run_agent_2(workspace, verdict["feedback_for_agent_2"])
        verdict = await run_agent_3(workspace)
    return f"Done. Agent 3's final verdict: {verdict['verdict']}."


async def run_agent_2(workspace, message):
    """Run Agent 2; if its report breaks the output contract, send the error back once."""
    # accept_gap_report raises ValueError if the report breaks the contract (e.g. a gap with no quote).
    try:
        result = await Runner.run(gap_agent, message, context=workspace)
        return await accept_gap_report(result)
    except ValueError as problem:
        if workspace.runs["agent_2"] >= MAX_GAP_RUNS:  # limit, so a bad report cannot loop forever
            raise
        result = await Runner.run(gap_agent, f"Fix this: {problem}", context=workspace)
        return await accept_gap_report(result)


async def run_agent_3(workspace):
    """Run Agent 3 and return its checked verdict as a dict. Every gap must get its gap check."""
    result = await Runner.run(verify_agent, "check", context=workspace)
    verdict = json.loads(await accept_verification(result))
    skipped = skipped_gap_checks(workspace)
    if skipped:  # rule enforced by code: Agent 3 runs once more if it skipped a gap
        gaps = ", ".join(str(number) for number in skipped)
        workspace.log("Python", f"Agent 3 skipped the gap check for Gap {gaps}, so it runs again")
        message = f"You skipped the gap check for Gap {gaps}. Check again and call check_gap_is_open for every gap."
        result = await Runner.run(verify_agent, message, context=workspace)
        verdict = json.loads(await accept_verification(result))
    return verdict


def skipped_gap_checks(workspace):
    """The gap numbers Agent 3 did not search for ([] if every gap was checked)."""
    skipped = []
    for check in workspace.verification["gap_checks"]:
        if check["status"] == "not_checked":
            skipped.append(check["gap_number"])
    return skipped


# %% 3. DYNAMIC orchestration (LLM-directed): the Research Manager decides which agent runs next
async def run_dynamic(workspace):
    """The Research Manager (an LLM) chooses which specialist to call and when to stop.

    Flexible: it can search again, skip agents or call none, but its choices must be checked in the printed steps.
    """
    workspace.log("Python", "dynamic mode: the Research Manager decides")
    answer = "The Research Manager stopped before finishing."
    try:
        # max_turns caps the manager's model calls, so it cannot loop forever.
        result = await Runner.run(manager, workspace.research_question, context=workspace, max_turns=15)
        for line in result.final_output.decisions:  # the manager explains each decision; shown in the steps
            workspace.log("Manager", line)
        answer = result.final_output.answer_for_user
    except MaxTurnsExceeded:
        workspace.log("Python", "the manager used all 15 turns")

    # Rule enforced by code: every report must be verified, with a gap check for every gap. The manager
    # is an LLM and can forget to call Agent 3, so if that happened, Python runs Agent 3 itself.
    not_verified = workspace.verification is None or skipped_gap_checks(workspace)
    if workspace.gap_report is not None and not_verified:
        workspace.log("Python", "the manager did not verify the report, so Python runs Agent 3")
        verdict = await run_agent_3(workspace)
        if verdict["verdict"] == "revise" and workspace.runs["agent_2"] < MAX_GAP_RUNS:
            await run_agent_2(workspace, verdict["feedback_for_agent_2"])
            await run_agent_3(workspace)
    return answer


# %% 4. Report generation: the readable answer printed in the terminal (last box of the team's pipeline)
GAP_TYPES = {"conflict_between_papers": "papers disagree", "inferred_across_papers": "shared weakness",
             "stated_by_authors": "stated by the authors"}


def make_report(workspace, answer):
    """Turn the checked gap report and Agent 3's verdict into plain text. Python only, no LLM."""
    report = workspace.gap_report
    verdict = workspace.verification
    lines = [f"Question: {workspace.research_question}"]
    if workspace.papers:
        lines += ["", "Papers found"]
        for paper in workspace.paper_links():
            lines.append(f"  {paper['paper_id']} ({paper['year']}) {paper['title']}")
            lines.append(f"     {paper['link']}")

    if report is None:  # stopped early (not a research question, or no papers found)
        lines += ["", str(answer)]
        return "\n".join(lines)

    # The gaps, each with its quotes and Agent 3's gap check.
    checks = {}
    if verdict:  # always there, unless the run crashed before Agent 3 finished
        for check in verdict["gap_checks"]:
            checks[check["gap_number"]] = check
    lines += ["", f"Gaps ({report['coverage'].replace('_', ' ')} by the papers)"]
    for number, gap in enumerate(report["gaps"], start=1):
        lines.append(f"  {number}. {gap['description']}")
        lines.append(f"     Type: {GAP_TYPES[gap['type']]}, {gap['confidence']} confidence")
        for item in gap["evidence"]:
            lines.append(f"     {item['paper_id']}: \"{item['quote']}\"")
        lines.append(f"     Gap check: {gap_check_text(checks.get(number))}")

    lines += ["", "Missing data"]
    for line in report["missing_data"] or ["none"]:
        lines.append(f"  - {line}")
    lines += ["", "Security flags"]
    for line in report["security_flags"] or ["none"]:
        lines.append(f"  - {line}")
    if verdict is None:
        lines += ["", f"Stopped before Agent 3 finished: {answer}"]
        return "\n".join(lines)
    if verdict["verdict"] == "accept":
        lines += ["", "Verdict: accept (all quotes verified)"]
    else:
        wrong_quotes = len(verdict["unverified_quotes"])
        weak_gaps = len(verdict["unsupported_gaps"])
        lines += ["", f"Verdict: revise ({wrong_quotes} quotes not found, {weak_gaps} gaps not fully supported)"]
    lines += ["", "References"]
    for reference in verdict["references"]:
        lines.append(f"  - {reference}")
    return "\n".join(lines)


def gap_check_text(check):
    """One line: still open or possibly addressed, and how many other papers were read."""
    if check is None or check["status"] == "not_checked":
        return "not checked"
    read = f"{check['papers_checked']} other papers read: {sources_text(check['by_source'], check['unreachable'])}"
    if check["status"] == "still_open":
        return f"still open ({read})"
    lines = [f"possibly addressed ({read})", f"       {check['reason']}"]
    for paper in check["may_address"]:
        lines.append(f"       {paper['title']} ({paper['year']}) {paper['link']}")
    return "\n".join(lines)


# %% 5. Run one question, print the steps and the report, and save them in results/
def run(question, mode, name):
    """Run the team once. The printed steps are the trace; a failed run still saves its result."""
    print(f"\n\nTest {name} ({mode} mode)\n")
    workspace = Workspace(research_question=question)  # fresh shared workspace for every run
    answer = None
    error = None
    try:
        if mode == "static":
            answer = run_async(run_static(workspace))  # one shared event loop (see helpers.py)
        else:
            answer = run_async(run_dynamic(workspace))
    except Exception as problem:  # the steps and result are still saved
        error = f"{type(problem).__name__}: {problem}"
    report_text = make_report(workspace, answer or error)
    runs = workspace.runs
    print(f"\n{report_text}\n\nAgent 1 ran {runs['agent_1']}x, Agent 2 ran {runs['agent_2']}x, "
          f"Agent 3 ran {runs['agent_3']}x")

    # Save the report and everything the agents produced in results/.
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / f"{name}_report.txt").write_text(report_text, encoding="utf-8")
    result = {
        "name": name,
        "mode": mode,
        "model": MODEL,
        "research_question": question,
        "answer": answer,
        "error": error,
        "agent_runs": workspace.runs,
        "steps": workspace.steps,
        "step_times": workspace.step_times,
        "papers": workspace.paper_links(),
        "search": workspace.search,
        "gap_report": workspace.gap_report,
        "verification": workspace.verification,
    }
    path = HERE / "results" / f"{name}_result.json"
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved in results/{name}_report.txt")


# %% 6. Command line: python main.py --test T1_static | --all | --question "..." --mode dynamic
if __name__ == "__main__":
    tests = json.loads((HERE / "test_prompts.json").read_text(encoding="utf-8"))
    parser = argparse.ArgumentParser()
    parser.add_argument("--test")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--question")
    parser.add_argument("--mode", choices=["static", "dynamic"], default="dynamic")
    args = parser.parse_args()

    if not os.getenv("OPENAI_API_KEY"):  # helpers.py loads it from .env
        raise SystemExit("Copy .env.example to .env and paste your OPENAI_API_KEY.")
    if args.question:
        run(args.question, args.mode, "my_question")
    for test in tests:
        if args.all or test["id"] == args.test:
            run(test["question"], test["mode"], test["id"])
    if not (args.question or args.all or args.test):
        for test in tests:
            print(f"{test['id']:<18} {test['mode']:<8} {test['scenario']}")
        print('\nRun: python main.py --test T1_static   (or --all, or --question "..." --mode static)')
