"""Link de pagamento: dois usuários (quem cobra e quem paga), um Mercado Pago falso e a ponte de verdade."""

import http.client
import json
import threading
from urllib.parse import parse_qs, urlparse

import pytest

from meu_din_din import cobranca
from meu_din_din.cofre import Cofre
from meu_din_din.importador import importar_bytes
from meu_din_din.servidor import API
from ponte.ponte import Ponte, criar_servidor

SENHA = "senha-de-teste-123"
TOKEN = "APP_USR-1234567890-abcdefghijklmnopqrstuvwxyz"


class MPFalso:
    """Faz o papel da API do Mercado Pago de quem cobra."""

    def __init__(self):
        self.preferencias, self.pagos, self.chamadas = {}, {}, []

    def __call__(self, metodo, url, token, corpo=None):
        self.chamadas.append((metodo, url, token))
        assert token == TOKEN
        u = urlparse(url)
        if u.path == "/users/me":
            return {"id": 99, "nickname": "PEDRO"}
        if u.path == "/checkout/preferences":
            pid = f"pref{len(self.preferencias)}"
            self.preferencias[pid] = corpo
            return {"id": pid, "init_point": f"https://www.mercadopago.com.br/checkout/v1/redirect?pref_id={pid}"}
        if u.path == "/v1/payments/search":
            ref = parse_qs(u.query)["external_reference"][0]
            return {"results": [self.pagos[ref]] if ref in self.pagos else []}
        raise AssertionError(url)

    def pagar(self, codigo, valor, metodo="pix"):
        self.pagos[codigo] = {"id": 1, "status": "approved", "external_reference": codigo,
                              "transaction_amount": valor, "date_approved": "2026-12-06T10:00:00.000-03:00",
                              "payment_method_id": metodo, "payment_type_id": "bank_transfer"}


@pytest.fixture
def ponte(tmp_path):
    trocas = []

    def trocar(campos):
        trocas.append(campos)
        assert campos["client_secret"] == "segredo-app"
        return {"access_token": TOKEN, "refresh_token": "TG-renova-123456", "expires_in": 15552000, "user_id": 99}

    p = Ponte("app123", "segredo-app", "http://127.0.0.1:0", str(tmp_path / "avisos.db"), trocar)
    srv = criar_servidor(p, 0)
    p.url = f"http://127.0.0.1:{srv.server_address[1]}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield p, trocas
    srv.shutdown()


def _get(url):
    u = urlparse(url)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=5)
    c.request("GET", u.path + ("?" + u.query if u.query else ""))
    r = c.getresponse()
    return r.status, r.getheader("Location"), r.read()


def test_dois_usuarios_baixa_automatica(tmp_path, ponte):
    p, trocas = ponte
    mp = MPFalso()
    pedro = API(Cofre(tmp_path / "pedro.mdd", SENHA), tmp_path / "pedro", ponte_url=p.url, requisitar_mp=mp)
    eu = API(Cofre(tmp_path / "eu.mdd", SENHA), tmp_path / "eu", ponte_url=p.url)

    # Pedro conecta a conta: navegador vai à ponte, que manda ao Mercado Pago
    url = pedro.mp_conectar()["url"]
    st, destino, _ = _get(url)
    assert st == 302 and destino.startswith("https://auth.mercadopago.com/authorization?")
    q = parse_qs(urlparse(destino).query)
    assert q["client_id"] == ["app123"] and "client_secret" not in destino
    assert pedro.mp_concluir()["conectado"] is None       # ainda não autorizou
    # Mercado Pago devolve o navegador para a ponte com o código
    st, _, html = _get(f"{p.url}/mp/retorno?code=TG-abc&state={q['state'][0]}")
    assert st == 200 and "Conta conectada".encode() in html
    r = pedro.mp_concluir()
    assert r["conectado"]["conta"] == "PEDRO" and trocas[0]["code"] == "TG-abc"
    assert p.entregar_token(q["state"][0]) is None        # entregue uma vez só

    # Pedro cobra R$ 50
    r = pedro.criar_cobranca({"descricao": "Pizza de sexta", "valor": 50, "pessoa": "Carlos"})
    c = r["itens"][0]
    assert c["pessoa"] == "Carlos" and "Carlos" not in json.dumps(mp.preferencias)
    assert c["status"] == "aberta" and c["link"].startswith("https://www.mercadopago.com.br/")
    codigo = cobranca.codigo_do_link(c["link"])
    pref = list(mp.preferencias.values())[0]
    assert pref["external_reference"] == codigo and pref["items"][0]["unit_price"] == 50.0
    assert p.status(codigo) == "aberta"
    linha = p.db.execute("SELECT * FROM avisos").fetchone()
    assert len(linha) == 4 and "Pizza" not in json.dumps(linha)

    # Eu guardo o link que recebi
    eu.registrar_pagamento({"descricao": "Pizza com o Pedro", "valor": 50, "link": c["link"]})
    assert eu.verificar_cobrancas()["itens"][0]["status"] == "aberta"

    # Pago por Pix: Pedro vê pela conta dele; eu vejo pelo aviso
    mp.pagar(codigo, 50.0)
    r = pedro.verificar_cobrancas()
    assert r["itens"][0]["status"] == "paga" and r["itens"][0]["forma"] == "Pix"
    assert p.status(codigo) == "paga"
    r = eu.verificar_cobrancas()
    assert r["itens"][0]["status"] == "paga" and r["itens"][0]["forma"] == "aviso"

    # Tudo foi para o registro de saídas, sem o token
    reg = (tmp_path / "pedro" / "auditoria_saidas.jsonl").read_text(encoding="utf-8")
    assert "cobranca_link" in reg and TOKEN not in reg and codigo not in reg


def test_ninguem_marca_como_paga_sem_a_chave(ponte):
    p, _ = ponte
    assert p.criar_aviso("a" * 32, "0" * 64)
    assert not p.criar_aviso("a" * 32, "1" * 64)
    assert not p.marcar_paga("a" * 32, "chute")
    assert p.status("a" * 32) == "aberta"


def test_baixa_pelo_extrato_sem_ponte(tmp_path):
    from tests.test_backend import OFX_SGML
    api = API(Cofre(tmp_path / "c.mdd", SENHA), tmp_path)
    ofxb = OFX_SGML.replace(b"SUPERMERCADO BOM PRE\xc7O", b"PIX MERCADO PAGO PEDRO")
    api.registrar_pagamento({"descricao": "Pedro", "valor": 318.72, "link": "https://x/?pref_id=1&mdd=" + "b" * 32})
    api.cofre.conexao.execute("UPDATE cobrancas SET criada='2026-11-01T00:00:00'")
    importar_bytes(api.cofre, ofxb, "a.ofx")
    r = api.verificar_cobrancas()
    assert r["itens"][0]["status"] == "paga" and r["itens"][0]["forma"] == "extrato"


def test_validacoes(tmp_path):
    api = API(Cofre(tmp_path / "c.mdd", SENHA), tmp_path)
    assert api.cobrancas()["disponivel"] is False
    with pytest.raises(LookupError):
        api.mp_conectar()
    with pytest.raises(ValueError):
        api.registrar_pagamento({"descricao": "x", "valor": 10, "link": "https://golpe.example/pague"})
    with pytest.raises(ValueError):
        api.registrar_pagamento({"descricao": "", "valor": 10, "link": "?mdd=" + "c" * 32})
    with pytest.raises(ValueError):
        api.registrar_pagamento({"descricao": "ok", "valor": -1, "link": "?mdd=" + "c" * 32})
    r = api.registrar_pagamento({"descricao": "ok", "valor": 10, "link": "?mdd=" + "c" * 32})
    cid = r["itens"][0]["id"]
    assert api.confirmar_cobranca(cid)["itens"][0]["forma"] == "manual"
    with pytest.raises(LookupError):
        api.cancelar_cobranca(cid)
