"""Database and stored-data changes that need a migration, so users keep their data, and
migrations that lose it: Prisma, Drizzle, Django, SQLAlchemy with Alembic, TypeORM, plain
SQL, saved browser data and the names in an API's answers."""

from __future__ import annotations

import re

from ..core import snapshot
from .base import DiffContext, FileChange, Finding, Severity
from .facts import facts
from .source import code_lines
from .tampering import is_test

NAME = "data-migration"
MIGRATION = re.compile(
    # A folder of migrations also has their runner, an index and types: only a file with a number,
    # a date or a hash in its name, or plain SQL, is one of them.
    r"(?:^|/)(?:migrations?|alembic/versions|drizzle|supabase/migrations|db/migrate)/(?:.*/)?"
    r"(?:[^/]*\.sql|(?:v?\d|[^/]*\d{3})[^/]*\.\w+|(?=[a-f_]*\d)[0-9a-f]{8,}_[^/]*\.\w+|"
    r"(?:v?\d|[^/]*\d{3})[^/]*/(?!README)[^/]+\.\w+)$|"
    r"(?:^|/)versions/(?:[^/]*\d{4}[-_]?\d\d[^/]*|(?=[a-f]*\d)[0-9a-f]{8,}_[^/]*)\.py$",
    re.IGNORECASE,
)
# A list of the migrations, which every new one changes.
LISTS = re.compile(r"(?:_journal\.json|migration_lock\.toml|\.(?:txt|sum|md|mako))$")
PRISMA_LINE = re.compile(r"^\s*(?:model|enum)\s+\w+|^\s*\w+\s+[A-Z]\w*[?\[\]]*(?:\s|$)|^\s*@@")
DJANGO_FIELD = re.compile(
    r"^\s*\w+\s*=\s*(?:models\.|fields\.)?\w*(?:Field|ForeignKey|Key|FieldFile)\w*\(|"
    r"^\s*class\s+\w+\((?!(?:.*\W)?BaseModel\)).*(?:models\.Model|\w*Model|\w*Mixin)\)|"
    r"^\s*(?:unique_together|indexes|constraints|db_table)\s*="
)
ALCHEMY = re.compile(
    r"^\s*\w+\s*(?::\s*Mapped\[.*)?=\s*(?:\w+\.)?(?:mapped_column|Column)\(|__tablename__"
)
DRIZZLE = re.compile(r"\b(?:pg|mysql|sqlite)Table\s*\(")
TYPEORM = re.compile(r"@(?:Column|Entity|PrimaryGeneratedColumn|ManyToOne|OneToMany|Index)\w*\(")
DESTRUCTIVE = (
    (re.compile(r"\bDROP\s+(?:TABLE|COLUMN|SCHEMA|DATABASE)\b|\bTRUNCATE\b", re.I), "deletes data"),
    (re.compile(r"\bmigrations\.(?:DeleteModel|RemoveField)\("), "deletes data"),
    (re.compile(r"\bop\.drop_(?:table|column)\("), "deletes data"),
    (
        re.compile(r"\bALTER\s+(?:COLUMN\s+)?\S+\s+(?:SET\s+DATA\s+)?TYPE\b", re.I),
        "rewrites a column",
    ),
    (
        re.compile(r"\bRENAME\s+(?:COLUMN|TABLE|TO)\b|migrations\.Rename(?:Field|Model)\(", re.I),
        "renames something that the running version still uses",
    ),
    (re.compile(r"\bADD\s+(?:COLUMN\s+)?\S+[^,;]*\bNOT\s+NULL\b(?![^,;]*\bDEFAULT\b)", re.I),
     "adds a required column with no default, which fails on a table with rows"),
)  # fmt: skip
DOWN = re.compile(r"def downgrade|async down\(|\bdown\s*[:(]|--\s*(?:migrate:)?down", re.I)
LOCKING = re.compile(
    r"\bCREATE\s+(?:UNIQUE\s+)?INDEX\b(?!\s+CONCURRENTLY)(?:.*?\bON\s+(?:ONLY\s+)?([\w.\"`]+))?",
    re.I,
)
NEW_TABLE = re.compile(r"\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([\w.\"`]+)", re.I)
QUOTED = re.compile(r"['\"`]([^'\"`]+)['\"`]")
STORAGE_KEY = re.compile(
    r"\b(?:localStorage|sessionStorage)\.(?:getItem|setItem)\(\s*['\"]([^'\"]+)['\"]|"
    r"\b(?:persist|storageKey|STORAGE_KEY)\b.*?name?\s*[:=]\s*['\"]([^'\"]+)['\"]"
)
API_FILE = re.compile(
    r"serializers?(?:/|\.py$)|schemas?(?:/|\.(?:py|graphql|gql)$)|openapi\.\w+$|\.proto$"
)
API_NAME = re.compile(
    r"^\s*(\w+)\s*(?::\s*[\w\[\], |.\"']+(?:\s*=.*)?|=\s*(?:serializers\.|fields\.)\w+\(.*)$"
)


def is_migration(path: str) -> bool:
    small = path.lower()
    if not any(folder in small for folder in ("migrat", "versions/", "drizzle/")):
        return False  # a project has thousands of paths, and this is quicker than the pattern
    return bool(MIGRATION.search(path)) and not LISTS.search(path)


def _touches(change: FileChange, pattern: re.Pattern[str]) -> int | None:
    """The first changed line that matches, by its line number. A line that only got another
    comment did not change."""
    sides = []
    for lines, text in ((change.added, change.new_text), (change.removed, change.old_text)):
        code = code_lines(text or "", change.suffix) if text else []
        sides.append([(n, code[n - 1] if n <= len(code) else line) for n, line in lines])
    added, removed = ({"".join(text.split()) for _, text in side} for side in sides)
    return next(
        (
            number
            for number, text in [*sides[0], *sides[1]]
            if pattern.search(text) and "".join(text.split()) not in added & removed
        ),
        None,
    )


def _schema(change: FileChange, known: str) -> tuple[str, int, Severity] | None:
    """(what changed, the line, how sure we are) for a file that defines tables."""
    text = change.new_text or change.old_text or ""
    name = change.name
    if name.endswith(".prisma") and (line := _touches(change, PRISMA_LINE)):
        return "The Prisma schema", line, Severity.CRITICAL
    if change.suffix == ".py" and re.search(r"(?:^|/)models(?:\.py$|/)", change.path):
        if "models." in text and "django" in text and (line := _touches(change, DJANGO_FIELD)):
            return "A Django model", line, Severity.CRITICAL
        if (line := _touches(change, ALCHEMY)) and "alembic" in known:
            return "A SQLAlchemy table", line, Severity.WARNING
    if change.suffix in (".ts", ".js"):
        if DRIZZLE.search(text) and (change.added or change.removed) and "drizzle" in known:
            return "A Drizzle table", (change.added or change.removed)[0][0], Severity.WARNING
        if "typeorm" in text and (line := _touches(change, TYPEORM)):
            return "A TypeORM entity", line, Severity.WARNING
    return None


def _may_define_tables(change: FileChange) -> bool:
    text = change.new_text or change.old_text or ""
    if change.suffix in (".ts", ".js"):
        return "Table" in text or "typeorm" in text
    return change.suffix == ".prisma" or (change.suffix == ".py" and "models" in change.path)


def _missing(ctx: DiffContext) -> list[Finding]:
    """Tables that changed in a project with migrations, with no new migration."""
    if not any(_may_define_tables(change) for change in ctx.changes):
        return []
    files = facts(ctx).files
    has_history = any(is_migration(path) for path in ctx.base_files)
    added = [c for c in ctx.changes if c.status == "A" and is_migration(c.path)]
    if added:
        return []
    known = " ".join(p for p in files if is_migration(p) or "alembic" in p or "drizzle" in p)
    findings = []
    for change in ctx.changes:
        if change.binary or is_test(change.path) or is_migration(change.path):
            continue
        found = _schema(change, known)
        if found is None or not (has_history or found[0] == "A Django model"):
            continue
        what, line, severity = found
        findings.append(
            Finding(
                NAME,
                severity,
                change.path,
                f"{what} changed, but there is no new migration.",
                line=line,
                escalate=True,
                hint="Create it with the project's own command (it only writes a file), and add "
                "it to the change.",
            )
        )
    return findings


def _migration(change: FileChange) -> list[Finding]:
    if change.status in ("M", "D"):
        return [
            Finding(
                NAME,
                Severity.CRITICAL,
                change.path,
                "An existing migration was "
                + (
                    "deleted."
                    if change.status == "D"
                    else "edited: servers that ran it will not run it again."
                ),
                hint="Leave it as it is and add a new one.",
                escalate=True,
            )
        ]
    findings = []
    backwards = locks = False
    empty = {name.strip('"`').lower() for name in NEW_TABLE.findall(change.added_text())}
    for number, text in change.added:
        backwards = backwards or bool(DOWN.search(text))
        if backwards:
            continue  # undoing the migration may drop what it made
        for pattern, what in DESTRUCTIVE:
            if pattern.search(text):
                findings.append(
                    Finding(
                        NAME,
                        Severity.CRITICAL if what == "deletes data" else Severity.WARNING,
                        change.path,
                        f"This migration {what}.",
                        line=number,
                        escalate=True,
                        hint="Do it in steps: add the new, move the data, release, then remove "
                        "the old one in a later change.",
                    )
                )
                break
        index = LOCKING.search(text)
        if index and not locks and (index[1] or "").strip('"`').lower() not in empty:
            locks = True  # said once: a migration has many of them
            findings.append(
                Finding(
                    NAME,
                    Severity.INFO,
                    change.path,
                    "Creating this index blocks writes on a big table.",
                    line=number,
                    hint="PostgreSQL can build it with CREATE INDEX CONCURRENTLY.",
                )
            )
    return findings


def _names(lines: list[tuple[int, str]], pattern: re.Pattern[str]) -> set[str]:
    return {next(g for g in m.groups() if g) for _, t in lines if (m := pattern.search(t))}


def _lost_storage_keys(ctx: DiffContext) -> list[Finding]:
    """Browser storage keys that nothing in the project names any more. One that only moved,
    to a constant or to a shared file, is still read. Each key is reported once."""
    lost: dict[str, str] = {}
    for change in ctx.changes:
        if change.binary or is_test(change.path) or is_migration(change.path):
            continue
        for key in _names(change.removed, STORAGE_KEY) - _names(change.added, STORAGE_KEY):
            if key not in (change.new_text or ""):
                lost.setdefault(key, change.path)
    if not lost:
        return []
    kept = {
        name
        for change in ctx.changes
        for _, text in change.added
        for name in QUOTED.findall(text)
        if not is_test(change.path)
    }
    kept |= _stored(ctx, sorted(lost.keys() - kept))
    return [
        Finding(
            NAME,
            Severity.WARNING,
            path,
            f'The browser storage key "{key}" was renamed or removed: visitors lose what '
            "is saved under it.",
            escalate=True,
        )
        for key, path in sorted(lost.items())
        if key not in kept
    ]


def _stored(ctx: DiffContext, keys: list[str]) -> set[str]:
    """Those of the keys that a line about storage still names, anywhere in the project."""
    if not keys:
        return set()
    patterns = [part for key in keys for part in ("-e", key)]
    out = snapshot.git(ctx.root, "grep", "-hIiF", *patterns, ctx.head, check=False)
    lines = [text for text in out.stdout.splitlines() if "storage" in text.lower()]
    return {name for text in lines for name in QUOTED.findall(text)}


def detect(ctx: DiffContext) -> list[Finding]:
    findings = _missing(ctx) + _lost_storage_keys(ctx)
    for change in ctx.changes:
        if change.binary or is_test(change.path):
            continue
        if is_migration(change.path):
            findings += _migration(change)
            continue
        if API_FILE.search(change.path) and change.status == "M":
            for name in sorted(_names(change.removed, API_NAME) - _names(change.added, API_NAME)):
                if re.search(rf"\b{re.escape(name)}\b", change.new_text or "") or name == "class":
                    continue
                findings.append(
                    Finding(
                        NAME,
                        Severity.WARNING,
                        change.path,
                        f'"{name}" left the API: clients that use it will break.',
                        escalate=True,
                        hint="Keep the old name until every client has moved.",
                    )
                )
    return findings
