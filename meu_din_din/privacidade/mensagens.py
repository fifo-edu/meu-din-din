"""Os únicos tipos de mensagem que podem sair do computador (preceitos P1, P2, P5).

Não existe mensagem de "texto livre" nem de "arquivo": quem quiser enviar algo
novo precisa criar um tipo aqui, o que torna qualquer mudança visível em revisão.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .preceitos import (
    MAXIMO_CATEGORIAS_POR_RESUMO,
    TAMANHO_MAXIMO_CATEGORIA,
    TAMANHO_MAXIMO_DESCRICAO,
)


class MensagemInvalida(ValueError):
    pass


@dataclass(frozen=True)
class ConsultaEstabelecimento:
    """Pedido de classificação de um lançamento: só descrição, valor e data."""

    descricao: str
    valor: Decimal
    data: date

    def __post_init__(self) -> None:
        if not isinstance(self.descricao, str) or not self.descricao.strip():
            raise MensagemInvalida("descrição vazia")
        if len(self.descricao) > TAMANHO_MAXIMO_DESCRICAO:
            raise MensagemInvalida("descrição longa demais para um lançamento")
        if not isinstance(self.valor, Decimal):
            raise MensagemInvalida("valor deve ser Decimal")
        if not isinstance(self.data, date):
            raise MensagemInvalida("data deve ser date")

    def campos_de_texto(self) -> dict[str, str]:
        return {"descricao": self.descricao}

    def montar(self, textos: dict[str, str]) -> dict:
        return {
            "tipo": "consulta_estabelecimento",
            "descricao": textos["descricao"],
            "valor": str(self.valor),
            "data": self.data.isoformat(),
        }


@dataclass(frozen=True)
class PesquisaWeb:
    """Pesquisa na internet: leva só o nome do estabelecimento (P5)."""

    estabelecimento: str

    def __post_init__(self) -> None:
        if not isinstance(self.estabelecimento, str) or not self.estabelecimento.strip():
            raise MensagemInvalida("estabelecimento vazio")
        if len(self.estabelecimento) > TAMANHO_MAXIMO_DESCRICAO:
            raise MensagemInvalida("nome de estabelecimento longo demais")

    def campos_de_texto(self) -> dict[str, str]:
        return {"estabelecimento": self.estabelecimento}

    def montar(self, textos: dict[str, str]) -> dict:
        return {"tipo": "pesquisa_web", "estabelecimento": textos["estabelecimento"]}


@dataclass(frozen=True)
class ResumoAgregado:
    """Totais por categoria num período, para análises e conselhos (P2)."""

    periodo: str  # ex.: "2026-11"
    totais: tuple[tuple[str, Decimal], ...]

    def __post_init__(self) -> None:
        if not self.totais:
            raise MensagemInvalida("resumo sem categorias")
        if len(self.totais) > MAXIMO_CATEGORIAS_POR_RESUMO:
            raise MensagemInvalida("categorias demais: parece lista de lançamentos")
        for categoria, total in self.totais:
            if not isinstance(categoria, str) or len(categoria) > TAMANHO_MAXIMO_CATEGORIA:
                raise MensagemInvalida(f"categoria inválida: {categoria!r}")
            if not isinstance(total, Decimal):
                raise MensagemInvalida("total deve ser Decimal")

    @classmethod
    def de_dicionario(cls, periodo: str, totais: dict[str, Decimal]) -> "ResumoAgregado":
        return cls(periodo, tuple(sorted(totais.items())))

    def campos_de_texto(self) -> dict[str, str]:
        textos = {"periodo": self.periodo}
        textos.update({f"cat_{i}": c for i, (c, _) in enumerate(self.totais)})
        return textos

    def montar(self, textos: dict[str, str]) -> dict:
        return {
            "tipo": "resumo_agregado",
            "periodo": textos["periodo"],
            "totais": {
                textos[f"cat_{i}"]: str(total) for i, (_, total) in enumerate(self.totais)
            },
        }


TIPOS_PERMITIDOS = (ConsultaEstabelecimento, PesquisaWeb, ResumoAgregado)
