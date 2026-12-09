/**
 * As mesmas respostas da API do servidor Python (meu_din_din/servidor.py), mas
 * chamadas direto, sem HTTP. No celular, a tela fala com `chamar()` em vez de fetch.
 */
import { lerBoleto, lerBoletoPdf } from './boleto.ts';
import type { SqlValue } from 'sql.js';
import { Cofre } from './cofre.ts';
import { assinatura, CATEGORIAS_FIXAS, FIXAS, FORA_DOS_GASTOS } from './categorias.ts';
import { categorizarPendentes, importar } from './importador.ts';
import catalogo from '../../meu_din_din/ofertas_catalogo.json' with { type: 'json' };

type Linha = Record<string, SqlValue>;
const reais = (c: SqlValue) => (c === null ? null : Number(c) / 100);
const MES = /^\d{4}-\d{2}$/;
const DIA = /^\d{4}-\d{2}-\d{2}$/;

export class ErroPedido extends Error { status = 400; }
export class NaoEncontrado extends Error { status = 404; }

function intervalo(de?: string | null, ate?: string | null): [string, string] | null {
  if (!de && !ate) return null;
  for (const d of [de, ate]) {
    if (!d || !DIA.test(d) || isNaN(Date.parse(d))) throw new ErroPedido('de e ate devem ser AAAA-MM-DD');
  }
  if (de! > ate!) throw new ErroPedido('a data inicial deve vir antes da final');
  return [de!, ate!];
}

/** Encargos do cheque especial (juros, IOF) na conta corrente. */
const ENCARGOS = /JUROS|IOF|ENCARGO|CHEQUE ESPECIAL|LIMITE/i;
const agora = () => { const d = new Date(), p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`; };

const brl = (v: number) => v.toFixed(2).replace('.', ',').replace(/\B(?=(\d{3})+(?!\d))/g, '.');

export class API {
  cofre: Cofre;
  /** Data de hoje; trocável nos testes. */
  hoje: () => Date = () => new Date();
  constructor(cofre: Cofre) { this.cofre = cofre; }
  private hojeMes() { const d = this.hoje(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`; }

  contas() {
    return this.cofre.consultar<Linha>(
      `SELECT c.id, i.nome AS instituicao, c.tipo, c.final, c.apelido, c.saldo_centavos, c.saldo_data,
       (SELECT COUNT(*) FROM lancamentos l WHERE l.conta_id=c.id) AS lancamentos
       FROM contas c JOIN instituicoes i ON i.id=c.instituicao_id ORDER BY i.nome, c.tipo`).map(l => ({
      id: l.id, instituicao: l.instituicao, tipo: l.tipo, final: l.final, apelido: l.apelido,
      saldo_data: l.saldo_data, lancamentos: l.lancamentos, saldo: reais(l.saldo_centavos),
      nome: l.apelido || `${l.instituicao} · ${l.tipo === 'cartao' ? 'cartão' : 'conta'} final ${l.final}`,
    }));
  }

  // ---- Dívidas, separadas por canal (mesmas regras do servidor.py) ----
  dividas() {
    const h = this.hoje();
    const hoje = `${h.getFullYear()}-${String(h.getMonth() + 1).padStart(2, '0')}-${String(h.getDate()).padStart(2, '0')}`;
    const cfg = new Map(this.cofre.consultar<Linha>('SELECT * FROM dividas WHERE conta_id IS NOT NULL').map(r => [r.conta_id, r]));
    const res: Record<string, unknown>[] = [];
    const item = (k: Record<string, unknown>, atrasada: boolean, salva: SqlValue | undefined) => ({
      id: null, conta_id: null, juros: null, parcela: null, pagas: null, total: null, encargos_30d: null, vencimento: null,
      cobranca_id: null, no_total: true, ...k, classificacao: salva || (atrasada ? 'atrasada' : 'em_dia'), classificacao_auto: !salva });
    const somaDias = (iso: string, n: number) => { const d = new Date(iso + 'T00:00:00Z'); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
    for (const c of this.contas()) {
      if ((c.saldo ?? 0) >= 0) continue;
      const g = (cfg.get(c.id) ?? {}) as Linha;
      if (c.tipo === 'conta') {
        const desde = somaDias(c.saldo_data ? String(c.saldo_data) : hoje, -30);
        const encargos = this.cofre.consultar<Linha>('SELECT valor_centavos, descricao FROM lancamentos WHERE conta_id=? AND data>=? AND valor_centavos<0', [c.id, desde])
          .filter(l => ENCARGOS.test(String(l.descricao ?? ''))).reduce((s, l) => s - Number(l.valor_centavos), 0);
        res.push(item({ origem: 'cheque_especial', canal: 'conta', conta_id: c.id, nome: `Cheque especial · ${c.nome}`,
          saldo: Math.round(-(c.saldo as number) * 100) / 100, juros: g.juros_mes ?? null, encargos_30d: reais(encargos) }, false, g.classificacao));
      } else {
        const dia = /^\d+$/.test(String(g.vencimento ?? '')) ? Number(g.vencimento) : null;
        let atrasada = false;
        if (dia) {
          const ultimo = new Date(h.getFullYear(), h.getMonth() + 1, 0).getDate();
          const venc = `${hoje.slice(0, 8)}${String(Math.min(dia, ultimo)).padStart(2, '0')}`;
          if (hoje > venc) atrasada = !this.cofre.consultar("SELECT 1 FROM lancamentos WHERE categoria='Pagamento de fatura' AND data>=? LIMIT 1", [somaDias(venc, -15)]).length;
        }
        const classe = g.classificacao || (atrasada ? 'atrasada' : 'em_dia');
        res.push(item({ origem: 'cartao', canal: 'cartao', conta_id: c.id, nome: `Fatura · ${c.nome}`, saldo: Math.round(-(c.saldo as number) * 100) / 100,
          juros: g.juros_mes ?? null, vencimento: dia ? String(dia) : null, no_total: classe !== 'em_dia' }, atrasada, g.classificacao));
      }
    }
    const pagos = this.boletosPagos();
    for (const r of this.cofre.consultar<Linha>('SELECT * FROM dividas WHERE conta_id IS NULL ORDER BY id')) {
      if (pagos.has(Number(r.id))) continue;
      const venc = /^\d{4}-\d{2}-\d{2}$/.test(String(r.vencimento ?? '')) ? String(r.vencimento) : null;
      res.push(item({ origem: 'manual', canal: r.canal || 'emprestimo', id: r.id, nome: r.nome, saldo: reais(r.saldo_centavos), juros: r.juros_mes,
        parcela: reais(r.parcela_centavos), pagas: r.pagas, total: r.total, vencimento: venc }, !!venc && venc < hoje, r.classificacao));
    }
    for (const c of this.cofre.consultar<Linha>("SELECT * FROM cobrancas WHERE sentido='pagar' AND status='aberta' ORDER BY id")) {
      res.push(item({ origem: 'link', canal: 'pessoa', cobranca_id: c.id, nome: (c.pessoa ? `${c.pessoa} · ` : '') + c.descricao,
        saldo: reais(c.valor_centavos) }, false, null));
    }
    return res;
  }

  /** Boletos lidos cujo pagamento já aparece no extrato (mesmo valor, de 45 dias antes do vencimento em diante). */
  boletosPagos(): Set<number> {
    const pagos = new Set<number>(), usados = new Set<number>();
    for (const b of this.cofre.consultar<Linha>('SELECT id, saldo_centavos, vencimento, atualizado FROM dividas WHERE conta_id IS NULL AND codigo_barras IS NOT NULL ORDER BY COALESCE(vencimento, atualizado), id')) {
      const ref = String(b.vencimento ?? b.atualizado).slice(0, 10);
      const d = new Date(ref + 'T00:00:00Z'); d.setUTCDate(d.getUTCDate() - 45);
      for (const l of this.cofre.consultar<Linha>('SELECT id FROM lancamentos WHERE valor_centavos=? AND data>=? ORDER BY data, id', [-Number(b.saldo_centavos), d.toISOString().slice(0, 10)])) {
        if (!usados.has(Number(l.id))) { usados.add(Number(l.id)); pagos.add(Number(b.id)); break; }
      }
    }
    return pagos;
  }

  async lerBoleto(d: any) {
    let r;
    try {
      if (d?.pdf) r = await lerBoletoPdf(Uint8Array.from(atob(String(d.pdf)), c => c.charCodeAt(0)), this.hoje());
      else r = lerBoleto(String(d?.texto ?? ''), this.hoje());
    } catch (e) { throw new ErroPedido(e instanceof Error ? e.message : String(e)); }
    return { ...r, ja_lancado: this.cofre.consultar('SELECT 1 FROM dividas WHERE codigo_barras=?', [r.codigo_barras]).length > 0 };
  }

  async salvarDivida(d: any) {
    d = d || {};
    const num = (chave: string, min = 0, max = 1e9, obrigatorio = false): number | null => {
      const v = d[chave];
      if (v === null || v === undefined || v === '') { if (obrigatorio) throw new ErroPedido(`informe ${chave}`); return null; }
      if (typeof v !== 'number' || !(v >= min && v <= max)) throw new ErroPedido(`valor inválido em ${chave}`);
      return v;
    };
    const juros = num('juros', 0, 100);
    const classe = d.classificacao || null;
    if (classe !== null && !['em_dia', 'atrasada', 'negociando', 'acordo'].includes(classe)) throw new ErroPedido('classificação inválida');
    if (d.conta_id !== null && d.conta_id !== undefined) {
      const conta = Number(d.conta_id);
      const linha = this.cofre.consultar<Linha>('SELECT tipo FROM contas WHERE id=?', [conta]);
      if (!linha.length) throw new NaoEncontrado('conta não encontrada');
      const atual = (this.cofre.consultar<Linha>('SELECT * FROM dividas WHERE conta_id=?', [conta])[0] ?? {}) as Linha;
      let venc = (atual.vencimento ?? null) as SqlValue;
      if ('vencimento' in d) {
        const v = d.vencimento;
        if (v === null || v === '') venc = null;
        else if (Number.isInteger(v) && v >= 1 && v <= 31) venc = String(v);
        else throw new ErroPedido('dia de vencimento inválido (1 a 31)');
      }
      const cartao = linha[0].tipo === 'cartao';
      this.cofre.executar('INSERT INTO dividas (nome, juros_mes, classificacao, vencimento, conta_id, canal, atualizado) VALUES (?, ?, ?, ?, ?, ?, ?)'
        + ' ON CONFLICT(conta_id) DO UPDATE SET juros_mes=excluded.juros_mes, classificacao=excluded.classificacao, vencimento=excluded.vencimento, atualizado=excluded.atualizado',
        [cartao ? 'Cartão' : 'Cheque especial', 'juros' in d ? juros : (atual.juros_mes ?? null), 'classificacao' in d ? classe : (atual.classificacao ?? null),
          venc, conta, cartao ? 'cartao' : 'conta', agora()]);
    } else {
      const nome = String(d.nome ?? '').trim();
      if (nome.length < 1 || nome.length > 80) throw new ErroPedido('dê um nome à dívida (até 80 letras)');
      const canal = d.canal || 'emprestimo';
      if (!['conta', 'cartao', 'boleto', 'emprestimo', 'pessoa', 'outro'].includes(canal)) throw new ErroPedido('canal inválido');
      const venc = d.vencimento || null;
      if (venc !== null && (typeof venc !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(venc) || Number.isNaN(Date.parse(venc)))) throw new ErroPedido('vencimento deve ser AAAA-MM-DD');
      const saldo = num('saldo', 0, 1e9, true)!, parcela = num('parcela', 0.01, 1e8), pagas = num('pagas', 0, 1200), total = num('total', 1, 1200);
      if (pagas !== null && total !== null && pagas > total) throw new ErroPedido('parcelas pagas maior que o total');
      const barras = d.codigo_barras || null;
      if (barras !== null) {
        if (typeof barras !== 'string' || !/^\d{44}$/.test(barras)) throw new ErroPedido('código de barras inválido');
        if (!d.id && this.cofre.consultar('SELECT 1 FROM dividas WHERE codigo_barras=?', [barras]).length) throw new ErroPedido('esse boleto já está lançado');
      }
      const valores = [nome, Math.round(saldo * 100), juros, parcela === null ? null : Math.round(parcela * 100),
        pagas === null ? null : Math.trunc(pagas), total === null ? null : Math.trunc(total), agora(), canal, classe, venc, barras];
      if (d.id) {
        const r = this.cofre.executar('UPDATE dividas SET nome=?, saldo_centavos=?, juros_mes=?, parcela_centavos=?, pagas=?, total=?, atualizado=?, canal=?, classificacao=?, vencimento=?, codigo_barras=COALESCE(?, codigo_barras) WHERE id=? AND conta_id IS NULL', [...valores, Number(d.id)]);
        if (!r.mudancas) throw new NaoEncontrado('dívida não encontrada');
      } else {
        this.cofre.executar('INSERT INTO dividas (nome, saldo_centavos, juros_mes, parcela_centavos, pagas, total, atualizado, canal, classificacao, vencimento, codigo_barras) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)', valores);
      }
    }
    await this.cofre.salvar();
    return this.dividas();
  }

  async apagarDivida(id: number) {
    const r = this.cofre.executar('DELETE FROM dividas WHERE id=? AND conta_id IS NULL', [id]);
    if (!r.mudancas) throw new NaoEncontrado('dívida não encontrada');
    await this.cofre.salvar();
    return this.dividas();
  }

  lancamentos(o: { mes?: string; conta?: number; q?: string; limite?: number; de?: string; ate?: string } = {}) {
    let sql = 'SELECT id, data, valor_centavos, descricao, memo, tipo, categoria, categoria_origem, conta_id FROM lancamentos WHERE 1=1';
    const p: SqlValue[] = [];
    if (o.mes) { if (!MES.test(o.mes)) throw new ErroPedido('mes deve ser AAAA-MM'); sql += ' AND substr(data,1,7)=?'; p.push(o.mes); }
    const iv = intervalo(o.de, o.ate);
    if (iv) { sql += ' AND data BETWEEN ? AND ?'; p.push(...iv); }
    if (o.conta) { sql += ' AND conta_id=?'; p.push(Number(o.conta)); }
    if (o.q) { sql += ' AND (descricao LIKE ? OR memo LIKE ?)'; p.push(`%${o.q}%`, `%${o.q}%`); }
    sql += ' ORDER BY data DESC, id DESC LIMIT ?'; p.push(Math.min(Number(o.limite ?? 500), 5000));
    return this.cofre.consultar<Linha>(sql, p).map(({ valor_centavos, ...l }) => ({ ...l, valor: reais(valor_centavos) }));
  }

  resumo(mes?: string, de?: string, ate?: string) {
    const iv = intervalo(de, ate);
    let filtro: string, p: SqlValue[];
    if (iv) { filtro = 'data BETWEEN ? AND ?'; p = iv; mes = undefined; }
    else { mes ||= this.hojeMes(); if (!MES.test(mes)) throw new ErroPedido('mes deve ser AAAA-MM'); filtro = 'substr(data,1,7)=?'; p = [mes]; }
    const t = this.cofre.consultar<{ saidas: number; entradas: number; n: number }>(
      `SELECT COALESCE(SUM(CASE WHEN valor_centavos<0 THEN -valor_centavos END),0) AS saidas,
       COALESCE(SUM(CASE WHEN valor_centavos>0 THEN valor_centavos END),0) AS entradas, COUNT(*) AS n
       FROM lancamentos WHERE ${filtro}`, p)[0];
    const contas = this.contas();
    const emConta = contas.filter(c => c.tipo === 'conta').reduce((s, c) => s + (c.saldo ?? 0), 0);
    const faturas = contas.filter(c => c.tipo === 'cartao' && (c.saldo ?? 0) < 0).reduce((s, c) => s - (c.saldo ?? 0), 0);
    const r2 = (v: number) => Math.round(v * 100) / 100;
    return { mes: mes ?? null, de: iv?.[0] ?? null, ate: iv?.[1] ?? null, entradas: t.entradas / 100, saidas: t.saidas / 100,
      lancamentos: t.n, saldo_em_conta: r2(emConta), faturas_abertas: r2(faturas), saldo_consolidado: r2(emConta - faturas),
      instituicoes: new Set(contas.map(c => c.instituicao)).size };
  }

  instituicoes() {
    return this.cofre.consultar('SELECT id, nome, codigo_banco, reconhecida_por, confirmada FROM instituicoes ORDER BY nome');
  }

  async nomearInstituicao(id: number, nome: string) {
    nome = (nome || '').trim();
    if (nome.length < 1 || nome.length > 60) throw new ErroPedido('nome deve ter de 1 a 60 caracteres');
    const r = this.cofre.executar("UPDATE instituicoes SET nome=?, confirmada=1, reconhecida_por='usuário' WHERE id=?", [nome, id]);
    if (!r.mudancas) throw new NaoEncontrado('instituição não encontrada');
    await this.cofre.salvar();
    return { id, nome };
  }

  importacoes() {
    return this.cofre.consultar('SELECT id, nome_arquivo, quando, novos, repetidos FROM importacoes ORDER BY id DESC LIMIT 100');
  }

  orcamento(mes?: string) {
    mes ||= this.hojeMes();
    if (!MES.test(mes)) throw new ErroPedido('mes deve ser AAAA-MM');
    const l = this.cofre.consultar<{ total_centavos: number; categorias: string }>('SELECT * FROM orcamentos WHERE mes=?', [mes]);
    if (!l.length) return { mes, meta: null, categorias: {}, gasto: null, percentual: null };
    const cats = JSON.parse(l[0].categorias) as Record<string, number>;
    const fixas = new Set(CATEGORIAS_FIXAS);
    const porCat: Record<string, number> = {};
    for (const g of this.cofre.consultar<{ c: string; v: number }>(
      "SELECT COALESCE(categoria,'Sem categoria') AS c, -SUM(valor_centavos) AS v FROM lancamentos WHERE substr(data,1,7)=? AND valor_centavos<0 GROUP BY c", [mes])) {
      if (!fixas.has(g.c)) porCat[g.c] = g.v / 100;
    }
    const r1 = (v: number) => Math.round(v * 10) / 10, r2 = (v: number) => Math.round(v * 100) / 100;
    const gasto = r2(Object.values(porCat).reduce((a, b) => a + b, 0));
    const meta = l[0].total_centavos / 100;
    return { mes, meta, gasto, percentual: r1(gasto / meta * 100),
      categorias: Object.fromEntries(Object.entries(cats).map(([c, m]) => [c, { meta: m, gasto: r2(porCat[c] ?? 0), percentual: r1((porCat[c] ?? 0) / m * 100) }])) };
  }

  async salvarOrcamento(mes: string, meta: number, categorias: Record<string, number> = {}) {
    if (!MES.test(mes || '')) throw new ErroPedido('mes deve ser AAAA-MM');
    if (typeof meta !== 'number' || !(meta > 0)) throw new ErroPedido('a meta deve ser maior que zero');
    const limpas: Record<string, number> = {};
    for (const [c, v] of Object.entries(categorias || {})) {
      if (c.length < 1 || c.length > 60 || typeof v !== 'number' || !(v > 0)) throw new ErroPedido(`meta inválida para a categoria ${c}`);
      limpas[c] = Math.round(v * 100) / 100;
    }
    this.cofre.executar('INSERT INTO orcamentos (mes, total_centavos, categorias) VALUES (?, ?, ?) ON CONFLICT(mes) DO UPDATE SET total_centavos=excluded.total_centavos, categorias=excluded.categorias',
      [mes, Math.round(meta * 100), JSON.stringify(limpas)]);
    await this.cofre.salvar();
    return this.orcamento(mes);
  }

  painel() {
    let ultimo = (this.cofre.consultar<{ m: string | null }>('SELECT MAX(substr(data,1,7)) AS m FROM lancamentos')[0].m) || this.hojeMes();
    let [a, m] = ultimo.split('-').map(Number);
    if (ultimo === this.hojeMes() && this.cofre.consultar('SELECT 1 FROM lancamentos WHERE substr(data,1,7) < ? LIMIT 1', [ultimo]).length) {
      m -= 1; if (m < 1) { m = 12; a -= 1; }
    }
    const meses: string[] = [];
    for (const k of [2, 1, 0]) { let aa = a, mm = m - k; while (mm < 1) { mm += 12; aa -= 1; } meses.push(`${aa}-${String(mm).padStart(2, '0')}`); }
    const contas = this.contas();
    const nomes = new Map(contas.map(c => [c.id, c.nome]));
    const lanc = this.cofre.consultar<Linha>(
      'SELECT id, data, valor_centavos, descricao, categoria, categoria_origem, conta_id FROM lancamentos WHERE substr(data,1,7) BETWEEN ? AND ? ORDER BY data DESC, id DESC LIMIT 3000',
      [meses[0], ultimo > meses[2] ? ultimo : meses[2]]);
    const porCat: Record<string, Record<string, number>> = {};
    const entradas: Record<string, number> = Object.fromEntries(meses.map(x => [x, 0]));
    for (const l of lanc) {
      const mes = String(l.data).slice(0, 7), cat = (l.categoria as string) || 'Sem categoria', v = Number(l.valor_centavos) / 100;
      if (!(mes in entradas)) continue;
      if (v < 0 && !FORA_DOS_GASTOS.has(cat)) (porCat[cat] ??= Object.fromEntries(meses.map(x => [x, 0])))[mes] += -v;
      else if (v > 0 && cat !== 'Investimento' && cat !== 'Pagamento de fatura') entradas[mes] += v;
    }
    const r2 = (v: number) => Math.round(v * 100) / 100;
    return {
      meses, contas,
      lancamentos: lanc.map(l => ({ id: l.id, data: l.data, descricao: l.descricao, categoria: l.categoria || 'Sem categoria',
        automatica: l.categoria_origem === 'regra', conta: nomes.get(l.conta_id as number) ?? '?', valor: Number(l.valor_centavos) / 100 })),
      categorias: Object.fromEntries(Object.entries(porCat).map(([c, v]) => [c, Object.fromEntries(Object.entries(v).map(([k, x]) => [k, r2(x)]))])),
      entradas: Object.fromEntries(Object.entries(entradas).map(([k, x]) => [k, r2(x)])),
      fixas: this.fixas(), importacoes: this.importacoes().length, fixas_categorias: CATEGORIAS_FIXAS,
    };
  }

  /** Contas que se repetem uma vez por mês com valor parecido (mesma regra do Python). */
  fixas() {
    const linhas = this.cofre.consultar<Linha>(
      "SELECT data, descricao, valor_centavos, categoria, conta_id FROM lancamentos WHERE valor_centavos<0 AND data >= date((SELECT MAX(data) FROM lancamentos), '-4 months') ORDER BY data");
    const contas = new Map(this.contas().map(c => [c.id, c]));
    const grupos = new Map<string, Linha[]>();
    for (const l of linhas) {
      if (l.categoria === 'Pagamento de fatura' || l.categoria === 'Investimento') continue;
      const ass = assinatura(String(l.descricao));
      if (!ass) continue;
      const k = `${l.conta_id}|${ass}`;
      (grupos.get(k) ?? grupos.set(k, []).get(k)!).push(l);
    }
    const fixas = [];
    for (const itens of grupos.values()) {
      const meses = new Set(itens.map(i => String(i.data).slice(0, 7)));
      if (meses.size !== itens.length) continue;
      const porCategoria = FIXAS.has(itens.at(-1)!.categoria as string);
      if (meses.size < (porCategoria ? 2 : 3)) continue;
      const valores = itens.map(i => -Number(i.valor_centavos)).sort((x, y) => x - y);
      const mediana = valores[Math.floor(valores.length / 2)];
      const tol = porCategoria ? 0.15 : 0.05;
      if (valores.some(v => Math.abs(v - mediana) > tol * mediana)) continue;
      const ult = itens.at(-1)!;
      const c = contas.get(ult.conta_id as number);
      fixas.push({ nome: ult.descricao, categoria: ult.categoria || 'Sem categoria', dia: Number(String(ult.data).slice(8, 10)),
        valor: -Number(ult.valor_centavos) / 100, conta: c?.nome ?? '?', tipo_conta: c?.tipo ?? 'conta' });
    }
    return fixas.sort((x, y) => x.dia - y.dia);
  }

  ofertas(limite = 3) {
    const ocultas = new Set(this.cofre.consultar<{ id: string }>('SELECT id FROM ofertas_ocultas').map(o => o.id));
    const p = this.painel();
    const [anterior, atual] = [p.meses[1], p.meses[2]];
    const gasto = (c: string, m: string) => p.categorias[c]?.[m] ?? 0;
    const motivo = (c: any): string | null => {
      if (c.tipo === 'categoria_acima') { const v = gasto(c.categoria, atual); return v >= c.valor ? `Você gastou R$ ${brl(v)} com ${c.categoria} no último mês.` : null; }
      if (c.tipo === 'categoria_subiu') { const x = gasto(c.categoria, atual), y = gasto(c.categoria, anterior); return y > 0 && x >= y * (1 + c.percentual / 100) ? `${c.categoria} subiu ${Math.round((x / y - 1) * 100)}% em relação ao mês anterior.` : null; }
      if (c.tipo === 'sobra_baixa') { const ent = p.entradas[atual] ?? 0, g = Object.values(p.categorias).reduce((s, v) => s + (v[atual] ?? 0), 0); return ent > 0 && ent - g < ent * c.percentual / 100 ? `Sobrou menos de ${c.percentual}% das entradas no último mês.` : null; }
      if (c.tipo === 'sempre') return c.motivo ?? 'Sugestão geral.';
      return null;
    };
    const escolhidas = [];
    for (const o of [...(catalogo as any).ofertas].filter((o: any) => o.ativa !== false).sort((x: any, y: any) => (y.prioridade ?? 0) - (x.prioridade ?? 0))) {
      if (ocultas.has(o.id)) continue;
      const m = motivo(o.condicao);
      if (m) escolhidas.push({ id: o.id, titulo: o.titulo, texto: o.texto, parceiro: o.parceiro, chamada: o.chamada ?? 'Conhecer', link: o.link, motivo: m });
      if (escolhidas.length >= limite) break;
    }
    return escolhidas;
  }

  async ocultarOferta(id: string) {
    if (!/^[a-z0-9-]{1,60}$/.test(id || '')) throw new ErroPedido('oferta inválida');
    this.cofre.executar('INSERT OR IGNORE INTO ofertas_ocultas VALUES (?)', [id]);
    await this.cofre.salvar();
    return { id, oculta: true };
  }

  async corrigirCategoria(id: number, categoria: string) {
    categoria = (categoria || '').trim();
    if (categoria.length < 1 || categoria.length > 40) throw new ErroPedido('categoria deve ter de 1 a 40 caracteres');
    const l = this.cofre.consultar<{ descricao: string }>('SELECT descricao FROM lancamentos WHERE id=?', [id]);
    if (!l.length) throw new NaoEncontrado('lançamento não encontrado');
    this.cofre.executar("UPDATE lancamentos SET categoria=?, categoria_origem='usuario' WHERE id=?", [categoria, id]);
    const ass = assinatura(l[0].descricao);
    let afetados = 0;
    if (ass) {
      this.cofre.executar('INSERT INTO regras (assinatura, categoria) VALUES (?, ?) ON CONFLICT(assinatura) DO UPDATE SET categoria=excluded.categoria', [ass, categoria]);
      for (const o of this.cofre.consultar<{ id: number; descricao: string }>("SELECT id, descricao FROM lancamentos WHERE id<>? AND COALESCE(categoria_origem,'')<>'usuario'", [id])) {
        if (assinatura(o.descricao) === ass) { this.cofre.executar("UPDATE lancamentos SET categoria=?, categoria_origem='regra' WHERE id=?", [categoria, o.id]); afetados++; }
      }
    }
    await this.cofre.salvar();
    return { id, categoria, regra: ass, parecidos_atualizados: afetados };
  }

  /** No celular ainda não há saídas para a IA; o portão de privacidade entra no passo 2. */
  auditoria() { return []; }

  importar(bruto: Uint8Array, nome: string) { return importar(this.cofre, bruto, nome); }
  categorizarPendentes() { return categorizarPendentes(this.cofre); }

  /** Roteador com os mesmos caminhos do servidor Python, para a tela funcionar igual nos dois. */
  async chamar(metodo: string, caminho: string, corpo?: any): Promise<unknown> {
    return metodo === 'GET' ? this.obter(caminho) : this.enviar(caminho, corpo);
  }

  /** Consultas (GET): síncronas, porque o banco está na memória. */
  obter(caminho: string): unknown {
    const url = new URL(caminho, 'http://app.local');
    const q = Object.fromEntries(url.searchParams);
    const p = url.pathname;
    {
      if (p === '/api/painel') return this.painel();
      if (p === '/api/contas') return this.contas();
      if (p === '/api/resumo') return this.resumo(q.mes, q.de, q.ate);
      if (p === '/api/lancamentos') return this.lancamentos({ mes: q.mes, conta: q.conta ? Number(q.conta) : undefined, q: q.q, limite: q.limite ? Number(q.limite) : undefined, de: q.de, ate: q.ate });
      if (p === '/api/instituicoes') return this.instituicoes();
      if (p === '/api/importacoes') return this.importacoes();
      if (p === '/api/orcamento') return this.orcamento(q.mes);
      if (p === '/api/ofertas') return this.ofertas();
      if (p === '/api/auditoria') return this.auditoria();
      if (p === '/api/dividas') return this.dividas();
    }
    throw new NaoEncontrado('não encontrado');
  }

  /** Alterações (POST): assíncronas, porque gravam o cofre cifrado. */
  async enviar(caminho: string, corpo?: any): Promise<unknown> {
    const p = new URL(caminho, 'http://app.local').pathname;
    {
      let m;
      if ((m = /^\/api\/instituicoes\/(\d+)$/.exec(p))) return this.nomearInstituicao(Number(m[1]), corpo?.nome);
      if ((m = /^\/api\/lancamentos\/(\d+)\/categoria$/.exec(p))) return this.corrigirCategoria(Number(m[1]), corpo?.categoria);
      if ((m = /^\/api\/ofertas\/([a-z0-9-]+)\/ocultar$/.exec(p))) return this.ocultarOferta(m[1]);
      if (p === '/api/orcamento') return this.salvarOrcamento(corpo?.mes, corpo?.meta, corpo?.categorias);
      if (p === '/api/dividas') return this.salvarDivida(corpo);
      if (p === '/api/boleto/ler') return this.lerBoleto(corpo);
      if ((m = /^\/api\/dividas\/(\d+)\/apagar$/.exec(p))) return this.apagarDivida(Number(m[1]));
    }
    throw new NaoEncontrado('não encontrado');
  }
}
