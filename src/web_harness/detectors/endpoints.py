"""What an endpoint believes, saves and answers.

The owner of a record taken from the request, a whole request body that is saved, a webhook
that does not check who sent it, an internal error sent to the visitor, and a login that can
be tried without end. They need more than one line to see, so they stand apart from
web-security.
"""

from __future__ import annotations

import re

from .base import SCRIPTS, DiffContext, FileChange, Finding, Severity
from .facts import facts
from .tampering import is_test

NAME = "endpoint"
OWNER = r"(?:user|owner|account|author|customer|tenant|org|organization|member)(?:_?[iI]d)"
BODY = r"\b(?:req|request|ctx\.request|event)\.(?:body|query)\b"
READS_JSON = r"await\s+(?:req|request|c\.req|event\.request)\.json\(\s*\)|await\s+readBody\("
OWNER_LINES = (
    re.compile(rf"\b(?P<name>{OWNER})\b['\"]?\s*[:=]\s*{BODY}\.\w+"),
    re.compile(rf"\{{[^}}]*\b(?P<name>{OWNER})\b[^}}]*\}}\s*=\s*(?:{BODY}|{READS_JSON})"),
)
PY_OWNER = re.compile(
    r"\brequest\.(?:data|POST|json|form)(?:\.get\(|\[)\s*['\"]"
    r"(?P<name>(?:user|owner|account|author|customer|tenant|organization|member)(?:_id)?)['\"]"
)
WRITES = r"(?:create|update|insert|upsert|save|insertOne|updateOne|updateMany|insertMany|" \
    r"findByIdAndUpdate|findOneAndUpdate|assign|values|set|build)"  # fmt: skip
THE_BODY = BODY.replace("(?:body|query)", "body")
# Between the brackets of the call itself: in `create(clean(req.body))` something looks at it first,
# and `api.users.create(req, req.body)` gives the request to a function that can.
WHOLE_BODY = re.compile(
    rf"\bdata\s*:\s*{BODY}\s*[,)}}]|\b{WRITES}\(\s*{BODY}\s*[,)]|"
    rf"\b{WRITES}\((?!\s*(?:req|request|ctx|c)\s*,)(?:[^;()]|\([^()]*\))*(?:\.\.\.|,\s*)"
    rf"{THE_BODY}\s*[,)}}]|\bnew [A-Z]\w*\(\s*{BODY}\s*\)"
)
SIGNS = re.compile(r"\bcreate(?:Hmac|Hash|Sign|Verify)\(")  # `.update(req.body)` saves nothing
PY_WHOLE_BODY = re.compile(
    r"\*\*\s*(?:request\.(?:data|POST|json|form)|request\.get_json\(\)|await request\.json\(\))|"
    r"\bfor\s+\w+\s*,\s*\w+\s+in\s+request\.(?:data|POST|json)\.items\(\)"
)
ERROR = r"(?:err|error|e|ex|exc|exception)"
ANSWER = r"\b(?:res|response|reply|ctx|c|NextResponse|Response)\b[^;]*\.(?:json|send)\("
LEAKED_ERROR = re.compile(
    rf"{ANSWER}\s*{ERROR}\s*[,)]|{ANSWER}[^;]*\b{ERROR}\.stack\b|"
    rf"{ANSWER}\s*\{{[^;]*\b(?:error|err|details?)\s*:\s*{ERROR}\s*[,}}]|"
    rf"{ANSWER}\s*\{{\s*(?:error|err)\s*[,}}]"
)
PY_LEAKED_ERROR = re.compile(
    r"\b(?:Response|JsonResponse|HttpResponse|JSONResponse|jsonify|HTTPException)\([^#]*"
    r"\btraceback\.format_exc\(|\breturn\b[^#]*\btraceback\.format_exc\("
)
# What is called `error` can also be a text of the code, so somebody must catch it first.
CAUGHT = re.compile(
    r"\bcatch\s*\(\s*error\b|\.catch\(\s*(?:async\s*)?(?:function\s*)?\(?\s*error\b|"
    r"\(\s*error\b[^()=]*,\s*\w+"  # `(error, req, res) =>`
)
FAR = 30  # lines above, where an error is caught
WEBHOOK_PATH = re.compile(r"webhook|stripe-?events?", re.I)
WEBHOOK_ROUTE = re.compile(
    r"\.(?:post|all)\(\s*['\"`][^'\"`]*webhook|^\s*(?:async\s+)?def\s+\w*webhook\w*\(\s*request",
    re.I,
)
HANDLER = re.compile(
    r"^\s*export\s+(?:async\s+)?(?:function|const)\s+POST\b|^\s*export default\b|"
    r"\.post\(|^\s*(?:async\s+)?def\s+post\(|@\w+\.post\("
)
WEBHOOK_HANDLER = re.compile(
    r"^\s*export\s+(?:async\s+)?(?:function|const)\s+POST\b|\.post\(\s*['\"`]|"
    r"^\s*(?:async\s+)?def\s+post\(|^\s*@Post\("
)
DEFAULT_HANDLER = re.compile(r"^\s*export default\b(?!\s+(?:abstract\s+)?class\b)")
API_FILE = re.compile(r"(?:^|/)(?:pages|server)/api/")
READS_EVENT = re.compile(
    r"\bbody\b|\.(?:json|text)\(|\brawBody\b|\bpayload\b|@Body\b|readBody|readRawBody|"
    r"request\.(?:data|POST|get_json)|\bfunction\s+webhook",
    re.I,
)
# Who asks for a login is no stranger: the page where a user keeps the own webhooks.
ASKS_LOGIN = re.compile(
    r"session|\bauth\w*\(|auth(?:enticate|orize)|require\w*(?:user|auth|login)|current_?user|"
    r"permission|login_required|protected|\bwithAuth",
    re.I,
)
CHECKS_SENDER = re.compile(
    r"signature|constructEvent|hmac|svix|timingSafeEqual|compare_digest|verif|secret|"
    r"authorization|x-hub|unwrap\(",
    re.I,
)
LOGIN_PATH = re.compile(
    r"(?:^|[/_-])(?:log-?in|sign-?in|forgot-?password|reset-?password|otp|verify-?code|"
    r"two-?factor|2fa)(?:$|[/_.-])",
    re.I,
)
LOGIN_ROUTE = re.compile(
    r"\.post\(\s*['\"`](?P<path>[^'\"`]*(?:log-?in|sign-?in|forgot-?password|reset-?password|"
    r"otp|verify-?code)[^'\"`]*)['\"`]",
    re.I,
)
LIMITS = re.compile(
    r"rate-?_?limit|throttl|slow-?down|limiter|\baxes\b|arcjet|turnstile|captcha", re.I
)
SERVER = re.compile(
    r"(?:^|/)(?:api|server|routes?|controllers?|handlers?|functions|webhooks?|backend)(?:/|\.)|"
    r"(?:^|/)route\.[jt]s$|\+server\.[jt]s$|\.controller\.[jt]s$",
)
LIMIT_FILES = re.compile(
    r"(?:^|/)(?:package\.json|pyproject\.toml|requirements[^/]*\.txt|settings[^/]*\.py|"
    r"(?:middleware|proxy|server|app|main|index)\.(?:[jt]s|py))$"
)


# (message, hint)
SAVED = (
    "The whole request is saved, so a visitor can also set fields like `role` or `price`.",
    "Name the fields that may change, or check the body with a strict schema.",
)
LEAKED = (
    "An internal error goes to the visitor, with file names or database details in it.",
    "Log it, and answer with a message of your own.",
)


def _finding(
    change: FileChange,
    line: int,
    message: str,
    hint: str,
    severity: Severity = Severity.WARNING,
) -> Finding:
    return Finding(
        NAME, severity, change.path, message, line=line, hint=hint,
        escalate=severity == Severity.WARNING,
    )  # fmt: skip


def _compared(text: str, line: int, name: str) -> bool:
    """Whether the code after this line compares the name with another one."""
    after = "\n".join(text.splitlines()[line - 1 : line + 20])
    word = rf"\b(?:\w+\.)*{re.escape(name)}\b"
    return bool(
        re.search(rf"{word}\s*(?:!==?|===?)|(?:!==?|===?)\s*{word}", after)
        or re.search(
            rf"\b(?:can|check|assert|require|authorize|verify|ensure)\w*\([^)]*{word}", after
        )
    )


def _is_caught(text: str, line: int, answer: str) -> bool:
    """Whether the error in this answer is one that something threw."""
    if not re.search(r"\berror\b", answer) or re.search(r"\.stack\b|\b5\d\d\b", answer):
        return True
    above = "\n".join(text.splitlines()[max(0, line - 1 - FAR) : line])
    return bool(CAUGHT.search(above))


def _owner(change: FileChange, line: int, name: str) -> Finding:
    return _finding(
        change,
        line,
        f"`{name}` comes from the request, so a visitor can name another user.",
        "Take it from the login, or check that the user may act for it.",
    )


def _scripts(change: FileChange, text: str) -> list[Finding]:
    findings = []
    bodies = set(re.findall(rf"\b(?:const|let)\s+(\w+)\s*(?::[^=]+)?=\s*(?:{READS_JSON})", text))
    bodies |= set(re.findall(rf"\b(?:const|let)\s+(\w+)\s*=\s*{BODY}\s*;?\s*$", text, re.M))
    named = "|".join(map(re.escape, sorted(bodies)))
    saved = re.compile(
        rf"\bdata\s*:\s*(?:{named})\s*[,)}}]|\bdata\s*:\s*\{{\s*\.\.\.(?:{named})\b|"
        rf"\b(?:create|insert|insertOne|values)\(\s*(?:{named})\s*[,)]"
    )
    spread = re.compile(rf"\{{[^}}]*\b({OWNER})\b[^}}]*\}}\s*=\s*(?:{named})\s*;?\s*$")
    for number, line in change.added_code():
        owner = next((m for p in OWNER_LINES if (m := p.search(line))), None)
        name = owner["name"] if owner else ""
        if not name and named and (match := spread.search(line)):
            name = match[1]
        if name and not _compared(text, number, name):
            findings.append(_owner(change, number, name))
        before = "\n".join(text.splitlines()[max(0, number - 4) : number])
        if (WHOLE_BODY.search(line) or named and saved.search(line)) and not SIGNS.search(before):
            findings.append(_finding(change, number, *SAVED))
        if LEAKED_ERROR.search(line) and _is_caught(text, number, line):
            findings.append(_finding(change, number, *LEAKED))
    return findings


def _python(change: FileChange, text: str) -> list[Finding]:
    findings = []
    for number, line in change.added_code():
        owner = PY_OWNER.search(line)
        if owner and not _compared(text, number, owner["name"]):
            findings.append(_owner(change, number, owner["name"]))
        if PY_WHOLE_BODY.search(line):
            findings.append(_finding(change, number, *SAVED))
        if PY_LEAKED_ERROR.search(line):
            findings.append(_finding(change, number, *LEAKED))
    return findings


def _webhook(change: FileChange, text: str) -> list[Finding]:
    if CHECKS_SENDER.search(text) or ASKS_LOGIN.search(text) or not READS_EVENT.search(text):
        return []
    own = WEBHOOK_PATH.search(change.path)
    api = own and API_FILE.search(change.path)
    for number, line in change.added:
        if (
            WEBHOOK_ROUTE.search(line)
            or own
            and WEBHOOK_HANDLER.search(line)
            or api
            and DEFAULT_HANDLER.search(line)
        ):
            return [
                _finding(
                    change,
                    number,
                    "This webhook does not check who sent it, so anyone can send a made-up event.",
                    "Check the sender's signature on the raw body before you use it.",
                )
            ]
    return []


def _login(ctx: DiffContext, change: FileChange, text: str) -> list[Finding]:
    if LIMITS.search(text):
        return []
    own = LOGIN_PATH.search(change.path)
    line = next(
        (n for n, t in change.added if LOGIN_ROUTE.search(t) or own and HANDLER.search(t)), None
    )
    if line is None:
        return []
    known = facts(ctx)
    files = [path for path in known.files if LIMIT_FILES.search(path)][:60]
    if any(LIMITS.search(found) for _, found in known.texts(files)):
        return []
    return [
        _finding(
            change,
            line,
            "Nothing here limits how often a password or a code can be tried.",
            "Add a rate limit, unless your host or your login service has one.",
            Severity.INFO,
        )
    ]


def detect(ctx: DiffContext) -> list[Finding]:
    findings: list[Finding] = []
    for change in ctx.written:
        text = change.new_text
        if not text or not change.added or is_test(change.path):
            continue
        if change.suffix in SCRIPTS and SERVER.search(change.path):
            findings += _scripts(change, text)
        elif change.suffix == ".py":
            findings += _python(change, text)
        else:
            continue
        findings += _webhook(change, text) + _login(ctx, change, text)
    return findings
