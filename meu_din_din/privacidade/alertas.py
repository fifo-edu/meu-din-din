"""Alertas imediatos (preceito P9).

Qualquer tentativa de consulta que o usuário não pediu é bloqueada e gera um
alerta na hora, por e-mail e por WhatsApp. O alerta nunca leva dado pessoal:
só a finalidade, o motivo e a hora.

Os canais são independentes: se um falhar, o outro ainda é tentado, e a falha
fica no registro de auditoria. Uma falha de alerta nunca libera o envio.
"""

from __future__ import annotations

import json
import smtplib
import ssl
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Protocol


@dataclass(frozen=True)
class Alerta:
    finalidade: str
    motivo: str
    quando: str = ""

    def texto(self) -> str:
        quando = self.quando or datetime.now(timezone.utc).isoformat(timespec="seconds")
        return (
            "Minha Bufunfa: consulta não pedida bloqueada.\n"
            f"Finalidade: {self.finalidade}\n"
            f"Motivo: {self.motivo}\n"
            f"Quando: {quando}\n"
            "Nenhum dado saiu do computador. Confira o registro de auditoria."
        )


class CanalAlerta(Protocol):
    nome: str

    def enviar(self, alerta: Alerta) -> None: ...


class CanalEmail:
    """E-mail via SMTP com TLS (biblioteca padrão)."""

    nome = "email"

    def __init__(self, servidor: str, porta: int, usuario: str, senha: str,
                 remetente: str, destinatario: str):
        self.servidor, self.porta = servidor, porta
        self.usuario, self.senha = usuario, senha
        self.remetente, self.destinatario = remetente, destinatario

    def enviar(self, alerta: Alerta) -> None:
        msg = EmailMessage()
        msg["Subject"] = "Minha Bufunfa: consulta não pedida bloqueada"
        msg["From"] = self.remetente
        msg["To"] = self.destinatario
        msg.set_content(alerta.texto())
        contexto = ssl.create_default_context()
        with smtplib.SMTP_SSL(self.servidor, self.porta, context=contexto, timeout=15) as s:
            s.login(self.usuario, self.senha)
            s.send_message(msg)


class CanalWhatsApp:
    """WhatsApp via WhatsApp Cloud API (Meta).

    Mensagens iniciadas pela empresa exigem um modelo (template) aprovado pela
    Meta. O modelo deve ter uma variável no corpo, que recebe o texto do alerta.
    """

    nome = "whatsapp"

    def __init__(self, token: str, id_numero_remetente: str, numero_destino: str,
                 modelo: str = "alerta_seguranca", idioma: str = "pt_BR",
                 versao_api: str = "v21.0"):
        self.token = token
        self.url = f"https://graph.facebook.com/{versao_api}/{id_numero_remetente}/messages"
        self.numero_destino = numero_destino
        self.modelo, self.idioma = modelo, idioma

    def enviar(self, alerta: Alerta) -> None:
        corpo = {
            "messaging_product": "whatsapp",
            "to": self.numero_destino,
            "type": "template",
            "template": {
                "name": self.modelo,
                "language": {"code": self.idioma},
                "components": [{
                    "type": "body",
                    "parameters": [{"type": "text", "text": alerta.texto().replace("\n", " | ")}],
                }],
            },
        }
        pedido = urllib.request.Request(
            self.url,
            data=json.dumps(corpo).encode(),
            headers={"Authorization": f"Bearer {self.token}",
                     "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(pedido, timeout=15) as r:
            if r.status >= 300:
                raise RuntimeError(f"WhatsApp respondeu {r.status}")


class Alertador:
    def __init__(self, canais: list[CanalAlerta] | None = None):
        self.canais = list(canais or [])

    def disparar(self, alerta: Alerta) -> dict[str, str]:
        """Tenta todos os canais. Retorna o resultado de cada um."""
        resultado: dict[str, str] = {}
        if not self.canais:
            return {"nenhum_canal": "sem canais de alerta configurados"}
        for canal in self.canais:
            try:
                canal.enviar(alerta)
                resultado[canal.nome] = "ok"
            except Exception as erro:  # noqa: BLE001 - um canal não derruba o outro
                resultado[canal.nome] = f"falhou: {type(erro).__name__}: {erro}"
        return resultado
