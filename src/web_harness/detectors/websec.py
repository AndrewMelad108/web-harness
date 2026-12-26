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


@dataclass(frozen=True)
class Rule:
    suffixes: tuple[str, ...]  # () = any file
    pattern: re.Pattern[str]
    severity: Severity
    message: str
    hint: str
    skip: re.Pattern[str] | None = None


SANITIZED = re.compile(r"sanitize|DOMPurify|escape|JSON\.stringify", re.I)
LOGIN_KEY = r"[^,]*(?:token|jwt|secret|password|session)"
SQL = r"(?:SELECT|INSERT\s+INTO|UPDATE|DELETE\s+FROM|DROP|ALTER)\s"
RULES = (
    Rule(
        JS,
        re.compile(r"dangerouslySetInnerHTML|\bv-html=|\{@html\b|\.innerHTML\s*\+?=|insertAdjacentHTML\(|"
                   r"document\.write\(|\bset:html="),
        WARNING,
        "Raw HTML goes into the page.",
        "Use text. If it must be HTML, clean it first with the project's sanitizer.",
        SANITIZED,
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
    Rule(
        JS,
        re.compile(r"\beval\s*\(|\bnew Function\s*\(|\bset(?:Timeout|Interval)\s*\(\s*['\"`]"),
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
)  # fmt: skip
# A public prefix puts the value in the JavaScript that every visitor downloads.
PUBLIC_SECRET = re.compile(
    r"\b(?:NEXT_PUBLIC|VITE|NUXT_PUBLIC|PUBLIC|REACT_APP|GATSBY|EXPO_PUBLIC)_\w*"
    r"(?:SECRET|PRIVATE|PASSWORD|SERVICE_ROLE|ADMIN_KEY|DATABASE_URL)\w*"
)
SETTINGS_FOR_DEV = re.compile(
    r"(?:^|/)(?:local|dev|development|test|testing)\w*\.py$|/settings/(?:dev|test|local)"
)


def detect(ctx: DiffContext) -> list[Finding]:
    findings: list[Finding] = []
    for change in ctx.changes:
        if change.status == "D" or change.binary or is_test(change.path):
            continue
        if change.suffix in (".md", ".mdx", ".lock", ".svg", ".map"):
            continue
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
            for rule in RULES:
                if rule.suffixes and change.suffix not in rule.suffixes:
                    continue
                if not rule.pattern.search(text) or (rule.skip and rule.skip.search(text)):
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
