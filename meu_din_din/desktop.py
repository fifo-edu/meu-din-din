"""Minha Bufunfa para computador (Windows, macOS e Linux), sem terminal.

Ao abrir o programa:
  1. Se ele já estiver rodando, só abre a página no navegador e sai.
  2. Senão, sobe o servidor local travado e abre o navegador na tela de senha.
  3. Com a senha certa, abre o cofre e começa a vigiar a pasta de importação.
  4. Depois de 15 minutos sem uso, salva e trava o cofre (a senha sai da memória).
  5. "Fechar a Minha Bufunfa" trava o cofre e encerra o programa.

Pastas:
  - cofre e registro: a pasta de dados do sistema (veja pasta_dados()).
  - extratos: ~/Meu Din Din/Importar (os importados vão para ~/Meu Din Din/Importar/processados).
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from .atualizacao import Atualizador
from .cobranca import PONTE_PADRAO
from .cofre import Cofre, SenhaIncorreta
from .servidor import API, Sessao, criar_servidor
from .vigia import Vigia

PORTA = 8765
TRAVAR_APOS_S = 15 * 60
# As pastas guardam o nome antigo do produto: renomeá-las deixaria para trás o cofre e os extratos
# de quem já usa o programa.
NOME = "Meu Din Din"


def pasta_dados() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / NOME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / NOME
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "meu-din-din"


def pasta_importar() -> Path:
    return Path.home() / NOME / "Importar"


def _ja_rodando(porta: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{porta}/api/ping", timeout=1) as r:
            return json.load(r).get("app") == "meu-din-din"
    except Exception:
        return False


def _configurar_registro(dados: Path) -> None:
    dados.mkdir(parents=True, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(dados / "registro.log", maxBytes=512_000, backupCount=2, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[h])


def main() -> int:
    dados, pasta = pasta_dados(), pasta_importar()
    _configurar_registro(dados)
    if _ja_rodando(PORTA):
        webbrowser.open(f"http://127.0.0.1:{PORTA}/")
        return 0
    if sys.platform == "darwin" and getattr(sys, "frozen", False) and "--servidor" not in sys.argv:
        # No Mac, clicar de novo num app aberto não roda nada. Por isso o ícone só liga o
        # servidor em segundo plano, abre o navegador e sai; o próximo clique repete isso.
        subprocess.Popen([sys.executable, "--servidor"], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            time.sleep(0.2)
            if _ja_rodando(PORTA):
                webbrowser.open(f"http://127.0.0.1:{PORTA}/")
                break
        return 0

    pasta.mkdir(parents=True, exist_ok=True)
    arquivo = dados / "cofre.mdd"
    atualizador = Atualizador(dados)
    atualizador.iniciar()
    estado: dict = {}

    def abrir(senha: str) -> API:
        if not arquivo.exists() and len(senha) < 8:
            raise ValueError("A senha precisa ter pelo menos 8 caracteres.")
        try:
            cofre = Cofre(arquivo, senha)
        except SenhaIncorreta:
            raise ValueError("Senha incorreta.") from None
        cofre.salvar()
        vigia = Vigia(cofre, pasta)
        vigia.varrer()
        vigia.iniciar()
        estado.update(cofre=cofre, vigia=vigia)
        logging.info("cofre aberto")
        return API(cofre, dados, pasta, atualizador, ponte_url=os.environ.get("MDD_PONTE") or PONTE_PADRAO or None)

    def travar() -> None:
        vigia, cofre = estado.pop("vigia", None), estado.pop("cofre", None)
        if vigia:
            vigia.parar()
        if cofre:
            cofre.salvar()
            cofre.fechar()
        logging.info("cofre travado")

    sessao = Sessao(abrir=abrir, ao_travar=travar, cofre_existe=arquivo.exists)
    try:
        servidor = criar_servidor(sessao, PORTA)
    except OSError:
        servidor = criar_servidor(sessao, 0)   # porta ocupada por outro programa: usa uma livre
    porta = servidor.server_address[1]

    def encerrar() -> None:
        sessao.travar()
        servidor.shutdown()

    sessao.encerrar = encerrar

    def vigiar_inatividade() -> None:
        while True:
            time.sleep(30)
            if sessao.api is not None and sessao.ocioso_ha() > TRAVAR_APOS_S:
                sessao.travar()

    threading.Thread(target=vigiar_inatividade, daemon=True).start()
    url = f"http://127.0.0.1:{porta}/"
    logging.info("servidor em %s, extratos em %s", url, pasta)
    threading.Timer(0.3, webbrowser.open, args=(url,)).start()
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        sessao.travar()
        servidor.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
