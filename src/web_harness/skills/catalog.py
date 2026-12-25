"""The curated agent skills: official or well-known sources only.

Each skill is pinned to a commit the maintainers reviewed, and to the hash of the files the
installer writes (the `computedHash` of `skills-lock.json`). A new pin comes only with a
new web-harness version, after a new review.

Tiers: "core" is recommended whenever its platform is in the project; "detected" is
recommended when the project uses what it is about; "optional" is only listed.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..sources import Sources


@dataclass(frozen=True)
class Source:
    repo: str  # owner/name on GitHub
    commit: str  # the reviewed commit
    license: str
    publisher: str

    @property
    def url(self) -> str:
        return f"https://github.com/{self.repo}"


@dataclass(frozen=True)
class Skill:
    name: str  # its folder in .agents/skills
    source: Source
    path: str  # its folder in the source repository
    hash: str  # computedHash of the reviewed files
    platforms: tuple[str, ...]
    tier: str  # core, detected or optional
    about: str  # what it helps with, in plain words
    roles: tuple[str, ...] = ("implementer", "qa")
    when: tuple[str, ...] = ()  # project facts that make a detected skill fit (all of them)
    notes: str = ""  # scripts, or steps the team rules do not allow

    @property
    def label(self) -> str:
        return f"{self.name} ({self.source.publisher}, {self.source.license})"


CAVEMAN = Source(
    "JuliusBrussee/caveman",
    "35c0b3066f039a5e49f07faec2585270da15e37f",  # v5.1.0
    "Apache-2.0",
    "Julius Brussee",
)

WEB_QUALITY = Source(
    "addyosmani/web-quality-skills",
    "afa8da942115f2961fdbfa80807ea0b232ff6c00",
    "MIT",
    "Addy Osmani",
)
VERCEL = Source(
    "vercel-labs/agent-skills",
    "18e8440f8e9eebe072fe1617bf19af957e942a97",
    "MIT",
    "Vercel",
)
VUE = Source(
    "vuejs-ai/skills",
    "198f0cd8f7f9c0a3d9b566ccc16de6677519ee78",
    "MIT",
    "the Vue AI community",
)
SVELTE = Source(
    "sveltejs/ai-tools",
    "32e081d9b0e5f444bbdfda1cdad6a67a57275692",
    "MIT",
    "the Svelte team",
)
ANGULAR = Source(
    "angular/skills",
    "d7fa647197e2f4dc35cb66db4d1b0c2d86be13a5",
    "MIT",
    "the Angular team",
)
SHADCN = Source("shadcn-ui/ui", "3f0c4acdb926c227e3d39f500802815f8de261c3", "MIT", "shadcn")
ANTHROPIC = Source(
    "anthropics/skills",
    "719bc4d770751e89b8937629f83a2f87bcdef070",
    "Apache-2.0",
    "Anthropic",
)

REVIEW = ("planner", "qa")
EVERY_PLATFORM = ("next", "react", "vue", "svelte", "angular", "node", "python", "web")
UI = ("next", "react", "vue", "svelte", "angular", "web")
LEAD = ("lead",)  # the Lead's own chat with you, not the team's work

SKILLS: tuple[Skill, ...] = (
    Skill(
        "caveman",
        CAVEMAN,
        "skills/caveman",
        "b51af74aacdadbc3c2d6bb79f05db58dc521854b87f7ffabd48faf286a81ed31",
        EVERY_PLATFORM,
        "core",
        "short chat replies from the Lead: the answer first, every fact kept, in your language",
        roles=LEAD,
        notes="Only the skill, which is plain text. Caveman's own installer also adds a proxy "
        "and usage statistics; web-harness does not install them.",
    ),
    Skill(
        "accessibility",
        WEB_QUALITY,
        "skills/accessibility",
        "c668809f5df57feb87cc06f1bc37fb340d1d92e26bacb6edbeab9258d22e76a5",
        UI,
        "core",
        "pages that work with a keyboard and a screen reader (WCAG 2.2)",
    ),
    Skill(
        "vercel-react-best-practices",
        VERCEL,
        "skills/react-best-practices",
        "5b2570ca07db182833ba721f0f2c4482370a91a2d4b494050c3388fb8efe6a05",
        ("next", "react"),
        "core",
        "fast React and Next.js code: waterfalls, bundle size, server code, re-renders",
    ),
    Skill(
        "vue-best-practices",
        VUE,
        "skills/vue-best-practices",
        "2b4ee45c8b9d77d99896c510ca1c0ecb56914b7bdda84dcbd872f3941d3b9f54",
        ("vue",),
        "core",
        "Vue 3 with the Composition API: reactivity, components, composables",
    ),
    Skill(
        "vue-pinia-best-practices",
        VUE,
        "skills/vue-pinia-best-practices",
        "3f7ab354e80570361571e9dbb6d90b9495d2d214c15fca788da6b8a181cd1cff",
        ("vue",),
        "detected",
        "Pinia stores: setup, reactivity and common mistakes",
        when=("pinia",),
    ),
    Skill(
        "vue-testing-best-practices",
        VUE,
        "skills/vue-testing-best-practices",
        "f4dc766acbf3883e5840669dbc347d519b084f559db6704ea6257b8e2443cdec",
        ("vue",),
        "detected",
        "testing Vue components with Vitest and Vue Test Utils",
        when=("vitest",),
    ),
    Skill(
        "svelte-core-bestpractices",
        SVELTE,
        "tools/skills/svelte-core-bestpractices",
        "32070b91f54f92dba3f6e1739d82bf944c14e7a4a75cfe609a59bf1117c34338",
        ("svelte",),
        "core",
        "modern Svelte 5: runes, effects, props, events",
    ),
    Skill(
        "angular-developer",
        ANGULAR,
        "angular-developer",
        "9b35012ac0bdd4c4c311016b29fecb6cb88a86c344dad3372993dbcaf96b9640",
        ("angular",),
        "core",
        "modern Angular: signals, forms, dependency injection, routing, testing",
    ),
    Skill(
        "shadcn",
        SHADCN,
        "skills/shadcn",
        "837ecde5b9364a0fd9b8c422c00476e7b3e962d94d6380d6a203d5b6913463ed",
        UI,
        "detected",
        "working with the shadcn/ui components the project already has",
        when=("shadcn",),
        notes="Adding a component downloads code, so the guard asks first.",
    ),
    Skill(
        "vercel-composition-patterns",
        VERCEL,
        "skills/composition-patterns",
        "b65525acaa709f7565aefd21d5def822cb4169cb1e78cd0e4fef630f084ff088",
        ("next", "react"),
        "optional",
        "React components that stay simple as they grow: compound components, context",
    ),
    Skill(
        "web-design-guidelines",
        VERCEL,
        "skills/web-design-guidelines",
        "5994e4cfd86144903d2ba750f862b9e36af15e3297aac983679e347b99f6cb71",
        UI,
        "optional",
        "a review of UI code against the Web Interface Guidelines",
        roles=REVIEW,
    ),
    Skill(
        "core-web-vitals",
        WEB_QUALITY,
        "skills/core-web-vitals",
        "de50c203aa9dafa8dee9dd8c06782e3fc610704b83c1c408e4c5ee2337c4cd2a",
        UI,
        "optional",
        "why a page loads, reacts or shifts badly (LCP, INP, CLS), and the fix",
    ),
    Skill(
        "seo",
        WEB_QUALITY,
        "skills/seo",
        "fa30e94756c5c40663f4527e8220a985393abbe3a6256e43d02589948027467e",
        UI,
        "optional",
        "titles, structured data, sitemaps and pages that search engines can read",
    ),
    Skill(
        "vue-router-best-practices",
        VUE,
        "skills/vue-router-best-practices",
        "6618c4b95765c4777de9d1d6500b372836c73ecc5ad0f4134ac65f71fb06513f",
        ("vue",),
        "optional",
        "Vue Router guards, params and navigation mistakes",
    ),
    Skill(
        "frontend-design",
        ANTHROPIC,
        "skills/frontend-design",
        "83485963700bcf11d5bf78118facb301676b69d918fee2e45a95e7f1a2840f6c",
        UI,
        "optional",
        "a deliberate visual design for a new page, instead of the usual template look",
        roles=("planner", "implementer"),
    ),
)
BY_NAME = {skill.name: skill for skill in SKILLS}


# ---- what fits a project --------------------------------------------------------------------


def facts(root: Path, platforms: list[str], sources: Sources | None = None) -> set[str]:
    """What the project uses, for the detected skills. Reads files only; runs nothing."""
    from ..platforms.js import project as js_project

    project = js_project.load(root)
    if project is None:
        return set()
    deps = {name for package in project.packages for name in package.deps}
    found = {fact for fact in ("pinia", "vitest") if fact in deps}
    if any((package.dir / "components.json").is_file() for package in project.packages):
        found.add("shadcn")
    return found


def for_platforms(platforms: list[str]) -> list[Skill]:
    return [s for s in SKILLS if set(s.platforms) & set(platforms)]


def recommended(platforms: list[str], project_facts: set[str]) -> list[Skill]:
    """Core skills of the project's platforms, and the detected ones that fit."""
    return [
        s
        for s in for_platforms(platforms)
        if s.tier == "core" or (s.tier == "detected" and set(s.when) <= project_facts)
    ]


def for_role(names: list[str], role: str) -> list[Skill]:
    """The catalog skills among `names` that help this role."""
    return [BY_NAME[n] for n in names if n in BY_NAME and role in BY_NAME[n].roles]
