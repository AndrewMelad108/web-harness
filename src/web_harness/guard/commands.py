"""Split shell commands into simple parts the policy can judge.

It reads a command as a shell does: quotes, escapes, variables, redirections, here
documents and nested commands. Nothing is run. What cannot be known before the command
runs is marked (`Word.open`, `ParsedCommand.unclear`), so the policy asks instead of
guessing that it is harmless.
"""

from __future__ import annotations

import itertools
import math
import os
import re
import shlex
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

_ASSIGNMENT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\+?=")
SHELLS = {"sh", "bash", "zsh", "fish", "dash", "ksh", "ash", "pwsh", "powershell", "cmd"}
POWERSHELLS = {"pwsh", "powershell"}
_KEYWORDS = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "esac", "{", "}"}
_KEYWORDS |= {"!", "coproc"}
# Programs that run another program -> their options: the short ones that take a value, the
# other short ones, the long ones that take a value, the other long ones. After an option that
# is not here, the guard cannot tell whether the next word is its value or the program.
# The ones that write a file are left out, so that it asks: time -o, parallel --results.
_WRAPPERS = {
    "sudo": ("ugpCrtThUDR", "", "user group prompt host close-from chdir", ""),
    "doas": ("uC", "", "", ""),
    "env": ("uCaP", "iv0S", "unset chdir argv0", "ignore-environment null debug split-string"),
    "nohup": ("", "", "", ""),
    "time": ("f", "pvaql", "format", "portability verbose append quiet"),
    "nice": ("n", "0123456789", "adjustment", ""),
    "command": ("", "pvV", "", ""),
    "builtin": ("", "", "", ""),
    "exec": ("a", "cl", "", ""),
    "xargs": (
        "InPLsdEaJRS", "0rtpxoiel", "max-args max-procs delimiter arg-file max-chars",
        "null no-run-if-empty verbose interactive exit open-tty replace eof max-lines",
    ),
    "timeout": ("sk", "vfp", "signal kill-after", "foreground preserve-status verbose"),
    "gtimeout": ("sk", "vfp", "signal kill-after", "foreground preserve-status verbose"),
    "stdbuf": ("ioe", "", "input output error", ""),
    "ionice": ("cn", "t", "class classdata", "ignore"),
    "setsid": ("", "cfw", "", "ctty fork wait"),
    "flock": (
        "wE", "sxeunoFc", "timeout wait conflict-exit-code",
        "shared exclusive unlock nonblock nb close no-fork verbose command",
    ),
    "watch": (
        "nq", "bcCdegprtwx", "interval equexit",
        "beep color no-color differences errexit chgexit precise no-title no-wrap exec",
    ),
    "caffeinate": ("tw", "dimsu", "", ""),
    "busybox": ("", "", "", ""),
    "unbuffer": ("", "p", "", ""),
    "taskset": ("", "acp", "", "all-tasks cpu-list pid"),
    "chrt": ("TPD", "abfiordmpvR", "", "batch fifo idle other rr all-tasks max pid verbose"),
    "parallel": (
        "jNnaCdILSsPEJD", "kmXqrtuvpx0",
        "jobs colsep delimiter arg-file max-args max-procs delay timeout retries halt",
        "keep-order will-cite bar progress eta tag line-buffer dry-run null verbose group "
        "ungroup no-notice no-run-if-empty xargs quote",
    ),
}  # fmt: skip
_OWN_WORDS = {"timeout": 1, "gtimeout": 1, "flock": 1, "taskset": 1, "chrt": 1}
# Builtins that give variables a value nobody knows yet -> their options that take a value.
_READS = {"read": "dinNptu", "mapfile": "dnOsuCc", "readarray": "dnOsuCc", "getopts": ""}
# Code whose parts can run more than once, or later than where they stand.
_AGAIN = re.compile(r"\b(?:for|while|until|select|function|eval|trap)\b|\(\s*\)")
_SET_VARIABLES = {"export", "declare", "typeset", "local", "readonly"}
# Variables that hold no secret; any other one stays unknown.
_KNOWN = ("HOME", "USER", "LOGNAME", "TMPDIR", "XDG_CONFIG_HOME", "CLAUDE_PROJECT_DIR")
NOWHERE = re.compile(r"^(?:/dev/(?:null|stdout|stderr|tty|fd/\d+)|\d+|-)$")
_QUOTED = re.compile(r"(['\"`])([^'\"`\n]{2,300})\1")
_INTERPRETER = re.compile(
    r"^(?:python|pypy|py|node|nodejs|deno|bun|tsx|ts-node|ruby|irb|perl|php|lua|osascript)[\d.]*$"
)
UNKNOWN = "$()"  # stands for what a nested command prints
MAX_DEPTH = 8
MAX_NAMES = 1000
MAX_VALUES = 200  # that a variable, a word or a command can have


class Word(str):
    """One word of a command, without its quotes."""

    glob = False  # the shell may turn it into several names: *, ?, [a], {a,b}
    open = False  # part of it is only known when the command runs
    # Only while a command is read. A blank that splits the word is a NUL character.
    quoted = False  # it is a word even when it is empty
    plain = False  # written as it is: only then `case` is a keyword
    choices: tuple[Word, ...] = ()  # every value it can have, when there are several
    source = ""  # the variable they come from


def _word(text: str, glob: bool = False, open_: bool = False) -> Word:
    word = Word(text)
    word.glob, word.open = glob, open_
    return word


def part(word: str, text: str) -> Word:
    """A piece of a word, as unsure as the word it comes from."""
    return _word(text, getattr(word, "glob", False), getattr(word, "open", False))


def _values(word: Word) -> tuple[Word, ...]:
    return word.choices or (word,)


def _one_of(values: Iterable[Word], source: str = "") -> Word:
    """A word that can be any of these."""
    found = tuple(values)
    word = part(found[0], found[0])
    if len(found) > 1:
        word.choices, word.source = found, source
    return word


def _each(word: Word, change: Callable[[Word], Word]) -> Word:
    return _one_of([change(value) for value in _values(word)], word.source)


def _joined(word: Word) -> Word:
    """The word where a shell does not split it: X=$Y, > $Y."""
    return _each(word, lambda value: part(value, value.replace("\0", " ")))


def _rows(words: list[Word]) -> tuple[list[list[Word]], str] | None:
    """The words with each value they can have together, and the one variable behind them
    all, if it is one. None when there are too many."""
    many = [word for word in words if word.choices]
    if not many:
        return [words], ""
    source, count = many[0].source, len(many[0].choices)
    if source and all(w.source == source and len(w.choices) == count for w in many):
        return [[w.choices[i] if w.choices else w for w in words] for i in range(count)], source
    if math.prod(len(word.choices) for word in many) > MAX_VALUES:
        return None
    return [list(row) for row in itertools.product(*map(_values, words))], ""


def _glued(parts: list[Word]) -> Word:
    """One word from its pieces."""
    if (found := _rows(parts)) is None:
        return _word(UNKNOWN, open_=True)
    rows, source = found
    return _one_of(
        [_word("".join(r), any(p.glob for p in r), any(p.open for p in r)) for r in rows], source
    )


def _is_start(words: list[Word]) -> bool:
    """Whether a command can start after these words."""
    return all(word.plain and word in _KEYWORDS for word in words)


def _opens_case(words: list[Word]) -> bool:
    """Whether the words are `case x`, where a command can start."""
    return len(words) > 1 and words[-2] == "case" and words[-2].plain and _is_start(words[:-2])


def _fields(word: Word) -> list[Word]:
    """The words that a shell makes of one, after its variables are filled in."""
    if "\0" in word:
        return [part(word, text) for text in word.split("\0") if text]
    return [word] if word or word.quoted else []


def _code(words: list[Word]) -> str:
    """The words as a shell would have to be given them."""
    unknown = re.compile(r"(\$\(\)|\$\w+|\$[@*#?$!-])")
    return " ".join(
        "".join(
            text if index % 2 else shlex.quote(text)
            for index, text in enumerate(unknown.split(word) if word.open else [word])
            if text or not word
        )
        for word in words
    )


@dataclass
class Segment:
    text: str
    words: list[str]
    program: str = ""
    args: list[str] = field(default_factory=list)
    wrappers: list[str] = field(default_factory=list)
    variables: list[str] = field(default_factory=list)  # set for this command: GIT_PAGER=cat
    piped: bool = False  # it reads what the command before it prints
    behind: bool = False  # another program starts it: `uv run x`


@dataclass
class ParsedCommand:
    segments: list[Segment]
    redirect_targets: list[str]
    all_words: list[str]
    tricky: bool  # eval, command substitution, nested shells...
    unclear: str = ""  # why the guard cannot tell what it runs
    # (the interpreter, the code it is given): python -c, node -e, a here document
    inline: list[tuple[str, str]] = field(default_factory=list)
    # (the file, the text that a here document puts in it)
    documents: list[tuple[str, str]] = field(default_factory=list)


def is_interpreter(program: str) -> bool:
    return program in SHELLS or _INTERPRETER.match(program) is not None


def quoted(code: str) -> list[str]:
    """The strings in a piece of code: open('.env') holds .env."""
    return [match[2] for match in _QUOTED.finditer(code)]


def is_long(option: str, *names: str) -> bool:
    """Whether a long option is one of these, or the start of one: --del is --delete."""
    return len(option) > 2 and any(name.startswith(option) for name in names)


def options(
    args: list[str], values: str = "", long_values: Iterable[str] = (), leading: bool = False
) -> tuple[list[tuple[str, str]], list[str]]:
    """(option, value) pairs and the other words, for a program whose short options in
    `values` take a value: -XPOST, -X POST and -sXPOST are all ("-X", "POST"). A long
    option always comes with the word after it, which is only its value if it takes one.
    With `leading`, the options end at the first other word."""
    found: list[tuple[str, str]] = []
    others: list[str] = []
    rest = list(args)
    while rest:
        arg = rest.pop(0)
        after = rest[0] if rest else ""
        if arg == "--":
            return found, others + rest
        if arg.startswith("--"):
            name, equals, value = arg.partition("=")
            found.append((name, part(arg, value) if equals else after))
            if not equals and name in long_values and rest:
                rest.pop(0)
        elif arg.startswith("-") and len(arg) > 1:
            for index, letter in enumerate(arg[1:], 2):
                if letter not in values:
                    found.append((f"-{letter}", ""))
                    continue
                found.append((f"-{letter}", part(arg, arg[index:]) if arg[index:] else after))
                if not arg[index:] and rest:
                    rest.pop(0)
                break
        elif leading:
            return found, [arg, *rest]
        else:
            others.append(arg)
    return found, others


def braces(text: str) -> list[str]:
    """What a shell makes of a{b,c}: ab and ac. At most MAX_NAMES of them."""
    done: list[str] = []
    waiting = [text]
    while waiting and len(done) + len(waiting) < MAX_NAMES:
        name = waiting.pop()
        parts = _first_brace(name)
        if parts is None:
            done.append(name)
        else:
            waiting += reversed(parts)
    return done + waiting


def _first_brace(text: str) -> list[str] | None:
    """The names from the first {b,c} or {a..c} in the text, or None without one."""
    for start in (match.start() for match in re.finditer("{", text)):
        depth, cuts = 0, [start]
        for index in range(start, len(text)):
            char = text[index]
            depth += {"{": 1, "}": -1}.get(char, 0)
            if char == "," and depth == 1:
                cuts.append(index)
            if depth == 0:
                cuts.append(index)
                break
        if depth:
            continue
        inside = [text[a + 1 : b] for a, b in zip(cuts, cuts[1:], strict=False)]
        if len(inside) == 1:
            ends = re.fullmatch(r"(\w)\.\.(\w)", inside[0])
            if ends is None:
                continue
            low, high = sorted(map(ord, ends.groups()))
            inside = [chr(code) for code in range(low, high + 1)]
        return [text[:start] + part + text[cuts[-1] + 1 :] for part in inside]
    return None


def program_name(word: str) -> str:
    name = word.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name[:-4] if name.endswith(".exe") else name


def _env_script(args: list[Word]) -> tuple[Word, list[Word]] | None:
    """The text of env's own -S option and the words after it."""
    rest = list(args)
    while rest and rest[0].startswith("-") and rest[0] != "--":
        option = rest.pop(0)
        if option.startswith("--s"):  # --split-string
            text = part(option, option.partition("=")[2])
            return (text, rest) if "=" in option else (rest[0], rest[1:]) if rest else None
        if option.startswith("--"):
            rest = rest[option[2:] in _WRAPPERS["env"][2].split() :]
            continue
        for index, letter in enumerate(option[1:], 2):
            if letter == "S":
                if option[index:]:
                    return part(option, option[index:]), rest
                return (rest[0], rest[1:]) if rest else None
            if letter in _WRAPPERS["env"][0]:
                rest = rest[index == len(option) :]
                break
    return None


def _replaced_by_xargs(own: list[Word]) -> str:
    """The text that xargs replaces in its command: -I %, -i, -J %, --replace=%."""
    for index, option in enumerate(own):
        if match := re.fullmatch(r"-[0rtpxo]*([iIJ])(.*)", option):
            return match[2] or ("{}" if match[1] == "i" else "".join(own[index + 1 : index + 2]))
        if option.startswith("--rep"):
            return option.partition("=")[2] or "{}"
    return ""


def _own_options(name: str, args: list[Word]) -> tuple[int, bool]:
    """How many words are a wrapper's own options, and whether it is known to have them."""
    values, flags, long_values, long_flags = _WRAPPERS[name]
    at, known = 0, True
    while at < len(args) and args[at].startswith("-"):
        option = args[at]
        at += 1
        if option == "--":
            break
        if option.startswith("--"):
            long, equals, _ = option[2:].partition("=")
            takes = long in long_values.split()
            at += takes and not equals
            known = known and (takes or long in [*long_flags.split(), "help", "version"])
            continue
        for index, letter in enumerate(option[1:], 2):
            if letter in values:
                at += index == len(option)
                break
            if name == "xargs" and letter in "iel":  # the rest is its value: -i%
                break
            known = known and letter in flags
    return min(at, len(args)), known


@dataclass
class _Shell:
    """What a shell knows while it reads a command."""

    variables: dict[str, tuple[Word, ...]]  # every value each one can have at this point
    exported: set[str]
    ever: dict[str, tuple[Word, ...]] = field(default_factory=dict)  # ... at any point
    again: bool = False  # the second reading, which knows what a loop sets at its end

    def child(self) -> _Shell:
        """Another shell that this one starts: it only gets what is exported."""
        known = {name: v for name, v in self.variables.items() if name in self.exported}
        return _Shell(known, set(self.exported), self.ever, self.again)


class _Reader:
    def __init__(self, text: str, shell: _Shell, depth: int = 0) -> None:
        self.text, self.at, self.shell, self.depth = text, 0, shell, depth
        self.segments: list[Segment] = []
        self.targets: list[str] = []
        self.extra: list[str] = []  # words outside the segments: input files, shell arguments
        self.inline: list[tuple[str, str]] = []
        self.written: list[tuple[str, str]] = []  # the here documents that become files
        self.unclear = ""
        self.tricky = False
        # here documents to come: (last line, tabs removed, quoted, the command's input)
        self.documents: list[tuple[str, bool, bool, dict[str, Word]]] = []

    # ---- characters --------------------------------------------------------------------

    def _doubt(self, why: str) -> None:
        self.unclear = self.unclear or why

    def _next(self, text: str) -> bool:
        if self.text.startswith(text, self.at):
            self.at += len(text)
            return True
        return False

    def _until(self, end: str) -> str:
        found = self.text.find(end, self.at)
        if found < 0:
            self._doubt("a quote or a bracket is not closed")
            found = len(self.text)
        text, self.at = self.text[self.at : found], found + len(end)
        return text

    def _merge(self, inner: _Reader) -> None:
        """Everything that another reader found belongs to this command too."""
        self.segments += inner.segments
        self.targets += inner.targets
        self.extra += inner.extra
        self.inline += inner.inline
        self.written += inner.written
        self._doubt(inner.unclear)

    def _nested(self, text: str, same: bool = False) -> None:
        """Another script inside this one: bash -c, a here document for a shell, or eval,
        which runs in the same shell."""
        self.tricky = True
        if self.depth >= MAX_DEPTH:
            self._doubt("it nests too many commands")
            return
        inner = _Reader(text, self.shell if same else self.shell.child(), self.depth + 1)
        inner.script()
        self._merge(inner)

    def _text(self, text: str) -> Word:
        """Text in which only $ and ` count, like a here document."""
        if self.depth >= MAX_DEPTH:
            self._doubt("it nests too many commands")
            return _word(UNKNOWN, open_=True)
        inner = _Reader(text, self.shell, self.depth + 1)
        word = inner._double("")
        self._merge(inner)
        return word

    def _subshell(self, end: str) -> None:
        """The commands up to `end`; the variables they set are gone after it."""
        before = dict(self.shell.variables)
        self.depth += 1
        self.script(end)
        self.depth -= 1
        self.shell.variables.clear()
        self.shell.variables.update(before)

    def _substitution(self, end: str) -> Word:
        """$(...) or `...`: its commands are judged too, and what they print is unknown."""
        self.tricky = True
        start = self.at
        if self.depth >= MAX_DEPTH:
            self._doubt("it nests too many commands")
            self.at = len(self.text)
            return _word(UNKNOWN, open_=True)
        self._subshell(end)
        inner = self.text[start : self.at - 1].strip()
        if inner in ("pwd", "git rev-parse --show-toplevel"):
            return _word(".")
        if re.fullmatch(r"mktemp(?: -[dqu]+)?", inner):
            import tempfile  # here: most tool calls never need it

            return _word(tempfile.gettempdir().replace("\\", "/") + "/mktemp")
        if re.fullmatch(r"date(?: -u)? (['\"]?)\+(?:%[YmdHMSsNjFT]|[\d_:-])+\1", inner):
            return _word("0")
        return _word(UNKNOWN, open_=True)

    def _arithmetic(self) -> Word:
        depth = 2
        while self.at < len(self.text) and depth:
            if self._next("$(") or self._next("`"):
                self._substitution("`" if self.text[self.at - 1] == "`" else ")")
                continue
            depth += {"(": 1, ")": -1}.get(self.text[self.at], 0)
            self.at += 1
        return _word("0")

    def _braced(self) -> str:
        """What stands between ${ and its own }."""
        start, open_, brackets, quote = self.at, 1, 0, ""
        while self.at < len(self.text) and open_:
            char = self.text[self.at]
            self.at += 2 if char == "\\" and not quote else 1
            if quote:
                if char == quote:
                    quote = ""
                elif char in "(){}\\`'\"":  # whether it counts depends on where the ${ stands
                    self._doubt("where a ${...} ends is not clear")
            elif char in "'\"`":
                quote = char
            elif char == "$" and self._next("$"):
                continue  # $$ is a number, also before a bracket
            elif char == "$" and self._next("("):
                brackets += 1
            elif char == "(":  # it needs no ) of its own
                self._doubt("where a ${...} ends is not clear")
            elif char == ")":
                brackets = max(0, brackets - 1)
            elif char == "}" and not brackets:
                open_ -= 1
            elif char == "$" and not brackets and self._next("{"):
                open_ += 1
        if open_:
            self._doubt("a bracket is not closed")
            return self.text[start:]
        return self.text[start : self.at - 1]

    def _dollar(self) -> Word:
        """After a $ sign."""
        if self._next("(("):
            return self._arithmetic()
        if self._next("("):
            return self._substitution(")")
        if self._next("{"):
            body = self._braced()
            match = re.match(r"([A-Za-z_]\w*)(?:(:?)([-=])(.*))?$", body, re.S)
            if match is None:  # ${X/a/b}, ${X%.ts}, ${!X}, ${A[0]}...
                self._text(body)
                return _word(UNKNOWN, open_=True)
            name, colon, sign, default = match.groups()
            known = self._variable(name)
            if sign is None:
                return known
            kept = [v for v in _values(known) if v or not colon]
            if name in self.shell.variables and len(kept) == len(_values(known)):
                return known
            # The quotes in ${X:-"a"} are not part of the text.
            other = _each(self._text(default), lambda v: part(v, re.sub("['\"]", "", v)))
            if sign == "=":
                self._set(name, other)
            if name not in self.shell.variables or known.open:
                other = _each(other, lambda v: _word(v, v.glob, True))
                kept = [_word(UNKNOWN, open_=True)]
            return _one_of([*_values(other), *kept])
        match = re.compile(r"[A-Za-z_]\w*|[0-9@*#?$!-]").match(self.text, self.at)
        if match is None:
            return _word("$")
        self.at = match.end()
        return self._variable(match[0])

    def _set(self, name: str, value: Word, append: bool = False) -> None:
        """Give a variable one more value it can have. The ones before stay: the command
        that sets it may not run (false && X=a)."""
        unknown = _word(UNKNOWN, open_=True)
        before = self.shell.variables.get(name, ())
        values = _values(value)
        if append and self.shell.again:
            values = (unknown,)
        elif append and before:
            values = _values(_glued([_one_of(before), value]))
        for known in (self.shell.variables, self.shell.ever):
            found = tuple({v: v for v in [*known.get(name, ()), *values]}.values())
            if len(found) > MAX_VALUES or sum(map(len, found)) > 10_000:  # A=$A$A, again and again
                found = (unknown,)
            known[name] = found

    def _assign(self, word: Word, match: re.Match[str]) -> None:
        value = _each(word, lambda v: part(v, v[match.end() :]))
        self._set(match[1], value, append=match[0].endswith("+="))

    def _variable(self, name: str) -> Word:
        if name == "PWD" and name not in self.shell.variables:
            return _word(".")  # a relative path is judged from every folder it can be in
        return _one_of(self.shell.variables.get(name) or [_word("$" + name, open_=True)], name)

    def _unquoted(self, word: Word) -> Word:
        """A value outside quotes: the shell splits it at blanks and looks for patterns."""
        blanks = " \t\n"
        for value in self.shell.variables.get("IFS", ()):
            blanks += value
            if value.open:
                self._doubt("where its words end is only known when it runs")
        split = str.maketrans(dict.fromkeys(blanks, "\0"))
        return _each(
            word,
            lambda v: _word(
                v if v.open and v.startswith("$") else v.translate(split),
                v.glob or any(c in "*?[" for c in v),
                v.open,
            ),
        )

    def word(self) -> Word:
        out: list[Word] = []
        literal: list[str] = []  # the characters since the last piece
        glob = quoted_ = False
        written = True  # nothing in it comes from a variable or a command

        def add(piece: Word | None = None) -> None:
            nonlocal glob, written
            if literal:
                out.append(_word("".join(literal), glob))
                literal.clear()
                glob = False
            if piece is not None:
                out.append(piece)
                written = False

        while self.at < len(self.text):
            char = self.text[self.at]
            if char in " \t\n;&|()<>":
                break
            self.at += 1
            if char == "\\":
                if not self._next("\n"):
                    literal.append(self.text[self.at : self.at + 1])
                    self.at += 1
                    quoted_ = True
            elif char == "'":
                literal.append(self._until("'"))
                quoted_ = True
            elif char == '"' or char == "$" and self._next('"'):
                add(self._double())
                quoted_ = True
            elif char == "`":
                add(self._substitution("`"))
            elif char == "$" and self._next("'"):
                add(self._ansi())
                quoted_ = True
            elif char == "$":
                add(self._unquoted(self._dollar()))
            else:
                glob = glob or char in "*?[{"
                literal.append(char)
        add()
        word = out[0] if len(out) == 1 else _glued(out) if out else _word("")
        for value in (word, *word.choices):
            value.quoted = quoted_
        word.plain = written and not quoted_
        return word

    def _double(self, end: str = '"') -> Word:
        """Inside double quotes, after the first one."""
        out: list[Word] = []
        literal: list[str] = []
        closed = not end
        while self.at < len(self.text) and not (closed and end):
            char = self.text[self.at]
            self.at += 1
            if char == end:
                closed = True
            elif char == "\\" and self.text[self.at : self.at + 1] in tuple('$`"\\\n'):
                literal.append(self.text[self.at].replace("\n", ""))
                self.at += 1
            elif char in "$`":
                out.append(_word("".join(literal)))
                literal.clear()
                out.append(self._dollar() if char == "$" else self._substitution("`"))
            else:
                literal.append(char)
        out.append(_word("".join(literal)))
        if not closed:
            self._doubt("a quote is not closed")
            return _word("".join(out), open_=True)
        return _glued(out)

    def _ansi(self) -> Word:
        """Inside $'...', after the first quote: \\' does not end it."""
        match = re.compile(r"((?:[^'\\]|\\.)*)'", re.S).match(self.text, self.at)
        if match is None:
            self._until("'")
            self._doubt("a quote is not closed")
            return _word(UNKNOWN, open_=True)
        self.at = match.end()
        try:
            code = match[1].encode("latin-1", "backslashreplace")
            return _word(code.decode("unicode_escape").split("\0")[0])
        except UnicodeDecodeError:  # a form that only a shell reads: \x7
            return _word(UNKNOWN, open_=True)

    # ---- commands ----------------------------------------------------------------------

    def script(self, end: str = "") -> None:
        """Every command up to `end`, or to the end of the text."""
        words: list[Word] = []
        stdin: dict[str, Word] = {}
        piped = False
        cases, pattern = 0, False  # inside `case`, and before the ) of one of its patterns

        def finish(into_pipe: bool = False) -> None:
            nonlocal words, stdin
            if words:
                self._commands(words, stdin, piped, lasting=not (piped or into_pipe))
            words, stdin = [], {}

        while self.at < len(self.text):
            if self._next(" ") or self._next("\t") or self._next("\\\n"):
                continue
            char = self.text[self.at]
            if pattern and char in "()|":
                self.at += 1
                words, pattern = [], char != ")"
                continue
            if cases and (self._next(";;&") or self._next(";;") or self._next(";&")):
                finish()
                piped, pattern = False, True
                continue
            if char == end:
                self.at += 1
                finish()
                return
            if char == "#":
                found = self.text.find("\n", self.at)
                self.at = len(self.text) if found < 0 else found
            elif char == "\n":
                self.at += 1
                if _opens_case(words):  # `in` can be on the next line
                    continue
                finish()
                piped = False
                self._read_documents()
            elif self._next("&>>") or self._next("&>"):
                self._redirect(">", stdin)
            elif self._next("||") or self._next("&&") or self._next(";") or self._next("&"):
                finish()
                piped = False
            elif self._next("|"):
                self._next("&")
                finish(into_pipe=True)
                piped = True
            elif self._next("("):
                finish()
                if self.depth >= MAX_DEPTH:
                    self._doubt("it nests too many commands")
                    self.at = len(self.text)
                    continue
                self._subshell(")")
                piped = False
            elif self._next(")"):
                self._doubt("it closes a bracket that is not open")
                words = []
            elif char in "<>":
                if self._next("<(") or self._next(">("):
                    self._substitution(")")
                    words.append(_word("/dev/fd/63"))
                    continue
                for sign in ("<<<", "<<-", "<<", "<>", "<&", "<", ">>", ">|", ">&", ">"):
                    if self._next(sign):
                        self._redirect(sign, stdin)
                        break
            else:
                word = self.word()
                follows = self.text[self.at : self.at + 1]
                if follows and follows in "<>" and re.fullmatch(r"\d+|\{\w+\}", word):
                    continue
                if follows == "(" and _ASSIGNMENT.fullmatch(word):  # A=(a b)
                    word = _word(word + UNKNOWN, open_=True)
                if word == "esac" and word.plain and cases and _is_start(words):
                    cases, pattern = cases - 1, False
                if word == "in" and word.plain and _opens_case(words):
                    cases, pattern, words = cases + 1, True, []
                    continue
                words += self._expanded(word)
        finish()
        self._read_documents()
        if end or cases:
            self._doubt("a bracket or a case is not closed")

    def _expanded(self, word: Word) -> list[Word]:
        """{git,push} is two words."""
        if not word.glob or "{" not in word or word.choices:
            return [word]
        names = braces(word)
        if len(names) >= MAX_NAMES:
            self._doubt("one of its patterns stands for too many files")
            return [word]
        return [part(word, name) for name in names] if names != [word] else [word]

    def _redirect(self, sign: str, stdin: dict[str, Word]) -> None:
        while self._next(" ") or self._next("\t"):
            pass
        start = self.at
        target = _joined(self.word())
        if sign in ("<<", "<<-"):
            raw = self.text[start : self.at]
            if "$" in raw or "`" in raw:
                self._doubt("where its here document ends is not clear")
            quoted_ = any(c in raw for c in "'\"\\")
            stdin["kind"] = _word("document")
            self.documents.append((target, sign == "<<-", quoted_, stdin))
        elif sign == "<<<":
            stdin.update(kind=_word("text"), text=target)
            self.extra += [name for value in _values(target) for name in value.split()]
        elif sign in ("<", "<&"):
            stdin.setdefault("kind", _word("file"))
            stdin["file"] = target
            self.extra += _values(target)
        else:
            self.targets += [v for v in _values(target) if v and not NOWHERE.match(v)]
            stdin["into"] = target

    def _read_documents(self) -> None:
        documents, self.documents = self.documents, []
        for end, tabs, quoted_, owner in documents:
            lines = []
            while self.at < len(self.text):
                found = self.text.find("\n", self.at)
                found = len(self.text) if found < 0 else found
                line, self.at = self.text[self.at : found], found + 1
                line = line.lstrip("\t") if tabs else line
                if line == end:
                    break
                lines.append(line)
            body = "\n".join(lines)
            program = owner.get("program", "")
            if program in SHELLS:
                self._nested(body)
                continue
            if not quoted_ and re.search(r"\$[({]|`", body):
                self._text(body)
            if is_interpreter(program):
                self.extra += quoted(body)
                self.inline.append((program, body))
            elif program in ("cat", "tee"):  # text for a file names no file
                if into := owner.get("into"):
                    self.written.append((into, UNKNOWN if "more" in owner else body))
            else:
                self.extra += body.split()

    def _commands(
        self, words: list[Word], stdin: dict[str, Word], piped: bool, lasting: bool
    ) -> None:
        """A command, once for each value that its variables can have."""
        start = 0
        while start < len(words) and (words[start] in _KEYWORDS or _ASSIGNMENT.match(words[start])):
            start += 1
        name = program_name(words[start]) if start < len(words) else ""
        before = [_joined(word) for word in words[:start]]
        rest = words[start:]
        if name in _SET_VARIABLES:  # export X=$Y is not split
            before, rest = [_joined(word) for word in words], []
        if name in ("for", "select"):
            rest = [value for word in rest for value in _values(word)]
            rows = [[part(value, value) for value in rest]]
            for value, row in zip(rest, rows[0], strict=True):
                row.quoted = value.quoted
        elif (found := _rows(rest)) is not None:
            rows = found[0]
        else:
            self._doubt("its variables can have too many values")
            rows = [rest]
        for row in rows:
            if line := [*before, *(field_ for word in row for field_ in _fields(word))]:
                self._command(line, stdin, piped, lasting)

    def _command(
        self, words: list[Word], stdin: dict[str, Word], piped: bool, lasting: bool = True
    ) -> None:
        rest = list(words)
        wrappers: list[str] = []
        assigned: list[tuple[Word, re.Match[str]]] = []
        replaced = ""  # the word that xargs replaces: -I %
        while rest:
            first = rest[0]
            if match := _ASSIGNMENT.match(first):
                assigned.append((rest.pop(0), match))
                continue
            if first in _KEYWORDS:
                rest.pop(0)
                continue
            if first == "function":
                rest = rest[2:]
                continue
            name = program_name(first)
            if name not in _WRAPPERS or (name == "command" and rest[1:2] in (["-v"], ["-V"])):
                break
            wrappers.append(name)
            rest.pop(0)
            count, known = _own_options(name, rest)
            own, after = rest[:count], rest[count:]
            if not known:
                self._doubt(f"one of the options of {name} is not known")
            if name == "env":
                if any(re.match(r"-[iv0]*C|--c", a) for a in own):
                    self._doubt("env starts it in another folder")
                if split := _env_script(rest):  # env -S "git push"
                    self._inside(" ".join([split[0], _code(split[1])]), rest, wrappers, assigned)
                    return
            if name == "xargs":
                replaced = _replaced_by_xargs(own)
            rest = after[_OWN_WORDS.get(name, 0) :]
            if name == "parallel":
                for code in self._parallel(rest):
                    self._inside(code, rest, wrappers, assigned)
                return
            if name == "watch" or name == "flock" and rest[:1] in (["-c"], ["--command"]):
                rest = rest[name == "flock" :]
                self._inside(" ".join(rest), rest, wrappers, assigned)
                return
        if not rest and wrappers[-1:] in (["env"], ["exec"]):
            rest = [_word(wrappers[-1])]
        variables: list[str] = [word for word, _ in assigned]
        if not rest:
            if lasting and not wrappers:
                for word, match in assigned:
                    self._assign(word, match)
            if words:
                self.segments.append(Segment(" ".join(words), list(words), "", [], wrappers))
            return
        if replaced:
            rest = [
                _word(w.replace(replaced, UNKNOWN), w.glob, True) if replaced in w else w
                for w in rest
            ]
        elif "xargs" in wrappers:
            rest.append(_word(UNKNOWN, open_=True))
        program, args = program_name(rest[0]), rest[1:]
        if stdin.get("program") not in SHELLS:
            stdin["program"] = _word(program)
        if (
            rest[0].open
            and "$" in program
            or re.search(r"^-|\s", program)
            or rest[0].glob
            and re.search(r"[*?\[]|\{.*(?:,|\.\.)", program)
            and program not in ("[", "[[")
        ):
            self._doubt("which program it runs is only known when it runs")
        before = len(self.segments)
        kept = {match[1]: self.shell.variables.get(match[1]) for _, match in assigned}
        self._builtin(program, args, lasting)
        for word, match in assigned:  # only for this command: X=a cmd
            self._assign(word, match)
        self.shell.exported |= (alone := kept.keys() - self.shell.exported)
        if program in ("eval", "trap"):
            self.extra += args
            code = args if program == "eval" else args[:1]
            if any(a.open for a in code):
                self._doubt(f"{program} runs text that is only known when it runs")
            self._nested(" ".join(code), same=True)
        elif program in SHELLS and self._shell(program, args, stdin, piped):
            self.extra += args
        else:
            text = " ".join(words)
            if is_interpreter(program) and not args and "file" in stdin:
                args = [stdin["file"]]  # `bash < x.sh` runs x.sh
            segment = Segment(text, list(words), program, args, wrappers, variables, piped)
            self.segments.append(segment)
            if program == "cat" and any(not arg.startswith("-") for arg in args):
                stdin["more"] = _word("yes")  # a here document is not all that it writes
            if program == "find":
                self._find(list(args))
            if program == "script":
                self._recorded(args, piped)
            if program == "tee" and (files := [a for a in args if not a.startswith("-")]):
                stdin["into"] = files[0]
            if is_interpreter(program):
                self.extra += [text for arg in args for text in quoted(arg)]
                codes = [*args, *_values(stdin.get("text", _word("")))]
                self.inline += [(program, code) for code in codes if "(" in code or " " in code]
                if piped and program not in SHELLS and all(arg == "-" for arg in args):
                    self._doubt(f"{program} runs what another command prints")
            before = len(self.segments)
        self.shell.exported -= alone
        for name, values in kept.items():
            if values is None:
                self.shell.variables.pop(name, None)
            else:
                self.shell.variables[name] = values
        self._wrap(before, wrappers, variables)

    def _wrap(self, start: int, wrappers: list[str], variables: list[str]) -> None:
        """The commands since `start` run inside these wrappers, with these variables."""
        for segment in self.segments[start:]:
            segment.wrappers = [*wrappers, *segment.wrappers]
            segment.variables = [*variables, *segment.variables]

    def _inside(
        self,
        code: str,
        words: list[Word],
        wrappers: list[str],
        assigned: list[tuple[Word, re.Match[str]]],
    ) -> None:
        """A wrapper that is given its command as text."""
        start = len(self.segments)
        self._nested(code)
        self.extra += words
        self._wrap(start, wrappers, [word for word, _ in assigned])

    def _parallel(self, rest: list[Word]) -> list[str]:
        """What GNU parallel runs: its command with each of the words after :::"""
        marks = [i for i, a in enumerate(rest) if re.fullmatch(r":{3,4}\+?", a)]
        at = marks[0] if marks else len(rest)
        template, given = " ".join(rest[:at]), rest[at + 1 :]
        if len(marks) != 1 or rest[at].startswith("::::"):  # from its input, files, two lists
            given = [_word(UNKNOWN, open_=True)]
        if not template:
            return list(given)
        if "{" not in template:
            return [f"{template} {a}" for a in given]
        return [re.sub(r"\{[^{}\s]*\}", lambda _, a=a: a, template) for a in given]  # type: ignore[misc]

    def _recorded(self, args: list[Word], piped: bool) -> None:
        """script -c 'git push' log, or `script log git push` on a Mac."""
        found, others = options(args, "cEIOBTmo", ("--command",))
        on_mac = options(args, "cEIOBTmo", ("--command",), leading=True)[1]
        codes = [value for name, value in found if name == "-c" or name.startswith("--c")]
        logs = [v for name, v in found if name in ("-B", "-I", "-O", "-T") or "--log" in name]
        self.targets += [*others[:1], *logs]
        plain = {"-c", "-q", "-a", "-e", "-f", "--command", "--quiet", "--append", "--return"}
        if any(name not in plain for name, _ in found):  # most others name one more file
            self._doubt("one of the options of script is not known")
        # Linux takes options after the log too; on a Mac they belong to the command
        if len(others) > 1:
            codes.append(_code(others[1:]))
        if len(on_mac) > 1 and not on_mac[1].startswith("-"):
            codes.append(_code(on_mac[1:]))
        for code in dict.fromkeys(codes):
            self._nested(code)
        if piped and not codes:
            self._doubt("a shell runs what another command prints")

    def _builtin(self, program: str, args: list[Word], lasting: bool) -> None:
        """The builtins that change variables."""
        unknown: list[str] = []
        if program in ("for", "select") and args:
            for value in args[2:] or [_word(UNKNOWN, open_=True)]:
                self._set(args[0], value)
            return
        if program in _SET_VARIABLES and lasting:
            flags = "".join(a[1:] for a in args if re.match(r"[-+]\w", a))
            names = []
            for arg in args:
                if match := _ASSIGNMENT.match(arg):
                    self._assign(arg, match)
                names.append(match[1] if match else arg)
            if set(flags) & set("nilu"):  # another variable's name, a sum, another case
                unknown = names
            if program == "export" or "x" in flags:
                self.shell.exported |= set(names)
        elif program in _READS:
            others = options(args, _READS[program])[1]
            unknown = others[program == "getopts" :]
        elif program == "printf" and args and args[0].startswith("-v"):
            unknown = [args[0][2:] or "".join(args[1:2])]
        elif program == "unset":
            for name in options(args)[1]:
                self._set(name, _word(""))
        for name in unknown:
            self._set(name, _word(UNKNOWN, open_=True))

    def _find(self, args: list[Word]) -> None:
        if self.depth >= MAX_DEPTH:
            self._doubt("it nests too many commands")
            return
        self.depth += 1
        while args:
            if args.pop(0) not in ("-exec", "-execdir", "-ok", "-okdir"):
                continue
            stop = next((i for i, a in enumerate(args) if a in (";", "+")), len(args))
            found = [_word(UNKNOWN, open_=True) if a == "{}" else a for a in args[:stop]]
            args = args[stop:]
            self._command(found, {}, False, lasting=False)
        self.depth -= 1

    def _shell(self, program: str, args: list[Word], stdin: dict[str, Word], piped: bool) -> bool:
        """Read the script a shell is given. False when it runs a file, like any program."""
        rest = list(args)
        script = False
        if program == "cmd":
            at = next((i for i, a in enumerate(rest) if a.lower() in ("/c", "/k")), None)
            if at is not None:
                self._nested(" ".join(rest[at + 1 :]))
            return at is not None
        while rest and re.match(r"[-+].", rest[0]):
            option = rest.pop(0)
            low = option.lower()
            if program in POWERSHELLS:
                if low.startswith(("-e", "/e")) and not low.startswith("-ex"):
                    self._doubt("it runs an encoded command")
                    return True
                if "-command".startswith(low):
                    self._nested(" ".join(rest))
                    return True
                if low in ("-file", "-f"):
                    return False
                if low in ("-executionpolicy", "-ep", "-ex", "-workingdirectory", "-wd") and rest:
                    rest.pop(0)
                continue
            if option.startswith("--"):
                if option in ("--rcfile", "--init-file") and rest:
                    rest.pop(0)
                elif option.startswith("--command"):  # fish
                    script = True
                    if "=" in option:
                        rest.insert(0, _word(option.split("=", 1)[1]))
                continue
            script = script or "c" in option[1:]
            if option[-1] in "oO" and rest:
                rest.pop(0)
            if "s" in option[1:] and not script:
                rest = []
        if script:
            if rest and rest[0].open:
                self._doubt("a shell runs text that is only known when it runs")
            if rest:
                self._nested(rest[0])
            return True
        if rest:
            return False
        if stdin.get("kind") == "text":
            for text in _values(stdin["text"]):
                self._nested(text)
        elif stdin.get("kind") != "document" and piped:
            self._doubt("a shell runs what another command prints")
            return False
        return stdin.get("kind") in ("text", "document")


def parse(command: str) -> ParsedCommand:
    known = {n: (_word(os.environ[n]),) for n in _KNOWN if os.environ.get(n)}
    known["HOME"] = (_word(os.path.expanduser("~").replace("\\", "/")),)
    shell = _Shell(dict(known), set(known))
    reader = _Reader(command, shell)
    if "\0" in command or any("\ud800" <= c <= "\udfff" for c in command):
        reader._doubt("it holds characters that no command has")
    reader.script()
    if shell.ever and _AGAIN.search(command):
        # The end of a loop can set what its start uses.
        again = _Reader(command, _Shell({**known, **shell.ever}, set(shell.exported), again=True))
        again.script()
        reader._merge(again)
    words = [word for segment in reader.segments for word in segment.words] + reader.extra
    if any(getattr(w, "glob", False) and len(braces(w)) >= MAX_NAMES for w in words):
        reader._doubt("one of its patterns stands for too many files")
    return ParsedCommand(
        reader.segments,
        reader.targets,
        words,
        reader.tricky,
        reader.unclear,
        reader.inline,
        reader.written,
    )
