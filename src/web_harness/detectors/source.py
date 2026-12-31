"""The code of a file, without what only talks about code.

A comment, a docstring or an import names many functions and calls none of them. This blanks
them and keeps the numbers of the lines, so that a detector can look at one line and know that it
is code. It reads the marks of a text, not its grammar: half a file works too.
"""

from __future__ import annotations

import ast
import re
import warnings

_QUOTED = r"\"[^\"\\\n]*(?:\\.[^\"\\\n]*)*\"|'[^'\\\n]*(?:\\.[^'\\\n]*)*'"
_PYTHON = re.compile(rf"#[^\n]*|(?:\b[rbuRBU]{{1,2}})?(\"\"\"|''')[\s\S]*?(?:\1|\Z)|{_QUOTED}")
_SCRIPT = re.compile(
    rf"/\*[\s\S]*?(?:\*/|\Z)|(?<!:)//[^\n]*|<!--[\s\S]*?(?:-->|\Z)|{_QUOTED}|"
    r"`[^`\\]*(?:\\[\s\S][^`\\]*)*`"
)
_IMPORTS = re.compile(
    r"^[ \t]*(?:"
    r"(?:import|export)\b(?:\s+type\b)?[^;'\"()=]*?\bfrom\s*(['\"])[^'\"\n]*\1;?|"
    r"from\s+[\w.]+\s+import\s*(?:\([^)]*\)|[^\n]*)|"
    r"import\s[^\n(]*$|"
    r"(?:const|let|var)\s*(?:\{[^}]*\}|\w+)\s*=\s*require\([^)\n]*\)[^\n]*)",
    re.M,
)


def python_tree(text: str) -> ast.Module | None:
    """What a Python file says, or None when it does not parse. An old escape in it, like
    "\\d", is not our business: Python would write a warning about it into the user's terminal."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            return ast.parse(text)
        except (SyntaxError, ValueError, RecursionError):
            return None


def _blank(text: str) -> str:
    return "\n" * text.count("\n")


def _docstring(match: re.Match[str]) -> bool:
    """Whether a long string stands alone, and is not a value like the SQL in a call."""
    text, start = match.string, match.start()
    line = text.rfind("\n", 0, start) + 1
    if text[line:start].strip():
        return False
    before = text[max(0, line - 200) : line].rstrip()
    return not before or before[-1] not in "([{,=+%\\"


def _python(match: re.Match[str]) -> str:
    text = match[0]
    if text.startswith("#") or (match[1] and _docstring(match)):
        return _blank(text)
    return text


def _script(match: re.Match[str]) -> str:
    text = match[0]
    return _blank(text) if text.startswith(("/*", "//", "<!--")) else text


def code_lines(text: str, suffix: str, *, imports: bool = False) -> list[str]:
    """The lines of a file with the comments and docstrings blanked, and the imports too unless
    they are asked for. The first line has the index 0."""
    text = _PYTHON.sub(_python, text) if suffix == ".py" else _SCRIPT.sub(_script, text)
    if not imports:
        text = _IMPORTS.sub(lambda match: _blank(match[0]), text)
    return text.split("\n")
