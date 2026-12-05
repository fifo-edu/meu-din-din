"""Identificação da instituição de um OFX.

Ordem de tentativa:
  1. impressão digital já aprendida (o usuário confirmou ou renomeou antes)
  2. código COMPE do banco (BANKID)
  3. palavras-chave no ORG/FID
  4. palavras-chave no nome do arquivo
Se nada bater, a instituição é criada como "desconhecida" e o usuário dá o nome
uma vez; dali em diante, o mesmo tipo de arquivo é reconhecido sozinho.
"""

from __future__ import annotations

import re
import unicodedata

# Códigos COMPE (Banco Central). Lista inicial; cresce conforme o uso.
COMPE: dict[str, str] = {
    "001": "Banco do Brasil", "033": "Santander", "041": "Banrisul", "070": "BRB",
    "077": "Inter", "104": "Caixa", "208": "BTG Pactual", "212": "Banco Original",
    "237": "Bradesco", "260": "Nubank", "290": "PagBank", "323": "Mercado Pago",
    "336": "C6 Bank", "341": "Itaú", "380": "PicPay", "422": "Safra",
    "623": "Banco Pan", "655": "Neon", "748": "Sicredi", "756": "Sicoob",
    "102": "XP", "197": "Stone", "403": "Cora", "735": "Neon", "637": "Sofisa",
}

PALAVRAS: list[tuple[str, str]] = [
    ("NU PAGAMENTOS", "Nubank"), ("NUBANK", "Nubank"), ("ITAU", "Itaú"),
    ("BRADESCO", "Bradesco"), ("SANTANDER", "Santander"), ("BANCO INTER", "Inter"),
    ("C6 BANK", "C6 Bank"), ("C6", "C6 Bank"), ("CAIXA", "Caixa"),
    ("BANCO DO BRASIL", "Banco do Brasil"), ("SICOOB", "Sicoob"), ("SICREDI", "Sicredi"),
    ("MERCADO PAGO", "Mercado Pago"), ("MERCADOPAGO", "Mercado Pago"), ("PICPAY", "PicPay"),
    ("BTG", "BTG Pactual"), ("XP INVESTIMENTOS", "XP"), ("ORIGINAL", "Banco Original"),
    ("PAGBANK", "PagBank"), ("PAGSEGURO", "PagBank"), ("NEON", "Neon"), ("BANCO PAN", "Banco Pan"),
]


def _normal(texto: str) -> str:
    t = unicodedata.normalize("NFD", texto or "")
    t = "".join(c for c in t if unicodedata.category(c) != "Mn").upper()
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", " ", t)).strip()


def normalizar_compe(codigo: str) -> str:
    digitos = re.sub(r"\D", "", codigo or "")
    return digitos[-3:].zfill(3) if digitos else ""


def impressao_digital(compe: str, org: str, fid: str, tipo_conta: str) -> str:
    return f"{compe or '-'}|{_normal(org) or '-'}|{_normal(fid) or '-'}|{tipo_conta}"


def _por_palavra(texto: str) -> str | None:
    n = f" {_normal(texto)} "
    for chave, nome in PALAVRAS:
        if f" {chave} " in n:
            return nome
    return None


def reconhecer(compe: str, org: str, fid: str, nome_arquivo: str = "") -> tuple[str | None, str]:
    """Retorna (nome, como_foi_reconhecido). nome é None se não reconheceu."""
    if compe and compe in COMPE:
        return COMPE[compe], "código do banco"
    for texto, fonte in ((org, "ORG do arquivo"), (fid, "FID do arquivo")):
        nome = _por_palavra(texto)
        if nome:
            return nome, fonte
    nome = _por_palavra(re.sub(r"[_\-.]", " ", nome_arquivo))
    if nome:
        return nome, "nome do arquivo"
    return None, "não reconhecida"
