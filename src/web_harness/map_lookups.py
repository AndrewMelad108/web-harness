"""The lookups of the code map, apart from codemap.py: the guard reads this list before
every tool call, and must not load what builds the map."""

from __future__ import annotations

# The lookups anyone may run: they only read the map. (words, usage, what it gives)
LOOKUPS: dict[str, tuple[int, str, str]] = {
    "def": (1, "<Name>", "where a class or function is defined (file:line)"),
    "callers": (1, "<Name>", "every place that calls it"),
    "callees": (1, "<Name>", "what it calls"),
    "tests": (1, "<Name>", "the tests that exercise it"),
    "importers": (1, "<file>", "the files that import a file or module"),
    "outline": (1, "<file>", "a file's classes and functions, with line numbers"),
    "chain": (2, "<from> <to>", "the call path from one function to another"),
    "path": (2, "<from> <to>", "how two things connect"),
    "explain": (1, "<Name>", "one thing and what it touches"),
    "affected": (1, "<Name>", "what a change to it can break"),
    "query": (1, '"<question>"', "the code around a question in plain words (a bigger answer)"),
}
# Lookups that take --depth, and the one that takes --budget (Graphify's token cap).
DEPTH = frozenset({"callers", "affected", "query"})
BUDGET = frozenset({"query"})
