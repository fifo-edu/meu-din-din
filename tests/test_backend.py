import http.client
import json
import threading

import pytest

from meu_din_din import ofx
from meu_din_din.cofre import Cofre, SenhaIncorreta
from meu_din_din.importador import importar_arquivo, importar_bytes
from meu_din_din.servidor import API, criar_servidor
from meu_din_din.vigia import Vigia

SENHA = "senha-de-teste-123"

# OFX 1.x em SGML, CHARSET 1252, tags sem fechamento (estilo dos bancos brasileiros).
OFX_SGML = """OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:USASCII
CHARSET:1252
COMPRESSION:NONE

<OFX>
<SIGNONMSGSRSV1><SONRS><STATUS><CODE>0<SEVERITY>INFO</STATUS>
<DTSERVER>20261130120000[-3:BRT]<LANGUAGE>POR
<FI><ORG>Banco Itaú<FID>341</FI></SONRS></SIGNONMSGSRSV1>
<BANKMSGSRSV1><STMTTRNRS><TRNUID>1<STATUS><CODE>0<SEVERITY>INFO</STATUS>
<STMTRS><CURDEF>BRL
<BANKACCTFROM><BANKID>0341<BRANCHID>1234<ACCTID>56789-0<ACCTTYPE>CHECKING</BANKACCTFROM>
<BANKTRANLIST><DTSTART>20261101<DTEND>20261130
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261110120000[-3:BRT]<TRNAMT>-1.950,00<FITID>A1<MEMO>ALUGUEL NOVEMBRO</STMTTRN>
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261115<TRNAMT>7800.00<FITID>A2<MEMO>SALÁRIO EMPRESA</STMTTRN>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261125<TRNAMT>-318,72<FITID>A3<MEMO>SUPERMERCADO BOM PREÇO</STMTTRN>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261126<TRNAMT>-10,00<FITID>A4<MEMO></STMTTRN>
</BANKTRANLIST>
<LEDGERBAL><BALAMT>8240,55<DTASOF>20261130</LEDGERBAL>
</STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>
""".encode("cp1252")

# OFX 2.x em XML, cartão de crédito, sem BANKID.
OFX_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<?OFX OFXHEADER="200" VERSION="211" SECURITY="NONE" OLDFILEUID="NONE" NEWFILEUID="NONE"?>
<OFX><SIGNONMSGSRSV1><SONRS><STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS>
<FI><ORG>NU PAGAMENTOS S.A.</ORG><FID>260</FID></FI></SONRS></SIGNONMSGSRSV1>
<CREDITCARDMSGSRSV1><CCSTMTTRNRS><CCSTMTRS><CURDEF>BRL</CURDEF>
<CCACCTFROM><ACCTID>5162********1234</ACCTID></CCACCTFROM>
<BANKTRANLIST>
<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20261128</DTPOSTED><TRNAMT>-62.90</TRNAMT><FITID>n1</FITID><MEMO>IFOOD *RESTAURANTE SABOR</MEMO></STMTTRN>
<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20261127</DTPOSTED><TRNAMT>-45.90</TRNAMT><FITID>n2</FITID><MEMO>PAG*JOSE123</MEMO></STMTTRN>
</BANKTRANLIST>
<LEDGERBAL><BALAMT>-3482.17</BALAMT><DTASOF>20261130</DTASOF></LEDGERBAL>
</CCSTMTRS></CCSTMTTRNRS></CREDITCARDMSGSRSV1></OFX>
"""

OFX_SEM_FITID = b"""OFXHEADER:100
CHARSET:1252

<OFX><SIGNONMSGSRSV1><SONRS><FI><ORG>COOPERATIVA ZETA<FID>999</FI></SONRS></SIGNONMSGSRSV1>
<BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>BRL
<BANKACCTFROM><ACCTID>111<ACCTTYPE>CHECKING</BANKACCTFROM><BANKTRANLIST>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261101<TRNAMT>-5,00<MEMO>CAFE</STMTTRN>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261101<TRNAMT>-5,00<MEMO>CAFE</STMTTRN>
</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>
"""


@pytest.fixture
def cofre(tmp_path):
    return Cofre(tmp_path / "cofre.mdd", SENHA)


# ---------- Leitor OFX ----------

def test_le_sgml_cp1252():
    arq = ofx.ler(OFX_SGML)
    assert arq.org == "Banco Itaú"
    ex = arq.extratos[0]
    assert ex.tipo_conta == "conta" and ex.codigo_banco == "0341"
    valores = [t.valor_centavos for t in ex.transacoes]
    assert valores == [-195000, 780000, -31872, -1000]
    assert ex.transacoes[1].descricao == "SALÁRIO EMPRESA"
    assert ex.transacoes[2].descricao == "SUPERMERCADO BOM PREÇO"
    assert ex.transacoes[3].fitid == "A4"  # MEMO vazio não engole o resto
    assert ex.saldo_centavos == 824055


def test_le_xml_cartao():
    arq = ofx.ler(OFX_XML)
    ex = arq.extratos[0]
    assert ex.tipo_conta == "cartao" and ex.numero_conta.endswith("1234")
    assert [t.fitid for t in ex.transacoes] == ["n1", "n2"]
    assert ex.saldo_centavos == -348217


@pytest.mark.parametrize("txt, cent", [("-1.234,56", -123456), ("1234.56", 123456),
                                       ("-45,9", -4590), ("+10", 1000), ("1,234.50", 123450)])
def test_valores(txt, cent):
    assert ofx.converter_valor(txt) == cent


def test_arquivo_invalido():
    with pytest.raises(ofx.OFXInvalido):
        ofx.ler(b"isto nao e um ofx")


# ---------- Cofre ----------

def test_cofre_cifrado_e_senha(tmp_path):
    c = Cofre(tmp_path / "c.mdd", SENHA)
    importar_bytes(c, OFX_SGML, "itau.ofx")
    bruto = (tmp_path / "c.mdd").read_bytes()
    assert b"ALUGUEL" not in bruto and b"56789" not in bruto
    assert Cofre(tmp_path / "c.mdd", SENHA).consultar("SELECT COUNT(*) n FROM lancamentos")[0]["n"] == 4
    with pytest.raises(SenhaIncorreta):
        Cofre(tmp_path / "c.mdd", "outra-senha-qualquer")


def test_cofre_detecta_alteracao(tmp_path):
    c = Cofre(tmp_path / "c.mdd", SENHA)
    c.salvar()
    dados = bytearray((tmp_path / "c.mdd").read_bytes())
    dados[-1] ^= 1
    (tmp_path / "c.mdd").write_bytes(bytes(dados))
    with pytest.raises(SenhaIncorreta):
        Cofre(tmp_path / "c.mdd", SENHA)


def test_numero_da_conta_nao_fica_inteiro(cofre):
    importar_bytes(cofre, OFX_SGML, "itau.ofx")
    conta = cofre.consultar("SELECT * FROM contas")[0]
    assert conta["final"] == "7890"
    assert "567890" not in json.dumps(conta)


# ---------- Importação ----------

def test_identifica_instituicoes(cofre):
    assert importar_bytes(cofre, OFX_SGML, "a.ofx").instituicoes == ("Itaú",)
    assert importar_bytes(cofre, OFX_XML, "b.ofx").instituicoes == ("Nubank",)


def test_reimportar_nao_duplica(cofre):
    r1 = importar_bytes(cofre, OFX_SGML, "a.ofx")
    r2 = importar_bytes(cofre, OFX_SGML, "a-copia.ofx")
    assert r1.novos == 4 and r2.situacao == "ja_importado"
    # Arquivo diferente com lançamentos sobrepostos:
    r3 = importar_bytes(cofre, OFX_SGML.replace(b"<DTEND>20261130", b"<DTEND>20261201"), "a2.ofx")
    assert r3.novos == 0 and r3.repetidos == 4


def test_sem_fitid_mantem_lancamentos_iguais_no_mesmo_dia(cofre):
    r = importar_bytes(cofre, OFX_SEM_FITID, "zeta.ofx")
    assert r.novos == 2


def test_aprende_instituicao_desconhecida(cofre):
    r = importar_bytes(cofre, OFX_SEM_FITID, "zeta.ofx")
    assert r.instituicoes[0].startswith("Instituição desconhecida")
    inst = [i for i in API(cofre).instituicoes() if not i["confirmada"]][0]
    API(cofre).nomear_instituicao(inst["id"], "Cooperativa Zeta")
    outro = OFX_SEM_FITID.replace(b"-5,00<MEMO>CAFE</STMTTRN>\n</BANK", b"-7,00<MEMO>PAO</STMTTRN>\n</BANK")
    assert importar_bytes(cofre, outro, "zeta-dez.ofx").instituicoes == ("Cooperativa Zeta",)


def test_arquivo_ruim_vai_para_erros(cofre, tmp_path):
    pasta = tmp_path / "importar"
    pasta.mkdir()
    (pasta / "ruim.ofx").write_bytes(b"lixo")
    r = importar_arquivo(cofre, pasta / "ruim.ofx")
    assert r.situacao == "erro"
    assert (pasta / "erros" / "ruim.ofx").exists()
    assert (pasta / "erros" / "ruim.ofx.motivo.txt").exists()


def test_vigia_espera_arquivo_estabilizar(cofre, tmp_path):
    pasta = tmp_path / "importar"
    v = Vigia(cofre, pasta)
    (pasta / "itau.ofx").write_bytes(OFX_SGML)
    assert v.varrer() == []          # primeira passada: só anota o tamanho
    r = v.varrer()                   # segunda: tamanho estável, importa
    assert r[0].novos == 4
    assert not (pasta / "itau.ofx").exists()
    assert list((pasta / "processados").rglob("itau.ofx"))


# ---------- API e servidor ----------

def test_resumo(cofre):
    importar_bytes(cofre, OFX_SGML, "a.ofx")
    importar_bytes(cofre, OFX_XML, "b.ofx")
    r = API(cofre).resumo("2026-11")
    assert r["entradas"] == 7800.0
    assert r["saidas"] == pytest.approx(1950 + 318.72 + 10 + 62.90 + 45.90)
    assert r["saldo_consolidado"] == pytest.approx(8240.55 - 3482.17)


@pytest.fixture
def servidor(cofre):
    importar_bytes(cofre, OFX_SGML, "a.ofx")
    srv = criar_servidor(API(cofre), porta=0)
    porta = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv, porta
    srv.shutdown()


def _pedir(porta, metodo, caminho, host=None, corpo=None, cab=None):
    c = http.client.HTTPConnection("127.0.0.1", porta, timeout=5)
    h = {"Host": host or f"127.0.0.1:{porta}", **(cab or {})}
    c.request(metodo, caminho, body=json.dumps(corpo) if corpo else None, headers=h)
    r = c.getresponse()
    return r.status, r.read(), dict(r.getheaders())


def test_servidor_api_e_seguranca(servidor):
    srv, porta = servidor
    st, corpo, cab = _pedir(porta, "GET", "/api/lancamentos?mes=2026-11")
    assert st == 200 and len(json.loads(corpo)) == 4
    assert "default-src 'self'" in cab["Content-Security-Policy"]
    assert _pedir(porta, "GET", "/api/contas", host="evil.example.com")[0] == 403
    assert _pedir(porta, "POST", "/api/instituicoes/1", corpo={"nome": "X"})[0] == 403
    st, corpo, _ = _pedir(porta, "POST", "/api/instituicoes/1", corpo={"nome": "Itaú PJ"},
                          cab={"X-MDD-Token": srv.token, "Content-Type": "application/json"})
    assert st == 200 and json.loads(corpo)["nome"] == "Itaú PJ"
    assert _pedir(porta, "GET", "/api/lancamentos?mes=xx")[0] == 400


def test_pagina_sem_fontes_externas_e_com_token(servidor):
    srv, porta = servidor
    st, corpo, _ = _pedir(porta, "GET", "/")
    html = corpo.decode()
    assert st == 200 and "fonts.googleapis.com" not in html
    assert srv.token in html
    st, corpo, cab = _pedir(porta, "GET", "/fontes/fontes.css")
    assert st == 200 and b"@font-face" in corpo
    assert _pedir(porta, "GET", "/fontes/../servidor.py")[0] == 404


def test_periodo_personalizado(cofre):
    importar_bytes(cofre, OFX_SGML, "a.ofx")
    api = API(cofre)
    assert len(api.lancamentos(de="2026-11-10", ate="2026-11-15")) == 2
    r = api.resumo(de="2026-11-20", ate="2026-11-30")
    assert r["saidas"] == pytest.approx(328.72) and r["entradas"] == 0
    with pytest.raises(ValueError):
        api.resumo(de="2026-11-30", ate="2026-11-01")
    with pytest.raises(ValueError):
        api.lancamentos(de="2026-13-01", ate="2026-13-02")


def test_orcamento(cofre):
    importar_bytes(cofre, OFX_SGML, "a.ofx")
    api = API(cofre)
    assert api.orcamento("2026-11")["meta"] is None
    cofre.conexao.execute("UPDATE lancamentos SET categoria='Moradia' WHERE descricao LIKE 'ALUGUEL%'")
    cofre.conexao.execute("UPDATE lancamentos SET categoria='Mercado' WHERE descricao LIKE 'SUPER%'")
    o = api.salvar_orcamento("2026-11", 1000, {"Mercado": 500})
    # Aluguel é fixo e fica fora; entram Mercado (318,72) e o sem categoria (10,00).
    assert o["gasto"] == pytest.approx(328.72)
    assert o["percentual"] == pytest.approx(32.9)
    assert o["categorias"]["Mercado"]["percentual"] == pytest.approx(63.7)
    with pytest.raises(ValueError):
        api.salvar_orcamento("2026-11", 0)


# ---------- Categorias, painel e contas fixas ----------

from meu_din_din import categorias


def _ofx_meses(linhas):
    """linhas: (AAAAMMDD, valor, memo). Gera um OFX de conta corrente do Itaú."""
    trn = "\n".join(f"<STMTTRN><TRNTYPE>X<DTPOSTED>{d}<TRNAMT>{v}<FITID>T{i}<MEMO>{m}</STMTTRN>"
                    for i, (d, v, m) in enumerate(linhas))
    return (f"OFXHEADER:100\nCHARSET:1252\n\n<OFX><SIGNONMSGSRSV1><SONRS><FI><ORG>Itau<FID>341</FI></SONRS>"
            f"</SIGNONMSGSRSV1><BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>BRL<BANKACCTFROM><BANKID>341"
            f"<ACCTID>1<ACCTTYPE>CHECKING</BANKACCTFROM><BANKTRANLIST>{trn}</BANKTRANLIST></STMTRS>"
            f"</STMTTRNRS></BANKMSGSRSV1></OFX>").encode("cp1252")


def test_categorias_padrao_na_importacao(cofre):
    importar_bytes(cofre, OFX_XML, "nu.ofx")
    cats = {l["descricao"]: l["categoria"] for l in API(cofre).lancamentos()}
    assert cats["IFOOD *RESTAURANTE SABOR"] == "Delivery"
    assert cats["PAG*JOSE123"] is None


def test_correcao_vira_regra(cofre):
    importar_bytes(cofre, OFX_XML, "nu.ofx")
    jose = [l for l in API(cofre).lancamentos() if l["descricao"] == "PAG*JOSE123"][0]
    r = API(cofre).corrigir_categoria(jose["id"], "Mercado")
    assert r["regra"] == "PAG JOSE"
    assert categorias.sugerir(cofre, "PAG*JOSE987", -1000) == "Mercado"


def test_painel_e_fixas(cofre):
    linhas = []
    for mes in ("09", "10", "11"):
        linhas += [(f"2026{mes}05", "7800", "SALARIO"), (f"2026{mes}10", "-1950", "ALUGUEL APTO"),
                   (f"2026{mes}12", "-45,90", "PADARIA DO ZE"), (f"2026{mes}15", "-45,90", "PADARIA DO ZE"),
                   (f"2026{mes}20", "-3000", "PAGAMENTO FATURA NUBANK")]
    importar_bytes(cofre, _ofx_meses(linhas), "itau.ofx")
    p = API(cofre).painel()
    assert p["meses"] == ["2026-09", "2026-10", "2026-11"]
    assert "Pagamento de fatura" not in p["categorias"]          # não conta como gasto
    assert p["categorias"]["Moradia"]["2026-11"] == 1950
    assert p["entradas"]["2026-10"] == 7800
    nomes = [f["nome"] for f in p["fixas"]]
    assert nomes == ["ALUGUEL APTO"]                               # padaria 2x/mês é hábito


def test_auditoria_lida_do_arquivo(cofre, tmp_path):
    (tmp_path / "auditoria_saidas.jsonl").write_text('{"evento":"enviado","finalidade":"x"}\n', encoding="utf-8")
    assert API(cofre, tmp_path).auditoria()[0]["evento"] == "enviado"


def test_ofertas_escolhidas_localmente(cofre):
    linhas = []
    for mes in ("10", "11"):
        linhas += [(f"2026{mes}05", "7800", "SALARIO"), (f"2026{mes}10", "-7500", "ALUGUEL APTO")]
        linhas += [(f"2026{mes}{d:02d}", "-90" if mes == "11" else "-40", "IFOOD *X") for d in range(11, 17)]
    importar_bytes(cofre, _ofx_meses(linhas), "itau.ofx")
    api = API(cofre)
    ids = [o["id"] for o in api.ofertas()]
    assert ids[0] == "reserva-cdi"                     # sobrou menos de 10%
    assert "cashback-delivery" in ids                 # delivery acima de R$ 400
    assert all(o["motivo"].endswith(".") for o in api.ofertas())
    assert "R$ 540,00" in [o for o in api.ofertas() if o["id"] == "cashback-delivery"][0]["motivo"]
    api.ocultar_oferta("reserva-cdi")
    assert "reserva-cdi" not in [o["id"] for o in api.ofertas()]
    with pytest.raises(ValueError):
        api.ocultar_oferta("../x")


def test_sessao_travada_abre_trava_e_encerra(tmp_path):
    from meu_din_din.servidor import Sessao
    arquivo = tmp_path / "cofre.mdd"
    aberto = {}

    def abrir(senha):
        try:
            c = Cofre(arquivo, senha)
        except SenhaIncorreta:
            raise ValueError("Senha incorreta.") from None
        aberto["c"] = c
        return API(c, tmp_path)

    def travar():
        aberto.pop("c").fechar()

    sessao = Sessao(abrir=abrir, ao_travar=travar, cofre_existe=arquivo.exists)
    srv = criar_servidor(sessao, 0)
    encerrado = threading.Event()
    sessao.encerrar = lambda: (srv.shutdown(), encerrado.set())
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    porta = srv.server_address[1]

    def pedir(metodo, caminho, corpo=None, token=srv.token):
        c = http.client.HTTPConnection("127.0.0.1", porta)
        cab = {"Host": f"127.0.0.1:{porta}", "Content-Type": "application/json"}
        if token:
            cab["X-MDD-Token"] = token
        c.request(metodo, caminho, json.dumps(corpo).encode() if corpo is not None else None, cab)
        r = c.getresponse()
        return r.status, r.read().decode()

    st, html = pedir("GET", "/")
    assert st == 200 and 'name="mdd-novo" content="1"' in html and "Crie uma senha" in html
    assert pedir("GET", "/api/painel")[0] == 423
    assert pedir("POST", "/api/abrir", {"senha": SENHA}, token="")[0] == 403   # sem token, nada
    assert pedir("POST", "/api/abrir", {"senha": SENHA})[0] == 200
    assert pedir("GET", "/api/contas")[0] == 200
    assert "mdd-novo" not in pedir("GET", "/")[1]   # aberto: entrega a tela principal
    assert pedir("POST", "/api/travar", {})[0] == 200 and "c" not in aberto
    assert pedir("GET", "/api/contas")[0] == 423
    assert 'content="0"' in pedir("GET", "/")[1]
    assert pedir("POST", "/api/abrir", {"senha": "outra-senha-qualquer"})[0] == 403
    assert pedir("POST", "/api/encerrar", {})[0] == 200
    assert encerrado.wait(5)
    srv.server_close()


def test_importar_pela_tela(tmp_path):
    import base64
    from pathlib import Path
    amostra = Path(__file__).resolve().parent.parent / "amostras" / "itau.ofx"
    c = Cofre(tmp_path / "cofre.mdd", SENHA)
    api = API(c, tmp_path, tmp_path / "Importar")
    assert api.pasta() == {"caminho": str(tmp_path / "Importar")}
    dados = base64.b64encode(amostra.read_bytes()).decode()
    r = api.importar("../../itau.ofx", dados)          # o nome não pode virar caminho
    assert r["situacao"] == "importado" and r["novos"] > 0 and r["arquivo"] == "itau.ofx"
    assert api.importar("itau.ofx", dados)["situacao"] == "ja_importado"
    assert api.importar("x.ofx", base64.b64encode(b"nada de ofx aqui").decode())["situacao"] == "erro"
    with pytest.raises(ValueError):
        api.importar("x.ofx", "%%%não é base64")
    assert API(c, tmp_path).pasta() == {"caminho": None}

    srv = criar_servidor(api, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    porta = srv.server_address[1]
    corpo = json.dumps({"nome": "Nubank.ofx", "dados": base64.b64encode(
        (amostra.parent / "Nubank_2026-12.ofx").read_bytes()).decode()}).encode()
    for token, esperado in (("", 403), (srv.token, 200)):
        h = http.client.HTTPConnection("127.0.0.1", porta)
        h.request("POST", "/api/importar", corpo, {"Host": f"127.0.0.1:{porta}", "X-MDD-Token": token,
                                                   "Content-Type": "application/json"})
        resp = h.getresponse()
        assert resp.status == esperado
        if esperado == 200:
            assert json.loads(resp.read())["novos"] > 0
    srv.shutdown(); srv.server_close()


def test_dividas_manual_e_cheque_especial(tmp_path):
    from pathlib import Path
    amostra = Path(__file__).resolve().parent.parent / "amostras" / "itau.ofx"
    c = Cofre(tmp_path / "cofre.mdd", SENHA)
    importar_bytes(c, amostra.read_bytes(), "itau.ofx")
    api = API(c, tmp_path)
    assert api.dividas() == []                                    # saldo positivo: sem cheque especial

    conta = c.consultar("SELECT id, saldo_data FROM contas WHERE tipo='conta'")[0]
    c.conexao.execute("UPDATE contas SET saldo_centavos=-84000 WHERE id=?", (conta["id"],))
    c.conexao.execute(
        "INSERT INTO lancamentos (conta_id, chave, data, valor_centavos, descricao) VALUES (?, 'x1', ?, -6890, ?)",
        (conta["id"], conta["saldo_data"], "JUROS CHEQUE ESPECIAL"))
    [ce] = api.dividas()
    assert ce["origem"] == "cheque_especial" and ce["saldo"] == 840 and ce["juros"] is None
    assert ce["encargos_30d"] == 68.9

    api.salvar_divida({"conta_id": conta["id"], "juros": 8.2})
    assert api.dividas()[0]["juros"] == 8.2

    lista = api.salvar_divida({"nome": "Empréstimo pessoal", "saldo": 6200, "juros": 3.9,
                               "parcela": 690, "pagas": 4, "total": 12})
    emp = next(d for d in lista if d["origem"] == "manual")
    assert emp["saldo"] == 6200 and emp["parcela"] == 690 and emp["total"] == 12

    api.salvar_divida({"id": emp["id"], "nome": "Empréstimo pessoal", "saldo": 5600, "juros": 3.9})
    assert next(d for d in api.dividas() if d["id"] == emp["id"])["saldo"] == 5600

    for ruim in ({"nome": "", "saldo": 1}, {"nome": "X", "saldo": -1}, {"nome": "X", "saldo": "10"},
                 {"nome": "X", "saldo": 1, "pagas": 5, "total": 3}, {"nome": "X", "saldo": 1, "juros": 500}):
        with pytest.raises(ValueError):
            api.salvar_divida(ruim)
    with pytest.raises(LookupError):
        api.apagar_divida(99999)
    assert [d["origem"] for d in api.apagar_divida(emp["id"])] == ["cheque_especial"]

    # o cofre reaberto guarda as dívidas
    api.salvar_divida({"nome": "Cartão parcelado", "saldo": 1200})
    c2 = Cofre(tmp_path / "cofre.mdd", SENHA)
    assert any(d["nome"] == "Cartão parcelado" for d in API(c2, tmp_path).dividas())


def test_dividas_por_canal_cartao_boleto_e_link(tmp_path):
    from datetime import date
    from pathlib import Path
    am = Path(__file__).resolve().parent.parent / "amostras"
    c = Cofre(tmp_path / "cofre.mdd", SENHA)
    for f in ("itau.ofx", "Nubank_2026-12.ofx"):
        importar_bytes(c, (am / f).read_bytes(), f)
    api = API(c, tmp_path)
    api._hoje = lambda: date(2026, 12, 20)
    cartao = c.consultar("SELECT id FROM contas WHERE tipo='cartao'")[0]["id"]
    c.conexao.execute("UPDATE contas SET saldo_centavos=-150000 WHERE id=?", (cartao,))
    c.conexao.execute("UPDATE lancamentos SET categoria='Outros' WHERE categoria='Pagamento de fatura'")
    [f] = [d for d in api.dividas() if d["origem"] == "cartao"]
    assert f["canal"] == "cartao" and f["classificacao"] == "em_dia" and not f["no_total"]   # sem vencimento: só aparece
    [f] = [d for d in api.salvar_divida({"conta_id": cartao, "vencimento": 10}) if d["origem"] == "cartao"]
    assert f["vencimento"] == "10" and f["classificacao"] == "atrasada" and f["no_total"]   # passou do dia 10 sem pagar
    [f] = [d for d in api.salvar_divida({"conta_id": cartao, "classificacao": "negociando"}) if d["origem"] == "cartao"]
    assert f["classificacao"] == "negociando" and f["vencimento"] == "10" and not f["classificacao_auto"]

    lista = api.salvar_divida({"nome": "Boleto da luz", "saldo": 230, "canal": "boleto", "vencimento": "2026-12-15"})
    [b] = [d for d in lista if d["canal"] == "boleto"]
    assert b["classificacao"] == "atrasada" and b["no_total"] and b["classificacao_auto"]
    with pytest.raises(ValueError):
        api.salvar_divida({"nome": "X", "saldo": 1, "canal": "foguete"})
    with pytest.raises(ValueError):
        api.salvar_divida({"conta_id": cartao, "classificacao": "talvez"})

    api.registrar_pagamento({"descricao": "Pizza", "pessoa": "Pedro", "valor": 50, "link": "?mdd=" + "a" * 32})
    [p] = [d for d in api.dividas() if d["canal"] == "pessoa"]
    assert p["nome"] == "Pedro · Pizza" and p["saldo"] == 50 and p["origem"] == "link"


def test_cofre_antigo_ganha_colunas(tmp_path):
    c = Cofre(tmp_path / "a.mdd", SENHA)
    c.conexao.executescript("DROP TABLE dividas; CREATE TABLE dividas (id INTEGER PRIMARY KEY, nome TEXT NOT NULL,"
                            " saldo_centavos INTEGER NOT NULL DEFAULT 0, juros_mes REAL, parcela_centavos INTEGER,"
                            " pagas INTEGER, total INTEGER, conta_id INTEGER UNIQUE, atualizado TEXT NOT NULL);"
                            "INSERT INTO dividas (nome, saldo_centavos, atualizado) VALUES ('Velha', 100, 'x');")
    c.fechar()
    api = API(Cofre(tmp_path / "a.mdd", SENHA), tmp_path)
    [d] = api.dividas()
    assert d["canal"] == "emprestimo" and d["classificacao"] == "em_dia"
