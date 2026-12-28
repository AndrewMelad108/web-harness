"""Web security: new lines that open a known hole. OWASP's usual list, as far as a line
of code can show it; Semgrep, CodeQL or your scanner go further."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .base import DiffContext, Finding, Severity
from .tampering import is_test

NAME = "web-security"
JS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte", ".astro")
PY = (".py",)
TEMPLATES = (".html", ".jinja", ".jinja2", ".j2")  # what a Python server renders
CRITICAL, WARNING = Severity.CRITICAL, Severity.WARNING

# What a visitor sends, as the code reads it.
FROM_REQUEST = r"\b(?:req|request|ctx\.request)\.(?:params|query|body)\b"
PY_REQUEST = r"\brequest\.(?:GET|POST|args|form|json|data|query_params|path_params)\b"


@dataclass(frozen=True)
class Rule:
    suffixes: tuple[str, ...]  # () = any file
    pattern: re.Pattern[str]
    severity: Severity
    message: str
    hint: str
    skip: re.Pattern[str] | None = None
    wraps: bool = False  # a call that a formatter broke after its "(" is read as one line


SANITIZED = re.compile(r"sanitize|DOMPurify|escape|JSON\.stringify", re.I)
LOGIN_KEY = r"[^,]*(?:token|jwt|secret|password|session)"
SQL = r"(?:SELECT|INSERT\s+INTO|UPDATE|DELETE\s+FROM|DROP|ALTER)\s"
# A web address compared with a piece of text: "zoom.us" is also in "zoom.us.evil.example".
ADDRESS = r"\b\w*(?:url|uri|link|href|host|hostname|netloc|domain|origin)"
FILE_TYPES = (
    r"(?:html?|js|mjs|css|json|xml|txt|pdf|png|jpe?g|gif|svg|webp|ico|csv|zip|mp4|webmanifest)"
)
SITE = rf"(?:[\w-]+\.)+(?!{FILE_TYPES}['\"`])[a-z]{{2,}}"
OR_EMPTY = r"(?:\s*(?:or|\|\||\?\?)\s*(?:''|\"\")\s*\))?"  # (parts.hostname or "").endswith(...)
PART_OF_ADDRESS = re.compile(
    rf"\.starts_?with\(\s*\(?\s*['\"`]https?://{SITE}['\"`]|"
    rf"{ADDRESS}{OR_EMPTY}(?:\??\.\w+\(\))*\??\."
    rf"(?:ends_?with|includes)\(\s*\(?\s*['\"`]{SITE}['\"`]|"
    rf"['\"]{SITE}['\"]\s+(?:not\s+)?in\s+(?:\w+\.)*{ADDRESS}\b(?!\s*\()",
    re.I,
)
RULES = (
    Rule(
        (*JS, *PY),
        PART_OF_ADDRESS,
        WARNING,
        "A web address is checked by a part of its text, so another site can pass.",
        "Parse it and compare the whole host: the site itself, or a name that ends with a dot "
        "and the site.",
        wraps=True,
    ),
    Rule(
        JS,
        re.compile(r"dangerouslySetInnerHTML|\bv-html=|\{@html\b|\.innerHTML\s*\+?=|insertAdjacentHTML\(|"
                   r"document\.write\(|\bset:html="),
        WARNING,
        "Raw HTML goes into the page.",
        "Use text. If it must be HTML, clean it first with the project's sanitizer.",
        re.compile(rf"{SANITIZED.pattern}|\.innerHTML\s*=\s*(?:''|\"\"|``)\s*;?\s*$", re.I),
    ),
    Rule(  # apart from the rule above: "sanitizer" in the line is not a sanitizer's work
        JS,
        re.compile(r"\bbypassSecurityTrust(?:Html|Style|Script|Url|ResourceUrl)\b"),
        WARNING,
        "Angular's cleaning of this value is turned off.",
        "Bind the value as it is: Angular cleans it. The address of a frame must come from a "
        "fixed list.",
        re.compile(r"DOMPurify"),
    ),
    Rule(
        JS,
        re.compile(rf"\bAsyncStorage\.setItem\(\s*{LOGIN_KEY}", re.I),
        WARNING,
        "A login token is saved on the phone without encryption.",
        "Use expo-secure-store or react-native-keychain.",
    ),
    Rule(  # another object's `eval` is its own method: `redis.eval(script)`, `page.$eval(...)`
        JS,
        re.compile(r"(?:^|[^\w$.]|\.{3}|\b(?:window|globalThis|self|global|top|parent|contentWindow|"
                   r"defaultView)\??\.)eval\s*\(|"
                   r"\bnew Function\s*\(|\bset(?:Timeout|Interval)\s*\(\s*['\"`]"),
        CRITICAL,
        "Text is run as code.",
        "Write the code directly, or parse the data.",
    ),
    Rule(
        JS,
        re.compile(rf"\b(?:localStorage|sessionStorage)\.setItem\(\s*{LOGIN_KEY}", re.I),
        WARNING,
        "A login token is saved where any script on the page can read it.",
        "Use an HttpOnly cookie that the server sets.",
    ),
    Rule(
        JS,
        re.compile(r"\bpostMessage\([^)]*,\s*['\"]\*['\"]"),
        WARNING,
        "A message is sent to any site.",
        "Name the target origin.",
    ),
    Rule(
        JS,
        re.compile(rf"(?:\$queryRawUnsafe|\$executeRawUnsafe|sql\.raw)\s*\(|"
                   rf"\b(?:query|execute|raw)\(\s*`\s*{SQL}[^`]*\$\{{", re.I),
        CRITICAL,
        "SQL is built from values.",
        "Use parameters, or the library's tagged template.",
    ),
    Rule(
        JS,
        re.compile(r"\b(?:exec|execSync)\(\s*(?:`[^`]*\$\{|['\"][^'\"]*['\"]\s*\+)"),
        CRITICAL,
        "A shell command is built from values.",
        "Use execFile with a list of arguments.",
    ),
    Rule(
        JS,
        re.compile(r"\b(?:redirect|location\.(?:href|assign|replace))\s*[=(]\s*"
                   r"(?:req\.(?:query|params|body)|searchParams\.get\(|params\.get\()"),
        WARNING,
        "A redirect goes to an address from the request.",
        "Allow only paths of this site.",
    ),
    Rule(
        JS,
        re.compile(r"rejectUnauthorized\s*:\s*false|NODE_TLS_REJECT_UNAUTHORIZED['\"\]]*\s*[=:]\s*['\"]?0"),
        CRITICAL,
        "TLS certificates are not checked.",
        "Install the right certificate instead.",
    ),
    Rule(
        (),
        re.compile(r"Access-Control-Allow-Origin['\"]?\s*[,:=]\s*['\"]\*|\borigin\s*:\s*(?:true|['\"]\*['\"])|"
                   r"CORS_(?:ALLOW_ALL_ORIGINS|ORIGIN_ALLOW_ALL)\s*=\s*True|allow_origins\s*=\s*\[\s*['\"]\*"),
        WARNING,
        "Any site may call this server (CORS *).",
        "List the origins that need it.",
    ),
    Rule(
        (*JS, *PY, ".json", ".toml", ".conf"),
        re.compile(r"(?:script-src|default-src)[^;\n]*'unsafe-(?:inline|eval)'"),
        WARNING,
        "The content security policy is weaker (unsafe-inline or unsafe-eval).",
        "Use a nonce or a hash.",
    ),
    Rule(
        (*JS, *PY),
        re.compile(r"\b(?:httpOnly|secure)\s*:\s*false|(?:SESSION|CSRF)_COOKIE_(?:SECURE|HTTPONLY)\s*=\s*False|"
                   r"\b(?:httponly|secure)\s*=\s*False"),
        WARNING,
        "A cookie is readable by scripts or sent without HTTPS.",
        "Keep httpOnly and secure on for login cookies.",
    ),
    Rule(
        PY,
        re.compile(r"@csrf_exempt\b|csrf_exempt\(|\bWTF_CSRF_ENABLED\s*=\s*False"),
        WARNING,
        "CSRF protection is off here.",
        "Keep it, unless the endpoint does not use cookies (a webhook checks a signature).",
    ),
    Rule(
        (*PY, *TEMPLATES),
        re.compile(r"\bmark_safe\(|\|\s*safe\b|Markup\(|autoescape\s*=\s*False"),
        WARNING,
        "Raw HTML goes into the page.",
        "Use format_html, or leave the value escaped.",
        SANITIZED,
    ),
    Rule(
        PY,
        re.compile(rf"\.(?:execute|raw|extra)\(\s*(?:f['\"]|['\"][^'\"]*['\"]\s*(?:%|\+|\.format))|"
                   rf"=\s*f['\"]{{1,3}}\s*{SQL}", re.I),
        CRITICAL,
        "SQL is built from values.",
        "Pass the values as parameters.",
    ),
    Rule(
        PY,
        re.compile(r"\bshell\s*=\s*True|\bos\.system\(|\bpickle\.loads?\(|\byaml\.load\((?!.*Safe)|(?<![\w.])(?:eval|exec)\("),
        WARNING,
        "Input could run as code here.",
        "Use a list of arguments, json, or yaml.safe_load.",
    ),
    Rule(
        PY,
        re.compile(r"\bverify\s*=\s*False\b"),
        CRITICAL,
        "TLS certificates are not checked.",
        "Install the right certificate instead.",
    ),
    Rule(
        PY,
        re.compile(r"^\s*DEBUG\s*=\s*True\b|\.run\([^)]*debug\s*=\s*True|^\s*ALLOWED_HOSTS\s*=\s*\[\s*['\"]\*"),
        WARNING,
        "A debug setting is on in code.",
        "Read it from the environment, off by default.",
    ),
    Rule(
        PY,
        re.compile(r"permission_classes\s*=\s*[\[(]\s*(?:permissions\.)?AllowAny|authentication_classes\s*=\s*[\[(]\s*[\])]"),
        WARNING,
        "This endpoint is open to everyone.",
        "Say why it is public, or set who may use it.",
    ),
    Rule(
        PY,
        re.compile(r"^\s*fields\s*=\s*['\"]__all__['\"]"),
        WARNING,
        "Every field of the model is exposed.",
        "List the fields the client needs.",
    ),
    Rule(
        JS,
        re.compile(r"\bcors\(\s*\)"),
        WARNING,
        "Any site may call this server (CORS *).",
        "List the origins that need it.",
    ),
    Rule(
        JS,
        re.compile(rf"\b(?:readFile|createReadStream|writeFile|createWriteStream|unlink|rm|sendFile|"
                   rf"download|join|resolve)(?:Sync)?\([^;]*{FROM_REQUEST}"),
        WARNING,
        "A file path is built from the request, so it can leave its folder (../).",
        "Take the file's name only (path.basename), or check that the full path stays inside.",
        re.compile(r"basename\(|\broot\s*:|Promise|encodeURIComponent"),
    ),
    Rule(
        JS,
        re.compile(rf"\b(?:fetch|axios(?:\.\w+)?|got(?:\.\w+)?)\(\s*{FROM_REQUEST}"),
        WARNING,
        "The server opens an address that the visitor chose, also inside your network.",
        "Allow only the hosts it needs.",
    ),
    Rule(
        JS,
        re.compile(r"\b\w*(?:token|secret|(?<![a-z])otp|password|nonce|resetCode|sessionId|apiKey)\w*"
                   r"\s*[:=][^;]*Math\.random\(", re.I),
        WARNING,
        "A secret is made with Math.random, which can be guessed.",
        "Use crypto.randomUUID() or crypto.getRandomValues().",
    ),
    Rule(
        JS,
        re.compile(r"\balgorithms\s*:\s*\[[^\]]*['\"]none['\"]", re.I),
        CRITICAL,
        "A login token without a signature is accepted.",
        "Name the algorithm you sign with.",
    ),
    Rule(
        PY,
        re.compile(r"\bverify_signature['\"]?\s*[:=]\s*False|"
                   r"\balgorithms\s*=\s*\[[^\]]*['\"]none['\"]", re.I),
        CRITICAL,
        "A login token without a checked signature is accepted.",
        "Check the signature, and name the algorithm.",
    ),
    Rule(
        PY,
        re.compile(rf"(?:\bopen|\bPath|\bos\.path\.join|\bFileResponse|\bsend_file)\([^#]*{PY_REQUEST}"),
        WARNING,
        "A file path is built from the request, so it can leave its folder (../).",
        "Take the file's name only, or check that the resolved path stays inside.",
        re.compile(r"secure_filename|basename|\.name\b"),
    ),
    Rule(
        PY,
        re.compile(rf"\b(?:requests|httpx|client|session)\.(?:get|post|put|request|head)\(\s*{PY_REQUEST}"),
        WARNING,
        "The server opens an address that the visitor chose, also inside your network.",
        "Allow only the hosts it needs.",
    ),
    Rule(
        PY,
        re.compile(r"\b\w*(?:token|secret|(?<![a-z])otp|password|nonce|reset_code|api_key)\w*"
                   r"\s*=[^#]*(?<![\w.])random\.(?:choices?|rand\w+|sample|getrandbits)\(", re.I),
        WARNING,
        "A secret is made with random, which can be guessed.",
        "Use the secrets module.",
    ),
)  # fmt: skip
# `target[key] = merge(target[key], ...)`: a key named __proto__ changes every object.
DEEP_MERGE = re.compile(r"(\w+)\[(\w+)\]\s*=\s*\w*(?:merge|extend|assign)\w*\(\s*\1\[\2\]", re.I)
SAFE_KEYS = re.compile(r"__proto__|hasOwn|Object\.create\(null\)|new Map\(")
# A public prefix puts the value in the JavaScript that every visitor downloads.
PUBLIC_SECRET = re.compile(
    r"\b(?:NEXT_PUBLIC|VITE|NUXT_PUBLIC|PUBLIC|REACT_APP|GATSBY|EXPO_PUBLIC)_\w*"
    r"(?:SECRET|PRIVATE|PASSWORD|SERVICE_ROLE|ADMIN_KEY|DATABASE_URL)\w*"
)
SETTINGS_FOR_DEV = re.compile(
    r"(?:^|/)(?:local|dev|development|test|testing)\w*\.py$|/settings/(?:dev|test|local)"
)


def _broken_call(added: dict[int, str], number: int) -> str:
    """What follows a line that ends in "(", when the change added that too."""
    rest = ""
    text = added[number]
    while text.rstrip().endswith("(") and number + 1 in added:
        number += 1
        text = added[number]
        rest += text.strip()
    return rest


def detect(ctx: DiffContext) -> list[Finding]:
    findings: list[Finding] = []
    for change in ctx.changes:
        if change.status == "D" or change.binary or is_test(change.path):
            continue
        if change.suffix in (".md", ".mdx", ".lock", ".svg", ".map"):
            continue
        added = dict(change.added)
        for number, text in change.added:
            if text.strip().startswith(("//", "#", "*", "/*", "<!--")) or len(text) > 2000:
                continue
            if match := PUBLIC_SECRET.search(text):
                findings.append(
                    Finding(
                        NAME,
                        CRITICAL,
                        change.path,
                        f"{match.group(0)} would reach every visitor's browser.",
                        line=number,
                        hint="Remove the public prefix and read it on the server.",
                        escalate=True,
                    )
                )
            if (
                change.suffix in JS
                and DEEP_MERGE.search(text)
                and not SAFE_KEYS.search(change.new_text or "")
            ):
                findings.append(
                    Finding(
                        NAME,
                        WARNING,
                        change.path,
                        "Objects are merged key by key: data with __proto__ changes every object.",
                        line=number,
                        hint="Skip __proto__, constructor and prototype.",
                        escalate=True,
                    )
                )
            for rule in RULES:
                if rule.suffixes and change.suffix not in rule.suffixes:
                    continue
                found = rule.pattern.search(text)
                if not found and rule.wraps and (rest := _broken_call(added, number)):
                    # What the rest says by itself is found on its own line.
                    found = not rule.pattern.search(rest) and rule.pattern.search(text + rest)
                if not found or (rule.skip and rule.skip.search(text)):
                    continue
                if "debug setting" in rule.message and SETTINGS_FOR_DEV.search(change.path):
                    continue
                findings.append(
                    Finding(
                        NAME,
                        rule.severity,
                        change.path,
                        rule.message,
                        line=number,
                        hint=rule.hint,
                        escalate=True,
                    )
                )
    return findings
