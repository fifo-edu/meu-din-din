"""Link de pagamento pelo Mercado Pago da própria pessoa.

- O dinheiro vai direto de quem paga para a conta Mercado Pago de quem cobra:
  a Big Service não recebe, não repassa e não guarda valores.
- O token de acesso fica dentro do cofre cifrado e só é enviado ao próprio
  Mercado Pago (api.mercadopago.com), por HTTPS com certificado verificado (P8).
- Cada chamada vai para o registro de saídas com a finalidade "cobranca_link" (P6),
  dizendo o que foi enviado. Nada é consultado sem uma cobrança aberta (P9).
"""

from __future__ import annotations

import json
import re
import ssl
import urllib.error
import urllib.request
from collections.abc import Callable

FINALIDADE = "cobranca_link"
# Endereço do servidor mínimo da Big Service. Vazio até ele ir ao ar (MDD_PONTE substitui, para testes).
PONTE_PADRAO = ""
BASE = "https://api.mercadopago.com"
MAX_BYTES = 256 * 1024
_TOKEN = re.compile(r"(APP_USR|TEST)-[A-Za-z0-9-]{20,200}")


class ErroGateway(Exception):
    pass


def token_valido(token: str) -> bool:
    return bool(_TOKEN.fullmatch(token or ""))


def _requisitar(metodo: str, url: str, token: str, corpo: dict | None = None) -> dict:
    if not url.startswith(BASE + "/"):
        raise ValueError("só o Mercado Pago")
    dados = None if corpo is None else json.dumps(corpo).encode()
    pedido = urllib.request.Request(url, data=dados, method=metodo, headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json",
        "Accept": "application/json", "User-Agent": "MeuDinDin"})
    try:
        with urllib.request.urlopen(pedido, timeout=20, context=ssl.create_default_context()) as r:
            bruto = r.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise ErroGateway("o Mercado Pago recusou o acesso: conecte a conta de novo") from e
        raise ErroGateway(f"o Mercado Pago respondeu {e.code}") from e
    except OSError as e:
        raise ErroGateway("sem conexão com o Mercado Pago agora") from e
    if len(bruto) > MAX_BYTES:
        raise ErroGateway("resposta grande demais")
    return json.loads(bruto)


class MercadoPago:
    def __init__(self, token: str, requisitar: Callable[..., dict] = _requisitar, auditoria=None):
        self.token, self._req, self.auditoria = token, requisitar, auditoria

    def _chamar(self, metodo: str, caminho: str, enviado: str, corpo: dict | None = None) -> dict:
        url = BASE + caminho
        try:
            resposta = self._req(metodo, url, self.token, corpo)
        except Exception as e:
            self._registrar("falhou", caminho, enviado, type(e).__name__)
            raise
        self._registrar("enviado", caminho, enviado)
        return resposta

    def _registrar(self, evento: str, caminho: str, enviado: str, motivo: str | None = None) -> None:
        if self.auditoria is not None:
            self.auditoria.registrar(evento, FINALIDADE, {"endereco": BASE + caminho.split("?")[0],
                                                          "dados_enviados": enviado}, motivo=motivo)

    def conta(self) -> dict:
        r = self._chamar("GET", "/users/me", "nenhum (só o token)")
        return {"id": str(r.get("id", "")), "apelido": str(r.get("nickname") or r.get("email") or "")[:80]}

    def criar_link(self, valor_centavos: int, descricao: str, codigo: str) -> dict:
        corpo = {
            "items": [{"title": descricao, "quantity": 1, "currency_id": "BRL",
                       "unit_price": round(valor_centavos / 100, 2)}],
            "external_reference": codigo,
        }
        r = self._chamar("POST", "/checkout/preferences", "valor, descrição e código aleatório da cobrança", corpo)
        link = str(r.get("init_point", ""))
        if not link.startswith("https://"):
            raise ErroGateway("o Mercado Pago não devolveu o link")
        return {"id": str(r.get("id", "")), "link": link}

    def consultar(self, codigo: str) -> dict | None:
        """Pagamento aprovado com esse código, ou None se ainda não pagaram."""
        r = self._chamar("GET", f"/v1/payments/search?external_reference={codigo}&sort=date_created"
                                "&criteria=desc", "código aleatório da cobrança")
        for p in r.get("results") or []:
            if p.get("status") == "approved" and p.get("external_reference") == codigo:
                return {"pagamento_id": str(p.get("id", "")),
                        "valor_centavos": round(float(p.get("transaction_amount") or 0) * 100),
                        "pago_em": str(p.get("date_approved") or "")[:25],
                        "forma": "Pix" if p.get("payment_method_id") == "pix" else "cartão"
                        if p.get("payment_type_id") in ("credit_card", "debit_card") else
                        str(p.get("payment_type_id") or "")}
        return None


# ---- Servidor mínimo da Big Service ("ponte") ----
# Só faz duas coisas, sem guardar dado pessoal:
#  1. conexão da conta: troca o código de autorização do Mercado Pago pelo token
#     (precisa do segredo da aplicação, que não pode ficar no programa) e entrega
#     o token uma única vez ao programa que começou a conexão;
#  2. aviso de pago: guarda código aleatório -> "aberta"/"paga", para o programa
#     de quem pagou dar baixa sozinho. Sem nome, valor, CPF ou descrição.

def _requisitar_ponte(metodo: str, url: str, corpo: dict | None = None) -> dict:
    if not url.startswith("https://") and not url.startswith("http://127.0.0.1"):
        raise ValueError("só HTTPS")
    dados = None if corpo is None else json.dumps(corpo).encode()
    pedido = urllib.request.Request(url, data=dados, method=metodo, headers={
        "Content-Type": "application/json", "Accept": "application/json", "User-Agent": "MeuDinDin"})
    try:
        with urllib.request.urlopen(pedido, timeout=20, context=ssl.create_default_context()) as r:
            bruto = r.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {"status": "desconhecida"}
        raise ErroGateway(f"o servidor de aviso respondeu {e.code}") from e
    except OSError as e:
        raise ErroGateway("sem conexão com o servidor de aviso agora") from e
    return json.loads(bruto[:MAX_BYTES] or b"{}")


class Ponte:
    def __init__(self, url: str, requisitar: Callable[..., dict] = _requisitar_ponte, auditoria=None):
        self.url = url.rstrip("/")
        self._req, self.auditoria = requisitar, auditoria

    def _chamar(self, metodo: str, caminho: str, enviado: str, corpo: dict | None = None) -> dict:
        try:
            r = self._req(metodo, self.url + caminho, corpo)
        except Exception as e:
            self._registrar("falhou", caminho, enviado, type(e).__name__)
            raise
        self._registrar("enviado", caminho, enviado)
        return r

    def _registrar(self, evento, caminho, enviado, motivo=None):
        if self.auditoria is not None:
            self.auditoria.registrar(evento, FINALIDADE, {"endereco": self.url + re.sub(r"/[0-9a-f]{16,}", "/…", caminho),
                                                          "dados_enviados": enviado}, motivo=motivo)

    def endereco_conexao(self, estado: str) -> str:
        return f"{self.url}/mp/conectar?estado={estado}"

    def buscar_token(self, estado: str) -> dict | None:
        r = self._chamar("POST", "/mp/token", "código aleatório da conexão", {"estado": estado})
        return r if r.get("access_token") else None

    def renovar(self, renovacao: str) -> dict:
        return self._chamar("POST", "/mp/renovar", "token de renovação", {"refresh_token": renovacao})

    def criar_aviso(self, codigo: str, chave_hash: str) -> None:
        self._chamar("POST", "/avisos", "código aleatório da cobrança", {"codigo": codigo, "chave_hash": chave_hash})

    def marcar_paga(self, codigo: str, chave: str) -> None:
        self._chamar("POST", f"/avisos/{codigo}/paga", "código aleatório da cobrança", {"chave": chave})

    def status(self, codigo: str) -> str:
        return str(self._chamar("GET", f"/avisos/{codigo}", "código aleatório da cobrança").get("status", ""))


_CODIGO_LINK = re.compile(r"[?&]mdd=([0-9a-f]{32})\b")


def codigo_do_link(link: str) -> str | None:
    m = _CODIGO_LINK.search(link or "")
    return m.group(1) if m else None
