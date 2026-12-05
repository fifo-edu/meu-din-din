import { test } from 'node:test';
import assert from 'node:assert/strict';
import { Cofre, SenhaIncorreta, type Armazenamento } from '../src/cofre.ts';
import { importar } from '../src/importador.ts';
import { assinatura } from '../src/categorias.ts';

export const memoria = (): Armazenamento & { dados: Uint8Array | null } => {
  const a = { dados: null as Uint8Array | null,
    async ler() { return a.dados; }, async gravar(d: Uint8Array) { a.dados = d; } };
  return a;
};

const SENHA = 'senha-de-teste-123';
const ofxXml = (extra = '') => new TextEncoder().encode(`<?xml version="1.0" encoding="UTF-8"?>
<OFX><SIGNONMSGSRSV1><SONRS><FI><ORG>NU PAGAMENTOS S.A.</ORG><FID>260</FID></FI></SONRS></SIGNONMSGSRSV1>
<CREDITCARDMSGSRSV1><CCSTMTTRNRS><CCSTMTRS><CURDEF>BRL</CURDEF><CCACCTFROM><ACCTID>5162000000001234</ACCTID></CCACCTFROM>
<BANKTRANLIST>
<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20261128</DTPOSTED><TRNAMT>-62.90</TRNAMT><FITID>n1</FITID><MEMO>IFOOD *RESTAURANTE SABOR</MEMO></STMTTRN>
<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20261127</DTPOSTED><TRNAMT>-45.90</TRNAMT><FITID>n2</FITID><MEMO>PAG*JOSE123</MEMO></STMTTRN>${extra}
</BANKTRANLIST><LEDGERBAL><BALAMT>-3482.17</BALAMT><DTASOF>20261130</DTASOF></LEDGERBAL>
</CCSTMTRS></CCSTMTTRNRS></CREDITCARDMSGSRSV1></OFX>`);

test('cofre cifrado: senha certa abre, errada não, e nada legível no arquivo', async () => {
  const a = memoria();
  const c = await Cofre.abrir(a, SENHA);
  const r = await importar(c, ofxXml(), 'nu.ofx');
  assert.equal(r.novos, 2);
  assert.deepEqual(r.instituicoes, ['Nubank']);
  const txt = new TextDecoder('latin1').decode(a.dados!);
  assert.ok(!txt.includes('IFOOD') && !txt.includes('5162000000001234'));
  const c2 = await Cofre.abrir(a, SENHA);
  assert.equal(c2.consultar<{ n: number }>('SELECT COUNT(*) n FROM lancamentos')[0].n, 2);
  await assert.rejects(Cofre.abrir(a, 'outra-senha-qualquer'), SenhaIncorreta);
  const adulterado = memoria(); adulterado.dados = a.dados!.slice(); adulterado.dados[adulterado.dados.length - 1] ^= 1;
  await assert.rejects(Cofre.abrir(adulterado, SENHA), SenhaIncorreta);
});

test('reimportar não duplica e sobreposição não duplica', async () => {
  const c = await Cofre.abrir(memoria(), SENHA);
  await importar(c, ofxXml(), 'a.ofx');
  assert.equal((await importar(c, ofxXml(), 'b.ofx')).situacao, 'ja_importado');
  const extra = '<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20261129</DTPOSTED><TRNAMT>-10</TRNAMT><FITID>n3</FITID><MEMO>UBER *TRIP</MEMO></STMTTRN>';
  const r = await importar(c, ofxXml(extra), 'c.ofx');
  assert.deepEqual([r.novos, r.repetidos], [1, 2]);
  const cats = Object.fromEntries(c.consultar<{ descricao: string; categoria: string }>('SELECT descricao, categoria FROM lancamentos').map(l => [l.descricao, l.categoria]));
  assert.equal(cats['IFOOD *RESTAURANTE SABOR'], 'Delivery');
  assert.equal(cats['UBER *TRIP'], 'Transporte');
  assert.equal(cats['PAG*JOSE123'], null);
  const conta = c.consultar<{ final: string; numero_hash: string }>('SELECT * FROM contas')[0];
  assert.equal(conta.final, '1234');
});

test('assinatura igual à do Python', () => {
  assert.equal(assinatura('PAG*JOSE123'), 'PAG JOSE');
  assert.equal(assinatura('IFOOD *RESTAURANTE SABOR 22'), 'IFOOD RESTAURANTE SABOR');
});

test('roteador com os caminhos da API', async () => {
  const { API } = await import('../src/api.ts');
  const api = new API(await Cofre.abrir(memoria(), SENHA));
  await api.importar(ofxXml(), 'nu.ofx');
  const p = api.obter('/api/painel') as any;
  assert.equal(p.lancamentos.length, 2);
  const id = p.lancamentos.find((l: any) => l.descricao === 'PAG*JOSE123').id;
  const r = await api.enviar(`/api/lancamentos/${id}/categoria`, { categoria: 'Mercado' }) as any;
  assert.equal(r.regra, 'PAG JOSE');
  await assert.rejects(api.enviar('/api/orcamento', { mes: '2026-12', meta: 0 }));
  assert.throws(() => api.obter('/api/nada'));
});
