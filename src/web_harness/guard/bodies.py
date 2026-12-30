"""What a command runs that does not stand in the command itself.

`bash scripts/x.sh`, `make release` and `npm run x` start commands that stand in a file, and
`python3 -c "..."` holds them inside code. This module finds that text; policy.py judges it
with the same rules as a command. Code is read as text: only a command written out in a call
(`os.system("git push")`) is found, not one that the code puts together.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from pathlib import Path

from .commands import POWERSHELLS, SHELLS, Segment, is_interpreter, options, program_name

MAX_BYTES = 100_000  # a longer script is not read
MAX_BODIES = 30  # that one command can start, one from another
MAX_CALLS = 500  # in one piece of code
READ_AS_SHELL = frozenset(SHELLS - POWERSHELLS - {"cmd"})
# Programs whose own strings in ` ` are commands.
BACKTICKS = frozenset({"perl", "ruby", "php"})
CODE_FILE = re.compile(r"\.(?:py|js|mjs|cjs|ts|mts|cts|rb|pl|php)$", re.IGNORECASE)
# The short options that take a value, for the programs that are given a file to run.
_VALUES = {
    "python": "WX", "node": "rC", "tsx": "rC", "ruby": "rIEC", "perl": "IMm", "php": "dc",
}  # fmt: skip
_NODE_VALUES = ("--require", "--import", "--loader", "--experimental-loader", "--conditions",
                "--env-file", "--env-file-if-exists", "--tsconfig", "--preload")  # fmt: skip

_STRING = re.compile(r"([rbfuRBFU]{0,2})('''|\"\"\"|['\"`])((?:\\.|(?!\2).)*)\2", re.DOTALL)
_OTHER_ARGUMENT = re.compile(r",\s*(?:\w+\s*=(?!=)|\{|\*\*)")
_NAME = re.compile(r"[A-Za-z_][\w.]*")
_BLANK = re.compile(r"[^\w'\"`()\[\]{},]+")
_CALL = re.compile(
    r"\b(?P<sure>os\.system|os\.popen|os\.(?:exec|spawn|posix_spawn)\w*|"
    r"subprocess\.(?:run|call|Popen|check_\w+|get\w+)|Popen|check_output|check_call|"
    r"getoutput|getstatusoutput|create_subprocess_\w+|execSync|execFile(?:Sync)?|spawnSync|"
    r"shell_exec|passthru|proc_open)\s*\(|"
    r"\b(?:system|popen|exec|spawn|execa\w*|call|run|eval)\s*(?:\(|(?=['\"]))"
)
_TEMPLATE = re.compile(r"(?:\$|\bexeca\w*(?:\([^()]*\))?|\bsh)(?=`)")
_PERL = re.compile(r"\b(?:qx|%x)\s*([({\[|/!])(.+?)[)}\]|/!]|%x([({\[])(.+?)[)}\]]", re.DOTALL)
_SENDS = re.compile(
    r"\b(?:requests|httpx|axios|session|client)\.(?:post|put|patch|delete)\s*\(|"
    r"\bmethod['\"]?\s*[:=]\s*['\"](?:POST|PUT|PATCH|DELETE)\b|"
    r"\burlopen\([^)]*,\s*(?:data\s*=|b['\"])"
)
_CHANGES = re.compile(
    r"\bwrite\w*\s*\(|,\s*['\"][rb]*[wax+][bt+]*['\"]|\bmode\s*=\s*['\"][wax]|"
    r"\b(?:unlink|remove|rename|replace|rmtree|rmdir|rm|copy\w*|move|append\w*File|"
    r"cp|truncate|file_put_contents|dump)(?:Sync)?\s*\("
)


@dataclass(frozen=True)
class Body:
    """The commands or the code that a command runs."""

    name: str  # for the message: scripts/x.sh, `npm run x`
    text: str
    code: str = ""  # the language's program (python, node...), or "" for shell commands
    ours: bool = True  # False for package.json: you approved what it runs


# ---- code -------------------------------------------------------------------------------


def _literal(match: re.Match[str]) -> str:
    """What a string holds; what is filled in later stands as $X."""
    prefix, quote, text = match[1].lower(), match[2], match[3]
    if quote == "`":
        text = re.sub(r"\$\{[^}]*\}", "$X", text)
    elif "f" in prefix:
        text = re.sub(r"\{[^{}]*\}", "$X", text)
    if "r" in prefix:
        return text
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m[1], m[1]), text, flags=re.S)


def _arguments(code: str, start: int) -> tuple[list[str], bool, str]:
    """The strings a call starts with, whether they are a list, and the variable before them."""
    words: list[str] = []
    listed, depth, name = False, 1, ""
    at, end = start, min(len(code), start + 1500)
    while at < end and depth and len(words) < 60:
        if match := _STRING.match(code, at, end):
            words.append(_literal(match))
        elif words and (_OTHER_ARGUMENT.match(code, at, end)):
            break  # cwd=..., { stdio: ... }
        elif match := _NAME.match(code, at, end):
            name = name or (match[0] if depth == 1 and not words else "")
        elif match := _BLANK.match(code, at, end):
            pass
        else:
            char = code[at]
            listed = listed or char == "["
            depth += {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}.get(char, 0)
        at = match.end() if match else at + 1
    return words, listed, name


def _line(words: list[str], listed: bool) -> str:
    """The command that these arguments of a call are."""
    if len(words) == 1 or not listed and re.search(r"\s", words[0]):
        return words[0]
    return shlex.join(words).replace("'$X'", "$X")


def commands(code: str, program: str) -> list[str] | None:
    """The commands that are written out in the code's calls. None when there are too many
    calls to look at."""
    found: list[str] = []
    waiting = [code]
    calls = 0
    while waiting:
        code = waiting.pop()
        for match in _CALL.finditer(code):
            calls += 1
            if calls > MAX_CALLS:
                return None
            if not match[0].endswith("("):  # perl and ruby: system "git push"
                if text := _STRING.match(code, match.end(), match.end() + 1500):
                    found.append(_literal(text))
                continue
            words, listed, _ = _arguments(code, match.end())
            if words:
                found.append(_line(words, listed))
                if match[0].startswith(("exec(", "eval(")):  # exec("os.system(...)")
                    waiting.append(words[0])
        for match in _TEMPLATE.finditer(code):
            if text := _STRING.match(code, match.end(), match.end() + 1500):
                found.append(_literal(text))
        if program in BACKTICKS:
            found += [_literal(text) for text in _STRING.finditer(code) if text[2] == "`"]
            found += [match[2] or match[4] for match in _PERL.finditer(code)]
    return found


def hidden(code: str) -> list[str] | None:
    """The strings of code that runs a command from a variable, each as a command. None when
    the code runs none, and an empty list when nothing in it can be the command."""
    if len(code) > 20_000:
        return [] if _CALL.search(code) else None
    unsure = False
    for match in _CALL.finditer(code):
        if match["sure"]:
            words, _, name = _arguments(code, match.end())
            unsure = unsure or not words or bool(name)
            if (
                name
                and not words
                and not re.search(rf"\b{re.escape(name)}\s*(?:=|in\b)\s*[\[('\"`rbf]", code)
            ):
                return []
    if not unsure:
        return None
    lists = [
        _line([_literal(m) for m in found], True)
        for inside in re.findall(r"\[([^\[\]]*)\]", code)
        if (found := list(_STRING.finditer(inside)))
    ]
    return lists + [_literal(match) for match in _STRING.finditer(code)]


def sends(code: str) -> bool:
    return _SENDS.search(code) is not None


def changes_files(code: str) -> bool:
    return _CHANGES.search(code) is not None


# ---- files ------------------------------------------------------------------------------


def started(segment: Segment, program: str, args: list[str], behind: bool) -> tuple[str, str]:
    """The file that a command runs and what reads it ("" for a shell, "?" when only the file
    tells). `behind` is for a program that another one runs: `uv run x.py`."""
    name = re.sub(r"[\d.]+$", "", program)
    if program in ("source", "."):
        return (args[0], "") if args else ("", "")
    if program in READ_AS_SHELL:
        found, others = options(args, "oO", ("--rcfile", "--init-file"), leading=True)
        inline = any(option in ("-c", "-s") for option, _ in found)
        return ("", "") if inline or not others else (others[0], "")
    if name in ("deno", "bun"):
        args = args[1:] if args[:1] == ["run"] else args
        first = next((a for a in args if not a.startswith("-")), "")
        return (first, name) if CODE_FILE.search(first) else ("", "")
    if is_interpreter(program):
        name = {"pypy": "python", "py": "python", "nodejs": "node", "ts-node": "node"}.get(
            name, name
        )
        found, others = options(args, _VALUES.get(name, ""), _NODE_VALUES, leading=True)
        flags = {option for option, _ in found}
        inline = {"-c", "-m"} if name == "python" else {"-e", "-E", "-p", "--eval", "--print"}
        if flags & inline and name != "php" or not others or others[0] == "-":
            return "", ""
        return others[0], name
    same = (w for w in segment.words if program_name(w) == program)
    word = next(same, "")
    if "/" in word or behind and CODE_FILE.search(word):
        return word, "?"
    return "", ""


def language(path: str, text: str, reader: str) -> str:
    """The program that reads a file: its own choice for `./x`, else the one named."""
    if reader != "?":
        return reader
    if first := re.match(r"#!\s*(?:\S*/)?([\w.-]+)(?:[ \t]+(?:-S[ \t]+)?([\w.-]+))?", text):
        program = (first[2] if first[1] == "env" else first[1]) or ""
        program = re.sub(r"[\d.]+$", "", program)
        return "" if program in READ_AS_SHELL else program
    match = CODE_FILE.search(path)
    kinds = {"py": "python", "rb": "ruby", "pl": "perl", "php": "php"}
    return kinds.get(match[0][1:].lower(), "node") if match else ""


def read(path: Path) -> str:
    """The script's text, or "" when it is no text or too long."""
    try:
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            return ""
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "" if "\0" in text[:4000] else text


# ---- make -------------------------------------------------------------------------------


def makefile(args: list[str]) -> tuple[str, str, list[str]]:
    """The folder and the file that make reads, and the targets it is asked for."""
    found, words = options(args, "CfIjloW", ("--file", "--makefile", "--directory"))
    folder = next((v for name, v in found if name in ("-C", "--directory")), "")
    file = next((v for name, v in found if name in ("-f", "--file", "--makefile")), "")
    return folder, file, [word for word in words if "=" not in word]


def recipes(text: str, goals: list[str]) -> str:
    """The commands of these targets and of the ones they need, as a shell gets them."""
    text = re.sub(r"\\\n[ \t]*", " ", text)
    values: dict[str, str] = {}
    rules: dict[str, tuple[list[str], list[str]]] = {}
    current: list[str] = []
    first = ""
    for line in text.splitlines():
        if line.startswith("\t"):
            for target in current:
                rules[target][1].append(line.strip())
        elif match := re.match(r"\s*(?:export\s+)?([\w.-]+)\s*(?:::?|\?|\+)?=\s*(.*)", line):
            values[match[1]] = match[2].split(" #")[0].strip()
        elif match := re.match(r"([^\s#:=][^:=#]*?)\s*::?(?!=)([^;#]*)(?:;(.*))?", line):
            current = match[1].split()
            for target in current:
                needs, lines = rules.setdefault(target, ([], []))
                needs += match[2].replace("|", " ").split()
                lines += [match[3].strip()] if match[3] else []
                first = first or ("" if target.startswith(".") else target)
        elif line.strip() and not line.startswith("#"):
            current = []
    wanted, done, out = list(goals) or [first], set(), []
    while wanted:
        target = wanted.pop(0)
        if target in done:
            continue
        done.add(target)
        rule = rules.get(target) or next(
            (r for name, r in rules.items() if "%" in name and _stands_for(name, target)), None
        )
        if rule is not None:
            wanted += rule[0]
            out += [line.lstrip("@-+ ") for line in rule[1]]

    def value(match: re.Match[str]) -> str:
        return values.get(match[1] or match[2], "$X")

    code = "\n".join(out)
    for _ in range(3):
        code = re.sub(r"(?<!\$)\$(?:\((\w[\w.-]*)\)|\{(\w[\w.-]*)\})", value, code)
    code = re.sub(r"(?<!\$)\$\((?:[^()]|\([^()]*\))*\)", "$X", code)  # $(shell ...)
    return re.sub(r"(?<!\$)\$[@<^*?%+]", "$X", code).replace("$$", "$")


def _stands_for(pattern: str, target: str) -> bool:
    before, _, after = pattern.partition("%")
    return len(target) >= len(pattern) and target.startswith(before) and target.endswith(after)
