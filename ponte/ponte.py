"""Servidor mínimo da Big Service para o link de pagamento da Minha Bufunfa.

Faz só duas coisas e não guarda dado pessoal nem dinheiro:

1. Conexão da conta Mercado Pago (OAuth). O segredo da aplicação não pode ficar
   dentro do programa, então a troca "código -> token" acontece aqui. O token fica
   na memória por no máximo 10 minutos, é entregue uma única vez ao programa que
   começou a conexão (que conhece o "estado" aleatório) e é apagado.
2. Aviso de pago. Guarda apenas: código aleatório, hash da chave de quem cobrou,
   status ("aberta"/"paga") e a data. Sem nome, valor, CPF, descrição ou link.
   Avisos com mais de 90 dias são apagados.

Também não registra endereços completos nos logs (o "estado" e os códigos ficam de fora).

Configuração por variáveis de ambiente:
  MP_CLIENT_ID, MP_CLIENT_SECRET   credenciais da aplicação da Big Service no Mercado Pago
  PONTE_URL                        endereço público deste servidor (https://...)
  PONTE_BANCO                      arquivo SQLite dos avisos (padrão: avisos.db)
  PORT                             porta (padrão 8080)
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

AUTORIZAR = "https://auth.mercadopago.com/authorization"
TOKEN_MP = "https://api.mercadopago.com/oauth/token"
VALIDADE_CONEXAO_S = 600
DIAS_AVISO = 90
MAX_CORPO = 4096
_HEX = re.compile(r"[0-9a-f]{32,64}")


def _trocar_no_mp(campos: dict) -> dict:
    pedido = urllib.request.Request(TOKEN_MP, data=json.dumps(campos).encode(), method="POST", headers={
        "Content-Type": "application/json", "Accept": "application/json"})
    with urllib.request.urlopen(pedido, timeout=20, context=ssl.create_default_context()) as r:
        return json.loads(r.read(64 * 1024))


class Ponte:
    def __init__(self, client_id: str, client_secret: str, url_publica: str, banco: str = "avisos.db",
                 trocar=_trocar_no_mp):
        self.client_id, self.client_secret = client_id, client_secret
        self.url = url_publica.rstrip("/")
        self._trocar = trocar
        self._conexoes: dict[str, tuple[float, dict]] = {}
        self._trava = threading.Lock()
        self.db = sqlite3.connect(banco, check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS avisos (codigo TEXT PRIMARY KEY, chave_hash TEXT NOT NULL,"
                        " status TEXT NOT NULL DEFAULT 'aberta', criado TEXT NOT NULL)")
        self.db.commit()

    @property
    def retorno(self) -> str:
        return self.url + "/mp/retorno"

    # ---- conexão da conta ----
    def endereco_autorizacao(self, estado: str) -> str:
        return AUTORIZAR + "?" + urllib.parse.urlencode({
            "client_id": self.client_id, "response_type": "code", "platform_id": "mp",
            "state": estado, "redirect_uri": self.retorno})

    def receber_codigo(self, codigo: str, estado: str) -> None:
        t = self._trocar({"client_id": self.client_id, "client_secret": self.client_secret,
                          "grant_type": "authorization_code", "code": codigo, "redirect_uri": self.retorno})
        with self._trava:
            self._limpar()
            self._conexoes[estado] = (time.monotonic(), _so_tokens(t))

    def entregar_token(self, estado: str) -> dict | None:
        with self._trava:
            self._limpar()
            item = self._conexoes.pop(estado, None)
        return item[1] if item else None

    def renovar(self, refresh_token: str) -> dict:
        return _so_tokens(self._trocar({"client_id": self.client_id, "client_secret": self.client_secret,
                                        "grant_type": "refresh_token", "refresh_token": refresh_token}))

    def _limpar(self) -> None:
        agora = time.monotonic()
        for k in [k for k, (t, _) in self._conexoes.items() if agora - t > VALIDADE_CONEXAO_S]:
            del self._conexoes[k]

    # ---- avisos ----
    def criar_aviso(self, codigo: str, chave_hash: str) -> bool:
        with self._trava:
            self._apagar_velhos()
            try:
                self.db.execute("INSERT INTO avisos (codigo, chave_hash, criado) VALUES (?, ?, ?)",
                                (codigo, chave_hash, datetime.now(timezone.utc).date().isoformat()))
            except sqlite3.IntegrityError:
                return False
            self.db.commit()
            return True

    def marcar_paga(self, codigo: str, chave: str) -> bool:
        with self._trava:
            linha = self.db.execute("SELECT chave_hash FROM avisos WHERE codigo=?", (codigo,)).fetchone()
            if not linha or not secrets.compare_digest(linha[0], hashlib.sha256(chave.encode()).hexdigest()):
                return False
            self.db.execute("UPDATE avisos SET status='paga' WHERE codigo=?", (codigo,))
            self.db.commit()
            return True

    def status(self, codigo: str) -> str | None:
        with self._trava:
            linha = self.db.execute("SELECT status FROM avisos WHERE codigo=?", (codigo,)).fetchone()
        return linha[0] if linha else None

    def _apagar_velhos(self) -> None:
        limite = (datetime.now(timezone.utc) - timedelta(days=DIAS_AVISO)).date().isoformat()
        self.db.execute("DELETE FROM avisos WHERE criado < ?", (limite,))


def _so_tokens(t: dict) -> dict:
    if not t.get("access_token"):
        raise ValueError("o Mercado Pago não devolveu token")
    return {k: t.get(k) for k in ("access_token", "refresh_token", "expires_in")}


PAGINA = """<!DOCTYPE html><html lang="pt-BR"><meta charset="utf-8"><title>Minha Bufunfa</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<body style="font-family:system-ui,sans-serif;max-width:32rem;margin:4rem auto;padding:0 1rem;color:#1d2b24">
<h1 style="font-size:1.4rem">{titulo}</h1><p>{texto}</p></body></html>"""


def criar_servidor(ponte: Ponte, porta: int = 8080) -> ThreadingHTTPServer:
    class Manipulador(BaseHTTPRequestHandler):
        server_version = "ponte"
        sys_version = ""

        def log_message(self, formato, *args):   # sem códigos nem "estado" nos logs
            caminho = re.sub(r"/[0-9a-f]{16,}", "/…", urllib.parse.urlparse(self.path).path)
            print(f"{self.command} {caminho} {args[1] if len(args) > 1 else ''}", flush=True)

        def _responder(self, status, corpo: bytes, tipo="application/json", extra=None):
            self.send_response(status)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(corpo)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(corpo)

        def _json(self, dados, status=HTTPStatus.OK):
            self._responder(status, json.dumps(dados).encode())

        def _pagina(self, titulo, texto, status=HTTPStatus.OK):
            self._responder(status, PAGINA.format(titulo=titulo, texto=texto).encode(), "text/html; charset=utf-8",
                            {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
            if u.path == "/saude":
                self._json({"ok": True})
            elif u.path == "/mp/conectar" and _HEX.fullmatch(q.get("estado", "")):
                self._responder(HTTPStatus.FOUND, b"", "text/plain",
                                {"Location": ponte.endereco_autorizacao(q["estado"])})
            elif u.path == "/mp/retorno":
                estado, codigo = q.get("state", ""), q.get("code", "")
                if not _HEX.fullmatch(estado) or not codigo or len(codigo) > 200:
                    self._pagina("Não deu certo", "A autorização foi cancelada ou expirou. Volte à Minha Bufunfa"
                                 " e tente conectar de novo.", HTTPStatus.BAD_REQUEST)
                    return
                try:
                    ponte.receber_codigo(codigo, estado)
                except Exception:
                    self._pagina("Não deu certo", "O Mercado Pago não confirmou a autorização. Tente de novo.",
                                 HTTPStatus.BAD_GATEWAY)
                    return
                self._pagina("Conta conectada", "Pode fechar esta página e voltar à Minha Bufunfa.")
            elif (m := re.fullmatch(r"/avisos/([0-9a-f]{32})", u.path)):
                st = ponte.status(m.group(1))
                self._json({"status": st} if st else {"erro": "não encontrado"},
                           HTTPStatus.OK if st else HTTPStatus.NOT_FOUND)
            else:
                self._json({"erro": "não encontrado"}, HTTPStatus.NOT_FOUND)

        def do_POST(self):
            tamanho = int(self.headers.get("Content-Length", 0) or 0)
            if tamanho > MAX_CORPO:
                self._json({"erro": "grande demais"}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
                return
            try:
                corpo = json.loads(self.rfile.read(tamanho) or b"{}")
                if not isinstance(corpo, dict):
                    raise ValueError
            except ValueError:
                self._json({"erro": "JSON inválido"}, HTTPStatus.BAD_REQUEST)
                return
            caminho = urllib.parse.urlparse(self.path).path
            if caminho == "/mp/token":
                estado = str(corpo.get("estado", ""))
                t = ponte.entregar_token(estado) if _HEX.fullmatch(estado) else None
                self._json(t or {"pronto": False})
            elif caminho == "/mp/renovar":
                rt = str(corpo.get("refresh_token", ""))
                if not 10 <= len(rt) <= 300:
                    self._json({"erro": "token inválido"}, HTTPStatus.BAD_REQUEST)
                    return
                try:
                    self._json(ponte.renovar(rt))
                except Exception:
                    self._json({"erro": "o Mercado Pago recusou a renovação"}, HTTPStatus.BAD_GATEWAY)
            elif caminho == "/avisos":
                codigo, ch = str(corpo.get("codigo", "")), str(corpo.get("chave_hash", ""))
                if not re.fullmatch(r"[0-9a-f]{32}", codigo) or not re.fullmatch(r"[0-9a-f]{64}", ch):
                    self._json({"erro": "dados inválidos"}, HTTPStatus.BAD_REQUEST)
                elif ponte.criar_aviso(codigo, ch):
                    self._json({"ok": True}, HTTPStatus.CREATED)
                else:
                    self._json({"erro": "já existe"}, HTTPStatus.CONFLICT)
            elif (m := re.fullmatch(r"/avisos/([0-9a-f]{32})/paga", caminho)):
                if ponte.marcar_paga(m.group(1), str(corpo.get("chave", ""))):
                    self._json({"ok": True})
                else:
                    self._json({"erro": "não autorizado"}, HTTPStatus.FORBIDDEN)
            else:
                self._json({"erro": "não encontrado"}, HTTPStatus.NOT_FOUND)

    return ThreadingHTTPServer(("0.0.0.0", porta), Manipulador)


def main() -> None:
    p = Ponte(os.environ["MP_CLIENT_ID"], os.environ["MP_CLIENT_SECRET"], os.environ["PONTE_URL"],
              os.environ.get("PONTE_BANCO", "avisos.db"))
    srv = criar_servidor(p, int(os.environ.get("PORT", "8080")))
    print(f"ponte ouvindo na porta {srv.server_address[1]}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
