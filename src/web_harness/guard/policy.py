"""The guard policy: what an agent may read, edit and run.

Three answers: ALLOW, ASK (needs your one-time approval) and DENY (never through an
agent). The same policy serves every CLI; hook.py translates it to each protocol.
"""

from __future__ import annotations

import glob
import os
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from enum import StrEnum
from functools import cached_property
from pathlib import Path
from typing import Any

from ..config.schema import DEFAULT_GENERATED, DEFAULT_PROTECTED, DEFAULT_SECRETS, LOCK_FILES
from ..generated import file_says_generated
from ..map_lookups import LOOKUPS as MAP_LOOKUPS
from ..paths import PROJECT_DIRNAME
from . import bodies, outside, sweeps
from .commands import (
    NOWHERE,
    UNKNOWN,
    ParsedCommand,
    Segment,
    Word,
    braces,
    is_interpreter,
    is_long,
    options,
    parse,
    part,
    quoted,
)
from .globs import matches, normalize, secret_rule

# The tester changes no file: it only uses the browser, in a browser test you approved.
READ_ONLY_ROLES = frozenset({"planner", "qa", "tester"})
SUBAGENT_ROLES = frozenset({"planner", "implementer", "qa", "tester"})

# Files that configure the agents and their hooks. An agent that edits these could
# switch the guard off, so they are managed only by `web-harness rules sync`.
GUARD_FILES = (
    ".claude/settings.json",
    ".claude/settings.local.json",
    ".claude/hooks/**",
    ".codex/**",
    ".agents/hooks.json",
    ".agents/settings.json",
    ".gemini/**",
    ".mcp.json",
    ".agents/mcp_config.json",
    ".agents/skills/**",
    ".claude/skills/**",
    "skills-lock.json",
)

# Secrets that live outside the project, relative to the home folder.
HOME_SECRETS = (
    ".ssh/**",
    ".aws/**",
    ".gnupg/**",
    ".netrc",
    ".npmrc",
    ".pypirc",
    ".docker/config.json",
    ".kube/config",
    ".config/gh/**",
    ".config/gcloud/**",
    ".claude/.credentials.json",
    ".codex/auth.json",
    ".gemini/oauth_creds.json",
    ".gemini/**/credentials*",
    ".web-harness/**",
    # The agent CLIs' own settings can hold MCP secrets in plain text.
    ".claude.json",
    ".codex/config.toml",
    ".gemini/config/mcp_config.json",
    "Library/Keychains/**",
    # Databases, and the command line tools of hosting services.
    ".pgpass",
    ".my.cnf",
    ".git-credentials",
    ".yarnrc.yml",
    ".vercel/**",
    ".netlify/**",
    ".wrangler/config/**",
    ".fly/**",
    ".supabase/access-token",
    ".local/share/com.vercel.cli/**",
    ".config/netlify/**",
    ".config/.wrangler/**",
    ".config/configstore/**",
    "Library/Application Support/com.vercel.cli/**",
    "Library/Preferences/netlify/**",
    # Your browsers' own profiles: cookies, sign-ins and saved passwords.
    ".config/google-chrome/**",
    ".config/chromium/**",
    ".config/microsoft-edge/**",
    ".config/BraveSoftware/**",
    ".mozilla/**",
    "Library/Application Support/Google/Chrome/**",
    "Library/Application Support/Microsoft Edge/**",
    "Library/Application Support/Firefox/**",
    "AppData/Local/Google/Chrome/User Data/**",
    "AppData/Local/Microsoft/Edge/User Data/**",
)

# Commands that change your repository's history or throw away work: never by an agent.
GIT_DENY = {
    "commit": "Agents never commit. The harness commits after you approve the change.",
    "rebase": "Rewriting history is yours to do.",
    "merge": "Merging is yours to do.",
    "pull": "Pulling merges into your branch; that is yours to do.",
    "reset": "Reset can throw away work.",
    "clean": "Clean deletes untracked files for good.",
    "stash": "Stash moves your uncommitted work away.",
    "checkout": "Checkout can switch branches or throw away changes.",
    "switch": "Switching branches is yours to do.",
    "restore": "Restore throws away changes. Ask for a rollback instead.",
    "tag": "Tags are yours to create.",
    "filter-branch": "Rewriting history is yours to do.",
    "filter-repo": "Rewriting history is yours to do.",
    "update-ref": "Changing refs directly is not allowed.",
    "cherry-pick": "Cherry-picking changes your branch; that is yours to do.",
    "revert": "Reverting creates commits; that is yours to do.",
    "am": "Applying mail patches creates commits.",
    "apply": "Use your edit tools, so every change goes through the guard.",
    "worktree": "Worktrees are managed by you.",
    "submodule": "Submodule changes are yours to do.",
}
GIT_READ = frozenset(
    {
        "status", "diff", "log", "show", "blame", "annotate", "ls-files", "ls-tree", "ls-remote",
        "grep", "rev-parse", "rev-list", "name-rev", "merge-base", "describe", "shortlog",
        "whatchanged", "cat-file", "for-each-ref", "show-ref", "show-branch", "diff-tree",
        "diff-index", "diff-files", "range-diff", "cherry", "count-objects", "check-ignore",
        "check-attr", "check-ref-format", "hash-object", "verify-commit", "verify-tag", "fsck",
        "var", "fetch", "help", "version", "add", "rm", "mv", "branch", "remote", "config",
        "reflog", "symbolic-ref",
    }
)  # fmt: skip
# Settings that `git -c` may change: they only change how the output looks.
GIT_SAFE_SETTING = re.compile(
    r"^(?:color\.|column\.|advice\.|log\.|diff\.(?:renames|algorithm|context|noprefix)=|"
    r"core\.(?:quotepath|whitespace|autocrlf)=|core\.pager=(?:cat|less)?$)",
    re.IGNORECASE,
)
GIT_SAFE_VARIABLE = re.compile(
    r"^GIT_(?:PAGER=(?:cat|less)?$|TERMINAL_PROMPT=|OPTIONAL_LOCKS=|PS1_)"
)
# program -> its short options that take a value, for the programs that write the files
# named on their command line.
WRITERS = {
    "tee": "", "cp": "tS", "mv": "tS", "ln": "tS", "install": "mogtS", "rsync": "efBMT",
    "truncate": "sr", "touch": "drt",
}  # fmt: skip
# The same for the programs that change a file in place, with an option for it.
IN_PLACE = {
    "sed": "efl", "gsed": "efl", "perl": "eEMmIxCDF", "ruby": "eIrECFxKTW", "awk": "FvfieE",
    "gawk": "FvfieE",
}  # fmt: skip
REMOVERS = {"rm", "unlink", "shred"}
# `cp .env.example .env`: the names of both files, and the options that change nothing about it.
AN_EXAMPLE = re.compile(
    r"(?:^|/)\.env[\w.-]*[._-](?:example|sample|template|dist|defaults?)$", re.I
)
AN_ENV_FILE = re.compile(r"(?:^|/)(?:\.env(?:\.[\w-]+)*|\.dev\.vars)$")
NO_CLOBBER = frozenset({"-n", "--no-clobber"})
DISK_TOOLS = frozenset(
    {"mkfs", "diskutil", "fdisk", "format", "sfdisk", "cfdisk", "gdisk", "sgdisk", "parted",
     "wipefs", "mkswap", "blkdiscard"}
)  # fmt: skip
CURL_VALUES = "AbcCdDeEFhHKmoPQrtTuUwxXyYz"
WGET_VALUES = "aADeiIlooOPQRtTUwXB"
# Long options (or the start of them) with which curl and wget send something.
SENDS = (
    "--data", "--json", "--form", "--upload-file", "--post-data", "--post-file", "--body-data",
    "--body-file", "--quote", "--config", "--execute",
)  # fmt: skip
SAVES = ("--output", "--output-document", "--output-file", "--append-output", "--dump-header",
         "--cookie-jar", "--save-cookies", "--trace", "--trace-ascii", "--stderr")  # fmt: skip
SAVES_INTO = ("--output-dir", "--directory-prefix")
# Parts of a file's name that only the shell picks: they lead to no other folder.
OWN_NUMBER = re.compile(r"\$(?:\$|(?:RANDOM|SECONDS|PPID|UID|EUID)\b)")
GH_API_SAFE = frozenset(
    {"-X", "--method", "-H", "--header", "-q", "--jq", "-t", "--template", "-p", "--preview",
     "-i", "--include", "--cache", "--hostname", "--paginate", "--slurp", "--silent", "--verbose"}
)  # fmt: skip
# npm commands that change what is published, your account, or package.json itself.
NPM_ASK = frozenset(
    {"unpublish", "deprecate", "dist-tag", "owner", "access", "token", "login", "adduser",
     "logout", "version", "pkg", "link", "ln"}
)  # fmt: skip
NPM_ADD = re.compile(r"^(?:add|i|in|ins|inst|insta|instal|install|isnta?l*|it|install-test)$")
# A variable whose name says that it holds a secret.
SECRET_VARIABLE = re.compile(
    r"\$\w*(?:SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIALS|(?:API|PRIVATE|ACCESS|SECRET|SERVICE_ROLE)"
    r"_?KEY|DATABASE_URL)\b",
    re.IGNORECASE,
)
# Folders in which no secret of the project stands, and that take long to go through.
NOT_SEARCHED = frozenset(
    {"node_modules", ".git", ".venv", "venv", "__pycache__", ".next", ".nuxt", ".turbo", "dist",
     "build", "coverage", ".mypy_cache", ".ruff_cache", ".pytest_cache", PROJECT_DIRNAME}
)  # fmt: skip
MOST_FOLDERS = 5000  # that the guard looks into for secret files
# `web-harness map` actions that change the project's settings or install software.
MAP_ASK = {
    "on": "Turning on the code map changes the project's settings (it is built on this "
    "computer, from the code only).",
    "off": "Turning off the code map changes the project's settings.",
    "install": "Installing Graphify (the code map) installs software on this computer.",
}
# Graphify commands that only read its map; the others change its setup, write files, or
# can send files to an AI service.
GRAPHIFY_READ = frozenset({*MAP_LOOKUPS, "god-nodes", "cycles", "help"})
# Every `web-harness <command>`; a test compares it with the CLI. Another word is a service.
HARNESS_COMMANDS = frozenset(
    {"", "setup", "doctor", "detect", "scan", "architecture", "arch", "models", "skills", "mcp",
     "account", "profiles", "providers", "claude", "codex", "agy", "connect", "ui", "connections",
     "tickets", "board", "test-accounts", "test-account", "e2e", "preview", "metrics", "scenarios",
     "problems", "lessons", "eval", "map", "lsp", "check", "task", "approve", "guard", "rules",
     "config", "debug", "coexist", "uninstall", "git-credential"}
)  # fmt: skip
HARNESS_VALUES = frozenset(
    {"--about", "--base", "--budget", "--by", "--card", "--column", "--commits", "--custom",
     "--days", "--depth", "--dir", "--email", "--env", "--format", "--from", "--header", "--host",
     "--key", "--language", "--last", "--login", "--message", "--name", "--native", "--note",
     "--notes", "--on-dirty", "--out", "--port", "--pr", "--profile", "--provider", "--reason",
     "--repeat", "--request", "--run", "--scope", "--secret-env", "--server", "--setup", "--size",
     "--ssh-key", "--task", "--title", "--to", "--tool", "--type", "--url", "--username",
     "--variant", "--viewport", "--wait"}
)  # fmt: skip
INSTALLERS = {"pipx": {"install", "reinstall", "upgrade", "inject", "uninstall"}}
INSTALLERS["brew"] = {"install", "reinstall", "upgrade", "uninstall", "tap"}


class Verdict(StrEnum):
    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


@dataclass
class Decision:
    verdict: Verdict
    reason: str = ""
    approval_kind: str | None = None
    approval_action: str | None = None

    @property
    def allowed(self) -> bool:
        return self.verdict == Verdict.ALLOW


@dataclass
class _Run:
    """What one command starts, while the guard follows it from script to script."""

    raw: str
    # The files that the command itself writes, and how many times.
    written: Counter[str] = field(default_factory=Counter)
    # What its here documents put in them, one text for each.
    documents: dict[str, list[str]] = field(default_factory=dict)
    printed: str | None = ""  # what echo writes in them, or None when another program does
    seen: set[str] = field(default_factory=set)
    read: list[str] = field(default_factory=list)  # the scripts, for the approval


ALLOW = Decision(Verdict.ALLOW)


def _deny(reason: str) -> Decision:
    return Decision(Verdict.DENY, reason)


def _ask(reason: str, kind: str, action: str) -> Decision:
    return Decision(Verdict.ASK, reason, kind, action)


def _strongest(decisions: list[Decision]) -> Decision:
    for verdict in (Verdict.DENY, Verdict.ASK):
        for decision in decisions:
            if decision.verdict == verdict:
                return decision
    return ALLOW


# Harness commands that only the user may decide, so the guard asks them first.
RULE_CHANGES = {("config", "set"), ("rules", "add"), ("lessons", "add"), ("lessons", "keep")}
HARNESS_ASK = {
    "push": "Pushing needs your approval.",
    "close": "Committing needs your approval.",
    "rollback": "Rolling back undoes the agents' changes. It needs your approval.",
    "waive": "Accepting a failed check or review needs your approval.",
    "budget": "Raising the token budget needs your approval.",
    "browser-test": "An agent will use your app in a private browser (clicks, typing, pictures).",
}


def _is_open(word: str) -> bool:
    """Whether part of the word is only known when the command runs."""
    return getattr(word, "open", False)


def _inside(folder: str, name: str) -> Word:
    """A file in a folder, as unsure as the two of them."""
    alone = not folder or Path(os.path.expanduser(name)).is_absolute()
    path = Word(name if alone else f"{folder}/{name}")
    path.open = _is_open(folder) or _is_open(name)
    path.glob = any(getattr(word, "glob", False) for word in (folder, name))
    return path


def _pieces(word: str) -> list[str]:
    """What in a word can be a path: --file=.env, -d@.env, HEAD:.env, -f.env."""
    found = [word, *re.split(r"[=@:]", word)]
    if re.match(r"-[^-]", word):
        found += [word[index:].lstrip("@=") for index in range(2, min(len(word), 6))]
    return [piece for piece in dict.fromkeys(found) if piece and not piece.startswith("-")]


class Policy:
    def __init__(
        self,
        root: Path,
        cfg: dict[str, Any] | None = None,
        role: str = "lead",
        task: str | None = None,
        folder: Path | None = None,
    ) -> None:
        cfg = cfg or {}
        paths = cfg.get("paths", {})
        self.root = root.resolve()
        self._below = str(self.root).rstrip(os.sep) + os.sep  # how a path in it begins
        self.role = role
        self.task = task  # the task a team agent works on (WEB_HARNESS_TASK)
        self.secrets = list(paths.get("secrets", DEFAULT_SECRETS))
        self.protected = list(paths.get("protected", DEFAULT_PROTECTED))
        self.generated = list(paths.get("generated", DEFAULT_GENERATED))
        self.home = Path.home().resolve()
        self.folder = folder.resolve() if folder else self.root  # where commands start
        connections = cfg.get("connections", {})
        self.connections = list(connections) if isinstance(connections, dict) else []
        ticket_cfg = cfg.get("tickets", {})
        server = ticket_cfg.get("server") if isinstance(ticket_cfg, dict) else ""
        if isinstance(server, str) and server:
            # Changes to tickets ask, whoever added the server. Claude Code writes a name
            # like "my.tracker" as "my_tracker" in its tool names.
            self.connections += [server, re.sub(r"[^A-Za-z0-9_-]", "_", server)]

    @cached_property
    def temp(self) -> Path:
        import tempfile  # here: most tool calls never need it

        return Path(tempfile.gettempdir()).resolve()

    @cached_property
    def packages(self) -> list[Any]:
        """The project's JavaScript packages, read once per tool call."""
        from ..platforms.js import project as js_project

        project = js_project.load(self.root)
        return project.packages if project else []

    # ---- paths -------------------------------------------------------------------------

    def _absolute(self, path: str) -> Path:
        expanded = os.path.expanduser(normalize(path))
        candidate = Path(expanded)
        if not candidate.is_absolute():
            candidate = self.root / candidate
        try:
            return candidate.resolve()
        except (OSError, ValueError):
            return candidate

    def relative(self, path: str) -> str | None:
        """Path relative to the project with forward slashes, or None if outside it."""
        absolute = self._absolute(path)
        if (text := str(absolute)).startswith(self._below):  # quicker than relative_to
            return text[len(self._below) :].replace(os.sep, "/")
        try:
            return absolute.relative_to(self.root).as_posix()
        except ValueError:
            return None

    def _home_secret(self, path: str) -> str | None:
        absolute = self._absolute(path)
        try:
            rel = absolute.relative_to(self.home).as_posix()
        except ValueError:
            return None
        return matches(rel, HOME_SECRETS) or matches(rel + "/", HOME_SECRETS)

    def _in_temp(self, path: str) -> bool:
        absolute = self._absolute(path)
        return absolute == self.temp or self.temp in absolute.parents

    def _secret(self, path: str) -> str | None:
        """Why this path is a secret that no agent reads, or None."""
        rel = self.relative(path)
        if rel is None:
            if (rule := self._home_secret(path)) is not None:
                return f"{path} holds credentials ({rule}). Agents never read secrets."
            if re.match(r"^(?:[A-Za-z]:)?/proc/(?:.+/)?environ$", normalize(path)):
                return f"{path} shows a program's secrets. Agents never read secrets."
            return None
        rule = secret_rule(rel, self.secrets) or matches(rel + "/", self.secrets)
        if rule is not None:
            return f"{rel} is a secret file ({rule}). Agents never read secrets."
        return None

    def check_read(self, path: str) -> Decision:
        if (reason := self._secret(path)) is not None:
            return _deny(reason)
        rel = self.relative(path)
        if (
            rel is not None
            and self.role in SUBAGENT_ROLES
            and rel.startswith(f"{PROJECT_DIRNAME}/")
            and not rel.startswith(f"{PROJECT_DIRNAME}/runs/")
        ):
            return _deny("The harness folder is private to the harness.")
        return ALLOW

    def _not_yours(self, rel: str) -> str | None:
        """Why no agent changes this file, whatever changes it: git's and the guard's own."""
        if rel == ".git" or rel.startswith(".git/"):
            return "Git's own files are never edited by agents."
        if rel == PROJECT_DIRNAME or rel.startswith(f"{PROJECT_DIRNAME}/"):
            return "The harness folder is managed by the harness only."
        if (rule := matches(rel, GUARD_FILES)) is not None:
            return f"{rel} configures the agents and their guard ({rule})."
        if any(name.startswith(rel + "/") for name in GUARD_FILES):
            return f"{rel} holds files that configure the agents and their guard."
        return None

    def check_edit(self, path: str, gone: bool = False) -> Decision:
        """Whether an agent may change this file; with `gone`, whether it may delete it."""
        rel = self.relative(path)
        if rel is None:
            if self._in_temp(path):
                return ALLOW
            return _deny(f"{path} is outside the project. Agents only change project files.")
        if (rule := secret_rule(rel, self.secrets)) is not None:
            return _deny(f"{rel} is a secret file ({rule}). Agents never touch secrets.")
        if (reason := self._not_yours(rel)) is not None:
            return _deny(reason)
        if self.role in READ_ONLY_ROLES:
            return _deny(f"The {self.role} role is read-only.")
        rule = matches(rel, self.generated)
        if rule is not None and not (gone and self._is_left_over(rel)):
            return _deny(f"{rel} is generated ({rule}). Change the source it is built from.")
        if matches(rel, LOCK_FILES):  # a hand edit breaks or poisons them
            return _deny(
                f"{rel} is written by the package manager. Change the manifest, and the "
                "install updates it."
            )
        if (rule := matches(rel, self.protected)) is not None:
            return _ask(f"{rel} is a protected file ({rule}).", "edit", rel)
        if file_says_generated(self.root / rel):
            why = "says in its first lines that a program writes it. Change what it is made from."
            return _ask(f"{rel} {why}", "edit", rel)
        return ALLOW

    # ---- commands ----------------------------------------------------------------------

    def check_command(self, command: str) -> Decision:
        parsed = parse(command)
        folders, lost = self._folders(parsed.segments)
        words = self._named(parsed)
        made = [] if lost else self._made_from_example(parsed, folders)
        for word in made:
            words.remove(word)
        read = self._read_words(words, folders)
        if read is not None:
            return read
        segments = [layer for segment in parsed.segments for layer in self._layers(segment)]
        programs = [segment.program for segment in segments]
        if any(p in ("curl", "wget") for p in programs) and any(
            is_interpreter(p) for p in programs[1:]
        ):
            return _deny("Piping a download into an interpreter is not allowed.")
        decisions: list[Decision] = []
        written: list[str] = list(parsed.redirect_targets)
        deleted: list[str] = []
        for segment in segments:
            decisions.append(self._segment(segment, command))
            (deleted if segment.program in REMOVERS else written).extend(self._written(segment))
        for target in written:
            if target in made:
                made.remove(target)
                decisions.append(self._from_example(target, command))
            else:
                decisions += self._writes(target, folders, lost, command)
        for target in deleted:
            decisions += self._writes(target, folders, lost, command, gone=True)
        decisions += self._swept(segments, folders)
        run = self._run(parsed, segments, [*written, *deleted], folders, command)
        decisions += self._inline(parsed, folders, run)
        for segment in segments:
            decisions += self._started(segment, folders, run)
        if parsed.unclear:
            why = f"The guard cannot tell what this command runs: {parsed.unclear}."
            decisions.append(_ask(why, "command", command))
        decision = _strongest(decisions)
        if decision.verdict == Verdict.ASK:
            # Bind the approval to the whole command, not only the risky part.
            # The scripts it starts count too: an edit after the approval ends it.
            decision.approval_kind = "command"
            decision.approval_action = " # ".join([command, *run.read])
        return decision

    def check_text(self, text: str, command: bool) -> Decision:
        """Any text that a tool is given, whatever the tool: it may name no secret file, also
        not in the middle of a word."""
        for part_ in self._named(parse(text)) if command else [text]:
            for word in re.split(r"[\s\"'=,:;()\[\]{}<>|&]+", part_):
                rel = self.relative(word) if 3 <= len(word) <= 300 else None
                if rel is not None and secret_rule(rel, self.secrets):
                    return _deny(f"{rel} is a secret file. Agents never touch it.")
        return ALLOW

    def _named(self, parsed: ParsedCommand) -> list[str]:
        """The words of a command, without what it leaves out: --exclude=.env reads no .env"""
        words = list(parsed.all_words)
        for segment in parsed.segments:
            for word in sweeps.left_out(segment):
                words.remove(word)
        return words

    # ---- what a command starts ------------------------------------------------------------

    def _run(
        self,
        parsed: ParsedCommand,
        segments: list[Segment],
        written: list[str],
        folders: list[Path],
        raw: str,
    ) -> _Run:
        """What the command writes before it may run it: `cat > x.sh <<EOF ...; bash x.sh`."""
        run = _Run(raw)
        if not written:
            return run
        known = [word for word in written if not _is_open(word)]
        for word in known:
            run.written.update({name for f in folders for name in self._names(f, word)})
        for word, text in parsed.documents:
            for folder in folders:
                run.documents.setdefault(self._at(folder, word), []).append(text)
        quiet = {"echo", "printf", "chmod", "mkdir", "cd", "cat", "rm", "", "set", "touch"}
        printing = [segment for segment in segments if segment.program in ("echo", "printf")]
        others = {segment.program for segment in segments} - quiet
        copies = any(  # what is in another file
            segment.program == "cat" and any(not arg.startswith("-") for arg in segment.args)
            for segment in segments
        )
        if not copies and all(
            p in ("source", "make") or is_interpreter(p) or "." in p for p in others
        ):
            run.printed = "\n".join(arg for segment in printing for arg in segment.args)
        else:
            run.printed = None
        return run

    def _inline(self, parsed: ParsedCommand, folders: list[Path], run: _Run) -> list[Decision]:
        """Code on the command line: python3 -c, node -e, a here document."""
        decisions = []
        for program, code in dict.fromkeys(parsed.inline):
            written_out = bodies.commands(code, program)
            strings = bodies.hidden(code) if written_out is not None else []
            found = [*(written_out or []), *(strings or [])]
            if strings is not None and not strings:
                why = f"Which command this {program} code runs is only known when it runs."
                decisions.append(_ask(why, "command", run.raw))
            body = bodies.Body(f"This {program} code", "")
            for text in dict.fromkeys(found):
                decisions += self._judged(parse(text), body, folders, run, 1)
            if bodies.sends(code):
                decisions.append(_ask("This code sends data to a server.", "command", run.raw))
            if bodies.changes_files(code):
                for word in quoted(code):
                    for name in {self._at(folder, word) for folder in folders}:
                        rel = self.relative(name)
                        if rel not in (None, ".") and (why := self._not_yours(rel)):
                            decisions.append(_deny(why))
        return decisions

    def _started(
        self, segment: Segment, folders: list[Path], run: _Run, depth: int = 0
    ) -> list[Decision]:
        """What the policy says about the scripts that a command starts."""
        if depth > 5 or len(run.seen) >= bodies.MAX_BODIES:
            return []
        decisions = []
        for body in self._bodies(segment, folders, run):
            key = f"{body.name}\0{body.text}"
            if key in run.seen:
                continue
            run.seen.add(key)
            if body.text == UNKNOWN:
                why = f"The command writes {body.name} and runs it, and the guard cannot read it."
                decisions.append(
                    _ask(f"{why} Write it with your edit tools first.", "command", run.raw)
                )
                continue
            if not body.code:
                decisions += self._judged(parse(body.text), body, folders, run, depth + 1)
                continue
            for text in dict.fromkeys(bodies.commands(body.text, body.code) or []):
                found = self._judged(parse(text), body, folders, run, depth + 1)
                # Code may do this in a folder of its own, for a test: you decide.
                decisions += [replace(d, verdict=Verdict.ASK) if d.reason else d for d in found]
        return decisions

    def _bodies(self, segment: Segment, folders: list[Path], run: _Run) -> list[bodies.Body]:
        """The scripts that one command starts."""
        program, args = segment.program, segment.args
        if program in outside.MANAGERS:
            chosen = outside.packages_named(args)
            return [
                bodies.Body(f"`{program} run {name}`", text, ours=False)
                for name in braces(outside.script_name(program, args))
                for names, texts in outside.scripts_named(self.packages, name)
                if not chosen or names & chosen
                for text in texts
            ]
        found = []
        if program in ("make", "gmake"):
            folder, file, goals = bodies.makefile(args)
            if file == "-" or file.startswith("/dev/"):
                return [bodies.Body("a makefile", UNKNOWN)]
            for name in [file] if file else ["GNUmakefile", "makefile", "Makefile"]:
                if texts := self._script(_inside(folder, name), folders, run):
                    return [
                        bodies.Body(shown, text if text == UNKNOWN else bodies.recipes(text, goals))
                        for shown, text in texts
                    ]
            return []
        path, reader = bodies.started(segment, program, args, segment.behind)
        if path and not _is_open(path):
            for shown, text in self._script(path, folders, run):
                code = "" if text == UNKNOWN else bodies.language(shown, text, reader)
                found.append(bodies.Body(shown, text, code))
        return found

    def _script(self, word: str, folders: list[Path], run: _Run) -> list[tuple[str, str]]:
        """(name, text) of a script, when an agent can have written it: a file of the project
        or in the temp folder, and no generated one."""
        found = []
        for name in dict.fromkeys(n for folder in folders for n in self._names(folder, word)):
            rel = self.relative(name)
            if rel is None and not self._in_temp(name) or rel and matches(rel, self.generated):
                continue
            path, shown = Path(name), rel or name
            text = bodies.read(path)
            if name in run.written:
                put = run.documents.get(name, [])
                if UNKNOWN in put or run.printed is None and run.written[name] > len(put):
                    found.append((shown, UNKNOWN))
                text = "\n".join([text, *put, run.printed or ""])
            if text:
                import hashlib

                found.append((shown, text))
                short = hashlib.sha256(text.encode()).hexdigest()[:12]
                run.read.append(f"{shown} {short}")
        return found

    def _judged(
        self, parsed: ParsedCommand, body: bodies.Body, folders: list[Path], run: _Run, depth: int
    ) -> list[Decision]:
        """The commands of a script, by the rules for a command. Its files are judged more
        loosely: a build script may write to dist, and a start script may name .env."""
        inside, _ = self._folders(parsed.segments)
        folders = list(dict.fromkeys([*folders, *inside]))[:20]
        segments = [layer for segment in parsed.segments for layer in self._layers(segment)]
        functions = set(re.findall(r"^\s*(?:function\s+)?([\w-]+)\s*\(\)", body.text, re.M))
        decisions: list[Decision] = []

        def add(decision: Decision, text: str) -> None:
            if decision.allowed:
                return
            text = re.sub(r"\s+", " ", text)
            text = text if len(text) < 80 else text[:77] + "..."
            reason = f"{body.name} runs `{text}`. {decision.reason}"
            decisions.append(Decision(decision.verdict, reason, "command", run.raw))

        for before, segment in zip([None, *segments], segments, strict=False):
            if segment.program in functions and not segment.wrappers:
                continue  # its own `render`, not the program with that name
            add(self._segment(segment, run.raw, body), segment.text)
            download = before is not None and before.program in ("curl", "wget")
            if download and segment.piped and is_interpreter(segment.program):
                add(_deny("Piping a download into an interpreter is not allowed."), segment.text)
            shows = body.ours and segment.program in sweeps.READERS
            if shows and (secret := self._read_words(segment.args, folders)) is not None:
                add(_ask(secret.reason, "command", run.raw), segment.text)
            for target in self._written(segment):
                add(self._script_writes(target, folders), segment.text)
            decisions += self._started(segment, folders, run, depth)
        for target in parsed.redirect_targets:
            add(self._script_writes(target, folders), f"> {target}")
        if body.ours:
            for decision in self._swept(segments, folders):
                add(_ask(decision.reason, "command", run.raw), segments[0].text)
        for program, code in parsed.inline if depth < 5 else []:
            for text in bodies.commands(code, program) or []:
                decisions += self._judged(parse(text), body, folders, run, depth + 1)
        return decisions

    def _script_writes(self, word: str, folders: list[Path]) -> Decision:
        """Only the files that no agent touches: a script writes many others."""
        if not word or _is_open(word) or NOWHERE.match(word):
            return ALLOW
        for name in dict.fromkeys(n for folder in folders for n in self._names(folder, word)):
            rel = self.relative(name)
            if rel not in (None, ".") and (reason := self._not_yours(rel)) is not None:
                return _deny(reason)
        return ALLOW

    # ---- secrets that nobody named ---------------------------------------------------------

    @cached_property
    def _secret_files(self) -> list[str]:
        """The project's secret files, as relative paths."""
        found = []
        for count, (folder, folders, names) in enumerate(os.walk(self.root)):
            if count > MOST_FOLDERS:
                break
            folders[:] = [name for name in folders if name not in NOT_SEARCHED]
            start = os.path.join(folder, "")[len(self._below) :].replace("\\", "/")
            found += [start + name for name in names if secret_rule(start + name, self.secrets)]
        return found

    def _is_left_over(self, rel: str) -> bool:
        """Whether a build makes this generated file or folder again: git does not keep it."""
        return self._kept is not None and rel.lower() not in self._kept

    @cached_property
    def _kept(self) -> frozenset[str] | None:
        """The files that git keeps, with their folders; None when git does not say."""
        from ..core import snapshot  # here: most tool calls never need it

        listed = snapshot.git(self.root, "ls-files", "-z", check=False)
        if not listed.ok:
            return None
        names = [name for name in listed.stdout.lower().split("\0") if name]
        return frozenset(
            "/".join(parts[:end])
            for parts in (name.split("/") for name in names)
            for end in range(1, len(parts) + 1)
        )

    @cached_property
    def _ignored(self) -> list[str]:
        try:
            text = (self.root / ".gitignore").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        lines = [line.strip() for line in text.splitlines()]
        return [line for line in lines if line and not line.startswith(("#", "!"))]

    def _swept(self, segments: list[Segment], folders: list[Path]) -> list[Decision]:
        """Refusals for the commands that read a whole folder with a secret file in it."""
        decisions = []
        for sweep in sweeps.sweeps(segments):
            reached: list[str] = []
            names = {n for f in folders for root in sweep.roots for n in self._names(f, root)}
            for root in {self._absolute(name) for name in names}:
                if root == self.home or root in self.home.parents:
                    decisions.append(
                        _deny("This reads your whole home folder, also the credentials in it.")
                    )
                if root == self.root or root in self.root.parents:
                    below = ""
                elif self.root in root.parents:
                    below = root.relative_to(self.root).as_posix() + "/"
                else:
                    continue
                reached += [
                    rel
                    for rel in self._secret_files
                    if rel.startswith(below)
                    and sweep.reaches(rel[len(below) :])
                    and not (sweep.honours_gitignore and matches(rel, self._ignored))
                ]
            if files := list(dict.fromkeys(reached)):
                known = list(dict.fromkeys(rel.rsplit("/", 1)[-1] for rel in files))[:4]
                without = " ".join(sweep.leave_out.format(name) for name in known)
                how = f", or add {without}" if sweep.leave_out else ""
                decisions.append(
                    _deny(
                        f"This also reads {', '.join(files[:3])}. Agents never read secrets. "
                        f"Name the folders you need (src, tests){how}."
                    )
                )
        return decisions

    def _folders(self, segments: list[Segment]) -> tuple[list[Path], bool]:
        """Every folder the command may be in, and whether one of them is not known. A
        relative path is judged from all of them: `cd` in ( ) or after || may not count."""
        seen = list(dict.fromkeys([self.root, self.folder]))
        current, lost = [self.folder], False
        for segment in segments:
            if segment.program not in ("cd", "pushd"):
                continue
            target = next((a for a in segment.args if not re.match(r"-.|-$", a)), "")
            if _is_open(target):
                lost = True
                continue
            for bases in (current, seen):
                there = [Path(self._at(base, target or "~")) for base in bases]
                there = [self._absolute(str(path)) for path in there]
                if real := [path for path in there if path.is_dir()]:
                    there = real
                    break
            current = there[:4]
            seen = list(dict.fromkeys([*seen, *there]))
            lost = lost or len(there) > 4 or len(seen) > 20
            seen = seen[:20]
        return seen, lost

    def _at(self, folder: Path, path: str) -> str:
        expanded = os.path.expanduser(normalize(path))
        return expanded if Path(expanded).is_absolute() else str(folder / expanded)

    def _names(self, folder: Path, word: str) -> list[str]:
        """The files a word can mean: itself, and what its pattern finds."""
        found = []
        for name in braces(word) if getattr(word, "glob", False) else [word]:
            found.append(self._at(folder, name))
            if getattr(word, "glob", False) and re.search(r"[*?\[]", name):
                try:
                    found += glob.glob(found[-1])
                except (OSError, re.error, ValueError):
                    continue
        return found

    def _read_words(self, words: list[str], folders: list[Path]) -> Decision | None:
        """The refusal, when a word of the command names a secret."""
        for word in dict.fromkeys(words):
            for piece in _pieces(word):
                if "\n" in piece or len(piece) > 1000:
                    continue
                part = Word(piece)
                part.glob = getattr(word, "glob", False)
                for folder in folders:
                    for name in self._names(folder, part):
                        if (reason := self._secret(name)) is not None:
                            return _deny(f"The command touches a secret: {reason}")
        return None

    def _made_from_example(self, parsed: ParsedCommand, folders: list[Path]) -> list[str]:
        """The files that `cp .env.example .env` makes, when no secret can be read or lost: there
        is no such file yet, or `-n` leaves it as it is."""
        made = []
        for segment in parsed.segments:
            if segment.program != "cp" or self.role in READ_ONLY_ROLES:
                continue
            found, others = options(segment.args)
            names = {name for name, _ in found}
            if len(others) != 2 or not names <= {*NO_CLOBBER, "-v", "-p"}:
                continue
            source, target = others
            if any(_is_open(word) or getattr(word, "glob", False) for word in others):
                continue
            if not AN_EXAMPLE.search(source) or not AN_ENV_FILE.search(target):
                continue
            places = [self._at(folder, target) for folder in folders]
            if any(self._secret(self._at(folder, source)) for folder in folders) or any(
                self.relative(place) is None or os.path.lexists(place) and not names & NO_CLOBBER
                for place in places
            ):
                continue
            made.append(target)
        return made

    @staticmethod
    def _from_example(target: str, raw: str) -> Decision:
        why = "Agents never read a secret or fill one in: the values in it are yours."
        return _ask(f"This makes {target} from its example. {why}", "command", raw)

    def _writes(
        self, word: str, folders: list[Path], lost: bool, raw: str, gone: bool = False
    ) -> list[Decision]:
        """What the policy says about a file the command writes or deletes."""
        if not word or NOWHERE.match(word):
            return []
        start = re.split(r"[$`]", word, maxsplit=1)[0]
        in_temp = Path(start).is_absolute() and self._in_temp(start)
        ours = not re.search(r"[$`]", OWN_NUMBER.sub("", word))
        if _is_open(word) and ".." not in word and in_temp and ours:
            return []
        relative = not Path(os.path.expanduser(word)).is_absolute()
        if _is_open(word) or lost and relative:
            unknown = _ask("Which file it changes is only known when it runs.", "command", raw)
            place = start.rsplit("/", 1)[0] if "/" in start else ""
            known = [self.check_edit(self._at(folder, place), gone) for folder in folders if place]
            return [unknown, *(d for d in known if d.verdict == Verdict.DENY)]
        names = (name for folder in folders for name in self._names(folder, word))
        return [self.check_edit(name, gone) for name in dict.fromkeys(names)]

    def _written(self, segment: Segment) -> list[str]:
        """The files a command writes, from its own arguments."""
        program, args = segment.program, segment.args
        if program in REMOVERS:
            return options(args)[1]
        if program == "dd":
            return [a[3:] for a in args if a.startswith("of=")]
        if program == "find":
            return [b for a, b in zip(args, args[1:], strict=False) if a.startswith("-fprint")]
        if program in ("curl", "wget"):
            return self._saved(program, args)
        if program == "git":
            sub, rest = self._git_words(args)
            found, others = options(rest)
            moved = others if sub in ("rm", "mv") else []
            moved = moved + [value for name, value in found if is_long(name, "--output")]
            for folder in reversed(self._git_folders(args)):
                moved = [_inside(folder, name) for name in moved]
            return moved
        if program in IN_PLACE:
            found, others = options(args, IN_PLACE[program])
            names = {name for name, _ in found}
            if program in ("awk", "gawk"):
                inplace = any(value == "inplace" for _, value in found)
            else:
                inplace = "-i" in names or any(is_long(name, "--in-place") for name in names)
            if not inplace:
                return []
            scripted = names & {"-e", "-E", "-f"} or any(
                is_long(name, "--expression", "--file") for name in names
            )
            others = [other for other in others if other]  # sed -i '' on a Mac
            return others if scripted else others[1:]
        if program not in WRITERS:
            return []
        found, others = options(args, WRITERS[program], ("--target-directory",))
        folders = [v for name, v in found if name == "-t" or is_long(name, "--target-directory")]
        if program in ("tee", "truncate", "touch"):
            return others
        # A file copied into a folder keeps its name there.
        into = folders or others[-1:]
        sources = others if folders else others[:-1]
        inside = [
            f"{folder}/{source.rstrip('/').rsplit('/', 1)[-1]}"
            for folder in into
            for source in sources
            if not _is_open(folder) and not _is_open(source)
        ]
        return [*folders, *others, *inside]

    def _saved(self, program: str, args: list[str]) -> list[str]:
        """The files that curl or wget write."""
        curl = program == "curl"
        known = (*SAVES, *SAVES_INTO)
        found, others = options(args, CURL_VALUES if curl else WGET_VALUES, known)
        into = [
            v for name, v in found
            if name == "-P" and not curl or name not in SAVES and is_long(name, *SAVES_INTO)
        ]  # fmt: skip
        # --output-dir is only for the files of -o and -O, and -P for the ones without -O.
        named = [v for name, v in found if curl and (name == "-o" or is_long(name, "--output"))]
        short = ("-D", "-c") if curl else ("-O", "-o", "-a")
        logs = SAVES[1:] if curl else SAVES
        saved = [v for name, v in found if name in short or is_long(name, *logs)]
        names = {name for name, _ in found}
        if names & {"-O", "--remote-name", "--remote-name-all"} if curl else "-O" not in names:
            for url in others:
                path = url.split("?", 1)[0].split("://", 1)[-1].rstrip("/")
                if "/" in path or _is_open(url):
                    named.append(part(url, path.rsplit("/", 1)[-1]))
            header = ("--remote-header-name", "--content-disposition", "--trust-server-names")
            if curl and "-J" in names or any(is_long(name, *header) for name in names):
                theirs = Word(UNKNOWN)  # the server picks the name
                theirs.open = True
                named.append(theirs)
        named = [_inside(folder, name) for folder in into or [""] for name in named]
        return [name for name in named + saved if name]

    def _layers(self, segment: Segment) -> list[Segment]:
        """The command, and the program that really runs behind `uv run`, `pnpm exec`..."""
        layers = [segment]
        program, args, _ = outside.unwrap(segment.program, segment.args)
        behind = self._behind(program, args)
        if program != segment.program and not behind:
            behind = [(program, args)]
        return layers + [
            replace(segment, program=name, args=rest, behind=True) for name, rest in behind
        ]

    def _behind(self, program: str, args: list[str]) -> list[tuple[str, list[str]]]:
        """The program that `pnpm vercel` or `bun run vercel` runs, unless it is a script."""
        found = []
        for name, rest in outside.started(args) if program in ("yarn", "pnpm", "bun") else ():
            if outside.scripts_named(self.packages, name):
                break
            found.append((name.lower(), rest))
        return found

    def _segment(self, segment: Segment, raw: str, body: bodies.Body | None = None) -> Decision:
        """One command by itself. `body` is the script that it stands in, if any."""
        program, args = segment.program, segment.args
        lowered = [arg.lower() for arg in args]
        if not program:
            return ALLOW
        if program in ("sudo", "doas", "su", "pkexec") or {"sudo", "doas"} & set(segment.wrappers):
            return _deny("Agents never run commands as an administrator.")
        if program in DISK_TOOLS or program.startswith("mkfs."):
            return _deny("Disk tools are never run by agents.")
        if program == "security" and any(
            a in ("find-generic-password", "find-internet-password", "dump-keychain")
            for a in lowered
        ):
            return _deny("Reading the keychain is never allowed.")
        if program == "secret-tool" and lowered[:1] in (["lookup"], ["search"]):
            return _deny("Reading the keyring is never allowed.")
        if program.startswith("git-credential"):
            return _deny("Credential helpers print passwords. Agents never run them.")
        shows = program in ("export", "declare", "typeset") and all(a.startswith("-") for a in args)
        if shows or program in ("env", "printenv", "set") and not args:
            return _deny("Printing the whole environment can leak secrets.")
        bsd_env = bool(args) and re.fullmatch(r"[A-Za-z]*e[A-Za-z]*", args[0]) is not None
        if program == "ps" and (
            bsd_env or any(re.fullmatch(r"-[A-Za-z]*E[A-Za-z]*", a) for a in args)
        ):
            return _deny("Showing other programs' environment can leak secrets.")
        exported = args if program in ("export", "declare", "typeset") else []
        if any(
            v.startswith("GIT_") and not GIT_SAFE_VARIABLE.match(v)
            for v in [*segment.variables, *exported]
        ):
            return _ask("GIT_ variables can make git run other programs.", "command", raw)
        if any(outside.SOURCE_VARIABLE.match(v) for v in [*segment.variables, *exported]):
            return _ask("This changes where packages are downloaded from.", "command", raw)
        if program in ("web-harness", "web_harness", "wh"):
            return self._harness(args)
        if program == "git":
            return self._git(args)
        if program == "gh":
            return self._gh(args, raw)
        if program in REMOVERS:
            return self._rm(args, in_script=body is not None)
        if program in ("echo", "printf", "printenv") and any(
            SECRET_VARIABLE.search(arg if program != "printenv" else f"${arg}") for arg in args
        ):
            return _deny("This prints a secret. Agents never read secrets.")
        if program == "find" and "-delete" in args:
            return _ask("This deletes every file it finds.", "command", raw)
        if program in ("curl", "wget") and self._sends(program, args):
            return _ask("This command sends data to a server.", "command", raw)
        # Whether a script of package.json ever ends was already told from the script's name.
        ends = body is not None and not body.ours
        if judged := self._web_command(program, args, raw, ends=ends):
            return judged
        if program in ("npm", "yarn", "pnpm", "bun") and args:
            return self._package_manager(program, args, raw)
        if program in INSTALLERS and lowered[:1] and lowered[0] in INSTALLERS[program]:
            return _ask("Installing software on this computer needs your approval.", "command", raw)
        if program == "graphify":
            return self._graphify(lowered, raw)
        python_add = re.match(r"^(?:pip[\d.]*|uv|poetry)$", program) and any(
            a in ("install", "add") for a in lowered
        )
        if python_add and len([a for a in lowered if not a.startswith("-")]) > 1:
            return _ask("Adding a dependency needs your approval.", "command", raw)
        if (
            program in ("claude", "codex", "agy", "gemini")
            and lowered[:1] in (["plugin"], ["plugins"], ["mcp"], ["extensions"])
            and set(lowered[1:3]) & {"add", "install", "remove", "uninstall", "enable", "update"}
        ):
            return _ask(
                "Changing an agent CLI's plugins or tools needs your approval.", "command", raw
            )
        return ALLOW

    def _sends(self, program: str, args: list[str]) -> bool:
        curl = program == "curl"
        found, _ = options(args, CURL_VALUES if curl else WGET_VALUES)
        short = ("-d", "-F", "-T", "-K", "-Q") if curl else ("-e",)
        for name, value in found:
            if name == "-X" and curl or is_long(name, "--request", "--method"):
                if value.upper() not in ("GET", "HEAD") or _is_open(value):
                    return True
            elif name in short or name.startswith(SENDS) or is_long(name, *SENDS):
                return True
        return False

    def _web_command(
        self, program: str, args: list[str], raw: str, depth: int = 0, ends: bool = False
    ) -> Decision | None:
        """What a web project's command really runs, behind npx and package.json scripts.
        With `ends`, a server that never stops is no reason to refuse."""
        inner, rest, unknown = outside.unwrap(program, args)
        if why := outside.reason(inner, rest):
            return _ask(why, "command", raw)
        if not ends and self.role in SUBAGENT_ROLES and outside.never_ends(inner, rest):
            return self._endless(inner)
        if unknown.startswith("-"):
            why = f"`{unknown}` can change which package is downloaded and runs."
            return _ask(why, "command", raw)
        if unknown:
            return _ask(f"This downloads and runs a package: `{unknown}`.", "command", raw)
        if inner not in outside.MANAGERS or depth > 3:
            return None
        for name, more in self._behind(inner, rest):
            if judged := self._web_command(name, more, raw, depth + 1, ends):
                return judged
        endless = []
        for name in braces(outside.script_name(inner, rest)):
            packages = outside.scripts_named(self.packages, name) if name else []
            if packages and outside.RISKY_SCRIPT.search(name):
                why = f"The `{name}` script can deploy, publish or change data."
                return _ask(why, "command", raw)
            chosen = outside.packages_named(rest)
            named = [names for names, _ in packages if names & chosen]
            stopped = []
            for names, scripts in packages:
                segments = [segment for body in scripts for segment in parse(body).segments]
                judged = [
                    self._web_command(s.program, s.args, raw, depth + 1, ends) for s in segments
                ]
                found = [decision for decision in judged if decision is not None]
                if asked := next((d for d in found if d.verdict == Verdict.ASK), None):
                    return asked
                if not named or names in named:
                    stopped += found[:1]
            # A phone app's `jest --watchAll` does not stop the web app's tests.
            if packages and len(stopped) == len(named or packages):
                endless.append(stopped[0])
        return endless[0] if endless else None

    def _endless(self, name: str) -> Decision:
        return _deny(
            f"`{name}` serves or watches until someone stops it, so this command would never "
            "finish. The harness starts the app itself for its checks and browser tests."
        )

    def _graphify(self, args: list[str], raw: str) -> Decision:
        words = [a for a in args if not a.startswith("-")]
        if not words or words[0] in GRAPHIFY_READ:
            return ALLOW
        return _ask(
            f"`graphify {words[0]}` changes Graphify's setup, writes files or can send files "
            "to an AI service. The harness keeps the code map up to date "
            "(`web-harness map update`).",
            "command",
            raw,
        )

    def _harness(self, args: list[str]) -> Decision:
        found, words = options(args, "m", HARNESS_VALUES)
        flags = {name for name, _ in found}
        sub = words[0] if words else ""
        action = words[1] if len(words) > 1 else ""
        if sub == "map" and (action in ("", "show") or action in MAP_LOOKUPS):
            return ALLOW  # lookups only read the code map
        if self.role in SUBAGENT_ROLES:
            return _deny("Team agents do not run web-harness; the Lead does.")
        if sub == "git-credential":
            return _deny("The credential helper prints a token. Only git runs it.")
        if sub == "mcp" and action in ("run", "serve"):
            return _deny("Only the agent CLIs start MCP servers.")
        if sub in ("test-accounts", "test-account") and action == "add":
            return _deny(
                f"`web-harness {sub} add` is for the user, in their own terminal: the "
                "password is typed there."
            )
        if sub == "connections" and action in ("import", "add", "remove", "secret"):
            return _deny(
                f"`web-harness connections {action}` is for the user, in their own "
                "terminal: secrets are typed there."
            )
        if sub in ("approve", "guard", "uninstall", "setup", "ui") or (
            sub == "rules" and "remove" in words
        ):
            return _deny(f"`web-harness {sub}` is for the user, in their own terminal.")
        raw = " ".join(["web-harness", *args])
        if any(_is_open(word) for word in words[:3]):
            return _ask("Which command it is is only known when it runs.", "command", raw)
        if "--on-my-responsibility" in flags:
            return _ask("This overrides a project rule on your responsibility.", "command", raw)
        if sub == "task" and action == "model" and "--user-choice" in flags:
            return _ask(
                "Using a model outside your allowed list needs your approval.", "command", raw
            )
        if sub == "task" and action in HARNESS_ASK:
            needs = action != "close" or bool(flags & {"--commit", "-m", "--message"})
            needs = needs and not (action == "rollback" and "--dry-run" in flags)
            needs = needs and not (action == "browser-test" and "--stop" in flags)
            if needs:
                return _ask(HARNESS_ASK[action], "command", raw)
        if sub == "skills" and action in ("add", "update", "remove"):
            return _ask("Installing or removing agent skills needs your approval.", "command", raw)
        if sub == "map" and action in MAP_ASK:
            return _ask(MAP_ASK[action], "command", raw)
        if sub == "lsp" and action in ("add", "remove"):
            return _ask("Changing Claude Code's plugins needs your approval.", "command", raw)
        if sub == "account" and action in ("add", "remove", "use"):
            return _ask(
                "Changing GitHub accounts or a repository's identity needs your approval.",
                "command",
                raw,
            )
        if sub == "profiles" and action in ("add", "remove", "use"):
            return _ask(
                "Changing AI CLI profiles or which account a project uses needs your approval.",
                "command",
                raw,
            )
        if sub in ("claude", "codex", "agy") and (action or "--global" in flags):
            return _ask(
                "Changing AI CLI profiles or which account a project uses needs your approval.",
                "command",
                raw,
            )
        if sub == "connect" and (len(words) >= 3 or "--global" in flags):
            return _ask(
                "Changing connections or accounts needs your approval.",
                "command",
                raw,
            )
        if sub not in HARNESS_COMMANDS and (action or "--global" in flags):
            return _ask(
                "Changing connections or accounts needs your approval.",
                "command",
                raw,
            )
        if sub == "mcp" and action in ("add", "remove"):
            return _ask(
                "Adding or removing the agents' MCP servers needs your approval.", "command", raw
            )
        if sub in ("test-accounts", "test-account") and action == "remove":
            return _ask("Removing a test account needs your approval.", "command", raw)
        if sub == "tickets" and action in ("set", "style"):
            return _ask(
                "Changing where tickets are read or how they are written needs your approval.",
                "command",
                raw,
            )
        if (sub, action) in RULE_CHANGES:
            return _ask(
                "Changing the project's settings or rules needs your approval.", "command", raw
            )
        return ALLOW

    def _git_words(self, args: list[str]) -> tuple[str, list[str]]:
        """Git's command and its arguments, without the options before it."""
        rest = list(args)
        while rest and rest[0].startswith("-"):
            flag = rest.pop(0)
            if flag in ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"):
                rest = rest[1:]
        return (rest[0], rest[1:]) if rest else ("", [])

    def _git_folders(self, args: list[str]) -> list[str]:
        """The folders git goes into before it starts: git -C a -C b."""
        sub, rest = self._git_words(args)
        before = args[: len(args) - len(rest) - bool(sub)]
        folders = [
            b for a, b in zip(before, before[1:], strict=False) if a in ("-C", "--work-tree")
        ]
        return folders + [part(a, a[12:]) for a in before if a.startswith("--work-tree=")]

    def _git(self, args: list[str]) -> Decision:
        raw = "git " + " ".join(args)
        sub, sub_args = self._git_words(args)
        before = args[: len(args) - len(sub_args) - bool(sub)]
        settings = [b for a, b in zip(before, before[1:], strict=False) if a == "-c"]
        settings += [a.split("=", 1)[1] for a in before if a.startswith("--config-env=")]
        if any(setting.lower().startswith("alias.") for setting in settings):
            return _deny("A git alias hides which command runs. Use the command itself.")
        if not sub:
            return ALLOW
        if sub == "credential" or sub.startswith("credential-"):
            return _deny("Git credential commands print passwords. Agents never run them.")
        found, words = options(sub_args, "o" if sub == "push" else "")
        flags = {name for name, _ in found}
        if sub == "push":
            forced = {"-f", "-d"} & flags or any(
                is_long(flag, "--force", "--mirror", "--delete", "--prune")
                or flag.startswith("--force")
                for flag in flags
            )
            if forced or any(word.startswith(("+", ":")) for word in words):
                return _deny("Force pushes and remote deletes are never done by agents.")
            return _ask("Pushing needs your approval.", "command", raw)
        if sub in GIT_DENY:
            return _deny(GIT_DENY[sub])
        if sub == "branch" and (
            {"-d", "-D", "-m", "-M", "-f", "-C"} & flags
            or any(is_long(flag, "--delete", "--move", "--force") for flag in flags)
        ):
            return _deny("Deleting or renaming branches is yours to do.")
        if sub == "remote" and words and words[0] not in ("show", "get-url"):
            return _deny("Changing remotes is yours to do.")
        if sub == "config" and not (
            {"--get", "--list", "-l", "--get-all", "--get-regexp"} & flags
            or words[:1] in (["get"], ["list"])
        ):
            return _deny("Changing git config is yours to do.")
        if sub == "reflog" and words[:1] and words[0] in ("expire", "delete", "drop"):
            return _deny("Rewriting history is yours to do.")
        if sub == "symbolic-ref" and ("-d" in flags or "--delete" in flags or len(words) > 1):
            return _deny("Changing refs directly is not allowed.")
        if any(not GIT_SAFE_SETTING.match(setting) for setting in settings) or any(
            a.startswith("--exec-path=") for a in before
        ):
            return _ask("This changes git's settings for one command.", "command", raw)
        runs = sub == "grep" and any(
            re.match(r"-[a-zA-Z]*O", a) or is_long(a.split("=")[0], "--open-files-in-pager")
            for a in sub_args
        )
        runs = (
            runs
            or sub in ("fetch", "ls-remote")
            and any(is_long(flag, "--upload-pack") or flag == "--exec" for flag in flags)
        )
        if runs or any("ext::" in word for word in words):
            return _ask("This makes git run another program.", "command", raw)
        if sub == "fetch" and any(":" in word for word in words[1:]):
            return _ask("This fetches into a branch of yours.", "command", raw)
        if sub not in GIT_READ:
            return _ask(f"The guard does not know `git {sub}`.", "command", raw)
        return ALLOW

    def _gh(self, args: list[str], raw: str) -> Decision:
        lowered = [a.lower() for a in args]
        if not lowered:
            return ALLOW
        found, _ = options(args[1:], "XHfFqtp")
        flags = {name for name, _ in found}
        if lowered[0] == "auth" and ("token" in lowered or flags & {"-t", "--show-token"}):
            return _deny("Printing tokens is never allowed.")
        reading = (
            lowered[0] in ("pr", "issue", "run", "repo", "release")
            and len(lowered) > 1
            and (lowered[1] in ("view", "list", "diff", "checks", "status"))
        )
        if reading:
            return ALLOW
        if lowered[0] == "api" and flags <= GH_API_SAFE:
            methods = [value for name, value in found if name in ("-X", "--method")]
            if all(method.lstrip("=").upper() == "GET" for method in methods):
                return ALLOW
        return _ask("This changes something on GitHub.", "command", raw)

    def _rm(self, args: list[str], in_script: bool = False) -> Decision:
        for target in options(args)[1]:
            if _is_open(target):
                continue  # judged with the other files the command changes
            absolute = self._absolute(target)
            if absolute in (self.root, self.home, Path(absolute.anchor)) or normalize(target) in (
                "*",
                "~",
            ):
                return _deny("Deleting the project, your home or the disk is never allowed.")
            if in_script:
                continue  # its files are judged by _script_writes
            if self.relative(target) is None and not self._in_temp(target):
                return _deny(f"{target} is outside the project.")
            decision = self.check_edit(target, gone=True)
            if not decision.allowed:
                return decision
        return ALLOW

    def _package_manager(self, program: str, args: list[str], raw: str) -> Decision:
        words = outside.manager_words(args)
        if not words:
            return ALLOW
        if any(_is_open(word) for word in words[:2]):
            return _ask("Which command it is is only known when it runs.", "command", raw)
        sub, more = words[0].lower(), [w for w in words[1:] if not w.startswith("-")]
        # npm also takes the start of a command's name.
        publishing = "publish".startswith(sub) and len(sub) > 2
        if publishing or (sub == "npm" and "publish" in more):
            return _ask("Publishing a package needs your approval.", "command", raw)
        if (
            sub == "set"
            or sub in ("config", "c")
            and more[:1] not in ([], ["get"], ["list"], ["ls"])
        ):
            return _ask(f"This changes the settings of {program}.", "command", raw)
        if sub in ("init", "create", "innit") and more:
            return _ask("This downloads and runs a package.", "command", raw)
        if sub in NPM_ASK and more[:1] not in (["get"], ["list"], ["ls"]):
            return _ask(f"`{program} {sub}` needs your approval.", "command", raw)
        if NPM_ADD.match(sub) and (more or sub == "add"):
            return _ask("Adding a dependency needs your approval.", "command", raw)
        return ALLOW

    # ---- MCP tools ---------------------------------------------------------------------

    def check_mcp(self, tool_name: str, arguments: dict[str, Any] | None = None) -> Decision:
        from ..core import browser_session  # here: most tool calls never need them
        from ..mcp_catalog import HARNESS, TESTER_SERVERS
        from . import mcp_rules

        tool = mcp_rules.parse(tool_name, self.connections)
        # A browser test you approved covers its tester: its clicks do not ask one by one.
        session = browser_session.for_agent(self.root, self.role, self.task)
        risky = mcp_rules.risky_arguments(tool, arguments or {}, session)
        ours = tool.known is not None and tool.known.name in TESTER_SERVERS
        granted = tool.browser and ours and not risky and session is not None
        if granted and browser_session.login_is_running(self.root):
            return _deny(f"{tool_name}: the harness is logging in. Try again in a few seconds.")
        if tool.known is not None and tool.known.name == HARNESS.name and not granted:
            return _deny(f"{tool_name}: only the browser tester uses it, while its test runs.")
        if self.role in READ_ONLY_ROLES and not tool.read and not granted:
            if session is not None and risky:
                return _deny(f"{tool_name}: {risky} A browser test cannot ask you, so no.")
            if self.role == browser_session.ROLE and tool.browser and session is None:
                return _deny(f"{tool_name}: the browser test is over, or it never started.")
            return _deny(f"The {self.role} role is read-only, and {tool_name} may change things.")
        if risky:
            return _ask(f"{tool_name}: {risky}", "mcp", tool_name)
        if granted:
            return ALLOW
        if tool.browser:
            return _ask(
                f"{tool_name}: agents use a browser only when you ask.",
                "mcp",
                tool_name,
            )
        if reason := tool.ask_reason:
            return _ask(f"{tool_name}: {reason}", "mcp", tool_name)
        return ALLOW
