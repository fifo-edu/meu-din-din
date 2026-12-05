"""Anonimizador local (preceitos P3 e P4).

Troca dados pessoais por códigos estáveis, como ``[CPF_3f9a1c]``. O mesmo dado
sempre vira o mesmo código (dentro da mesma chave), então a IA ainda consegue
perceber que dois lançamentos envolvem a mesma pessoa, sem saber quem é.
A tabela que desfaz os códigos fica só na memória deste processo.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import unicodedata
from collections.abc import Iterable

# Códigos já aplicados; nunca são tratados como dado sensível.
_CODIGO = re.compile(r"\[[A-Z]+_[0-9a-f]{6}\]")

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_UUID = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_CNPJ = re.compile(r"(?<!\d)\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}(?!\d)")
_CPF = re.compile(r"(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)")
_CARTAO = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_CARTAO_MASCARADO = re.compile(r"(?:[*xX]{4}[ -]?){1,3}\d{4}(?!\d)")
_TELEFONE = re.compile(
    r"(?<!\d)(?:\+?55[ -]?)?\(?\d{2}\)?[ -]?9?\d{4}[ -]?\d{4}(?!\d)"
)
_AGENCIA_CONTA = re.compile(
    r"\b(?:ag(?:encia|ência)?|cc|c/c|conta|cta)\.?:?\s*\d[\d.\-/]*\d",
    re.IGNORECASE,
)
# Qualquer sequência longa de dígitos que sobrar (protocolos, contas, documentos).
_NUMERO_LONGO = re.compile(r"(?<!\d)\d(?:[.\-/]?\d){5,}(?!\d)")

# Ordem importa: padrões mais específicos primeiro.
_PADROES: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", _EMAIL),
    ("CHAVE", _UUID),
    ("CNPJ", _CNPJ),
    ("CPF", _CPF),
    ("CARTAO", _CARTAO),
    ("CARTAO", _CARTAO_MASCARADO),
    ("CONTA", _AGENCIA_CONTA),
    ("FONE", _TELEFONE),
    ("NUM", _NUMERO_LONGO),
]


def _sem_acento(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )


def _luhn_valido(digitos: str) -> bool:
    soma = 0
    for i, c in enumerate(reversed(digitos)):
        n = int(c)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        soma += n
    return soma % 10 == 0


def detectar_dados_sensiveis(texto: str, nomes_protegidos: Iterable[str] = ()) -> list[str]:
    """Lista os tipos de dado pessoal ainda presentes no texto (verificação do P4)."""
    limpo = _CODIGO.sub(" ", texto)
    achados: list[str] = []
    for tipo, padrao in _PADROES:
        if padrao.search(limpo):
            achados.append(tipo)
    base = _sem_acento(limpo).lower()
    for nome in nomes_protegidos:
        if nome.strip() and _sem_acento(nome).lower() in base:
            achados.append("NOME")
            break
    return sorted(set(achados))


class Anonimizador:
    def __init__(self, nomes_protegidos: Iterable[str] = (), chave: bytes | None = None):
        self._chave = chave or secrets.token_bytes(32)
        self._tabela: dict[str, str] = {}
        self._nomes = [n for n in (s.strip() for s in nomes_protegidos) if n]
        # Nomes mais longos primeiro, para "Carlos Pereira" vencer "Carlos".
        self._nomes.sort(key=len, reverse=True)

    @property
    def nomes_protegidos(self) -> list[str]:
        return list(self._nomes)

    def _codigo(self, tipo: str, valor: str) -> str:
        normal = re.sub(r"[\s.\-/()]", "", _sem_acento(valor).lower())
        resumo = hmac.new(self._chave, f"{tipo}:{normal}".encode(), hashlib.sha256)
        codigo = f"[{tipo}_{resumo.hexdigest()[:6]}]"
        self._tabela[codigo] = valor
        return codigo

    def anonimizar(self, texto: str) -> str:
        resultado = texto
        for nome in self._nomes:
            padrao = re.compile(re.escape(nome), re.IGNORECASE)
            resultado = padrao.sub(lambda m: self._codigo("NOME", m.group(0)), resultado)
            # Também pega a forma sem acento ("Joao" para "João").
            sem = _sem_acento(nome)
            if sem != nome:
                padrao = re.compile(re.escape(sem), re.IGNORECASE)
                resultado = padrao.sub(lambda m: self._codigo("NOME", m.group(0)), resultado)

        for tipo, padrao in _PADROES:
            def trocar(m: re.Match[str], tipo: str = tipo) -> str:
                trecho = m.group(0)
                if _CODIGO.fullmatch(trecho):
                    return trecho
                if tipo == "CARTAO" and padrao is _CARTAO:
                    digitos = re.sub(r"\D", "", trecho)
                    if not _luhn_valido(digitos):
                        return trecho  # cai no padrão NUM logo depois
                return self._codigo(tipo, trecho)

            resultado = _substituir_fora_de_codigos(padrao, trocar, resultado)
        return resultado

    def restaurar(self, texto: str) -> str:
        """Desfaz os códigos num texto que voltou da IA. Só funciona localmente."""
        return _CODIGO.sub(lambda m: self._tabela.get(m.group(0), m.group(0)), texto)


def _substituir_fora_de_codigos(padrao: re.Pattern[str], trocar, texto: str) -> str:
    """Aplica a troca só nos trechos que não são códigos já gerados."""
    partes: list[str] = []
    ultimo = 0
    for m in _CODIGO.finditer(texto):
        partes.append(padrao.sub(trocar, texto[ultimo : m.start()]))
        partes.append(m.group(0))
        ultimo = m.end()
    partes.append(padrao.sub(trocar, texto[ultimo:]))
    return "".join(partes)
