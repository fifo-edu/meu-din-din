"""Os preceitos em forma de código e a configuração do usuário."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

PRECEITOS: dict[str, str] = {
    "P1": "Os arquivos nunca saem do computador.",
    "P2": "Sai só o mínimo necessário: descrição, valor, data ou totais agregados.",
    "P3": "Dados pessoais são anonimizados antes de qualquer envio.",
    "P4": "Depois de anonimizar, uma segunda verificação bloqueia o que sobrar.",
    "P5": "Pesquisa na internet só com o nome do estabelecimento.",
    "P6": "Tudo o que sai (ou é bloqueado) fica num registro local à prova de alteração.",
    "P7": "O usuário pode desligar a IA, e então nada sai.",
    "P8": "Só HTTPS com verificação de certificado; servidor local só em 127.0.0.1.",
    "P9": "Consulta não pedida é bloqueada e avisada na hora por WhatsApp e e-mail.",
}

# Limites que reforçam o P2: textos curtos não carregam documentos inteiros.
TAMANHO_MAXIMO_DESCRICAO = 120
TAMANHO_MAXIMO_CATEGORIA = 60
MAXIMO_CATEGORIAS_POR_RESUMO = 50


@dataclass
class Configuracao:
    """Configuração local de privacidade."""

    ia_habilitada: bool = True
    pesquisa_web_habilitada: bool = True
    # Nomes do titular e de pessoas próximas que devem ser trocados por códigos.
    nomes_protegidos: list[str] = field(default_factory=list)
    # Pasta onde ficam o registro de auditoria e a tabela de códigos.
    pasta_dados: Path = Path.home() / ".meu_din_din"
    # P9: finalidades que o usuário autorizou. Qualquer outra é "não pedida".
    finalidades_autorizadas: set[str] = field(default_factory=lambda: {
        "classificar_lancamento",
        "pesquisar_estabelecimento",
        "analise_mensal",
    })
