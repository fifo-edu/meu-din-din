/** Categorização local (mesma lógica de meu_din_din/categorias.py). */
import { semAcento } from './instituicoes.ts';

export const FORA_DOS_GASTOS = new Set(['Pagamento de fatura', 'Investimento', 'Receita']);
export const FIXAS = new Set(['Moradia', 'Assinaturas', 'Dívida']);
export const CATEGORIAS_FIXAS = [...new Set([...FIXAS, ...FORA_DOS_GASTOS, 'Transferência'])].sort();

const PADRAO: [RegExp, string][] = ([
  ['PAGAMENTO (DE )?FATURA|PGTO FATURA|PAG FATURA|PAGTO FATURA|FATURA CARTAO', 'Pagamento de fatura'],
  ['SALARIO|PROVENTO|FOLHA DE PAG|PAGTO SALARIO|REMUNERACAO', 'Receita'],
  ['APLICACAO|RESGATE|\\bCDB\\b|TESOURO|POUPANCA|INVEST', 'Investimento'],
  ['IFOOD|RAPPI|AIQFOME|ZE DELIVERY|DELIVERY', 'Delivery'],
  ['\\bUBER\\b|99 ?APP|99POP|99 TAXI|CABIFY|POSTO|SHELL|IPIRANGA|PETROBRAS|ESTAPAR|SEM PARAR|CONECTCAR|VELOE|METRO|BILHETE UNICO', 'Transporte'],
  ['SUPERMERC|ATACAD|ASSAI|CARREFOUR|PAO DE ACUCAR|HORTIFRUTI|PADARIA|ACOUGUE|SACOLAO|MERCADINHO|\\bMERCADO\\b(?! ?PAGO| ?LIVRE)', 'Mercado'],
  ['DROGA|FARMA|DROGASIL|PACHECO|RAIA|HOSPITAL|CLINICA|LABORAT|UNIMED|AMIL|ODONTO|SULAMERICA', 'Saúde'],
  ['NETFLIX|SPOTIFY|DISNEY|\\bHBO\\b|\\bMAX\\b|PRIME VIDEO|AMAZON PRIME|YOUTUBE|GOOGLE ONE|ICLOUD|APPLE\\.COM|DEEZER|GLOBOPLAY|SMART ?FIT|ACADEMIA|GYMPASS|WELLHUB|CHATGPT|OPENAI|ANTHROPIC|CLAUDE', 'Assinaturas'],
  ['ALUGUEL|CONDOMINIO|\\bENEL\\b|\\bLIGHT\\b|CEMIG|COPEL|SABESP|COMGAS|CEDAE|EMBASA|\\bVIVO\\b|\\bCLARO\\b|\\bTIM\\b|INTERNET|\\bIPTU\\b|ENERGIA|AGUA E ESGOTO', 'Moradia'],
  ['CINEMA|INGRESSO|\\bBAR\\b|BAR DO|RESTAUR|LANCHONETE|PIZZ|BURGER|STEAM|PLAYSTATION|XBOX|SHOW|TEATRO', 'Lazer'],
  ['FINANCIAMENTO|EMPRESTIMO|CONSIGNADO|PARCELA CONTRATO', 'Dívida'],
  ['JUROS|\\bIOF\\b|TARIFA|ANUIDADE|ENCARGO|MULTA|CHEQUE ESPECIAL', 'Juros e tarifas'],
  ['\\bPIX\\b|\\bTED\\b|\\bDOC\\b|TRANSF', 'Transferência'],
] as [string, string][]).map(([p, c]) => [new RegExp(p), c]);

/** Parte estável da descrição: sem números, pontuação e sufixos variáveis. */
export function assinatura(descricao: string): string {
  const t = semAcento(descricao).toUpperCase().replace(/[^A-Z ]/g, ' ');
  return t.split(/\s+/).filter(p => p.length > 1).slice(0, 3).join(' ');
}

/** Sugestão sem consultar o banco: regras aprendidas (passadas) primeiro, depois as padrão. */
export function sugerir(descricao: string, valorCentavos: number, aprendidas: Map<string, string>): string | null {
  const ass = assinatura(descricao);
  if (ass && aprendidas.has(ass)) return aprendidas.get(ass)!;
  const n = semAcento(descricao).toUpperCase();
  for (const [padrao, categoria] of PADRAO) if (padrao.test(n)) return categoria;
  return valorCentavos > 0 ? 'Receita' : null;
}
