/**
 * Minha Bufunfa no celular.
 *
 * - Pede a senha do cofre (ou cria uma na primeira vez) e abre o cofre cifrado do aparelho.
 * - Responde à tela pelos mesmos caminhos da API do computador (window.MDD_APP).
 * - Importa OFX pelo seletor de arquivos ou pelo "Abrir com / Compartilhar" do sistema.
 * - Trava sozinho depois de um minuto em segundo plano (a senha some da memória).
 */
import { App } from '@capacitor/app';
import { Directory, Filesystem } from '@capacitor/filesystem';
import { FilePicker } from '@capawesome/capacitor-file-picker';
import { Cofre, SenhaIncorreta, type Armazenamento } from '../../nucleo/src/cofre.ts';
import { API } from '../../nucleo/src/api.ts';

const ARQUIVO = 'cofre.mdd';
const TRAVAR_APOS_MS = 60_000;

const b64 = {
  de: (s: string) => Uint8Array.from(atob(s), c => c.charCodeAt(0)),
  para: (u: Uint8Array) => { let s = ''; for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode(...u.subarray(i, i + 0x8000)); return btoa(s); },
};

/** O arquivo cifrado fica na pasta privada do app (Directory.Data). */
const armazenamento: Armazenamento = {
  async ler() {
    try {
      const r = await Filesystem.readFile({ path: ARQUIVO, directory: Directory.Data });
      return b64.de(typeof r.data === 'string' ? r.data : await blobParaB64(r.data));
    } catch { return null; }
  },
  async gravar(dados) {
    // Grava num temporário e troca, para nunca deixar o cofre pela metade.
    await Filesystem.writeFile({ path: ARQUIVO + '.tmp', directory: Directory.Data, data: b64.para(dados) });
    await Filesystem.rename({ from: ARQUIVO + '.tmp', to: ARQUIVO, directory: Directory.Data, toDirectory: Directory.Data });
  },
};

async function blobParaB64(b: Blob): Promise<string> {
  return b64.para(new Uint8Array(await b.arrayBuffer()));
}

let api: API | null = null;
const pendentes: { nome: string; dados: Uint8Array }[] = [];
const $ = (id: string) => document.getElementById(id)!;

// ---------- tela principal ----------

let corpoOriginal = '';
let codigoPrincipal = '';

function rodarTela() {
  document.body.innerHTML = corpoOriginal;
  montarBarraDoApp();
  new Function(codigoPrincipal)();
}

(window as any).MDD_APP = {
  redesenhar: () => rodarTela(),
  get: (url: string) => api!.obter(url),
  post: (url: string, corpo: unknown) => {
    api!.enviar(url, corpo).catch(e => aviso(`Não foi possível salvar: ${(e as Error).message}`));
    return {};
  },
};

// ---------- trava (senha) ----------

async function mostrarTrava(existe: boolean, erro = '') {
  document.body.innerHTML = `
    <main class="trava">
      <h1>Minha Bufunfa</h1>
      <p>${existe ? 'Digite a senha do seu cofre.' : 'Crie uma senha para o cofre. Ela protege seus dados neste aparelho e não pode ser recuperada.'}</p>
      <form id="f-trava">
        <label for="senha">Senha</label>
        <input id="senha" type="password" autocomplete="${existe ? 'current-password' : 'new-password'}" minlength="8" required>
        ${existe ? '' : '<label for="senha2">Repita a senha</label><input id="senha2" type="password" autocomplete="new-password" minlength="8" required>'}
        <p class="erro" id="t-erro">${erro}</p>
        <button class="pri" type="submit">${existe ? 'Abrir' : 'Criar cofre'}</button>
      </form>
    </main>`;
  $('f-trava').addEventListener('submit', async e => {
    e.preventDefault();
    const senha = ($('senha') as HTMLInputElement).value;
    if (!existe && senha !== ($('senha2') as HTMLInputElement).value) { $('t-erro').textContent = 'As senhas não conferem.'; return; }
    $('t-erro').textContent = 'Abrindo…';
    try {
      const cofre = await Cofre.abrir(armazenamento, senha, arq => arq);   // sql-wasm.wasm fica junto do app
      if (!existe) await cofre.salvar();
      api = new API(cofre);
      const msgs: string[] = [];
      for (const p of pendentes.splice(0)) msgs.push(await importar(p.nome, p.dados, false));
      rodarTela();
      aviso(msgs.filter(Boolean).join('\n'));
    } catch (err) {
      $('t-erro').textContent = err instanceof SenhaIncorreta ? 'Senha incorreta.' : (err as Error).message;
    }
  });
  ($('senha') as HTMLInputElement).focus();
}

// ---------- importação ----------

function montarBarraDoApp() {
  const b = document.createElement('button');
  b.id = 'app-importar';
  b.className = 'pri';
  b.textContent = 'Importar OFX';
  b.addEventListener('click', escolherArquivos);
  document.body.appendChild(b);
}

async function escolherArquivos() {
  const r = await FilePicker.pickFiles({ readData: true, limit: 0 });
  const msgs: string[] = [];
  for (const f of r.files) {
    if (!/\.(ofx|qfx)$/i.test(f.name)) { msgs.push(`${f.name} não é um arquivo OFX.`); continue; }
    if (f.data) msgs.push(await importar(f.name, b64.de(f.data), false));
  }
  rodarTela();
  aviso(msgs.join('\n'));
}

async function importar(nome: string, dados: Uint8Array, redesenhar = true): Promise<string> {
  if (!api) { pendentes.push({ nome, dados }); return ''; }
  let msg: string;
  try {
    const r = await api.importar(dados, nome);
    msg = r.situacao === 'importado' ? `${nome}: ${r.novos} lançamentos novos (${r.instituicoes.join(', ')}).`
      : r.situacao === 'ja_importado' ? `${nome} já tinha sido importado.` : `${nome}: ${r.erro}`;
  } catch (e) {
    msg = `${nome}: ${(e as Error).message}`;
  }
  if (redesenhar) { rodarTela(); aviso(msg); }
  return msg;
}

function aviso(texto: string) {
  if (!texto) return;
  const d = document.createElement('div');
  d.className = 'app-aviso';
  d.setAttribute('role', 'status');
  d.style.whiteSpace = 'pre-line';
  d.textContent = texto;
  document.body.appendChild(d);
  setTimeout(() => d.remove(), 6000);
}

// Arquivo aberto pelo "Abrir com" (iOS e Android) ou compartilhado para o app.
App.addListener('appUrlOpen', async ({ url }) => {
  try {
    const r = await Filesystem.readFile({ path: url });
    const dados = typeof r.data === 'string' ? b64.de(r.data) : new Uint8Array(await r.data.arrayBuffer());
    await importar(decodeURIComponent(url.split('/').pop() || 'extrato.ofx'), dados);
  } catch (e) {
    aviso(`Não foi possível abrir o arquivo: ${(e as Error).message}`);
  }
});

// Trava depois de um tempo em segundo plano.
let saiuEm = 0;
App.addListener('pause', () => { saiuEm = Date.now(); });
App.addListener('resume', () => { if (api && Date.now() - saiuEm > TRAVAR_APOS_MS) location.reload(); });

// ---------- início ----------

window.addEventListener('DOMContentLoaded', async () => {
  const principal = document.getElementById('principal')!;
  codigoPrincipal = principal.textContent || '';
  principal.remove();
  corpoOriginal = document.body.innerHTML;
  mostrarTrava((await armazenamento.ler()) !== null);
});
