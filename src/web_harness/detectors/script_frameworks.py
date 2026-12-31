"""The names that the frameworks of JavaScript and TypeScript use: what holds a visitor's request,
what cleans a value, and what does harm with one. `follow_script` follows values between them.
"""

from __future__ import annotations

import re
from functools import lru_cache

from .names import word_set

# What a value of this kind can do. An empty text is everything.
ALL = ""
# A visitor can write these too, but only for one's own requests: no trap for others.
OWN = "sql shell path code template"
# In the browser there is no database and no shell. A link that somebody sends can do the rest.
BROWSER = "html redirect code"

# Names of roles, for an argument that a framework fills whatever the code calls it.
REQUEST, CONTEXT, EVENT, PAGE = "(request)", "(context)", "(event)", "(page)"

# Of a `request` that the code made itself.
OWN_NAME = "(own) "

IS_REQUEST = re.compile(r"(?:^|[._])(?:req|request|getRequest|useRequest)$|\(request\)$", re.I)
IS_CONTEXT = re.compile(r"(?:^|\.)(?:ctx|context|c)$|\(context\)$")
IS_EVENT = re.compile(r"(?:^|\.)(?:event|evt|Astro)$|\(event\)$")
FIELDS: tuple[tuple[re.Pattern[str], frozenset[str], str], ...] = (
    (IS_REQUEST, word_set("query params body files file rawBody"), ALL),
    (IS_REQUEST, word_set("url originalUrl nextUrl headers cookies hostname host path"), OWN),
    (IS_CONTEXT, word_set("query params querystring"), ALL),
    (IS_CONTEXT, word_set("url headers cookies host path"), OWN),
    (
        IS_EVENT,
        word_set(
            "body queryStringParameters pathParameters multiValueQueryStringParameters "
            "rawQueryString"
        ),
        ALL,
    ),
    (re.compile(r"\(event\)$|^Astro$"), word_set("params"), ALL),
    (IS_EVENT, word_set("url headers cookies rawPath"), OWN),
    (re.compile(r"\(page\)$"), word_set("params searchParams"), ALL),
    (
        re.compile(
            r"^to$|(?:^|\.)(?:\$?route|router|activatedRoute|currentRoute)(?:\.value|\.snapshot)?$"
        ),
        word_set("query params queryParams queryParamMap paramMap"),
        BROWSER,
    ),
    (re.compile(r"^\$?page$"), word_set("url"), BROWSER),
    (re.compile(r"(?:^|\.)location$"), word_set("search hash"), BROWSER),
    # The page can go to its own address, and back to where it came from.
    (re.compile(r"(?:^|\.)location$"), word_set("href"), "html code"),
    (re.compile(r"(?:^|\.)document$"), word_set("URL documentURI referrer"), "html code"),
)
FIELD_NAMES = frozenset(name for _, names, _ in FIELDS for name in names)


@lru_cache(maxsize=20_000)
def is_holder(name: str) -> bool:
    """Whether a name is one that a framework uses for what comes from outside."""
    return any(holder.search(name) for holder, _, _ in FIELDS)


def is_request(name: str) -> bool:
    """Whether a framework gives a function what one visitor sends under this name."""
    return any(holder.search(name) for holder in (IS_REQUEST, IS_CONTEXT, IS_EVENT))


# `await request.json()`, `c.req.param("id")`, `req.header("host")`.
READS = {
    "json": "body", "formData": "body", "text": "body", "parseBody": "body", "body": "body",
    "param": "params", "query": "query", "queries": "query", "file": "upload", "files": "upload",
    "saveRequestFiles": "files", "raw": "body",
}  # fmt: skip
OWN_READS = word_set("header get")
# A quick look at a whole file: without one of these, nothing in it comes from outside.
_FIELD = (
    r"(?:params?|queries|json|formData|text|parseBody|header|get|node|"
    + "|".join(sorted(FIELD_NAMES))
    + ")"
)
MAY_READ = re.compile(
    r"\b(?:req|request|ctx|context|c|event|evt|Astro|getRequest|useRequest|location|document|"
    r"route|router|page|activatedRoute|currentRoute|to)\b[\s)!?]*(?:\.\s*(?:value|snapshot|req|"
    rf"request)[\s)!?]*)?\.\s*{_FIELD}\b|"
    r"\buse(?:SearchParams|Params|Location|Route)\b|\b(?:getQuery|read\w+|getRouterParams?|getCookie|"
    r"getHeader|getRequest\w+)\s*\(|\bFormData\b|['\"]use server['\"]|\b(?:headers|cookies)\(\)|"
    r"@(?:Query|Param|Body|Headers|Uploaded|Arg|Message|Cookies|Path|Field)|\bsocket\.on\(|"
    r"\{[^{}]*\b(?:query|params|body|searchParams|input|parsedInput|data|request|req|url|cookies)\b"
    r"(?:[^{}]|\{[^{}]*\})*\}\s*[:=,)]|"
    r"\b_*(?:parent|root|obj|source|_)\s*(?::\s*\w+\s*)?,\s*(?:_?(?:args|input|params|variables)\b|\{)"
)
# The same for what puts raw HTML into a page.
MAY_SHOW = re.compile(
    r"__html|(?:inner|outer)HTML\s*\+?=(?!=)|insertAdjacentHTML|document\.write|srcdoc|"
    r"bypassSecurityTrust"
)
WRITES_PAGE = re.compile(r"^document\.write(?:ln)?$|(?:^|\.)bypassSecurityTrust\w+$")
# The functions of h3 (Nuxt, Nitro) and of Next.js.
READERS = {
    "getQuery": ("query", ALL), "readBody": ("body", ALL), "readRawBody": ("body", ALL),
    "readFormData": ("body", ALL), "readMultipartFormData": ("files", ALL),
    "getRouterParam": ("params", ALL), "getRouterParams": ("params", ALL),
    "getCookie": ("cookies", OWN), "getHeader": ("headers", OWN),
    "getRequestHeader": ("headers", OWN), "getRequestHeaders": ("headers", OWN),
    "getRequestURL": ("url", OWN), "useSearchParams": ("searchParams", BROWSER),
    "useParams": ("params", BROWSER),
}  # fmt: skip
# Hooks that give a component the address of its page.
PAGE_HOOKS = {"useLocation": "location", "useRoute": "route", "useRouter": "router"}
AN_EVENT = re.compile(r"^(?:event|evt|e|h3Event)$")
# Names of everything that a visitor sends, and not of one thing in it.
WHOLE = word_set(
    "query params body files file cookies headers url nextUrl originalUrl searchParams querystring "
    "queryParams queryParamMap paramMap queryStringParameters pathParameters input parsedInput "
    "data args formData upload multiValueQueryStringParameters search hash rawBody"
)
# These may hold an object where the code expects a text: `?name[$ne]=` and JSON.
OBJECTS = word_set("query body input args data parsedInput rawBody")
# Of an uploaded file the visitor chooses the name; where it lies the server chooses.
FILE_NAMES = word_set(
    "name originalname originalFilename fileName originalName clientName data buffer"
)
FILE_KEYS = word_set(
    "path filepath filename tempFilePath mimetype size destination encoding md5 type"
)

DECORATORS = word_set(
    "Query Param Body Headers UploadedFile UploadedFiles Args Arg MessageBody QueryParam "
    "QueryParams BodyParam Cookies Path HeaderParam Field"
)
OWN_DECORATORS = word_set("Headers Cookies HeaderParam")
TYPES = (
    (re.compile(r"^(?:\w+\.)?(?:Next|NextApi|Fastify|Hono|Express)?Request\b"), REQUEST),
    (re.compile(r"^(?:http\.)?IncomingMessage\b"), REQUEST),
    (
        re.compile(r"^(?:APIGateway\w*Event|RequestEvent|H3Event|\w*(?:Loader|Action)\w*Args)\b"),
        EVENT,
    ),
    (re.compile(r"^(?:Koa\.)?(?:\w*Context)\b"), CONTEXT),
)
# A type that can hold what comes from outside; `request: { url: string }` can not.
OUTSIDE_TYPE = re.compile(
    r"Req\b|Request|Event|Context|Ctx|\bany\b|unknown|Message|Args|Props|Params|Http|Koa|Next|\$"
)
NUMBER_TYPE = re.compile(r"^(?:number|boolean|bigint|Date|ObjectId|Types\.ObjectId)(?:\s*\||$)")
CHOICE_TYPE = re.compile(r"\|?(?:\s*(?:'[^']*'|\"[^\"]*\"|null|undefined)\s*(?:\||$))+")

# Files whose functions a framework calls.
ROUTE_FILE = re.compile(r"(?:^|/)route\.[jt]sx?$")
PAGE_FILE = re.compile(r"(?:^|/)(?:page|layout|default|template)\.[jt]sx?$")
SVELTE_FILE = re.compile(r"(?:^|/)(?:\+\w+(?:\.server)?|hooks(?:\.server)?)\.[jt]s$")
SVELTE_KEYS = word_set("request url params cookies locals fetch platform route setHeaders")
METHODS = word_set("GET POST PUT PATCH DELETE HEAD OPTIONS ALL")
ROUTES = word_set("get post put patch delete all use route head options on")
ROUTERS = re.compile(r"(?:^|\.)_?(?:app|\w*router|\w*routes?|server|fastify|api|instance)$", re.I)
PROCEDURES = word_set("mutation query subscription handler action")
PROCEDURE_INPUT = ("input", "parsedInput", "data", "body", "query", "params")
SOCKET = re.compile(r"(?:^|\.)(?:socket|ws|client|conn|connection)$", re.I)
SOCKET_EVENTS = re.compile(r"^(?:connect\w*|disconnect\w*|close|error|open|upgrade)$")
GRAPHQL = re.compile(r"graphql|\bresolvers?\b|apollo|\bgql\b|pothos|\bnexus\b|typeDefs", re.I)
FIRST_OF_RESOLVER = re.compile(r"^_*(?:parent|root|obj|source|_)?$")
SECOND_OF_RESOLVER = re.compile(r"^_?(?:args|input|params|variables)$")

# ---- what becomes of a value

NUMBERS = word_set(
    "Number parseInt parseFloat BigInt Boolean isNaN isFinite isInteger isArray length size "
    "indexOf lastIndexOf findIndex includes startsWith endsWith test has every some charCodeAt "
    "codePointAt getTime valueOf localeCompare byteLength count now createHash digest randomUUID "
    "nanoid uuid v4 floor round ceil abs min max search ObjectId"
)
_PASSES = re.compile(
    r"^(?:String|decodeURI(?:Component)?|unescape|atob|structuredClone|unref|toRaw|ref|computed|"
    r"fileURLToPath|(?:_\.|lodash\.)?(?:cloneDeep|trim|get|pick|omit|merge|defaults|values|keys)|"
    r"(?:JSON|JSON5|qs|querystring|url|URL|cookie|superjson|destr)\.parse|destr|"
    r"Object\.(?:assign|keys|values|entries|fromEntries|freeze)|Array\.(?:from|of)|Buffer\.from|"
    r"Promise\.(?:resolve|all|allSettled|race)|\w*\.?[pP]ath\.(?:join|resolve|normalize)|"
    r"(?:posix|win32)\.(?:join|resolve|normalize))$"
)


@lru_cache(maxsize=20_000)
def passes(name: str) -> bool:
    """Whether this function gives back what it gets, in another form."""
    return bool(_PASSES.search(name))


SAME_METHODS = word_set(
    "trim trimStart trimEnd trimLeft trimRight toLowerCase toUpperCase toLocaleLowerCase "
    "toLocaleUpperCase normalize slice substring substr split at shift pop reverse sort flat "
    "padStart padEnd repeat entries values keys toArray json text then catch finally data parse "
    "match clone toJSON unwrap arrayBuffer toSorted toReversed with find findLast "
)
_IN_ADDRESS = frozenset(word_set("path address redirect html shell"))
CLEANERS = {
    "encodeURIComponent": _IN_ADDRESS, "encodeURI": frozenset(word_set("html shell")),
    "basename": frozenset({"path"}), "escapeRegExp": frozenset({"pattern"}),
    "escapeRegex": frozenset({"pattern"}), "stringify": frozenset(
        word_set("path address redirect operator code template pattern")
    ),
    "quote": frozenset({"shell", "sql"}), "extname": frozenset({"path", "address", "redirect"}),
    "escape": frozenset(word_set("html sql shell pattern")),
    "encode": frozenset(word_set("html path address redirect shell sql")),
    "btoa": frozenset(word_set("html shell sql operator pattern")),
}  # fmt: skip
PARTS_OF_URL = word_set("origin host hostname href protocol pathname search searchParams port hash")
# Attributes that only have the harmless part of an address.
PARTS = word_set("pathname protocol port")
SCHEMA_CALLS = word_set(
    "parse safeParse parseAsync safeParseAsync validate validateSync validateAsync cast check "
    "validateBody validateRequest validated assert is decode"
)
SCHEMA_RESULTS = word_set("data value output success error result")
A_TEXT_RULE = re.compile(r"\b(?:string|any|unknown|record|passthrough|url)\s*\(")
STRICT_RULE = re.compile(
    r"[eE]num\b|\.(?:number|int|uuid|guid|cuid2?|ulid|nanoid|regex|literal|boolean|bool|date|"
    r"datetime|refine|superRefine|transform|email|oneOf|valid|pattern|matches|alphanum|ip|coerce|"
    r"pipe|objectId|hex|base64|startsWith|custom|test|toLowerCase)\b"
)

NO_CHECK = word_set(
    "existsSync exists isArray hasOwnProperty Boolean String endsWith trim push stat access isFile "
    "isDirectory log isEmpty isString json parseInt Number now length pathExists some every find"
)
ONLY_AN_ADDRESS = re.compile(r"^(?:is_?)?(?:an?_?)?(?:https?_?)?(?:url|uri)$", re.I)
WEAK_START = re.compile(r"/|https?(?::(?://)?)?")
# `ALLOWED.indexOf(name) === -1`
LOOKUPS = ("indexOf", "search", "lastIndexOf", "findIndex", "test", "includes", "has")
VALIDATES = re.compile(
    r"^_*(?:check|validate|assert|ensure|verify|require\w|reject|guard|invariant)"
)
A_VALIDATOR = re.compile(r"valid|schema|celebrate|joi|zod", re.I)
VALIDATED_FIELD = re.compile(r"\b(?:body|param|query|check|cookie|header)\(\s*['\"]([\w.]+)['\"]")

# ---- where it does harm

DATABASES = word_set(
    "db database pool conn connection client sequelize knex pg mysql mysql2 sqlite prisma sql trx "
    "tx transaction runner manager source repository em orm dbh postgres"
)
QUERIES = word_set(
    "query execute raw unsafe literal whereRaw andWhereRaw orWhereRaw orderByRaw havingRaw "
    "selectRaw groupByRaw joinRaw fromRaw $queryRawUnsafe $executeRawUnsafe queryRawUnsafe "
    "executeRawUnsafe all get run each exec prepare querySync"
)
# Many other things have methods with these names.
ALSO_OTHERS = word_set("all get run each exec prepare")
# These take nothing but a query.
ONLY_QUERIES = QUERIES - word_set("all get run each exec prepare raw literal")
CONDITIONS = word_set("where andWhere orWhere having andHaving orHaving")
IN_CONDITION = re.compile(r"[=<>]|\b(?:like|ilike|in|between)\b", re.I)

SHELL_MODULES = re.compile(r"child_process|shelljs|\bexeca\b|\bzx\b")
SHELLS = re.compile(
    r"^(?:(?:child_?process|cp|proc|shell|shelljs|sh|util|require)\.)?"
    r"(?:exec|execSync|exec_?(?:Async|Promise|P|Cmd|Command)|promisifiedExec|asyncExec|pExec|"
    r"execaCommand|execaCommandSync)$|^execa\.command(?:Sync)?$",
    re.I,
)
PROCESSES = word_set("spawn spawnSync execFile execFileSync execa fork")
A_SHELL = re.compile(r"^(?:/bin/|/usr/bin/)?(?:sh|bash|zsh|cmd(?:\.exe)?|powershell(?:\.exe)?)$")
RUNS = re.compile(
    r"^(?:(?:window|globalThis|global)\.)?(?:require|import)$|(?:^|\.)eval$|"
    r"^vm\d?\.(?:runIn\w+|compileFunction)$|^(?:\w+\.)?unserialize$|deepDeserialize$"
)
ENGINES = re.compile(
    r"(?:^|\.)(?:pug|jade|ejs|handlebars|hbs|nunjucks|_|lodash|dot|dott|swig|eta|env|twig|liquid|"
    r"engine)$",
    re.I,
)
COMPILES = word_set("compile render renderString template precompile renderAsync")

FILE_HOLDERS = re.compile(r"(?:^|\.)(?:fs|fsp|fse|fsPromises?|promises|fsExtra|nodeFs)$", re.I)
FILE_CALLS = re.compile(
    r"^(?:readFile|writeFile|appendFile|unlink|rm|rmdir|readdir|mkdir|open|opendir|cp|"
    r"createReadStream|createWriteStream|copyFile|rename|readJson|writeJson|outputFile|remove|"
    r"emptyDir|ensureDir|move|copy|readlink|symlink|truncate)(?:Sync)?$"
)
TWO_FILES = re.compile(r"^(?:copyFile|rename|cp|move|copy)")

HTTP_MODULES = re.compile(
    r"^(?:axios|got|needle|request(?:-promise(?:-native)?)?|superagent|undici|ky|phin|bent)$"
)
HTTP_CALLS = word_set("fetch $fetch ofetch got axios needle request superagent undici ky phin")
HTTP_HOLDERS = re.compile(
    r"(?:^|\.)(?:axios|https?|got|needle|superagent|request|undici|ky|httpService|httpClient|"
    r"axiosInstance|bent)$",
    re.I,
)
HTTP_METHODS = word_set("get post put patch delete head request stream fetch")
PAGE_VISITS = re.compile(r"(?:^|\.)(?:page|tab|browserPage)$", re.I)

RESPONSE = re.compile(
    r"(?:^|\.)_?(?:res|response|reply)"
    r"(?:\.(?:status|type|set|header|code|contentType|cookie|setHeader|send|write))*$"
)
REDIRECT_HOLDERS = re.compile(
    r"(?:^|\.)(?:NextResponse|Response|c|ctx|context|Astro)$|\(context\)$"
)
REDIRECT_CALLS = word_set("redirect permanentRedirect navigateTo sendRedirect redirectDocument")
LOCATION = re.compile(r"(?:^|\.)location$")
NEXT_ROUTER = re.compile(r"next/(?:navigation|router)")
QUERY_LIBRARY = re.compile(r"(?:^|\.)\$|jQuery")
QUERY_HTML = word_set("html append prepend after before replaceWith")

MONGO_CALLS = word_set(
    "find findOne findOneAndUpdate findOneAndDelete findOneAndReplace findOneAndRemove updateOne "
    "updateMany deleteOne deleteMany count countDocuments exists replaceOne distinct where"
)
MONGO_MODULE = re.compile(r"mongoose|mongodb|monk|mongojs|typegoose|mongoist")
MODELS = re.compile(r"(?:^|/)(?:models?|schemas?|entities|db|database)(?:/|$|\.)|[Mm]odel$")
