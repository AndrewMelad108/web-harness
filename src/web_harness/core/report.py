"""Plain-text messages for the Lead to show the user: plans, questions and the review pack."""

from __future__ import annotations

from typing import Any

from ..detectors.base import Finding, Severity
from .ledger import Usage
from .tasks import Task, TaskType

# What the checks measure after the builds and the detectors, in the order it is told.
EXTRA_CHECKS = ("smoke", "access", "proof", "strength")

ICON = {"verified": "✓", "unverified": "⚠", "failed": "✗"}
CHECK_ICON = {"passed": "✓", "could_not_check": "⚠", "failed": "✗"}
BROWSER_STATUS = {
    "PASS": "PASS",
    "FAIL": "FAIL",
    "PARTIAL": "PARTIAL (not everything was shown)",
    "NOT_RUN": "did not run",
    "STOPPED": "stopped by you",
}


def model_choice(d: dict[str, Any]) -> str:
    """'implementer claude opus, high effort' from a model decision or a task.models entry."""
    text = f"{d.get('role', '')} {d.get('provider')} {d.get('model') or 'default'}".strip()
    if d.get("effort") and d.get("effort") != "default":
        text += f", {d['effort']} effort"
    return text


def questions(task: Task, data: dict[str, Any], max_rounds: int) -> str:
    lines = [
        f"Task {task.id}: the Planner has questions (round "
        f"{task.counters['question_rounds']} of {max_rounds})."
    ]
    lines += [f"{i}. {q}" for i, q in enumerate(data.get("questions", []), start=1)]
    lines.append(
        "Next (Lead only — present these questions to the user in their language as a plain "
        "chat message, never raw JSON): then save answers with `web-harness task answer -`."
    )
    return "\n".join(lines)


def plan(task: Task, data: dict[str, Any]) -> str:
    lines = [
        f"Task {task.id} plan v{task.counters['plan_version']} (size {task.size})",
        "",
        "You asked:",
    ]
    lines += [f"- {item}" for item in data.get("you_asked", [])]
    lines += ["", "I'll do:"]
    lines += [f"{s['n']}. {s['text']}" for s in data.get("steps", [])]
    lines += ["", "Done when:"]
    lines += [f"AC{a['id']}. {a['text']} ({a['evidence']})" for a in data.get("acceptance", [])]
    if data.get("assumptions"):
        lines += ["", "Assumptions:"] + [f"- {a}" for a in data["assumptions"]]
    if data.get("risks"):
        lines += ["", "Risks:"] + [f"- {r}" for r in data["risks"]]
    lines += [
        "",
        "Next (Lead only — do not paste raw JSON or these commands): present this plan to the "
        "user in their language as a simple chat message (what they asked, what the team will "
        "do, and how it will be verified). If they approve: `web-harness task approve`. "
        "To change it: `web-harness task revise -` with their feedback.",
    ]
    return "\n".join(lines)


PLACES = 5  # that are named for one finding


def findings_text(findings: list[Finding], limit: int = 15) -> str:
    """One line for each finding, and one for all the places that have the same finding."""
    if not findings:
        return "None."
    same: dict[tuple[str, str], list[Finding]] = {}
    for finding in findings:
        same.setdefault((str(finding.severity), finding.message), []).append(finding)
    lines = []
    for (severity, message), found in same.items():
        places = list(dict.fromkeys(f.where() for f in found))
        if len(places) > PLACES:
            places[PLACES:] = [f"{len(places) - PLACES} more"]
        lines.append(f"- [{severity}] {', '.join(places)}: {message}")
    if len(lines) > limit:
        lines[limit:] = [f"- ... and {len(lines) - limit} more"]
    return "\n".join(lines)


def github_lines(findings: list[Finding]) -> list[str]:
    """GitHub Actions shows these next to the lines of a pull request. A text from the
    project must not end the command early, so its special characters are encoded."""
    levels = {"critical": "error", "warning": "warning"}

    def text(value: str) -> str:
        return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")

    def option(value: str) -> str:
        return text(value).replace(":", "%3A").replace(",", "%2C")

    lines = []
    for f in findings:
        where = f"file={option(f.file)}" + (f",line={f.line}" if f.line else "")
        message = text(f.message + (f"\n{f.hint}" if f.hint else ""))
        level = levels.get(str(f.severity), "notice")
        lines.append(f"::{level} {where},title={option('web-harness ' + f.detector)}::{message}")
    return lines


def browser_test_text(data: dict[str, Any], current_tree: str) -> str:
    """An agent's browser test: the core's verdict, each check with its files, the issues."""
    status = str(data.get("status", "?"))
    where = data.get("browser") or "a browser"
    by = f"{data['provider']}, " if data.get("provider") else ""
    stale = data.get("tree") and data["tree"] != current_tree
    lines = [
        f"Browser test ({by}{where}): {BROWSER_STATUS.get(status, status)}"
        + (" (files changed after this test)" if stale else "")
    ]
    if data.get("summary"):
        lines.append(str(data["summary"]))
    lines += [f"- {reason}" for reason in data.get("reasons", [])]
    for check in data.get("checks", []):
        icon = CHECK_ICON.get(check.get("result"), "⚠")
        ac = f"AC{check['ac']}. " if check.get("ac") is not None else ""
        files = ", ".join(check.get("evidence", [])) or "no file"
        lines.append(f"{icon} {ac}{check.get('what', '')}: {files}")
    for issue in data.get("issues", []):
        files = ", ".join(issue.get("evidence", []))
        lines.append(
            f"- [{issue.get('severity')}] {issue.get('problem')} (steps: {issue.get('steps')})"
            + (f" {files}" if files else "")
        )
    if data.get("crashes"):
        lines.append(f"The app broke during the test: {data['crashes'][0]}")
    if data.get("console"):
        lines.append(f"Also in the console: {data['console'][0]}")
    regression = data.get("regression") or {}
    if regression.get("status") in ("PASS", "ENVIRONMENT"):
        lines.append(str(regression.get("message", "")))
    if data.get("specs"):
        names = ", ".join(path.rsplit("/", 1)[-1] for path in data["specs"])
        lines.append(
            f"Playwright tests the tester wrote: {names}. To add them to the project's browser "
            "tests: web-harness e2e keep"
        )
    if data.get("rejected"):
        lines.append("Not kept as evidence: " + "; ".join(data["rejected"][:5]))
    if data.get("created"):
        lines.append("The tester left in the app's data: " + "; ".join(data["created"][:5]))
    return "\n".join(lines)


def tokens(usage: Usage) -> str:
    text = f"{usage.billable_tokens:,} tokens"
    if usage.cache_read_tokens:
        text += f" (+{usage.cache_read_tokens:,} cached)"
    if usage.cost_usd:
        text += f", ${usage.cost_usd:.2f}"
    return text


def duration(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    if total < 60:
        return f"{total}s"
    minutes, rem = divmod(total, 60)
    if minutes < 60:
        return f"{minutes}m {rem}s" if rem else f"{minutes}m"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes}m" if minutes else f"{hours}h"


def spend_breakdown(runs: list[dict[str, Any]]) -> list[str]:
    """Per-agent (role/provider/profile/model) and per-provider token & cost breakdown."""
    if not runs:
        return []
    by_agent: dict[tuple[str, str, str], dict[str, Any]] = {}
    by_provider: dict[tuple[str, str], dict[str, Any]] = {}
    for run in runs:
        role = str(run.get("role") or "?")
        provider = str(run.get("provider") or "?")
        profile = str(run.get("profile") or "")
        model = str(run.get("model") or "")
        raw_usage = run.get("usage")
        usage = Usage(**raw_usage) if isinstance(raw_usage, dict) else Usage()
        secs = float(run.get("duration_s") or 0.0)

        a_key = (role, provider, profile)
        a_slot = by_agent.setdefault(
            a_key, {"usage": Usage(), "runs": 0, "duration_s": 0.0, "models": []}
        )
        a_slot["usage"] = a_slot["usage"] + usage
        a_slot["runs"] += 1
        a_slot["duration_s"] += secs
        if model and model not in a_slot["models"]:
            a_slot["models"].append(model)

        p_key = (provider, profile)
        p_slot = by_provider.setdefault(p_key, {"usage": Usage(), "runs": 0, "duration_s": 0.0})
        p_slot["usage"] = p_slot["usage"] + usage
        p_slot["runs"] += 1
        p_slot["duration_s"] += secs

    lines = ["Spent by agent:"]
    for (role, provider, profile), info in by_agent.items():
        who = f"{provider}/{profile}" if profile else provider
        meta = [who]
        if info["models"]:
            meta.append(", ".join(info["models"]))
        count = info["runs"]
        meta.append(f"{count} run" if count == 1 else f"{count} runs")
        if info["duration_s"] > 0:
            meta.append(duration(info["duration_s"]))
        lines.append(f"- {role} ({', '.join(meta)}): {tokens(info['usage'])}")

    if len(by_provider) < len(by_agent):
        lines.append("Spent by provider:")
        for (provider, profile), info in by_provider.items():
            who = f"{provider} ({profile})" if profile else provider
            count = info["runs"]
            parts = [f"{count} run" if count == 1 else f"{count} runs"]
            if info["duration_s"] > 0:
                parts.append(duration(info["duration_s"]))
            lines.append(f"- {who}: {tokens(info['usage'])} ({', '.join(parts)})")
    return lines


def review_pack(
    task: Task,
    *,
    plan_data: dict[str, Any] | None,
    qa_data: dict[str, Any] | None,
    findings: list[Finding],
    diff_stat: str,
    usage: Usage,
    runs: list[dict[str, Any]],
    current_tree: str,
    commit_message: str | None = None,
    crashes: list[Any] | None = None,
    browser: dict[str, Any] | None = None,
    plan_note: list[str] | None = None,
) -> str:
    lines = [f"Review pack: task {task.id}, {task.title} ({task.type}, size {task.size})", ""]
    if task.ablated:
        lines += [f"Eval run: turned off {', '.join(task.ablated)}.", ""]
    if plan_data and plan_data.get("you_asked"):
        lines += ["You asked:"] + [f"- {item}" for item in plan_data["you_asked"]] + [""]
    if task.changes_asked:
        lines += ["Then you asked for:"] + [f"- {item}" for item in task.changes_asked] + [""]
    lines += ["What changed (risky files first, then code, texts, tests, generated files):"]
    lines += [diff_stat.strip() or "(no file changes)", ""]
    if plan_note:
        lines += [*plan_note, ""]
    if task.user_files:
        shown = ", ".join(task.user_files[:8]) + (" ..." if len(task.user_files) > 8 else "")
        lines += [f"Your own edits in this task (checked and reviewed too): {shown}", ""]
    checks = task.latest_receipt("checks")
    if checks:
        fresh = "" if checks["tree"] == current_tree else " (files changed after this run)"
        lines.append(f"Checks: {checks['status']}{fresh}")
        lines += [f"- {checks[x]['message']}" for x in EXTRA_CHECKS if checks.get(x)]
        lines += [f"- Note: {note}" for note in checks.get("notes", [])]
    qa = task.latest_receipt("qa")
    changed_after = False
    if qa:
        changed_after = qa["tree"] != current_tree
        fresh = " (files changed after this review)" if changed_after else ""
        same = " Same vendor as the author: weaker review." if qa.get("same_vendor") else ""
        lines.append(f"QA ({qa.get('provider', '?')}): {qa['status']}{fresh}.{same}")
    elif checks and checks["tree"] != current_tree:
        changed_after = True
    chosen = [d for d in task.decisions if d["what"] == "model" and d.get("provider")]
    if chosen:
        lines.append(
            "Models chosen for this task: "
            + "; ".join(f"{model_choice(d)} ({d['reason']})" for d in chosen[-3:])
        )
    if qa_data:
        criteria = {a["id"]: a for a in qa_data.get("acceptance", [])}
        if plan_data and plan_data.get("acceptance"):
            lines += ["", "Acceptance criteria:"]
            for ac in plan_data["acceptance"]:
                verdict = criteria.get(
                    ac["id"], {"status": "unverified", "evidence": "not reviewed"}
                )
                icon = ICON.get(verdict["status"], "⚠")
                lines.append(f"{icon} AC{ac['id']}. {ac['text']}: {verdict['evidence']}")
        if qa_data.get("findings"):
            lines += ["", "QA findings:"]
            lines += [
                f"- [{f['severity']}] {f['file']}:{f.get('line') or '?'} {f['problem']}"
                for f in qa_data["findings"]
            ]
    if browser:
        lines += ["", browser_test_text(browser, current_tree)]
    shown = [f for f in findings if f.severity != Severity.INFO]
    if shown:
        lines += ["", "Detector findings:", findings_text(shown)]
    waived = [d for d in task.decisions if d["what"] == "waive"]
    if waived:
        lines += ["", "Waived by you:"] + [f"- {d['item']}: {d['reason']}" for d in waived]
    switched = [r for r in runs if r.get("status") not in ("ok",)]
    lines += ["", f"Cost: {tokens(usage)} in {len(runs)} agent runs."]
    lines += spend_breakdown(runs)
    if switched:
        lines.append(
            "Provider problems: "
            + "; ".join(f"{r['provider']} {r['status']}" for r in switched[:5])
        )
    if crashes:
        lines += ["", f"Errors in your preview since the change was ready: {len(crashes)}"]
        lines += [f"- {crash.short()}" for crash in crashes[:5]]
    elif crashes is not None:
        lines.append("Errors in your preview since the change was ready: none.")
    if task.verified_by:
        lines.append(f"Tried in a browser by: {task.verified_by}.")
    else:
        lines += [
            "",
            "Tried in a browser: not yet. Ask the user to try it (`web-harness preview` "
            "opens the app), then record it "
            "with `web-harness task tested --by user` (or not_tested). If they ask an "
            "agent to try it: `web-harness task browser-test --note -`.",
        ]
    if commit_message:
        lines += ["", f"Suggested commit message (the project's style): {commit_message}"]
    if changed_after and task.type != TaskType.REVIEW:
        lines += [
            "",
            "Files changed after the checks or the review. To check and review them too: "
            "`web-harness task include-edits`. Or close it as it is.",
        ]
    lines += [
        "",
        "Next: the user decides: close (optionally with a commit), push, request a "
        "change, or roll back.",
    ]
    return "\n".join(lines)
