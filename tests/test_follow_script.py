"""What a visitor sends, followed through JavaScript and TypeScript."""

from __future__ import annotations

from web_harness.detectors import follow_script
from web_harness.detectors.follow import Hole, Project

from .helpers import FollowTestCase

# One small program for each place where a framework gives the code what a visitor sent. Each is
# followed alone, so the quick look at a file (`MAY_READ`) must know the place too.
SOURCES = {
    "Express": """
        app.get('/', (req, res) => { eval(req.query.x); });  // ! code
        app.get('/', (req, res) => { eval(req.params.x); });  // ! code
        app.get('/', (req, res) => { eval(req.body); });  // ! code
        app.post('/', (req, res) => { fs.unlink('up/' + req.file.originalname); });  // ! path
        app.post('/', (req, res) => { fs.unlink('up/' + req.files[0].name); });  // ! path
        app.post('/', (req, res) => { fs.unlink(req.file.path); });
        app.get('/', (req, res) => { eval(req.headers['x-a']); });  // ! code
        app.get('/', (req, res) => { eval(req.header('x-a')); });  // ! code
        app.get('/', (req, res) => { eval(req.get('x-a')); });  // ! code
        app.get('/', (req, res) => { eval(req.cookies.x); });  // ! code
        """,
    "a function of its own": """
        module.exports.show = (req, res) => {
          eval(req.query.x);  // ! code
        };
        """,
    "an argument with any name": """
        router.get('/', async function (request_, response) {
          eval(request_.query.x);  // ! code
        });
        """,
    "Node": """
        http.createServer((req, res) => {
          const { query } = url.parse(req.url, true);
          eval(query.x);  // ! code
        });
        """,
    "Fastify": """
        fastify.get('/', async (request, reply) => {
          const { x } = request.query;
          eval(x);  // ! code
        });
        """,
    "Koa": """
        router.get('/', async (ctx) => {
          eval(ctx.query.x);  // ! code
          eval(ctx.params.x);  // ! code
          eval(ctx.request.body.x);  // ! code
        });
        """,
    "Hono": """
        app.post('/', async (c) => {
          eval(c.req.query('x'));  // ! code
          eval(c.req.param('x'));  // ! code
          eval((await c.req.json()).x);  // ! code
          eval((await c.req.parseBody())['x']);  // ! code
          eval(c.req.header('x'));  // ! code
          eval(c.req.valid('json').x);
        });
        """,
    "a route handler of Next.js": """
        export async function POST(request: NextRequest) {
          const { searchParams } = new URL(request.url);
          eval(searchParams.get('x'));  // ! code
          eval(request.nextUrl.searchParams.get('x'));  // ! code
          eval((await request.json()).x);  // ! code
          eval((await request.formData()).get('x'));  // ! code
        }
        """,
    "the headers of Next.js": """
        import { cookies, headers } from 'next/headers';
        export async function find() {
          eval((await cookies()).get('x').value);  // ! code
          eval((await headers()).get('x'));  // ! code
        }
        """,
    "an API route of Next.js": """
        export default async function handler(req: NextApiRequest, res: NextApiResponse) {
          eval(req.query.x);  // ! code
        }
        """,
    "a server action": """
        'use server';
        export async function save(text: string, count: number) {
          eval(text);  // ! code
          eval(count);
          await write(text);  // ! code
        }
        const read = async (id: string) => eval(id);  // ! code
        export { read };  // the browser can call it, and not `write`
        async function write(text: string) {
          eval(text);
        }
        """,
    "a server action in a component": """
        export default function Page() {
          async function save(text: string) {
            'use server';
            eval(text);  // ! code
          }
          return <Form action={save} />;
        }
        """,
    "a form": """
        export async function save(form: FormData) {
          eval(form.get('x'));  // ! code
        }
        """,
    "getServerSideProps": """
        export async function getServerSideProps({ query, params }) {
          eval(query.x);  // ! code
          eval(params.x);  // ! code
        }
        """,
    "Remix": """
        export const loader = async ({ request, params }: LoaderFunctionArgs) => {
          eval(params.x);  // ! code
          eval(new URL(request.url).searchParams.get('x'));  // ! code
        };
        """,
    "h3": """
        export default defineEventHandler(async (event) => {
          eval(getQuery(event).x);  // ! code
          eval((await readBody(event)).x);  // ! code
          eval(getRouterParam(event, 'x'));  // ! code
          eval(getCookie(event, 'x'));  // ! code
          eval(getHeader(event, 'x'));  // ! code
          eval(getRequestURL(event).searchParams.get('x'));  // ! code
        });
        """,
    "Nest": """
        @Controller('items')
        export class Items {
          @Get(':id')
          one(@Param('id') id: string, @Query('n', ParseIntPipe) n: number) {
            eval(id);  // ! code
            eval(n);
          }
          @Post()
          add(@Body() body: Item, @Headers('x-a') agent: string) {
            eval(body.name);  // ! code
            eval(agent);  // ! code
          }
          @Post('file')
          file(@UploadedFile() file: Express.Multer.File) {
            fs.unlink('up/' + file.originalname);  // ! path
          }
        }
        """,
    "tRPC": """
        export const items = router({
          find: publicProcedure.input(z.object({ x: z.string() })).query(({ input }) => {
            return eval(input.x);  // ! code
          }),
        });
        """,
    "GraphQL": """
        const typeDefs = gql`type Query { item(x: String): Item }`;
        const resolvers = {
          Query: {
            item: (parent, args) => eval(args.x),  // ! code
            other: async (_, { x }) => eval(x),  // ! code
          },
        };
        """,
    "socket.io": """
        const io = require('socket.io')(server);
        io.on('connection', (socket) => {
          socket.on('say', (message) => {
            eval(message.text);  // ! code
          });
          socket.on('disconnect', (reason) => eval(reason));
        });
        """,
    "AWS Lambda": """
        exports.handler = async (event) => {
          eval(event.queryStringParameters.x);  // ! code
          eval(event.pathParameters.x);  // ! code
          eval(JSON.parse(event.body).x);  // ! code
        };
        """,
    "the address in a browser": """
        const query = new URLSearchParams(window.location.search);
        eval(query.get('x'));  // ! code
        eval(location.hash.slice(1));  // ! code
        """,
    "the document": "eval(document.URL.split('#')[1]);  // ! code",
    "React": """
        function Page() {
          const [query] = useSearchParams();
          const { id } = useParams();
          eval(query.get('x'));  // ! code
          eval(id);  // ! code
        }
        """,
    "the location of React Router": """
        const { search } = useLocation();
        eval(new URLSearchParams(search).get('x'));  // ! code
        """,
    "Vue Router": """
        const route = useRoute();
        eval(route.query.x);  // ! code
        """,
    "Angular": """
        export class Page {
          constructor(private route: ActivatedRoute) {}
          ngOnInit() {
            eval(this.route.snapshot.queryParamMap.get('x'));  // ! code
          }
        }
        """,
    "Astro": "eval(Astro.url.searchParams.get('x'));  // ! code",
    "SvelteKit": """
        <script>
          import { page } from '$app/stores';
          eval($page.url.searchParams.get('x'));  // ! code
        </script>
        """,
}
BY_PATH = {
    "app/items/[id]/route.ts": """
        export async function GET(_: unknown, context: { params: { id: string } }) {
          eval(context.params.id);  // ! code
        }
        """,
    "app/api/items/[id]/route.js": """
        export async function GET(request, { params }) {
          eval((await params).id);  // ! code
        }
        """,
    "app/items/[id]/page.tsx": """
        type Props = { params: Promise<{ id: string }>; searchParams: Promise<{ next?: string }> };
        export default async function Page({ params, searchParams }: Props) {
          const { id } = await params;
          const { next } = await searchParams;
          if (next) redirect(next);  // ! redirect
          eval(id);  // ! code
          return <Item />;
        }
        """,
    "src/routes/items/+page.server.ts": """
        export const load = async ({ url, params }) => {
          eval(url.searchParams.get('x'));  // ! code
          eval(params.id);  // ! code
        };
        """,
    "src/routes/login/+page.server.ts": """
        export const actions = {
          login: async ({ request, url }) => {
            const form = await request.formData();
            eval(form.get('x'));  // ! code
            redirect(303, url.searchParams.get('next') ?? '/');  // ! redirect
          },
        };
        """,
    "src/routes/items/+server.js": """
        export async function GET({ url }) {
          return new Response(await fs.readFile('files/' + url.searchParams.get('x')));  // ! path
        }
        """,
}


class SourceTests(FollowTestCase):
    follow = follow_script

    def test_every_framework(self) -> None:
        for name, text in SOURCES.items():
            with self.subTest(name):
                self.follows(text)

    def test_what_the_name_of_a_file_tells(self) -> None:
        for path, text in BY_PATH.items():
            with self.subTest(path):
                self.follows(text, path)

    def test_a_request_that_is_no_visitors(self) -> None:
        self.follows("""
            const request = buildRequest();
            eval(request.body.x);
            function send(request: { body: string }) { eval(request.body); }
            function show(req: Request) { eval(req.query.x); }  // ! code
            """)

    def test_what_a_visitor_can_only_send_for_oneself(self) -> None:
        # Nobody can make another visitor send a header, so it is no trap for others.
        self.follows("""
            app.get('/', (req, res) => {
              res.redirect(req.headers.referer);
              res.send('<p>' + req.headers['user-agent'] + '</p>');
              exec('log ' + req.headers['user-agent']);  // ! shell
            });
            const { exec } = require('child_process');
            """)


class HarmTests(FollowTestCase):
    follow = follow_script

    def in_route(self, lines: str, before: str = "") -> None:
        """Follows these lines in a route where `x` and `y` come from the visitor."""
        self.follows(
            f"{before}\napp.post('/', async (req, res) => {{\n"
            f"const {{ x, y }} = req.body;\n{lines}\n}});\n"
        )

    def test_queries(self) -> None:
        self.in_route("""
            await db.query(`SELECT * FROM users WHERE name = '${x}'`);  // ! sql
            await db.query("SELECT * FROM users WHERE name = '" + x + "'");  // ! sql
            await db.query({ text: `SELECT * FROM users WHERE name = '${x}'` });  // ! sql
            await db.query('SELECT * FROM users WHERE name = $1', [x]);
            await axios.get(`${API}items?name=${name}&limit=${limit}`);
            await db.query({ text: 'SELECT * FROM users WHERE name = $1', values: [x] });
            await prisma.$queryRawUnsafe(`SELECT * FROM users ORDER BY ${x}`);  // ! sql
            await prisma.$queryRaw`SELECT * FROM users WHERE name = ${x}`;
            await sql`SELECT * FROM users WHERE name = ${x}`;
            await knex('users').whereRaw(`name = '${x}'`);  // ! sql
            await knex('users').orderByRaw(x + ' desc');  // ! sql
            await repo.createQueryBuilder('u').where(`u.name = '${x}'`).getMany();  // ! sql
            await repo.createQueryBuilder('u').where('u.name = :x', { x }).getMany();
            db.all("SELECT * FROM users WHERE name = '" + x + "'", show);  // ! sql
            users.get(x);
            """)

    def test_a_query_in_steps(self) -> None:
        self.in_route("""
            let query = 'SELECT * FROM users WHERE 1 = 1';
            if (x) query += ` AND name = '${x}'`;
            await db.query(query);  // ! sql
            const conditions = [];
            const values = [];
            conditions.push(`email LIKE '%${y}%'`);
            values.push(x);
            await db.query('SELECT * FROM users WHERE ' + conditions.join(' AND '));  // ! sql
            await db.query('SELECT * FROM users WHERE a = $1', values);
            """)

    def test_a_value_in_the_text_of_a_query(self) -> None:
        # Nobody can see from here where these come from, but a query is no place for them.
        self.follows("""
            async function find(name, ids, table, limit) {
              await db.query(`SELECT * FROM users WHERE name = '${name}'`);  // ! value
              await db.query('SELECT * FROM users WHERE id = ' + ids[0]);  // ! value
              await db.query(`SELECT * FROM users WHERE id IN (${ids.join(',')})`);  // ! value
              await db.query(`SELECT * FROM users WHERE name = "${name}"`);  // ! value
              await db.query(`SELECT * FROM users u, t WHERE u.id = "${name}"."id"`);
              await db.query(`SELECT * FROM users WHERE a = ${ids.length} LIMIT ${limit}`);
              await db.query(`SELECT * FROM ${table} WHERE a = $1`, [name]);
              await db.query(`SELECT * FROM users WHERE id IN (${ids.map(() => '?')})`, ids);
              await db.query(`SELECT * FROM users WHERE state = ${State.Open}`);
              await db.query(`SELECT * FROM users WHERE state = '${DEFAULT_STATE}'`);
              await db.query(`SELECT * FROM users WHERE name = ${escape(name)}`);
              await db.query(`SET search_path = ${table}`);
              await db.query(`SELECT * FROM users WHERE name = ${sqlString(name)}`);
              await db.query(`SELECT * FROM users WHERE name = ${knex.raw('?', [name])}`);
              console.log(`SELECT * FROM users WHERE name = '${name}'`);
            }
            """)

    def test_a_value_that_is_one_of_a_few(self) -> None:
        self.follows("""
            async function find(order: 'asc' | 'desc', kind: "a" | "b" | undefined, all: string) {
              await db.query(`SELECT * FROM users WHERE a = '${order}' AND b = '${kind}'`);
              await db.query(`SELECT * FROM users WHERE a = '${all}'`);  // ! value
            }
            """)

    def test_a_value_that_the_code_looked_at(self) -> None:
        self.follows("""
            async function find(kind, name, id) {
              if (!KINDS.includes(kind)) throw new Error('kind');
              if (!/^[a-z]+$/.test(name)) throw new Error('name');
              await db.query(`SELECT * FROM users WHERE a = '${kind}' AND b = '${name}'`);
              await db.query(`SELECT * FROM users WHERE a = '${kind}' AND b = '${id}'`);  // ! value
            }
            async function other(kind) {
              await db.query(`SELECT * FROM users WHERE a = '${kind}'`);  // ! value
            }
            """)

    def test_a_type_that_names_the_few(self) -> None:
        self.follows("""
            type Kind = 'info' | 'error';
            type Name = string;
            function show(kind: Kind, name: Name) {
              box.innerHTML = `<p class="${kind}"></p>`;
              box.innerHTML = `<p class="${name}"></p>`;  // ! markup
            }
            """)

    def test_a_number_in_a_query(self) -> None:
        self.follows("""
            async function find(id: number, name: string, { page }: { page: number }) {
              const count = Number(name);
              await db.query(`SELECT * FROM users WHERE id = ${id} AND page = ${page}`);
              await db.query(`SELECT * FROM users WHERE n = ${count} OR n = ${parseInt(name)}`);
              await db.query(`SELECT * FROM users WHERE n = ${name.length - 1}`);
              await db.query(`SELECT * FROM users WHERE n = ${name}`);  // ! value
            }
            """)

    def test_shells(self) -> None:
        self.in_route(
            """
            exec('convert ' + x);  // ! shell
            await run(`convert ${x}`);  // ! shell
            cp.execSync('convert ' + x);  // ! shell
            spawn('convert', [x]);
            spawn('convert', [x], { shell: true });  // ! shell
            spawn('sh', ['-c', 'convert ' + x]);  // ! shell
            spawn(x, ['a.png']);  // ! shell
            execFile('convert', [x]);
            await execa('convert', [x]);
            /a/.exec(x);
            """,
            before="""
            const cp = require('child_process');
            const { exec, spawn, execFile } = cp;
            const run = (command) => new Promise((done) => exec(command, done));
            """,
        )

    def test_a_program_of_the_project_with_the_name_of_a_shell(self) -> None:
        self.in_route("await exec(x);")  # nothing here can open a shell

    def test_a_function_with_another_name_here(self) -> None:
        self.in_route(
            """
            run('convert ' + x);  // ! shell
            start('sh', ['-c', 'convert ' + x]);  // ! shell
            now('convert ' + x);  // ! shell
            later('convert ' + x);  // ! shell
            await soon('convert ' + x);  // ! shell
            await next('convert ' + x);  // ! shell
            await exec('convert', [x]);
            await exec('sh', ['-c', 'convert ' + x]);  // ! shell
            read(x);  // ! path
            go(x);  // ! redirect
            res.send('<b>' + h(x) + '</b>');
            box.innerHTML = h(user.name);
            box.innerHTML = other(user.name);  // ! markup
            """,
            """
            import { exec as run, spawn as start } from 'node:child_process';
            import { readFile as read } from 'fs/promises';
            import { redirect as go } from 'next/navigation';
            import { escapeHtml as h, shorten as other } from './text';
            const { execSync: now } = require('child_process');
            const later = require('child_process').exec;
            const soon = promisify(run);
            const next = util.promisify(cp.exec);
            const exec = promisify(execFile);
            """,
        )

    def test_code(self) -> None:
        self.in_route("""
            eval(x);  // ! code
            new Function('a', 'return ' + x)(1);  // ! code
            vm.runInNewContext(x, {});  // ! code
            new vm.Script(x);  // ! code
            require(x);  // ! code
            await import(x);  // ! code
            await import(`./posts/${x}.mdx`);
            serialize.unserialize(x);  // ! code
            """)

    def test_templates(self) -> None:
        self.in_route("""
            ejs.render(x, {});  // ! template
            pug.compile('p ' + x);  // ! template
            ejs.render('<p><%= x %></p>', { x });
            _.template(x)({});  // ! template
            this.render(x);
            """)

    def test_files(self) -> None:
        self.in_route("""
            await fs.readFile(x);  // ! path
            await fs.promises.readFile(path.join('files', x));  // ! path
            fs.createReadStream(`files/${x}`).pipe(res);  // ! path
            await fs.rename('files/a', 'files/' + x);  // ! path
            await fs.readFile(path.join('files', path.basename(x)));
            await fs.readFile('files/' + encodeURIComponent(x));
            res.sendFile(path.join(__dirname, x));  // ! path
            res.sendFile(x, { root: 'files' });
            res.download('files/' + x);  // ! path
            res.render(x);  // ! path
            store.readFile(x);
            """)

    def test_a_file_function_by_its_own_name(self) -> None:
        self.in_route("await readFile(x);  // ! path", "import { readFile } from 'fs/promises';")
        self.in_route("await readFile(x);", "import { readFile } from './files';")

    def test_addresses(self) -> None:
        self.in_route(
            """
            await fetch(x);  // ! address
            await fetch(new URL(x));  // ! address
            await fetch(`https://${x}/users`);  // ! address
            await fetch(`https://api.example.com/${x}`);
            await fetch('https://api.example.com/users', { body: x });
            await axios.get(x);  // ! address
            await axios({ url: x });  // ! address
            await axios.get('https://api.example.com', { params: { x } });
            http.get(x, show);  // ! address
            await page.goto(x);  // ! address
            await users.get(x);
            """,
            before="const axios = require('axios');",
        )

    def test_redirects(self) -> None:
        self.in_route("""
            res.redirect(x);  // ! redirect
            res.redirect(302, x);  // ! redirect
            res.redirect('/users/' + x);
            res.redirect(x || '/');  // ! redirect
            res.status(302).location(x);  // ! redirect
            res.setHeader('Location', x);  // ! redirect
            res.setHeader('X-Name', x);
            res.writeHead(302, { Location: x });  // ! redirect
            return NextResponse.redirect(new URL(x, req.url));  // ! redirect
            """)

    def test_html(self) -> None:
        self.in_route("""
            res.send('<h1>' + x + '</h1>');  // ! html
            res.send(`<h1>${escapeHtml(x)}</h1>`);
            res.send('Hello ' + x);
            res.send({ x });
            res.write(`<p>${x}</p>`);  // ! html
            const headers = { 'content-type': 'text/html' };
            return new Response(`<p>${x}</p>`, { headers: { ...headers } });
            return new Response(`<p>${x}</p>`, { headers: { a: 'text/html' } });  // ! html
            """)

    def test_html_in_a_browser(self) -> None:
        self.follows("""
            const x = new URLSearchParams(location.search).get('x');
            box.innerHTML = x;  // ! html
            box.innerHTML = DOMPurify.sanitize(x);
            box.textContent = x;
            box.insertAdjacentHTML('beforeend', `<p>${x}</p>`);  // ! html
            document.write(x);  // ! html
            $('#box').html(x);  // ! html
            $('#box').append('<p>' + x + '</p>');  // ! html
            $('#box').append(x);
            const Box = () => <div dangerouslySetInnerHTML={{ __html: x }} />;  // ! html
            this.html = sanitizer.bypassSecurityTrustHtml(x);  // ! html
            """)

    def test_html_that_nobody_cleaned(self) -> None:
        # Nobody can see from here who wrote it.
        self.follows("""
            function show(user, item, names, t) {
              box.innerHTML = user.bio;  // ! markup
              box.innerHTML = `<b>${user.name}</b>`;  // ! markup
              box.outerHTML = '<b>' + user.name + '</b>';  // ! markup
              box.innerHTML += item.title;  // ! markup
              box.insertAdjacentHTML('beforeend', '<li>' + item.title);  // ! markup
              box.innerHTML = '';
              box.innerHTML = '<b>Loading</b>';
              box.innerHTML = names.length + ' names';
              box.innerHTML = ICONS.star + STAR;
              box.innerHTML = `<i>${iconFor(item)}</i> ${t('hello')} ${item.count}`;
              box.innerHTML = escapeHtml(user.bio);
              box.innerHTML = DOMPurify.sanitize(user.bio);
              box.innerHTML = `<a href="/users/${encodeURIComponent(user.name)}">`;
              box.innerHTML = names.map((name) => `<b>${name}</b>`).join('');  // ! markup
              box.innerHTML = names.map((name) => `<b>${escapeHtml(name)}</b>`).join('');
              box.innerHTML = user.bio.replace(/&/g, '&amp;').replace(/</g, '&lt;');
              box.innerHTML = user.bio.replace(/a/g, 'b');  // ! markup
              const clean = DOMPurify.sanitize(user.bio);
              box.innerHTML = clean;
              const text = user.bio + sanitize(user.name);
              box.innerHTML = text;  // ! markup
              box.innerHTML = other.innerHTML;
              style.innerHTML = item.rules;
              box.textContent = user.bio;
            }
            """)

    def test_html_that_nobody_cleaned_in_react(self) -> None:
        self.follows(
            """
            const Bio = (user) => <p dangerouslySetInnerHTML={{ __html: user.bio }} />; // ! markup
            const Page = ({ post }) => (
              <article
                dangerouslySetInnerHTML={{
                  __html: post.body,  // ! markup
                }}
              />
            );
            const Clean = ({ a }) => <p dangerouslySetInnerHTML={{ __html: clean(a.body) }} />;
            const Style = ({ rules }) => <style dangerouslySetInnerHTML={{ __html: rules }} />;
            const Data = ({ data }) => (
              <script dangerouslySetInnerHTML={{ __html: JSON.stringify(data) }} />
            );
            """,
            "app/bio.tsx",
        )

    def test_the_browser_goes_there(self) -> None:
        self.follows("""
            import { useRouter } from 'next/navigation';
            const x = new URLSearchParams(location.search).get('next');
            location.href = x;  // ! redirect
            window.location = x;  // ! redirect
            location.assign(x);  // ! redirect
            location.href = '/users/' + x;
            location.href = location.href.replace('a', 'b');
            router.push(x);  // ! redirect
            router.push(`/users?name=${x}`);
            """)
        self.follows("""
            import { useRouter, useSearchParams } from 'next/navigation';
            export const Form = () => {
              const params = useSearchParams();
              const router = useRouter();
              const { push } = useRouter();
              const save = useCallback(async (data) => {
                const next = params.get('next');
                if (next) { router.push(next); }  // ! redirect
                push(next);  // ! redirect
                names.push(next);
              }, [params, router]);
            };
            """)
        self.follows("""
            import { useRouter } from 'next/router';
            export default function Page() {
              const router = useRouter();
              useEffect(() => {
                router.replace(router.query.next);  // ! redirect
              }, []);
            }
            """)
        self.follows("""
            import { useRouter } from 'vue-router';
            const router = useRouter();
            router.push(useRoute().query.next);
            """)

    def test_a_page_of_koa_and_hono(self) -> None:
        self.follows("""
            router.get('/', (ctx) => {
              ctx.body = `<p>${ctx.query.x}</p>`;  // ! html
              ctx.body = { x: ctx.query.x };
              ctx.redirect(ctx.query.next);  // ! redirect
            });
            app.get('/', (c) => c.html(`<p>${c.req.query('x')}</p>`));  // ! html
            """)

    def test_nuxt_stays_on_the_site(self) -> None:
        self.follows("""
            const route = useRoute();
            navigateTo(route.query.next);
            navigateTo(route.query.next, { external: true });  // ! redirect
            """)

    def test_operators_of_mongo(self) -> None:
        self.in_route(
            """
            await User.findOne({ name: x });  // ! operator
            await User.findOne({ name: String(x) });
            await User.findOne({ name: x.toString() });
            await User.find(req.query);  // ! operator
            await User.findOne({ name: req.query.name });  // ! operator
            await User.findById(x);
            const filter = {};
            filter.name = x;
            await User.find(filter);  // ! operator
            """,
            before="const mongoose = require('mongoose');",
        )
        self.in_route("await User.findOne({ name: x });")  # another database

    def test_code_in_a_query_of_mongo(self) -> None:
        self.in_route("users.find({ $where: `this.name == '${x}'` });  // ! code")

    def test_patterns(self) -> None:
        self.in_route("""
            new RegExp(x);  // ! pattern
            new RegExp(escapeRegExp(x));
            new RegExp('^' + _.escapeRegExp(x) + '$');
            new RegExp(PATTERNS[x].source, 'g');
            """)


class CheckedTests(FollowTestCase):
    """What the code cleans or looks at first is no hole any more."""

    follow = follow_script

    def in_route(self, lines: str, before: str = "") -> None:
        self.follows(
            f"{before}\napp.post('/', async (req, res) => {{\n"
            f"const {{ x, y }} = req.body;\n{lines}\n}});\n"
        )

    def test_a_fixed_list(self) -> None:
        self.in_route("""
            if (!ALLOWED.includes(x)) return res.status(400).end();
            eval(x);
            eval(y);  // ! code
            """)
        self.in_route("eval(ALLOWED[x]);")
        self.in_route("eval(ALLOWED.has(x) ? x : 'a');")
        self.in_route("if (ALLOWED.indexOf(x) === -1) return; eval(x);")
        self.in_route("if (!(x in ALLOWED)) return; eval(x);")

    def test_to_ask_whether_there_is_one_is_no_check(self) -> None:
        self.in_route("""
            if (!x) return res.status(400).end();
            if (typeof x !== 'string' || x.length > 10) return;
            if (x === undefined) return;
            eval(x);  // ! code
            """)

    def test_a_check_with_a_name(self) -> None:
        self.in_route("if (!isAllowed(x)) return; eval(x);")
        self.in_route("validateName(x); eval(x);")
        self.in_route("await assertAllowed(x); eval(x);")
        self.in_route("require(x); eval(x);  // ! code")
        self.in_route("if (!fs.existsSync(x)) return; fs.readFile(x);  // ! path")

    def test_an_address_of_this_site(self) -> None:
        self.in_route("if (!x.startsWith('/users')) return; res.redirect(x);")
        self.in_route("if (!x.startsWith('/')) return; res.redirect(x);  // ! redirect")
        self.in_route("if (!x.startsWith('http')) return; await fetch(x);  // ! address")
        self.in_route("if (!isUrl(x)) return; await fetch(x);  // ! address")
        self.in_route("if (new URL(x).host !== HOST) return; await fetch(x);")
        self.in_route("res.redirect(new URL(x, HOME).pathname);")

    def test_a_text_of_the_code_in_one_of_the_ways(self) -> None:
        self.in_route("""
            if (x === 'name') {
              db.query(`SELECT * FROM users ORDER BY ${x}`);
            } else {
              db.query(`SELECT * FROM users ORDER BY ${x}`);  // ! sql
            }
            """)
        self.in_route("db.query(`SELECT * FROM users ORDER BY ${x === 'name' ? x : 'id'}`);")
        self.in_route("""
            if (x !== 'name' && x !== 'id') return;
            db.query(`SELECT * FROM users ORDER BY ${x}`);
            """)
        self.in_route("""
            switch (x) {
              case 'name': db.query(`SELECT * FROM users ORDER BY ${x}`);
            }
            """)

    def test_what_the_code_puts_in_its_place(self) -> None:
        self.in_route("""
            let next = x;
            if (!next.startsWith('/users')) { next = '/'; }
            res.redirect(next);
            let name = x;
            name = 'a';
            eval(name);
            if (!y) { eval(y); }
            """)

    def test_a_number(self) -> None:
        self.in_route(
            """
            exec('head -n ' + Number(x));
            exec(`head -n ${parseInt(x, 10)}`);
            exec('head -n ' + x.length);
            exec('head -n ' + (x - 1));
            exec('head -n ' + (x > 1));
            exec('head -n ' + x);  // ! shell
            """,
            before="const { exec } = require('child_process');",
        )

    def test_what_a_replace_takes_away(self) -> None:
        self.in_route(
            """
            exec('convert ' + x.replace(/[^a-z0-9]/g, ''));
            fs.readFile('files/' + x.replace(/[.][.]/g, ''));
            fs.readFile('files/' + x.replace(/a/g, ''));  // ! path
            fs.readFile('files/' + x.replace(/\\.\\./g, ''));
            fs.readFile('files/' + x.replaceAll('/', ''));
            fs.readFile('files/' + x.replace('/', ''));  // ! path
            exec('convert ' + x.replace(/[^a-z0-9]/, ''));  // ! shell
            await db.query(`SELECT * FROM t WHERE a = '${x.replace(/'/g, "''")}'`);
            await db.query(`SELECT * FROM t WHERE a = '${x.replace("'", "''")}'`);  // ! sql
            await db.query(`SELECT * FROM t WHERE a = '${a.replace(/'/g, "''")}'`);
            await db.query(`SELECT * FROM t WHERE a = '${this.sanitizeInput(a)}'`);
            reply.sendFile(x, folder);
            res.sendFile(x, { root: folder });
            res.sendFile(x);  // ! path
            const sql = `SELECT * FROM t WHERE a = '${a.replace(/'/g, "''")}' AND b = '${b}'`;
            await db.query(sql);  // ! value
            res.send('<p>' + x.replace(/</g, '&lt;') + '</p>');
            res.send('<p>' + x.replace('a', 'b') + '</p>');  // ! html
            """,
            before="const { exec } = require('child_process');",
        )

    def test_a_list_that_is_filled_later(self) -> None:
        self.in_route("""
            const parts = [], values = [], rows = [], cards = [];
            if (x) parts.push(`name LIKE '%${x}%'`);
            await db.query('SELECT * FROM t WHERE ' + parts.join(' AND '));  // ! sql
            const where = ['seen = 1'];
            values.push(x);
            where.push(`name = $${values.length}`);
            await db.query(`SELECT * FROM t WHERE ${where.join(' AND ')}`, values);
            for (const user of users) {
              rows.push(`<li>${escapeHtml(user.name)}</li>`);
              cards.push(`<li>${user.name}</li>`);
            }
            list.innerHTML = rows.join('');
            list.innerHTML = cards.join('');  // ! markup
            """)

    def test_a_text_that_a_function_fills(self) -> None:
        self.in_route("""
            let page = '', cards = '', query = 'SELECT * FROM t WHERE seen = 1';
            users.forEach((user) => {
              page += `<li id="${user.id}">${escapeHtml(user.name)}</li>`;
              cards += `<li>${user.name}</li>`;
            });
            list.innerHTML = page;
            list.innerHTML = cards;  // ! markup
            ['name', 'city'].forEach((key) => { query += ` AND ${key} = '${x}'`; });
            await db.query(query);  // ! sql
            const title = 'Users';
            users.forEach((user) => { const title = user.name; });
            list.innerHTML = title;
            """)

    def test_what_is_put_into_a_text(self) -> None:
        self.in_route("""
            const page = PAGE.replace('{name}', x);
            res.send(`<b>${page}</b>`);  // ! html
            await db.query("SELECT * FROM t WHERE a = '$a'".replace('$a', x));  // ! sql
            res.send('<b>$a</b>'.replace('$a', escapeHtml(x)));
            res.send('<b>$a</b>'.replace(/a/g, (sign) => SIGNS[sign]));
            """)

    def test_schemas(self) -> None:
        self.in_route(
            """
            const body = Schema.parse(req.body);
            await fetch(body.url);  // ! address
            eval(body.kind);
            eval(body.id);
            eval(body.other);
            const other = Other.parse(req.body);
            eval(other.kind);
            """,
            before="""
            const Schema = z.object({
              url: z.string(), kind: z.enum(['a', 'b']), id: z.string().uuid(),
            });
            """,
        )
        self.follows("""
            const Input = z.object({ url: z.string().url(), id: z.string().uuid() });
            export const items = router({
              find: procedure.input(Input).query(async ({ input }) => {
                await fetch(input.url);  // ! address
                eval(input.id);
              }),
            });
            """)

    def test_a_check_before_the_route(self) -> None:
        self.follows("""
            app.post('/', validate(schema), (req, res) => { eval(req.body.x); });
            app.post('/', body('x').isIn(NAMES), (req, res) => {
              eval(req.body.x);
              eval(req.body.y);  // ! code
            });
            app.post('/', (req, res) => { eval(req.body.x); });  // ! code
            """)

    def test_a_check_counts_for_every_reading(self) -> None:
        self.follows("""
            app.get('/', (req, res) => {
              if (!NAMES.includes(req.query.x)) return;
              eval(req.query.x);
            });
            app.get('/other', (req, res) => { eval(req.query.x); });  // ! code
            """)

    def test_the_keys_of_an_object_are_not_mixed_up(self) -> None:
        self.in_route("""
            const item = { name: x, count: 1 };
            eval(item.name);  // ! code
            eval(item.count);
            const { count, name } = item;
            eval(count);
            eval(name);  // ! code
            const more = { ...req.body, kind: 'a' };
            eval(more.kind);
            eval(more.name);  // ! code
            const [first, second] = await Promise.all([find(), req.json()]);
            eval(first);
            eval(second.x);  // ! code
            """)

    def test_lists(self) -> None:
        self.in_route("""
            for (const name of x) { eval(name); }  // ! code
            x.forEach((name) => { eval(name); });  // ! code
            const names = x.filter((name) => NAMES.includes(name));
            eval(names[0]);
            """)


class FunctionTests(FollowTestCase):
    """Into the functions of the project, and back."""

    follow = follow_script

    def test_of_the_same_file(self) -> None:
        self.follows("""
            const run = (code) => eval(code);
            function twice(code) { return code + code; }
            const one = () => 'a';
            app.get('/', (req, res) => {
              run(req.query.x);  // ! code
              run('a');
              eval(twice(req.query.y));  // ! code
              eval(one(req.query.z));
            });
            """)

    def test_that_check_what_they_get(self) -> None:
        self.follows("""
            function run(code) {
              if (!NAMES.includes(code)) throw new Error('no');
              return eval(code);
            }
            const first = (name) => (NAMES.includes(name) ? name : 'a');
            app.get('/', (req, res) => {
              run(req.query.x);
              eval(first(req.query.y));
            });
            """)

    def test_of_a_class(self) -> None:
        self.follows("""
            class Users {
              constructor(private db: Pool) {}
              find(name: string) {
                return this.run(`SELECT * FROM users WHERE name = '${name}'`);  // ! value
              }
              run(text: string) { return this.db.query(text); }
              static all(order: string) { return pool.query('SELECT * FROM users ' + order); }
            }
            const users = new Users(pool);
            app.get('/', (req, res) => {
              users.find(req.query.x);  // ! sql
              Users.all(req.query.order);  // ! sql
            });
            """)

    def test_of_the_old_kind_of_class(self) -> None:
        self.follows("""
            function Users(db) {
              this.find = (name) => db.query('SELECT * FROM users WHERE ' + name);
            }
            Users.prototype.run = function (code) { eval(code); };
            const users = new Users(pool);
            app.get('/', (req, res) => {
              users.find(req.query.x);  // ! sql
              users.run(req.query.x);  // ! code
            });
            """)

    def test_by_the_key_of_an_argument(self) -> None:
        self.follows("""
            const open = ({ file, count }) => fs.readFile(`files/${file}`, count);
            const show = (item) => eval(item.code);
            app.get('/', (req, res) => {
              open({ file: req.query.x, count: 1 });  // ! path
              open({ file: 'a', count: req.query.x });
              show({ code: req.query.x });  // ! code
              show({ code: '1', name: req.query.x });
            });
            """)

    def test_that_call_themselves(self) -> None:
        self.follows("""
            const run = (code, n) => (n ? run(code, n - 1) : eval(code));
            app.get('/', (req, res) => run(req.query.x, 3));  // ! code
            """)

    def test_of_another_file(self) -> None:
        self.follows(
            """
            import { UserService } from '../services/user.service';
            import * as helpers from '@/lib/helpers';
            import { runIt } from '../lib';
            import pool, { findUser } from '../db.js';
            const users = new UserService(pool);
            router.get('/', async (req, res) => {
              await users.search(req.query.q);  // ! sql
              helpers.run(req.query.code);  // ! code
              runIt(req.query.code);  // ! code
              findUser(req.query.name);  // ! sql
              findUser('a');
            });
            """,
            "src/routes/users.ts",
            {
                "src/lib/helpers.ts": "export function run(code: string) { return eval(code); }\n",
                "src/lib/index.ts": "export { run as runIt } from './helpers';\n",
                "src/db.ts": """
                export const findUser = (name: string) =>
                  pool.query(`SELECT * FROM users WHERE name = '${name}'`);
                export default pool;
                """,
                "src/services/user.service.ts": """
                export class UserService {
                  constructor(private db: Pool) {}
                  async search(text: string) {
                    return this.db.query(`SELECT * FROM users WHERE name LIKE '%${text}%'`);
                  }
                }
                """,
            },
        )

    def test_of_a_file_that_require_reads(self) -> None:
        self.follows(
            """
            const users = require('../users');
            const { run } = require('../run');
            app.get('/', (req, res) => {
              users.find(req.query.x);  // ! sql
              run(req.query.x);  // ! code
            });
            """,
            "routes/index.js",
            {
                "users.js": """
                exports.find = (name) => db.query("SELECT * FROM users WHERE a = '" + name + "'");
                """,
                "run/index.js": "module.exports = { run(code) { eval(code); } };\n",
            },
        )

    def test_that_a_class_gets(self) -> None:
        self.follows(
            """
            import { UserService } from './user.service';
            @Controller('users')
            export class UserController {
              constructor(private readonly users: UserService) {}
              @Get()
              find(@Query('q') q: string) { return this.users.search(q); }  // ! sql
            }
            """,
            "src/users/user.controller.ts",
            {
                "src/users/user.service.ts": """
                export class UserService {
                  search(text: string) { return this.db.query('SELECT * FROM users ' + text); }
                }
                """,
            },
        )

    def test_the_place_in_another_file_is_told(self) -> None:
        text = "import { run } from './run';\napp.get('/', (req) => run(req.query.x));\n"
        files = {"run.ts": "export const run = (code: string) => eval(code);\n"}
        project = Project({"a.ts", "run.ts"}, files.get)
        found = follow_script.holes(text, "a.ts", project)
        self.assertEqual({Hole(2, "code", "x", "run in run.ts")}, found)

    def test_models_of_mongo_in_another_file(self) -> None:
        self.follows(
            """
            import { User } from './models/user';
            app.get('/', (req, res) => User.findOne({ name: req.query.x }));  // ! operator
            """,
            "index.ts",
            {"models/user.ts": "import mongoose from 'mongoose';\n"},
        )


class PartsOfAFileTests(FollowTestCase):
    follow = follow_script

    def test_only_the_code_of_a_component(self) -> None:
        self.follows(
            """
            <template><p :title="eval(route.query.x)">{{ x }}</p></template>
            <script setup lang="ts">
            const route = useRoute();
            eval(route.query.x);  // ! code
            </script>
            """,
            "Page.vue",
        )

    def test_the_front_of_an_astro_page(self) -> None:
        front = "---\nconst x = Astro.url.searchParams.get('x');\neval(x);  // ! code\n---\n"
        self.follows(front + "<p>{x}</p>\n", "src/pages/index.astro")

    def test_code_that_is_only_half_written(self) -> None:
        for text in (
            "app.get('/', (req, res) => { eval(req.query.x",
            "app.get('/', (req, res) => { const { a, = req.query; if (",
            "}}} ) ] const a = `${req.query.x",
            "class A { @Get( one(@Param() { req.query",
            "const `a ${b}` = 1; let 'a', 2; var (a) = b;",
            "\0 eval(req.query.x)",
            "",
        ):
            with self.subTest(text):
                follow_script.holes(text)

    def test_code_that_is_deep(self) -> None:
        # Such a file has nothing that a person wrote; it must not stop the check.
        deep = "eval(req.query.x + " + "(" * 5000 + "1" + ")" * 5000 + ");"
        follow_script.holes(deep)
        follow_script.holes("a(req.query.x)" + ".b(1)" * 5000 + ";")
        follow_script.holes("const f = " + "(a) => " * 3000 + "req.query.x;")
