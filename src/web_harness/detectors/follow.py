"""What both followers (`follow_python`, `follow_script`) know about a value and its harm."""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field, replace
from typing import TypeVar

Made = TypeVar("Made")

DEEP = 3  # functions of the project, one inside the other
LONGEST = 4000  # characters of a text that the code builds


@dataclass(eq=False)
class Sent:
    """One thing that a visitor sends."""

    name: str
    whole: bool = True  # it may hold a "/"
    only: str = ""  # the harms that it can do; all of them when empty
    checked: bool = False
    text: bool = False  # the code made sure that it is a text
    given: bool = False  # an argument of a function that is looked at by itself


@dataclass(frozen=True)
class Value:
    """What is in a value: the visitor's part, and the text that the code puts around it, where
    `\\0name\\0` stands for everything that is not written in the code."""

    parts: tuple[Sent, ...] = ()
    first: tuple[Sent, ...] = ()  # at the start of the text
    text: str = ""
    clean: frozenset[str] = frozenset()  # the harms that it can not do any more
    keys: dict[str, Value] | None = None  # of an object that is written in the code


NOTHING = Value()
A_NUMBER = Value(text="0")
EMPTY = Value(text=" ")  # a text or a list that the code fills later: `html = ""`, `rows = []`


@dataclass(frozen=True)
class Hole:
    line: int
    harm: str
    name: str
    where: str = ""  # the function of another file that does it


@dataclass
class Reach:
    """What a function does with its arguments, and what it makes of them."""

    holes: list[tuple[str, str]] = field(default_factory=list)  # (argument, harm)
    returned: list[Value] = field(default_factory=list)

    def names(self) -> set[str]:
        """The arguments that count, or the keys of them: `user.name`."""
        back = {sent.name for value in self.returned for sent in value.parts if sent.given}
        return back | {name for name, _ in self.holes}


def reach_of(holes: Iterable[tuple[str, Sent]], returned: list[Value]) -> Reach:
    return Reach(sorted({(sent.name, harm) for harm, sent in holes if sent.given}), returned)


class Project:
    """The other files of the project, where the functions are that a file calls."""

    def __init__(
        self, paths: Iterable[str] = (), read: Callable[[str], str | None] = lambda _: None
    ) -> None:
        self.paths = frozenset(paths)
        self.read = read
        self.found: dict[tuple[str, str], str] = {}  # (module, folder): the file that it means
        self._files: dict[str, object] = {}

    def file(self, path: str, make: Callable[[str, str, Project], Made]) -> Made:
        """What a follower knows about one file, found out once."""
        if path not in self._files:
            self._files[path] = make(self.read(path) or "", path, self)
        return self._files[path]  # type: ignore[return-value]


def given_back(value: Value, values: dict[str, Value]) -> Value:
    """What a function gives back, with the values that its arguments have in this call."""

    def of(sents: tuple[Sent, ...], first: bool = False) -> tuple[Sent, ...]:
        found: list[Sent] = []
        for sent in sents:
            if not sent.given:
                found.append(sent)
            elif sent.name in values and not sent.checked:
                found += values[sent.name].first if first else values[sent.name].parts
        return tuple(dict.fromkeys(found))

    used = [values[sent.name] for sent in value.parts if sent.given and sent.name in values]
    keys = value.keys and {key: given_back(one, values) for key, one in value.keys.items()}
    return Value(
        of(value.parts), of(value.first, first=True), value.text, value.clean | clean(used), keys
    )


_SCHEME = re.compile(r"(?:(?:https?|wss?|ftp):)?//")


def unknown(name: str) -> Value:
    return Value(text=f"\0{name}\0")


def name_of(value: Value) -> str:
    """The name of a value that only has a name; "" for any other."""
    text = value.text
    if len(text) > 2 and not value.parts and text[0] == text[-1] == "\0" and text.count("\0") == 2:
        return text[1:-1]
    return ""


def sents(values: Iterable[Value], first: bool = False) -> tuple[Sent, ...]:
    return tuple(dict.fromkeys(s for v in values for s in (v.first if first else v.parts)))


def clean(values: Iterable[Value]) -> frozenset[str]:
    """What none of them can do."""
    sets = [v.clean for v in values if v.parts]
    return frozenset.intersection(*sets) if sets else frozenset()


def joined(values: list[Value]) -> Value:
    """A text made of others, one after the other."""
    first = values[0].first if values else ()
    if len(values) > 1 and _SCHEME.fullmatch(values[0].text):
        first = values[1].first  # after `https://` the host is what counts
    text = "".join(v.text for v in values)[:LONGEST]
    return Value(sents(values), first, text, clean(values))


def reaches(
    value: Value, harm: str, first: bool = False, settled: frozenset[Sent] = frozenset()
) -> Sent | None:
    """What of the visitor's can do this harm: anywhere in the value, or only at its start.
    `settled` is what equals a text of the code here: `if (sort === "name")`."""
    if harm in value.clean:
        return None
    for sent in value.first if first else value.parts:
        if (
            not sent.checked
            and sent not in settled
            and (not sent.only or harm in sent.only.split())
            and (harm != "path" or sent.whole)
            and (harm != "operator" or not sent.text)
        ):
            return sent
    return None


def without(value: Value, settled: frozenset[Sent]) -> Value:
    """The value where these are nothing but a text of the code."""
    if not settled.intersection(value.parts):
        return value
    parts = tuple(sent for sent in value.parts if sent not in settled)
    return replace(value, parts=parts, first=tuple(s for s in value.first if s not in settled))


def one_of(values: list[Value]) -> Value:
    """One of these, or all of them side by side."""
    text = " ".join(dict.fromkeys(v.text for v in values if v.text))[:LONGEST]
    keys = [v.keys for v in values if v.keys is not None or v.parts]
    return Value(
        sents(values),
        sents(values, first=True),
        text,
        clean(values),
        keys[0] if len(keys) == 1 else None,  # `ready ? { name } : undefined`
    )


# ---- queries

SQL_TEXT = re.compile(
    r"\b(?:select\b[\s\S]*\bfrom|insert\s+into|update\b[\s\S]*\bset|delete\s+from|where|order\s+by|"
    r"drop\s+table|alter\s+table|values\s*\(|limit(?=\s))\b",  # `?limit=10` is an address
    re.I,
)
STARTS_AS_SQL = re.compile(
    r"\s*(?:select\b[\s\S]*?\bfrom\s|insert\s+into\s[\s\S]*?\bvalues\b|update\s+\S+\s+set\s|"
    r"delete\s+from\s+\S+\s+where\s|with\s+\w+\s+as\s*\()",
    re.I,
)
SETTING = re.compile(r"\s*(?:set|pragma|show|alter|create|comment)\s", re.I)
LOGS = re.compile(r"log|print|warn|debug|info|error|exception|message|echo|append|write", re.I)
# A value in the text of a query, and not the name of a table: `= x`, `LIKE '%x%'`, `IN (x)`.
_QUOTED = re.compile(r"'(?:[^']|'')*'")
_PLACE = r"\0([^\0]*)\0"
_IN_QUOTES = re.compile(_PLACE)
# MySQL also takes `name = "x"`. In other databases `= "users"."id"` is the name of a column.
_IN_DOUBLE_QUOTES = re.compile(
    rf"(?:[=<>]|\bi?like\b)\s*\"[^\"\0]*{_PLACE}[^\"\0]*\"(?!\s*\.)", re.I
)
_VALUE = re.compile(
    rf"(?:[=<>]\s*|\b(?:i?like|between)\s+|\bbetween\s+\S+\s+and\s+|\bin\s*\(\s*|"
    rf"\bvalues\s*\((?:[^()]*,)?\s*){_PLACE}",
    re.I,
)
# Marks for the values (`%s, %s`) and names from the code itself. In quotes stands a value.
_NO_VALUE = re.compile(
    r"place_?holder|param|mark|bind|quer|where|clause|condition|filter|column|field|table|schema|"
    r"sql|limit|offset|now|interval|days|hours|size|statement",
    re.I,
)
FROM_THE_CODE = re.compile(
    r"[sS]afe|[eE]scap|[qQ]uot|[cC]lean|[sS]aniti[sz]|[lL]iteral|Lit$|_meta\.|\._\w+$|^__\w+__$|"
    r"[qQ][lL](?:String|Str|Text|Value)$|\.raw$|"  # `sqlString(name)`, `knex.raw("?", [name])`
    r"(?:^|\.)_?[A-Z][A-Z0-9_]*(?:\.\w+)?$|(?:^|\.)[A-Z]\w*\.[A-Z]\w*$|"  # `Status.Active`
    r"~$"  # see `cleaned`
)


# Names of what is no text of a person: `escapeHtml(name)`, `render_to_string(…)`, `ICONS.star`.
_CLEAN_MARKUP = re.compile(
    r"escap|sanit|purif|encod|stringify|dumps|json|render|svg|icon|css|style|script|theme|"
    r"highlight|shiki|hljs|katex|mermaid|to_?html|codeToHtml|transl|gettext|ngettext|i18n|intl|"
    r"template|format_html|flatatt|widget|(?:inner|outer)HTML\b|(?:^|\.)\$?_*t[cn]?$|(?:^|\.)_$|"
    r"(?:^|\.)(?:get_\w+_display|get_absolute_url|build_absolute_uri|reverse|naturaltime|naturalday|intcomma)$|"
    r"(?:count|size|width|height|length|index|number|colou?r|spaces?|date|time|year)$|"
    r"(?:^|[._])(?:id|pk)$|(?-i:[a-z]I[dD])$",
    re.I,
)


def raw_markup(text: str) -> str | None:
    """The name of a value that goes into a page as it is; None when the code wrote all of it, or
    made it safe."""
    for name in _IN_QUOTES.findall(text):
        name = name.rstrip("~")
        if not FROM_THE_CODE.search(name) and not _CLEAN_MARKUP.search(name):
            return name.rpartition(".")[2]
    return None


def cleaned(value: Value, harms: Iterable[str]) -> Value:
    """The value after something that takes these harms away from it. In a text it is called
    `escaped` when a page can show it, and `name~` when only its quotes are gone."""
    harms, text = set(harms), value.text
    if "html" in harms or "sql" in harms:
        text = _IN_QUOTES.sub("\0escaped\0" if "html" in harms else "\0\\1~\0", text)
    return replace(value, clean=value.clean | harms, text=text)


def replaced(value: Value, pattern: str) -> Value:
    """The value after every match of this pattern was replaced in it."""
    if re.search(r"\[\^|\\[WD]", pattern):
        return A_NUMBER  # only what is allowed stays: `[^a-z0-9]`
    harms = set()
    if re.search(r"['\"`]", pattern):
        harms |= {"sql", "shell", "code"}
    if "<" in pattern or "&" in pattern:
        harms.add("html")
    if ".." in pattern or r"\." in pattern or "[.]" in pattern or "/" in pattern:
        harms.add("path")
    return cleaned(value, harms)


def is_text_of_query(name: str) -> bool:
    """Whether a name says that the code itself wrote this part of a query."""
    return bool(FROM_THE_CODE.search(name) or _NO_VALUE.search(name.rpartition(".")[2]))


def is_from_the_code(name: str) -> bool:
    """Whether a name says that the code wrote the value, or cleaned it: `sanitize(note.body)`."""
    return is_text_of_query(name) or bool(_CLEAN_MARKUP.search(name))


def written_value(text: str, checked: Collection[str] = ()) -> str | None:
    """The name of a value that stands in the text of a query, where a mark for a parameter should
    be; None when there is no such value. The name can be empty. What the code checked first is
    left out."""
    if SETTING.match(text):
        return None
    for quoted in _QUOTED.findall(text):
        for name in _IN_QUOTES.findall(quoted):
            if name not in checked and not FROM_THE_CODE.search(name):
                return name.rpartition(".")[2]
    text = _QUOTED.sub("''", text)
    for name in [*_VALUE.findall(text), *_IN_DOUBLE_QUOTES.findall(text)]:
        if name not in checked and not is_text_of_query(name):
            return name.rpartition(".")[2]
    return None
