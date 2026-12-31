"""The lines that open a known hole, as far as one line can show it.

What needs more than a line stands elsewhere: `untrusted-input` follows what a visitor sends, and
`websec` has the few checks that look at the lines around.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .base import JS, Severity

PY = (".py",)
TEMPLATES = (".html", ".jinja", ".jinja2", ".j2")  # what a Python server renders
CRITICAL, WARNING = Severity.CRITICAL, Severity.WARNING

# What people run on their own computer: nobody else gives it its input.
OWN_MACHINE = re.compile(
    r"(?:^|/)(?:cli|bin|scripts?|tools|tooling|desktop|electron|management/commands)/"
)
DEV_SETTINGS = re.compile(
    r"(?:^|/)(?:local|dev|development|devstack|test|testing|\w+_test(?:ing)?)\w*\.py$|"
    r"/settings/(?:dev|test|local)|(?:^|/)testutils?/"
)
# The server that a build tool starts on the computer of a developer.
DEV_SERVER = re.compile(r"(?:^|/)(?:webpack|vite|vitest|rsbuild|rspack|playwright|cypress)[\w.-]*$")
DEVELOPS = re.compile(rf"{DEV_SERVER.pattern}|{DEV_SETTINGS.pattern}")
A_MAIL = re.compile(r"(?:^|[/_-])e?mails?(?:[/._-]|$)", re.I)  # no mail program runs a script
SEEDS = re.compile(r"(?:^|/)(?:seeds?|seeders?|fixtures?|mocks?|__mocks__|stories|demo)(?:/|\.)")


@dataclass(frozen=True)
class Rule:
    suffixes: tuple[str, ...]  # () = any file
    pattern: re.Pattern[str]
    severity: Severity
    message: str
    hint: str
    skip: re.Pattern[str] | None = None  # the line itself says that it is fine
    near: re.Pattern[str] | None = None  # one of the lines around it must say this too
    unless: re.Pattern[str] | None = None  # none of the lines around it may say this
    file: re.Pattern[str] | None = None  # the file must say this somewhere
    elsewhere: re.Pattern[str] | None = None  # files where it is fine
    wraps: bool = False  # a call that a formatter broke after its "(" is read as one line


SANITIZED = re.compile(r"sanitize|DOMPurify|escape|JSON\.stringify", re.I)
# A key of a login: not `SessionStorageKey.SCROLL_POSITION`, and not the token against CSRF.
LOGIN_KEY = (
    r"(?![^,]*(?:csrf|xsrf|lockout))"
    r"(?:[^,]*(?:token|jwt|secret|password)|['\"][\w.-]*session(?:_?id)?['\"])"
)
# A web address compared with a piece of text: "zoom.us" is also in "zoom.us.evil.example".
ADDRESS = r"\b\w*(?:url|uri|link|href|host|hostname|netloc|domain|origin)"
ENDING = (
    r"(?:com|org|net|io|ai|dev|app|co|me|eu|de|uk|fr|es|it|nl|in|us|cloud|sh|so|gov|edu|info|xyz|"
    r"site|online|store|shop|tech|be|gg|ly|to|tv|cc|fm|id|eg|sa|ae|page|link|live|test|example)"
)
SITE = rf"(?:[\w-]+\.)+{ENDING}"
OR_EMPTY = r"(?:\s*(?:or|\|\||\?\?)\s*(?:''|\"\")\s*\))?"  # (parts.hostname or "").endswith(...)
PART_OF_ADDRESS = re.compile(
    rf"\.starts_?with\(\s*\(?\s*['\"`]https?://{SITE}['\"`]|"
    rf"{ADDRESS}{OR_EMPTY}(?:\??\.\w+\(\))*\??\."
    rf"(?:ends_?with|includes)\(\s*\(?\s*['\"`]{SITE}['\"`]|"
    rf"['\"]{SITE}['\"]\s+(?:not\s+)?in\s+(?:\w+\.)*{ADDRESS}\b(?!\s*\(|\.)",
    re.I,
)
# What signs a login. The password of a database on the computer of a developer opens nothing.
SIGNS = (
    r"(?:JWT|SESSION|COOKIE|AUTH|NEXTAUTH|TOKEN|SIGNING|ENCRYPTION|WEBHOOK|APP|CSRF|REFRESH|ACCESS|"
    r"HASH|CRYPTO|BETTER_AUTH|ADMIN|MASTER)_?\w*(?:SECRET|KEY|PASSWORD|SALT)|SECRET_KEY(?:_BASE)?|"
    r"SECRET|APP_KEY"
)
A_TEXT = r"(?:'[^'\n]+'|\"[^\"\n]+\"|`[^`\n$]+`)"
LOGGED = (
    r"(?:\w+\.)*(?:\w*(?:[pP]assword|passwd|[sS]ecret|[aA]ccess_?[tT]oken|[rR]efresh_?[tT]oken|"
    r"[aA]uth_?[tT]oken|[aA]pi_?[kK]ey|[pP]rivate_?[kK]ey)|jwt)"
)
PASSWORD = r"\w*[pP]ass(?:word|wd)\w*"
# With these, `*` is the site that asks: django-cors-headers, Starlette and `cors` send it back.
ALL_ORIGINS = (
    r"CORS_(?:ALLOW_ALL_ORIGINS|ORIGIN_ALLOW_ALL)\s*=\s*True|allow_origins\s*=\s*\[\s*['\"]\*"
)
CREDENTIALS = re.compile(
    r"allow_credentials\s*=\s*True|CORS_ALLOW_CREDENTIALS\s*=\s*True|credentials\s*:\s*true|"
    r"Allow-Credentials['\"]?\s*[,:=]\s*['\"]?true",
    re.I,
)

RULES = (
    # ---- addresses and pages
    Rule(
        (*JS, *PY),
        PART_OF_ADDRESS,
        WARNING,
        "A web address is checked by a part of its text, so another site can pass.",
        "Parse it and compare the whole host: the site itself, or a name that ends with a dot "
        "and the site.",
        wraps=True,
    ),
    Rule(
        TEMPLATES,
        re.compile(r"\{\{(?P<value>(?:[^{}'\"]|'[^']*'|\"[^\"]*\")*?)\|\s*safe\b"),
        WARNING,
        "Raw HTML goes into the page.",
        "Leave the value escaped, or clean it in the view with nh3 or bleach.",
        re.compile(
            rf"{SANITIZED.pattern}|json|_\(|gettext|trans|csrf|"
            r"\{\{\s*(?:\w+\.)*(?:\w*form\w*|\w*field\w*|widget|radio|checkbox|option)\b|"
            r"help_text|label_tag|\.tag\(|^\s*\{\{\s*['\"]|\|\s*(?:linebreaks|urlize|markdown)|"
            r"icon|svg|render|\bcss|script",
            re.I,
        ),
        near=re.compile(r"<\w"),  # a mail that is only text needs no escaping
        elsewhere=A_MAIL,
    ),
    Rule(
        JS,
        re.compile(r"__html\s*:\s*JSON\.stringify\("),
        WARNING,
        "`</script>` in this data ends the script, and what stands after it runs.",
        'Add `.replace(/</g, "\\\\u003c")` after it.',
        unless=re.compile(r"\.replace(?:All)?\(|escape|serialize"),
    ),
    Rule(
        PY,
        re.compile(r"\bautoescape\s*=\s*False"),
        WARNING,
        "Templates do not escape their values any more.",
        "Leave autoescape on, and mark the few values that are HTML.",
    ),
    Rule(
        JS,
        re.compile(
            r"\bpostMessage\(\s*(?!(?:['\"`][^'\"`$]*['\"`]|"
            r"\{\s*['\"]?\w+['\"]?\s*:\s*['\"][^'\"]*['\"]\s*,?\s*\})\s*,)"
            r"[^;]*,\s*['\"]\*['\"]"
        ),
        WARNING,
        "A message is sent to any site.",
        "Name the target origin.",
    ),
    # ---- text that runs
    Rule(  # another object's `eval` is its own method: `redis.eval(script)`, `page.$eval(...)`
        JS,
        re.compile(
            r"(?:^|[^\w$.]|\.{3}|\b(?:window|globalThis|self|global|top|parent|contentWindow|"
            r"defaultView)\??\.)eval\s*\(|\bnew Function\s*\(|"
            r"\bset(?:Timeout|Interval)\s*\(\s*(?:['\"`]|\w+\s*\+\s*['\"`(])"
        ),
        CRITICAL,
        "Text is run as code.",
        "Write the code directly, or parse the data.",
        re.compile(  # `new Function("s", "return import(s)")` runs what the code itself says
            rf"(?:eval|Function)\s*\(\s*{A_TEXT}(?:\s*,\s*{A_TEXT})*\s*\)|function\s+eval\b|"
            r"^\s*eval\(\s*\w+\??\s*:\s*\w"  # the type of a method with this name
        ),
    ),
    Rule(
        JS,
        # `PATTERN.exec(text)` is the method of a regular expression.
        re.compile(
            r"(?:(?<![\w$.])|\b(?:child_process|childProcess|cp|proc|shell|shelljs|sh)\.)"
            r"(?:exec|execSync)\(\s*(?:`[^`]*\$\{|['\"][^'\"]*['\"]\s*\+)|"
            r"\.execSync\(\s*(?:`[^`]*\$\{|['\"][^'\"]*['\"]\s*\+)"
        ),
        CRITICAL,
        "A shell command is built from values.",
        "Use execFile with a list of arguments.",
        re.compile(r"\$\{(?:\w+\.)*(?:pid|[A-Z][A-Z0-9_]*)\}(?!.*\$\{)"),
        elsewhere=OWN_MACHINE,
    ),
    Rule(
        PY,
        re.compile(
            r"\bshell\s*=\s*True|\bos\.(?:system|popen)\(|\b(?:c?[pP]ickle|dill|marshal)\.loads?\(|"
            r"\byaml\.(?:unsafe_load|load)\(|(?<![\w.])(?<!def )(?:eval|exec)\("
        ),
        WARNING,
        "Input could run as code here.",
        "Use a list of arguments, json, or yaml.safe_load.",
        re.compile(
            r"yaml\.load\(.*\bLoader\s*=\s*(?!yaml\.(?:Unsafe)?Loader\b|(?:Unsafe)?Loader\b)|"
            r"\b(?:system|popen|run|call|check_call|check_output|Popen|eval|exec)\(\s*"
            r"(?:'[^'%{]*'|\"[^\"%{]*\")\s*[,)]|[vV]erif(?:y|ied)|[sS]igned|"
            r"[\"'].*(?:eval|exec)\(.*[\"']"
        ),
        elsewhere=OWN_MACHINE,
    ),
    # ---- logins, keys and cookies
    Rule(
        JS,
        re.compile(rf"\bAsyncStorage\.setItem\(\s*{LOGIN_KEY}", re.I),
        WARNING,
        "A login token is saved on the phone without encryption.",
        "Use expo-secure-store or react-native-keychain.",
    ),
    Rule(
        JS,
        re.compile(
            rf"\b(?:(?:localStorage|sessionStorage)\.setItem|(?-i:Cookies)\.set)\(\s*{LOGIN_KEY}",
            re.I,
        ),
        WARNING,
        "A login token is saved where any script on the page can read it.",
        "Use an HttpOnly cookie that the server sets.",
    ),
    Rule(
        JS,
        re.compile(
            rf"\b(?:process\.env|import\.meta\.env|env)(?:\.|\[['\"])(?P<name>(?:{SIGNS}))\b"
            rf"(?:['\"]\])?\s*(?:\|\||\?\?)\s*{A_TEXT}"
        ),
        WARNING,
        "`{name}` has a value in the code for when it is not set. Whoever reads the code can then "
        "sign in as anyone.",
        "Stop the server when it is not set.",
        elsewhere=SEEDS,
    ),
    Rule(
        PY,
        re.compile(
            rf"\b(?:environ\.get|getenv|config|env(?:\.str)?)\(\s*['\"](?P<name>(?:{SIGNS}))['\"]\s*,"
            rf"\s*(?:default\s*=\s*)?{A_TEXT}"
        ),
        WARNING,
        "`{name}` has a value in the code for when it is not set. Whoever reads the code can then "
        "sign in as anyone.",
        "Stop the server when it is not set.",
        elsewhere=DEV_SETTINGS,
    ),
    Rule(
        JS,
        re.compile(
            rf"\b(?:jwt|jsonwebtoken)\.(?:sign|verify)\([^;]*,\s*{A_TEXT}\s*[,)]|"
            rf"\bcookieParser\(\s*{A_TEXT}|"
            rf"\b(?:session|cookieSession|expressSession)\(\s*\{{[^;]*\bsecret\s*:\s*{A_TEXT}"
        ),
        WARNING,
        "The key that signs the logins stands in the code.",
        "Read it from the environment.",
    ),
    Rule(
        JS,
        re.compile(rf"^\s*secret\s*:\s*{A_TEXT}\s*,?\s*$"),
        WARNING,
        "The key that signs the logins stands in the code.",
        "Read it from the environment.",
        near=re.compile(r"\b(?:session|cookieSession|expressSession|NextAuth|betterAuth)\("),
    ),
    Rule(
        PY,
        re.compile(
            rf"\bjwt\.(?:encode|decode)\([^#]*,\s*{A_TEXT}\s*,\s*algorithms?\b|"
            rf"\bapp\.secret_key\s*=\s*{A_TEXT}|\[['\"](?:JWT_)?SECRET_KEY['\"]\]\s*=\s*{A_TEXT}|"
            rf"^\s*(?:JWT_)?SECRET_KEY\s*(?::\s*str\s*)?=\s*{A_TEXT}"
        ),
        WARNING,
        "The key that signs the logins stands in the code.",
        "Read it from the environment.",
        elsewhere=DEV_SETTINGS,
    ),
    Rule(
        (*JS, *PY),
        re.compile(r"\balgorithms?['\"]?\s*[:=]\s*\[?[^\]\n;]*['\"]none['\"]", re.I),
        CRITICAL,
        "A login token without a signature is accepted.",
        "Name the algorithm you sign with.",
        near=re.compile(r"jwt|jws|jose|token|verify|decode", re.I),
    ),
    Rule(
        PY,
        re.compile(r"\bverify_signature['\"]?\s*[:=]\s*False"),
        WARNING,
        "A login token is read here without a check of its signature.",
        "Check the signature, and name the algorithm. Do not decide who somebody is from this.",
    ),
    Rule(
        JS,
        re.compile(
            r"\b\w*(?:token|secret|(?<![a-z])otp|password|resetCode|sessionId|apiKey)\w*"
            r"\s*[:=][^;]*Math\.random\(",
            re.I,
        ),
        WARNING,
        "A secret is made with Math.random, which can be guessed.",
        "Use crypto.randomUUID() or crypto.getRandomValues().",
        elsewhere=SEEDS,
    ),
    Rule(
        PY,
        re.compile(
            r"\b\w*(?:token|secret|(?<![a-z])otp|password|nonce|reset_code|api_key)\w*"
            r"\s*=[^#]*(?<![\w.])random\.(?:choices?|rand\w+|sample|getrandbits)\(",
            re.I,
        ),
        WARNING,
        "A secret is made with random, which can be guessed.",
        "Use the secrets module.",
        elsewhere=SEEDS,
    ),
    Rule(
        (*JS, *PY),
        re.compile(
            r"createHash\(\s*['\"](?:md5|sha1|sha256|sha512)['\"]\s*\)[^;]*\w*passw(?:or)?d|"
            r"\bhashlib\.(?:md5|sha1|sha256|sha512)\([^)#]*passw(?:or)?d|"
            r"\b(?:md5|sha1|sha256|sha512)\(\s*(?:\w+\.)*\w*passw(?:or)?d",
            re.I,
        ),
        WARNING,
        "A password is hashed with a fast function: a stolen table is read in hours.",
        "Use bcrypt, scrypt or argon2.",
        unless=re.compile(r"pwned|digest_?auth|ha1\b", re.I),
    ),
    Rule(
        (*JS, *PY),
        re.compile(
            rf"\b(?:\w+\.)+{PASSWORD}\s*[!=]==?\s*(?:\w+\.)*{PASSWORD}(?:\.data)?(?![\w.(\[])|"
            rf"(?<![\w.]){PASSWORD}\s*[!=]==?\s*(?:\w+\.)+{PASSWORD}(?![\w.(\[])"
        ),
        WARNING,
        "A password is compared as text, so it is also stored as text.",
        "Store a hash, and compare with bcrypt.compare, argon2.verify or check_password.",
        re.compile(
            r"confirm|repeat|retype|again|(?:re|c)_?password|password_?(?:2|two)|verif|new|old|"
            r"current|previous|match|env\b|config|settings|options|setup|field|error|type|label|hash|"
            r"touched|initial|default|\.length|reason|decrypt|url|view|"
            r"\b((?:\w+\.)+)\w*\s*[!=]==?\s*\1\w+",  # two fields of one form
            re.I,
        ),
        elsewhere=re.compile(r"\.(?:tsx|jsx|vue|svelte|astro)$"),
    ),
    Rule(
        (*JS, *PY),
        re.compile(
            rf"\b(?:console\.(?:log|info|debug)|log(?:ger|ging)?\.\w+|print)\("
            rf"(?:(?:[^)]*?(?:[,+%]|\bformat\())?\s*{LOGGED}\s*[,)]|[^)]*?\{{\s*{LOGGED}\s*\}})"
        ),
        WARNING,
        "A password or a token goes into the log.",
        "Leave it out, or log that there is one.",
        re.compile(
            r"mask|redact|no_?auth|\*\*\*|\bbool\(|!!|typeof|_?hash|exists|is_?set|length|len\(",
            re.I,
        ),
        elsewhere=re.compile(rf"{OWN_MACHINE.pattern}|{SEEDS.pattern}"),
    ),
    Rule(
        (*JS, *PY),
        re.compile(
            r"\b(?:httpOnly|secure)\s*:\s*false|"
            r"(?:SESSION|CSRF)_COOKIE_(?:SECURE|HTTPONLY)\s*=\s*False|\b(?:httponly|secure)\s*=\s*False"
        ),
        WARNING,
        "A cookie is readable by scripts or sent without HTTPS.",
        "Keep httpOnly and secure on for login cookies.",
        near=re.compile(r"cookie|session|same_?site|http_?only|max_?age", re.I),
        unless=re.compile(r"csrf|xsrf|cookie_?jar|proxy", re.I),
        elsewhere=DEVELOPS,
    ),
    # ---- what a browser or a network is told
    Rule(
        (),
        re.compile(
            rf"{ALL_ORIGINS}|\borigin\s*:\s*true\b|"
            r"\borigin\s*:\s*\([^)]*\)\s*=>\s*\w+\(\s*null\s*,\s*true\s*\)"
        ),
        WARNING,
        "Any site may call this server as the visitor who is logged in here.",
        "List the origins that need it.",
        near=CREDENTIALS,
        elsewhere=DEVELOPS,
    ),
    Rule(
        (),
        re.compile(
            r"Access-Control-Allow-Origin['\"]?\s*\]?\s*[,:=]\s*(?:\w+\.)*"
            r"(?:(?:headers|META)(?:\.origin|\.get\(\s*['\"]origin|\[['\"](?:HTTP_)?origin)|"
            r"(?:get|header)\(\s*['\"]origin)",
            re.I,
        ),
        WARNING,
        "Any site may call this server as the visitor who is logged in here.",
        "List the origins that need it.",
        near=CREDENTIALS,
        unless=re.compile(r"includes\(|allowed|whitelist|\.has\(|\.test\(|\.some\(|match\(", re.I),
        elsewhere=DEVELOPS,
    ),
    Rule(
        (),
        re.compile(
            rf"{ALL_ORIGINS}|\bcors\(\s*\)|\borigin\s*:\s*['\"]\*['\"]|"
            r"Access-Control-Allow-Origin['\"]?\s*[,:=]\s*['\"]\*"
        ),
        WARNING,
        "Any site may read what this server answers (CORS *).",
        "That is fine for what is public anyway. List the origins for anything else.",
        unless=CREDENTIALS,
        elsewhere=DEVELOPS,
    ),
    Rule(
        (*JS, *PY, ".json", ".toml", ".conf"),
        re.compile(
            r"(?:script-src|default-src)['\"]?\s*:?\s*[^;\n]*'unsafe-(?:inline|eval)'|"
            r"\bcontentSecurityPolicy\s*:\s*false"
        ),
        WARNING,
        "The content security policy is weaker (unsafe-inline or unsafe-eval).",
        "Use a nonce or a hash.",
        elsewhere=DEV_SERVER,
    ),
    Rule(
        (),
        re.compile(r"NODE_TLS_REJECT_UNAUTHORIZED['\"\]]*\s*[=:]\s*['\"]?0"),
        CRITICAL,
        "No connection of this server checks its certificate any more.",
        "Install the right certificate instead.",
        elsewhere=OWN_MACHINE,
    ),
    Rule(
        JS,
        re.compile(r"rejectUnauthorized\s*:\s*false"),
        WARNING,
        "TLS certificates are not checked.",
        "Give the connection the certificate of its server (`ca`).",
        near=re.compile(
            r"tls|ssl|https?\b|agent|smtp|imap|pool|connect|transport|dialect|redis|axios|socket",
            re.I,
        ),
        elsewhere=OWN_MACHINE,
    ),
    Rule(
        PY,
        re.compile(r"\bverify\s*=\s*False\b"),
        WARNING,
        "TLS certificates are not checked.",
        "Give the call the certificate of its server (`verify=path`).",
        near=re.compile(r"requests\.|httpx|\bsession\b|\.(?:get|post|put|patch|delete|request)\("),
        elsewhere=OWN_MACHINE,
    ),
    Rule(
        PY,
        re.compile(
            r"(?:\bverify_mode|\bcert_reqs['\"]?)\s*[=:]\s*(?:ssl\.)?CERT_NONE\b|"
            r"\b_create_unverified_context\b"
        ),
        WARNING,
        "TLS certificates are not checked.",
        "Give the connection the certificate of its server (`cafile`).",
        elsewhere=OWN_MACHINE,
    ),
    Rule(
        JS,
        re.compile(r"\bdangerouslyAllowBrowser\s*:\s*true"),
        WARNING,
        "The key of this service reaches every visitor's browser.",
        "Call the service from your server, and let the browser call that.",
    ),
    Rule(
        JS,
        re.compile(r"\bhostname\s*:\s*['\"]\*\*?['\"]"),
        WARNING,
        "Pictures of any site go through your server, on your bill.",
        "List the sites that you show pictures of.",
        near=re.compile(r"remotePatterns|images\s*:"),
    ),
    # ---- who may read and change what a database holds
    Rule(
        (".rules",),
        re.compile(
            r"\ballow\s+[\w,\s]*\b(?:write|create|update|delete)\b[\w,\s]*(?:;|:\s*if\s+true\s*;)"
        ),
        CRITICAL,
        "Anybody can change or delete these records.",
        "Ask who it is: `if request.auth != null && request.auth.uid == userId`.",
    ),
    Rule(
        (".rules",),
        re.compile(
            r"\ballow\s+(?:read|get|list)(?:\s*,\s*(?:get|list))*\s*(?:;|:\s*if\s+true\s*;)"
        ),
        WARNING,
        "Anybody can read these records.",
        "Fine for what is public anyway. Ask who it is for anything else.",
    ),
    Rule(
        (".rules",),
        re.compile(r"request\.time\s*<\s*timestamp\.date"),
        CRITICAL,
        "Until this date, anybody can read and change everything.",
        "Write rules that ask who it is.",
    ),
    Rule(
        (".json",),
        re.compile(r"\"\.write\"\s*:\s*\"?true"),
        CRITICAL,
        "Anybody can change or delete these records.",
        "Ask who it is: `auth != null && auth.uid === $uid`.",
    ),
    # ---- files
    Rule(
        JS,
        re.compile(
            r"\b(?:express|koa|connect)?\.?(?:static|serveStatic|serve)\(\s*"
            r"(?:['\"]\.?/?['\"]|__dirname|process\.cwd\(\)|"
            r"path\.(?:join|resolve)\(\s*(?:__dirname|process\.cwd\(\))?\s*,?\s*(?:['\"]\.{0,2}/?['\"])?"
            r"\s*\))\s*[,)]"
        ),
        WARNING,
        "Every file of the project can be downloaded, with its code and its settings.",
        "Serve one folder that only holds public files.",
        elsewhere=OWN_MACHINE,
    ),
    Rule(
        PY,
        re.compile(
            r"\bStaticFiles\(\s*directory\s*=\s*['\"]\.?/?['\"]|\bsend_from_directory\(\s*['\"]\.?/?['\"]"
        ),
        WARNING,
        "Every file of the project can be downloaded, with its code and its settings.",
        "Serve one folder that only holds public files.",
    ),
    Rule(
        PY,
        re.compile(r"\.extractall\("),
        WARNING,
        "A file in this archive can be written outside its folder.",
        'Use `extractall(path, filter="data")`.',
        re.compile(r"filter\s*="),
        unless=re.compile(r"filter\s*=\s*['\"]|is_relative_to|commonpath|safe_extract|[zZ]ip"),
        file=re.compile(r"\btarfile\b"),
        elsewhere=OWN_MACHINE,
    ),
    Rule(
        (*JS, *PY),
        re.compile(
            r"\bnoent\s*:\s*true|\bresolve_entities\s*=\s*True|\bno_network\s*=\s*False|"
            r"\bload_dtd\s*=\s*True"
        ),
        WARNING,
        "An XML file can read files of this server and call addresses inside its network.",
        "Leave entities off.",
    ),
    Rule(
        (),
        re.compile(r"\bchmod\s+(?:-R\s+)?(?:0?777|a\+rwx)\b|\bchmod(?:Sync)?\([^)]*0o?777\b"),
        WARNING,
        "Everybody on this machine may change these files.",
        "Give the rights to the user that the program runs as.",
    ),
    # ---- Django, DRF and Flask
    Rule(
        PY,
        re.compile(r"@csrf_exempt\b|csrf_exempt\(|\bWTF_CSRF_ENABLED\s*=\s*False"),
        WARNING,
        "CSRF protection is off here.",
        "Keep it, unless the endpoint does not use cookies (a webhook checks a signature).",
        re.compile(r"^\s*assert\b"),
        unless=re.compile(r"signature|hmac|api_?key|authorize|bearer|webhook", re.I),
        elsewhere=DEV_SETTINGS,
    ),
    Rule(
        PY,
        re.compile(
            r"^\s*DEBUG\s*=\s*True\b|\.run\([^)]*debug\s*=\s*True|"
            r"^\s*ALLOWED_HOSTS\s*=\s*\[\s*['\"]\*"
        ),
        WARNING,
        "A debug setting is on in code.",
        "Read it from the environment, off by default.",
        re.compile(r"host\s*=\s*['\"](?:127\.|localhost)"),
        elsewhere=DEV_SETTINGS,
    ),
    Rule(
        PY,
        re.compile(
            r"permission_classes\s*=\s*[\[(]\s*(?:permissions\.)?AllowAny|"
            r"authentication_classes\s*=\s*[\[(]\s*[\])]"
        ),
        WARNING,
        "This endpoint is open to everyone.",
        "Say why it is public, or set who may use it.",
        elsewhere=re.compile(
            r"(?:^|/)\w*(?:webhook|health|public|auth|login|log_in|sign_?up|register|password)\w*(?:/|\.)"
        ),
    ),
    Rule(
        PY,
        re.compile(r"^\s*fields\s*=\s*['\"]__all__['\"]"),
        WARNING,
        "Every field of the model is exposed.",
        "List the fields the client needs.",
        near=re.compile(r"Serializer|ModelForm|Form\b|class Meta"),
        unless=re.compile(r"strawberry|graphql|FilterSet", re.I),
        elsewhere=re.compile(r"(?:^|/)admin(?:\.py$|/)"),  # its people may see every field
    ),
    Rule(
        PY,
        re.compile(
            r"^\s*assert\s+(?!.*\bin\b)(?:\w+\.)*(?:is_staff|is_superuser|is_admin|"
            r"has_perms?\(|has_permission\w*\(|is_owner\w*)"
        ),
        WARNING,
        "This check is gone when Python runs with -O.",
        "Use an `if` that raises an error.",
    ),
)
# `target[key] = merge(target[key], ...)`: a key named __proto__ changes every object.
DEEP_MERGE = re.compile(
    r"(\w+)\[(?!(?:i|j|n|idx|index)\])(\w+)\]\s*=\s*\w*(?:merge|extend|assign)\w*\(\s*\1\[\2\]",
    re.I,
)
SAFE_KEYS = re.compile(r"__proto__|hasOwn|Object\.create\(null\)|new Map\(")
# A public prefix puts the value in the JavaScript that every visitor downloads.
PUBLIC_SECRET = re.compile(
    r"\b(?P<name>(?:NEXT_PUBLIC|VITE|NUXT_PUBLIC|REACT_APP|GATSBY|EXPO_PUBLIC|"
    r"(?<=import\.meta\.env\.)PUBLIC|PUBLIC(?=.*['\"]\$env/))_\w*"  # Astro and SvelteKit
    r"(?:SECRET|PRIVATE_KEY|PASSWORD|SERVICE_ROLE|ADMIN_KEY|DATABASE_URL|"
    r"(?:OPENAI|ANTHROPIC|GEMINI|GROQ|MISTRAL|DEEPSEEK|COHERE|REPLICATE|ELEVENLABS|HUGGINGFACE|"
    r"RESEND|SENDGRID|MAILGUN|TWILIO|AWS)_\w*(?:KEY|TOKEN))\w*)"
)
# A name that says "on" or "off", or where a page is: NEXT_PUBLIC_DISABLE_PASSWORD_LOGIN.
A_SWITCH = re.compile(
    r"ENABLE|DISABLE|ALLOW|SHOW|HIDE|SIGN_?(?:UP|IN)|LOGIN|FORGOT|RESET|POLICY|LENGTH|HINT|RULE|"
    r"_(?:MIN|MAX|URI|PAGE|PATH|REGEX|ID|NAME)(?:_|$)|(?<!DATABASE)_URL|(?:^|_)(?:IS|HAS|USE|NO)_"
)
# The HTML of a component that is no JSX.
COMPONENT_HTML = re.compile(
    r"\bv-html\s*=\s*(?:\"([^\"]+)\"|'([^']+)')|\{@html\s+([^}]+)\}|\bset:html=\{([^}]+)\}"
)
# Where a server sets a cookie. Koa and the package `cookies` set `httpOnly` by themselves.
COOKIE = re.compile(
    r"\b(?:res|response|reply|resp)\.(?:cookie|setCookie|set_cookie)\(|"
    r"(?:\bcookies\(\)\)?|\bcookieStore|\b(?:res|response)\.cookies)\.set\(|(?<![\w.])setCookie\("
)
LOGIN_COOKIE = re.compile(
    r"\(\s*(?:\w+\s*,\s*)?\{?\s*(?:key\s*=\s*|name\s*:\s*)?"
    r"(?!['\"`]?[\w.-]*(?:csrf|xsrf|state|nonce|challenge|verifier))"
    r"(?:['\"`][\w.-]*(?:token|jwt|session|auth)[\w.-]*['\"`]|\w*(?:TOKEN|SESSION|AUTH)\w*\s*,)",
    re.I,
)
