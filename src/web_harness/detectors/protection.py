"""Protection that a change only takes away.

An agent rewrites a handler and the login check is gone. The tests pass, the page works, and
no line of the new code looks wrong, because the mistake is in what is not there any more. This
reads the removed lines: a check that no added line brings back, in code that is still there.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cached_property

from .base import (
    JS,
    LONG_LINE,
    MARKUP,
    DiffContext,
    FileChange,
    Finding,
    Lines,
    Severity,
    places,
    split_lines,
)
from .names import CLEANING, HOLDERS, WHO, protects, without_protection, word_set, words
from .names import NAME as A_NAME
from .source import code_lines
from .tampering import is_test

NAME = "removed-protection"
INPUT = "a check of the input"
STOPS = "a check that stops with an error"
REFUSAL = "a refusal"
OWNER = "a condition on whose data it is"

# What the words in a name do not tell.
KINDS = (
    (
        WHO,
        re.compile(
            r"\b(?:with(?:Auth|Admin)\w*|getServerSession|currentUser|getCurrentUser|"
            r"get_current_\w*user\w*|Current\w*User|permission_classes|user_passes_test|"
            r"has_perms?|UseGuards|requiresAuth|protectedProcedure|jwt\.verify|auth(?=\(\))|"
            r"session\??\.user|request\.user|req\.user)\b|"
            r"@(?:requires|authenticated|protected|authorized|Roles|Permissions)\b|"
            r"\b(?:[uU]ser|[aA]ccount|[tT]oken|[mM]ember)\w*\??\.(?:is_active|isActive|email_?[vV]erified|"
            r"is_?[bB]anned|banned|suspended|disabled)\b(?!\s*=[^=])"
        ),
    ),
    (
        "a limit on the method of a request",
        re.compile(r"@require_(?:http_methods|POST|GET|safe)\b"),
    ),
    (
        "a protective setting",
        re.compile(
            r"\b(?:X-Frame-Options|X-Content-Type-Options|nosniff|Content-Security-Policy|"
            r"Strict-Transport-Security|content_security_policy)\b|"
            r"\bhttp_?[oO]nly\b\W{1,3}[tT]rue|\bsame_?[sS]ite\b\W{1,4}(?:[sS]trict|[lL]ax)|"
            r"\bsecure\b\W{1,3}[tT]rue|\bautoescape\W{1,3}(?:True|select_autoescape)|"
            r"\brejectUnauthorized\W{1,3}true|\bsandbox=[\"'{]|;\s*sandbox\b|\bno(?:opener|referrer)\b|"
            r"\b(?:allow_redirects|follow_redirects|followRedirects?|trust_env)\W{1,3}[fF]alse|"
            r"\bredirect\W{1,3}['\"](?:error|manual)|\bmaxRedirects\W{1,3}\d|\balgorithms\W{1,3}\[|"
            r"\bhelmet\(|\bresolve_entities\W{1,3}False"
        ),
    ),
    (
        "a check against changed prototypes",
        re.compile(r"__proto__|\bhasOwn(?:Property)?\b|\bObject\.create\(null\)"),
    ),
    (
        INPUT,
        re.compile(
            r"\.(?:safeParse(?:Async)?|parseAsync)\b|"
            r"\b\w*[Ss]chema\.(?:parse|validate\w*)(?=\([^)]*\b(?:req|request|body|input|params|query|"
            r"form\w*|payload|data|args|json|headers|event|message|searchParams)\b)|"
            r"\bis_valid(?=\()|\bzValidator\b|"
            r"\bvalidationResult\b|\bfull_clean\b|\braise_exception=True"
        ),
    ),
    (
        "a rate limit",
        re.compile(
            r"\b(?:rate_?[lL]imit\w*|throttle_(?:classes|scope)|\w*[rR]ateLimit\w*|\w*[lL]imiter)\b|"
            r"@[tT]hrottle\b"
        ),
    ),
    (
        "protection against forged requests (CSRF)",
        re.compile(r"\bcsrf_(?:protect|token)\b|\bCsrfViewMiddleware\b|\bcsrfProtection\b|"
                   r"\bCSRFProtect\b"),
    ),
    (CLEANING, re.compile(r"\bDOMPurify\b|\bbleach\.clean\b")),
    (
        "a check of the sender's signature",
        re.compile(r"\bconstructEvent\w*|\btimingSafeEqual\b|\bcompare_digest\b"),
    ),
    (
        "a database transaction",
        re.compile(
            r"\btransaction\.atomic\b|\$transaction\b|\bselect_for_update\b|\bwith_for_update\b"
        ),
    ),
)  # fmt: skip
# These stand in a text: `res.setHeader('X-Frame-Options', 'DENY')`.
IN_TEXTS = ("a protective setting", "a check against changed prototypes")
REFUSES = re.compile(
    r"\b(?:Forbidden|Unauthori[sz]ed|PermissionDenied|AccessDenied|Not(?:Authorized|Authenticated)|"
    r"AuthenticationFailed|AuthenticationError|AuthorizationError|PermissionError)\w*\b|"
    r"\b(?:abort|sendStatus)\(\s*40[13]\b|\bstatus(?:_?[cC]ode)?\W{1,4}40[13]\b|\bHTTP_40[13]_\w+|"
    r"['\"](?:UNAUTHORIZED|FORBIDDEN|unauthorized|forbidden)['\"]"
)
# These read the answer of another program, or name all the errors there are.
READS = re.compile(
    r"\b(?:except|catch|instanceof|isinstance|class|case|switch|typeof|interface|type|enum)\b|[=!]="
)
ASKS = re.compile(r"^\s*(?:\}\s*)?(?:else\s+)?(?:if|elif|assert|unless)\b")
ENDS = re.compile(
    r"\b(?:raise|throw)\b|\b(?:abort|sendStatus)\(\s*4\d\d|\bstatus(?:_?[cC]ode)?\W{1,4}4\d\d\b|"
    r"\bHTTP_4\d\d_\w+|\bHttpResponse(?:BadRequest|Forbidden|NotFound)\b|\bHttp404\b|"
    r"\bnext\(\s*(?:new\s|err)|"
    r"\breturn\b.*\b\w*(?:[eE]rror|[iI]nvalid|[bB]adRequest|[nN]otFound|[dD]enied)\w*\("
)
# `order.find({ id, userId })`: the same line without the last word gives the order of anybody.
OWNS = re.compile(
    r"(?:(?:current|request|logged)_?)?(?:user|owner|author|team|org|organi[sz]ation|workspace|tenant|"
    r"account|member|customer|company|created_?by)(?:_?(?:id|uuid|slug|pk))?s?"
)
QUERY = re.compile(
    r"\b(?:where|filter\w*|exclude|find\w*|get\w*|select|query|update\w*|delete\w*|remove\w*|exists|"
    r"count)\b.*[({]",
    re.IGNORECASE,
)
# Text and logs only talk about a check.
TEXT = re.compile(r"(\b[rbuRBU]*[fF][rR]?)?(['\"`])((?:\\.|(?!\2).)*)\2")
LOG = re.compile(r"\b(?:console|logger|logging|log)\.\w+\(.*|\bprint\(.*")
HOLE = re.compile(r"\$?\{([^{}]*)\}")
NAMED = re.compile(
    r"\b(?:def|function\*?|class)\s+(\w+)|\b(?:const|let|var)\s+(\w+)\s*(?::[^=]+)?=\s*(?:async\b|\(|"
    r"function\b)|^\s*(?:(?:public|private|protected|static|async|get|set)\s+)*(#?\w+)\s*\([^)]*\)\s*"
    r"(?::[^{]+)?\{\s*$|"
    r"\.(?:get|post|put|patch|delete|all|use)\(\s*['\"]([^'\"]+)['\"]"
)
KEYWORDS = {"if", "for", "while", "switch", "catch", "return", "function", "with"}
DEFINES = re.compile(r"\b(?:def|function\*?|class|interface|type|enum|const|let|var|import)\s+$")
# `isAdmin` says who somebody is. It stops nobody unless something is decided with it.
STATES = word_set("is has can are was owns use")
DECIDES = re.compile(
    r"^\s*(?:\}?\s*(?:else\s+)?if\b|elif\b|assert\b|unless\b|&&|\|\||and\b|or\b|!|not\b|class\b)"
)
# `router.get('/orders', requireUser, handler)`
MIDDLEWARE = re.compile(
    r"^(?:require|ensure|assert|verify|check|authorize|authenticate|restrict|protect|guard|enforce)|"
    r"(?:[rR]equired|[oO]nly|Mixin|[gG]uard|[mM]iddleware)$"
)
CATCHES = re.compile(r"\bcatch\s*(?:\([^)]*\))?\s*\{|^\s*except\b[^\n]*:", re.M)
HANDLES = re.compile(r"\bcatch\b|^\s*except\b|\bonError\b|ErrorBoundary|errorElement|error\.tsx")
WORD = re.compile(r"\w+")
CALLED = re.compile(r"\b(\w+)\s*\(")
# One check for every page: it stands for the ones that are gone.
EVERYWHERE = re.compile(
    r"\.use\(|\bdependencies\s*=|\bDEFAULT_PERMISSION_CLASSES\b|\bbefore_request\b|\bMIDDLEWARE\b|"
    r"\bmiddleware\b|\bmatcher\b|\bbeforeEach\b|\bbeforeLoad\b|\bpreHandler\b"
)
# Words that do not check anything. A line that keeps its other words and gets one of these is
# the old line without its protection.
PLAIN = word_set(
    "fetch axios http https request requests get open path join resolve str string format f await "
    "async new return const let var this self true false none null undefined any safe raw text "
    "json parse loads load read write send render dirname fs os url href data value body params "
    "query result input content html allowany public publicprocedure anonymous void 0 1"
)
GETTERS = word_set("get fetch load find read use open to parse")


def _words(text: str) -> Counter[str]:
    return Counter(WORD.findall(text.lower()))


def _owners(found: Counter[str]) -> int:
    """How many of these words name whose data it is."""
    return sum(count for word, count in found.items() if OWNS.fullmatch(word))


def _plain(name: str) -> bool:
    found = words(name)
    return name.lower() in PLAIN or (bool(found) and found[0] in GETTERS)


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _opens(line: str) -> int:
    line = TEXT.sub("", line)
    return sum(map(line.count, "([{")) - sum(map(line.count, ")]}"))


def _code(line: str, markup: bool) -> str:
    """The line without its logs and its texts. The values that a text shows stay."""
    line = LOG.sub("", line)
    if markup:
        return line
    return TEXT.sub(
        lambda text: (
            " ".join(HOLE.findall(text[3])) if text[1] or text[2] == "`" else text[2] + text[2]
        ),
        line,
    )


def _checks(kind: str, name: str, code: str, start: int, end: int) -> bool:
    """Whether this name does something here, and is not only the name of a value."""
    *holder, name = re.split(r"\??\.", name)
    before, after = code[:start].rstrip(), code[end:].lstrip()
    if DEFINES.search(code[:start]):
        return False
    # `isAdmin: true`, `isAdmin={x}` and `is_admin=True` are values with this name.
    if (after[:1] in (":", "?") and after[:2] != "?.") or re.match(r"=(?![=>])", after):
        return False
    if before.endswith("@") or (before.endswith("|") and not before.endswith("||")):
        return True
    called = after.startswith("(")
    if kind == CLEANING:
        return called or before.endswith(".map(")
    if kind != WHO:
        return called or bool(re.search(r"\bin(?:\s+self\.)?$", before) and "for " not in before)
    first = words(name)[:1]
    if first and first[0] in STATES:
        return bool(DECIDES.search(code))
    if called or DECIDES.search(code):
        return True
    middleware = MIDDLEWARE.search(name) or holder[-1:] and holder[-1] in HOLDERS
    return before.endswith((",", "(", "[")) and bool(middleware)


def _uses(line: str, markup: bool = False) -> Iterator[tuple[str, str]]:
    """The protection that a line of code uses: what it does, and its name."""
    code = _code(line, markup)
    for match in A_NAME.finditer(code):
        kind = protects(match[0])
        if kind and _checks(kind, match[0], code, *match.span()):
            yield kind, re.split(r"\??\.", match[0])[-1]
    for kind, pattern in KINDS:
        for match in pattern.finditer(line if kind in IN_TEXTS else code):
            yield kind, match[0]
    if REFUSES.search(line) and code.strip() and not READS.search(code):
        yield WHO, REFUSAL


@dataclass(frozen=True)
class Place:
    """One place of a change, without its comments and empty lines."""

    removed: Lines
    added: Lines

    @cached_property
    def new(self) -> list[tuple[Counter[str], list[str]]]:
        """The words and the called names of each added line."""
        return [(_words(text), CALLED.findall(text)) for _, text in self.added if WORD.search(text)]

    def without(self, text: str, name: str = "") -> bool:
        """Whether an added line says the same as this one without its protection."""
        old = _words(text)
        bare = without_protection(name)
        return any(
            (old & new).total() * 2 >= new.total()
            and bool(old - new)
            and all(word in PLAIN or word == bare for word in new - old)
            for new, _ in self.new
        )

    def of_anybody(self, line: tuple[int, str]) -> bool:
        """Whether an added line asks for the same data as this one, but of anybody."""
        old = _words(line[1])
        return bool(QUERY.search(line[1])) and any(
            (old & new).total() * 2 >= new.total()
            and _owners(old - new) > 0
            and all(word in PLAIN for word in new - old)
            for new, _ in self.new
        )

    def replaced(self, text: str) -> bool:
        """Whether an added line has something that we do not know in place of the protection."""
        old = _words(text)
        return any(
            (old & new).total() * 2 >= new.total()
            and any(name.lower() not in old and not _plain(name) for name in called)
            for new, called in self.new
        )

    def stays(self, text: str) -> bool:
        """Whether the added lines still have this line, maybe changed a little."""
        old = _words(text)
        return any((old & new).total() * 2 >= old.total() for new, _ in self.new)

    def statement(self, at: int) -> range:
        """The removed lines that belong to the statement at this line, with its block."""
        lines = [text for _, text in self.removed]
        first = at
        depth = 0
        for index in range(at - 1, max(-1, at - 12), -1):
            depth += _opens(lines[index])
            if depth > 0:
                first, depth = index, 0
        last, depth = first, 0
        deep = _indent(lines[first])
        for index in range(first, len(lines)):
            depth += _opens(lines[index])
            last = index
            if depth <= 0 and (index + 1 == len(lines) or _indent(lines[index + 1]) <= deep):
                break
        return range(first, last + 1)

    def still_there(self, at: int, moved: set[str], name: str = "") -> bool:
        """Whether the code that this line protects is still there, without it."""
        text = self.removed[at][1]
        if text.lstrip().startswith("@") or self.without(text, name):
            return True
        if self.replaced(text):
            return False
        own = self.statement(at)
        rest = [
            line
            for index, (_, line) in enumerate(self.removed)
            if index not in own and len(line.strip()) > 3
        ]
        gone = [line for line in rest if line.strip() not in moved and not self.stays(line)]
        return len(gone) <= 2 or len(gone) * 2 <= len(rest)

    def stops(self, at: int) -> bool:
        """Whether a condition at this line ends the work with an error, and nothing that is put in
        can do the same: another condition, or a function that we do not know."""
        lines = [text for _, text in self.removed]
        if not ASKS.match(lines[at]) or any(
            ASKS.match(text) or ENDS.search(text) for _, text in self.added
        ):
            return False
        known = set(CALLED.findall("\n".join(lines)))
        if any(name not in known and not _plain(name) for _, called in self.new for name in called):
            return False
        return any(ENDS.search(lines[index]) for index in self.statement(at))


def _went_with_its_code(run: Lines, at: int, text: str) -> bool:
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
    kept = {line.strip() for line in split_lines(new)}
    lines = split_lines(old)
    for number, text in change.removed:
        if not re.match(r"\s*try\s*[:{]", text):
            continue
        inside = [line.strip() for line in lines[number : number + 4]]
        if any(len(line) > 12 and line in kept for line in inside):
            return [_finding(change, number, text, "the handling of an error")]
    return []


def _is_page(change: FileChange) -> bool:
    return change.suffix in MARKUP and change.suffix not in (".tsx", ".jsx")


def _tells(change: FileChange, text: str) -> bool:
    """Whether a removed line needs a closer look."""
    return bool(
        ENDS.search(text)
        or any(_uses(text, _is_page(change)))
        or (QUERY.search(text) and _owners(_words(text)))
    )


def _spots(change: FileChange) -> list[Place]:
    """The places of a change, with only the code."""
    codes = [code_lines(text or "", change.suffix) for text in (change.old_text, change.new_text)]
    return [
        Place(
            *(
                [(number, code[number - 1]) for number, _ in side if code[number - 1].strip()]
                for side, code in zip(sides, codes, strict=True)
            )
        )
        for sides in places(change)
    ]


def _taken(change: FileChange, others: list[str], everywhere: set[str]) -> Iterator[Finding]:
    """The checks that are gone from one file. ``others``: what the change adds to other files."""
    page = _is_page(change)
    spots = _spots(change)
    # How often each protection is used less. The lines that did not change say the same twice.
    less: Counter[tuple[str, str]] = Counter()
    for spot in spots:
        for sign, side in ((1, spot.removed), (-1, spot.added)):
            for _, text in side:
                for kind, name in _uses(text, page):
                    less[kind, name] += sign
                    less[kind, ""] += sign
                less[STOPS, ""] += sign * bool(ENDS.search(text))
                less[OWNER, ""] += sign * _owners(_words(text))
    moved = {text.strip() for spot in spots for _, text in spot.added}
    new = change.new_text or ""
    elsewhere = "\n".join(others)
    told = set(everywhere)

    def gone(spot: Place, at: int, name: str = "") -> bool:
        return not _went_with_its_code(spot.removed, at, new) and spot.still_there(at, moved, name)

    for spot in spots:
        for at, (number, text) in enumerate(spot.removed):
            for kind, name in _uses(text, page):
                if kind in told or less[kind, ""] <= 0 or less[kind, name] <= 0:
                    continue
                if name != REFUSAL and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", elsewhere):
                    continue  # it moved
                if gone(spot, at, name):
                    told.add(kind)
                    yield _finding(change, number, text, kind)
    if WHO not in told and less[OWNER, ""] > 0 and not page:
        for number, text in [
            line for spot in spots for line in spot.removed if spot.of_anybody(line)
        ]:
            told.add(OWNER)
            yield _finding(change, number, text, OWNER)
            break
    if told or less[STOPS, ""] <= 0:
        return
    for spot in spots:
        for at, (number, text) in enumerate(spot.removed):
            if spot.stops(at) and gone(spot, at):
                old = _words(text)
                if not any((old & _words(line)).total() * 2 >= old.total() for line in others):
                    yield _finding(change, number, text, STOPS)
                    return


def detect(ctx: DiffContext) -> list[Finding]:
    code = [
        change
        for change in ctx.written
        if change.suffix in (*JS, ".py", ".html")
        and not is_test(change.path)
        and (change.new_text is not None or change.status == "D")  # not too large to be read
        and (change.old_text is not None or change.status == "A")
        and all(len(text) <= LONG_LINE for _, text in change.removed)
    ]
    taken = [
        change
        for change in code
        if change.status == "M" and any(_tells(change, text) for _, text in change.removed)
    ]
    added: dict[str, list[str]] = {}
    if taken:
        for change in code:
            lines = code_lines(change.new_text or "", change.suffix)
            added[change.path] = [lines[number - 1] for number, _ in change.added]
    everywhere = {
        kind
        for lines in added.values()
        for text in lines
        if EVERYWHERE.search(text)
        for kind, _ in _uses(text)
    }
    findings: list[Finding] = []
    for change in taken:
        others = [
            text for path, lines in added.items() if path != change.path for text in lines if text
        ]
        findings += _taken(change, others, everywhere)
    handled = any(HANDLES.search(text) for change in code for _, text in change.added)
    for change in code:
        if change.status == "M" and change.removed:
            findings += _error_handling(change, handled)
    return findings
