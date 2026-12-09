"""Leitura de boleto pelo padrão Febraban, sem internet.

Aceita a linha digitável (47 dígitos nos boletos de banco, 48 nos de
concessionárias e tributos, que começam com 8) ou o código de barras (44 dígitos).
Confere os dígitos verificadores e tira banco, valor e vencimento.

Fator de vencimento: dias desde 07/10/1997. Ele chegou a 9999 em 21/02/2025 e
recomeçou em 1000 no dia 22/02/2025; o programa escolhe o ciclo mais perto de hoje.
"""

from __future__ import annotations

import re
import zlib
from datetime import date, timedelta

from .instituicoes import COMPE

BASE_1997 = date(1997, 10, 7)
BASE_2025 = date(2025, 2, 22)        # fator 1000 do segundo ciclo

SEGMENTOS = {"1": "Prefeitura", "2": "Saneamento", "3": "Energia elétrica e gás", "4": "Telecomunicações",
             "5": "Órgão do governo", "6": "Carnê ou assemelhado", "7": "Multa de trânsito", "9": "Uso do banco"}


class BoletoInvalido(ValueError):
    pass


def _mod10(numeros: str) -> int:
    soma, peso = 0, 2
    for d in reversed(numeros):
        p = int(d) * peso
        soma += p // 10 + p % 10
        peso = 1 if peso == 2 else 2
    return (10 - soma % 10) % 10


def _mod11_bancario(numeros: str) -> int:
    soma, peso = 0, 2
    for d in reversed(numeros):
        soma += int(d) * peso
        peso = 2 if peso == 9 else peso + 1
    dv = 11 - soma % 11
    return 1 if dv in (0, 10, 11) else dv


def _mod11_arrecadacao(numeros: str) -> int:
    soma, peso = 0, 2
    for d in reversed(numeros):
        soma += int(d) * peso
        peso = 2 if peso == 9 else peso + 1
    resto = soma % 11
    return 0 if resto in (0, 1) else 11 - resto


def _vencimento(fator: int, hoje: date) -> date | None:
    if fator == 0:
        return None
    candidatos = [BASE_1997 + timedelta(days=fator)]
    if fator >= 1000:
        candidatos.append(BASE_2025 + timedelta(days=fator - 1000))
    return min(candidatos, key=lambda d: abs((d - hoje).days))


def _bancario(barras: str, hoje: date) -> dict:
    if _mod11_bancario(barras[:4] + barras[5:]) != int(barras[4]):
        raise BoletoInvalido("os números não conferem: confira se copiou o boleto inteiro")
    banco = barras[:3]
    venc = _vencimento(int(barras[5:9]), hoje)
    return {"tipo": "bancario", "codigo_barras": barras, "banco_codigo": banco,
            "emissor": COMPE.get(banco, f"Banco {banco}"), "valor": int(barras[9:19]) / 100,
            "vencimento": venc.isoformat() if venc else None}


def _arrecadacao(barras: str, hoje: date) -> dict:
    ident = barras[2]
    calc = _mod10 if ident in "67" else _mod11_arrecadacao if ident in "89" else None
    if calc is None or calc(barras[:3] + barras[4:]) != int(barras[3]):
        raise BoletoInvalido("os números não conferem: confira se copiou a conta inteira")
    valor = int(barras[4:15]) / 100 if ident in "68" else None    # 7 e 9: valor de referência
    venc = None
    m = re.fullmatch(r"(20\d{2})(\d{2})(\d{2})", barras[19:27])  # muitas contas trazem AAAAMMDD aqui
    if m:
        try:
            d = date(int(m[1]), int(m[2]), int(m[3]))
            if abs((d - hoje).days) < 400:
                venc = d.isoformat()
        except ValueError:
            pass
    return {"tipo": "arrecadacao", "codigo_barras": barras, "banco_codigo": None,
            "emissor": SEGMENTOS.get(barras[1], "Conta de consumo"), "valor": valor, "vencimento": venc}


def ler(texto: str, hoje: date | None = None) -> dict:
    """Linha digitável ou código de barras -> banco, valor, vencimento e código de barras."""
    hoje = hoje or date.today()
    n = re.sub(r"\D", "", texto or "")
    if len(n) == 44:
        return _arrecadacao(n, hoje) if n[0] == "8" else _bancario(n, hoje)
    if len(n) == 48 and n[0] == "8":
        blocos = [n[i:i + 12] for i in range(0, 48, 12)]
        calc = _mod10 if n[2] in "67" else _mod11_arrecadacao
        for b in blocos:
            if calc(b[:11]) != int(b[11]):
                raise BoletoInvalido("um dos blocos não confere: confira a digitação")
        return _arrecadacao("".join(b[:11] for b in blocos), hoje)
    if len(n) == 47:
        c1, c2, c3 = n[0:10], n[10:21], n[21:32]
        for c in (c1, c2, c3):
            if _mod10(c[:-1]) != int(c[-1]):
                raise BoletoInvalido("um dos campos não confere: confira a digitação")
        barras = n[0:4] + n[32] + n[33:47] + c1[4:9] + c2[:10] + c3[:10]
        return _bancario(barras, hoje)
    raise BoletoInvalido("não parece um boleto: a linha digitável tem 47 ou 48 números")


# ---- PDF do boleto: procura a linha digitável no texto, sem bibliotecas ----
_LINHA = re.compile(r"(?<!\d)(\d{5}[.\s]?\d{5}\s*\d{5}[.\s]?\d{6}\s*\d{5}[.\s]?\d{6}\s*\d\s*\d{14})(?!\d)"
                    r"|(?<!\d)(8\d{10}[-\s]?\d\s*\d{11}[-\s]?\d\s*\d{11}[-\s]?\d\s*\d{11}[-\s]?\d)(?!\d)")


def _textos_pdf(dados: bytes) -> list[str]:
    textos = [dados.decode("latin-1")]
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", dados, re.S):
        try:
            textos.append(zlib.decompress(m.group(1)).decode("latin-1"))
        except zlib.error:
            pass
    saida = []
    for t in textos:
        # texto dentro de (..) Tj / [..] TJ: junta os pedaços
        partes = re.findall(r"\(((?:\\.|[^\\)])*)\)", t)
        saida.append(" ".join(partes))
        saida.append(t)
    return saida


def ler_pdf(dados: bytes, hoje: date | None = None) -> dict:
    if not dados.startswith(b"%PDF"):
        raise BoletoInvalido("o arquivo não é um PDF")
    for t in _textos_pdf(dados):
        for m in _LINHA.finditer(t):
            try:
                return ler(m.group(0), hoje)
            except BoletoInvalido:
                continue
    raise BoletoInvalido("não achei a linha digitável no PDF: copie e cole a linha do boleto")
