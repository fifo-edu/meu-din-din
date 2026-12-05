/** Importação de OFX para o cofre (mesma lógica de meu_din_din/importador.py). */
import * as ofx from './ofx.ts';
import { impressaoDigital, normalizarCompe, reconhecer } from './instituicoes.ts';
import { sugerir } from './categorias.ts';
import { Cofre, sha256 } from './cofre.ts';

export interface Resultado {
  arquivo: string;
  situacao: 'importado' | 'ja_importado' | 'erro';
  novos: number;
  repetidos: number;
  instituicoes: string[];
  erro?: string;
}

function instituicao(cofre: Cofre, arq: ofx.ArquivoOFX, ex: ofx.Extrato, nomeArquivo: string): [number, string] {
  const compe = normalizarCompe(ex.codigoBanco);
  const digital = impressaoDigital(compe, arq.org, arq.fid, ex.tipoConta);
  const l = cofre.consultar<{ id: number; nome: string }>('SELECT id, nome FROM instituicoes WHERE impressao=?', [digital]);
  if (l.length) return [l[0].id, l[0].nome];
  let [nome, como] = reconhecer(compe, arq.org, arq.fid, nomeArquivo);
  const confirmada = nome ? 1 : 0;
  if (!nome) nome = `Instituição desconhecida (${arq.org || arq.fid || compe || nomeArquivo.replace(/\.[^.]+$/, '')})`;
  const { id } = cofre.executar(
    'INSERT INTO instituicoes (impressao, nome, codigo_banco, reconhecida_por, confirmada) VALUES (?, ?, ?, ?, ?)',
    [digital, nome, compe || null, como, confirmada]);
  return [id, nome];
}

async function conta(cofre: Cofre, instId: number, ex: ofx.Extrato): Promise<number> {
  const numero = ex.numeroConta.replace(/[^A-Za-z0-9]/g, '') || 'sem-numero';
  const chave = await cofre.hashNumero(`${instId}|${ex.tipoConta}|${ex.agencia}|${numero}`);
  const l = cofre.consultar<{ id: number }>('SELECT id FROM contas WHERE numero_hash=?', [chave]);
  const contaId = l.length ? l[0].id : cofre.executar(
    'INSERT INTO contas (instituicao_id, tipo, numero_hash, final, moeda) VALUES (?, ?, ?, ?, ?)',
    [instId, ex.tipoConta, chave, numero.slice(-4), ex.moeda || 'BRL']).id;
  if (ex.saldoCentavos !== null) {
    cofre.executar('UPDATE contas SET saldo_centavos=?, saldo_data=? WHERE id=? AND (saldo_data IS NULL OR ? IS NULL OR saldo_data <= ?)',
      [ex.saldoCentavos, ex.saldoData, contaId, ex.saldoData, ex.saldoData]);
  }
  return contaId;
}

export function categorizarPendentes(cofre: Cofre): number {
  const aprendidas = new Map(cofre.consultar<{ assinatura: string; categoria: string }>('SELECT * FROM regras')
    .map(r => [r.assinatura, r.categoria]));
  let n = 0;
  for (const l of cofre.consultar<{ id: number; descricao: string; valor_centavos: number }>(
    'SELECT id, descricao, valor_centavos FROM lancamentos WHERE categoria IS NULL')) {
    const cat = sugerir(l.descricao, l.valor_centavos, aprendidas);
    if (cat) { cofre.executar("UPDATE lancamentos SET categoria=?, categoria_origem='regra' WHERE id=?", [cat, l.id]); n++; }
  }
  return n;
}

export async function importar(cofre: Cofre, bruto: Uint8Array, nomeArquivo: string): Promise<Resultado> {
  const digest = await sha256(bruto);
  const base = { arquivo: nomeArquivo, novos: 0, repetidos: 0, instituicoes: [] as string[] };
  if (cofre.consultar('SELECT 1 FROM importacoes WHERE arquivo_hash=?', [digest]).length) {
    return { ...base, situacao: 'ja_importado' };
  }
  let arq: ofx.ArquivoOFX;
  try {
    arq = ofx.ler(bruto);
  } catch (e) {
    return { ...base, situacao: 'erro', erro: (e as Error).message };
  }
  cofre.db.exec('BEGIN');
  try {
    const { id: impId } = cofre.executar(
      'INSERT INTO importacoes (arquivo_hash, nome_arquivo, quando, novos, repetidos) VALUES (?, ?, ?, 0, 0)',
      [digest, nomeArquivo, new Date().toISOString().slice(0, 19)]);
    let novos = 0, repetidos = 0;
    const nomes: string[] = [];
    for (const ex of arq.extratos) {
      const [instId, nome] = instituicao(cofre, arq, ex, nomeArquivo);
      nomes.push(nome);
      const contaId = await conta(cofre, instId, ex);
      const vistos = new Map<string, number>();
      for (const t of ex.transacoes) {
        let chaveBase: string;
        if (t.fitid) {
          chaveBase = `${contaId}|fitid|${t.fitid}`;
        } else {
          const tupla = `${t.data}|${t.valorCentavos}|${t.descricao}`;
          const n = (vistos.get(tupla) ?? 0) + 1;
          vistos.set(tupla, n);   // lançamentos idênticos no mesmo dia são distintos
          chaveBase = `${contaId}|sem-fitid|${tupla}|${n}`;
        }
        const r = cofre.executar(
          'INSERT OR IGNORE INTO lancamentos (conta_id, chave, fitid, data, valor_centavos, tipo, descricao, memo, importacao_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
          [contaId, await sha256(chaveBase), t.fitid || null, t.data, t.valorCentavos, t.tipo, t.descricao, t.memo, impId]);
        if (r.mudancas) novos++; else repetidos++;
      }
    }
    cofre.executar('UPDATE importacoes SET novos=?, repetidos=? WHERE id=?', [novos, repetidos, impId]);
    categorizarPendentes(cofre);
    cofre.db.exec('COMMIT');
    await cofre.salvar();
    return { ...base, situacao: 'importado', novos, repetidos, instituicoes: [...new Set(nomes)] };
  } catch (e) {
    cofre.db.exec('ROLLBACK');
    throw e;
  }
}
