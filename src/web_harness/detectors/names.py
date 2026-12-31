"""What the name of a function promises.

`checkAnyPermission`, `login_required`, `is_safe_url`, `getSafeFilePath` and `sanitizeSvg` say
what they are for. Every project writes its own, so a list of known names finds few of them; the
words in the name find most.
"""

from __future__ import annotations

import re
from functools import lru_cache

WHO = "a check of who is calling"
VALUE = "a check of a value"
CLEANING = "the cleaning of a value"

NAME = re.compile(r"[A-Za-z_$][\w$]*(?:\??\.[A-Za-z_$][\w$]*)*")
_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")


def word_set(text: str) -> frozenset[str]:
    return frozenset(text.split())


_PEOPLE = word_set(
    "auth authn authz authenticated authorized authorization authentication login logged signed "
    "permission permissions perm perms role roles admin admins superuser staff owner ownership "
    "owns access acl rbac privilege privileges member membership user session scope scopes ability"
)
_CHECKS = word_set(
    "check checks ensure assert require requires required verify validate enforce can has is must "
    "restrict only guard protect protected authorize"
)
# `auth.builderOrAdmin`
HOLDERS = word_set("auth acl rbac guard guards")
# These say it alone.
_WHO_ALONE = word_set("authorize authenticate unauthenticated")
_CLEANS = word_set(
    "sanitize sanitise sanitized sanitised sanitizer sanitiser purify escape escaped bleach redact "
    "redacted"
)
# `htmlEncode`, `stripScripts`, `stripProtectedFields`
_TAKES_OUT = word_set("encode entities strip clean remove omit hide exclude neutralize")
_DANGEROUS = word_set(
    "html svg tag tags script scripts xml attr attribute attributes markup xss protected sensitive "
    "private secret secrets password passwords credentials"
)
_VALUE_ALONE = word_set(
    "allowlist whitelist whitelisted blacklist blacklisted blocklist blocklisted denylist "
    "allowlisted denylisted ssrf sandboxed"
)
_VALUE_CHECKS = word_set("validate validated verify assert check")
_VALUE_STATES = word_set(
    "allowed denied blocked forbidden trusted untrusted permitted banned disallowed checked"
)
# `isPrivateIp`, but not `privateKey`; `toSafeUrl`, but not `safeJson`.
_NEAR = word_set("private internal loopback local reserved public")
_ASKS = word_set("is are if resolves reject block deny not")
_PLACES = word_set("ip ips host hosts hostname url urls uri address domain network")
_SAFE_THINGS = word_set(
    "url urls uri path paths filename file link href redirect target host origin html filter svg "
    "next name join fetch request eval"
)
# What an attacker chooses. "validate" alone is often a form that tells the user about a typo.
_THINGS = word_set(
    "url urls uri uris path paths file files filename dir directory folder origin origins host "
    "hosts hostname domain domains ip ips address redirect redirects callback target link links "
    "html svg markup query sql filter params param input inputs payload body token tokens "
    "signature csrf xsrf nonce state code command cmd args argument arguments expression schema "
    "template header headers cookie cookies mime upload uploads extension extensions key keys "
    "id ids field fields column columns table name names email password credentials secret "
    "request webhook options config json xml size length amount price quantity"
)
_PROTECTIVE = word_set(
    "safe secure sandboxed ssrf restricted protected checked validated sanitized escaped trusted "
    "with blacklist whitelist allowlist blocklist denylist"
)
# `allowedHosts.includes(host)`
_LOOKUPS = word_set("has includes some test match contains")
# `mark_safe` and `unsafeHTML` do the opposite, `escapeRegExp` and `safeParse` are something else.
_NOT = re.compile(
    r"mark_?safe|(?<!is)(?<!is_)unsafe|safe_?(?:parse|area|load|dump|string|zone|json)|escape_?(?:reg|key|code)|"
    r"^get_?(?!safe|valid|sanit|escaped|server_?session)|"
    r"keyboard|^is_?escape|on_?escape|check_?(?:box|out|sum|point|list|mark)|is_?valid_?element|"
    r"^is_?(?:user|session|admin|staff)_?(?:loading|open|menu|page|view|panel|visible)",
    re.IGNORECASE,
)


@lru_cache(maxsize=20_000)
def words(name: str) -> tuple[str, ...]:
    """The words in a name: checkAnyPermission is check, any, permission."""
    return tuple(word.lower() for word in _WORD.findall(name))


def without_protection(name: str) -> str:
    """The name of the same thing without its protection: `ssrfSafeFetch` is `fetch`."""
    kept = [word for word in words(name) if word not in _PROTECTIVE]
    return "".join(kept)


@lru_cache(maxsize=20_000)
def protects(name: str) -> str:
    """What a function with this name checks or cleans; "" for any other function. A name with
    dots is judged by its last part, and by the one before it: `auth.builderOrAdmin`."""
    parts = re.split(r"\??\.", name)
    last = set(words(parts[-1]))
    if not last or _NOT.search(parts[-1]):
        return ""
    if last & _CLEANS or (last & _TAKES_OUT and last & _DANGEROUS):
        return CLEANING
    if last & _WHO_ALONE:
        return WHO
    holder = parts[-2] if len(parts) > 1 else ""
    if (last & _PEOPLE or holder in HOLDERS) and last & _CHECKS:
        return WHO
    if last & _PEOPLE and holder in HOLDERS:
        return WHO
    before = set(words(holder))
    if parts[-1] in _LOOKUPS and before & (_VALUE_STATES | _VALUE_ALONE):
        return VALUE
    if last & _VALUE_ALONE:
        return VALUE
    if last & _THINGS and last & (_VALUE_CHECKS | _VALUE_STATES):
        return VALUE
    if "safe" in last and last & _SAFE_THINGS:
        return VALUE
    if last & {"unsafe", "dangerous"} and "is" in last:
        return VALUE
    if last & {"enabled", "allowed"} and last & {"ensure", "assert", "require"}:
        return VALUE
    if last & _NEAR and last & _PLACES and last & _ASKS:
        return VALUE
    return ""
