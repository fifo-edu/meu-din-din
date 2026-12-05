"""Teste de atualização no Windows (roda no GitHub Actions, depois do Inno Setup).

1. Instala em silêncio, abre o programa, cria o cofre e importa as amostras pela tela.
2. Com o programa ainda aberto, instala por cima (é o que acontece numa atualização).
3. Abre de novo: o cofre tem de pedir a senha antiga e ter os mesmos lançamentos.
4. Desinstala: o cofre tem de continuar no computador.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "instaladores"))
from teste_programa import _fechado, esperar, pedir  # noqa: E402

SENHA = "senha-de-teste-1"
PASTA_APP = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Meu Din Din"
EXE = PASTA_APP / "MeuDinDin.exe"
COFRE = Path(os.environ["LOCALAPPDATA"]) / "Meu Din Din" / "cofre.mdd"


def instalar(setup: Path) -> None:
    r = subprocess.run([str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER",
                        "/FORCECLOSEAPPLICATIONS", "/TASKS="], timeout=300)
    assert r.returncode == 0, f"instalador saiu com {r.returncode}"
    assert EXE.exists(), f"programa não ficou em {EXE}"


def abrir_programa() -> tuple[subprocess.Popen, str, str]:
    proc = subprocess.Popen([str(EXE)], env=dict(os.environ, BROWSER="none"))
    esperar(lambda: pedir("/api/ping")[0] == 200, 60, "o programa não respondeu")
    html = pedir("/")[1]
    return proc, re.search(r'mdd-token" content="([^"]+)', html).group(1), html


def main() -> int:
    setup = next((RAIZ / "dist" / "instaladores").glob("*-windows-instalador.exe"))

    instalar(setup)
    _, token, html = abrir_programa()
    assert 'mdd-novo" content="1' in html, "devia ser a primeira vez"
    assert pedir("/api/abrir", {"senha": SENHA}, token)[0] == 200
    for f in sorted((RAIZ / "amostras").glob("*.ofx")):
        st, corpo = pedir("/api/importar", {"nome": f.name, "dados": base64.b64encode(f.read_bytes()).decode()}, token)
        assert st == 200 and json.loads(corpo)["situacao"] == "importado", corpo
    antes = len(json.loads(pedir("/api/lancamentos?limite=5000")[1]))
    assert antes > 0
    print(f"versão instalada com {antes} lançamentos; atualizando com o programa aberto…")

    instalar(setup)                                   # por cima, com o programa rodando
    esperar(_fechado, 30, "o instalador não fechou o programa aberto")

    _, token, html = abrir_programa()
    assert 'mdd-novo" content="0' in html, "a atualização perdeu o cofre"
    assert pedir("/api/abrir", {"senha": "outra-senha-qualquer"}, token)[0] == 403
    assert pedir("/api/abrir", {"senha": SENHA}, token)[0] == 200
    depois = len(json.loads(pedir("/api/lancamentos?limite=5000")[1]))
    assert depois == antes, f"eram {antes} lançamentos, ficaram {depois}"
    assert pedir("/api/encerrar", {}, token)[0] == 200
    esperar(_fechado, 15, "o programa não fechou")

    desinstalador = next(PASTA_APP.glob("unins*.exe"))
    subprocess.run([str(desinstalador), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], timeout=120)
    esperar(lambda: not EXE.exists(), 30, "não desinstalou")
    assert COFRE.exists(), "desinstalar apagou o cofre"
    print(f"OK: atualizou por cima mantendo cofre, senha e {depois} lançamentos; desinstalar manteve o cofre")
    return 0


if __name__ == "__main__":
    sys.exit(main())
