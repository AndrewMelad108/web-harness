"""The task flow: plan, implement, check, review, report, close.

Every step is deterministic code around one agent call at most. The Lead calls these
through the CLI and shows the user what they print.
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import signal
import subprocess
import sys
import time
import traceback
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .. import accounts, architecture, codemap, config, conventions, mcp, proc, skills, testaccounts
from ..config.schema import EFFICIENCY_MODES, ROLES, VENDOR
from ..debuglog import DebugLog
from ..detectors import Finding, Severity, run_all
from ..detectors.base import DiffContext, build_context
from ..guard.globs import matches
from ..paths import ProjectPaths, find_project_root
from ..platforms import quiet, red_first, strength
from ..platforms.browser import app as browser_app
from ..platforms.browser import e2e, stage
from ..platforms.browser.cdp import CdpError
from ..platforms.browser.smoke import smoke_launch
from ..platforms.detect import detect, unchecked
from ..platforms.js import checks as js_checks
from ..platforms.python import access
from ..platforms.python import checks as python_checks
from ..platforms.results import CheckResult, Crash
from ..providers import REGISTRY
from ..providers import models as provider_models
from ..providers import profiles as provider_profiles
from ..providers.base import AgentCall, Provider
from ..providers.fallback import Health, settings_role
from ..providers.runner import RoleOutcome, model_for, run_role
from ..providers.schemas import ROLE_SCHEMAS
from ..redact import redact
from ..rules.generator import render
from ..sources import short_list
from . import (
    board,
    browser_session,
    change_map,
    evidence,
    lead_usage,
    lessons,
    metrics,
    report,
    scenario,
    snapshot,
)
from .ledger import Ledger, Usage
from .locks import LockBusy, file_lock, pid_alive
from .tasks import (
    COMPONENTS,
    TERMINAL,
    TRANSITIONS,
    VERIFIED_BY,
    Limits,
    Size,
    State,
    Task,
    TaskError,
    TaskStore,
    TaskType,
    escalate,
    lean_review,
    now_iso,
)

MAX_DIFF_CHARS = 120_000
COMPACT_DIFF_CHARS = 50_000
EXTERNAL_HINTS = ("http://", "https://", "figma", "notion", "sentry", "linear", "jira", "zoho")
THOROUGH_HINTS = (
    "migration",
    "migrate",
    "schema",
    "database",
    "sql",
    "auth",
    "oauth",
    "payment",
    "checkout",
    "billing",
    "security",
    "encryption",
    "permission",
    "cookie",
    "cors",
    "session",
    "csrf",
    "webhook",
    "middleware",
    "service worker",
    "refactor",
    "rewrite",
    "architecture",
    "memory leak",
    "قاعدة بيانات",
    "دفع",
    "صلاحيات",
    "تسجيل دخول",
    "تشفير",
    "إعادة هيكلة",
    "ريفاكتور",
)
BALANCED_HINTS = (
    "all pages",
    "all screens",
    "every page",
    "every screen",
    "entire app",
    "whole app",
    "multiple modules",
    "across",
    "redesign",
    "from scratch",
    "new module",
    "end-to-end",
    "plan",
    "design",
    "compare",
    "options",
    "كل الشاشات",
    "كل الصفحات",
    "المشروع كله",
    "من الصفر",
    "موديول جديد",
    "خطة",
)
FAST_MAX_FILES = 6


def choose_efficiency_mode(
    title: str, request: str, task_type: TaskType, size: Size
) -> tuple[str, str]:
    """Zero-token classifier that picks fast, balanced, or thorough for a task."""
    text = f"{title}\n{request}".lower()
    if size == Size.L or task_type == TaskType.UPGRADE:
        why = "large task" if size == Size.L else "upgrade task"
        return "thorough", why
    if hit := next((k for k in THOROUGH_HINTS if k in text), None):
        return "thorough", f"high-risk area ({hit})"
    if size == Size.S:
        return "fast", "small localized task"
    # Size.M: use balanced when broad scope, external references, or long spec; else fast.
    if hit := next((k for k in EXTERNAL_HINTS if k in text), None):
        return "balanced", f"references external context ({hit})"
    if hit := next((k for k in BALANCED_HINTS if k in text), None):
        return "balanced", f"broader scope ({hit})"
    if len(request.strip()) > 500:
        return "balanced", "detailed multi-part specification"
    return "fast", "clear localized medium task"


WORKING_STATES = frozenset(
    {State.IMPLEMENTING, State.CHECKING, State.QA, State.QA_FAILED, State.BROWSER_TEST}
)
CONTINUE_NOTE = "Continue the plan: check what is already done, then finish the rest."
EDITS_STOP = "files changed outside the team since its last step"
# Re-read at each point where the Lead talks to the user, so the rules stay in view
# however long the conversation grows.
REMINDER = (
    "Reminder: you run the team and never edit the app's code while a task is open. "
    "Commit, push, waive, roll back, raise the budget or use a model outside the allowed "
    "list only when the user asks."
)
RUNNER_TOKEN_ENV = "WEB_HARNESS_RUNNER_TOKEN"


class HarnessError(RuntimeError):
    """A problem the user or the Lead can act on; the message says how."""


@dataclass
class StepResult:
    ok: bool
    message: str
    state: str | None = None
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class Harness:
    root: Path
    paths: ProjectPaths
    cfg: dict[str, Any]
    store: TaskStore
    ledger: Ledger
    log: DebugLog
    health: Health
    registry: dict[str, Provider]
    limits: Limits

    @classmethod
    def open(
        cls,
        start: Path | None = None,
        *,
        registry: dict[str, Provider] | None = None,
        require_setup: bool = True,
    ) -> Harness:
        root = find_project_root(start)
        if root is None:
            raise HarnessError("Not inside a git repository. Run this from your app's folder.")
        paths = ProjectPaths(root)
        if require_setup and not paths.config.exists():
            raise HarnessError("This project is not set up yet. Run: web-harness setup project")
        cfg = config.effective(config.load_global(), config.load_project(paths))
        debug = cfg.get("debug", {})
        return cls(
            root=root,
            paths=paths.ensure(),
            cfg=cfg,
            store=TaskStore(paths),
            ledger=Ledger(paths.dir / "usage.jsonl"),
            log=DebugLog(
                paths.debug,
                enabled=bool(debug.get("enabled", True)),
                retention_days=int(debug.get("retention_days", 14)),
            ),
            health=Health(),
            registry=registry or REGISTRY,
            limits=Limits.from_config(cfg),
        )

    # ---- small helpers ---------------------------------------------------------------

    def folder(self, task: Task) -> Path:
        return self.store.folder(task)

    def save_json(self, task: Task, name: str, data: Any) -> None:
        path = self.folder(task) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def load_json(self, task: Task, name: str) -> Any:
        path = self.folder(task) / name
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def read_text(self, task: Task, name: str) -> str:
        path = self.folder(task) / name
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def move(self, task: Task, target: State, note: str = "", tree: str | None = None) -> None:
        before = task.state
        self.store.move(task, target, self.limits, tree=tree, note=note)
        self.log.event("transition", task=task.id, frm=str(before), to=str(target), note=note)
        if before == State.BROWSER_TEST and target != State.BROWSER_TEST:
            browser_session.end(self.root)  # a browser session lives only in its browser test
        if target == State.REVIEW_READY:
            self.ready_since(task)
        if target in TERMINAL:
            runs = self.ledger.runs(task.id)
            lead = self.lead_spend(task)
            metrics.record(self.paths.metrics, metrics.task_metrics(task, runs, lead))
            try:  # the story of the task and its problems; never in the way of the move
                scenario.record(self.paths.dir, task, self.folder(task), runs, lead)
            except Exception as exc:  # noqa: BLE001
                self.log.event("error", task=task.id, error=f"scenario: {exc!r}")
            self.board_task_ended(task, done=target == State.CLOSED)

    def board_task_started(self, task: Task, card: str) -> None:
        """Give the card to the task. A board problem never stops a task that has started."""
        try:
            board.Board(self.paths).link(card, task.id)
        except Exception as exc:  # noqa: BLE001
            self.log.event("error", task=task.id, error=f"board: {exc!r}")

    def board_task_ended(self, task: Task, *, done: bool) -> None:
        """Move the task's card on the board. A board problem never stops a task."""
        try:
            board.Board(self.paths).task_ended(task.id, done=done)
        except Exception as exc:  # noqa: BLE001
            self.log.event("error", task=task.id, error=f"board: {exc!r}")

    def lead_spend(self, task: Task) -> Usage | None:
        """The Lead's own Claude Code spend while the task was open; None for another Lead.
        Every session the harness ran itself is the team's, not the Lead's."""
        if self.cfg.get("lead", {}).get("provider", "claude") != "claude":
            return None
        team = {str(run["session_id"]) for run in self.ledger.runs() if run.get("session_id")}
        dirs = [path for _, path in provider_profiles.profile_dirs(self.cfg, "claude")]
        end = datetime.now(UTC).isoformat()
        return lead_usage.for_task(self.root, task.created_at, end, team, dirs)

    def off(self, component: str) -> bool:
        """True when an eval run turned this part of the team off for the active task."""
        task = self.store.active()
        return task is not None and component in task.ablated

    def ready_since(self, task: Task) -> None:
        """Remember when the change was ready, so errors in the user's own preview of it
        are found (`web-harness preview`)."""
        self.save_json(task, "ready.json", {"at": time.time()})

    def preview_errors(self, task: Task) -> list[Crash] | None:
        """Errors in the user's preview since the change was ready. None: no preview ran."""
        ready = self.load_json(task, "ready.json")
        return stage.preview_errors(self.root, float(ready["at"])) if ready else None

    def block(self, task: Task, reason: str) -> StepResult:
        """Stop and hand the task to the user. Moves to BLOCKED when that move is legal."""
        if task.state in TERMINAL:
            return StepResult(False, f"Task {task.id} is {task.state}.", str(task.state))
        if State.BLOCKED in TRANSITIONS[task.state]:
            self.move(task, State.BLOCKED, note=reason)
        else:
            self.log.event("stopped", task=task.id, state=str(task.state), reason=reason[:500])
        return StepResult(False, f"Task {task.id} needs the user: {reason}", str(task.state))

    def platforms(self) -> list[str]:
        configured = self.cfg.get("project", {}).get("platforms") or []
        return list(configured) or detect(self.root).platforms

    def project_rules(self, role: str = "") -> str:
        """The project's rules, then the chosen architecture (the rules win on conflict),
        then the installed skills that help this role."""
        rules = (
            self.paths.rules.read_text(encoding="utf-8").strip()
            if self.paths.rules.exists()
            else "(none yet)"
        )
        shape = self.architecture()
        if shape:
            rules += (
                "\n\n## Architecture for new code (the rules above win if they conflict)"
                f"\n\n{shape}"
            )
        return rules + (
            skills.role_note(self.root, role) if role and not self.off("skills") else ""
        )

    def architecture(self) -> str:
        return architecture.rules_text(self.cfg, self.platforms())

    def has_code_map(self) -> bool:
        return (
            not self.off("code_map")
            and codemap.enabled(self.cfg)
            and codemap.executable() is not None
        )

    def code_map(self, role: str) -> str:
        """Bring the code map up to date (no tokens), then its part of the role's prompt."""
        if not self.has_code_map():
            return ""
        fresh = codemap.refresh(self.root, self.cfg, self.log)
        return codemap.role_note(self.root, role, fresh=fresh)

    def user_language(self) -> str:
        lead = self.cfg.get("lead", {})
        return str(lead.get("language_label") or lead.get("language") or "English")

    def efficiency_mode(self, task: Task | None = None) -> str:
        if task is not None and task.efficiency_mode in ("fast", "balanced", "thorough"):
            return task.efficiency_mode
        mode = str((self.cfg.get("efficiency") or {}).get("mode") or "balanced")
        return mode if mode in EFFICIENCY_MODES else "balanced"

    def skip_planner(self, task: Task) -> bool:
        """Only a small task goes without a plan. A medium task always shows the user a
        plan to approve, in every efficiency mode."""
        return task.size == Size.S or "planner" in task.ablated

    def skip_qa(self, task: Task) -> bool:
        return "qa" in task.ablated or lean_review(task)

    def _disable_mcp(self, role: str, task: Task) -> bool:
        if role in ("implementer", "qa"):
            return True
        if role == "planner":
            if self.efficiency_mode(task) == "thorough":
                return False
            req = (task.request or "").lower()
            ticket_key = str((self.cfg.get("tickets") or {}).get("key") or "").strip().lower()
            has_ext = any(h in req for h in EXTERNAL_HINTS) or (
                bool(ticket_key) and f"{ticket_key}-" in req
            )
            return not has_ext
        return False

    def _effort(self, role: str, task: Task) -> str | None:
        if role == browser_session.ROLE:
            return None
        mode = self.efficiency_mode(task)
        if mode == "thorough":
            return None
        if task.size == Size.S:
            return "low"
        if task.size == Size.M:
            return "medium"
        return "high" if mode == "fast" else None

    def understanding(self, limit: int | None = None) -> str:
        if not self.paths.understanding.exists():
            return "(not scanned yet; read the code)"
        if limit is None:
            short = self.has_code_map() and self.efficiency_mode() != "thorough"
            limit = 2500 if short else 6000
        return self.paths.understanding.read_text(encoding="utf-8")[:limit]

    def add_answer(self, task: Task, title: str, text: str) -> None:
        """What the user said, for the next agent."""
        entry = f"{title}:\n{text.strip()}\n\n"
        before = self.read_text(task, "answers.md")
        (self.folder(task) / "answers.md").write_text(before + entry, encoding="utf-8")

    def budget_left(self, task: Task) -> int | None:
        """Remaining token budget, or None when token budget enforcement is off."""
        budget_cfg = self.cfg.get("budget", {})
        if not isinstance(budget_cfg, dict) or not budget_cfg.get("enabled", False):
            return None
        budget = int(budget_cfg.get(str(task.size), 0) or 0)
        if budget <= 0:
            return None
        extra = sum(int(d.get("tokens", 0)) for d in task.decisions if d["what"] == "budget")
        return budget + extra - self.ledger.total(task.id).billable_tokens

    def budget_exceeded(self, task: Task) -> bool:
        left = self.budget_left(task)
        return left is not None and left <= 0

    def work_dir(self, task: Task, role: str) -> Path:
        """The private folder for a role's next run (its files, a tester's evidence)."""
        runs = self.paths.dir / "runs" / task.id
        number = len(list(runs.glob(f"{role}-*"))) + 1 if runs.exists() else 1
        return runs / f"{role}-{number}"

    def run_agent(
        self,
        task: Task,
        role: str,
        prompt: str,
        *,
        resume_prompt: str | None = None,
        write: bool = False,
        author_vendor: str | None = None,
        work: Path | None = None,
        timeout_s: float | None = None,
        only: frozenset[str] | None = None,
        only_why: str = "",
    ) -> RoleOutcome:
        work = work or self.work_dir(task, role)
        tester = role == browser_session.ROLE
        # A browser test starts fresh each time: what it saw before must not color it.
        previous = {} if tester else task.agents.get(role, {})
        chosen = task.models.get(settings_role(role)) or {}
        limit = float(self.cfg.get("limits", {}).get("agent_timeout_min", 30)) * 60
        disable_mcp = self._disable_mcp(role, task)
        effort = chosen.get("effort") or self._effort(role, task)

        def make_call(provider: str) -> AgentCall:
            model = chosen.get("model") if chosen.get("provider") == provider else None
            profile = provider_profiles.selected(self.cfg, provider)
            profile_id = profile.id if profile is not None else ""
            same_agent = (
                previous.get("provider") == provider and previous.get("profile", "") == profile_id
            )
            resume_id = previous.get("session") if same_agent else None
            turn_prompt = resume_prompt if (resume_id and resume_prompt) else prompt
            return AgentCall(
                role=role,
                prompt=turn_prompt,
                cwd=self.root,
                work_dir=work,
                write=write,
                model=model or model_for(self.cfg, provider, role, str(task.size)),
                schema=ROLE_SCHEMAS[role],
                resume=resume_id,
                timeout_s=timeout_s or limit,
                env={
                    **quiet.ENV,
                    **(profile.env() if profile is not None else {}),
                    "WEB_HARNESS_ROLE": role,
                    "WEB_HARNESS_TASK": task.id,
                },
                allowed_tools=tuple(mcp.claude_agent_tools(self.root, write, tester=tester))
                if provider == "claude" and not disable_mcp
                else (),
                disable_mcp=disable_mcp,
                effort=effort,
                profile=profile_id,
                expected_email=profile.email if profile is not None else "",
            )

        outcome = run_role(
            role,
            make_call,
            self.cfg,
            registry=self.registry,
            health=self.health,
            ledger=self.ledger,
            log=self.log,
            task_id=task.id,
            author_vendor=author_vendor,
            prefer=chosen.get("provider"),
            only=only,
            only_why=only_why or "cannot do this step",
        )
        if outcome.result is not None and outcome.result.ok:
            agent_info: dict[str, Any] = {
                "provider": outcome.result.provider,
                "session": outcome.result.session_id,
            }
            active_profile = provider_profiles.selected_id(self.cfg, outcome.result.provider)
            if active_profile:
                agent_info["profile"] = active_profile
            task.agents[role] = agent_info
        return outcome


# ---- starting a task -------------------------------------------------------------------


def start_task(
    h: Harness,
    title: str,
    request: str,
    task_type: TaskType,
    size: Size,
    *,
    on_dirty: str | None = None,
    pr: int | None = None,
    card: str = "",
) -> StepResult:
    if card:
        board.Board(h.paths).get(card)  # a wrong card stops here, before anything starts
    if (active := h.store.active()) is not None:
        return StepResult(
            False,
            f"Task {active.id} is still {active.state}. Finish it, or cancel it with "
            "`web-harness task cancel`.",
            str(active.state),
        )
    snapshot.ensure_excluded(h.root)
    head = snapshot.head(h.root)
    tree = snapshot.write_tree(h.root)
    head_tree = snapshot.tree_of(h.root, head)
    dirty = [c.path for c in snapshot.changed_files(h.root, head_tree, tree)]
    if dirty and task_type != TaskType.REVIEW and on_dirty != "continue":
        if on_dirty == "abort":
            return StepResult(False, "Stopped. Nothing was started.")
        listed = short_list(dirty, 5)
        return StepResult(
            False,
            f"You have uncommitted changes in {len(dirty)} file(s): {listed}.\n"
            "Ask the user: continue on top of them (they stay theirs; a rollback never touches "
            "them), or stop so they can commit or stash first.\n"
            "Then run the same command with `--on-dirty continue`, or stop.",
            data={"dirty": dirty},
        )
    task = h.store.create(title, request, task_type, size)
    configured_mode = h.efficiency_mode()
    auto_note = ""
    if configured_mode == "auto":
        resolved_mode, reason = choose_efficiency_mode(title, request, task_type, size)
        task.efficiency_mode = resolved_mode
        task.record_decision("efficiency_auto", resolved=resolved_mode, reason=reason)
        auto_note = f", mode auto -> {resolved_mode}: {reason}"
    else:
        task.efficiency_mode = configured_mode
    task.base_head, task.base_tree, task.agent_tree = head, tree, tree
    task.ablated = [c for c in COMPONENTS if c in (h.cfg.get("eval", {}).get("off") or [])]
    if task.ablated:
        task.record_decision("eval_off", components=task.ablated)
    if dirty:
        task.record_decision("continue_on_top", files=len(dirty))
    if pr is not None:
        # As the project's GitHub account, so a work repository is read with the work login.
        as_account = accounts.gh_env(h.root, h.cfg) or None
        diff = proc.run(["gh", "pr", "diff", str(pr)], cwd=h.root, env=as_account, timeout=120)
        if not diff.ok:
            h.store.move(task, State.CANCELLED, h.limits, note="could not read the PR")
            return StepResult(False, f"Could not read pull request #{pr}: {diff.stderr.strip()}")
        (h.folder(task) / "review.diff").write_text(diff.stdout, encoding="utf-8")
        task.record_decision("review_pr", pr=pr)
    elif task_type == TaskType.REVIEW:
        local = snapshot.diff(h.root, head_tree, tree)
        if not local.strip():
            h.store.move(task, State.CANCELLED, h.limits, note="nothing to review")
            return StepResult(False, "Nothing to review: no changes since the last commit.")
        (h.folder(task) / "review.diff").write_text(local, encoding="utf-8")
    h.store.save(task)
    h.log.event("transition", task=task.id, frm=None, to=str(task.state), note="created")
    if task_type == TaskType.QUESTION:
        h.move(task, State.CLOSED, note="questions are answered by the Lead directly")
        return StepResult(True, "Questions need no task: answer from the code directly.")
    if card:
        h.board_task_started(task, card)
    nxt = (
        "web-harness task step plan"
        if not h.skip_planner(task) and task_type not in (TaskType.REVIEW,)
        else "web-harness task run --background"
    )
    return StepResult(
        True,
        f"Started task {task.id} ({task.type}, size {task.size}{auto_note}).\nNext: {nxt}",
        str(task.state),
        {"task": task.id, "efficiency_mode": task.efficiency_mode},
    )


# ---- planning --------------------------------------------------------------------------


def plan_problems(data: dict[str, Any]) -> list[str]:
    """Zero-token plan check: the plan must be complete and traceable."""
    problems = []
    if not data.get("you_asked"):
        problems.append("you_asked is empty: restate the user's request as bullets.")
    acceptance = {a["id"] for a in data.get("acceptance", [])}
    if not acceptance:
        problems.append("There are no acceptance criteria.")
    if not data.get("steps"):
        problems.append("There are no steps.")
    used: set[int] = set()
    for step in data.get("steps", []):
        if not step.get("acs"):
            problems.append(f"Step {step['n']} serves no acceptance criterion.")
        unknown = set(step.get("acs", [])) - acceptance
        if unknown:
            problems.append(f"Step {step['n']} points to unknown criteria {sorted(unknown)}.")
        used |= set(step.get("acs", []))
    for missing in sorted(acceptance - used):
        problems.append(f"AC{missing} is not covered by any step.")
    return problems


def plan_step(h: Harness) -> StepResult:
    task = h.store.require_active()
    if task.state not in (State.CREATED, State.CHANGE_REQUESTED, State.BLOCKED, State.PLANNING):
        return StepResult(False, f"Task {task.id} is {task.state}; nothing to plan now.")
    if h.budget_exceeded(task):
        return h.block(task, BUDGET_MESSAGE)
    if task.state != State.PLANNING:
        h.move(task, State.PLANNING)
    final_round = task.counters["question_rounds"] >= h.limits.question_rounds
    answers_text = h.read_text(task, "answers.md").strip()
    language = h.user_language()
    prompt = render(
        "planner",
        platforms=", ".join(h.platforms()) or "web",
        language=language,
        request=task.request,
        understanding=h.understanding(),
        rules=h.project_rules("planner") + h.code_map("planner"),
        answers=answers_text or "(none)",
        round=task.counters["question_rounds"] + 1,
        max_rounds=h.limits.question_rounds,
    )
    if final_round:
        prompt += "\n\nThis is the last round: do not ask questions; state assumptions and plan."
    resume_prompt = None
    if answers_text:
        resume_prompt = (
            "## Latest answers and feedback from the user\n\n"
            f"{answers_text}\n\n"
            f"Round {task.counters['question_rounds'] + 1} of {h.limits.question_rounds}. "
            f"Write every user-facing field concisely in {language} "
            "(keep file paths and code names in English). "
            "Update your plan and return only the JSON object."
        )
        if final_round:
            resume_prompt += (
                " This is the last round: do not ask questions; state assumptions and plan."
            )
    outcome = h.run_agent(task, "planner", prompt, resume_prompt=resume_prompt)
    if not outcome.ok:
        return h.block(task, outcome.explain())
    data = outcome.result.data or {}
    h.store.save(task)
    if data.get("status") == "questions" and data.get("questions") and not final_round:
        h.save_json(task, f"questions-{task.counters['question_rounds'] + 1}.json", data)
        h.move(task, State.AWAITING_ANSWERS)
        return StepResult(
            True, report.questions(task, data, h.limits.question_rounds), str(task.state), data
        )
    if data.get("status") == "blocked":
        return h.block(task, data.get("blocked_reason") or "the Planner could not plan this task")
    problems = plan_problems(data)
    if problems:
        fix = "Your plan has these gaps. Return the corrected plan:\n- " + "\n- ".join(problems)
        outcome = h.run_agent(task, "planner", fix)
        if outcome.ok and outcome.result.data:
            data = outcome.result.data
            problems = plan_problems(data)
    task.add_receipt("plan_check", "-", "FAIL" if problems else "PASS", problems=problems)
    h.save_json(task, "plan.json", data)
    order = [Size.S, Size.M, Size.L]
    suggested = data.get("suggested_size")
    if suggested in order and order.index(Size(suggested)) > order.index(task.size):
        escalate(task, f"the Planner rated it {suggested}", Size(suggested))
    h.move(task, State.PLAN_READY)
    message = report.plan(task, data)
    if problems:
        message += "\n\nPlan check found gaps the Planner could not fix:\n- " + "\n- ".join(
            problems
        )
        message += "\nAsk the user to revise the plan (`web-harness task revise -`)."
    return StepResult(not problems, message, str(task.state), data)


BUDGET_MESSAGE = (
    "the token budget for this task is used up. The user can add more "
    "with `web-harness task budget <tokens>`."
)


def answer(h: Harness, text: str) -> StepResult:
    task = h.store.require_active()
    if task.state != State.AWAITING_ANSWERS:
        return StepResult(False, f"Task {task.id} is {task.state}, not waiting for answers.")
    h.add_answer(task, f"Round {task.counters['question_rounds']} answers", text)
    task.record_decision("answers", round=task.counters["question_rounds"])
    h.move(task, State.PLANNING)
    return StepResult(True, "Saved. Next: web-harness task run --background", str(task.state))


def approve_plan(h: Harness) -> StepResult:
    task = h.store.require_active()
    if task.state != State.PLAN_READY:
        return StepResult(False, f"Task {task.id} is {task.state}; there is no plan to approve.")
    task.record_decision("plan_approved", version=task.counters["plan_version"])
    h.move(task, State.APPROVED)
    return StepResult(
        True, "Plan approved. Next: web-harness task run --background", str(task.state)
    )


def revise_plan(h: Harness, feedback: str) -> StepResult:
    task = h.store.require_active()
    if task.state not in (State.PLAN_READY, State.BLOCKED):
        return StepResult(False, f"Task {task.id} is {task.state}; there is no plan to revise.")
    h.add_answer(task, f"Feedback on plan v{task.counters['plan_version']}", feedback)
    task.record_decision("revise_plan", text=feedback.strip()[:500])
    h.move(task, State.PLANNING, note="user asked for changes")
    return StepResult(True, "Saved. Next: web-harness task run --background", str(task.state))


# ---- implementing and checking -----------------------------------------------------------


def _plan_text(h: Harness, task: Task) -> str:
    data = h.load_json(task, "plan.json")
    if not data:
        return f"No written plan (small task). Do exactly this:\n{task.request}"
    lines = ["Steps:"] + [
        f"{s['n']}. {s['text']} (files: {', '.join(s['files'])})" for s in data.get("steps", [])
    ]
    lines += ["", "Acceptance criteria:"]
    lines += [
        f"AC{a['id']}. {a['text']} (evidence: {a['evidence']})" for a in data.get("acceptance", [])
    ]
    if data.get("assumptions"):
        lines += ["", "Assumptions:"] + [f"- {a}" for a in data["assumptions"]]
    lines += ["", "The user's request, for reference:", task.request]
    return "\n".join(lines)


def implement_step(h: Harness, fix: list[str] | None = None) -> StepResult:
    task = h.store.require_active()
    if h.budget_exceeded(task):
        return h.block(task, BUDGET_MESSAGE)
    if task.state != State.IMPLEMENTING:
        h.move(task, State.IMPLEMENTING, note="fixing" if fix else "")
    pending_path = h.folder(task) / "pending-fix.json"
    if pending_path.exists():
        fix = [*(fix or []), *json.loads(pending_path.read_text(encoding="utf-8"))]
        pending_path.unlink()
    fix_section = ""
    if fix:
        fix_section = "## Fix these first\n\n" + "\n".join(f"- {item}" for item in fix)
    prompt = render(
        "implementer",
        platforms=", ".join(h.platforms()) or "web",
        plan=_plan_text(h, task),
        rules=h.project_rules("implementer") + h.code_map("implementer"),
        fix_section=fix_section,
    )
    resume_prompt = (
        f"{fix_section}\n\n"
        "Fix only these issues in the current workspace without redoing unrelated work. "
        "Return only the JSON object: status (done, partial or cannot), summary, "
        "files_changed, tests_added, could_not, notes."
        if fix_section
        else None
    )
    before = snapshot.write_tree(h.root)
    outcome = h.run_agent(task, "implementer", prompt, resume_prompt=resume_prompt, write=True)
    after = snapshot.write_tree(h.root)
    changed = [c.path for c in snapshot.changed_files(h.root, before, after)]
    task.agent_files = sorted(set(task.agent_files) | set(changed))
    task.agent_tree = after
    h.log.event("snapshot", task=task.id, before=before, after=after, files=len(changed))
    if outcome.result is not None:
        h.save_json(
            task,
            f"implementer-{len(list(h.folder(task).glob('implementer-*'))) + 1}.json",
            outcome.result.data or {"text": outcome.result.text},
        )
    h.store.save(task)
    if not outcome.ok:
        return h.block(task, outcome.explain())
    data = outcome.result.data or {}
    if data.get("status") == "cannot" or (not changed and not fix and not task.agent_files):
        reason = "; ".join(data.get("could_not", [])) or data.get("summary") or "no files changed"
        return h.block(task, f"the Implementer could not do it: {reason}")
    h.move(task, State.CHECKING)
    note = (
        f" It could not do everything: {'; '.join(data['could_not'])}"
        if data.get("could_not")
        else ""
    )
    return StepResult(
        True, f"Implemented ({len(changed)} files changed).{note}", str(task.state), data
    )


def _overall(statuses: list[str]) -> str:
    for status in ("FAIL", "ENVIRONMENT", "PASS"):
        if status in statuses:
            return status
    return "SKIPPED"


def _test_strength(h: Harness, task: Task, tree: str, ctx: DiffContext) -> strength.Strength | None:
    """Deliberate mistakes in the change: do its tests notice them? (checks.mutation)"""
    checks = h.cfg.get("checks", {})
    mode = checks.get("mutation", "auto")
    if mode == "never" or (mode == "auto" and task.size == Size.S):
        return None
    minutes = float(checks.get("mutation_minutes", 3))
    return strength.measure(h.root, tree, ctx, h.cfg, minutes=minutes)


def _may_ask(h: Harness, task: Task, counter: str) -> bool:
    """Weak tests and open endpoints go back to the Implementer once, and once more after each
    change the user asks for. Some mistakes change nothing and some endpoints are open on
    purpose, so asking again and again would never end. One fix attempt always stays for a
    check that really fails."""
    rounds = task.counters.get(counter, 0)
    attempts_left = h.limits.build_fix_attempts - task.counters["build_fix_attempts"]
    return rounds <= len(task.changes_asked) and attempts_left >= 2


def build_checks(
    ctx: DiffContext, cfg: dict[str, Any], timeout_s: float
) -> list[tuple[str, CheckResult]]:
    """The project's own tools on the change, for each language it touches."""
    checks = (("JavaScript", js_checks.check), ("Python", python_checks.check))
    results = ((name, check(ctx.root, ctx, cfg, timeout_s=timeout_s)) for name, check in checks)
    return [(name, result) for name, result in results if result is not None]


def all_findings(ctx: DiffContext, cfg: dict[str, Any]) -> list[Finding]:
    """What the zero-token detectors say about the change."""
    return run_all(ctx, cfg=cfg) + js_checks.translations_parity(ctx)


def check_step(h: Harness) -> StepResult:
    """Zero-token gates on the current snapshot: build checks and detectors."""
    task = h.store.require_active()
    if task.state != State.CHECKING:
        return StepResult(False, f"Task {task.id} is {task.state}; nothing to check now.")
    tree = snapshot.write_tree(h.root)
    if "checks" in task.ablated:
        task.add_receipt("checks", tree, "SKIPPED", problems=[])
        h.store.save(task)
        h.log.event("check", task=task.id, status="SKIPPED")
        message = "Checks: SKIPPED (turned off for this eval run)."
        return StepResult(True, message, "SKIPPED", {"problems": [], "tree": tree})
    base = task.base_tree or snapshot.EMPTY_TREE
    ctx = build_context(h.root, base, tree)
    timeout = float(h.cfg.get("limits", {}).get("build_timeout_min", 20)) * 60
    builds = build_checks(ctx, h.cfg, timeout)
    findings = all_findings(ctx, h.cfg)
    waived = {d["item"] for d in task.decisions if d["what"] == "waive"}
    critical = [
        f
        for f in findings
        if f.severity == Severity.CRITICAL and f"{f.detector}:{f.where()}" not in waived
    ]
    for finding in findings:
        if finding.escalate:  # a risk: the size grows if it was small, and QA is certain
            escalate(task, f"{finding.detector}: {finding.message}")
    build_status = _overall([result.status for _, result in builds])
    extras: dict[str, Any] = {}
    extra_problems: list[str] = []
    if build_status == "PASS" and not critical and h.cfg.get("browser", {}).get("smoke_launch"):
        smoke = smoke_launch(h.root, h.cfg, h.folder(task) / "smoke.png")
        extras["smoke"] = {"status": smoke.status, "message": smoke.message}
        if smoke.status == "FAIL" and smoke.crash is not None:
            lines = "\n".join(smoke.crash.lines[:25])
            extra_problems.append(f"[crash] {smoke.message}\n{lines}")
    asked: list[str] = []  # what the Implementer is asked about, though nothing failed
    healthy = build_status == "PASS" and not critical and not extra_problems
    if healthy and h.cfg.get("checks", {}).get("access", True):
        entered = access.measure(h.root, tree, ctx, h.cfg)
        if entered is not None:
            extras["access"] = {"status": entered.status, "message": entered.message}
            if entered.status == "OPEN":
                escalate(task, "access: somebody gets into an endpoint without the right login")
                if _may_ask(h, task, "access_rounds"):
                    asked.append("access_rounds")
                    extra_problems += entered.problems()
            # Its own round: only with the test can the check find the open endpoint after it.
            if entered.untested and _may_ask(h, task, "access_test_rounds"):
                asked.append("access_test_rounds")
                extra_problems += entered.missing_tests()
    if healthy and task.type == TaskType.BUGFIX and h.cfg.get("checks", {}).get("proof", True):
        minutes = float(h.cfg.get("checks", {}).get("mutation_minutes", 3))
        proof = red_first.measure(h.root, ctx, h.cfg, minutes=minutes)
        if proof is not None:
            extras["proof"] = {"status": proof.status, "message": proof.message}
            # A small fix may have no test; a test that shows nothing is worth a second look.
            wanted = proof.status != "NO_TEST" or task.size != Size.S
            if proof.problems() and wanted and _may_ask(h, task, "proof_rounds"):
                asked.append("proof_rounds")
                extra_problems += proof.problems()
    if healthy:
        measured = _test_strength(h, task, tree, ctx)
        if measured is not None:
            extras["strength"] = {"status": measured.status, "message": measured.message}
            if measured.survived and _may_ask(h, task, "strength_rounds"):
                asked.append("strength_rounds")
                extra_problems += measured.problems()
    if build_status == "ENVIRONMENT":
        status = "ENVIRONMENT"
    elif build_status == "FAIL" or critical or extra_problems:
        status = "FAIL"
    else:
        status = "PASS"
    problems = [p.short() for _, result in builds for p in result.problems]
    problems += [f"[{f.detector}] {f.where()}: {f.message} {f.hint}".strip() for f in critical]
    problems += extra_problems
    h.save_json(task, "findings.json", [asdict(f) for f in findings])
    not_checked = unchecked(c.path for c in ctx.changes if c.status != "D")
    task.add_receipt(
        "checks",
        tree,
        status,
        builds={name: result.status for name, result in builds},
        problems=problems[:50],
        tasks=[step for _, result in builds for step in result.plan.tasks],
        notes=[note for _, result in builds for note in result.notes]
        + ([not_checked] if not_checked else []),
        **extras,
    )
    h.store.save(task)
    h.log.event(
        "check",
        task=task.id,
        status=status,
        builds={name: result.status for name, result in builds},
        critical=len(critical),
        findings=len(findings),
    )
    if len(builds) > 1:
        summary = "\n".join(f"{name}: {result.summary()}" for name, result in builds)
    elif builds:
        summary = builds[0][1].summary()
    else:
        summary = "No JavaScript or Python code changed, so there was nothing to build or test."
    if not_checked:
        summary += f"\n{not_checked}"
    for extra in extras.values():
        summary += f"\n{extra['message']}"
    message = f"Checks: {status}.\n{summary}"
    if critical:
        message += "\nCritical findings:\n" + report.findings_text(critical)
    data = {"problems": problems, "tree": tree, "asked": asked}
    return StepResult(status == "PASS", message, status, data)


# ---- QA ----------------------------------------------------------------------------------


def _diff_for_review(h: Harness, task: Task, tree: str) -> str:
    stored = h.read_text(task, "review.diff")
    if stored:
        diff = stored
    else:
        base = task.base_tree or snapshot.EMPTY_TREE
        changes = snapshot.changed_files(h.root, base, tree)
        # The risky files first: a long diff is cut at its end.
        order = change_map.reading_order(c.path for c in changes)
        if h.efficiency_mode(task) != "thorough":
            skip = [*(h.cfg.get("paths", {}).get("generated") or []), *change_map.LOCKS]
            keep = [f":(literal){c.path}" for c in changes if not matches(c.path, skip)]
            diff = snapshot.diff(h.root, base, tree, *keep, order=order) if keep else ""
        else:
            diff = snapshot.diff(h.root, base, tree, order=order)
    diff = redact(diff)
    cap = MAX_DIFF_CHARS if h.efficiency_mode(task) == "thorough" else COMPACT_DIFF_CHARS
    if len(diff) > cap:
        diff = diff[:cap] + "\n... (diff cut here: read the remaining files directly)"
    return diff


def _plan_note(h: Harness, task: Task, plan: dict[str, Any] | None, tree: str) -> list[str]:
    """What the change does beyond the plan you approved. A later request of yours goes beyond
    it too, and an edit of your own is yours."""
    if not plan or task.changes_asked:
        return []
    changes = snapshot.changed_files(h.root, task.base_tree or snapshot.EMPTY_TREE, tree)
    yours = set(task.user_files) - set(task.agent_files)
    return change_map.plan_note(plan, [c.path for c in changes if c.path not in yours])


def _asked(task: Task, plan: dict[str, Any]) -> str:
    """What the user asked, for the roles that judge the change."""
    text = "\n".join(f"- {x}" for x in plan.get("you_asked", [])) or task.request
    if task.changes_asked:
        text += (
            "\n\nAfter a review the user also asked for this. Where it differs from the list "
            "above or from the acceptance criteria, it wins. A part that is not done is a "
            "major finding:\n\n"
        ) + "\n".join(f"- {x}" for x in task.changes_asked)
    return text


def qa_step(h: Harness) -> StepResult:
    task = h.store.require_active()
    if task.state == State.CREATED and task.type == TaskType.REVIEW:
        h.move(task, State.QA)
    if task.state != State.QA:
        return StepResult(False, f"Task {task.id} is {task.state}; nothing to review now.")
    if h.budget_exceeded(task):
        return h.block(task, BUDGET_MESSAGE)
    tree = snapshot.write_tree(h.root)
    plan_data = h.load_json(task, "plan.json") or {}
    findings = h.load_json(task, "findings.json") or []
    checks = task.latest_receipt("checks")
    checks_text = (
        f"Build checks: {checks['status']} on this exact snapshot."
        if checks and checks["tree"] == tree
        else "No build checks were run on this snapshot."
    )
    if checks and checks.get("problems"):
        checks_text += "\n" + "\n".join(f"- {p}" for p in checks["problems"][:20])
    if checks and checks["tree"] == tree:
        for extra in report.EXTRA_CHECKS:
            if checks.get(extra):
                checks_text += f"\n{checks[extra]['message']}"
        checks_text += "".join(f"\n{note}" for note in _plan_note(h, task, plan_data, tree))
        skipped = [name for name, status in checks.get("builds", {}).items() if status == "SKIPPED"]
        checks_text += "".join(f"\n{name} build checks did not run here." for name in skipped)
    author = task.agents.get("implementer", {}).get("provider")
    prompt = render(
        "qa",
        language=h.user_language(),
        you_asked=_asked(task, plan_data),
        acceptance="\n".join(
            f"AC{a['id']}. {a['text']} (evidence: {a['evidence']})"
            for a in plan_data.get("acceptance", [])
        )
        or "No written criteria (small task): check that the request is fully done.",
        checks=checks_text,
        findings="\n".join(
            f"- [{f['severity']}] {f['file']}:{f.get('line') or ''} {f['message']}"
            for f in findings
        )
        or "None.",
        architecture=(
            h.architecture()
            or "Not chosen for this project: new code should follow the nearest existing code."
        )
        + skills.role_note(h.root, "qa")
        + h.code_map("qa"),
        diff=_diff_for_review(h, task, tree),
    )
    outcome = h.run_agent(task, "qa", prompt, author_vendor=VENDOR.get(author or ""))
    if not outcome.ok:
        return h.block(task, outcome.explain())
    data = outcome.result.data or {}
    verdict = data.get("verdict", "FAIL")
    unsupported = [
        f
        for f in data.get("findings", [])
        if f["severity"] in ("critical", "major") and not (f.get("file") and f.get("repro"))
    ]
    if unsupported and verdict == "PASS":
        verdict = "CONCERNS"
    # One file per review, in order: a review after a change request is a new file, not
    # a rewrite of the last one (the QA round counter only counts failed rounds).
    review_number = sum(1 for r in task.receipts if r["kind"] == "qa") + 1
    h.save_json(task, f"qa-{review_number}.json", data)
    h.save_json(task, "qa.json", data)
    task.add_receipt(
        "qa", tree, verdict, provider=outcome.provider, same_vendor=outcome.same_vendor_review
    )
    h.store.save(task)
    if verdict == "FAIL" and task.type != TaskType.REVIEW:
        h.move(task, State.QA_FAILED)
    else:
        h.move(task, State.REVIEW_READY, tree=tree)
    lines = [f"QA ({outcome.provider}): {verdict}. {data.get('summary', '')}".strip()]
    lines += [
        f"- [{f['severity']}] {f['file']}:{f.get('line') or '?'} {f['problem']}"
        for f in data.get("findings", [])
    ]
    return StepResult(verdict != "FAIL", "\n".join(lines), str(task.state), data)


# ---- browser test ---------------------------------------------------------------------------

NOT_SET_UP = "Playwright MCP is not set up for it"
VIEWPORTS = ("desktop", "mobile")


def _no_app(h: Harness) -> str:
    """Why the harness cannot open this project's app, or ""."""
    try:
        browser_app.plan(h.root, h.cfg)
    except browser_app.AppError as exc:
        return str(exc).splitlines()[0].rstrip(".")
    return ""


def _run_e2e(h: Harness, url: str) -> e2e.SuiteRun:
    return e2e.run_suite(
        h.root,
        url,
        app=str(h.cfg.get("web", {}).get("app") or ""),
        account=str(h.cfg.get("browser", {}).get("e2e_account") or ""),
    )


def run_regression(h: Harness) -> StepResult:
    """Start the app and run the project's own browser tests on it, for zero tokens. You
    start it; no agent does."""
    if not e2e.suite(h.root, str(h.cfg.get("web", {}).get("app") or "")):
        return StepResult(False, "The project has no Playwright or Cypress tests.")
    try:
        with browser_app.running(h.root, h.cfg) as app:
            run = _run_e2e(h, app.url)
            notes = app.notes
    except browser_app.AppError as exc:
        return StepResult(False, f"The browser tests did not run: {exc}")
    h.log.event("e2e", status=run.status)
    lines = [run.message, *notes]
    lines += [
        f"{'✓' if spec.status == 'PASS' else '✗'} {spec.name}"
        + (f": {spec.message}" if spec.message else "")
        for spec in run.specs
    ]
    return StepResult(run.status == "PASS", "\n".join(lines), run.status, run.as_dict())


def proposed_specs(h: Harness) -> tuple[Task | None, list[Path]]:
    """The browser tests the tester wrote in the active task."""
    task = h.store.active()
    if task is None:
        return None, []
    folder = h.folder(task) / "e2e"
    return task, sorted(folder.glob("*.spec.ts")) if folder.is_dir() else []


def browser_test_due(h: Harness, task: Task) -> bool:
    """Setup chose agent testing, and this version of the change was not tried yet."""
    if task.state != State.REVIEW_READY or not task.changes_code:
        return False
    if h.cfg.get("browser", {}).get("tester") != "agent":
        return False
    kinds = [r["kind"] for r in task.receipts]
    if "checks" not in kinds:
        return False
    last_checks = len(kinds) - 1 - kinds[::-1].index("checks")
    return "browser" not in kinds[last_checks:]


def request_browser_test(h: Harness, note: str = "", viewport: str = "") -> StepResult:
    """The user asked an agent to try the finished change in a browser."""
    task = h.store.require_active()
    if not task.changes_code:
        return StepResult(
            False, f"A {task.type} task has no app change to try in a browser.", str(task.state)
        )
    if task.state != State.REVIEW_READY:
        return StepResult(
            False,
            f"Task {task.id} is {task.state}. A browser test runs on a finished change, when "
            "the task is ready for review.",
            str(task.state),
        )
    if viewport and viewport not in VIEWPORTS:
        return StepResult(False, "--viewport must be desktop or mobile.", str(task.state))
    note = note.strip()[:2000]
    task.browser_request = {"why": "asked", "note": note, "viewport": viewport, "at": now_iso()}
    task.record_decision("browser_test_request", note=note[:500], viewport=viewport)
    h.move(task, State.BROWSER_TEST, note="the user asked an agent to try it in a browser")
    return StepResult(
        True,
        f"An agent will try task {task.id} in a browser. Next: web-harness task run --background",
        str(task.state),
    )


def stop_browser_test(h: Harness) -> StepResult:
    """Stop a browser test that runs or was left halfway; the task is ready for review."""
    task = h.store.require_active()
    if task.state != State.BROWSER_TEST:
        return StepResult(False, "No browser test is running.", str(task.state))
    stop_runner(h, task)
    browser_session.end(h.root)
    task = h.store.require_active()  # the runner may have finished in the meantime
    if task.state != State.BROWSER_TEST:
        return StepResult(True, "The browser test had already finished.", str(task.state))
    tree = snapshot.write_tree(h.root)
    why = (task.browser_request or {}).get("why", "asked")
    task.add_receipt("browser", tree, "STOPPED", why=why)
    h.save_json(
        task, "browser-test.json", {"status": "STOPPED", "why": why, "reasons": [], "tree": tree}
    )
    h.store.save(task)
    h.move(task, State.REVIEW_READY, note="the user stopped the browser test")
    return StepResult(True, f"Stopped the browser test of task {task.id}.", str(task.state))


def _tester_prompt(
    h: Harness,
    task: Task,
    opened: stage.Stage,
    folder: Path,
    minutes: int,
    tree: str,
    can_type: bool = False,
    regression: e2e.SuiteRun | None = None,
) -> str:
    plan = h.load_json(task, "plan.json") or {}
    criteria = set(evidence.browser_criteria(plan))
    acceptance = [
        f"AC{a['id']}. {a['text']}"
        + (" (show it in the browser)" if a["id"] in criteria else f" (proof: {a['evidence']})")
        for a in plan.get("acceptance", [])
    ]
    note = (task.browser_request or {}).get("note", "")
    rtl = evidence.rtl_locale(h.cfg)
    language = f", and in {rtl} (right to left)" if rtl else ""
    other = "a phone's width (390)" if opened.target.platform == "desktop" else "1280 wide"
    stat = snapshot.diff_stat(h.root, task.base_tree or snapshot.EMPTY_TREE, tree).strip()
    lines = stat.splitlines()
    if len(lines) > 60:
        stat = "\n".join([*lines[:59], f"... and {len(lines) - 59} more lines", lines[-1]])
    return render(
        "tester",
        browser=opened.target.label,
        url=opened.url,
        minutes=minutes,
        notes="".join(f"\n- {line}" for line in opened.notes),
        you_asked=_asked(task, plan),
        acceptance="\n".join(acceptance)
        or "No written criteria: check that what the user asked works in the browser.",
        note=f"\nThe user's words for this browser test: {note}\n" if note else "",
        changed=stat or "(no file changes)",
        accounts=testaccounts.tester_note(h.root, can_type=can_type),
        specs=_specs_note(h, regression),
        evidence=str(folder),
        example=str(folder / "settings-dark-mode.png"),
        profiles="If the change touches what the user sees, also check the changed page at "
        f"{other} (`browser_resize`), in dark mode when the app has one "
        f"(`browser_emulate_media`){language}, one screenshot each, and reach the changed "
        "controls with the keyboard alone (Tab, Enter).",
    )


def _specs_note(h: Harness, regression: e2e.SuiteRun | None) -> str:
    """The Playwright part of the tester's instructions ("" when the project does not use
    it): the regression result, and the tests to propose for each criterion."""
    owner = e2e.package(h.root, str(h.cfg.get("web", {}).get("app") or ""))
    if owner is None or owner.e2e != "playwright":
        return ""
    ran = ""
    if regression is not None and regression.status in ("PASS", "FAIL"):
        ran = f"\nThe harness ran the project's own browser tests first. {regression.message}\n"
    return (
        f"\n## Browser tests to propose\n{ran}\n"
        "For each criterion you checked, also write a Playwright test that repeats it, so it "
        "becomes a regression test. Put them in tests: a name (ac1) and the whole file's code, "
        "importing only from @playwright/test. Use page.goto with a path (`/settings`), and "
        "roles, labels and text you saw, not CSS classes. If the app needs a login, fill in "
        f"process.env.{e2e.USER_VAR} and process.env.{e2e.PASSWORD_VAR}, never a real user name "
        "or password. Do not run Playwright yourself. An empty list is fine when nothing is "
        "worth repeating.\n"
    )


def browser_test_step(h: Harness) -> StepResult:
    """Open the change in a browser, let the tester agent try it, and check its proof.
    Whatever happens, the task goes back to review with the result: the user decides."""
    task = h.store.require_active()
    if task.state != State.BROWSER_TEST:
        return StepResult(False, f"Task {task.id} is {task.state}; no browser test waits.")
    tree = snapshot.write_tree(h.root)
    request = task.browser_request or {"why": "setting", "note": "", "viewport": ""}
    round_number = sum(1 for r in task.receipts if r["kind"] == "browser") + 1

    def finish(status: str, message: str, data: dict[str, Any] | None = None) -> StepResult:
        browser_session.end(h.root)
        details = {"round": round_number, "why": request.get("why", "asked"), **(data or {})}
        details.setdefault("reasons", [] if status == "PASS" else [message])
        details.setdefault("tree", tree)
        task.add_receipt(
            "browser",
            tree,
            status,
            **{k: details[k] for k in ("round", "why", "browser", "provider") if k in details},
        )
        h.save_json(task, f"browser-test-{round_number}.json", {"status": status, **details})
        h.save_json(task, "browser-test.json", {"status": status, **details})
        h.store.save(task)
        h.log.event("browser_test", task=task.id, status=status, browser=details.get("browser"))
        h.move(task, State.REVIEW_READY, note=f"browser test: {status}")
        return StepResult(status == "PASS", message, str(task.state), details)

    try:
        return _browser_test(h, task, tree, request, round_number, finish)
    except Exception as exc:  # a bug must not leave the browser session or the task open
        h.log.event("error", task=task.id, error=repr(exc), trace=traceback.format_exc()[-4000:])
        return finish(
            "NOT_RUN",
            f"The browser test stopped on an unexpected error ({exc}). "
            "`web-harness debug report` makes a report for the maintainers.",
        )


def _browser_test(
    h: Harness,
    task: Task,
    tree: str,
    request: dict[str, Any],
    round_number: int,
    finish: Any,
) -> StepResult:
    not_run = "The browser test did not run: "
    if h.budget_exceeded(task):
        return finish("NOT_RUN", not_run + BUDGET_MESSAGE)
    clis = [cli for cli in mcp.browser_test_clis(h.root) if cli in h.registry]
    if not clis:
        return finish(
            "NOT_RUN",
            not_run + "Playwright MCP is not set up for the agents. If the user wants agent "
            "browser tests: web-harness mcp add playwright",
        )
    # With test accounts, the tester runs where it can log in: a CLI that also has the
    # harness's own server, whose tool types the password.
    login = [cli for cli in clis if mcp.has_server(h.root, cli, mcp.HARNESS_SERVER)]
    have_accounts = any(
        testaccounts.has_password(h.root, a.name) for a in testaccounts.load(h.root)
    )
    can_type = have_accounts and bool(login)
    if can_type:
        clis = login
    if why := _no_app(h):
        return finish("NOT_RUN", f"{not_run}{why}.")
    viewport = request.get("viewport") or VIEWPORTS[0]
    target, why = stage.choose(h.cfg, viewport)
    if target is None:
        return finish("NOT_RUN", f"{not_run}{why}.", {"viewport": viewport})
    base = {"viewport": viewport, "browser": target.label, "note": request.get("note", "")}
    settings = h.cfg.get("browser", {})
    web = h.cfg.get("web", {})
    minutes = max(1, int(settings.get("session_minutes", 30)))
    try:
        with (
            file_lock(target.lock, f"browser test for {h.root.name}", timeout_s=60, poll_s=2),
            browser_app.running(h.root, h.cfg) as app,
        ):
            regression = None
            if settings.get("e2e_regression", True) and e2e.suite(
                h.root, str(web.get("app") or "")
            ):
                regression = _run_e2e(h, app.url)
                h.log.event("e2e", task=task.id, status=regression.status)
            with stage.open_app(app, h.cfg, target) as opened:
                base["browser"] = target.label
                work = h.work_dir(task, browser_session.ROLE)
                folder = work / "evidence"
                folder.mkdir(parents=True, exist_ok=True)
                started = time.time()
                prompt = _tester_prompt(
                    h, task, opened, folder.resolve(), minutes, tree, can_type, regression
                )
                extra = [str(o) for o in web.get("login_origins") or []]
                browser_session.start(
                    h.root,
                    task.id,
                    minutes=minutes + 5,
                    browser=target.label,
                    viewport=viewport,
                    why=str(request.get("why", "asked")),
                    evidence=folder,
                    endpoint=opened.endpoint,
                    url=opened.url,
                    origins=browser_session.app_origins(opened.url, extra),
                )
                author = task.agents.get("implementer", {}).get("provider")
                try:
                    outcome = h.run_agent(
                        task,
                        browser_session.ROLE,
                        prompt,
                        author_vendor=VENDOR.get(author or ""),
                        work=work,
                        timeout_s=minutes * 60,
                        only=frozenset(clis),
                        only_why=NOT_SET_UP,
                    )
                finally:
                    browser_session.end(h.root)
                crashes = opened.seen.since()
                notes = [c.short() for c in opened.seen.noted()]
    except LockBusy as busy:
        holder = busy.holder.get("purpose") or "another job"
        return finish("NOT_RUN", f"{not_run}the test browser is busy ({holder}).", base)
    except (browser_app.AppError, CdpError) as exc:
        return finish("NOT_RUN", f"{not_run}{exc}".rstrip(".") + ".", base)
    if not outcome.ok or outcome.result is None:
        return finish("NOT_RUN", f"{not_run}{outcome.explain()}", base)
    data = outcome.result.data or {}
    if have_accounts:  # a password the page showed must not reach the task's files
        data = testaccounts.scrub(h.root, data)
    prefix = f"browser-{round_number}"
    kept, rejected = evidence.collect(
        evidence.named_files(data),
        folder.resolve(),
        h.folder(task) / "evidence",
        h.root,
        prefix,
        started,
    )
    criteria = evidence.browser_criteria(h.load_json(task, "plan.json"))
    crash_lines = [crash.short() for crash in crashes]
    status, reasons = evidence.judge(data, criteria, kept, crash_lines)
    secrets = [p for a in testaccounts.load(h.root) if (p := testaccounts.password(h.root, a.name))]
    specs, bad_specs = e2e.collect_specs(
        data.get("tests", []), h.folder(task) / "e2e", h.root, secrets
    )
    rejected += bad_specs
    if regression is not None and regression.status == "FAIL":
        if status in ("PASS", "PARTIAL"):
            status = "FAIL"
        reasons = [regression.message, *reasons]

    def shown(files: list[str]) -> list[str]:
        return [kept[name] for name in files if name in kept]

    result = {
        **base,
        "provider": outcome.provider,
        "summary": data.get("summary", ""),
        "tester_status": data.get("status"),
        "reasons": reasons,
        "checks": [{**c, "evidence": shown(c.get("evidence", []))} for c in data.get("checks", [])],
        "issues": [{**i, "evidence": shown(i.get("evidence", []))} for i in data.get("issues", [])],
        "created": data.get("created", []),
        "could_not": data.get("could_not", []),
        "crashes": crash_lines,
        "console": notes,
        "rejected": rejected,
        "files": list(dict.fromkeys(kept.values())),
        "specs": specs,
        "regression": regression.as_dict() if regression is not None else None,
        "tree": tree,
    }
    if status == "PASS":
        task.verified_by = "both" if task.verified_by in ("user", "both") else "agent"
        task.record_decision("browser_test", by=task.verified_by, files=len(result["files"]))
    message = report.browser_test_text(result | {"status": status}, tree)
    return finish(status, message, result)


# ---- the whole pipeline -------------------------------------------------------------------


def _qa_fixes(qa: dict[str, Any]) -> list[str]:
    fixes = [
        f"[QA {f['severity']}] {f['file']}:{f.get('line') or '?'} {f['problem']} "
        f"(repro: {f['repro']})"
        for f in qa.get("findings", [])
    ]
    fixes += [
        f"AC{a['id']} failed: {a['evidence']}"
        for a in qa.get("acceptance", [])
        if a["status"] == "failed"
    ]
    return fixes


def outside_edits(h: Harness, task: Task) -> list[str]:
    """Files that changed since the team's last snapshot: edits by the user or a tool."""
    if not task.agent_tree:
        return []
    current = snapshot.write_tree(h.root)
    return [change.path for change in snapshot.changed_files(h.root, task.agent_tree, current)]


def _edits_message(files: list[str]) -> str:
    return (
        f"{EDITS_STOP}: {short_list(files, 5)}. Ask the user: keep them in this task "
        "(web-harness task include-edits; the checks and QA cover them too), or undo "
        "them, then: web-harness task retry"
    )


def _code_step_next(h: Harness, task: Task) -> bool:
    """True when the next step builds on the files: implement, check or review."""
    if not task.changes_code:
        return False
    if task.state == State.CREATED:
        return h.skip_planner(task)
    return task.state in (
        State.APPROVED,
        State.CHANGE_REQUESTED,
        State.IMPLEMENTING,
        State.CHECKING,
        State.QA,
        State.QA_FAILED,
    )


def widen_if_needed(h: Harness, task: Task) -> None:
    """The size the Lead gave is a guess; the files the change really touched are a fact.
    A change wider than a lean task may be gets QA: a small task grows to medium, and a
    medium task leaves fast mode."""
    touched = len(task.agent_files)
    if touched <= FAST_MAX_FILES:
        return
    reason = f"touched {touched} files (more than {FAST_MAX_FILES})"
    if task.size == Size.S and escalate(task, reason):
        task.record_decision("size_escalated", to=str(task.size), reason=reason)
        h.store.save(task)
    elif task.size == Size.M and task.efficiency_mode == "fast":
        task.efficiency_mode = "balanced"
        task.record_decision("efficiency_escalated", reason=reason)
        h.store.save(task)


def _pipeline_step(h: Harness, task: Task) -> StepResult | None:
    """Run the next step for the task's state. None means the task needs the user."""
    if _code_step_next(h, task):
        edits = outside_edits(h, task)
        if edits:
            h.log.event("outside_edits", task=task.id, files=edits[:50], state=str(task.state))
            return h.block(task, _edits_message(edits))
    state = task.state
    changes_code = task.changes_code
    no_plan = h.skip_planner(task)
    if state == State.PLANNING or (state == State.CREATED and not no_plan and changes_code):
        return plan_step(h)
    if state in (State.APPROVED, State.CHANGE_REQUESTED) or (
        state == State.CREATED and no_plan and changes_code
    ):
        fix = [h.read_text(task, "change-request.md")] if state == State.CHANGE_REQUESTED else None
        return implement_step(h, fix)
    if state == State.IMPLEMENTING:
        return implement_step(h, [CONTINUE_NOTE])
    if state == State.CHECKING:
        result = check_step(h)
        task = h.store.require_active()
        if result.state == "ENVIRONMENT":
            return h.block(
                task,
                "the build failed for a reason outside the code. Run `web-harness doctor`.\n"
                + result.message,
            )
        if result.ok:
            widen_if_needed(h, task)
            no_qa = h.skip_qa(task)
            target = State.REVIEW_READY if no_qa else State.QA
            h.move(task, target, tree=result.data["tree"])
            return result
        if task.counters["build_fix_attempts"] < h.limits.build_fix_attempts:
            asked = result.data.get("asked") or []
            for counter in asked:
                task.counters[counter] = task.counters.get(counter, 0) + 1
                h.store.save(task)
            routed = (
                step_up(h, task, "implementer", "the checks failed again after a fix")
                if task.counters["build_fix_attempts"] >= 1 and not asked
                else None
            )
            fixed = implement_step(h, result.data.get("problems") or [result.message])
            lines = [result.message, *([routed] if routed else []), fixed.message]
            return StepResult(fixed.ok, "\n".join(lines), fixed.state)
        return h.block(
            task,
            f"the checks still fail after {h.limits.build_fix_attempts} fixes.\n{result.message}",
        )
    if state == State.QA or (state == State.CREATED and task.type == TaskType.REVIEW):
        return qa_step(h)
    if state == State.QA_FAILED:
        if task.counters["qa_rounds"] >= h.limits.qa_rounds:
            return h.block(
                task,
                f"QA failed {h.limits.qa_rounds + 1} times. The user decides: try again, "
                "waive it, change the plan, or roll back.",
            )
        qa = h.load_json(task, "qa.json") or {}
        routed = step_up(h, task, "implementer", "QA failed the change")
        fixed = implement_step(h, _qa_fixes(qa) or ["QA failed; see qa.json"])
        if routed:
            return StepResult(fixed.ok, f"{routed}\n{fixed.message}", fixed.state, fixed.data)
        return fixed
    if state == State.BROWSER_TEST:
        return browser_test_step(h)
    if state == State.REVIEW_READY and browser_test_due(h, task):
        # Setup chose agent testing: the user approved browser tests once, there.
        task.browser_request = {"why": "setting", "note": "", "viewport": "", "at": now_iso()}
        h.move(task, State.BROWSER_TEST, note="browser.tester is agent")
        return browser_test_step(h)
    return None


def run_pipeline(h: Harness) -> StepResult:
    """Run the team until the task needs the user: questions, a plan, review, or a block."""
    task = h.store.require_active()
    if not claim_runner(h, task):
        return StepResult(
            True,
            "The team is already working on this task. Next: web-harness task status --wait 480",
            str(task.state),
        )
    messages: list[str] = []
    try:
        for _ in range(40):
            task = h.store.require_active()
            try:
                result = _pipeline_step(h, task)
            except TaskError as exc:
                messages.append(str(exc))
                break
            if result is None:
                break
            messages.append(result.message)
            current = h.store.active()
            if current is None or (not result.ok and current.state != State.QA_FAILED):
                break
    except Exception as exc:  # a bug must not leave the task stuck in a working state
        h.log.event("error", task=task.id, error=repr(exc), trace=traceback.format_exc()[-4000:])
        current = h.store.active()
        if current is not None:
            stopped = h.block(
                current,
                f"web-harness hit an unexpected error ({exc}). "
                "`web-harness debug report` makes a report for the maintainers.",
            )
            messages.append(stopped.message)
    finally:
        release_runner(h, task)
    task = h.store.active() or h.store.get(task.id)
    messages.append(next_hint(task, working=False))
    return StepResult(
        task.state not in (State.BLOCKED, State.CANCELLED),
        "\n\n".join(m for m in messages if m),
        str(task.state),
    )


# ---- running in the background ----------------------------------------------------------


def runner_file(h: Harness, task: Task) -> Path:
    return h.folder(task) / "runner.json"


def _runner_info(h: Harness, task: Task) -> dict[str, Any] | None:
    path = runner_file(h, task)
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    except (OSError, ValueError):
        return None


def runner_alive(h: Harness, task: Task) -> bool:
    info = _runner_info(h, task)
    try:
        return info is not None and pid_alive(int(info["pid"]))
    except (KeyError, TypeError, ValueError):
        return False


def claim_runner(h: Harness, task: Task) -> bool:
    """Mark this process as the task's runner. False if another live process has it."""
    info = _runner_info(h, task)
    mine = (
        info is not None
        and info.get("token")
        and info.get("token") == os.environ.get(RUNNER_TOKEN_ENV)
    )
    if info is not None and not mine and runner_alive(h, task):
        return int(info["pid"]) == os.getpid()
    runner_file(h, task).write_text(
        json.dumps({"pid": os.getpid(), "started": time.time()}), encoding="utf-8"
    )
    return True


def release_runner(h: Harness, task: Task) -> None:
    for base in (h.store.active_dir, h.store.done_dir):
        path = base / task.id / "runner.json"
        try:
            info = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            if int(info.get("pid", -1)) == os.getpid():
                path.unlink()
        except (OSError, ValueError, KeyError):
            continue


def stop_runner(h: Harness, task: Task) -> bool:
    """Stop the background team (and the agent it is running). True if one was running."""
    info = _runner_info(h, task)
    if info is None or not runner_alive(h, task) or int(info["pid"]) == os.getpid():
        runner_file(h, task).unlink(missing_ok=True)
        return False
    pid = int(info["pid"])
    if sys.platform == "win32":
        proc.run(["taskkill", "/PID", str(pid), "/T", "/F"], timeout=30)
    else:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(pid, signal.SIGTERM)  # the runner leads its own process group
        for _ in range(20):
            if not pid_alive(pid):
                break
            time.sleep(0.5)
        else:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(pid, signal.SIGKILL)
    runner_file(h, task).unlink(missing_ok=True)
    h.log.event("runner_stopped", task=task.id, pid=pid)
    return True


def start_background(h: Harness) -> StepResult:
    task = h.store.require_active()
    if runner_alive(h, task):
        return StepResult(
            True, "The team is already working. Next: web-harness task status --wait 480"
        )
    waiting = (State.AWAITING_ANSWERS, State.PLAN_READY, State.REVIEW_READY)
    if task.state in waiting and not browser_test_due(h, task):
        return StepResult(False, next_hint(task, working=False), str(task.state))
    log_path = h.folder(task) / "runner.log"
    token = secrets.token_hex(8)
    kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS, NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    with log_path.open("a", encoding="utf-8") as log_file:
        child = subprocess.Popen(  # noqa: S603 - our own module, no shell
            [sys.executable, "-m", "web_harness", "task", "run"],
            cwd=h.root,
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            env={
                **{k: v for k, v in os.environ.items() if not k.startswith("WEB_HARNESS_UI_")},
                RUNNER_TOKEN_ENV: token,
            },
            **kwargs,
        )
    runner_file(h, task).write_text(
        json.dumps({"pid": child.pid, "token": token, "started": time.time()}), encoding="utf-8"
    )
    h.log.event("runner_started", task=task.id, pid=child.pid)
    return StepResult(
        True,
        f"The team started on task {task.id}. Next: web-harness task status --wait 480",
        str(task.state),
    )


def next_hint(task: Task, *, working: bool) -> str:
    """What the Lead should do next, in one line."""
    if working:
        return "Next: web-harness task status --wait 480"
    run = "Next: web-harness task run --background"
    hints = {
        State.CREATED: run,
        State.PLANNING: run,
        State.APPROVED: run,
        State.CHANGE_REQUESTED: run,
        State.AWAITING_ANSWERS: "Read the Planner's questions (web-harness task show "
        "questions) and ask the user in their language as a plain chat message (no raw JSON), "
        "then save the answers: web-harness task answer -",
        State.PLAN_READY: "Read the plan (web-harness task show plan) and present it to the "
        "user in their language as a simple chat message (what they asked, what the team will "
        "do, and how it will be verified — no raw JSON or internal commands), then ask them "
        "to approve it or say what to change.",
        State.REVIEW_READY: "Next: web-harness task report (present a clear summary in the "
        "user's language; never dump raw JSON).",
        State.BLOCKED: "Tell the user why it stopped and ask what to do: try again "
        "(web-harness task retry), change the plan, waive, roll back or cancel.",
    }
    if task.state in WORKING_STATES:
        return "The team stopped before it finished (see runner.log in the task folder). " + run
    hint = hints.get(task.state, "")
    if task.state == State.BLOCKED and (task.blocked_reason or "").startswith(EDITS_STOP):
        hint = (
            "Ask the user whether to keep their edits in this task "
            "(web-harness task include-edits) or undo them (then: web-harness task retry)."
        )
    if task.state in (
        State.AWAITING_ANSWERS,
        State.PLAN_READY,
        State.REVIEW_READY,
        State.BLOCKED,
    ):
        hint = f"{hint}\n{REMINDER}" if hint else REMINDER
    return hint


def status(h: Harness, wait_s: float = 0) -> StepResult:
    task = h.store.active()
    if task is None:
        return StepResult(True, "No active task.")
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline and runner_alive(h, task):
        time.sleep(2)
        try:
            task = h.store.get(task.id)
        except TaskError:
            break
    task = h.store.get(task.id)
    working = task.state not in TERMINAL and runner_alive(h, task)
    lines = [f"Task {task.id}: {task.state}{' (the team is working)' if working else ''}."]
    if not working:
        # The Lead polls this while the team works, and every line it reads stays in its
        # context for the rest of the chat. The spend is shown once the team stops.
        lines.append(f"Spent so far: {report.tokens(h.ledger.total(task.id))}.")
        lines += report.spend_breakdown(h.ledger.runs(task.id))
    if task.blocked_reason:
        lines.append(f"Why it stopped: {task.blocked_reason}")
    hint = next_hint(task, working=working)
    if hint:
        lines.append(hint)
    return StepResult(True, "\n".join(lines), str(task.state))


def _resume(h: Harness, task: Task, *, note: str, fresh_attempts: bool) -> State:
    """Move a stopped task back to where it stopped. `fresh_attempts` gives that loop its
    attempts back (the user asked to try again)."""
    origin = task.blocked_from or State.IMPLEMENTING
    target = {State.CHECKING: State.CHECKING, State.QA: State.QA, State.PLANNING: State.PLANNING}
    if not fresh_attempts:
        target[State.QA] = State.CHECKING  # files changed: check them before the review
    target_state = target.get(origin, State.IMPLEMENTING)
    if origin == State.CREATED and task.size != Size.S:
        target_state = State.PLANNING
    if origin == State.CHECKING and fresh_attempts:
        task.counters["build_fix_attempts"] = 0
    if origin == State.QA_FAILED:
        if fresh_attempts:
            task.counters["qa_rounds"] = 0
        else:
            task.counters["qa_rounds"] += 1  # the fix round that the stop interrupted
        fixes = _qa_fixes(h.load_json(task, "qa.json") or {}) or ["QA failed; see qa.json"]
        h.save_json(task, "pending-fix.json", fixes)
    if origin == State.CHANGE_REQUESTED:
        h.save_json(task, "pending-fix.json", [h.read_text(task, "change-request.md")])
    h.move(task, target_state, note=note)
    return target_state


def retry(h: Harness) -> StepResult:
    """The user asked to try again after a block: that loop gets its attempts back once."""
    task = h.store.require_active()
    if task.state != State.BLOCKED:
        return StepResult(False, f"Task {task.id} is {task.state}, not stopped.")
    task.record_decision("retry", origin=str(task.blocked_from or State.IMPLEMENTING))
    target_state = _resume(h, task, note="the user asked to try again", fresh_attempts=True)
    return StepResult(
        True,
        f"Task {task.id} is {target_state} again. Next: web-harness task run --background",
        str(task.state),
    )


def include_edits(h: Harness) -> StepResult:
    """The user keeps their own edits in the task: the checks and QA cover them too."""
    task = h.store.require_active()
    if not task.changes_code:
        return StepResult(False, f"A {task.type} task does not change code.", str(task.state))
    if task.state not in (State.BLOCKED, State.REVIEW_READY):
        return StepResult(
            False,
            f"Task {task.id} is {task.state}. If files change while the team works, the "
            "harness stops before the next step and asks.",
            str(task.state),
        )
    files = outside_edits(h, task)
    if not files:
        hint = " Next: web-harness task retry" if task.state == State.BLOCKED else ""
        return StepResult(False, f"No files changed outside the team.{hint}", str(task.state))
    current = snapshot.write_tree(h.root)
    starting_point = not task.agent_files and task.agent_tree == task.base_tree
    if starting_point:
        task.base_tree = current  # nothing done yet: the task starts from the user's edits
    else:
        task.user_files = sorted(set(task.user_files) | set(files))
    task.agent_tree = current
    task.record_decision("include_edits", files=files[:200], starting_point=starting_point)
    h.log.event("include_edits", task=task.id, files=len(files), starting_point=starting_point)
    kept = f"Kept your edits in task {task.id}: {short_list(files, 5)}."
    if task.state == State.REVIEW_READY:
        task.verified_by = None  # the change is different now: test it again
        h.move(task, State.CHECKING, note="the user's edits are checked and reviewed")
        return StepResult(
            True,
            f"{kept} Checks and QA run again. Next: web-harness task run --background",
            str(task.state),
        )
    if not (task.blocked_reason or "").startswith(EDITS_STOP):
        h.store.save(task)
        return StepResult(
            True,
            f"{kept} The task is still stopped: {task.blocked_reason}",
            str(task.state),
        )
    target_state = _resume(h, task, note="the user kept their edits", fresh_attempts=False)
    return StepResult(
        True,
        f"{kept} Task {task.id} is {target_state} again. Next: web-harness task run --background",
        str(task.state),
    )


def step_up(h: Harness, task: Task, role: str, why: str) -> str | None:
    """Rework is the costliest token: when a fix failed or QA failed, the role moves one
    step up for the next try, to a stronger model the user allows or to more effort. A
    model the user chose for the task is kept. Returns what changed, or None."""
    if not (h.cfg.get("router") or {}).get("step_up", True) or h.budget_exceeded(task):
        return None
    chosen = task.models.get(role) or {}
    if chosen.get("by") == "user":
        return None
    provider = (task.agents.get(role) or {}).get("provider") or chosen.get("provider")
    if not provider:
        return None
    if chosen.get("provider") == provider and chosen.get("model"):
        model = str(chosen["model"])
    else:
        model = model_for(h.cfg, provider, role, str(task.size)) or ""
    effort = chosen.get("effort") or h._effort(role, task)
    step = provider_models.next_step(h.cfg, provider, model, effort)
    if step is None:
        return None
    reason = f"{why}: one step up"
    task.models[role] = {
        "provider": provider,
        "model": step.model,
        "effort": step.effort,
        "reason": reason,
        "by": "router",
    }
    task.record_decision(
        "model",
        role=role,
        provider=provider,
        model=step.model or "default",
        effort=step.effort or "default",
        reason=reason,
        by="router",
    )
    h.log.event(
        "model_routed",
        task=task.id,
        role=role,
        provider=provider,
        model=step.model,
        effort=step.effort,
        step=step.what,
        reason=why,
    )
    h.store.save(task)
    if step.what == "model":
        return f"The {role} steps up to {provider} {step.model} because {why}."
    return f"The {role} steps up to {step.effort} effort because {why}."


def choose_model(
    h: Harness, role: str, spec: str, reason: str, *, user_choice: bool = False
) -> StepResult:
    """The model a role uses for the active task: from the user's allowed list, with a
    reason. A model outside the list needs `user_choice` (the guard asks the user)."""
    task = h.store.require_active()
    if role not in ROLES:
        return StepResult(False, f"Pick a role: {', '.join(ROLES)}.")
    reason = " ".join(reason.split())
    if not reason:
        return StepResult(False, "Give a one-line reason for the choice.")
    if spec.strip().lower() == "default":
        task.models.pop(role, None)
        task.record_decision("model", role=role, model="default", reason=reason)
        h.store.save(task)
        return StepResult(True, f"The {role} uses its default model again.", str(task.state))
    choice = provider_models.resolve(h.cfg, spec)
    if isinstance(choice, str):
        return StepResult(False, choice, str(task.state))
    if not choice.in_allowed_list and not user_choice:
        allow = provider_models.allowed(h.cfg, choice.provider)
        return StepResult(
            False,
            f"{choice.model} is not in the user's allowed {choice.provider} models "
            f"({', '.join(allow) or 'none'}). Pick one of those. Only if the user asked for "
            f"{choice.model}, run again with --user-choice (the user confirms it).",
            str(task.state),
        )
    by = "user" if user_choice else "lead"
    task.models[role] = {
        "provider": choice.provider,
        "model": choice.model,
        "reason": reason,
        "by": by,
    }
    task.record_decision(
        "model", role=role, provider=choice.provider, model=choice.model, reason=reason, by=by
    )
    h.log.event(
        "model_choice",
        task=task.id,
        role=role,
        provider=choice.provider,
        model=choice.model,
        reason=reason,
        by=by,
    )
    h.store.save(task)
    message = f"The {role} uses {choice.provider} {choice.model} for this task."
    author = (task.models.get("implementer") or task.agents.get("implementer") or {}).get(
        "provider"
    )
    if role == "qa" and author and VENDOR.get(author) == VENDOR.get(choice.provider):
        message += (
            " It is from the same vendor as the author, so another vendor still reviews "
            "first when one is available."
        )
    return StepResult(True, message, str(task.state))


# ---- the user's decisions -----------------------------------------------------------------


def review_report(h: Harness) -> StepResult:
    task = h.store.require_active()
    tree = snapshot.write_tree(h.root)
    findings = [
        Finding(**{**f, "severity": Severity(f["severity"])})
        for f in (h.load_json(task, "findings.json") or [])
    ]
    commit_message = None
    if task.changes_code and task.agent_files:
        commit_message = conventions.suggest_commit(
            conventions.detect(h.root),
            task_type=str(task.type),
            title=task.title,
            request=task.request,
        )
    base = task.base_tree or snapshot.EMPTY_TREE
    plan_data = h.load_json(task, "plan.json")
    order = change_map.reading_order(
        (c.path for c in snapshot.changed_files(h.root, base, tree)),
        [f.file for f in findings if f.severity != Severity.INFO],
    )
    text = report.review_pack(
        task,
        plan_data=plan_data,
        qa_data=h.load_json(task, "qa.json"),
        findings=findings,
        diff_stat=snapshot.diff_stat(h.root, base, tree, order),
        plan_note=_plan_note(h, task, plan_data, tree),
        usage=h.ledger.total(task.id),
        runs=h.ledger.runs(task.id),
        current_tree=tree,
        commit_message=commit_message,
        crashes=h.preview_errors(task) if task.state == State.REVIEW_READY else None,
        browser=h.load_json(task, "browser-test.json"),
    )
    return StepResult(True, text, str(task.state))


def tested(h: Harness, by: str) -> StepResult:
    task = h.store.require_active()
    if by not in VERIFIED_BY:
        return StepResult(False, f"--by must be one of: {', '.join(VERIFIED_BY)}")
    if by in ("agent", "both"):
        receipt = task.latest_receipt("browser")
        if (
            receipt is None
            or receipt["status"] != "PASS"
            or receipt["tree"] != snapshot.write_tree(h.root)
        ):
            return StepResult(
                False,
                "No agent browser test passed on this exact change, so an agent did not test "
                "it. If the user asks an agent to try it: web-harness task browser-test "
                "--note -. Otherwise record who really tested it.",
                str(task.state),
            )
    task.verified_by = by
    task.record_decision("browser_test", by=by)
    h.store.save(task)
    message = f"Recorded: browser test by {by}."
    crashes = h.preview_errors(task) if by in ("user", "both") else None
    if crashes:
        h.save_json(task, "crashes.json", [asdict(c) for c in crashes])
        message += (
            f"\nThe preview showed {len(crashes)} error(s) while you tested: {crashes[0].short()}"
            "\nAsk the user: fix it (web-harness task change -), or close anyway."
        )
    elif crashes is not None:
        message += " No errors in the preview while you tested."
    return StepResult(True, message, str(task.state))


def waive(h: Harness, item: str, reason: str) -> StepResult:
    """The user accepts a risk: a critical finding (detector:file:line) or a failed QA."""
    task = h.store.require_active()
    if not reason.strip():
        return StepResult(False, "A waiver needs the user's reason.")
    task.record_decision("waive", item=item, reason=reason.strip())
    h.store.save(task)
    if item == "qa" and task.state in (State.QA_FAILED, State.BLOCKED):
        tree = snapshot.write_tree(h.root)
        task.add_receipt("qa", tree, "WAIVED", reason=reason.strip())
        h.store.save(task)
        h.move(task, State.REVIEW_READY, tree=tree, note="QA waived by the user")
    return StepResult(True, f"Waived {item}: {reason.strip()}", str(task.state))


def request_change(h: Harness, text: str) -> StepResult:
    task = h.store.require_active()
    (h.folder(task) / "change-request.md").write_text(text.strip() + "\n", encoding="utf-8")
    h.add_answer(task, "Change the user asked for after review", text)
    task.record_decision("change_request", text=text.strip()[:4000])
    task.verified_by = None  # the change will be different: it needs a new test
    h.move(task, State.CHANGE_REQUESTED)
    return StepResult(True, "Saved. Next: web-harness task run --background", str(task.state))


def close(
    h: Harness, *, commit_message: str | None = None, on_my_responsibility: bool = False
) -> StepResult:
    task = h.store.require_active()
    if task.state != State.REVIEW_READY:
        return StepResult(False, f"Task {task.id} is {task.state}; it is not ready to close.")
    if task.verified_by is None and task.type != TaskType.REVIEW:
        return StepResult(
            False,
            "Ask the user whether they tried it in a browser, then run "
            "`web-harness task tested --by user` (or agent, not_tested).",
        )
    committed = ""
    if commit_message:
        allowed = bool(h.cfg.get("git", {}).get("allow_commit", False))
        if not allowed and not on_my_responsibility:
            return StepResult(
                False,
                "Commits are off for this project. If the user still wants "
                "one, ask them to confirm it is on their responsibility, then add "
                "--on-my-responsibility.",
            )
        if not allowed:
            task.record_decision("commit_override", note="on the user's responsibility")
        ours = sorted(set(task.agent_files) | set(task.user_files))
        listed = snapshot.git(h.root, "ls-files", "-z", "--", *ours, check=False)
        tracked = set(listed.stdout.split("\0")) if ours else set()
        files = [f for f in ours if (h.root / f).exists() or f in tracked]
        if not files:
            return StepResult(False, "The agents changed no files, so there is nothing to commit.")
        snapshot.git(h.root, "add", "-A", "--", *files)
        result = snapshot.git(h.root, "commit", "-m", commit_message, "--", *files, check=False)
        if not result.ok:
            return StepResult(False, f"git commit failed: {result.stderr.strip()}")
        committed = (
            " Committed: " + snapshot.git(h.root, "rev-parse", "--short", "HEAD").stdout.strip()
        )
        task.record_decision("commit", message=commit_message)
    h.move(task, State.CLOSED, tree=None)
    try:
        note = lessons.close_note(scenario.load_problems(h.paths.dir), _rules_text(h))
    except Exception as exc:  # a lesson must never stop a close
        h.log.event("error", where="lessons", error=str(exc)[:300])
        note = ""
    return StepResult(True, f"Closed task {task.id}.{committed}{note}", str(task.state))


def rollback(h: Harness, *, dry_run: bool = False) -> StepResult:
    task = h.store.active() or (h.store.finished()[-1] if h.store.finished() else None)
    if task is None or not task.base_tree or not task.agent_tree:
        return StepResult(False, "There is nothing to roll back.")
    if not dry_run and task.state not in TERMINAL:
        stop_runner(h, task)
    result = snapshot.rollback(
        h.root, task.base_tree, task.agent_tree, dry_run=dry_run, keep=task.user_files
    )
    lines = [
        f"{'Would restore' if dry_run else 'Restored'} {len(result.restored)} file(s) and "
        f"{'would delete' if dry_run else 'deleted'} {len(result.deleted)} new file(s)."
    ]
    if result.conflicts:
        lines.append(
            "Left alone because you changed them after the agent: " + ", ".join(result.conflicts)
        )
    shared = [f for f in result.kept if f in task.agent_files]
    if shared:
        lines.append(
            "Left as they are because you edited them too (the agents' changes in them "
            "stay): " + ", ".join(shared)
        )
    if len(shared) < len(result.kept):
        lines.append(
            "Your own edits are kept: " + ", ".join(f for f in result.kept if f not in shared)
        )
    if not dry_run:
        task.record_decision("rollback", files=len(result.restored) + len(result.deleted))
        if task.state not in TERMINAL:
            h.move(task, State.CANCELLED, note="rolled back")
        else:
            h.store.save(task)
            h.board_task_ended(task, done=False)
    return StepResult(result.clean, "\n".join(lines), str(task.state))


def cancel(h: Harness) -> StepResult:
    task = h.store.require_active()
    stop_runner(h, task)
    h.move(task, State.CANCELLED, note="cancelled by the user")
    return StepResult(
        True,
        f"Cancelled task {task.id}. The files were not changed; "
        "`web-harness task rollback` undoes the agents' changes.",
    )


def add_budget(h: Harness, tokens: int) -> StepResult:
    task = h.store.require_active()
    task.record_decision("budget", tokens=int(tokens))
    h.store.save(task)
    left = h.budget_left(task)
    if left is None:
        return StepResult(
            True,
            f"Added {tokens:,} tokens (token budget limits are off; spend is tracked only).",
        )
    return StepResult(True, f"Added {tokens:,} tokens. Left now: {left:,}.")


def push(h: Harness, *, on_my_responsibility: bool = False) -> StepResult:
    allowed = bool(h.cfg.get("git", {}).get("allow_push", False))
    if not allowed and not on_my_responsibility:
        return StepResult(
            False,
            "Pushing is off for this project. If the user still wants it, ask them to confirm "
            "it is on their responsibility, then add --on-my-responsibility.",
        )
    branch = snapshot.git(h.root, "rev-parse", "--abbrev-ref", "HEAD", check=False).stdout.strip()
    if branch in ("", "HEAD"):
        return StepResult(False, "Not on a branch, so there is nothing to push.")
    result = snapshot.git(h.root, "push", "-u", "origin", branch, check=False)
    finished = h.store.finished()
    task = h.store.active() or (finished[-1] if finished else None)
    if task is not None:
        what = "push" if allowed else "push_on_user_responsibility"
        task.record_decision(what, branch=branch, ok=result.ok)
        h.store.save(task)
    h.log.event("push", branch=branch, ok=result.ok, override=not allowed)
    if not result.ok:
        return StepResult(False, f"git push failed: {(result.stderr or result.stdout).strip()}")
    if task is not None and task.state in TERMINAL:
        h.store.remove(task)  # the change lives in Git now; history.md keeps the summary
    return StepResult(True, f"Pushed {branch} to origin.")


def _rules_text(h: Harness) -> str:
    return h.paths.rules.read_text(encoding="utf-8") if h.paths.rules.exists() else ""


def lessons_report(h: Harness) -> str:
    items = scenario.load_problems(h.paths.dir)
    return lessons.report(items, _rules_text(h), datetime.now(UTC).date())


def add_lesson(h: Harness, key: str) -> StepResult:
    """Save a suggested lesson as a project rule, with the date to review it."""
    found = lessons.suggest(scenario.load_problems(h.paths.dir), _rules_text(h))
    match = next((s for s in found if s.key == key and s.rule), None)
    if match is None:
        keys = ", ".join(s.key for s in found if s.rule) or "none now"
        return StepResult(False, f"No suggested lesson is called {key!r}. Suggested: {keys}.")
    result = add_rule(h, lessons.rule_line(match, datetime.now(UTC).date()))
    if result.ok:
        h.log.event("lesson_added", key=key, tasks=match.tasks)
    return result


def keep_lesson(h: Harness, key: str) -> StepResult:
    """The user says a saved lesson is still true: review it again in 90 days."""
    updated = lessons.kept(_rules_text(h), key, datetime.now(UTC).date())
    if updated is None:
        return StepResult(False, f"No saved lesson is called {key!r}.")
    h.paths.rules.write_text(updated, encoding="utf-8")
    h.log.event("lesson_kept", key=key)
    return StepResult(True, f"Kept the {key} lesson. It comes up for review again in 90 days.")


def add_rule(h: Harness, text: str) -> StepResult:
    """Save a lesson the user approved as a project rule that every agent reads."""
    rule = " ".join(text.split())
    if not rule:
        return StepResult(False, "The rule is empty.")
    path = h.paths.rules
    current = (
        path.read_text(encoding="utf-8")
        if path.exists()
        else "# Project rules\n\nRules the user approved. Every agent follows them.\n"
    )
    if f"- {rule}\n" in current:
        return StepResult(True, "That rule is already saved.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(current.rstrip("\n") + f"\n- {rule}\n", encoding="utf-8")
    h.log.event("rule_added", rule=rule[:300])
    return StepResult(True, f"Saved the rule: {rule}")


def environment_summary() -> dict[str, Any]:
    return {"python": sys.version.split()[0], "platform": sys.platform, "cwd": os.getcwd()}
