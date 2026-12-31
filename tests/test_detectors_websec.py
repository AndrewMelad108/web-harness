"""The lines that open a known hole, and the lines that look like them."""

from __future__ import annotations

import unittest
from pathlib import Path

from web_harness.detectors import websec
from web_harness.detectors.base import DiffContext, FileChange, Finding

APP, VIEW, SETTINGS = "src/server/app.ts", "shop/views.py", "shop/settings.py"


def findings(path: str, text: str) -> list[Finding]:
    """What the detector says about a new file."""
    change = FileChange("A", path, added=list(enumerate(text.split("\n"), 1)), new_text=text)
    return websec.detect(DiffContext(Path("."), "", "", [change]))


class WebSecurityTests(unittest.TestCase):
    def told(self, path: str, cases: dict[str, str]) -> None:
        for text, expected in cases.items():
            with self.subTest(text=text):
                said = [finding.message for finding in findings(path, text)]
                self.assertEqual(1, len(said), said)
                self.assertIn(expected, said[0])

    def silent(self, path: str, *texts: str) -> None:
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual([], [finding.message for finding in findings(path, text)])

    def severity(self, path: str, text: str) -> list[str]:
        return [str(finding.severity) for finding in findings(path, text)]


class ScriptTests(WebSecurityTests):
    def test_text_that_runs(self) -> None:
        text = "Text is run as code"
        self.told(
            APP,
            {
                "const r = eval(text);": text,
                "window.eval(text);": text,
                "globalThis?.eval(text);": text,
                "const all = [...eval(text)];": text,
                "const f = new Function(text);": text,
                "setTimeout('refresh()', 100);": text,
                "exec(`convert ${name}`, done);": "shell command",
                "cp.execSync('git log ' + branch);": "shell command",
            },
        )
        for line in ("eval(text);", "exec(`convert ${name}`, done);"):
            self.assertEqual(["critical"], self.severity(APP, line))
        self.silent(
            APP,
            "// never use eval(text) here",
            "medieval(text);",
            "  eval(script: string, keys: string[]): Promise<unknown>;",
            "await this.client.eval(SCRIPT, 1, key);",
            "const n = await page.$eval('h1', (e) => e.textContent);",
            'const load = new Function("s", "return import(s)");',
            "setTimeout(refresh, 100);",
            "const found = PATTERN.exec(`${name}.txt`);",
            "execFile('convert', [name]);",
            "exec(`kill ${child.pid}`);",
            "exec(`${BINARY} --version`);",
        )
        self.silent("scripts/release.ts", "exec(`git tag ${version}`);")

    def test_places_where_a_login_is_kept(self) -> None:
        page, phone = "any script on the page can read it", "without encryption"
        self.told(
            "src/auth.ts",
            {
                "localStorage.setItem('token', data.token);": page,
                "sessionStorage.setItem(KEY_TOKEN, token);": page,
                "Cookies.set('access_token', token);": page,
                "await AsyncStorage.setItem('token', t);": phone,
            },
        )
        self.silent(
            "src/auth.ts",
            "localStorage.setItem('theme', theme);",
            "sessionStorage.setItem(SessionStorageKey.SCROLL_POSITION, top);",
            "localStorage.setItem('csrf_token', token);",
            "ctx.cookies.set('accessToken', token, options);",
            "await SecureStore.setItemAsync('token', t);",
        )

    def test_cookies(self) -> None:
        flag, missing = "readable by scripts", "set without `httpOnly`"
        self.told(
            APP,
            {
                "res.cookie('token', token);": missing,
                "res.cookie('session', id, {\n  maxAge: DAY,\n  secure: true,\n});": missing,
                "(await cookies()).set('session', id, { path: '/' });": missing,
                "cookieStore.set({ name: 'auth_token', value: token });": missing,
                "setCookie(event, 'session', id, { path: '/' });": missing,
                "const cookie = { maxAge: DAY, httpOnly: false };": flag,
            },
        )
        self.silent(
            APP,
            "res.cookie('theme', theme);",
            "res.cookie('token', token, cookieOptions);",
            "res.cookie('token', token, { ...defaults });",
            "res.cookie('session', id, {\n  secure: true,\n  httpOnly: true,\n});",
            "res.cookie('token', '', { maxAge: 0 });",
            "res.cookie('csrf_token', token);",
            "const cookie = { name: 'csrf', httpOnly: false };",
            "const panel = { title: 'a', secure: false };",
        )
        self.told(
            VIEW,
            {
                "response.set_cookie('session', key, max_age=DAY)": missing,
                "response.set_cookie(key='token', value=token)": missing,
                "SESSION_COOKIE_HTTPONLY = False": flag,
            },
        )
        self.silent(
            VIEW,
            "response.set_cookie('session', key, httponly=True)",
            "response.set_cookie('language', code)",
        )

    def test_keys_that_stand_in_the_code(self) -> None:
        unset, fixed = "has a value in the code for when it is not set", "stands in the code"
        self.told(
            APP,
            {
                "const key = process.env.JWT_SECRET || 'change-me';": "`JWT_SECRET` " + unset,
                'secret: process.env["SESSION_SECRET"] ?? "dev",': "`SESSION_SECRET` " + unset,
                "const token = jwt.sign({ id }, 'my-key', { expiresIn: '1d' });": fixed,
                "jwt.verify(token, 'my-key');": fixed,
                "app.use(session({ secret: 'keyboard cat', resave: false }));": fixed,
                "app.use(session({\n  secret: 'keyboard cat',\n}));": fixed,
                "app.use(cookieParser('kekse'));": fixed,
            },
        )
        self.silent(
            APP,
            "const key = process.env.JWT_SECRET;",
            "const key = process.env.JWT_SECRET || '';",
            "const port = process.env.PORT || '3000';",
            "const region = process.env.AWS_REGION ?? 'eu-west-1';",
            "const token = jwt.sign({ id }, key, { algorithm: 'HS256' });",
            "app.use(session({ secret: env.SESSION_SECRET }));",
            "app.use(cookieParser());",
        )
        self.told(
            SETTINGS,
            {
                "SECRET_KEY = os.environ.get('SECRET_KEY', 'dev')": "`SECRET_KEY` " + unset,
                'KEY = os.getenv("JWT_SECRET", "x")': "`JWT_SECRET` " + unset,
                "SECRET_KEY = config('SECRET_KEY', default='abc')": "`SECRET_KEY` " + unset,
                "SECRET_KEY = 'dev key'": fixed,
                "app.secret_key = 'dev'": fixed,
                "app.config['SECRET_KEY'] = 'dev'": fixed,
                "return jwt.encode(claims, 'my-key', algorithm='HS256')": fixed,
            },
        )
        self.silent(
            SETTINGS,
            "SECRET_KEY = os.environ['SECRET_KEY']",
            "SECRET_KEY = os.environ.get('SECRET_KEY', '')",
            "LANGUAGE = os.environ.get('LANGUAGE', 'ar')",
            "SECRET_KEY = read_secret('app')",
            "return jwt.encode(claims, settings.SECRET_KEY, algorithm='HS256')",
        )
        self.silent("shop/settings/dev.py", "SECRET_KEY = 'dev key'")

    def test_tokens(self) -> None:
        self.told(
            APP,
            {
                "jwt.verify(token, key, { algorithms: ['HS256', 'none'] });": "without a signature",
                "const resetToken = Math.random().toString(36);": "can be guessed",
            },
        )
        self.told(
            VIEW,
            {
                "claims = jwt.decode(token, algorithms=['none'])": "without a signature",
                "jwt.decode(token, options={'verify_signature': False})": "without a check",
                "reset_code = ''.join(random.choices(digits, k=6))": "can be guessed",
            },
        )
        self.assertEqual(
            ["critical"], self.severity(VIEW, "jwt.decode(token, algorithms=['none'])")
        )
        self.silent(
            APP,
            "jwt.verify(token, key, { algorithms: ['HS256'] });",
            "const token = crypto.randomUUID();",
            "const footprint = Math.random() * 360;",
            "const compression = { algorithm: 'none' };",
        )
        self.silent(VIEW, "code = secrets.token_urlsafe()", "price = random.randint(1, 9)")

    def test_passwords(self) -> None:
        fast, plain, log = "hashed with a fast function", "compared as text", "goes into the log"
        self.told(
            APP,
            {
                "const h = crypto.createHash('sha256').update(password).digest('hex');": fast,
                "if (user.password !== password) return null;": plain,
                "console.log('login', email, password);": log,
                "logger.info(`token of ${id}: ${session.accessToken}`);": log,
            },
        )
        self.told(
            VIEW,
            {
                "digest = hashlib.md5(password.encode()).hexdigest()": fast,
                "if user.password == form.password.data:": plain,
                "print(username, password)": log,
                "print('password: {}'.format(password))": log,
                "logger.info('token %s' % access_token)": log,
            },
        )
        self.silent(
            APP,
            "const h = crypto.createHash('sha256').update(file).digest('hex');",
            "if (password !== confirmPassword) return 'different';",
            "if (body.password === body.passwordAgain) save();",
            "if (user.password === undefined) return null;",
            "if (reason === ResetPasswordReason.Expired) show();",
            "console.log('password changed');",
            "logger.info({ hasPassword: Boolean(password) });",
        )
        self.silent(
            VIEW,
            "logger.info('token %s', mask(token))",
            "digest = hashlib.sha256(body).hexdigest()",
        )

    def test_what_a_browser_and_a_network_are_told(self) -> None:
        login, public = "as the visitor who is logged in here", "(CORS *)"
        self.told(
            APP,
            {
                "app.use(cors());": public,
                "app.use(cors({ origin: '*' }));": public,
                "res.setHeader('Access-Control-Allow-Origin', '*');": public,
                "app.use(cors({ origin: true, credentials: true }));": login,
                "app.use(cors({\n  origin: (o, done) => done(null, true),\n"
                "  credentials: true,\n}));": login,
                "res.setHeader('Access-Control-Allow-Origin', req.headers.origin);\n"
                "res.setHeader('Access-Control-Allow-Credentials', 'true');": login,
                "const csp = \"script-src 'self' 'unsafe-inline'\";": "content security policy",
                "app.use(helmet({ contentSecurityPolicy: false }));": "content security policy",
                "process.env.NODE_TLS_REJECT_UNAUTHORIZED = '0';": "No connection",
                "const agent = new https.Agent({ rejectUnauthorized: false });": "TLS",
                "const ai = new OpenAI({ apiKey, dangerouslyAllowBrowser: true });": "browser",
                "frame.contentWindow.postMessage({ token }, '*');": "to any site",
                "images: {\n  remotePatterns: [{ hostname: '**' }],\n}": "on your bill",
            },
        )
        self.silent(
            APP,
            "app.use(cors({ origin: sites, credentials: true }));",
            "if (sites.includes(origin)) {\n"
            "  res.setHeader('Access-Control-Allow-Origin', req.headers.origin);\n"
            "  res.setHeader('Access-Control-Allow-Credentials', 'true');\n}",
            "const csp = \"script-src 'self'; style-src 'unsafe-inline'\";",
            "frame.contentWindow.postMessage({ token }, origin);",
            "window.parent.postMessage('ready', '*');",
            "window.parent.postMessage({ type: 'ready' }, '*');",
            "images: {\n  remotePatterns: [{ hostname: 'cdn.example.com' }],\n}",
        )
        self.silent("vite.config.ts", "server: { cors: { origin: '*' } },")
        self.told(
            VIEW,
            {
                "requests.get(url, verify=False)": "TLS",
                "context.verify_mode = ssl.CERT_NONE": "TLS",
                'options = {"cert_reqs": ssl.CERT_NONE}': "TLS",
                "urlopen(url, context=ssl._create_unverified_context())": "TLS",
                "CORS_ALLOW_ALL_ORIGINS = True": public,
                "CORS_ALLOW_ALL_ORIGINS = True\nCORS_ALLOW_CREDENTIALS = True": login,
                "allow_origins=['*'],\nallow_credentials=True,": login,
            },
        )
        self.silent(
            VIEW,
            "check(token, verify=False)",
            "requests.get(url, verify=CA_FILE)",
            "context.verify_mode = ssl.CERT_REQUIRED",
            'MODES = {"CERT_NONE": ssl.CERT_NONE}',
        )
        self.told(".env", {"NODE_TLS_REJECT_UNAUTHORIZED=0": "No connection"})

    def test_files(self) -> None:
        whole = "Every file of the project can be downloaded"
        self.told(
            APP,
            {
                "app.use(express.static(__dirname));": whole,
                "app.use(express.static('.'));": whole,
                "app.use(express.static(path.join(__dirname, '..')));": whole,
                "const doc = libxmljs.parseXml(xml, { noent: true });": "XML",
                "fs.chmodSync(file, 0o777);": "Everybody on this machine",
            },
        )
        self.silent(
            APP,
            "app.use(express.static('public'));",
            "app.use(express.static(path.join(__dirname, 'public')));",
            "fs.chmodSync(file, 0o755);",
        )
        self.told(
            VIEW,
            {
                "app.mount('/', StaticFiles(directory='.'))": whole,
                "import tarfile\ntar = tarfile.open(path)\ntar.extractall(folder)": "outside",
                "parser = etree.XMLParser(resolve_entities=True)": "XML",
            },
        )
        self.silent(
            VIEW,
            "app.mount('/static', StaticFiles(directory='static'))",
            "import tarfile\ntar.extractall(folder, filter='data')",
            "import zipfile\nzipfile.ZipFile(path).extractall(folder)",
        )
        self.told("Dockerfile", {"RUN chmod -R 777 /app": "Everybody on this machine"})
        self.silent("Dockerfile", "RUN chmod -R 755 /app")

    def test_objects_that_are_merged(self) -> None:
        self.told(APP, {"target[key] = merge(target[key], source[key]);": "__proto__"})
        self.silent(
            APP,
            "rows[index] = merge(rows[index], row);",
            "if (key === '__proto__') continue;\ntarget[key] = merge(target[key], source[key]);",
        )


class PageTests(WebSecurityTests):
    def test_a_web_address_checked_by_a_part_of_it(self) -> None:
        part = "by a part of its text"
        self.told(
            "src/link.ts",
            {
                "if (url.startsWith('https://zoom.us')) open(url);": part,
                "return new URL(link).hostname.endsWith('zoom.us');": part,
                "const ok = meetingUrl.toLowerCase().includes('zoom.us');": part,
                "const ok = (url ?? '').includes('zoom.us');": part,
            },
        )
        self.told(
            "app/links.py",
            {
                'return link.startswith("https://zoom.us")': part,
                'return urlsplit(link).hostname.endswith("zoom.us")': part,
                'if "zoom.us" not in data.meeting_url:': part,
                'return (urlsplit(link).hostname or "").endswith("zoom.us")': part,
                'return link.startswith(\n    ("https://zoom.us", "https://zoom.com")\n)': part,
            },
        )
        self.silent(
            "src/link.ts",
            "if (url.startsWith('https://zoom.us/')) open(url);",
            "const ok = host === 'zoom.us' || host.endsWith('.zoom.us');",
            "if (url.endsWith('report.pdf')) download(url);",
            "const ok = ['zoom.us'].includes(host);",
            "if (url.startsWith('http://localhost')) mock();",
        )
        self.silent(
            "app/links.py",
            'return host == "zoom.us" or host.endswith(".zoom.us")',
            'if not link.startswith("https://"):',
            'if "zoom.us" in allowed_hosts:',
            'if "index.html" in url:',
            'if "orders.list" in url.url_name:',
        )

    def test_html_of_templates(self) -> None:
        self.told(
            "shop/templates/list.html",
            {
                "<li>{{ item.title|safe }}</li>": "Raw HTML",
                "<li>{{ item.title | truncate(9) | safe }}</li>": "Raw HTML",
            },
        )
        self.silent(
            "shop/templates/list.html",
            "<li>{{ item.title }}</li>",
            "<li>{{ item.title|escape|safe }}</li>",
            "<script>const data = {{ data|tojson|safe }};</script>",
            "<p>{{ _('Hello <b>you</b>')|safe }}</p>",
            "<p>{{ form.name.label_tag|safe }}</p>",
            "<i>{{ item.icon|safe }}</i>",
        )
        self.silent("shop/templates/hello.txt.html", "Hello {{ name|safe }}")
        self.silent("shop/templates/emails/hello.html", "<p>Hello {{ name|safe }}</p>")

    def test_html_of_components(self) -> None:
        raw = "goes into the page as HTML"
        self.told(
            "src/Note.vue",
            {
                '<p v-html="note.body"></p>': "`body` " + raw,
                # What a tag says about the same name cleans nothing.
                '<li v-for="(note, i) in notes" :key="note.id" class="icon">\n'
                '<p v-html="note.body"></p>': "`body` " + raw,
            },
        )
        self.told("src/Note.svelte", {"<p>{@html message}</p>": "`message` " + raw})
        self.told("src/Note.astro", {"<p set:html={intro} />": "`intro` " + raw})
        self.silent(
            "src/Note.vue",
            """<p v-html="'<b>hello</b>'"></p>""",
            '<p v-html="sanitize(note.body)"></p>',
            "<p v-html=\"$t('intro')\"></p>",
            '<p v-html="icon"></p>',
            "<p v-html=\"kind === 'late' ? icons.clock : icons.bell\"></p>",
            '<p v-html="shown"></p>\n<script setup>\n'
            "const shown = computed(() => DOMPurify.sanitize(note.body));\n</script>",
        )
        self.silent(
            "src/Note.svelte",
            "<script>\n  $: html = marked(DOMPurify.sanitize(text));\n</script>\n{@html html}",
        )

    def test_data_in_a_script(self) -> None:
        self.told(
            "src/Shop.tsx",
            {"<script dangerouslySetInnerHTML={{ __html: JSON.stringify(shop) }} />": "</script>"},
        )
        self.silent(
            "src/Shop.tsx",
            "<script\n  dangerouslySetInnerHTML={{\n"
            "    __html: JSON.stringify(shop).replace(/</g, '\\\\u003c'),\n  }}\n/>",
        )

    def test_secrets_with_a_public_name(self) -> None:
        reach = "every visitor's browser"
        self.told(
            "src/pay.ts",
            {
                "const k = process.env.NEXT_PUBLIC_STRIPE_SECRET;": reach,
                "const k = import.meta.env.VITE_OPENAI_API_KEY;": reach,
                "const k = import.meta.env.PUBLIC_ADMIN_PASSWORD;": reach,
                "import { PUBLIC_DB_PASSWORD } from '$env/static/public';": reach,
            },
        )
        self.told(".env.example", {"NEXT_PUBLIC_SUPABASE_SERVICE_ROLE_KEY=": reach})
        self.silent(
            "src/pay.ts",
            "const k = process.env.STRIPE_SECRET;",
            "const k = process.env.NEXT_PUBLIC_STRIPE_PUBLISHABLE_KEY;",
            "const on = process.env.NEXT_PUBLIC_DISABLE_PASSWORD_LOGIN;",
            "const url = process.env.NEXT_PUBLIC_PASSWORD_RESET_URL;",
            "const k = env.PUBLIC_TOKEN_SUBJECT_SECRET;",
        )
        self.silent("src/env.d.ts", "readonly VITE_DATABASE_URL: string;")


class PythonTests(WebSecurityTests):
    def test_input_that_runs(self) -> None:
        text = "Input could run as code"
        self.told(
            VIEW,
            {
                "subprocess.run(command, shell=True)": text,
                "os.system(f'convert {name}')": text,
                "data = pickle.loads(body)": text,
                "data = yaml.load(body)": text,
                "data = yaml.load(body, Loader=yaml.Loader)": text,
                "value = eval(text)": text,
            },
        )
        self.silent(
            VIEW,
            "subprocess.run(['convert', name])",
            "subprocess.run('ls | wc -l', shell=True)",
            "os.system('clear')",
            "data = yaml.safe_load(body)",
            "data = yaml.load(body, Loader=yaml.SafeLoader)",
            "data = pickle.loads(verified(body))",
            "def eval(self, text):",
            "model.eval()",
        )
        self.silent("scripts/release.py", "subprocess.run(command, shell=True)")

    def test_settings_of_django_and_flask(self) -> None:
        self.told(
            VIEW,
            {
                "@csrf_exempt\ndef pay(request):\n    return save(request)": "CSRF",
                "DEBUG = True": "debug setting",
                "app.run(host='0.0.0.0', debug=True)": "debug setting",
                "permission_classes = [AllowAny]": "open to everyone",
                "class Meta:\n    model = User\n    fields = '__all__'": "Every field",
                "assert request.user.is_staff": "-O",
            },
        )
        self.silent(
            VIEW,
            "@csrf_exempt\ndef stripe_webhook(request):\n    return save(request)",
            "@csrf_exempt\ndef paid(request):\n    check_signature(request)",
            "DEBUG = env.bool('DEBUG')",
            "app.run(host='127.0.0.1', debug=True)",
            "permission_classes = [IsAuthenticated]",
            "assert request.user.is_authenticated",
            "assert user.is_staff in (True, False)",
        )
        self.silent("shop/settings/local.py", "DEBUG = True")
        self.silent("shop/webhooks.py", "permission_classes = [AllowAny]")
        self.silent("shop/admin.py", "class Meta:\n    fields = '__all__'")

    def test_a_line_that_a_linter_told_about(self) -> None:
        self.silent(
            VIEW,
            "data = pickle.loads(kept)  # noqa: S301 - our own cache",
            "class Meta:\n    model = User\n    fields = '__all__'  # noqa: DJ007",
            "requests.get(url, verify=False)  # nosec B501",
        )
        self.told(
            VIEW,
            {
                "data = pickle.loads(kept)  # noqa: E501": "Input could run as code",
                "data = pickle.loads(kept)  # noqa": "Input could run as code",
            },
        )

    def test_a_check_above_its_route(self) -> None:
        late = "`@login_required` stands above the route"
        self.told(
            VIEW,
            {
                "@login_required\n@app.route('/orders')\ndef orders():": late,
                "@login_required\n@cached\n@bp.get('/orders')\ndef orders():": late,
                "@permission_classes([IsAdmin])\n@api_view(['GET'])\ndef orders(request):": (
                    "`@permission_classes` stands above the route"
                ),
            },
        )
        self.assertEqual(
            ["critical"],
            self.severity(VIEW, "@login_required\n@app.route('/orders')\ndef orders():"),
        )
        self.silent(
            VIEW,
            "@app.route('/orders')\n@login_required\ndef orders():",
            "@app.route('/orders')\n@app.route('/')\n@login_required\ndef orders():",
            "@login_required\n@api_view(['GET'])\ndef orders(request):",
            "@api_view(['GET'])\n@permission_classes([IsAdmin])\ndef orders(request):",
            "@app.route('/a')\ndef a():\n    pass\n\n\n@login_required\ndef b():",
        )

    def test_a_check_that_is_added_above_an_old_route(self) -> None:
        text = "@login_required\n@app.route('/orders')\ndef orders():\n    return page()"
        change = FileChange("M", VIEW, added=[(1, "@login_required")], new_text=text)
        found = websec.detect(DiffContext(Path("."), "", "", [change]))
        self.assertEqual([1], [finding.line for finding in found])


class DatabaseRuleTests(WebSecurityTests):
    def test_rules_of_firebase(self) -> None:
        change, read = "Anybody can change or delete", "Anybody can read these"
        self.told(
            "firestore.rules",
            {
                "allow read, write: if true;": change,
                "allow write;": change,
                "allow read: if true;": read,
                "allow write: if request.time < timestamp.date(2027, 1, 1);": "Until this date",
            },
        )
        self.silent(
            "firestore.rules",
            "allow read, write: if request.auth != null && request.auth.uid == userId;",
            "allow read: if resource.data.public == true;",
        )
        self.told("database.rules.json", {'".write": true,': change, '".write": "true",': change})
        self.silent("database.rules.json", '".write": "auth.uid === $uid",')


class FileTests(WebSecurityTests):
    def test_files_that_nobody_runs_are_left_out(self) -> None:
        for path in ("README.md", "tests/test_views.py", "src/app.test.ts"):
            self.silent(path, "eval(text)")
        # A bundle, and a library that somebody copied into the project.
        self.silent("static/main.js", "__webpack_require__(1);\neval(text);")
        self.silent("static/vendor/jquery.js", "eval(text);")


if __name__ == "__main__":
    unittest.main()
