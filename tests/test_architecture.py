"""Architecture profiles, the scan that finds the current pattern, and the setup question."""

from __future__ import annotations

import io
import os
from collections.abc import Iterator
from pathlib import Path
from unittest import mock

from web_harness import architecture, config
from web_harness.architecture import detect, profiles
from web_harness.cli import main
from web_harness.paths import ProjectPaths
from web_harness.rules import generator
from web_harness.scan import scan
from web_harness.setup.prompts import Prompter
from web_harness.setup.wizard import OWN_PATTERN, ask_architecture, setup_project
from web_harness.sources import Sources

from .helpers import TempHomeTestCase, make_repo

QUERY = """import {{ useQuery }} from '@tanstack/react-query';
export const use{name} = () => useQuery({{ queryKey: ['{name}'], queryFn: load }});
"""
SLICE = "export const {name} = createSlice({{ name: '{name}' }});\n"
PACKAGE = (
    '{"name": "shop", "scripts": {"dev": "vite"}, '
    '"dependencies": {"react": "^19.0.0", "react-dom": "^19.0.0"}}\n'
)


def write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def react_project(root: Path, query: int, redux: int, extra: dict[str, str] | None = None) -> Path:
    files = {"package.json": PACKAGE}
    for i in range(query):
        files[f"src/features/q{i}/useQ{i}.ts"] = QUERY.format(name=f"Q{i}")
    for i in range(redux):
        files[f"src/store/s{i}Slice.ts"] = SLICE.format(name=f"s{i}")
    return write(root, {**files, **(extra or {})})


def scripted(answers: list[str]) -> tuple[Prompter, list[str]]:
    said: list[str] = []
    queue: Iterator[str] = iter(answers)
    return Prompter(ask=lambda _q: next(queue, ""), say=said.append), said


class ProfileTests(TempHomeTestCase):
    def test_every_profile_is_complete(self) -> None:
        loaded = profiles.all_profiles()
        self.assertEqual(len(loaded), 15)
        for platform in profiles.PLATFORMS:
            options = profiles.for_platform(platform)
            self.assertTrue(options, platform)
            self.assertEqual(sum(p.recommended for p in options), 1, platform)
            self.assertEqual(len({p.id for p in options}), len(options), platform)
            self.assertEqual([p.order for p in options], sorted(p.order for p in options))
        for profile in loaded:
            with self.subTest(profile.key):
                self.assertIn(profile.platform, profiles.PLATFORMS)
                self.assertTrue(7 <= len(profile.rules()) <= 15, len(profile.rules()))
                self.assertTrue(profile.section("Folders"))
                self.assertTrue(profile.section("How the scan recognizes it"))
                self.assertTrue(profile.sources)
                self.assertTrue(all(url.startswith("https://") for url in profile.sources))
                self.assertRegex(profile.checked, r"^\d{4}-\d{2}-\d{2}$")
                self.assertNotEqual(profile.id, profiles.EXISTING)

    def test_front_matter_errors(self) -> None:
        with self.assertRaises(ValueError):
            profiles.parse("no front matter")
        with self.assertRaises(ValueError):
            profiles.parse("+++\nid = 'x'\n")
        meta, body = profiles.parse("+++\r\nid = 'x'\r\n+++\r\n\r\n## Rules\r\n")
        self.assertEqual(meta["id"], "x")
        self.assertEqual(body, "## Rules\n")
        with self.assertRaises(ValueError):
            profiles._profile({"id": "x"}, "")

    def test_rules_text_names_and_problems(self) -> None:
        cfg = {"architecture": {"react": "feature-query", "python": "existing", "ios": "x"}}
        text = profiles.rules_text(cfg, ["react", "python"])
        self.assertIn("### React: Feature folders with a query library", text)
        self.assertIn("### Python web server: the project's own pattern", text)
        self.assertIn("Existing code keeps its own style", text)
        self.assertEqual(profiles.rules_text({}), "")
        self.assertEqual(
            profiles.names(cfg),
            "React: Feature folders with a query library; "
            "Python web server: the project's own pattern",
        )
        problems = profiles.problems({"architecture": {"react": "mvx", "ios": "x"}})
        self.assertEqual(len(problems), 2)
        self.assertEqual(profiles.problems({"architecture": {"react": "existing"}}), [])


class ReactAnalyzerTests(TempHomeTestCase):
    def test_clean_project(self) -> None:
        report = detect.react(react_project(self.tmp / "app", query=9, redux=1))
        self.assertEqual(report.status, detect.CLEAN)
        self.assertEqual(report.dominant, "feature-query")
        self.assertEqual(report.consistency, 90)
        self.assertIn(
            "Feature folders with a query library in 9 of 10 state units (90%)", report.found()
        )

    def test_mixed_project_and_notes(self) -> None:
        extra = {
            "src/pages/Old.tsx": (
                "useEffect(() => {\n  fetch('/api/items').then(setItems);\n}, []);\n"
            ),
            "src/store/cart.ts": "import { create } from 'zustand';\n",
            "src/pages/Huge.tsx": "const x = 1;\n" * 1200,
            "src/features/q0/useQ0.test.ts": "test('x', () => {});\n",
        }
        report = detect.react(react_project(self.tmp / "app", query=3, redux=3, extra=extra))
        self.assertEqual(report.counts, {"feature-query": 3, "redux-toolkit": 3})
        self.assertEqual(report.status, detect.MIXED)
        notes = "\n".join(report.notes)
        self.assertIn("Fetching inside useEffect in 1 file (Old.tsx)", notes)
        self.assertIn("Local stores in 1 file: cart.ts", notes)
        self.assertIn("Code is grouped in feature folders.", notes)
        self.assertIn("Huge.tsx (1,201 lines)", notes)
        self.assertIn("Tests: 1 test file.", notes)

    def test_new_and_unclear(self) -> None:
        small = react_project(self.tmp / "small", query=0, redux=0)
        self.assertEqual(detect.react(small).status, detect.NEW)
        extra = {f"src/f{i}.ts": "export const a = 1;\n" for i in range(35)}
        report = detect.react(react_project(self.tmp / "big", query=0, redux=0, extra=extra))
        self.assertEqual(report.status, detect.UNCLEAR)
        self.assertIn("no state units found in 35 source files", report.found())


class OtherPlatformTests(TempHomeTestCase):
    def test_next_routes(self) -> None:
        root = write(
            self.tmp / "next",
            {
                "src/app/page.tsx": "export default function Home() {}\n",
                "src/app/orders/page.tsx": "'use client';\nexport default function Orders() {}\n",
                "src/app/api/orders/route.ts": "export async function GET() {}\n",
                "src/pages/_app.tsx": "export default function App() {}\n",
                "src/pages/about.tsx": "export default function About() {}\n",
            },
        )
        report = detect.next_js(root)
        self.assertEqual(report.counts, {"app-router": 3, "pages-router": 1})
        self.assertIn("'use client' on a whole page in 1 route", report.notes[0])

    def test_vue_svelte_and_angular(self) -> None:
        vue = write(
            self.tmp / "vue",
            {
                "src/A.vue": '<script setup lang="ts">\nconst a = ref(1);\n</script>\n',
                "src/B.vue": "<script>\nexport default { data() { return {}; } };\n</script>\n",
                "src/stores/cart.ts": "export const useCart = defineStore('cart', () => ({}));\n",
            },
        )
        report = detect.vue(vue)
        self.assertEqual(report.counts, {"composition-pinia": 1, "options-api": 1})
        self.assertIn("Pinia stores: cart.ts.", report.notes)
        svelte = write(
            self.tmp / "svelte",
            {
                "src/A.svelte": "<script>\n  let n = $state(0);\n</script>\n",
                "src/B.svelte": "<script>\n  export let n = 0;\n</script>\n",
            },
        )
        report = detect.svelte(svelte)
        self.assertEqual(
            (report.counts, report.others), ({"runes-load": 1}, {"Svelte 4 syntax": 1})
        )
        angular = write(
            self.tmp / "angular",
            {
                "src/a.component.ts": "@Component({})\nexport class A { n = signal(0); }\n",
                "src/a.store.ts": "export const Store = signalStore(withState({}));\n",
            },
        )
        self.assertEqual(detect.angular(angular).counts, {"standalone-signals": 1, "ngrx": 1})

    def test_servers(self) -> None:
        node = write(
            self.tmp / "node",
            {
                "src/orders.routes.ts": "router.get('/orders', (q, r) => r.json(list()));\n",
                "src/users.routes.ts": "router.get('/u', async () => prisma.user.findMany());\n",
            },
        )
        report = detect.node(node)
        self.assertEqual((report.counts, report.others), ({"layered": 1}, {"queries in routes": 1}))
        self.assertIn("Database queries inside 1 route file: users.routes.ts.", report.notes)
        django = write(
            self.tmp / "django",
            {
                "manage.py": "",
                "orders/apps.py": "",
                "orders/services.py": "",
                "users/apps.py": "",
                "users/models.py": "",
            },
        )
        self.assertEqual(detect.python(django).counts, {"django-services": 1, "django-apps": 1})
        api = write(self.tmp / "api", {"app/routes/orders.py": "router = APIRouter()\n"})
        self.assertEqual(detect.python(api).dominant, "api-layers")

    def test_a_pattern_with_no_profile_is_named(self) -> None:
        root = write(
            self.tmp / "mobx",
            {f"src/s{i}.ts": "makeAutoObservable(this);\n" for i in range(5)},
        )
        report = detect.react(root)
        self.assertEqual((report.dominant, report.status), ("MobX", detect.OTHER))

    def test_sources_skip_build_output_and_share_files(self) -> None:
        root = write(
            self.tmp / "app",
            {
                "dist/assets/x.ts": "createSlice()\n",
                "node_modules/x/index.ts": "createSlice()\n",
                ".next/y.ts": "createSlice()\n",
                "src/a.ts": "a\n",
                "vite.config.ts": "export default {};\n",
            },
        )
        sources = Sources(root)
        self.assertEqual([f.rel for f in sources.files(".ts")], ["src/a.ts", "vite.config.ts"])
        both = sources.files(".ts", "vite.config.ts")
        self.assertEqual([f.rel for f in both], ["src/a.ts", "vite.config.ts"])


class QuestionTests(TempHomeTestCase):
    def report(self, counts: dict[str, int], others: dict[str, int] | None = None, files: int = 50):
        return detect.Report("react", "state units", counts, others or {}, files=files)

    def test_clean_is_confirmed_in_one_answer(self) -> None:
        prompter, _ = scripted([""])
        self.assertEqual(
            ask_architecture(prompter, self.report({"redux-toolkit": 9, "feature-query": 1})),
            "redux-toolkit",
        )
        prompter, _ = scripted(["n", "1"])
        choice = ask_architecture(prompter, self.report({"redux-toolkit": 9, "feature-query": 1}))
        self.assertEqual(choice, "feature-query")

    def test_new_project_defaults_to_the_recommended_profile(self) -> None:
        prompter, said = scripted([""])
        self.assertEqual(ask_architecture(prompter, self.report({}, files=3)), "feature-query")
        self.assertTrue(any("recommended for new projects" in line for line in said))

    def test_mixed_defaults_to_the_most_used_and_offers_the_own_pattern(self) -> None:
        prompter, said = scripted([""])
        choice = ask_architecture(prompter, self.report({"redux-toolkit": 3, "feature-query": 4}))
        self.assertEqual(choice, "feature-query")
        self.assertTrue(any(OWN_PATTERN in line for line in said))
        self.assertTrue(any("new code only" in line for line in said))

    def test_other_and_unclear_default_to_the_own_pattern(self) -> None:
        prompter, said = scripted([""])
        report = detect.Report("react", "state units", {}, {"MobX": 5}, files=40)
        self.assertEqual(ask_architecture(prompter, report), architecture.EXISTING)
        self.assertTrue(any("MobX" in line for line in said))
        prompter, said = scripted(["2"])
        self.assertEqual(ask_architecture(prompter, self.report({})), "feature-query")
        self.assertTrue(any("No known pattern" in line for line in said))

    def test_a_previous_choice_is_the_default(self) -> None:
        prompter, _ = scripted([""])
        report = self.report({"redux-toolkit": 9, "feature-query": 1})
        self.assertEqual(
            ask_architecture(prompter, report, current="feature-query"), "feature-query"
        )


class SetupAndScanTests(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        home = str(self.tmp / "user")
        self._env = mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home})
        self._env.start()

    def tearDown(self) -> None:
        self._env.stop()
        super().tearDown()

    def test_setup_saves_the_choice_and_the_scan_marks_it_confirmed(self) -> None:
        root = react_project(make_repo(self.tmp / "app"), query=0, redux=5)
        prompter, said = scripted([])
        cfg = setup_project(prompter, root)
        self.assertEqual(cfg["architecture"], {"react": "redux-toolkit"})
        saved = config.load_project(ProjectPaths(root))
        self.assertEqual(saved["architecture"], {"react": "redux-toolkit"})
        understanding = ProjectPaths(root).understanding.read_text(encoding="utf-8")
        self.assertIn("React, new code: Redux Toolkit and RTK Query [confirmed]", understanding)
        self.assertIn(
            "Redux Toolkit and RTK Query in 5 of 5 state units (100%) [detected]", understanding
        )
        agents = (root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("Architecture for new code: React: Redux Toolkit and RTK Query", agents)
        self.assertTrue(any("React architecture:" in line for line in said))

    def test_scan_without_a_choice_says_so(self) -> None:
        root = react_project(make_repo(self.tmp / "app"), query=2, redux=2)
        text = scan(root)
        self.assertIn("[unsure]", text)
        self.assertIn("New code: not chosen yet", text)

    def test_generator_leaves_the_lead_line_out_without_a_choice(self) -> None:
        root = make_repo(self.tmp / "app")
        generator.sync_project(root, {"lead": {"name": "Nour"}})
        self.assertNotIn("Architecture for new code", (root / "AGENTS.md").read_text())


class DoctorTests(TempHomeTestCase):
    def test_doctor_names_the_choice_or_asks_for_one(self) -> None:
        from web_harness.doctor import architecture_checks

        lines = architecture_checks(
            ["react", "python"], {"architecture": {"react": "redux-toolkit"}}
        )
        self.assertEqual([line.ok for line in lines], [True, None])
        self.assertIn("Redux Toolkit and RTK Query", lines[0].render())
        self.assertIn("setup project", lines[1].render())


class CliTests(TempHomeTestCase):
    def run_cli(self, *argv: str, root: Path | None = None) -> tuple[int, str]:
        out = io.StringIO()
        with (
            mock.patch("web_harness.cli.find_project_root", return_value=root),
            mock.patch("sys.stdout", out),
        ):
            code = main(list(argv))
        return code, out.getvalue()

    def test_list_profile_and_show(self) -> None:
        code, out = self.run_cli("architecture", "list")
        self.assertEqual(code, 0)
        self.assertIn("react/redux-toolkit", out)
        self.assertIn("python/django-services", out)
        code, out = self.run_cli("arch", "profile", "vue/composition-pinia")
        self.assertEqual(code, 0)
        self.assertIn("## Rules for agents", out)
        self.assertIn("https://", out)
        self.assertEqual(self.run_cli("arch", "profile", "vue/nope")[0], 1)
        root = react_project(make_repo(self.tmp / "app"), query=0, redux=3)
        paths = ProjectPaths(root).ensure()
        config.save_project({"architecture": {"react": "redux-toolkit"}}, paths)
        code, out = self.run_cli("architecture", root=root)
        self.assertEqual(code, 0)
        self.assertIn("New code: Redux Toolkit and RTK Query", out)
        self.assertIn("What the agents are told", out)

    def test_config_set_writes_architecture_to_the_project(self) -> None:
        root = react_project(make_repo(self.tmp / "app"), query=0, redux=1)
        ProjectPaths(root).ensure()
        code, out = self.run_cli("config", "set", "architecture.react", '"mvx"', root=root)
        self.assertEqual(code, 1)
        self.assertIn("must be one of", out)
        code, _ = self.run_cli("config", "set", "architecture.react", '"redux-toolkit"', root=root)
        self.assertEqual(code, 0)
        self.assertEqual(
            config.load_project(ProjectPaths(root))["architecture"], {"react": "redux-toolkit"}
        )
        self.assertNotIn("architecture", config.load_global())


if __name__ == "__main__":
    import unittest

    unittest.main()
