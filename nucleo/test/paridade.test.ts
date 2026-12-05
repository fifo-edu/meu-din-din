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
