/**
 * Leitor de OFX (1.x SGML e 2.x XML) em TypeScript, para rodar no celular e no computador.
 * Mesmo comportamento de meu_din_din/ofx.py: tolerante a tags sem fechamento,
 * CHARSET 1252, valores com vírgula e datas com fuso entre colchetes.
 */

export class OFXInvalido extends Error {}

export interface Transacao {
  data: string;            // AAAA-MM-DD
  valorCentavos: number;
  tipo: string;
  fitid: string;
  descricao: string;
  memo: string;
}

export interface Extrato {
  tipoConta: 'conta' | 'cartao';
  numeroConta: string;
  agencia: string;
  codigoBanco: string;
  moeda: string;
  transacoes: Transacao[];
  saldoCentavos: number | null;
  saldoData: string | null;
}

export interface ArquivoOFX {
  org: string;
  fid: string;
  extratos: Extrato[];
}

// ---------- decodificação ----------

function decodificar(bruto: Uint8Array): string {
  const cabeca = new TextDecoder('latin1').decode(bruto.slice(0, 600)).toUpperCase();
  const candidatos: string[] = [];
  const enc = /ENCODING="?([A-Z0-9-]+)/.exec(cabeca);
  if (enc && enc[1].includes('UTF')) candidatos.push('utf-8');
  if (/CHARSET:\s*1252/.test(cabeca) || cabeca.includes('WINDOWS-1252')) candidatos.push('windows-1252');
  if (/CHARSET:\s*(ISO-?8859-?1|8859-1)/.test(cabeca)) candidatos.push('latin1');
  candidatos.push('utf-8', 'windows-1252');
  for (const c of candidatos) {
    try {
      return new TextDecoder(c, { fatal: true }).decode(bruto);
    } catch { /* tenta o próximo */ }
  }
  return new TextDecoder('latin1').decode(bruto);
}

// ---------- árvore tolerante ----------

class No {
  filhos: No[] = [];
  valores: Record<string, string> = {};
  tag: string;
  constructor(tag: string) { this.tag = tag; }

  achar(tag: string): No | null {
    for (const f of this.filhos) {
      if (f.tag === tag) return f;
      const r = f.achar(tag);
      if (r) return r;
    }
    return null;
  }

  todos(tag: string): No[] {
    const achados: No[] = [];
    for (const f of this.filhos) {
      if (f.tag === tag) achados.push(f);
      achados.push(...f.todos(tag));
    }
    return achados;
  }
}

// Tags que são sempre valores simples, mesmo vazias e sem fechamento.
const FOLHAS = new Set([
  'TRNTYPE', 'DTPOSTED', 'DTUSER', 'TRNAMT', 'FITID', 'CHECKNUM', 'REFNUM', 'NAME',
  'MEMO', 'PAYEEID', 'SIC', 'ACCTID', 'BANKID', 'BRANCHID', 'ACCTTYPE', 'CURDEF',
  'BALAMT', 'DTASOF', 'ORG', 'FID', 'DTSTART', 'DTEND', 'CODE', 'SEVERITY',
  'MESSAGE', 'DTSERVER', 'LANGUAGE', 'TRNUID',
]);

const desescapar = (v: string) => v.replace(/&lt;/g, '<').replace(/&gt;/g, '>')
  .replace(/&quot;/g, '"').replace(/&apos;/g, "'").replace(/&amp;/g, '&');

function arvore(texto: string): No {
  const inicio = texto.toUpperCase().indexOf('<OFX>');
  if (inicio < 0) throw new OFXInvalido('tag <OFX> não encontrada');
  const raiz = new No('#raiz');
  const pilha: No[] = [raiz];
  const token = /<(\/?)([A-Za-z0-9._]+)[^>]*>([^<]*)/g;
  for (const m of texto.slice(inicio).matchAll(token)) {
    const fechando = m[1], tag = m[2].toUpperCase(), valor = m[3].trim();
    if (fechando) {
      for (let i = pilha.length - 1; i > 0; i--) {
        if (pilha[i].tag === tag) { pilha.length = i; break; }
      }
      continue;
    }
    if (valor || FOLHAS.has(tag)) {
      pilha[pilha.length - 1].valores[tag] = desescapar(valor);
    } else {
      const novo = new No(tag);
      pilha[pilha.length - 1].filhos.push(novo);
      pilha.push(novo);
    }
  }
  return raiz;
}

// ---------- conversões ----------

/** '-1.234,56', '1234.56', '-45,9' e '+10' viram centavos (inteiro, sem erro de ponto flutuante). */
export function converterValor(texto: string): number {
  let t = texto.trim().replace(/\s/g, '').replace('R$', '');
  if (t.includes(',') && t.includes('.')) {
    t = t.lastIndexOf(',') > t.lastIndexOf('.') ? t.replace(/\./g, '').replace(',', '.') : t.replace(/,/g, '');
  } else if (t.includes(',')) {
    t = t.replace(',', '.');
  }
  const m = /^([+-]?)(\d*)(?:\.(\d*))?$/.exec(t);
  if (!m || (!m[2] && !m[3])) throw new OFXInvalido(`valor inválido: ${texto}`);
  const sinal = m[1] === '-' ? -1 : 1;
  const inteiro = parseInt(m[2] || '0', 10);
  const dec = (m[3] || '').padEnd(3, '0');
  let centavos = inteiro * 100 + parseInt(dec.slice(0, 2), 10);
  if (parseInt(dec[2], 10) >= 5) centavos += 1;   // arredonda meio para cima, como o Decimal do Python
  return sinal * centavos;
}

export function converterData(texto: string): string {
  const m = /^\s*(\d{4})(\d{2})(\d{2})/.exec(texto);
  if (!m) throw new OFXInvalido(`data inválida: ${texto}`);
  const [a, mes, d] = [+m[1], +m[2], +m[3]];
  const dt = new Date(Date.UTC(a, mes - 1, d));
  if (dt.getUTCMonth() !== mes - 1 || dt.getUTCDate() !== d) throw new OFXInvalido(`data inválida: ${texto}`);
  return `${m[1]}-${m[2]}-${m[3]}`;
}

// ---------- leitura ----------

export function ler(bruto: Uint8Array): ArquivoOFX {
  const raiz = arvore(decodificar(bruto));
  const fi = raiz.achar('FI');
  const org = fi?.valores.ORG ?? '';
  const fid = fi?.valores.FID ?? '';
  const extratos: Extrato[] = [];
  for (const [tag, tipo] of [['STMTRS', 'conta'], ['CCSTMTRS', 'cartao']] as const) {
    for (const rs of raiz.todos(tag)) {
      const de = rs.achar('BANKACCTFROM') ?? rs.achar('CCACCTFROM');
      const ex: Extrato = {
        tipoConta: tipo,
        numeroConta: de?.valores.ACCTID ?? '',
        agencia: de?.valores.BRANCHID ?? '',
        codigoBanco: de?.valores.BANKID ?? '',
        moeda: rs.valores.CURDEF ?? 'BRL',
        transacoes: [],
        saldoCentavos: null,
        saldoData: null,
      };
      for (const t of rs.todos('STMTTRN')) {
        const v = t.valores;
        if (!('TRNAMT' in v) || !('DTPOSTED' in v)) continue;
        ex.transacoes.push({
          data: converterData(v.DTPOSTED),
          valorCentavos: converterValor(v.TRNAMT),
          tipo: v.TRNTYPE ?? 'OTHER',
          fitid: v.FITID ?? '',
          descricao: (v.NAME || v.MEMO || '').trim(),
          memo: (v.MEMO ?? '').trim(),
        });
      }
      const bal = rs.achar('LEDGERBAL');
      if (bal && 'BALAMT' in bal.valores) {
        ex.saldoCentavos = converterValor(bal.valores.BALAMT);
        if ('DTASOF' in bal.valores) ex.saldoData = converterData(bal.valores.DTASOF);
      }
      extratos.push(ex);
    }
  }
  if (!extratos.length) throw new OFXInvalido('nenhum extrato de conta ou cartão no arquivo');
  return { org, fid, extratos };
}
