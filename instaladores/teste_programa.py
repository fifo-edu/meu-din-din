"""Teste rápido do programa empacotado, no sistema em que foi gerado (roda no GitHub Actions).

Abre dist/MeuDinDin/MeuDinDin(.exe) com uma pasta pessoal temporária, cria o cofre pela
tela de senha, importa as amostras pela pasta Importar, confere o painel, trava e fecha.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:8765"


def pedir(caminho: str, corpo: dict | None = None, token: str = "") -> tuple[int, str]:
    dados = json.dumps(corpo).encode() if corpo is not None else None
    cab = {"Content-Type": "application/json", "X-MDD-Token": token} if corpo is not None else {}
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + caminho, dados, cab), timeout=10) as r:
            return r.status, r.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")


def esperar(cond, segundos: float, msg: str):
    fim = time.time() + segundos
    while time.time() < fim:
        try:
            if r := cond():
                return r
        except OSError:
            pass
        time.sleep(0.5)
    raise SystemExit(f"FALHOU: {msg}")


def main() -> int:
    exe = RAIZ / "dist" / "MeuDinDin" / ("MeuDinDin.exe" if sys.platform == "win32" else "MeuDinDin")
    casa = Path(tempfile.mkdtemp())
    amb = dict(os.environ, HOME=str(casa), USERPROFILE=str(casa), LOCALAPPDATA=str(casa / "AppData" / "Local"),
               XDG_DATA_HOME=str(casa / ".local" / "share"), BROWSER="none")
    proc = subprocess.Popen([str(exe)], env=amb)
    try:
        esperar(lambda: pedir("/api/ping")[0] == 200, 60, "o programa não respondeu em 60 s")
        st, html = pedir("/")
        token = re.search(r'mdd-token" content="([^"]+)', html).group(1)
        assert 'mdd-novo" content="1' in html, "devia pedir para criar a senha"
        assert pedir("/api/painel")[0] == 423, "a API devia estar travada"
        assert pedir("/api/abrir", {"senha": "senha-de-teste-1"}, token)[0] == 200, "não abriu o cofre"
        importar = casa / "Meu Din Din" / "Importar"
        for f in (RAIZ / "amostras").glob("*.ofx"):
            shutil.copy(f, importar / f.name)
        esperar(lambda: len(json.loads(pedir("/api/importacoes")[1])) == 2, 30, "não importou as amostras")
        painel = json.loads(pedir("/api/painel")[1])
        assert len(painel["contas"]) == 2, painel["contas"]
        assert pedir("/favicon.png")[0] == 200 and pedir("/fontes/fontes.css")[0] == 200
        assert pedir("/api/travar", {}, token)[0] == 200 and pedir("/api/contas")[0] == 423
        assert pedir("/api/abrir", {"senha": "senha-errada-1"}, token)[0] == 403
        assert pedir("/api/encerrar", {}, token)[0] == 200
        esperar(lambda: _fechado(), 15, "o programa não fechou")
        print("OK: senha, importação pela pasta, painel, trava e fechamento")
        return 0
    finally:
        if proc.poll() is None and sys.platform != "darwin":
            proc.kill()


def _fechado() -> bool:
    try:
        pedir("/api/ping")
        return False
    except OSError:
        return True


if __name__ == "__main__":
    sys.exit(main())
