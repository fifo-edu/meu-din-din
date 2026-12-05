/** Identificação da instituição (mesma lógica de meu_din_din/instituicoes.py). */

export const COMPE: Record<string, string> = {
  '001': 'Banco do Brasil', '033': 'Santander', '041': 'Banrisul', '070': 'BRB',
  '077': 'Inter', '104': 'Caixa', '208': 'BTG Pactual', '212': 'Banco Original',
  '237': 'Bradesco', '260': 'Nubank', '290': 'PagBank', '323': 'Mercado Pago',
  '336': 'C6 Bank', '341': 'Itaú', '380': 'PicPay', '422': 'Safra',
  '623': 'Banco Pan', '655': 'Neon', '748': 'Sicredi', '756': 'Sicoob',
  '102': 'XP', '197': 'Stone', '403': 'Cora', '735': 'Neon', '637': 'Sofisa',
};

export const PALAVRAS: [string, string][] = [
  ['NU PAGAMENTOS', 'Nubank'], ['NUBANK', 'Nubank'], ['ITAU', 'Itaú'],
  ['BRADESCO', 'Bradesco'], ['SANTANDER', 'Santander'], ['BANCO INTER', 'Inter'],
  ['C6 BANK', 'C6 Bank'], ['C6', 'C6 Bank'], ['CAIXA', 'Caixa'],
  ['BANCO DO BRASIL', 'Banco do Brasil'], ['SICOOB', 'Sicoob'], ['SICREDI', 'Sicredi'],
  ['MERCADO PAGO', 'Mercado Pago'], ['MERCADOPAGO', 'Mercado Pago'], ['PICPAY', 'PicPay'],
  ['BTG', 'BTG Pactual'], ['XP INVESTIMENTOS', 'XP'], ['ORIGINAL', 'Banco Original'],
  ['PAGBANK', 'PagBank'], ['PAGSEGURO', 'PagBank'], ['NEON', 'Neon'], ['BANCO PAN', 'Banco Pan'],
];

export const semAcento = (t: string) => (t || '').normalize('NFD').replace(/\p{Mn}/gu, '');

const normal = (t: string) =>
  semAcento(t).toUpperCase().replace(/[^A-Z0-9 ]/g, ' ').replace(/\s+/g, ' ').trim();

export function normalizarCompe(codigo: string): string {
  const d = (codigo || '').replace(/\D/g, '');
  return d ? d.slice(-3).padStart(3, '0') : '';
}

export const impressaoDigital = (compe: string, org: string, fid: string, tipo: string) =>
  `${compe || '-'}|${normal(org) || '-'}|${normal(fid) || '-'}|${tipo}`;

function porPalavra(texto: string): string | null {
  const n = ` ${normal(texto)} `;
  for (const [chave, nome] of PALAVRAS) if (n.includes(` ${chave} `)) return nome;
  return null;
}

/** [nome ou null, como foi reconhecida] */
export function reconhecer(compe: string, org: string, fid: string, nomeArquivo = ''): [string | null, string] {
  if (compe && COMPE[compe]) return [COMPE[compe], 'código do banco'];
  for (const [texto, fonte] of [[org, 'ORG do arquivo'], [fid, 'FID do arquivo']]) {
    const nome = porPalavra(texto);
    if (nome) return [nome, fonte];
  }
  const nome = porPalavra(nomeArquivo.replace(/[_\-.]/g, ' '));
  return nome ? [nome, 'nome do arquivo'] : [null, 'não reconhecida'];
}
