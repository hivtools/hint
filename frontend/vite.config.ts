import {defineConfig, Plugin, ViteDevServer} from "vite";
import vue from "@vitejs/plugin-vue";
import vueDevTools from "vite-plugin-vue-devtools";
import browserslistToEsbuild from "browserslist-to-esbuild";
import {readFileSync} from "node:fs";
import {fileURLToPath} from "node:url";
import http, {IncomingMessage, ServerResponse} from "node:http";
import https from "node:https";

// How the built files get to the browser
// --------------------------------------
// The build writes the files with hashed names to ./dist/assets, and three pages with the tags for them:
// - ./dist/index.html, the page of the app. The Python API sends it for /, /projects, /accessibility and /privacy. It
//   has nothing in it for one user: the app asks GET /me.
// - ./dist/login.html, the login page, for /login. Its script asks GET /login/options what to show.
// - ./dist/404.html, for a page that does not exist.
// It also copies ./public (the images and the favicon) to ./dist, as it is. The Python API serves ./dist at /public/.
// A file with a hash in its name never changes, so the browser keeps it for a year. The pages name the files of their
// build, so the browser always checks them again (Cache-Control: no-cache).

// The browsers that we support. Vue CLI used this list by default, so it is the same as before.
// Vite does not read browserslist. browserslist-to-esbuild changes the list to targets such as "chrome151",
// which Vite gives to Oxc (JavaScript) and Lightning CSS (CSS).
const packageJson = JSON.parse(readFileSync(fileURLToPath(new URL("./package.json", import.meta.url)), "utf-8"));
const buildTargets = browserslistToEsbuild(packageJson.browserslist);

// Where the browser finds the files: the build and the dev server both use it. The dev server answers everything under
// /public/ itself (the code, the images and the favicon from ./public, and Vite's own paths such as /public/@vite/client),
// and sends everything else to the back end.
const base = "/public/";

// The page that the Python API sends for each address: the pages of the app (vue-router's routes) and the login page.
// The dev server sends the same pages, from the source.
const pages: Record<string, string> = {
    "/": "index.html",
    "/projects": "index.html",
    "/accessibility": "index.html",
    "/privacy": "index.html",
    "/login": "login.html"
};
const sourceFile = (name: string) => fileURLToPath(new URL(`./${name}`, import.meta.url));

// The URL of the back end (the Python API of the dev stack) for the dev server. `./dev up` sets it in docker.
const backendUrl = new URL(process.env.HINT_BACKEND_URL || "http://localhost:8080");

// For codeSplitting.groups: matches the JS files of the npm packages with these names.
// It does not match CSS files. They stay in the CSS of the chunk that imports them, in the same order as before.
const packages = (...names: string[]) => {
    const escaped = names.map(name => name.replace(/[.]/g, "\\.").replace("/", "[\\\\/]"));
    const packageFile = new RegExp(`[\\\\/]node_modules[\\\\/](${escaped.join("|")})[\\\\/]`);
    return (id: string) => packageFile.test(id) && !/\.(css|scss)($|\?)/.test(id);
};

// Gets a page from the back end with the browser's headers (and so its cookies), as it is: the addresses that redirect
// (for example /oauth2 to Auth0) go back to the browser as they are. For a page that does not exist, the dev server
// sends ./404.html itself: the back end's copy is the built one, whose files the dev server does not have.
const sendBackendPage = (server: ViteDevServer, req: IncomingMessage, res: ServerResponse) => {
    const url = req.url || "/";
    const client = backendUrl.protocol === "https:" ? https : http;
    const backendReq = client.request(new URL(url, backendUrl), {
        method: "GET",
        headers: req.headers
    }, backendRes => {
        if (backendRes.statusCode === 404) {
            backendRes.resume();
            sendPage(server, req, res, "404.html", 404).catch(error => {
                server.config.logger.error(`Cannot send 404.html: ${error}`);
                res.statusCode = 404;
                res.end();
            });
            return;
        }
        res.writeHead(backendRes.statusCode || 502, backendRes.headers);
        backendRes.pipe(res);
    });
    backendReq.on("error", error => {
        server.config.logger.error(`Cannot reach the back end at ${backendUrl.origin}: ${error.message}`);
        res.statusCode = 502;
        res.setHeader("Content-Type", "text/plain");
        res.end(`Cannot reach the back end at ${backendUrl.origin}. Start it, or set HINT_BACKEND_URL.`);
    });
    backendReq.end();
};

// A page from the source (./index.html, ./login.html or ./404.html), with the dev entries, as the Python API sends the
// built copy
const sendPage = async (server: ViteDevServer, req: IncomingMessage, res: ServerResponse, name: string,
                        statusCode = 200) => {
    const html = readFileSync(sourceFile(name), "utf-8");
    const page = await server.transformIndexHtml(req.url || "/", html);
    res.statusCode = statusCode;
    res.setHeader("Content-Type", "text/html");
    res.setHeader("Cache-Control", "no-cache");
    res.end(page);
};

// Dev server only. Sends the pages itself (with hot reload), and gets the other addresses that a browser opens from the
// back end. Vite answers the other requests under /public/, and the proxy below sends the rest to the back end.
const devPages = (): Plugin => ({
    name: "hint:dev-pages",
    apply: "serve",
    configureServer(server) {
        server.middlewares.use((req, res, next) => {
            const path = (req.url || "/").split("?")[0];
            if (req.method !== "GET") {
                next();
            } else if (path.startsWith(base)) {
                next();
            } else if (path in pages) {
                sendPage(server, req, res, pages[path]).catch(next);
            } else if ((req.headers.accept || "").includes("text/html")) {
                sendBackendPage(server, req, res);
            } else {
                next();
            }
        });
    }
});

export default defineConfig({
    base,
    plugins: [
        vue(),
        // Adds the Vue DevTools to the dev server. It does nothing in the build.
        vueDevTools(),
        devPages()
    ],
    resolve: {
        alias: [
            // "@/..." is ./src, as in create-vue. tsconfig.app.json has the same path for TypeScript.
            {find: /^@\//, replacement: fileURLToPath(new URL("./src/", import.meta.url))},
            // Use the Vue build without the template compiler. Our components are .vue files, which the build
            // compiles to render functions. Two CommonJS libraries (@reside-ic/vue3-treeselect and
            // @reside-ic/vue-next-dynamic-form) call require("vue"), which gives the full build with the
            // compiler. Their components have render functions, so they do not need the compiler.
            // The unit tests (vitest.config.ts merges this file) keep the full build, because some tests mount
            // components that have a template string. Vitest sets VITEST.
            ...(process.env.VITEST ? [] : [{find: /^vue$/, replacement: "vue/dist/vue.runtime.esm-bundler.js"}])
        ]
    },
    build: {
        outDir: "dist",
        emptyOutDir: true,
        target: buildTargets,
        cssTarget: buildTargets,
        sourcemap: true,
        rolldownOptions: {
            // The pages. Each is written to ./dist with the tags of its files
            input: {
                index: sourceFile("index.html"),
                login: sourceFile("login.html"),
                notFound: sourceFile("404.html")
            },
            output: {
                codeSplitting: {
                    // Each group puts libraries in a chunk of their own, with a fixed name and no code of ours.
                    // The libraries change only when we upgrade them. Thus a deploy that changes only our code
                    // does not change the file names (hashes) of these chunks, and the browser keeps them in its cache.
                    // A chunk loads only when a chunk that the browser loads imports it. Thus the groups for the
                    // lazy libraries (see lazyComponent.ts) do not add to the start-up files.
                    // Use package names, not all of node_modules, so that a lazy library cannot get into a
                    // start-up chunk. A group also takes the dependencies of its packages.
                    groups: [
                        // Start-up libraries. "$initial" takes only the modules that the entry imports
                        // (not through import()), so that these groups can never take a lazy library.
                        {
                            name: "vue",
                            test: packages("vue", "@vue", "vue-router", "vuex"),
                            tags: ["$initial"],
                            priority: 20
                        },
                        {
                            name: "vendor",
                            test: packages("axios", "bootstrap-vue-next", "d3-scale-chromatic", "feather-icons",
                                "floating-vue", "i18next", "numeral", "qs", "vue-feather",
                                "@reside-ic/vue-nested-multiselect", "@reside-ic/vue3-treeselect"),
                            tags: ["$initial"],
                            priority: 10
                        },
                        // Lazy libraries. Without these groups, the build puts them in a chunk with our plot code.
                        {name: "plotly", test: packages("plotly.js-basic-dist")},
                        {name: "ag-grid", test: packages("ag-grid-community", "ag-grid-vue3")},
                        {name: "chartjs", test: packages("chart.js", "@kurkle/color", "vue-chartjs")},
                        // Not @vue-leaflet/vue-leaflet: it has an import(), so it uses Vite's preload helper, which
                        // the entry also uses. A group takes the dependencies of its packages, so the group would
                        // take the helper, and then the entry would load the Leaflet chunk at start-up.
                        {name: "leaflet", test: packages("leaflet")},
                        {name: "katex", test: packages("katex")},
                        {name: "dynamic-form", test: packages("@reside-ic/vue-next-dynamic-form")}
                    ]
                }
            }
        }
    },
    server: {
        // HINT_WATCH_POLLING=true (`./dev up --watch-polling`): look for changed files every half second, instead of
        // waiting to be told. For a dev server in docker that cannot see the changes made on the host (Docker Desktop on
        // Windows, with the code on C:)
        watch: process.env.HINT_WATCH_POLLING === "true" ? {usePolling: true, interval: 500} : undefined,
        proxy: {
            // Everything that is not under /public/
            [`^(?!${base})`]: {
                target: backendUrl.origin,
                // Keep the browser's Host header, so that the back end makes its redirects to the dev server.
                changeOrigin: false,
                xfwd: true
            }
        }
    }
});
