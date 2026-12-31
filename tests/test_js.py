"""JavaScript and TypeScript: the project model, the import graph, the zero-token checks
and the translations detector."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any
from unittest import mock, skipUnless

from web_harness import proc
from web_harness.core import flow, snapshot
from web_harness.core.tasks import Size
from web_harness.detectors.base import build_context
from web_harness.doctor import project_checks
from web_harness.platforms import detect
from web_harness.platforms.browser import app, e2e
from web_harness.platforms.common import Paths
from web_harness.platforms.js import build, checks
from web_harness.platforms.js import doctor as js_doctor
from web_harness.platforms.js import project as js_project
from web_harness.platforms.js.graph import ImportGraph
from web_harness.platforms.results import CheckResult
from web_harness.scan import scan
from web_harness.setup.prompts import Prompter
from web_harness.setup.wizard import setup_project

from . import test_flow as flow_tests
from .helpers import TempHomeTestCase, git, make_repo

PACKAGE = {
    "name": "shop",
    "private": True,
    "scripts": {"dev": "vite", "build": "vite build", "test": "vitest run"},
    "dependencies": {
        "react": "19.3.1",
        "react-dom": "19.3.1",
        "react-router": "^7.0.0",
        "zustand": "^5.0.0",
        "i18next": "^25.0.0",
    },
    "devDependencies": {"typescript": "^7.1.0", "vite": "^8.0.0", "vitest": "^5.1.0"},
}
TSCONFIG = """{
  // comments and trailing commas are fine here
  "compilerOptions": {
    "paths": { "@/*": ["./src/*"], },
  },
}
"""
FILES = {
    ".gitignore": "node_modules/\ndist/\n",
    "package.json": json.dumps(PACKAGE, indent=2),
    "package-lock.json": "{}\n",
    "tsconfig.json": TSCONFIG,
    "eslint.config.js": "module.exports = [];\n",
    ".prettierrc.js": "module.exports = {singleQuote: true};\n",
    "index.html": "<div id=root></div>\n",
    "src/App.tsx": "import { Cart } from './cart';\nexport default function App() {}\n",
    "src/cart.ts": "import { price } from '@/price';\nexport const Cart = price;\n",
    "src/price.ts": "export const price = 1;\n",
    "src/Button.tsx": "export const Button = 1;\n",
    "src/Button.css": ".b { color: red; }\n",
    "src/screen/index.tsx": "import { Button } from '../Button';\nexport default 1;\n",
    "src/orphan.ts": "export const orphan = 1;\n",
    "src/locales/en.json": json.dumps({"home": {"title": "Home"}}),
    "src/locales/ar.json": json.dumps({"home": {"title": "الرئيسية"}}, ensure_ascii=False),
    "__tests__/cart.test.ts": "import { Cart } from '../src/cart';\ntest('x', () => {});\n",
}
TOOLS = {
    "typescript": {"tsc": "./bin/tsc"},
    "eslint": {"eslint": "./bin/eslint.js"},
    "prettier": "./bin/prettier.cjs",
    "vitest": "./vitest.mjs",
    "jest": "./bin/jest.js",
}
REAL_RUN = proc.run  # git keeps working while the JavaScript tools are faked


def write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def install(root: Path) -> None:
    """A node_modules folder with the tools (their command files only)."""
    for name, bin_field in TOOLS.items():
        manifest = {"name": name, "version": "1.2.3", "bin": bin_field}
        write(root, {f"node_modules/{name}/package.json": json.dumps(manifest)})
        targets = bin_field.values() if isinstance(bin_field, dict) else [bin_field]
        for target in targets:
            write(root, {f"node_modules/{name}/{target}": "// cli\n"})


def shop(root: Path) -> Path:
    write(root, FILES)
    install(root)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    return root


def result(stdout: str = "", code: int = 0, stderr: str = "") -> proc.Result:
    return proc.Result([], code, stdout, stderr, 0.1)


def assertion(
    name: str, status: str = "passed", message: str = "", line: int = 3
) -> dict[str, Any]:
    return {
        "fullName": name,
        "title": name,
        "status": status,
        "failureMessages": [message] if message else [],
        "location": {"line": line, "column": 1},
    }


class FakeNode:
    """Answers the JavaScript tools from a script, and records them."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.calls: list[list[str]] = []
        self.tsc = ""
        self.eslint: list[dict[str, Any]] = []
        self.unformatted: list[str] = []
        self.formatted_before: dict[str, bool] = {}
        self.sample_formatted = True
        self.report: dict[str, Any] = {"numTotalTestSuites": 1, "testResults": []}
        self.built = result("built")

    def __call__(self, argv: list[str], **kw: Any) -> proc.Result:
        name = Path(argv[1]).name if len(argv) > 1 else ""
        if argv[0] == "git":
            return REAL_RUN(argv, **kw)
        self.calls.append(argv)
        assert kw.get("env", {}).get("NEXT_TELEMETRY_DISABLED") == "1", argv
        if argv[0] == "node" and name == "tsc":
            return result(self.tsc, 2 if self.tsc else 0)
        if argv[0] == "node" and name == "eslint.js":
            files = [a for a in argv[2:] if not a.startswith("-") and a != "json"]
            report = [
                item
                for item in self.eslint
                if any(item["filePath"].replace("\\", "/").endswith(f) for f in files)
            ]
            errors = any(m.get("severity") == 2 for item in report for m in item["messages"])
            return result(json.dumps(report), 1 if errors else 0)
        if argv[0] == "node" and name == "prettier.cjs":
            if "--stdin-filepath" in argv:
                path = argv[argv.index("--stdin-filepath") + 1]
                text = kw.get("input_text", "")
                return result(text if self.formatted_before.get(path) else text + " ", 0)
            files = argv[3:]
            if not any(f in self.unformatted for f in files):
                if self.sample_formatted:
                    return result("")
                return result("".join(f"{f}\n" for f in files), 1)
            return result("".join(f"{f}\n" for f in files if f in self.unformatted), 1)
        if argv[0] == "node" and name in ("vitest.mjs", "jest.js"):
            out = next(a for a in argv if a.startswith("--outputFile="))
            Path(out.split("=", 1)[1]).write_text(json.dumps(self.report), encoding="utf-8")
            failed = any(s.get("status") == "failed" for s in self.report["testResults"])
            return result("", 1 if failed else 0)
        if argv[0] == "/bin/npm":
            write(self.root, {"dist/assets/app.js": "export const a = 1;\n" * 2000})
            write(self.root, {"dist/theme.js/route.js": ""})  # a route like /theme.js
            write(self.root, {"next-env.d.ts": "// for the build\n"})
            return self.built
        raise AssertionError(f"unexpected command {argv}")

    def tools(self) -> list[str]:
        return [
            Path(argv[1]).name if argv[0] == "node" else Path(argv[0]).name for argv in self.calls
        ]


class ShopCase(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = shop(make_repo(self.tmp / "shop")).resolve()
        project = js_project.load(self.root)
        assert project is not None
        self.project = project
        self.base = snapshot.write_tree(self.root)

    def context(self) -> Any:
        return build_context(self.root, self.base, snapshot.write_tree(self.root))

    def changes(self) -> list[tuple[str, str]]:
        return [(c.path, c.status) for c in self.context().changes]


class ProjectTests(ShopCase):
    def test_the_project(self) -> None:
        project = self.project
        self.assertEqual(project.manager, "npm")
        self.assertFalse(project.workspace)
        [package] = project.packages
        self.assertEqual(package.framework, ("React", "react"))
        self.assertTrue(package.typescript and package.eslint and package.prettier)
        self.assertEqual((package.test_runner, package.e2e), ("vitest", ""))
        script = js_project.tool(self.root, "typescript", "tsc")
        self.assertEqual(script, self.root / "node_modules/typescript/bin/tsc")
        self.assertEqual(
            js_project.tool(self.root, "vitest"), self.root / "node_modules/vitest/vitest.mjs"
        )
        self.assertIsNone(js_project.tool(self.root, "stylelint"))
        self.assertEqual(js_project.package_version(self.root, "vitest"), "1.2.3")

    def test_frameworks_and_managers(self) -> None:
        for dependency, label, platform in (
            ("next", "Next.js", "next"),
            ("nuxt", "Nuxt", "vue"),
            ("@sveltejs/kit", "SvelteKit", "svelte"),
            ("@angular/core", "Angular", "angular"),
            ("@nestjs/core", "NestJS", "node"),
            ("astro", "Astro", "web"),
        ):
            package = {**PACKAGE, "dependencies": {dependency: "1", "react-dom": "19"}}
            write(self.root, {"package.json": json.dumps(package)})
            project = js_project.load(self.root)
            assert project is not None
            self.assertEqual(project.packages[0].framework, (label, platform))
            self.assertEqual(detect.detect(self.root).platforms, [platform])
        (self.root / "package-lock.json").unlink()
        for lock, manager in (
            ("bun.lock", "bun"),
            ("yarn.lock", "yarn"),
            ("pnpm-lock.yaml", "pnpm"),
        ):
            write(self.root, {lock: ""})
            project = js_project.load(self.root)
            assert project is not None
            self.assertEqual(project.manager, manager)

    def test_a_workspace_leaves_capacitor_apps_alone(self) -> None:
        write(
            self.root,
            {
                "package.json": '{"private": true, "workspaces": ["apps/*", "packages/*"]}',
                "apps/web/package.json": '{"name": "web", "dependencies": '
                '{"next": "16", "@shop/ui": "workspace:*"}}',
                "apps/phone/package.json": '{"name": "phone", "dependencies": '
                '{"@capacitor/core": "8"}}',
                "packages/ui/package.json": '{"name": "@shop/ui"}',
            },
        )
        project = js_project.load(self.root)
        assert project is not None
        self.assertTrue(project.workspace)
        self.assertEqual(project.skipped_mobile, ["apps/phone"])
        ui = project.by_name["@shop/ui"]
        self.assertEqual([p.rel for p in project.dependents(ui)], ["apps/web"])
        found = project.package_for("apps/web/app/page.tsx")
        self.assertEqual(found.rel if found else None, "apps/web")
        self.assertEqual(detect.detect(self.root).platforms, ["next"])

    def test_a_react_native_app_is_checked_but_not_opened_or_built(self) -> None:
        write(
            self.root,
            {
                "package.json": '{"dependencies": {"expo": "58", "react-native": "0.88"}, '
                '"devDependencies": {"typescript": "6", "jest": "30"}, '
                '"scripts": {"start": "expo start", "build": "eas build", "test": "jest"}, '
                '"jest": {"preset": "jest-expo"}}',
                "tsconfig.json": "{}",
                "src/cart.ts": "export const total = 1;",
            },
        )
        project = js_project.load(self.root)
        assert project is not None
        [item] = checks.plan_checks(project, [("src/cart.ts", "M")]).packages
        self.assertTrue(item.typecheck)
        self.assertEqual((item.tests, item.build), (["src/cart.ts"], ""))
        self.assertEqual(app.candidates(self.root), [])
        found = detect.detect(self.root)
        self.assertEqual(found.platforms, [])
        self.assertIn("a phone app (Expo)", found.notes[0])

    def test_an_angular_template_is_type_checked(self) -> None:
        root = self.tmp / "alone"
        write(
            root,
            {
                "package.json": '{"dependencies": {"@angular/core": "22"}, '
                '"devDependencies": {"typescript": "6", "@angular/compiler-cli": "22"}}',
                "tsconfig.json": "{}",
                "src/app/app.ts": "export class App {}",
                "src/app/app.html": "<p></p>",
                "src/index.html": "<p></p>",
            },
        )
        project = js_project.load(root)
        assert project is not None
        plan = checks.plan_checks(project, [("src/app/app.html", "M")])
        self.assertTrue(plan.packages[0].typecheck)
        self.assertLessEqual({"src/app/app.html", "src/app/app.ts"}, plan.reached)
        self.assertEqual(checks.plan_checks(project, [("src/index.html", "M")]).packages, [])

    def test_code_in_another_language_is_named_as_not_checked(self) -> None:
        self.assertIn("2 Go file(s)", detect.unchecked(["a.go", "b/c.go", "d.ts"]))
        self.assertEqual(detect.unchecked(["d.ts", "e.py", "README.md"]), "")

    def alone(self, files: dict[str, str]) -> js_project.JsProject:
        """A project of its own, without the tools of the shop."""
        root = self.tmp / "alone"
        shutil.rmtree(root, ignore_errors=True)
        write(root, files)
        project = js_project.load(root)
        assert project is not None
        return project

    @skipUnless(shutil.which("node"), "Node.js is not installed")
    def test_a_script_no_linter_reads_must_at_least_parse(self) -> None:
        unclosed = "export function a() {\n  return 1;\n\nexport function b() {}\n"
        broken = {
            "a.js": ("const = 1;\n", 1),
            "module.js": ('import x from "./a.js";\nconst = 1;\n', 2),
            "unclosed.js": (unclosed, 4),
            "unclosed.mjs": (unclosed, 4),
            "kind.cjs": ('import x from "./a.js";\n', 1),
        }
        fine = {
            "b.js": 'import x from "./a.js";\nexport default await x;\n',
            "c.js": 'const x = require("./a.js");\nif (x) return;\n',
            "d.cjs": "module.exports = 1;\n",
        }
        unread = {
            "tags.js": "export const App = () => <View></View>;\n",
            "flow.js": "// @flow\nconst a: number = 1;\n",
            "django.js": "const user = {{ user.id }};\n",
        }
        files = {**{name: text for name, (text, _) in broken.items()}, **fine, **unread}
        for kind in ("", '"type": "module", '):
            manifest = f'{{{kind}"dependencies": {{"react": "19"}}}}'
            project = self.alone({"package.json": manifest, **files})
            plan = checks.plan_checks(project, [(name, "A") for name in files])
            problems, [note] = checks.syntax(plan.packages[0])
            self.assertEqual(
                {(p.file, p.line) for p in problems}, {(n, line) for n, (_, line) in broken.items()}
            )
            self.assertIn("3 file(s)", note)

    def test_the_syntax_check_needs_no_packages(self) -> None:
        project = self.alone({"package.json": '{"dependencies": {"x": "1"}}', "a.js": "let a;\n"})
        [item] = checks.plan_checks(project, [("a.js", "M")]).packages
        self.assertFalse(item.needs_packages)

    def test_an_angular_template_and_its_script_go_together(self) -> None:
        project = self.alone(
            {
                "package.json": '{"dependencies": {"@angular/core": "22"}, "scripts": '
                '{"test": "jest"}, "devDependencies": {"@angular/compiler-cli": "22"}}',
                "tsconfig.json": "{}",
                "src/a.component.ts": "export class A {}",
                "src/a.component.html": "<p></p>",
            }
        )
        [item] = checks.plan_checks(project, [("src/a.component.html", "M")]).packages
        self.assertEqual(item.tests, ["src/a.component.ts"], "no test imports a template")
        plan = checks.plan_checks(project, [("src/a.component.ts", "M")])
        self.assertIn("src/a.component.html", plan.reached)

    def test_a_phone_app_next_to_a_web_app(self) -> None:
        expo = (
            '{"name": "phone", "dependencies": {"expo": "58"}, "scripts": {"build": "eas build"}}'
        )
        files = {
            "mobile/package.json": expo,
            "mobile/yarn.lock": "",
            "mobile/playwright.config.ts": "",
            "web/package.json": '{"name": "web", "dependencies": {"next": "16"}}',
            "web/package-lock.json": "{}",
            "web/playwright.config.ts": "",
        }
        project = self.alone(files)
        self.assertEqual(project.manager, "npm")
        owner = e2e.package(project.root)
        self.assertEqual(owner.rel if owner else None, "web")
        phone = project.by_name["phone"]
        self.assertEqual(build.why(phone, [("mobile/a.ts", "M")], "always"), "")
        for beside, expected in (
            ({"site/index.html": ""}, ["web"]),
            ({"api/package.json": '{"name": "api", "dependencies": {"zod": "4"}}'}, ["web"]),
            ({"mobile/web/index.html": ""}, []),
            ({"lib/package.json": '{"name": "lib"}', "mobile/package.json": expo.replace(
                '"expo"', '"lib": "*", "expo"')}, []),
            ({"package.json": '{"workspaces": ["mobile"]}'}, []),
        ):  # fmt: skip
            alone = self.alone({"mobile/package.json": expo, **beside})
            self.assertEqual(detect.detect(alone.root).platforms, expected, beside)

    def test_react_native_in_a_web_app_or_a_library(self) -> None:
        web = '{"dependencies": {"react-dom": "19", "react-native": "1", "vite": "8"}}'
        self.assertEqual(self.alone({"package.json": web}).packages[0].framework[0], "React")
        peer = (
            '{"peerDependencies": {"react-native": "*"}, '
            '"peerDependenciesMeta": {"react-native": {"optional": true}}}'
        )
        self.assertFalse(self.alone({"package.json": peer}).packages[0].native)
        phone = '{"dependencies": {"react-dom": "19", "react-native": "1"}}'
        self.assertTrue(self.alone({"package.json": phone}).packages[0].native)

    def test_node_versions(self) -> None:
        self.assertTrue(js_project.satisfies("22.11.0", ">=18"))
        self.assertFalse(js_project.satisfies("16.20.0", ">= 18"))
        self.assertTrue(js_project.satisfies("20.1.0", "^20.0.0"))
        self.assertFalse(js_project.satisfies("22.1.0", "20.x"))
        self.assertTrue(js_project.satisfies("22.1.0", "18 || 20 || 22"))
        self.assertTrue(js_project.satisfies("20.1.0", "lts/*"))
        self.assertIsNone(js_project.satisfies("20.1.0", "something odd"))
        write(self.root, {".nvmrc": "v20.11.1\n"})
        self.assertEqual(js_project.wanted_node(self.root), "20.11.1")

    def test_translation_files(self) -> None:
        self.assertEqual(js_project.locale_of("src/locales/en.json"), "en")
        self.assertEqual(js_project.locale_of("locales/pt-BR/common.json"), "pt-BR")
        self.assertEqual(js_project.locale_of("app.json"), "")
        self.assertEqual(js_project.locale_of("src/config.json"), "")
        groups = js_project.translation_files(
            [
                "src/locales/en.json",
                "src/locales/ar.json",
                "i18n/en/common.json",
                "i18n/ar/common.json",
                "i18n/fr/common.json",
                "data/de.json",  # one language only: not a group
                "app.json",
            ]
        )
        self.assertEqual(
            groups,
            {
                "src/locales/*.json": ["src/locales/ar.json", "src/locales/en.json"],
                "i18n/*/common.json": [
                    "i18n/ar/common.json",
                    "i18n/en/common.json",
                    "i18n/fr/common.json",
                ],
            },
        )


class GraphTests(ShopCase):
    def test_what_a_change_reaches(self) -> None:
        graph = ImportGraph(self.project)
        self.assertEqual(
            graph.reached({"src/price.ts"}),
            {"src/price.ts", "src/cart.ts", "src/App.tsx", "__tests__/cart.test.ts"},
        )
        self.assertEqual(
            graph.reached({"src/Button.tsx"}), {"src/Button.tsx", "src/screen/index.tsx"}
        )
        self.assertEqual(graph.reached({"src/orphan.ts"}), {"src/orphan.ts"})

    def test_an_import_means_every_platform_file(self) -> None:
        write(self.root, {"src/Button.ios.tsx": "", "src/Only.android.tsx": ""})
        write(self.root, {"src/user.ts": 'import "./Only";\n'})
        graph = ImportGraph(self.project)
        self.assertIn("src/screen/index.tsx", graph.reached({"src/Button.ios.tsx"}))
        self.assertIn("src/screen/index.tsx", graph.reached({"src/Button.tsx"}))
        self.assertIn("src/user.ts", graph.reached({"src/Only.android.tsx"}))


class PlanTests(ShopCase):
    def plan(self, **cfg: Any) -> checks.JsPlan:
        return checks.plan_checks(self.project, self.changes(), cfg)

    def test_a_change_in_the_app_code(self) -> None:
        write(self.root, {"src/price.ts": "export const price = 2;\n"})
        plan = self.plan()
        [item] = plan.packages
        self.assertTrue(item.typecheck)
        self.assertIn("src/App.tsx", plan.reached)
        self.assertEqual((item.lint, item.format, item.tests), (["src/price.ts"],) * 3)
        self.assertEqual((item.build, item.setup), ("", False))
        self.assertEqual(
            plan.tasks,
            [
                "tsc: types",
                "lint: 1 file(s)",
                "formatting: 1 file(s)",
                "vitest tests: related to 1 file(s)",
            ],
        )

    def test_setup_and_the_definition_of_done(self) -> None:
        write(self.root, {"package-lock.json": '{"x": 1}\n'})
        plan = self.plan()
        self.assertEqual(
            plan.tasks,
            [
                "tsc: types",
                "vitest tests: all",
                "production build (package-lock.json changed)",
            ],
        )
        self.assertEqual(self.plan(checks={"definition_of_done": ["impacted_tests"]}).tasks,
                         ["vitest tests: all"])  # fmt: skip
        self.assertNotIn("build", " ".join(self.plan(web={"build": "never"}).tasks))

    def test_nothing_to_check(self) -> None:
        write(self.root, {"LICENSE": "MIT\n"})
        self.assertEqual(self.plan().tasks, [])

    def test_when_the_production_build_runs(self) -> None:
        package = {**PACKAGE, "dependencies": {"next": "16", "react-dom": "19"}}
        write(self.root, {"package.json": json.dumps(package)})
        project = js_project.load(self.root)
        assert project is not None
        [item] = project.packages
        write(self.root, {"src/form.tsx": "'use client';\nexport const x = 1;\n"})
        for path, status, reason in (
            ("app/cart/page.tsx", "M", "a route changed"),
            ("app/cart/page.tsx", "A", "a route was added"),
            ("next.config.ts", "M", "next.config.ts changed"),
            ("src/form.tsx", "M", "a client or server file changed"),
            ("src/price.ts", "M", ""),
        ):
            self.assertEqual(build.why(item, [(path, status)], "auto"), reason, path)
        self.assertEqual(build.why(item, [("src/price.ts", "M")], "never"), "")

    def test_build_scripts_that_deploy_never_run(self) -> None:
        [item] = self.project.packages
        self.assertEqual(build.refuse(item), "")
        write(self.root, {".gitignore": "node_modules/\n"})
        self.assertIn("dist/ is not ignored by git", build.refuse(item))
        package = {**PACKAGE, "scripts": {"build": "vite build && wrangler deploy"}}
        write(self.root, {"package.json": json.dumps(package)})
        project = js_project.load(self.root)
        assert project is not None
        self.assertIn("also does more than build", build.refuse(project.packages[0]))


class RunTests(ShopCase):
    def setUp(self) -> None:
        super().setUp()
        self.fake = FakeNode(self.root)
        patchers = [
            mock.patch.object(checks.proc, "run", side_effect=self.fake),
            mock.patch.object(checks, "node", return_value="node"),
            mock.patch.object(build.shutil, "which", return_value="/bin/npm"),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def check(self, done: tuple[str, ...] = ("compile", "lint", "impacted_tests", "style")) -> Any:
        cfg = {"checks": {"definition_of_done": list(done)}}
        outcome = checks.check(self.root, self.context(), cfg, timeout_s=60, wait_for_lock_s=5)
        assert outcome is not None
        return outcome

    def test_missing_packages_stop_only_their_own_package(self) -> None:
        phone = '{"name": "phone", "dependencies": {"expo": "58"}, "scripts": {"test": "jest"}}'
        write(self.root, {"phone/package.json": phone, "phone/a.ts": "export const a = 1;\n"})
        write(self.root, {"src/price.ts": "export const price = 2;\n"})
        real = checks.node_modules
        missing = lambda folder: None if folder.name == "phone" else real(folder)  # noqa: E731
        with mock.patch.object(checks, "node_modules", side_effect=missing):
            outcome = self.check()
        self.assertIn("vitest.mjs", self.fake.tools(), "the web app is checked")
        self.assertEqual(outcome.status, "ENVIRONMENT")
        self.assertIn("not installed in phone", outcome.problems[0].message)

    def test_a_passing_run(self) -> None:
        write(self.root, {"src/price.ts": "export const price = 2;\n"})
        outcome = self.check()
        self.assertEqual(outcome.status, "PASS", outcome.problems)
        self.assertEqual(self.fake.tools(), ["tsc", "eslint.js", "prettier.cjs", "vitest.mjs"])
        vitest = self.fake.calls[-1]
        self.assertEqual(vitest[2], "related")
        self.assertIn("--run", vitest)
        self.assertEqual(vitest[-1], str(self.root / "src/price.ts"))
        self.assertEqual(
            self.fake.calls[0][2:],
            ["--noEmit", "--pretty", "false", "-p", "tsconfig.json", "--incremental", "false"],
        )

    def test_jest(self) -> None:
        package = {**PACKAGE, "scripts": {"test": "jest"}, "jest": {}}
        write(self.root, {"package.json": json.dumps(package)})
        git(self.root, "commit", "-qam", "jest")
        self.base = snapshot.write_tree(self.root)
        write(self.root, {"src/price.ts": "export const price = 2;\n"})
        self.assertEqual(self.check(("impacted_tests",)).status, "PASS")
        jest = self.fake.calls[-1]
        self.assertEqual(Path(jest[1]).name, "jest.js")
        self.assertIn("--ci", jest)
        self.assertEqual(jest[-2:], ["--findRelatedTests", str(self.root / "src/price.ts")])

    def test_type_errors_in_reached_code_stop_the_run(self) -> None:
        write(self.root, {"src/price.ts": "export const price = '2';\n"})
        self.fake.tsc = (
            f"{self.root}/src/cart.ts(2,14): error TS2322: Type 'string' is not assignable to "
            "type 'number'.\n  The expected type comes from here.\n"
            "src/orphan.ts(1,1): error TS2304: Cannot find name 'x'.\n"
        )
        outcome = self.check()
        self.assertEqual(outcome.status, "FAIL")
        [problem] = outcome.problems
        self.assertEqual((problem.kind, problem.file, problem.line), ("compile", "src/cart.ts", 2))
        self.assertIn("(TS2322)", problem.message)
        self.assertTrue(any("first: src/orphan.ts:1" in note for note in outcome.notes))
        self.assertIn("Tests and builds did not run: fix the errors above first.", outcome.notes)
        self.assertNotIn("vitest.mjs", self.fake.tools())

    def test_a_broken_tsconfig(self) -> None:
        write(self.root, {"src/price.ts": "export const price = 2;\n"})
        self.fake.tsc = (
            "error TS5083: Cannot read file '/x/node_modules/@tsconfig/vite-react/tsconfig.json'.\n"
        )
        outcome = self.check()
        self.assertEqual(outcome.status, "ENVIRONMENT")
        self.assertIn("TS5083", outcome.problems[0].message)

    def test_an_old_option_in_a_project_that_never_type_checks(self) -> None:
        old = (
            "tsconfig.json(4,5): error TS5101: Option 'baseUrl' is deprecated and will stop "
            "functioning in TypeScript 7.0. Specify compilerOption "
            '\'"ignoreDeprecations": "6.0"\' to silence this error.\n'
        )
        write(self.root, {"src/price.ts": "export const price = 2;\n"})
        self.fake.tsc = old
        self.check(("compile",))
        runs = [c for c in self.fake.calls if "--ignoreDeprecations" in c]
        self.assertEqual(runs, [], "its own TypeScript says so to the project too")
        package = json.loads((self.root / "package.json").read_text(encoding="utf-8"))
        for deps in ("dependencies", "devDependencies"):
            package.get(deps, {}).pop("typescript", None)
        write(self.root, {"package.json": json.dumps(package)})
        self.check(("compile",))
        runs = [c for c in self.fake.calls if "--ignoreDeprecations" in c]
        self.assertEqual([c[-2:] for c in runs], [["--ignoreDeprecations", "6.0"]])

    def test_lint_counts_on_added_lines_and_parse_errors(self) -> None:
        write(
            self.root,
            {
                "src/cart.ts": (
                    "import { price } from '@/price';\nexport const Cart = price;\nconst a = 1;\n"
                ),
                "src/fresh.ts": "export const = ;\n",
            },
        )
        self.fake.eslint = [
            {
                "filePath": str(self.root / "src/cart.ts"),
                "messages": [
                    {
                        "ruleId": "no-unused-vars",
                        "severity": 2,
                        "message": "'a' is unused.",
                        "line": 3,
                    },
                    {"ruleId": "eqeqeq", "severity": 1, "message": "Use ===.", "line": 1},
                    {"ruleId": None, "severity": 1, "message": "File ignored because ..."},
                ],
            },
            {
                "filePath": str(self.root / "src/fresh.ts"),
                "messages": [
                    {
                        "ruleId": None,
                        "fatal": True,
                        "severity": 2,
                        "message": "Parsing error: x",
                        "line": 1,
                    }
                ],
            },
        ]
        outcome = self.check(("lint", "style"))
        self.assertEqual(
            [(p.kind, p.file, p.line) for p in outcome.problems],
            [("lint", "src/cart.ts", 3), ("compile", "src/fresh.ts", 1)],
        )
        self.assertNotIn("tsc", self.fake.tools(), "types are checked only with compile")

    def test_formatting_only_where_the_project_formats(self) -> None:
        write(
            self.root,
            {
                "src/price.ts": 'export const price = "2";\n',
                "src/orphan.ts": 'export const orphan = "1";\n',
                "src/new.ts": 'export const fresh = "1";\n',
            },
        )
        self.fake.unformatted = ["src/price.ts", "src/orphan.ts", "src/new.ts"]
        self.fake.formatted_before = {"src/price.ts": True}
        outcome = self.check(("style",))
        self.assertEqual(sorted(p.file for p in outcome.problems), ["src/new.ts", "src/price.ts"])
        self.assertIn(
            "npx prettier --write src/new.ts",
            outcome.problems[0].message + outcome.problems[1].message,
        )
        self.fake.sample_formatted = False
        outcome = self.check(("style",))
        self.assertEqual([p.file for p in outcome.problems], ["src/price.ts"])

    def test_failing_tests_and_snapshots(self) -> None:
        write(self.root, {"src/price.ts": "export const price = 2;\n"})
        self.fake.report = {
            "numTotalTestSuites": 2,
            "testResults": [
                {
                    "name": str(self.root / "__tests__/cart.test.ts"),
                    "status": "failed",
                    "message": "",
                    "assertionResults": [
                        assertion(
                            "cart totals",
                            "failed",
                            "Error: expect(received).toBe(expected)\n\nExpected: 3\n"
                            "Received: 2\n    at Object.<anonymous> (x.ts:2:1)",
                        ),
                        assertion(
                            "cart renders",
                            "failed",
                            "Error: expect(received).toMatchSnapshot()\n\n"
                            "Snapshot name: `cart renders 1`",
                            9,
                        ),
                        assertion("cart empty"),
                    ],
                },
                {
                    "name": str(self.root / "__tests__/broken.test.ts"),
                    "status": "failed",
                    "message": "  ● Test suite failed to run\n\n    SyntaxError: "
                    "Unexpected token (1:10)\n\n      at Parser ("
                    + str(self.root / "src/broken.ts")
                    + ":1:10)\n",
                    "assertionResults": [],
                },
            ],
        }
        outcome = self.check(("impacted_tests",))
        self.assertEqual(outcome.status, "FAIL")
        first, snapshot_failure, broken = outcome.problems
        self.assertEqual((first.file, first.line), ("__tests__/cart.test.ts", 3))
        self.assertIn("Expected: 3 / Received: 2", first.message)
        self.assertIn("npx vitest -u __tests__/cart.test.ts", snapshot_failure.message)
        self.assertEqual((broken.kind, broken.file, broken.line), ("compile", "src/broken.ts", 1))
        self.assertIn("SyntaxError", broken.message)

    def test_no_related_tests(self) -> None:
        write(self.root, {"src/orphan.ts": "export const orphan = 2;\n"})
        self.fake.report = {"numTotalTestSuites": 0, "testResults": []}
        outcome = self.check(("impacted_tests",))
        self.assertEqual(outcome.status, "PASS")
        self.assertIn("shop: no tests are related to this change.", outcome.notes)

    def test_packages_must_be_installed(self) -> None:
        shutil.rmtree(self.root / "node_modules")
        write(self.root, {"src/price.ts": "export const price = 2;\n"})
        outcome = self.check()
        self.assertEqual(outcome.status, "ENVIRONMENT")
        self.assertEqual(outcome.problems[0].message, "Packages are not installed: run `npm ci`.")

    def test_the_production_build(self) -> None:
        package = {**PACKAGE, "version": "2"}
        write(self.root, {"package.json": json.dumps(package, indent=2)})
        write(self.root, {"next-env.d.ts": "// for dev\n"})
        outcome = self.check()
        self.assertEqual(outcome.status, "PASS", outcome.problems)
        self.assertEqual(self.fake.calls[-1], ["/bin/npm", "run", "build"])
        self.assertTrue(any("of JavaScript (gzip)" in n for n in outcome.notes), outcome.notes)
        self.assertEqual((self.root / "next-env.d.ts").read_text(), "// for dev\n")
        self.fake.built = result(
            'src/App.tsx (2:7): "missing" is not exported by "src/cart.ts"\nerror during build:\n',
            1,
        )
        outcome = self.check()
        self.assertEqual(outcome.status, "FAIL")
        [problem] = outcome.problems
        self.assertEqual((problem.kind, problem.file, problem.line), ("build", "src/App.tsx", 2))
        self.fake.built = result("Error: getaddrinfo ENOTFOUND cms.example.com\n", 1)
        outcome = self.check()
        self.assertEqual(outcome.status, "PASS", "the network is not the change's fault")
        self.assertTrue(any("could not finish here" in n for n in outcome.notes))

    def test_your_own_checks(self) -> None:
        write(self.root, {"src/price.ts": "export const price = 2;\n"})
        ran = [proc.Result([], 1, "3 dead links\n", "", 0.1)]
        with mock.patch.object(checks.proc, "run", side_effect=ran):
            [problem] = checks.run_extra(self.root, ["npm run links"], 60)
        self.assertEqual(problem.message, "`npm run links` failed: 3 dead links")

    def test_no_node_on_this_computer(self) -> None:
        write(self.root, {"src/price.ts": "export const price = 2;\n"})
        with mock.patch.object(checks, "node", return_value=None):
            outcome = self.check()
        self.assertEqual(outcome.status, "ENVIRONMENT")
        self.assertEqual(outcome.problems[0].message, checks.NO_NODE)


class TranslationTests(ShopCase):
    def test_new_strings_need_every_translation(self) -> None:
        english = {
            "home": {"title": "Home", "subtitle": "Hi"},
            "items_one": "1",
            "items_other": "n",
        }
        arabic = {"home": {"title": "الرئيسية"}, "items_zero": "0", "items_other": "ن"}
        write(
            self.root,
            {
                "src/locales/en.json": json.dumps(english),
                "src/locales/ar.json": json.dumps(arabic, ensure_ascii=False),
            },
        )
        [finding] = checks.translations_parity(self.context())
        self.assertEqual((finding.detector, finding.file), ("i18n", "src/locales/ar.json"))
        self.assertEqual(finding.message, "Missing translations: home.subtitle.")

    def test_many_languages_that_miss_the_same_are_one_finding(self) -> None:
        english = {f"text{number}": "Hi" for number in range(12)}
        languages = {name: {} for name in ("ar", "de", "fr")} | {"es": {"text0": "Hola"}}
        write(
            self.root,
            {
                f"src/locales/{name}.json": json.dumps(texts)
                for name, texts in {"en": english, **languages}.items()
            },
        )
        found = [f.message for f in checks.translations_parity(self.context())]
        self.assertEqual(2, len(found), found)
        self.assertIn("Missing translations in 3 languages (ar, de, fr): text0, text1,", found[0])
        self.assertTrue(found[0].endswith("text7 and 2 more."), found[0])
        self.assertTrue(found[1].startswith("Missing translations: text1, "), found[1])

        write(self.root, {"crowdin.yml": "files: []\n"})  # a service fills them in later
        self.assertEqual([], checks.translations_parity(self.context()))


class ParserTests(TempHomeTestCase):
    """The output of the tools that the runs above do not fake."""

    def test_type_checkers(self) -> None:
        located, general = checks.parse_types(
            '1590680326283 ERROR "src/App.svelte" 1:3 "Type \'x\' is wrong"\n'
            "src/pages/index.astro:5:3 - error ts(2322): Type 'x' is wrong.\n"
            "src/app/app.html:7:9 - error NG8002: Can't bind to 'x'.\n"
            "error TS18003: No inputs were found.\n",
            Paths(self.tmp),
            "apps/web",
        )
        self.assertEqual(
            [(p.file, p.line) for p in located],
            [
                ("apps/web/src/App.svelte", 1),
                ("apps/web/src/pages/index.astro", 5),
                ("apps/web/src/app/app.html", 7),
            ],
        )
        self.assertIn("(TS2322)", located[1].message)
        self.assertEqual(general, ["No inputs were found. (TS18003)"])

    def test_biome(self) -> None:
        [(rule, problem), (other, _)] = checks.parse_github(
            "::error title=lint/style/useConst,file=src/a.ts,line=3,endLine=3,col=1,endColumn=4"
            "::This let declares a variable: use const.\n"
            "::error title=format,file=src/b.ts::File content differs\n",
            Paths(self.tmp),
        )
        self.assertEqual((rule, problem.file, problem.line), ("lint/style/useConst", "src/a.ts", 3))
        self.assertIn("use const", problem.message)
        self.assertEqual(other, "format")


class DoctorScanSetupTests(ShopCase):
    def test_doctor(self) -> None:
        write(self.root, {".nvmrc": "20\n"})
        with (
            mock.patch.object(js_doctor, "node", return_value="node"),
            mock.patch.object(js_doctor.proc, "run", return_value=result("v18.19.0\n")),
        ):
            lines = {c.name: c for c in js_doctor.run(self.root)}
        self.assertFalse(lines["Node.js"].ok)
        self.assertEqual(lines["Node.js"].detail, "Node 18.19.0, but the project asks for 20")
        self.assertEqual(
            lines["JavaScript packages"].detail,
            "installed; checks use tsc 1.2.3, ESLint 1.2.3, Prettier 1.2.3, Vitest 1.2.3",
        )
        with mock.patch.object(js_doctor, "node", return_value=None):
            [missing] = js_doctor.run(self.root)
        self.assertFalse(missing.ok)
        with (
            mock.patch.object(js_doctor, "node", return_value="node"),
            mock.patch.object(js_doctor.proc, "run", return_value=result("v20.11.0\n")),
        ):
            text = "\n".join(line.render() for line in project_checks(self.root))
        self.assertIn("Node 20.11.0", text)

    def test_scan_and_setup(self) -> None:
        text = scan(self.root, {})
        self.assertIn("## JavaScript and TypeScript", text)
        self.assertIn("React 1", text.replace("React 19.3.1", "React 1"))
        self.assertIn("- Checks: tsc, ESLint, Prettier, Vitest", text)
        self.assertIn("State: Zustand; Routing: React Router", text)
        self.assertIn("- Translations with i18next: JSON files in src/locales (ar, en)", text)
        self.assertIn("- Tests: 1 test file", text)
        said: list[str] = []
        asked: list[str] = []

        def ask(question: str) -> str:
            asked.append(question)
            return ""

        home = str(self.tmp / "user")
        with (
            mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}),
            mock.patch.object(js_project, "node", return_value="node"),
        ):
            cfg = setup_project(Prompter(ask=ask, say=said.append), self.root)
        self.assertEqual(cfg["project"]["platforms"], ["react"])
        self.assertEqual(cfg["locales"]["supported"], ["en", "ar"])


class FlowTests(flow_tests.FlowTestCase):
    project_cfg = {"project": {"platforms": ["react"]}}

    def test_the_javascript_checks_run_in_the_pipeline(self) -> None:
        write(
            self.root,
            {
                "package.json": json.dumps(PACKAGE),
                "locales/en.json": json.dumps({"title": "Shop"}),
                "locales/ar.json": json.dumps({"title": "متجر"}, ensure_ascii=False),
            },
        )
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "react")
        seen: list[list[str]] = []

        def fake_check(root: Path, ctx: Any, cfg: dict[str, Any], **_: Any) -> CheckResult:
            seen.append([c.path for c in ctx.changes])
            return CheckResult("PASS", checks.JsPlan(), [], 1.0, unit="steps")

        self.start(Size.S)
        english = json.dumps({"title": "Shop", "pay": "Pay"})
        self.team.implementer.append(flow_tests.edit(("locales/en.json", english)))
        with mock.patch.object(flow.js_checks, "check", side_effect=fake_check):
            outcome = flow.run_pipeline(self.harness())
        self.assertTrue(outcome.ok, outcome.message)
        self.assertEqual(seen, [["locales/en.json"]])
        h = self.harness()
        task = h.store.require_active()
        self.assertEqual(task.latest_receipt("checks")["builds"], {"JavaScript": "PASS"})
        findings = h.load_json(task, "findings.json")
        self.assertIn(("i18n", "locales/ar.json"), [(f["detector"], f["file"]) for f in findings])
