"""Vigia a pasta de importação e importa cada OFX novo.

Usa verificação periódica (sem dependências). Só importa um arquivo quando o
tamanho dele para de mudar, para não ler um arquivo que ainda está sendo copiado.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path

from .cofre import Cofre
from .importador import EXTENSOES, Resultado, importar_arquivo

log = logging.getLogger("meu_din_din.vigia")


class Vigia:
    def __init__(self, cofre: Cofre, pasta: Path, intervalo: float = 3.0,
                 ao_importar: Callable[[Resultado], None] | None = None,
                 apagar_originais: bool = False):
        self.cofre = cofre
        self.pasta = Path(pasta)
        self.pasta.mkdir(parents=True, exist_ok=True)
        self.intervalo = intervalo
        self.ao_importar = ao_importar
        self.apagar_originais = apagar_originais
        self._tamanhos: dict[Path, int] = {}
        self._parar = threading.Event()
        self._thread: threading.Thread | None = None

    def varrer(self) -> list[Resultado]:
        """Uma passada pela pasta. Retorna o que foi importado nesta passada."""
        resultados = []
        atuais = {p for p in self.pasta.iterdir() if p.is_file() and p.suffix.lower() in EXTENSOES}
        for caminho in sorted(atuais):
            tamanho = caminho.stat().st_size
            if self._tamanhos.get(caminho) != tamanho:
                self._tamanhos[caminho] = tamanho  # espera a próxima passada
                continue
            try:
                res = importar_arquivo(self.cofre, caminho, apagar_original=self.apagar_originais)
            except Exception as e:  # noqa: BLE001
                log.exception("falha ao importar %s", caminho.name)
                res = Resultado(caminho.name, "erro", erro=str(e))
            self._tamanhos.pop(caminho, None)
            log.info("%s: %s (%d novos, %d repetidos)", res.arquivo, res.situacao, res.novos, res.repetidos)
            if self.ao_importar:
                self.ao_importar(res)
            resultados.append(res)
        for sumido in set(self._tamanhos) - atuais:
            self._tamanhos.pop(sumido, None)
        return resultados

    def iniciar(self) -> None:
        def laco():
            while not self._parar.wait(self.intervalo):
                try:
                    self.varrer()
                except Exception:  # noqa: BLE001
                    log.exception("erro ao varrer a pasta")
        self._thread = threading.Thread(target=laco, name="vigia", daemon=True)
        self._thread.start()

    def parar(self) -> None:
        self._parar.set()
        if self._thread:
            self._thread.join(timeout=5)
