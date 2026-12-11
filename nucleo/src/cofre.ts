/**
 * Cofre criptografado no aparelho.
 *
 * Igual ao cofre do Python: o SQLite (sql.js, em WebAssembly) roda só na memória e
 * no armazenamento fica apenas um arquivo cifrado com AES-256-GCM. A chave vem da
 * senha do usuário via PBKDF2-SHA256 (600 mil iterações), pela Web Crypto, que existe
 * no celular (WebView), no navegador e no Node.
 *
 * Formato: "MDD2" + sal (16) + nonce (12) + dados cifrados (com a etiqueta GCM).
 */
import initSqlJs, { type Database, type SqlValue } from 'sql.js';

const MAGICO = new TextEncoder().encode('MDD2');
const ITERACOES = 600_000;

export const ESQUEMA = `
CREATE TABLE IF NOT EXISTS instituicoes (
  id INTEGER PRIMARY KEY, impressao TEXT UNIQUE NOT NULL, nome TEXT NOT NULL,
  codigo_banco TEXT, reconhecida_por TEXT, confirmada INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS contas (
  id INTEGER PRIMARY KEY, instituicao_id INTEGER NOT NULL REFERENCES instituicoes(id),
  tipo TEXT NOT NULL CHECK (tipo IN ('conta','cartao')), numero_hash TEXT UNIQUE NOT NULL,
  final TEXT NOT NULL, apelido TEXT, moeda TEXT NOT NULL DEFAULT 'BRL',
  saldo_centavos INTEGER, saldo_data TEXT);
CREATE TABLE IF NOT EXISTS importacoes (
  id INTEGER PRIMARY KEY, arquivo_hash TEXT UNIQUE NOT NULL, nome_arquivo TEXT NOT NULL,
  quando TEXT NOT NULL, novos INTEGER NOT NULL, repetidos INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS lancamentos (
  id INTEGER PRIMARY KEY, conta_id INTEGER NOT NULL REFERENCES contas(id), chave TEXT UNIQUE NOT NULL,
  fitid TEXT, data TEXT NOT NULL, valor_centavos INTEGER NOT NULL, tipo TEXT, descricao TEXT NOT NULL,
  memo TEXT, categoria TEXT, categoria_origem TEXT, importacao_id INTEGER REFERENCES importacoes(id));
CREATE INDEX IF NOT EXISTS lanc_data ON lancamentos(data);
CREATE TABLE IF NOT EXISTS orcamentos (
  mes TEXT PRIMARY KEY, total_centavos INTEGER NOT NULL CHECK (total_centavos > 0),
  categorias TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS regras (assinatura TEXT PRIMARY KEY, categoria TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ofertas_ocultas (id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS dividas (
  id INTEGER PRIMARY KEY, nome TEXT NOT NULL, saldo_centavos INTEGER NOT NULL DEFAULT 0, juros_mes REAL,
  parcela_centavos INTEGER, pagas INTEGER, total INTEGER, conta_id INTEGER UNIQUE REFERENCES contas(id),
  atualizado TEXT NOT NULL, canal TEXT, classificacao TEXT, vencimento TEXT, codigo_barras TEXT);
CREATE TABLE IF NOT EXISTS cobrancas (
  id INTEGER PRIMARY KEY, sentido TEXT NOT NULL CHECK (sentido IN ('receber', 'pagar')), descricao TEXT NOT NULL,
  pessoa TEXT, valor_centavos INTEGER NOT NULL, codigo TEXT UNIQUE NOT NULL, chave TEXT, link TEXT,
  status TEXT NOT NULL DEFAULT 'aberta' CHECK (status IN ('aberta', 'paga', 'cancelada')),
  criada TEXT NOT NULL, paga_em TEXT, forma TEXT);
CREATE TABLE IF NOT EXISTS segredos (nome TEXT PRIMARY KEY, valor BLOB NOT NULL);
`;

/** Onde o arquivo cifrado mora: disco (Node), Filesystem do Capacitor (celular) etc. */
export interface Armazenamento {
  ler(): Promise<Uint8Array | null>;
  gravar(dados: Uint8Array): Promise<void>;
}

export class SenhaIncorreta extends Error {}

const sub = globalThis.crypto.subtle;
const aleatorio = (n: number) => globalThis.crypto.getRandomValues(new Uint8Array(n));

async function derivar(senha: string, sal: Uint8Array): Promise<CryptoKey> {
  const base = await sub.importKey('raw', new TextEncoder().encode(senha), 'PBKDF2', false, ['deriveKey']);
  return sub.deriveKey({ name: 'PBKDF2', salt: sal, iterations: ITERACOES, hash: 'SHA-256' },
    base, { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
}

export const hex = (b: ArrayBuffer | Uint8Array) =>
  [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, '0')).join('');

export async function sha256(dados: Uint8Array | string): Promise<string> {
  const b = typeof dados === 'string' ? new TextEncoder().encode(dados) : dados;
  return hex(await sub.digest('SHA-256', b));
}

let SQL: Awaited<ReturnType<typeof initSqlJs>> | null = null;

export class Cofre {
  db!: Database;
  private chave!: CryptoKey;
  private sal!: Uint8Array;
  private armazenamento: Armazenamento;
  private constructor(a: Armazenamento) { this.armazenamento = a; }

  /** Abre (ou cria) o cofre. `localizarWasm` diz onde está o sql-wasm.wasm no app. */
  static async abrir(armazenamento: Armazenamento, senha: string,
                     localizarWasm?: (arquivo: string) => string): Promise<Cofre> {
    if (senha.length < 8) throw new Error('a senha precisa ter pelo menos 8 caracteres');
    SQL ??= await initSqlJs(localizarWasm ? { locateFile: localizarWasm } : undefined);
    const c = new Cofre(armazenamento);
    const dados = await armazenamento.ler();
    if (dados) {
      if (dados.length < 33 || !MAGICO.every((b, i) => dados[i] === b)) throw new SenhaIncorreta('arquivo não é um cofre da Minha Bufunfa');
      c.sal = dados.slice(4, 20);
      c.chave = await derivar(senha, c.sal);
      let claro: ArrayBuffer;
      try {
        claro = await sub.decrypt({ name: 'AES-GCM', iv: dados.slice(20, 32), additionalData: MAGICO }, c.chave, dados.slice(32));
      } catch {
        throw new SenhaIncorreta('senha incorreta ou arquivo alterado');
      }
      c.db = new SQL.Database(new Uint8Array(claro));
    } else {
      c.sal = aleatorio(16);
      c.chave = await derivar(senha, c.sal);
      c.db = new SQL.Database();
    }
    c.db.exec(ESQUEMA);
    // cofres de versões anteriores: acrescenta colunas novas
    for (const [tabela, coluna] of [['cobrancas', 'pessoa'], ['dividas', 'canal'], ['dividas', 'classificacao'], ['dividas', 'vencimento'], ['dividas', 'codigo_barras']]) {
      if (!c.consultar<{ name: string }>(`PRAGMA table_info(${tabela})`).some(r => r.name === coluna)) c.db.exec(`ALTER TABLE ${tabela} ADD COLUMN ${coluna} TEXT`);
    }
    c.db.exec('PRAGMA foreign_keys = ON');
    return c;
  }

  consultar<T = Record<string, SqlValue>>(sql: string, params: SqlValue[] = []): T[] {
    const st = this.db.prepare(sql);
    try {
      st.bind(params);
      const linhas: T[] = [];
      while (st.step()) linhas.push(st.getAsObject() as T);
      return linhas;
    } finally {
      st.free();
    }
  }

  executar(sql: string, params: SqlValue[] = []): { mudancas: number; id: number } {
    this.db.run(sql, params);
    const id = Number(this.db.exec('SELECT last_insert_rowid()')[0].values[0][0]);
    return { mudancas: this.db.getRowsModified(), id };
  }

  segredo(nome: string): Uint8Array {
    const l = this.consultar<{ valor: Uint8Array }>('SELECT valor FROM segredos WHERE nome=?', [nome]);
    if (l.length) return l[0].valor;
    const v = aleatorio(32);
    this.executar('INSERT INTO segredos VALUES (?, ?)', [nome, v]);
    return v;
  }

  /** HMAC do número da conta: o número inteiro nunca é guardado. */
  async hashNumero(texto: string): Promise<string> {
    const k = await sub.importKey('raw', this.segredo('contas'), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
    return hex(await sub.sign('HMAC', k, new TextEncoder().encode(texto)));
  }

  async salvar(): Promise<void> {
    const claro = this.db.export();
    // export() fecha transações e desliga as foreign keys no sql.js; religa.
    this.db.exec('PRAGMA foreign_keys = ON');
    const nonce = aleatorio(12);
    const cifrado = new Uint8Array(await sub.encrypt({ name: 'AES-GCM', iv: nonce, additionalData: MAGICO }, this.chave, claro));
    const saida = new Uint8Array(4 + 16 + 12 + cifrado.length);
    saida.set(MAGICO, 0); saida.set(this.sal, 4); saida.set(nonce, 20); saida.set(cifrado, 32);
    await this.armazenamento.gravar(saida);
  }
}
