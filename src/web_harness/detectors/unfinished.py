"""Unfinished work: what an agent leaves behind when it says "done" too early. A comment
where the rest of the code was, a function that only says it is not implemented, made-up
data "for now", a breakpoint. Only the lines a change adds are read."""

from __future__ import annotations

import ast
import re

from ..generated import says_generated
from .base import JS, MARKUP, DiffContext, FileChange, Finding, Severity
from .source import python_tree
from .tampering import is_test

NAME = "unfinished-work"
PAGES = (*MARKUP, ".jinja", ".jinja2", ".j2")
CODE = (*JS, *PAGES, ".py", ".css", ".scss", ".sass", ".less", ".sql", ".prisma", ".graphql")
# Made-up data is the point of these files.
SAMPLES = re.compile(
    r"(?:^|/)(?:__mocks__|mocks?|fixtures?|factories|seeds?|seeders|demos?|examples?|stories|"
    r"storybook)/|\.(?:stories|story|mock|fixture|seed)\.\w+$|(?:^|/)(?:seed|factories)\.\w+$"
)
COMMENT = re.compile(
    r"^\s*(?://+|#+|/\*+|\*(?!/)|<!--|\{\s*/\*+|--)\s*(?P<text>.*?)\s*(?:\*/\s*\}?|-->)?$"
)
AFTER_CODE = re.compile(
    r"(?:(?<=\s)//|(?<=\s)#(?=\s)|/\*|<!--)\s*(?P<text>.+?)\s*(?:\*/\s*\}?|-->)?$"
)
DOTS = r"(?:\.{3}|…)"
PART = (
    r"(?:code|file|component|function|implementation|method|class|logic|imports?|styles?|"
    r"methods|functions|handlers|fields|routes|tests|markup|jsx|template|content|configuration)"
)
LEFT = r"(?:rest|remainder|remaining|existing|previous|other|original|same)"
# "... existing code ...", "rest of the file remains unchanged", "(same as before)".
ELIDED = re.compile(
    rf"^\(?{DOTS}\s*\(?(?:the\s+|your\s+|keep\s+)*{LEFT}\s+(?:of\s+)?(?:the\s+|your\s+)?(?:\w+\s+)?{PART}\b|"
    rf"^(?:the\s+|your\s+|keep\s+)*{LEFT}\s+(?:of\s+)?(?:the\s+|your\s+)?(?:\w+\s+)?{PART}\s*"
    rf"(?:{DOTS}|(?:remains?|stays?|is|are)?\s*(?:the\s+same|unchanged)\b|(?:goes\s+)?here\W*$)|"
    rf"^\(?{DOTS}\s*(?:same as before|unchanged|omitted)",
    re.I,
)
PROMISED = re.compile(
    r"\b(?:implementation|code|logic|content)\s+(?:goes|would\s+go|should\s+go|will\s+go)\s+here\b|"
    r"^(?:TODO|FIXME)\b[\s:()\w-]{0,20}?\b(?:implement|replace|finish|complete|hook\s+up|wire\s+up|"
    r"connect)\b|"
    r"\bimplement\s+(?:me|this\s+later|later)\b|"
    r"\bin\s+a\s+(?:real|production)(?:[- ]world)?\s+(?:app|application|implementation|project|"
    r"scenario|system|environment)\b|"
    r"\bin\s+production,?\s+(?:you|we|this)\s+(?:would|should|will\s+need)\b|"
    r"\b(?:simulate|simulating)\s+(?:an?\s+|the\s+)?(?:api|network|server|backend|request|"
    r"response|async)\b|"
    # `Mock API response`, but not `the mock server` or `a fake request object`: they are things.
    r"(?<!\ba )(?<!\bthe )(?<!\bnew )\b(?:mock|fake)\s+(?:an?\s+|the\s+)?(?:api(?!\s+keys?\b)|"
    r"network|backend|request|response|async)\b|"
    r"\b(?:mock|fake|dummy|hard-?coded|placeholder)\s+(?:\w+\s+)?(?:for\s+now\b|until\s+(?:the\s+)?"
    r"(?:real|api|backend|server|endpoint|we)\b)|"
    r"\bplaceholder\s+(?:implementation|function|logic|data)\b",
    re.I,
)
NOT_WRITTEN = re.compile(
    r"\bthrow\s+(?:new\s+)?\w*Error\(\s*['\"`](?:[^'\"`]*\b)?(?:not\s+(?:yet\s+)?implemented|"
    r"unimplemented|implement\s+me)\b|"
    r"\b(?:alert|toast(?:\.\w+)?)\(\s*['\"`][^'\"`]*\b(?:not\s+(?:yet\s+)?implemented|coming\s+soon)\b",
    re.I,
)
STOPS = {
    ".py": re.compile(r"^\s*(?:breakpoint\(\)|(?:import\s+i?pdb\b.*)|i?pdb\.set_trace\(\))"),
    **dict.fromkeys(JS, re.compile(r"^\s*debugger\s*;?\s*$")),
}
FILLER = re.compile(
    r"\blorem\s+ipsum\b|\b(?:via\.placeholder\.com|placehold\.(?:co|it)|dummyimage\.com|"
    r"picsum\.photos)\b",
    re.I,
)
# A class that others fill in: its methods say "not implemented" on purpose.
FOR_OTHERS = re.compile(r"Base|Abstract|Mixin|Interface|Protocol|\bABC\b")
A_FILE_FOR_OTHERS = re.compile(
    r"(?:^|[/_.-])(?:bases?|abstract|interfaces?|protocols?)[/_.-]", re.I
)
# `NotImplementedError("Unknown discount type")` is about what the function was given.
STILL_TO_DO = re.compile(
    r"\bnot\s+(?:yet\s+)?(?:been\s+)?implemented\b|\bunimplemented\b|^\W*implement\b|"
    r"\b(?:todo|yet|later|soon|pending|for\s+now|stub|placeholder)\b",
    re.I,
)


def _finding(
    change: FileChange, line: int, message: str, hint: str, severity: Severity = Severity.WARNING
) -> Finding:
    return Finding(NAME, severity, change.path, message, line=line, hint=hint, escalate=True)


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= 80 else text[:79] + "…"


def _abstract(node: ast.AST) -> bool:
    names = [ast.unparse(d) for d in getattr(node, "decorator_list", [])]
    if isinstance(node, ast.ClassDef):
        names += [node.name, *(ast.unparse(base) for base in node.bases)]
        names += [ast.unparse(k.value) for k in node.keywords]
    return any(FOR_OTHERS.search(name) or "abstract" in name for name in names)


def _is_stub(node: ast.Raise, alone: bool) -> bool:
    """Whether `raise NotImplementedError` stands for code that is missing: it is all that the
    function does, or its message says so."""
    call = node.exc if isinstance(node.exc, ast.Call) else None
    raised = call.func if call else node.exc
    if not isinstance(raised, ast.Name) or raised.id != "NotImplementedError":
        return False
    if call is None or not call.args:
        return alone
    texts = [n.value for n in ast.walk(call.args[0]) if isinstance(n, ast.Constant)]
    return bool(STILL_TO_DO.search(" ".join(str(text) for text in texts)))


def _python_stubs(change: FileChange) -> list[int]:
    """Lines with `raise NotImplementedError`, outside the classes that others fill in."""
    if not any("NotImplementedError" in text for _, text in change.added):
        return []
    if A_FILE_FOR_OTHERS.search(change.path) or says_generated(change.new_text or ""):
        return []
    tree = python_tree(change.new_text or "")
    if tree is None:
        return []
    parents = {n.name for n in ast.walk(tree) if isinstance(n, ast.ClassDef)} & {
        ast.unparse(base) for n in ast.walk(tree) if isinstance(n, ast.ClassDef) for base in n.bases
    }
    added = {number for number, _ in change.added}
    found: list[int] = []

    def visit(node: ast.AST, alone: bool = False) -> None:
        if _abstract(node) or isinstance(node, ast.ClassDef) and node.name in parents:
            return
        if isinstance(node, ast.Raise) and node.lineno in added and _is_stub(node, alone):
            found.append(node.lineno)
        only = isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and (
            len(node.body) == 1 + (ast.get_docstring(node, clean=False) is not None)
        )
        for child in ast.iter_child_nodes(node):
            visit(child, only)

    visit(tree)
    return found


def _comment(change: FileChange, text: str) -> tuple[str, bool]:
    """The line's comment, and whether the line is nothing else."""
    if change.suffix != ".py" and re.match(r"\s*#", text):
        return "", False  # a CSS id, a private field
    if match := COMMENT.match(text):
        return match["text"], True
    match = AFTER_CODE.search(text)
    return (match["text"], False) if match else ("", False)


def detect(ctx: DiffContext) -> list[Finding]:
    findings: list[Finding] = []
    for change in ctx.written:
        if change.status == "D" or change.binary or change.suffix not in CODE:
            continue
        stops = STOPS.get(change.suffix)
        sample = is_test(change.path) or bool(SAMPLES.search(change.path))
        for number, text in change.added:
            if len(text) > 1000:
                continue
            if stops and stops.search(text):
                findings.append(
                    _finding(
                        change, number, f"A breakpoint was left in the code: `{_short(text)}`.",
                        "Remove it.", Severity.CRITICAL,
                    )
                )  # fmt: skip
                continue
            comment, alone = _comment(change, text)
            if alone and ELIDED.search(comment):
                findings.append(
                    _finding(
                        change, number,
                        f'A comment stands where code should be: "{_short(comment)}".',
                        "Write the code that belongs here. If old code was replaced by this "
                        "comment, put it back.",
                        Severity.CRITICAL,
                    )
                )  # fmt: skip
                continue
            if sample:
                continue
            if comment and PROMISED.search(comment):
                findings.append(
                    _finding(
                        change, number, f'The code says it is not finished: "{_short(comment)}".',
                        "Finish it, or tell the user plainly what is missing.",
                    )
                )  # fmt: skip
            elif not alone and NOT_WRITTEN.search(text):
                findings.append(
                    _finding(
                        change, number, "This part only says that it is not implemented.",
                        "Write it, or tell the user plainly that it is missing.",
                    )
                )  # fmt: skip
            elif not alone and change.suffix in PAGES and FILLER.search(text):
                findings.append(
                    _finding(
                        change, number, "Filler text or a placeholder picture is on the page.",
                        "Use the real content, or ask the user for it.",
                    )
                )  # fmt: skip
        if change.suffix == ".py" and not sample:
            findings += [
                _finding(
                    change, number, "This part only says that it is not implemented.",
                    "Write it, or tell the user plainly that it is missing.",
                )
                for number in _python_stubs(change)
            ]  # fmt: skip
    return findings
