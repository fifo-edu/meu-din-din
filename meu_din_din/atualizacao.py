"""Aviso de nova versão, dentro dos preceitos.

- Só lê um arquivo público (versao.json) com o número da última versão e os links.
  Nada do usuário é enviado: nem versão do cofre, nem identificador, nem dado financeiro (P2).
- Só HTTPS com certificado verificado (P8). Cada consulta vai para o registro de saídas (P6).
- É uma finalidade que o usuário controla: o interruptor "Procurar atualizações" desliga tudo (P9).
- Não baixa nem instala nada: só mostra o aviso com o link.
"""

from __future__ import annotations

import json
import logging
import platform
import re
import ssl
import sys
import threading
import urllib.request
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .privacidade.auditoria import RegistroAuditoria

URL_PADRAO = "https://github.com/fifo-edu/meu-din-din-versoes/releases/latest/download/versao.json"
FINALIDADE = "verificar_atualizacao"
INTERVALO_S = 24 * 3600
MAX_BYTES = 64 * 1024
_VERSAO = re.compile(r"\d{1,4}(\.\d{1,4}){1,3}")


def _tupla(v: str) -> tuple[int, ...]:
    return tuple(int(p) for p in v.split("."))


def sistema_atual() -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos-apple-silicon" if platform.machine() == "arm64" else "macos-intel"
    return "linux"


def _baixar(url: str) -> bytes:
    if not url.startswith("https://"):
        raise ValueError("só HTTPS")
    pedido = urllib.request.Request(url, headers={"User-Agent": "MeuDinDin", "Accept": "application/json"})
    with urllib.request.urlopen(pedido, timeout=15, context=ssl.create_default_context()) as r:
        return r.read(MAX_BYTES + 1)


class Atualizador:
    def __init__(self, pasta_dados: Path, url: str = URL_PADRAO, versao_atual: str = __version__,
                 baixar: Callable[[str], bytes] = _baixar, sistema: str | None = None):
        self.pasta = Path(pasta_dados)
        self.url, self.versao_atual, self._baixar = url, versao_atual, baixar
        self.sistema = sistema or sistema_atual()
        self.auditoria = RegistroAuditoria(self.pasta / "auditoria_saidas.jsonl")
        self._prefs = self.pasta / "preferencias.json"
        self._trava = threading.Lock()
        self.ultima: dict | None = None
        self.verificado_em: str | None = None
        self.erro: str | None = None

    # ---- interruptor (fica fora do cofre: não é dado pessoal) ----
    @property
    def ligado(self) -> bool:
        try:
            return bool(json.loads(self._prefs.read_text(encoding="utf-8")).get("procurar_atualizacoes", True))
        except (OSError, ValueError):
            return True

    def definir(self, ligado: bool) -> dict:
        try:
            prefs = json.loads(self._prefs.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prefs = {}
        prefs["procurar_atualizacoes"] = bool(ligado)
        self.pasta.mkdir(parents=True, exist_ok=True)
        self._prefs.write_text(json.dumps(prefs), encoding="utf-8")
        if not ligado:
            self.ultima = None
        return self.estado()

    # ---- consulta ----
    def verificar(self) -> dict:
        if not self.ligado:
            return self.estado()
        with self._trava:
            try:
                bruto = self._baixar(self.url)
                if len(bruto) > MAX_BYTES:
                    raise ValueError("resposta grande demais")
                dados = json.loads(bruto)
                versao = str(dados.get("versao", ""))
                if not _VERSAO.fullmatch(versao):
                    raise ValueError("versão inválida")
                links = {k: v for k, v in (dados.get("downloads") or {}).items()
                         if isinstance(v, str) and v.startswith("https://")}
                pagina = dados.get("pagina") if str(dados.get("pagina", "")).startswith("https://") else None
                self.ultima = {"versao": versao, "notas": str(dados.get("notas", ""))[:500],
                               "link": links.get(self.sistema) or pagina, "pagina": pagina}
                self.erro = None
                self.auditoria.registrar("enviado", FINALIDADE, {"endereco": self.url, "dados_enviados": "nenhum"})
            except Exception as e:  # sem internet, arquivo fora do ar etc.: só registra
                self.erro = "não foi possível consultar agora"
                logging.info("consulta de atualização falhou: %s", e)
                self.auditoria.registrar("falhou", FINALIDADE, {"endereco": self.url, "dados_enviados": "nenhum"},
                                         motivo=type(e).__name__)
            self.verificado_em = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return self.estado()

    def estado(self) -> dict:
        nova = None
        if self.ligado and self.ultima and _tupla(self.ultima["versao"]) > _tupla(self.versao_atual):
            nova = self.ultima
        return {"ligado": self.ligado, "atual": self.versao_atual, "nova": nova,
                "verificado_em": self.verificado_em, "erro": self.erro}

    def iniciar(self, primeira_em: float = 120) -> None:
        """Consulta 2 minutos depois de abrir e depois uma vez por dia."""
        def laco():
            espera = primeira_em
            while not self._parar.wait(espera):
                self.verificar()
                espera = INTERVALO_S
        self._parar = threading.Event()
        threading.Thread(target=laco, daemon=True).start()
