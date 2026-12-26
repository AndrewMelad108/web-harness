"""Split shell commands into simple parts the policy can judge.

It reads a command as a shell does: quotes, escapes, variables, redirections, here
documents and nested commands. Nothing is run. What cannot be known before the command
runs is marked (`Word.open`, `ParsedCommand.unclear`), so the policy asks instead of
guessing that it is harmless.
"""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass, field

_ASSIGNMENT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\+?=")
_SHELLS = {"sh", "bash", "zsh", "fish", "dash", "ksh", "ash", "pwsh", "powershell", "cmd"}
_POWERSHELLS = {"pwsh", "powershell"}
_KEYWORDS = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "esac", "{", "}"}
_KEYWORDS |= {"!", "coproc"}
# Programs that run another program -> their short options that take a value.
_WRAPPERS = {
    "sudo": "ugpCrtThUDR", "doas": "uC", "env": "uC", "nohup": "", "time": "fo", "nice": "n",
    "command": "", "builtin": "", "exec": "a", "xargs": "InPLsdEa", "timeout": "sk",
    "gtimeout": "sk", "stdbuf": "ioe", "ionice": "cn", "setsid": "", "flock": "wE",
    "watch": "nq", "caffeinate": "tw", "busybox": "", "unbuffer": "", "taskset": "", "chrt": "",
    "parallel": "jNn",
}  # fmt: skip
_LONG_VALUES = {
    "--signal", "--kill-after", "--unset", "--chdir", "--adjustment", "--output", "--format",
    "--input", "--error", "--class", "--classdata", "--max-args", "--max-procs", "--delimiter",
    "--arg-file", "--max-chars", "--user", "--group", "--interval", "--timeout", "--prompt",
    "--host", "--close-from",
}  # fmt: skip
_OWN_WORDS = {"timeout": 1, "gtimeout": 1, "flock": 1, "taskset": 1, "chrt": 1}
_SET_VARIABLES = {"export", "declare", "typeset", "local", "readonly"}
# Variables that hold no secret; any other one stays unknown.
_KNOWN = ("HOME", "PWD", "USER", "LOGNAME", "TMPDIR", "XDG_CONFIG_HOME", "CLAUDE_PROJECT_DIR")
NOWHERE = re.compile(r"^(?:/dev/(?:null|stdout|stderr|tty|fd/\d+)|\d+|-)$")
_QUOTED = re.compile(r"(['\"`])([^'\"`\n]{2,300})\1")
_INTERPRETER = re.compile(
    r"^(?:python|pypy|py|node|nodejs|deno|bun|tsx|ts-node|ruby|irb|perl|php|lua|osascript)[\d.]*$"
)
UNKNOWN = "$()"  # stands for what a nested command prints
MAX_DEPTH = 8
MAX_NAMES = 1000


class Word(str):
    """One word of a command, without its quotes."""

    glob = False  # the shell may turn it into several names: *, ?, [a], {a,b}
    open = False  # part of it is only known when the command runs


def _word(text: str, glob: bool = False, open_: bool = False) -> Word:
    word = Word(text)
    word.glob, word.open = glob, open_
    return word


def _part(word: str, text: str) -> Word:
    """A piece of a word, as unsure as the word it comes from."""
    return _word(text, getattr(word, "glob", False), getattr(word, "open", False))


@dataclass
class Segment:
    text: str
    words: list[str]
    program: str = ""
    args: list[str] = field(default_factory=list)
    wrappers: list[str] = field(default_factory=list)
    variables: list[str] = field(default_factory=list)  # set for this command: GIT_PAGER=cat


@dataclass
class ParsedCommand:
    raw: str
    segments: list[Segment]
    redirect_targets: list[str]
    all_words: list[str]
    tricky: bool  # eval, command substitution, nested shells...
    unclear: str = ""  # why the guard cannot tell what it runs


def is_interpreter(program: str) -> bool:
    return program in _SHELLS or _INTERPRETER.match(program) is not None


def quoted(code: str) -> list[str]:
    """The strings in a piece of code: open('.env') holds .env."""
    return [match[2] for match in _QUOTED.finditer(code)]


def options(
    args: list[str], values: str = "", long_values: Iterable[str] = ()
) -> tuple[list[tuple[str, str]], list[str]]:
    """(option, value) pairs and the other words, for a program whose short options in
    `values` take a value: -XPOST, -X POST and -sXPOST are all ("-X", "POST"). A long
    option always comes with the word after it, which is only its value if it takes one."""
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
            found.append((name, _part(arg, value) if equals else after))
            if not equals and name in long_values and rest:
                rest.pop(0)
        elif arg.startswith("-") and len(arg) > 1:
            for index, letter in enumerate(arg[1:], 2):
                if letter not in values:
                    found.append((f"-{letter}", ""))
                    continue
                found.append((f"-{letter}", _part(arg, arg[index:]) if arg[index:] else after))
                if not arg[index:] and rest:
                    rest.pop(0)
                break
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
            waiting += parts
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


def _program_name(word: str) -> str:
    name = word.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name[:-4] if name.endswith(".exe") else name


def _skip_options(rest: list[Word], short: str) -> list[Word]:
    """What follows a wrapper's own options."""
    while rest and rest[0].startswith("-"):
        option = rest.pop(0)
        if option == "--":
            break
        if option.startswith("--"):
            if option in _LONG_VALUES and rest:
                rest.pop(0)
            continue
        for index, letter in enumerate(option[1:], 2):
            if letter in short:
                if index == len(option) and rest:
                    rest.pop(0)
                break
    return rest


class _Reader:
    def __init__(self, text: str, variables: dict[str, Word], depth: int = 0) -> None:
        self.text, self.at, self.variables, self.depth = text, 0, variables, depth
        self.segments: list[Segment] = []
        self.targets: list[str] = []
        self.extra: list[str] = []  # words outside the segments: input files, shell arguments
        self.unclear = ""
        self.tricky = False
        self.documents: list[tuple[str, bool, dict[str, str]]] = []  # here documents to come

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

    def _nested(self, text: str) -> None:
        """Another script inside this one: bash -c, eval, a here document for a shell."""
        self.tricky = True
        if self.depth >= MAX_DEPTH:
            self._doubt("it nests too many commands")
            return
        inner = _Reader(text, self.variables, self.depth + 1)
        inner.script()
        self.segments += inner.segments
        self.targets += inner.targets
        self.extra += inner.extra
        self._doubt(inner.unclear)

    def _substitution(self, end: str) -> Word:
        """$(...) or `...`: its commands are judged too, and what they print is unknown."""
        self.tricky = True
        start = self.at
        if self.depth >= MAX_DEPTH:
            self._doubt("it nests too many commands")
            self.at = len(self.text)
            return _word(UNKNOWN, open_=True)
        self.depth += 1
        self.script(end)
        self.depth -= 1
        inner = self.text[start : self.at - 1].strip()
        if inner in ("pwd", "git rev-parse --show-toplevel"):
            return _word(".")
        if re.fullmatch(r"mktemp(?: -[dqu]+)?", inner):
            return _word(tempfile.gettempdir().replace("\\", "/") + "/mktemp")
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

    def _dollar(self) -> Word:
        """After a $ sign."""
        if self._next("(("):
            return self._arithmetic()
        if self._next("("):
            return self._substitution(")")
        if self._next("{"):
            body = self._until("}")
            match = re.match(r"([A-Za-z_]\w*)(?::?[-=](.*))?$", body, re.S)
            if match is None:
                if "$(" in body or "`" in body:
                    self._nested(body)
                return _word("${" + body + "}", open_=True)
            known = self._variable(match[1])
            if match[2] is None or not known.open:
                return known
            inner = _Reader('"' + match[2] + '"', self.variables, self.depth + 1)
            default = inner.word()
            self.segments += inner.segments
            self._doubt(inner.unclear)
            return _word(default, default.glob, True)
        match = re.compile(r"[A-Za-z_]\w*|[0-9@*#?$!-]").match(self.text, self.at)
        if match is None:
            return _word("$")
        self.at = match.end()
        return self._variable(match[0])

    def _set(self, word: Word, match: re.Match[str]) -> None:
        value = _part(word, word[match.end() :])
        if len(value) > 10_000:  # A=$A$A, again and again
            value = _word("$" + match[1], open_=True)
        self.variables[match[1]] = value

    def _variable(self, name: str) -> Word:
        return self.variables.get(name) or _word("$" + name, open_=True)

    def word(self) -> Word:
        out: list[str] = []
        glob = open_ = False
        while self.at < len(self.text):
            char = self.text[self.at]
            if char in " \t\n;&|()<>":
                break
            self.at += 1
            if char == "\\":
                if not self._next("\n"):
                    out.append(self.text[self.at : self.at + 1])
                    self.at += 1
            elif char == "'":
                out.append(self._until("'"))
            elif char == '"':
                inside = self._double()
                out.append(inside)
                glob, open_ = glob or inside.glob, open_ or inside.open
            elif char == "`":
                out.append(self._substitution("`"))
                open_ = True
            elif char == "$":
                if self._next("'"):
                    out.append(_ansi(self._until("'")))
                elif self._next('"'):
                    out.append(self._double())
                else:
                    value = self._dollar()
                    out.append(value)
                    glob = glob or value.glob or any(c in "*?[" for c in value)
                    open_ = open_ or value.open
            else:
                glob = glob or char in "*?[{"
                out.append(char)
        return _word("".join(out), glob, open_)

    def _double(self) -> Word:
        """Inside double quotes, after the first one."""
        out: list[str] = []
        glob = open_ = False  # glob: a loop variable stands for all its values
        while self.at < len(self.text):
            char = self.text[self.at]
            self.at += 1
            if char == '"':
                return _word("".join(out), glob, open_)
            if char == "\\" and self.text[self.at : self.at + 1] in tuple('$`"\\\n'):
                out.append(self.text[self.at].replace("\n", ""))
                self.at += 1
            elif char in "$`":
                value = self._dollar() if char == "$" else self._substitution("`")
                out.append(value)
                glob, open_ = glob or value.glob, open_ or value.open
            else:
                out.append(char)
        self._doubt("a quote is not closed")
        return _word("".join(out), open_=True)

    # ---- commands ----------------------------------------------------------------------

    def script(self, end: str = "") -> None:
        """Every command up to `end`, or to the end of the text."""
        words: list[Word] = []
        stdin: dict[str, str] = {}
        piped = False

        def finish() -> None:
            nonlocal words, stdin
            if words:
                self._command(words, stdin, piped)
            words, stdin = [], {}

        while self.at < len(self.text):
            if self._next(" ") or self._next("\t") or self._next("\\\n"):
                continue
            char = self.text[self.at]
            if char == end:
                self.at += 1
                finish()
                return
            if char == "#":
                found = self.text.find("\n", self.at)
                self.at = len(self.text) if found < 0 else found
            elif char == "\n":
                self.at += 1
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
                finish()
                piped = True
            elif self._next("("):
                finish()
                if self.depth >= MAX_DEPTH:
                    self._doubt("it nests too many commands")
                    self.at = len(self.text)
                    continue
                self.depth += 1
                self.script(")")
                self.depth -= 1
                piped = False
            elif self._next(")"):  # the pattern of a case: a) or b)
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
                if not (follows and follows in "<>" and re.fullmatch(r"\d+|\{\w+\}", word)):
                    words.append(word)
        finish()
        self._read_documents()
        if end:
            self._doubt("a bracket is not closed")

    def _redirect(self, sign: str, stdin: dict[str, str]) -> None:
        while self._next(" ") or self._next("\t"):
            pass
        start = self.at
        target = self.word()
        if sign in ("<<", "<<-"):
            literal = any(c in self.text[start : self.at] for c in "'\"\\")
            stdin["kind"] = "document"
            self.documents.append((target, literal, stdin))
        elif sign == "<<<":
            stdin.update(kind="text", text=target)
            self.extra += target.split()
        elif sign in ("<", "<&"):
            stdin.setdefault("kind", "file")
            self.extra.append(target)
        elif target and not NOWHERE.match(target):
            self.targets.append(target)

    def _read_documents(self) -> None:
        documents, self.documents = self.documents, []
        for end, literal, owner in documents:
            lines = []
            while self.at < len(self.text):
                found = self.text.find("\n", self.at)
                found = len(self.text) if found < 0 else found
                line, self.at = self.text[self.at : found], found + 1
                if line.strip("\t") == end:
                    break
                lines.append(line)
            body = "\n".join(lines)
            program = owner.get("program", "")
            if program in _SHELLS:
                self._nested(body)
                continue
            if not literal and re.search(r"\$\(|`", body):
                inner = _Reader(body.replace('"', "") + '"', self.variables, self.depth + 1)
                inner._double()
                self.segments += inner.segments
                self.targets += inner.targets
                self.extra += inner.extra
            if is_interpreter(program):
                self.extra += quoted(body)
            elif program not in ("cat", "tee"):  # text for a file names no file
                self.extra += body.split()

    def _command(self, words: list[Word], stdin: dict[str, str], piped: bool) -> None:
        rest = list(words)
        wrappers: list[str] = []
        variables: list[str] = []
        while rest:
            first = rest[0]
            if match := _ASSIGNMENT.match(first):
                self._set(first, match)
                variables.append(rest.pop(0))
                continue
            if first in _KEYWORDS:
                rest.pop(0)
                continue
            if first == "function":
                rest = rest[2:]
                continue
            name = _program_name(first)
            if name not in _WRAPPERS or (name == "command" and rest[1:2] in (["-v"], ["-V"])):
                break
            wrappers.append(name)
            rest.pop(0)
            split = next((i for i, a in enumerate(rest) if re.match(r"-[iv0]*S|--split", a)), None)
            if name == "env" and split is not None:  # env -S "git push"
                text = re.sub(r"^(?:-[iv0]*S|--split-string=?)", "", rest[split])
                self._nested(" ".join([text, *rest[split + 1 :]]))
                self.extra += rest
                return
            rest = _skip_options(rest, _WRAPPERS[name])[_OWN_WORDS.get(name, 0) :]
            if not rest and name in ("env", "exec"):
                rest = [_word(name)]
                break
        if not rest:
            if words:
                self.segments.append(Segment(" ".join(words), list(words), "", [], wrappers))
            return
        program, args = _program_name(rest[0]), rest[1:]
        stdin["program"] = program
        if rest[0].open and "$" in program:
            self._doubt("which program it runs is only known when it runs")
        if "xargs" in wrappers:
            args = [*args, _word(UNKNOWN, open_=True)]
        before = len(self.segments)
        if program in ("for", "select") and len(args) > 2:
            items = args[2:]
            value = items[0] if len(items) == 1 else "{" + ",".join(items) + "}"
            self.variables[args[0]] = _word(value, True, any(i.open for i in items))
        if program in _SET_VARIABLES:
            for arg in args:
                if match := _ASSIGNMENT.match(arg):
                    self._set(arg, match)
        if program in ("eval", "trap"):
            self.extra += args
            code = args if program == "eval" else args[:1]
            if any(a.open for a in code):
                self._doubt(f"{program} runs text that is only known when it runs")
            self._nested(" ".join(code))
        elif program in _SHELLS and self._shell(program, args, stdin, piped):
            self.extra += args
        else:
            segment = Segment(" ".join(words), list(words), program, args, wrappers, variables)
            self.segments.append(segment)
            if program == "find":
                self._find(list(args))
            if is_interpreter(program):
                self.extra += [text for arg in args for text in quoted(arg)]
            return
        for segment in self.segments[before:]:
            segment.wrappers = [*wrappers, *segment.wrappers]
            segment.variables = [*variables, *segment.variables]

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
            self._command(found, {}, False)
        self.depth -= 1

    def _shell(self, program: str, args: list[Word], stdin: dict[str, str], piped: bool) -> bool:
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
            if program in _POWERSHELLS:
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
            self._nested(stdin["text"])
        elif stdin.get("kind") != "document" and piped:
            self._doubt("a shell runs what another command prints")
            return False
        return stdin.get("kind") in ("text", "document")


def _ansi(text: str) -> str:
    try:
        return text.encode("latin-1", "backslashreplace").decode("unicode_escape")
    except UnicodeDecodeError:
        return text


def parse(command: str) -> ParsedCommand:
    known = {n: _word(os.environ[n]) for n in _KNOWN if os.environ.get(n)}
    known["HOME"] = _word(os.path.expanduser("~").replace("\\", "/"))
    reader = _Reader(command, known)
    if "\0" in command or any("\ud800" <= c <= "\udfff" for c in command):
        reader._doubt("it holds characters that no command has")
    reader.script()
    words = [word for segment in reader.segments for word in segment.words] + reader.extra
    if any(getattr(w, "glob", False) and len(braces(w)) >= MAX_NAMES for w in words):
        reader._doubt("one of its patterns stands for too many files")
    return ParsedCommand(
        command,
        reader.segments,
        reader.targets,
        words,
        reader.tricky,
        reader.unclear,
    )
