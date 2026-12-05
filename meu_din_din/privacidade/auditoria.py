"""Registro de auditoria encadeado por hash (preceito P6).

Cada linha guarda o hash da linha anterior. Se alguém apagar ou mudar uma linha,
`verificar()` aponta onde a corrente quebrou.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

_INICIO = "0" * 64


def _hash(conteudo: dict) -> str:
    texto = json.dumps(conteudo, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(texto.encode()).hexdigest()


class RegistroAuditoria:
    def __init__(self, arquivo: Path):
        self.arquivo = Path(arquivo)
        self.arquivo.parent.mkdir(parents=True, exist_ok=True)

    def _ultimo_hash(self) -> str:
        if not self.arquivo.exists():
            return _INICIO
        ultimo = _INICIO
        with self.arquivo.open(encoding="utf-8") as f:
            for linha in f:
                if linha.strip():
                    ultimo = json.loads(linha)["hash"]
        return ultimo

    def registrar(self, evento: str, finalidade: str, conteudo: dict | None = None,
                  motivo: str | None = None) -> dict:
        entrada = {
            "quando": datetime.now(timezone.utc).isoformat(),
            "evento": evento,  # "enviado", "bloqueado" ou "ia_desligada"
            "finalidade": finalidade,
            "conteudo": conteudo,
            "motivo": motivo,
            "hash_anterior": self._ultimo_hash(),
        }
        entrada["hash"] = _hash(entrada)
        with self.arquivo.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entrada, ensure_ascii=False) + "\n")
        return entrada

    def entradas(self) -> list[dict]:
        if not self.arquivo.exists():
            return []
        with self.arquivo.open(encoding="utf-8") as f:
            return [json.loads(linha) for linha in f if linha.strip()]

    def verificar(self) -> tuple[bool, int | None]:
        """Retorna (íntegro, número da primeira linha com problema)."""
        anterior = _INICIO
        for i, entrada in enumerate(self.entradas(), start=1):
            esperado = entrada.get("hash")
            sem_hash = {k: v for k, v in entrada.items() if k != "hash"}
            if entrada.get("hash_anterior") != anterior or _hash(sem_hash) != esperado:
                return False, i
            anterior = esperado
        return True, None
