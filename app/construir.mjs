// Gera www/ para o Capacitor: a mesma tela do computador (web/index.html) + o núcleo em TypeScript.
import { build } from 'esbuild';
import { readFileSync, writeFileSync, mkdirSync, copyFileSync, cpSync } from 'node:fs';

const raiz = new URL('../', import.meta.url);
const www = new URL('./www/', import.meta.url);
mkdirSync(www, { recursive: true });

let html = readFileSync(new URL('web/index.html', raiz), 'utf8');
// O script principal só roda depois que o cofre é aberto (ver app/src/main.ts).
const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)];
const principal = scripts.at(-1);
if (!principal) throw new Error('script principal não encontrado em web/index.html');
html = html.replace(principal[0], `<script type="text/mdd" id="principal">${principal[1]}</script>`);
html = html.replace('<meta name="viewport" content="width=device-width, initial-scale=1">',
  '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">\n' +
  `<meta http-equiv="Content-Security-Policy" content="default-src 'self' capacitor: https://localhost; script-src 'self' 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self' capacitor: https://localhost; frame-src 'none'">`);
html = html.replace('</head>', `<style>
body{padding-top:env(safe-area-inset-top);padding-bottom:env(safe-area-inset-bottom)}
.trava{min-height:100vh;display:grid;align-content:center;gap:10px;padding:24px;max-width:420px;margin:0 auto}
.trava h1{font:400 44px/1 'Instrument Serif',Georgia,serif;margin:0 0 6px;color:var(--gd)}
.trava p{color:var(--mute);margin:0 0 8px}
.trava form{display:grid;gap:8px}
.trava label{font-size:14px;color:var(--mute)}
.trava input{font:16px Manrope,system-ui,sans-serif;min-height:46px;padding:0 12px;border:1px solid var(--line);border-radius:10px;background:var(--bg);color:var(--ink)}
.trava button{min-height:44px;font-size:16px}
.trava .erro{color:var(--red);min-height:1.4em;margin:0}
#app-importar{position:fixed;right:16px;bottom:calc(16px + env(safe-area-inset-bottom));z-index:50;min-height:44px;padding:0 16px;font-size:15px;box-shadow:0 6px 20px rgba(0,0,0,.15)}
.app-aviso{position:fixed;left:16px;right:16px;bottom:calc(72px + env(safe-area-inset-bottom));z-index:60;background:var(--ink);color:var(--bg);padding:12px 14px;border-radius:12px;font-size:14px}
</style>
<script src="app.js"></script>
</head>`);
writeFileSync(new URL('index.html', www), html);

await build({
  entryPoints: [new URL('src/main.ts', import.meta.url).pathname],
  bundle: true, format: 'iife', platform: 'browser', target: ['es2022', 'safari15', 'chrome100'],
  outfile: new URL('app.js', www).pathname, minify: true, sourcemap: false,
  external: ['fs', 'path', 'crypto'],   // ramos de Node dentro do sql.js, nunca usados no app
  nodePaths: [new URL('node_modules', import.meta.url).pathname],  // nucleo/ usa as dependências instaladas aqui
  logLevel: 'info',
});
copyFileSync(new URL('node_modules/sql.js/dist/sql-wasm.wasm', import.meta.url), new URL('sql-wasm.wasm', www));
copyFileSync(new URL('web/favicon.png', raiz), new URL('favicon.png', www));
cpSync(new URL('web/fontes/', raiz), new URL('fontes/', www), { recursive: true });
console.log('www/ pronto');
