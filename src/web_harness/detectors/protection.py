"""Protection that a change only takes away.

An agent rewrites a handler and the login check is gone. The tests pass, the page works, and
no line of the new code looks wrong, because the mistake is in what is not there any more. This
reads the removed lines: a check that no added line brings back, in code that is still there.
"""

from __future__ import annotations

import re

from .base import JS, LONG_LINE, DiffContext, FileChange, Finding, Severity
from .tampering import is_test

NAME = "removed-protection"

KINDS = (
    (
        "a check of who is calling",
        re.compile(
            r"\b(?:require(?:Auth|User|Admin|Role|Login|Session|Permission)\w*|with(?:Auth|Admin)\w*|"
            r"getServerSession|currentUser|getCurrentUser|get_current_\w*user\w*|isAuthenticated|"
            r"is_authenticated|IsAuthenticated\w*|IsAdmin\w*|login_required|staff_member_required|"
            r"permission_required|permission_classes|user_passes_test|LoginRequiredMixin|"
            r"PermissionRequiredMixin|UserPassesTestMixin|has_perms?|has_permission|"
            r"(?:check|has|verify|assert)(?:Permission|Access|Owner\w*|Role|Admin)\w*|"
            r"assertCan\w*|authorize\w*|authenticate(?:Token|User|Request)?|verify(?:Token|Jwt|JWT|"
            r"Session|Auth)\w*|jwt\.verify|UseGuards|requiresAuth|protectedProcedure|"
            r"auth(?=\(\))|session\??\.user|request\.user|req\.user)\b"
        ),
    ),
    (
        "a check of the input",
        re.compile(
            r"\.(?:safeParse(?:Async)?|parseAsync)\b|"
            r"\b\w*[Ss]chema\.(?:parse|validate\w*)\b|\bis_valid(?=\()|\bzValidator\b|"
            r"\bvalidationResult\b|\bfull_clean\b|\braise_exception=True"
        ),
    ),
    (
        "a rate limit",
        re.compile(r"\b(?:rate_?[lL]imit\w*|throttle(?:_classes|_scope)?|\w*[lL]imiter)\b"),
    ),
    (
        "protection against forged requests (CSRF)",
        re.compile(r"\bcsrf_(?:protect|token)\b|\bCsrfViewMiddleware\b|\b(?:verify|check)Csrf\w*|"
                   r"\bcsrfProtection\b|\bCSRFProtect\b"),
    ),
    (
        "the cleaning of HTML",
        re.compile(r"\bDOMPurify\b|\bsanitize(?:Html|HTML)?(?=\()|\bescapeHtml\b|\bbleach\.clean\b"),
    ),
    (
        "a check of the sender's signature",
        re.compile(r"\bconstructEvent\w*|\btimingSafeEqual\b|\bcompare_digest\b|\bverifySignature\w*"),
    ),
    (
        "a database transaction",
        re.compile(r"\btransaction\.atomic\b|\$transaction\b|\bselect_for_update\b"),
    ),
)  # fmt: skip
# Text and logs only talk about a check.
TALK = re.compile(
    r"(['\"`])(?:\\.|(?!\1).)*\1|\b(?:console|logger|logging|log)\.\w+\(.*|\bprint\(.*"
)
IMPORT = re.compile(
    r"^\s*(?:import\b|from\s+\S+\s+import\b|export\s+\*|(?:const|let).*=\s*require\()"
)
NAMED = re.compile(
    r"\b(?:def|function\*?|class)\s+(\w+)|\b(?:const|let|var)\s+(\w+)\s*(?::[^=]+)?=\s*(?:async\b|\(|"
    r"function\b)|^\s*(?:(?:public|private|static|async)\s+)*(\w+)\s*\([^)]*\)\s*(?::[^{]+)?\{\s*$|"
    r"\.(?:get|post|put|patch|delete|all|use)\(\s*['\"]([^'\"]+)['\"]"
)
KEYWORDS = {"if", "for", "while", "switch", "catch", "return", "function"}
CATCHES = re.compile(r"\bcatch\s*(?:\([^)]*\))?\s*\{|^\s*except\b[^\n]*:", re.M)
HANDLES = re.compile(r"\bcatch\b|^\s*except\b|\bonError\b|ErrorBoundary|errorElement|error\.tsx")


def _runs(change: FileChange) -> list[list[tuple[int, str]]]:
    """The removed lines, in the blocks they stood in."""
    found: list[list[tuple[int, str]]] = []
    for number, text in change.removed:
        if found and found[-1][-1][0] == number - 1:
            found[-1].append((number, text))
        else:
            found.append([(number, text)])
    return found


def _went_with_its_code(run: list[tuple[int, str]], at: int, text: str) -> bool:
    """Whether the function that the line protects is gone too."""
    names = []
    for index, (_, line) in enumerate(run):
        for match in NAMED.finditer(line):
            name = next(group for group in match.groups() if group)
            if name not in KEYWORDS:
                names.append((index, name))
    # The last name above it, or for a decorator the first one below it.
    above = [name for index, name in names if index <= at]
    below = [name for index, name in names if index > at]
    decorator = run[at][1].lstrip().startswith("@")
    owner = below[:1] if decorator else above[-1:]
    return bool(owner) and not re.search(rf"(?<!\w){re.escape(owner[0])}(?!\w)", text)


def _finding(change: FileChange, line: int, text: str, what: str) -> Finding:
    return Finding(
        NAME,
        Severity.WARNING,
        change.path,
        f"The change takes away {what}: `{text.strip()[:100]}`.",
        hint=f"It stood on line {line} of the old file. Put it back, or say where it is done now.",
        escalate=True,
    )


def _error_handling(change: FileChange, handled: bool) -> list[Finding]:
    """A try and catch taken away from code that is still there."""
    old, new = change.old_text or "", change.new_text or ""
    if handled or len(CATCHES.findall(old)) <= len(CATCHES.findall(new)):
        return []
    kept = {line.strip() for line in new.splitlines()}
    lines = old.splitlines()
    for number, text in change.removed:
        if not re.match(r"\s*try\s*[:{]", text):
            continue
        inside = [line.strip() for line in lines[number : number + 4]]
        if any(len(line) > 12 and line in kept for line in inside):
            return [_finding(change, number, text, "the handling of an error")]
    return []


def detect(ctx: DiffContext) -> list[Finding]:
    code = [
        change
        for change in ctx.changes
        if change.suffix in (*JS, ".py", ".html") and not is_test(change.path)
    ]
    code = [change for change in code if all(len(text) <= LONG_LINE for _, text in change.removed)]
    if not any(change.removed for change in code):
        return []
    added = "\n".join(text for change in code for _, text in change.added if not IMPORT.match(text))
    handled = any(HANDLES.search(text) for change in code for _, text in change.added)
    findings: list[Finding] = []
    for change in code:
        if change.status != "M" or not change.removed:
            continue
        new = change.new_text or ""
        gone = "\n".join(text for _, text in change.removed)
        for what, pattern in KINDS:
            if not pattern.search(gone) or pattern.search(added):
                continue  # it moved, or another check of the kind took its place
            for run in _runs(change):
                hit = next(
                    (
                        (index, number, text)
                        for index, (number, text) in enumerate(run)
                        if pattern.search(TALK.sub("", text))
                        and not IMPORT.match(text)
                        and not text.lstrip().startswith(("//", "#", "*", "/*"))
                    ),
                    None,
                )
                if hit and not _went_with_its_code(run, hit[0], new):
                    findings.append(_finding(change, hit[1], hit[2], what))
                    break  # once for each kind in a file
        findings += _error_handling(change, handled)
    return findings
