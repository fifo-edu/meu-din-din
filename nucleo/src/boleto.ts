// Leitura de boleto pelo padrão Febraban, sem internet (mesmas regras de meu_din_din/boleto.py).
import { COMPE } from './instituicoes.ts';

export class BoletoInvalido extends Error {}

const DIA = 86400000;
const BASE_1997 = Date.UTC(1997, 9, 7);
const BASE_2025 = Date.UTC(2025, 1, 22);
const SEGMENTOS: Record<string, string> = { '1': 'Prefeitura', '2': 'Saneamento', '3': 'Energia elétrica e gás', '4': 'Telecomunicações',
  '5': 'Órgão do governo', '6': 'Carnê ou assemelhado', '7': 'Multa de trânsito', '9': 'Uso do banco' };

const iso = (t: number) => new Date(t).toISOString().slice(0, 10);

export function mod10(n: string): number {
  let soma = 0, peso = 2;
  for (const d of [...n].reverse()) { const p = Number(d) * peso; soma += Math.floor(p / 10) + (p % 10); peso = peso === 2 ? 1 : 2; }
  return (10 - (soma % 10)) % 10;
}
function soma11(n: string) { let soma = 0, peso = 2; for (const d of [...n].reverse()) { soma += Number(d) * peso; peso = peso === 9 ? 2 : peso + 1; } return soma; }
export function mod11Bancario(n: string): number { const dv = 11 - (soma11(n) % 11); return [0, 10, 11].includes(dv) ? 1 : dv; }
export function mod11Arrecadacao(n: string): number { const r = soma11(n) % 11; return r === 0 || r === 1 ? 0 : 11 - r; }

function vencimento(fator: number, hoje: Date): string | null {
  if (fator === 0) return null;
  const h = Date.UTC(hoje.getFullYear(), hoje.getMonth(), hoje.getDate());
  const cand = [BASE_1997 + fator * DIA];
  if (fator >= 1000) cand.push(BASE_2025 + (fator - 1000) * DIA);
  return iso(cand.reduce((a, b) => (Math.abs(b - h) < Math.abs(a - h) ? b : a)));
}

function bancario(b: string, hoje: Date) {
  if (mod11Bancario(b.slice(0, 4) + b.slice(5)) !== Number(b[4])) throw new BoletoInvalido('os números não conferem: confira se copiou o boleto inteiro');
  const banco = b.slice(0, 3);
  return { tipo: 'bancario', codigo_barras: b, banco_codigo: banco, emissor: COMPE[banco] ?? `Banco ${banco}`,
    valor: Number(b.slice(9, 19)) / 100, vencimento: vencimento(Number(b.slice(5, 9)), hoje) };
}

function arrecadacao(b: string, hoje: Date) {
  const id = b[2];
  const calc = '67'.includes(id) ? mod10 : '89'.includes(id) ? mod11Arrecadacao : null;
  if (!calc || calc(b.slice(0, 3) + b.slice(4)) !== Number(b[3])) throw new BoletoInvalido('os números não conferem: confira se copiou a conta inteira');
  let venc: string | null = null;
  const m = /^(20\d{2})(\d{2})(\d{2})$/.exec(b.slice(19, 27));
  if (m) {
    const t = Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
    const ok = new Date(t).getUTCMonth() === Number(m[2]) - 1 && new Date(t).getUTCDate() === Number(m[3]);
    if (ok && Math.abs(t - Date.UTC(hoje.getFullYear(), hoje.getMonth(), hoje.getDate())) < 400 * DIA) venc = iso(t);
  }
  return { tipo: 'arrecadacao', codigo_barras: b, banco_codigo: null, emissor: SEGMENTOS[b[1]] ?? 'Conta de consumo',
    valor: '68'.includes(id) ? Number(b.slice(4, 15)) / 100 : null, vencimento: venc };
}

export function lerBoleto(texto: string, hoje = new Date()) {
  const n = String(texto ?? '').replace(/\D/g, '');
  if (n.length === 44) return n[0] === '8' ? arrecadacao(n, hoje) : bancario(n, hoje);
  if (n.length === 48 && n[0] === '8') {
    const calc = '67'.includes(n[2]) ? mod10 : mod11Arrecadacao;
    const blocos = [0, 12, 24, 36].map(i => n.slice(i, i + 12));
    for (const b of blocos) if (calc(b.slice(0, 11)) !== Number(b[11])) throw new BoletoInvalido('um dos blocos não confere: confira a digitação');
    return arrecadacao(blocos.map(b => b.slice(0, 11)).join(''), hoje);
  }
  if (n.length === 47) {
    const c1 = n.slice(0, 10), c2 = n.slice(10, 21), c3 = n.slice(21, 32);
    for (const c of [c1, c2, c3]) if (mod10(c.slice(0, -1)) !== Number(c[c.length - 1])) throw new BoletoInvalido('um dos campos não confere: confira a digitação');
    return bancario(n.slice(0, 4) + n[32] + n.slice(33, 47) + c1.slice(4, 9) + c2.slice(0, 10) + c3.slice(0, 10), hoje);
  }
  throw new BoletoInvalido('não parece um boleto: a linha digitável tem 47 ou 48 números');
}

const LINHA = /(?<!\d)(\d{5}[.\s]?\d{5}\s*\d{5}[.\s]?\d{6}\s*\d{5}[.\s]?\d{6}\s*\d\s*\d{14})(?!\d)|(?<!\d)(8\d{10}[-\s]?\d\s*\d{11}[-\s]?\d\s*\d{11}[-\s]?\d\s*\d{11}[-\s]?\d)(?!\d)/g;
const latin1 = (b: Uint8Array) => { let s = ''; for (let i = 0; i < b.length; i += 8192) s += String.fromCharCode(...b.subarray(i, i + 8192)); return s; };

async function inflar(dados: Uint8Array): Promise<Uint8Array | null> {
  try {
    const ds = new DecompressionStream('deflate');
    const w = ds.writable.getWriter(); w.write(dados).catch(() => {}); w.close().catch(() => {});
    return new Uint8Array(await new Response(ds.readable).arrayBuffer());
  } catch { return null; }
}

export async function lerBoletoPdf(dados: Uint8Array, hoje = new Date()) {
  if (latin1(dados.subarray(0, 4)) !== '%PDF') throw new BoletoInvalido('o arquivo não é um PDF');
  const bruto = latin1(dados);
  const textos = [bruto];
  for (const m of bruto.matchAll(/stream\r?\n([\s\S]*?)\r?\nendstream/g)) {
    const ini = m.index! + m[0].indexOf(m[1]);
    const inf = await inflar(dados.subarray(ini, ini + m[1].length));
    if (inf) textos.push(latin1(inf));
  }
  for (const t of textos) {
    for (const alvo of [[...t.matchAll(/\(((?:\\.|[^\\)])*)\)/g)].map(x => x[1]).join(' '), t]) {
      for (const m of alvo.matchAll(LINHA)) { try { return lerBoleto(m[0], hoje); } catch { /* tenta o próximo */ } }
    }
  }
  throw new BoletoInvalido('não achei a linha digitável no PDF: copie e cole a linha do boleto');
}
