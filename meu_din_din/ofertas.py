"""Ofertas pertinentes, escolhidas no próprio computador (preceito P10).

- O catálogo é igual para todos os usuários (um arquivo JSON). No produto, ele é
  baixado periodicamente de um endereço fixo, sem enviar nada sobre o usuário.
- A escolha de qual oferta mostrar acontece aqui, com os números do cofre.
  Nenhum dado financeiro sai do computador para escolher a oferta.
- O link de cada oferta leva só o código da oferta (para a comissão do afiliado).
- Toda oferta aparece marcada como paga, com o motivo de estar ali.
"""

from __future__ import annotations

import json
from pathlib import Path

CATALOGO_PADRAO = Path(__file__).resolve().parent / "ofertas_catalogo.json"


def carregar(caminho: Path = CATALOGO_PADRAO) -> list[dict]:
    dados = json.loads(Path(caminho).read_text(encoding="utf-8"))
    return [o for o in dados["ofertas"] if o.get("ativa", True)]


def _brl(v: float) -> str:
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _gasto(painel: dict, categoria: str, mes: str) -> float:
    return float(painel["categorias"].get(categoria, {}).get(mes, 0))


def avaliar(oferta: dict, painel: dict) -> str | None:
    """Retorna o motivo (texto para o usuário) se a oferta se aplica, senão None."""
    c = oferta["condicao"]
    atual, anterior = painel["meses"][-1], painel["meses"][-2]
    tipo = c["tipo"]
    if tipo == "categoria_acima":
        v = _gasto(painel, c["categoria"], atual)
        if v >= c["valor"]:
            return f"Você gastou R$ {_brl(v)} com {c['categoria']} no último mês."
    elif tipo == "categoria_subiu":
        a, b = _gasto(painel, c["categoria"], atual), _gasto(painel, c["categoria"], anterior)
        if b > 0 and a >= b * (1 + c["percentual"] / 100):
            return f"{c['categoria']} subiu {round((a / b - 1) * 100)}% em relação ao mês anterior."
    elif tipo == "sobra_baixa":
        ent = float(painel["entradas"].get(atual, 0))
        gastos = sum(float(v.get(atual, 0)) for v in painel["categorias"].values())
        if ent > 0 and (ent - gastos) < ent * c["percentual"] / 100:
            return f"Sobrou menos de {c['percentual']}% das entradas no último mês."
    elif tipo == "sempre":
        return c.get("motivo", "Sugestão geral.")
    return None


def escolher(painel: dict, ocultas: set[str] | None = None, catalogo: list[dict] | None = None,
             limite: int = 3) -> list[dict]:
    ocultas = ocultas or set()
    escolhidas = []
    for o in sorted(catalogo if catalogo is not None else carregar(), key=lambda o: -o.get("prioridade", 0)):
        if o["id"] in ocultas:
            continue
        motivo = avaliar(o, painel)
        if motivo:
            escolhidas.append({
                "id": o["id"], "titulo": o["titulo"], "texto": o["texto"], "parceiro": o["parceiro"],
                "chamada": o.get("chamada", "Conhecer"), "link": o["link"], "motivo": motivo,
            })
        if len(escolhidas) >= limite:
            break
    return escolhidas
