"""JavaScript and TypeScript as a tree of tokens."""

from __future__ import annotations

import unittest

from web_harness.detectors.script_tree import (
    TEMPLATE,
    Function,
    Source,
    Token,
    chain_end,
    entries,
    function_at,
    items,
    members,
    method_at,
    parameters,
    split,
    statement_end,
)


def shown(tokens: list[Token]) -> str:
    """The tokens on one line: groups with their brackets, texts in quotes."""
    out = []
    for token in tokens:
        if token.kind in ("(", "[", "{"):
            out.append(token.kind + shown(token.inner) + {"(": ")", "[": "]", "{": "}"}[token.kind])
        elif token.kind == TEMPLATE:
            parts = [part if isinstance(part, str) else f"<{shown(part)}>" for part in token.inner]
            out.append(f"`{''.join(parts)}`")
        else:
            out.append(repr(token.text) if token.kind == "text" else token.text)
    return " ".join(out)


class TokenTests(unittest.TestCase):
    def reads(self, text: str, tokens: str) -> None:
        self.assertEqual(tokens, shown(Source(text).tokens))

    def test_groups(self) -> None:
        self.reads("a(b, [c, { d: 1 }])", "a (b , [c , {d : 1}])")

    def test_texts_and_comments(self) -> None:
        self.reads("a('b // c', \"d'e\") // f\n/* g( */ h", "a ('b // c' , \"d'e\") h")
        self.reads("<a href=x>https://a.b/(c</a>", "< a href = x > https : a . b / (c < / a >)")

    def test_templates(self) -> None:
        self.reads("`a ${b + `c ${d}`} e`", "`a <b + `c <d>`> e`")
        self.reads("`${a}`", "`<a>`")
        self.reads("sql`a ${{ b: 1 }.b}` + c", "sql `a <{b : 1} . b>` + c")

    def test_patterns_and_divisions(self) -> None:
        self.reads("a = /[/(]b/g.test(c)", "a = /[/(]b/g . test (c)")
        self.reads("a / b / c", "a / b / c")
        self.reads("(a) / 2; b(/'/)", "(a) / 2 ; b (/'/)")
        self.reads("return /a/.b", "return /a/ . b")

    def test_types_are_left_out(self) -> None:
        self.reads("a as string[] | null", "a")
        self.reads("(a as unknown as B<C>).d", "(a) . d")
        self.reads("use<Map<string, A[]>>(b)", "use (b)")
        self.reads("a = <T,>(b: T) => b", "a = (b : T) => b")
        self.reads("a = <any>b", "a = b")
        self.reads("a satisfies B", "a")
        self.reads("a < b && c > (d)", "a < b && c > (d)")

    def test_brackets_that_do_not_fit(self) -> None:
        self.reads("a(b] c) d", "a (b c) d")
        self.reads("a) b", "a b")
        self.reads("a({ b ", "a ({b})")
        self.reads("a({ b) c", "a ({b}) c")

    def test_the_line_of_a_token(self) -> None:
        source = Source("a\n\n  b(\nc)")
        self.assertEqual([1, 3, 3], [source.line(token) for token in source.tokens])
        self.assertEqual("b(\nc)", source.words(source.tokens[1:]))


class PartTests(unittest.TestCase):
    def test_what_belongs_to_one_value(self) -> None:
        for text, end in (
            ("a.b(c)[d]?.e + f", "a . b (c) [d] ?. e"),
            ("new A(b).c, d", "new A (b) . c"),
            ("a!.b = c", "a ! . b"),
            ("a`b` c", "a `b`"),
        ):
            tokens = Source(text).tokens
            self.assertEqual(end, shown(tokens[: chain_end(tokens, 0)]))

    def test_where_a_statement_ends(self) -> None:
        text = """
            const a = b
              .c()
            d(e)
            if (a) b(); else { c() }
            for (const a of b) c(a)
            try { a() } catch (e) { b() } finally { c() }
            return a
            async function f() { a() }
            type A = { b: string }
            a = b +
              c
            outer: while (a) { b() }
            """
        tokens = Source(text).tokens
        found, at = [], 0
        while at < len(tokens):
            end = statement_end(tokens, at)
            found.append(shown(tokens[at:end]))
            at = end
        self.assertEqual(
            [
                "const a = b . c ()",
                "d (e)",
                "if (a) b () ; else {c ()}",
                "for (const a of b) c (a)",
                "try {a ()} catch (e) {b ()} finally {c ()}",
                "return a",
                "async function f () {a ()}",
                "type A = {b : string}",
                "a = b + c",
                "outer : while (a) {b ()}",
            ],
            found,
        )

    def test_the_keys_of_an_object(self) -> None:
        group = Source("({ a, b: c + 1, ...d, e = 2, f() {}, 'g h': i })").tokens[0].inner[0]
        found = [(key, shown(value)) for key, value in entries(group)]
        self.assertEqual(
            [("a", "a"), ("b", "c + 1"), ("...", "d"), ("e", "e"), ("g h", "i")], found
        )
        self.assertEqual(6, len(items(group)))
        self.assertEqual(["a", "b"], [shown(part) for part in split(Source("a ?? b").tokens, "??")])


class FunctionTests(unittest.TestCase):
    def test_every_way_to_write_one(self) -> None:
        for text, given, body in (
            ("function a(b, c) { d }", "b , c", "d"),
            ("async function* (b) { d }", "b", "d"),
            ("(b) => c + d, e", "b", "c + d"),
            ("async (b) => { c }", "b", "c"),
            ("b => c", "b", "c"),
            ("(b: string): Promise<{ c: string }> => { d }", "b : string", "d"),
            ("function a(b): { c: string } { d }", "b", "d"),
        ):
            with self.subTest(text):
                found = function_at(Source(text).tokens, 0)
                assert found is not None
                self.assertEqual((given, body), (shown(found[0].given), shown(found[0].body)))
        for text in ("(a)", "a ? (b) : c", "async", "function"):
            self.assertIsNone(function_at(Source(text).tokens, 0), text)

    def test_methods(self) -> None:
        found = method_at(Source("private async find?(a: string): Promise<A> { b }").tokens, 0)
        assert found is not None
        self.assertEqual(("find", "b"), (found[0].name, shown(found[0].body)))
        self.assertIsNone(method_at(Source("find(a)").tokens, 0))

    def test_parameters(self) -> None:
        source = Source("(@Body('a') a: Map<string, number>, private b?: B, { c = 1 }: C, ...d)")
        found = parameters(source, source.tokens[0].inner)
        self.assertEqual(
            [("a", "Map<string, number>"), ("b", "B"), ("{c = 1}", "C"), ("d", "")],
            [(shown(one.pattern), one.kind) for one in found],
        )
        self.assertEqual(
            [("Body", "'a'")], [(name, shown(given)) for name, given in found[0].marks]
        )
        self.assertEqual([False, True, False, False], [one.kept for one in found])

    def test_the_members_of_a_class(self) -> None:
        source = Source("""
            private db: Pool;
            static count = 1
            find = async (a) => b
            @Get(':id') one(@Param('id') id: string) { return id }
            constructor(private users: Users) { super() }
            """)
        found = [
            (one.name, "method" if isinstance(one, Function) else one.kind)
            for one in members(source, source.tokens)
        ]
        self.assertEqual(
            [("db", "Pool"), ("count", ""), ("find", ""), ("one", "method"),
             ("constructor", "method")],
            found,
        )  # fmt: skip
