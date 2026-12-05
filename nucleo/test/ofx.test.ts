// Mesmos casos de tests/test_backend.py, para garantir que Python e TypeScript leem igual.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { ler, converterValor, OFXInvalido } from '../src/ofx.ts';

const cp1252 = (s: string) => Uint8Array.from([...s].map(c => {
  const mapa: Record<string, number> = { 'Á': 0xc1, 'Ç': 0xc7, 'ú': 0xfa };
  return mapa[c] ?? c.charCodeAt(0);
}));

const OFX_SGML = cp1252(`OFXHEADER:100
DATA:OFXSGML
VERSION:102
CHARSET:1252

<OFX>
<SIGNONMSGSRSV1><SONRS><STATUS><CODE>0<SEVERITY>INFO</STATUS>
<FI><ORG>Banco Itaú<FID>341</FI></SONRS></SIGNONMSGSRSV1>
<BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>BRL
<BANKACCTFROM><BANKID>0341<BRANCHID>1234<ACCTID>56789-0<ACCTTYPE>CHECKING</BANKACCTFROM>
<BANKTRANLIST>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261110120000[-3:BRT]<TRNAMT>-1.950,00<FITID>A1<MEMO>ALUGUEL NOVEMBRO</STMTTRN>
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261115<TRNAMT>7800.00<FITID>A2<MEMO>SALÁRIO EMPRESA</STMTTRN>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261125<TRNAMT>-318,72<FITID>A3<MEMO>SUPERMERCADO BOM PREÇO</STMTTRN>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261126<TRNAMT>-10,00<FITID>A4<MEMO></STMTTRN>
</BANKTRANLIST>
<LEDGERBAL><BALAMT>8240,55<DTASOF>20261130</LEDGERBAL>
</STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>
`);

const OFX_XML = new TextEncoder().encode(`<?xml version="1.0" encoding="UTF-8"?>
<?OFX OFXHEADER="200" VERSION="211"?>
<OFX><SIGNONMSGSRSV1><SONRS><FI><ORG>NU PAGAMENTOS S.A.</ORG><FID>260</FID></FI></SONRS></SIGNONMSGSRSV1>
<CREDITCARDMSGSRSV1><CCSTMTTRNRS><CCSTMTRS><CURDEF>BRL</CURDEF>
<CCACCTFROM><ACCTID>5162********1234</ACCTID></CCACCTFROM>
<BANKTRANLIST>
<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20261128</DTPOSTED><TRNAMT>-62.90</TRNAMT><FITID>n1</FITID><MEMO>IFOOD *RESTAURANTE SABOR</MEMO></STMTTRN>
<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20261127</DTPOSTED><TRNAMT>-45.90</TRNAMT><FITID>n2</FITID><MEMO>PAG*JOSE123</MEMO></STMTTRN>
</BANKTRANLIST>
<LEDGERBAL><BALAMT>-3482.17</BALAMT><DTASOF>20261130</DTASOF></LEDGERBAL>
</CCSTMTRS></CCSTMTTRNRS></CREDITCARDMSGSRSV1></OFX>`);

test('lê SGML em CHARSET 1252', () => {
  const arq = ler(OFX_SGML);
  assert.equal(arq.org, 'Banco Itaú');
  const ex = arq.extratos[0];
  assert.equal(ex.tipoConta, 'conta');
  assert.equal(ex.codigoBanco, '0341');
  assert.deepEqual(ex.transacoes.map(t => t.valorCentavos), [-195000, 780000, -31872, -1000]);
  assert.equal(ex.transacoes[1].descricao, 'SALÁRIO EMPRESA');
  assert.equal(ex.transacoes[2].descricao, 'SUPERMERCADO BOM PREÇO');
  assert.equal(ex.transacoes[3].fitid, 'A4');
  assert.equal(ex.transacoes[0].data, '2026-11-10');
  assert.equal(ex.saldoCentavos, 824055);
});

test('lê XML de cartão', () => {
  const ex = ler(OFX_XML).extratos[0];
  assert.equal(ex.tipoConta, 'cartao');
  assert.ok(ex.numeroConta.endsWith('1234'));
  assert.deepEqual(ex.transacoes.map(t => t.fitid), ['n1', 'n2']);
  assert.equal(ex.saldoCentavos, -348217);
});

test('valores em vários formatos', () => {
  for (const [txt, cent] of [['-1.234,56', -123456], ['1234.56', 123456], ['-45,9', -4590],
                             ['+10', 1000], ['1,234.50', 123450], ['0.005', 1]] as const) {
    assert.equal(converterValor(txt), cent, txt);
  }
});

test('arquivo inválido', () => {
  assert.throws(() => ler(new TextEncoder().encode('isto nao e um ofx')), OFXInvalido);
});
