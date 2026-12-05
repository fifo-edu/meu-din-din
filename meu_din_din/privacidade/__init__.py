"""Camada de privacidade: implementa os preceitos de PRECEITOS.md.

Todo envio para fora do computador deve passar por `PortaoDeSaida`.
"""

from .alertas import Alerta, Alertador, CanalEmail, CanalWhatsApp
from .anonimizador import Anonimizador, detectar_dados_sensiveis
from .auditoria import RegistroAuditoria
from .mensagens import ConsultaEstabelecimento, PesquisaWeb, ResumoAgregado
from .portao import EnvioBloqueado, IADesligada, PortaoDeSaida
from .preceitos import PRECEITOS, Configuracao

__all__ = [
    "Alerta",
    "Alertador",
    "CanalEmail",
    "CanalWhatsApp",
    "Anonimizador",
    "detectar_dados_sensiveis",
    "RegistroAuditoria",
    "ConsultaEstabelecimento",
    "PesquisaWeb",
    "ResumoAgregado",
    "EnvioBloqueado",
    "IADesligada",
    "PortaoDeSaida",
    "PRECEITOS",
    "Configuracao",
]
