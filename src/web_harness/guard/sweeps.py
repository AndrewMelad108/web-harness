"""Commands that read every file of a folder, so also the secret ones that nobody named.

`grep -r KEY .` prints the lines of `.env`, and `tar czf a.tgz .` packs it. This module says
which folders such a command goes through and which files it leaves out; policy.py looks
whether a secret file is really among them.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from fnmatch import fnmatch

from .commands import Segment, is_long, options

GREPS = frozenset({"grep", "egrep", "fgrep", "zgrep", "rgrep", "ggrep"})
# Programs that show, copy or send what is in the files they are given.
READERS = GREPS | {
    "cat", "tac", "nl", "head", "tail", "less", "more", "bat", "batcat", "rg", "ag", "ack",
    "sed", "gsed", "awk", "gawk", "cut", "sort", "strings", "xxd", "od", "hexdump", "base64",
    "base32", "paste", "fold", "jq", "yq", "cp", "rsync", "scp", "curl", "tar", "zip", "gzip",
    "dd", "tee", "diff",
}  # fmt: skip


@dataclass(frozen=True)
class Sweep:
    roots: list[str]
    reaches: Callable[[str], bool]  # the path below the root, with forward slashes
    leave_out: str  # how this program leaves a file out: --exclude='{}'
    honours_gitignore: bool = False


def _any(name: str, patterns: Iterable[str]) -> bool:
    base = name.rsplit("/", 1)[-1]
    return any(fnmatch(base, p) or fnmatch(name, p.removeprefix("./")) for p in patterns)


def _folders(name: str, patterns: Iterable[str]) -> bool:
    """Whether one of the folders above the file is left out."""
    parents = name.split("/")[:-1]
    return any(fnmatch(parent, p.strip("/")) for p in patterns for parent in parents)


def _has(found: list[tuple[str, str]], short: str, *long: str) -> bool:
    """Whether one of these options is there: a letter of `short`, or a long one, also when it
    is not written to its end."""
    return any(name[1:] in short or is_long(name, *long) for name, _ in found)


def _reaches(
    without: list[str], only: Iterable[str] = (), folders: Iterable[str] = ()
) -> Callable[[str], bool]:
    """Whether a file is read: `only` these names, not `without`, not below `folders`."""
    return lambda name: (
        (not only or _any(name, only)) and not _any(name, without) and not _folders(name, folders)
    )


def _given(found: list[tuple[str, str]], *names: str) -> list[str]:
    """The values of these options."""
    return [value for name, value in found if name in names]


def _grep(args: list[str], program: str) -> Sweep | None:
    long = ("--include", "--exclude", "--exclude-dir", "--regexp", "--file", "--max-count",
            "--after-context", "--before-context", "--context", "--directories")  # fmt: skip
    found, others = options(args, "ABCDdefm", long)
    names = {name for name, _ in found}
    folders = [v for name, v in found if name == "-d" or is_long(name, "--directories")]
    if not (
        program == "rgrep"
        or "recurse" in folders
        or _has(found, "rR", "--recursive", "--dereference-recursive")
    ):
        return None
    given = names & {"-e", "-f", "--regexp", "--file"}
    without, only = _given(found, "--exclude"), _given(found, "--include")
    return Sweep(
        (others if given else others[1:]) or ["."],
        _reaches(without, only, _given(found, "--exclude-dir")),
        "--exclude='{}'",
    )


def _ripgrep(args: list[str]) -> Sweep | None:
    long = ("--glob", "--iglob", "--type", "--type-not", "--regexp", "--file", "--max-count",
            "--max-depth", "--context", "--after-context", "--before-context", "--threads",
            "--replace", "--sort", "--sortr", "--color", "--colors", "--engine")  # fmt: skip
    found, others = options(args, "ABCEMTdefgjmrt", long)
    names = [name for name, _ in found]
    globs = _given(found, "-g", "--glob", "--iglob")
    without = [g[1:].strip("/") for g in globs if g.startswith("!")]
    only = [g.lstrip("/") for g in globs if not g.startswith("!")]
    loose = names.count("-u") + names.count("--unrestricted")
    hidden = loose > 1 or bool({"-.", "--hidden"} & set(names))
    if "--files" in names or not only and (not hidden or {"-t", "--type"} & set(names)):
        return None
    given = {"-e", "-f", "--regexp", "--file"} & set(names)
    every = loose > 0 or any(name.startswith("--no-ignore") for name in names)
    return Sweep(
        (others if given else others[1:]) or ["."],
        _reaches(without, only, without),
        "-g '!{}'",
        honours_gitignore=not every and not only,
    )


def _find(args: list[str], after: list[Segment]) -> Sweep | None:
    """Only when a program gets the files it finds, and shows them."""
    if not any(
        segment.program in READERS and any(getattr(a, "open", False) for a in segment.args)
        for segment in after
    ):
        return None
    start = next((i for i, a in enumerate(args) if re.match(r"-[a-zA-Z]|[(!]", a)), len(args))
    only: list[str] = []
    without: list[str] = []
    rest = args[start:]
    for index, arg in enumerate(rest[:-1]):
        if arg not in ("-name", "-iname", "-path", "-ipath", "-wholename"):
            continue
        negated = rest[index - 1 : index] in (["!"], ["-not"])
        pruned = "-prune" in rest[index + 2 : index + 4]
        (without if negated or pruned else only).append(rest[index + 1])
    return Sweep(
        args[:start] or ["."],
        _reaches(without, only, without),
        "-not -name '{}'",
    )


def _tar(args: list[str]) -> Sweep | None:
    if args and not args[0].startswith("-"):
        args = ["-" + args[0], *args[1:]]
    # `tar -czf a.tgz`: the letters stand together, and only the last one takes the value.
    long = ("--file", "--directory", "--exclude", "--exclude-from", "--files-from")
    found, others = options(args, "fCXTbI", long)
    names = {name for name, _ in found}
    if not _has(found, "cru", "--create", "--append", "--update"):
        return None
    folder = next(iter(_given(found, "-C", "--directory")), "")
    without = _given(found, "--exclude")
    roots = [f"{folder}/{other}" if folder else other for other in others]
    return Sweep(
        roots,
        _reaches(without, folders=without),
        "--exclude='{}'",
        honours_gitignore="--exclude-vcs-ignores" in names,
    )


def _zip_without(args: list[str]) -> tuple[list[str], list[str]]:
    """(the names after -x, the other words). The list ends at `@` or at the next option."""
    without: list[str] = []
    others: list[str] = []
    listing = False
    for arg in args:
        if arg in ("-x", "--exclude"):
            listing = True
        elif listing and arg == "@":
            listing = False
        elif listing and not arg.startswith("-"):
            without.append(arg)
        else:
            listing = False
            others.append(arg)
    return without, others


def _zip(args: list[str]) -> Sweep | None:
    without, rest = _zip_without(args)
    found, others = options(rest, "tnbP")
    if not _has(found, "r", "--recurse-paths"):
        return None
    # zip compares the whole path: `.env` is not `web/.env`, and a `*` also stands for folders.
    sure = [p for p in without if p.startswith("*")]
    return Sweep(others[1:], lambda name: not any(fnmatch(name, p) for p in sure), "-x '*{}'")


def _copy(program: str, args: list[str]) -> Sweep | None:
    long = ("--exclude", "--include", "--target-directory", "--exclude-from")
    found, others = options(args, "efBMT" if program == "rsync" else "tS", long)
    names = {name for name, _ in found}
    if not _has(found, "rRa", "--recursive", "--archive"):
        return None
    into = names & {"-t", "--target-directory"}
    without = _given(found, "--exclude")
    return Sweep(
        others if into else others[:-1],
        _reaches(without, folders=without),
        "--exclude='{}'" if program == "rsync" else "",
    )


def left_out(segment: Segment) -> list[str]:
    """The words that name what the command does not read: --exclude=.env"""
    program, words = segment.program, segment.words
    if program == "zip":
        return _zip_without(segment.args)[0]
    if program not in GREPS | {"rg", "find", "tar", "rsync"}:
        return []
    found = []
    for index, word in enumerate(words):
        if word == "--":
            break
        before = words[index - 1] if index else ""
        if program == "find":
            negated = words[max(0, index - 2) : max(0, index - 1)] in (["!"], ["-not"])
            taken = negated and before in ("-name", "-iname")
        elif program == "rg":
            taken = word.startswith(("!", "-g!", "--glob=!")) and (
                before in ("-g", "--glob") or word.startswith("-")
            )
        else:
            taken = word.startswith(("--exclude=", "--exclude-dir=")) or (
                before in ("--exclude", "--exclude-dir")
            )
        if taken:
            found.append(word)
    return found


def sweeps(segments: list[Segment]) -> Iterator[Sweep]:
    for index, segment in enumerate(segments):
        program, args = segment.program, segment.args
        found = None
        if program in GREPS:
            found = _grep(args, program)
        elif program == "rg":
            found = _ripgrep(args)
        elif program == "find":
            found = _find(args, segments[index + 1 :])
        elif program == "tar":
            found = _tar(args)
        elif program == "zip":
            found = _zip(args)
        elif program in ("cp", "rsync"):
            found = _copy(program, args)
        if found is not None:
            yield found
