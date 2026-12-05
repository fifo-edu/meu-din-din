"""Categorização local, sem IA (a IA entra depois, pelo portão de saída).

1. Regras aprendidas: quando você corrige a categoria de um lançamento, a
   "assinatura" da descrição vira regra e vale para os próximos.
2. Regras padrão por palavra-chave (comércios e serviços comuns no Brasil).
O que não bater em nada fica "Sem categoria" para você (ou a IA) decidir.
"""

from __future__ import annotations

import re
import unicodedata

from .cofre import Cofre

# Categorias que não são gasto de consumo e ficam fora dos totais de gastos.
FORA_DOS_GASTOS = {"Pagamento de fatura", "Investimento", "Receita"}
# Categorias de conta fixa: ficam fora da meta de gastos variáveis.
FIXAS = {"Moradia", "Assinaturas", "Dívida"}

PADRAO: list[tuple[str, str]] = [
    (r"PAGAMENTO (DE )?FATURA|PGTO FATURA|PAG FATURA|PAGTO FATURA|FATURA CARTAO", "Pagamento de fatura"),
    (r"SALARIO|PROVENTO|FOLHA DE PAG|PAGTO SALARIO|REMUNERACAO", "Receita"),
    (r"APLICACAO|RESGATE|\bCDB\b|TESOURO|POUPANCA|INVEST", "Investimento"),
    (r"IFOOD|RAPPI|AIQFOME|ZE DELIVERY|DELIVERY", "Delivery"),
    (r"\bUBER\b|99 ?APP|99POP|99 TAXI|CABIFY|POSTO|SHELL|IPIRANGA|PETROBRAS|ESTAPAR|SEM PARAR|CONECTCAR|VELOE|METRO|BILHETE UNICO", "Transporte"),
    (r"SUPERMERC|ATACAD|ASSAI|CARREFOUR|PAO DE ACUCAR|HORTIFRUTI|PADARIA|ACOUGUE|SACOLAO|MERCADINHO|\bMERCADO\b(?! ?PAGO| ?LIVRE)", "Mercado"),
    (r"DROGA|FARMA|DROGASIL|PACHECO|RAIA|HOSPITAL|CLINICA|LABORAT|UNIMED|AMIL|ODONTO|SULAMERICA", "Saúde"),
    (r"NETFLIX|SPOTIFY|DISNEY|\bHBO\b|\bMAX\b|PRIME VIDEO|AMAZON PRIME|YOUTUBE|GOOGLE ONE|ICLOUD|APPLE\.COM|DEEZER|GLOBOPLAY|SMART ?FIT|ACADEMIA|GYMPASS|WELLHUB|CHATGPT|OPENAI|ANTHROPIC|CLAUDE", "Assinaturas"),
    (r"ALUGUEL|CONDOMINIO|\bENEL\b|\bLIGHT\b|CEMIG|COPEL|SABESP|COMGAS|CEDAE|EMBASA|\bVIVO\b|\bCLARO\b|\bTIM\b|INTERNET|\bIPTU\b|ENERGIA|AGUA E ESGOTO", "Moradia"),
    (r"CINEMA|INGRESSO|\bBAR\b|BAR DO|RESTAUR|LANCHONETE|PIZZ|BURGER|STEAM|PLAYSTATION|XBOX|SHOW|TEATRO", "Lazer"),
    (r"FINANCIAMENTO|EMPRESTIMO|CONSIGNADO|PARCELA CONTRATO", "Dívida"),
    (r"JUROS|\bIOF\b|TARIFA|ANUIDADE|ENCARGO|MULTA|CHEQUE ESPECIAL", "Juros e tarifas"),
    (r"\bPIX\b|\bTED\b|\bDOC\b|TRANSF", "Transferência"),
]
_PADRAO = [(re.compile(p), c) for p, c in PADRAO]


def _normal(texto: str) -> str:
    t = unicodedata.normalize("NFD", texto or "")
    return "".join(c for c in t if unicodedata.category(c) != "Mn").upper()


def assinatura(descricao: str) -> str:
    """Parte estável da descrição: sem números, pontuação e sufixos variáveis."""
    t = re.sub(r"[^A-Z ]", " ", _normal(descricao))
    palavras = [p for p in t.split() if len(p) > 1][:3]
    return " ".join(palavras)


def sugerir(cofre: Cofre, descricao: str, valor_centavos: int) -> str | None:
    ass = assinatura(descricao)
    if ass:
        linha = cofre.conexao.execute("SELECT categoria FROM regras WHERE assinatura=?", (ass,)).fetchone()
        if linha:
            return linha["categoria"]
    n = _normal(descricao)
    for padrao, categoria in _PADRAO:
        if padrao.search(n):
            return categoria
    return "Receita" if valor_centavos > 0 else None


def categorizar_pendentes(cofre: Cofre) -> int:
    """Classifica os lançamentos ainda sem categoria. Retorna quantos classificou."""
    with cofre.trava:
        pendentes = cofre.conexao.execute(
            "SELECT id, descricao, valor_centavos FROM lancamentos WHERE categoria IS NULL").fetchall()
        n = 0
        for l in pendentes:
            cat = sugerir(cofre, l["descricao"], l["valor_centavos"])
            if cat:
                cofre.conexao.execute(
                    "UPDATE lancamentos SET categoria=?, categoria_origem='regra' WHERE id=?", (cat, l["id"]))
                n += 1
        return n


def corrigir(cofre: Cofre, lancamento_id: int, categoria: str) -> dict:
    """O usuário define a categoria: vira regra e vale para os parecidos ainda não confirmados."""
    categoria = (categoria or "").strip()
    if not 1 <= len(categoria) <= 40:
        raise ValueError("categoria deve ter de 1 a 40 caracteres")
    with cofre.trava:
        l = cofre.conexao.execute("SELECT descricao FROM lancamentos WHERE id=?", (int(lancamento_id),)).fetchone()
        if not l:
            raise LookupError("lançamento não encontrado")
        cofre.conexao.execute(
            "UPDATE lancamentos SET categoria=?, categoria_origem='usuario' WHERE id=?", (categoria, int(lancamento_id)))
        ass = assinatura(l["descricao"])
        afetados = 0
        if ass:
            cofre.conexao.execute(
                "INSERT INTO regras (assinatura, categoria) VALUES (?, ?)"
                " ON CONFLICT(assinatura) DO UPDATE SET categoria=excluded.categoria", (ass, categoria))
            for outro in cofre.conexao.execute(
                    "SELECT id, descricao FROM lancamentos WHERE id<>? AND COALESCE(categoria_origem,'')<>'usuario'",
                    (int(lancamento_id),)).fetchall():
                if assinatura(outro["descricao"]) == ass:
                    cofre.conexao.execute(
                        "UPDATE lancamentos SET categoria=?, categoria_origem='regra' WHERE id=?", (categoria, outro["id"]))
                    afetados += 1
        cofre.salvar()
    return {"id": int(lancamento_id), "categoria": categoria, "regra": ass, "parecidos_atualizados": afetados}
