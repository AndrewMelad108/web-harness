"""Remove secrets from text before it is logged, stored or sent to a model.

This is a safety net, not the main defence: agents are already denied read access to
secret files. Patterns are deliberately broad; a false positive only hides a value.
"""

from __future__ import annotations

import re
from typing import Any

_STRIPE = re.compile(r"\b(?:[rs]k_(?:live|test)|whsec)_[A-Za-z0-9]{16,}")
_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
            re.DOTALL,
        ),
        "[REDACTED:private-key]",
    ),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,255}\b"), "[REDACTED:github-token]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,255}\b"), "[REDACTED:github-token]"),
    (re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}"), "[REDACTED:anthropic-key]"),
    (re.compile(r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_\-]{20,}"), "[REDACTED:api-key]"),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "[REDACTED:aws-key]"),
    (_STRIPE, "[REDACTED:stripe-key]"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{35}"), "[REDACTED:google-key]"),
    (re.compile(r"\bxox[abposr]-[A-Za-z0-9\-]{10,}"), "[REDACTED:slack-token]"),
    (re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}"), "[REDACTED:gitlab-token]"),
    (re.compile(r"\bnpm_[A-Za-z0-9]{36}\b"), "[REDACTED:npm-token]"),
    (
        re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"),
        "[REDACTED:jwt]",
    ),
    (re.compile(r"(?i)\b(bearer|basic)(\s+)[A-Za-z0-9._~+/\-]{8,}=*"), r"\1\2[REDACTED]"),
    (re.compile(r"(?i)(://[^/\s:@]+:)[^/\s@]+@"), r"\1[REDACTED]@"),
]

# key = value, key: value, "key": "value", <key>value</key> for sensitive-looking keys.
_SENSITIVE_KEY = (
    r"(?:[A-Za-z0-9_.\-]*(?:password|passwd|passphrase|secret|token|api[_\-]?key|"
    r"private[_\-]?key|access[_\-]?key|client[_\-]?secret|credentials?)[A-Za-z0-9_.\-]*)"
)
_ASSIGNMENT = re.compile(
    # It starts where a word starts: without that, a long line without spaces (a minified
    # file) is tried again from each of its letters.
    r"(?i)(?P<key>[\"']?(?<![A-Za-z0-9_.\-])" + _SENSITIVE_KEY + r"[\"']?\s*[:=]\s*)"
    r"(?P<value>\"[^\"\n]*\"|'[^'\n]*'|[^\s,;}\]]+)"
)
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_SENSITIVE_NAME = re.compile(_SENSITIVE_KEY, re.IGNORECASE)


_CODE_CHARS = frozenset("()[]{}$\"'<>")
_CONSTANT = re.compile(r"^[A-Z][A-Z0-9_]*$")  # API_KEY: a reference, not a value
_DOTTED = re.compile(r"^[A-Za-z_]\w*(?:\.\w+)+$")  # BuildConfig.API_KEY, it.token
_FILE_NAME = re.compile(r"^[\w\-]+(?:\.[A-Za-z]{2,10})+$")  # local.properties
_WORDS = re.compile(r"^[A-Za-z]+(?:[.:][A-Za-z]+)+$")  # auth.AccessToken: a name, not a value
_ANY_PASSWORD = re.compile(r"(?i)^(?:pass|password|passwd|pwd|secret|\*+|x+)@?$")  # user:pass@host
# postgres://me:[YOUR-PASSWORD]@host: a place to fill in. A real password has "[" escaped there.
_TO_FILL_IN = re.compile(r"^(?:\[[A-Za-z][A-Za-z_\-]*\]|<[A-Za-z][A-Za-z_\-]*>|redacted)@?$", re.I)
_SAME_AS_USER = re.compile(r"^://([^:/\s]+):\1@$")  # postgres:postgres@localhost
# "token-123" in a test. Only for tokens: a computer makes them, but a person may well choose
# "password-123".
_NUMBERED_TOKEN = re.compile(
    r"(?i)^(?:(?:test|fake|mock|my|old|new|valid|invalid|expired|access|refresh|auth|session|"
    r"captcha|csrf|api|user)[_\-])*(?:token|key)[_\-]\d{1,3}$"
)
_PLACEHOLDER = re.compile(
    r"(?i)changeme|change_me|your[_\-]|example|placeholder|dummy|sample|xxxx|redacted|<[^>]*>"
)
# encryptedPrivateKey, npm:2.25.8: the name of a value, and the version of a package.
_NAME = re.compile(r"^[A-Za-z][a-z]+(?:[A-Z][a-z]+)+$")
_VERSION = re.compile(r"^(?:[a-z]+:)?[~^<>=v]*\d+\.\d+[\w.+\-]*$")
_ALPHABET = re.compile(r"(?i)abcdefgh.*(?:tuvw|wxyz)")  # the letters to make a token from
# Nobody gets a key with the alphabet or with one letter many times in it.
_INVENTED = re.compile(
    r"(?i)0123456|1234567|abcdefg|zyxwvu|(.)\1{5}|fake|test|example|dummy|sample|mock|placeholder"
)


def _value_text(value: str) -> tuple[str, bool]:
    if len(value) >= 2 and value[0] in {'"', "'"} and value[-1] == value[0]:
        return value[1:-1], True
    return value, False


def _maskable(value: str) -> bool:
    """Is the value of a sensitive-looking key a literal worth hiding? Code is not."""
    text, quoted = _value_text(value)
    if not text or text.startswith("[REDACTED") or any(c.isspace() for c in text):
        return False
    if quoted:
        return len(text) >= 3
    if any(c in _CODE_CHARS for c in text) or text.isalpha():
        return False
    return not (_CONSTANT.match(text) or _DOTTED.match(text))


def _strong(value: str) -> bool:
    """A literal that really looks like a credential, for the blocking secrets check."""
    text, _ = _value_text(value)
    if not _maskable(value) or len(text) < 8 or "*" in text or "/" in text[:1]:
        return False
    if _FILE_NAME.match(text) or _WORDS.match(text) or _PLACEHOLDER.search(text):
        return False
    if _NAME.match(text) or _VERSION.match(text) or _ALPHABET.search(text) or not text.isascii():
        return False
    if _NUMBERED_TOKEN.match(text):
        return False
    has_digit = any(c.isdigit() for c in text)
    has_letter = any(c.isalpha() for c in text)
    mixed_case = any(c.islower() for c in text) and any(c.isupper() for c in text)
    return (has_digit and has_letter) or (mixed_case and len(text) >= 16)


def _mask_assignment(match: re.Match[str]) -> str:
    value = match.group("value")
    if not _maskable(value):
        return match.group(0)
    quote = value[0] if value[:1] in {'"', "'"} and value[-1:] == value[:1] else ""
    return f"{match.group('key')}{quote}[REDACTED]{quote}"


_AUTH_HEADER = _SECRET_PATTERNS[-2][0]
_URL_PASSWORD = _SECRET_PATTERNS[-1][0]
_KNOWN_FORMATS = len(_SECRET_PATTERNS) - 3  # not a JWT, a header or a URL: a test invents those


# A line without one of these cannot match. Looking for a text is much quicker than a pattern.
_HINTS = (
    *("key", "token", "secret", "passw", "passphrase", "credential", "bearer", "basic", "://"),
    *("sk-", "sk_", "rk_", "whsec_", "ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_"),
    *("akia", "asia", "aiza", "xox", "glpat-", "npm_", "eyj"),
)


def _may_hold_one(line: str) -> bool:
    small = line.lower()
    return any(hint in small for hint in _HINTS)


def has_real_token(line: str) -> bool:
    """Whether a line holds a key in the format of a known service that is not an invented one.
    A test is full of invented passwords, and a real key in it is still a leak."""
    if not _may_hold_one(line):
        return False
    return any(
        not _INVENTED.search(match[0]) and ("BEGIN" not in match[0] or len(match[0]) > 200)
        for pattern, _ in _SECRET_PATTERNS[:_KNOWN_FORMATS]
        for match in pattern.finditer(line)
    )


def looks_like_secret(line: str, *, quoted: bool = False) -> bool:
    """High-confidence check for one line of code or config: known token formats, or a
    literal that looks like a credential assigned to a key named like one. In code a literal is
    ``quoted``: what stands there without quotes is an expression."""
    if not _may_hold_one(line):
        return False
    for pattern, _ in _SECRET_PATTERNS:
        for match in pattern.finditer(line):
            found = match.group(0)
            if pattern is _AUTH_HEADER and not any(c.isdigit() for c in found):
                continue  # "Basic implementation" is prose; real tokens contain digits
            if pattern is _STRIPE and _PLACEHOLDER.search(found):
                continue  # sk_test_xxxxxxxxxxxxxxxx in .env.example
            if pattern is _AUTH_HEADER and found.endswith("..."):
                continue  # Bearer eyJ0eXAi...: a shortened example
            if pattern is _URL_PASSWORD:
                password = found.split(":")[-1]
                if password.startswith(("$", "{", "%")) or _ANY_PASSWORD.match(password):
                    continue  # https://${user}:${token}@host reads the values from elsewhere
                if _TO_FILL_IN.match(password) or _SAME_AS_USER.match(found):
                    continue
            return True
    return any(
        _strong(match["value"])
        for match in _ASSIGNMENT.finditer(line)
        if not quoted or match["value"][0] in "\"'"
    )


def redact(text: str, *, emails: bool = False) -> str:
    """Return `text` with secrets replaced. With `emails=True`, emails are masked too."""
    if not text:
        return text
    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    text = _ASSIGNMENT.sub(_mask_assignment, text)
    if emails:
        text = _EMAIL.sub("[REDACTED:email]", text)
    return text


def redact_obj(value: Any, *, emails: bool = False) -> Any:
    """Redact every string inside dicts and lists. Values of sensitive keys are hidden."""
    if isinstance(value, str):
        return redact(value, emails=emails)
    if isinstance(value, dict):
        out: dict[Any, Any] = {}
        for key, item in value.items():
            count = key == "tokens" and isinstance(item, int)  # how many, not a secret
            if isinstance(key, str) and _SENSITIVE_NAME.fullmatch(key) and item and not count:
                out[key] = "[REDACTED]"
            else:
                out[key] = redact_obj(item, emails=emails)
        return out
    if isinstance(value, list | tuple):
        return [redact_obj(item, emails=emails) for item in value]
    return value
