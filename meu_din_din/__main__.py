"""Sobe a Minha Bufunfa: python -m meu_din_din

A senha do cofre vem da variável MDD_SENHA ou é pedida no terminal.
"""

from __future__ import annotations

import argparse
import getpass
import logging
import os
import sys
from pathlib import Path

from .cofre import Cofre, SenhaIncorreta
from .servidor import API, criar_servidor
from .vigia import Vigia


def main() -> int:
    p = argparse.ArgumentParser(prog="meu_din_din", description="Finanças pessoais locais.")
    p.add_argument("--pasta", type=Path, default=Path.home() / "MeuDinDin" / "importar",
                   help="pasta onde você coloca os arquivos OFX")
    p.add_argument("--dados", type=Path, default=Path.home() / ".meu_din_din",
                   help="pasta do cofre criptografado")
    p.add_argument("--porta", type=int, default=8765)
    p.add_argument("--apagar-originais", action="store_true",
                   help="apaga o OFX depois de importar, em vez de movê-lo para processados/")
    a = p.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    arquivo = a.dados / "cofre.mdd"
    senha = os.environ.get("MDD_SENHA") or getpass.getpass(
        "Senha do cofre: " if arquivo.exists() else "Crie a senha do cofre (mín. 8 caracteres): ")
    try:
        cofre = Cofre(arquivo, senha)
    except (SenhaIncorreta, ValueError) as e:
        print(f"Não foi possível abrir o cofre: {e}", file=sys.stderr)
        return 1
    cofre.salvar()

    vigia = Vigia(cofre, a.pasta, apagar_originais=a.apagar_originais)
    vigia.varrer()
    vigia.iniciar()
    servidor = criar_servidor(API(cofre, a.dados, a.pasta), a.porta)
    print(f"Minha Bufunfa em http://127.0.0.1:{a.porta}  ·  coloque os OFX em {a.pasta}")
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        vigia.parar()
        servidor.server_close()
        cofre.fechar()
    return 0


if __name__ == "__main__":
    sys.exit(main())
