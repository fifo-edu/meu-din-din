// Garante que o núcleo TypeScript (celular) e o backend Python (computador) dão o mesmo resultado.
// O arquivo painel_esperado.json é gerado pelo Python a partir dos mesmos OFX (ver amostras/LEIA.md).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { Cofre } from '../src/cofre.ts';
import { API } from '../src/api.ts';

const A = new URL('../../amostras/', import.meta.url);

test('painel, fixas, ofertas e resumo iguais aos do Python', async () => {
  let dados: Uint8Array | null = null;
  const api = new API(await Cofre.abrir({ ler: async () => dados, gravar: async d => { dados = d; } }, 'senha-teste-123'));
  api.hoje = () => new Date(2026, 11, 5);   // o esperado foi gerado em 05/12/2026
  for (const f of ['Nubank_2026-12.ofx', 'itau.ofx']) await api.importar(new Uint8Array(readFileSync(new URL(f, A))), f);
  const p = api.painel();
  const obtido = {
    meses: p.meses, categorias: p.categorias, entradas: p.entradas,
    fixas: p.fixas.map(f => [f.nome, f.dia, f.valor, f.conta]), n: p.lancamentos.length,
    ofertas: api.ofertas().map(o => [o.id, o.motivo]), resumo: api.resumo('2026-11'),
  };
  assert.deepEqual(obtido, JSON.parse(readFileSync(new URL('painel_esperado.json', A), 'utf8')));
});

test('dívidas (manual e cheque especial) iguais às do Python', async () => {
  let dados: Uint8Array | null = null;
  const cofre = await Cofre.abrir({ ler: async () => dados, gravar: async d => { dados = d; } }, 'senha-teste-123');
  const api = new API(cofre);
  for (const f of ['Nubank_2026-12.ofx', 'itau.ofx']) await api.importar(new Uint8Array(readFileSync(new URL(f, A))), f);
  const conta = cofre.consultar<{ id: number; saldo_data: string }>("SELECT id, saldo_data FROM contas WHERE tipo='conta'")[0];
  cofre.executar('UPDATE contas SET saldo_centavos=-84000 WHERE id=?', [conta.id]);
  cofre.executar("INSERT INTO lancamentos (conta_id, chave, data, valor_centavos, descricao) VALUES (?, 'x1', ?, -6890, 'JUROS CHEQUE ESPECIAL')", [conta.id, conta.saldo_data]);
  await api.salvarDivida({ conta_id: conta.id, juros: 8.2 });
  await api.salvarDivida({ nome: 'Empréstimo pessoal', saldo: 6200, juros: 3.9, parcela: 690, pagas: 4, total: 12 });
  const r = await api.salvarDivida({ nome: 'Cartão parcelado', saldo: 1200 });
  assert.deepEqual(r, JSON.parse(readFileSync(new URL('dividas_esperado.json', A), 'utf8')));
  await assert.rejects(api.salvarDivida({ nome: 'X', saldo: 1, pagas: 5, total: 3 }));
  const depois = await api.apagarDivida((r.find(d => d.origem === 'manual') as { id: number }).id);
  assert.equal(depois.length, 3);
});

test('boletos (linha digitável, código de barras e PDF) iguais aos do Python', async () => {
  const { lerBoleto, lerBoletoPdf } = await import('../src/boleto.ts');
  const dados = JSON.parse(readFileSync(new URL('boletos_esperado.json', A), 'utf8'));
  for (const c of dados.casos) {
    const [a, m, d] = c.hoje.split('-').map(Number);
    if (c.erro) assert.throws(() => lerBoleto(c.entrada, new Date(a, m - 1, d)), { message: c.erro });
    else assert.deepEqual(lerBoleto(c.entrada, new Date(a, m - 1, d)), c.esperado);
  }
  const pdf = Uint8Array.from(Buffer.from(dados.pdf, 'base64'));
  assert.deepEqual(await lerBoletoPdf(pdf, new Date(2026, 11, 9)), dados.pdf_esperado);
});
