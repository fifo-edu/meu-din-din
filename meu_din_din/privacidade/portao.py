"""Portão de saída: o único caminho para algo sair do computador.

Ordem das verificações (falha fechada em qualquer etapa):
  0. P9  a finalidade foi autorizada pelo usuário?
  1. P7  a IA está ligada?
  2. P1  a mensagem é de um tipo permitido? (nada de arquivo ou texto livre)
  3. P3  anonimizar os campos de texto
  4. P4  conferir de novo; se sobrou dado pessoal, bloquear
  5. P6  registrar exatamente o que vai sair
  6.     entregar ao transporte (que deve usar HTTPS, P8)
  7.     restaurar os códigos na resposta, só localmente

Todo bloqueio é uma consulta não pedida (P9) e dispara alerta imediato.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

from .alertas import Alerta, Alertador
from .anonimizador import Anonimizador, detectar_dados_sensiveis
from .auditoria import RegistroAuditoria
from .mensagens import TIPOS_PERMITIDOS, PesquisaWeb
from .preceitos import Configuracao

Transporte = Callable[[dict], Any]


class EnvioBloqueado(Exception):
    pass


class IADesligada(EnvioBloqueado):
    pass


def exigir_https(url: str) -> str:
    """P8: recusa qualquer destino que não seja HTTPS."""
    if urlparse(url).scheme != "https":
        raise EnvioBloqueado(f"destino sem HTTPS recusado: {url}")
    return url


class PortaoDeSaida:
    def __init__(self, config: Configuracao, transporte: Transporte,
                 anonimizador: Anonimizador | None = None,
                 auditoria: RegistroAuditoria | None = None,
                 alertador: Alertador | None = None):
        self.config = config
        self._transporte = transporte
        self.anonimizador = anonimizador or Anonimizador(config.nomes_protegidos)
        self.auditoria = auditoria or RegistroAuditoria(
            config.pasta_dados / "auditoria_saidas.jsonl"
        )
        self.alertador = alertador or Alertador()

    def _bloquear(self, finalidade: str, motivo: str, evento: str = "bloqueado",
                  erro: type[EnvioBloqueado] = EnvioBloqueado) -> None:
        self.auditoria.registrar(evento, finalidade, motivo=motivo)
        resultado = self.alertador.disparar(Alerta(finalidade, motivo))
        self.auditoria.registrar("alerta", finalidade, conteudo=resultado, motivo="P9")
        raise erro(motivo)

    def enviar(self, mensagem: object, finalidade: str) -> Any:
        if finalidade not in self.config.finalidades_autorizadas:
            self._bloquear(finalidade, f"P9: finalidade não autorizada ({finalidade})")

        if not self.config.ia_habilitada:
            self._bloquear(finalidade, "P7: a IA está desligada; nada foi enviado",
                           evento="ia_desligada", erro=IADesligada)

        if not isinstance(mensagem, TIPOS_PERMITIDOS):
            self._bloquear(finalidade, f"P1: tipo não permitido ({type(mensagem).__name__})")

        if isinstance(mensagem, PesquisaWeb) and not self.config.pesquisa_web_habilitada:
            self._bloquear(finalidade, "P5: a pesquisa na internet está desligada")

        textos = {
            campo: self.anonimizador.anonimizar(valor)
            for campo, valor in mensagem.campos_de_texto().items()
        }
        for campo, valor in textos.items():
            restos = detectar_dados_sensiveis(valor, self.anonimizador.nomes_protegidos)
            if restos:
                # Não registra o texto, pois ele ainda tem dado pessoal.
                self._bloquear(finalidade, f"P4: dado pessoal em '{campo}' após "
                                           f"anonimizar ({', '.join(restos)})")

        conteudo = mensagem.montar(textos)
        self.auditoria.registrar("enviado", finalidade, conteudo=conteudo)
        resposta = self._transporte(conteudo)
        return self._restaurar(resposta)

    def _restaurar(self, resposta: Any) -> Any:
        if isinstance(resposta, str):
            return self.anonimizador.restaurar(resposta)
        if isinstance(resposta, dict):
            return {k: self._restaurar(v) for k, v in resposta.items()}
        if isinstance(resposta, list):
            return [self._restaurar(v) for v in resposta]
        return resposta
