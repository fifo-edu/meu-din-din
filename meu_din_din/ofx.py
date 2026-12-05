"""Leitor de arquivos OFX (versões 1.x em SGML e 2.x em XML).

Os bancos brasileiros exportam OFX de jeitos bem diferentes: tags sem
fechamento, CHARSET 1252, valores com vírgula, datas com fuso entre colchetes.
Este leitor é tolerante a tudo isso e não depende de bibliotecas externas.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation


class OFXInvalido(ValueError):
    pass


@dataclass
class Transacao:
    data: date
    valor_centavos: int
    tipo: str
    fitid: str
    descricao: str
    memo: str


@dataclass
class Extrato:
    tipo_conta: str          # "conta" ou "cartao"
    numero_conta: str        # ACCTID, como veio
    agencia: str
    codigo_banco: str        # BANKID (COMPE), quando houver
    moeda: str
    transacoes: list[Transacao] = field(default_factory=list)
    saldo_centavos: int | None = None
    saldo_data: date | None = None


@dataclass
class ArquivoOFX:
    org: str
    fid: str
    extratos: list[Extrato]


# ---------- decodificação ----------

def _decodificar(bruto: bytes) -> str:
    cabeca = bruto[:600].decode("ascii", errors="ignore").upper()
    candidatos: list[str] = []
    m = re.search(r'ENCODING="?([A-Z0-9-]+)', cabeca)
    if m and "UTF" in m.group(1):
        candidatos.append("utf-8")
    if re.search(r"CHARSET:\s*1252", cabeca) or "WINDOWS-1252" in cabeca:
        candidatos.append("cp1252")
    if re.search(r"CHARSET:\s*(ISO-?8859-?1|8859-1)", cabeca):
        candidatos.append("latin-1")
    candidatos += ["utf-8", "cp1252", "latin-1"]
    for enc in candidatos:
        try:
            return bruto.decode(enc)
        except UnicodeDecodeError:
            continue
    raise OFXInvalido("não foi possível decodificar o arquivo")


# ---------- árvore tolerante ----------

class _No:
    __slots__ = ("tag", "filhos", "valores")

    def __init__(self, tag: str):
        self.tag = tag
        self.filhos: list[_No] = []
        self.valores: dict[str, str] = {}

    def achar(self, tag: str) -> "_No | None":
        for f in self.filhos:
            if f.tag == tag:
                return f
            r = f.achar(tag)
            if r:
                return r
        return None

    def todos(self, tag: str) -> list["_No"]:
        achados = []
        for f in self.filhos:
            if f.tag == tag:
                achados.append(f)
            achados += f.todos(tag)
        return achados

    def valor(self, *caminho: str, padrao: str = "") -> str:
        no: _No | None = self
        for parte in caminho[:-1]:
            no = no.achar(parte) if no else None
        if not no:
            return padrao
        if caminho[-1] in no.valores:
            return no.valores[caminho[-1]]
        alvo = no.achar(caminho[-1])
        return alvo.valores.get("#", padrao) if alvo else padrao


# Tags que são sempre valores simples, mesmo quando vêm vazias e sem fechamento.
_FOLHAS = {
    "TRNTYPE", "DTPOSTED", "DTUSER", "TRNAMT", "FITID", "CHECKNUM", "REFNUM", "NAME",
    "MEMO", "PAYEEID", "SIC", "ACCTID", "BANKID", "BRANCHID", "ACCTTYPE", "CURDEF",
    "BALAMT", "DTASOF", "ORG", "FID", "DTSTART", "DTEND", "CODE", "SEVERITY",
    "MESSAGE", "DTSERVER", "LANGUAGE", "TRNUID",
}

_TOKEN = re.compile(r"<(/?)([A-Za-z0-9._]+)[^>]*>([^<]*)")


def _arvore(texto: str) -> _No:
    inicio = texto.upper().find("<OFX>")
    if inicio < 0:
        raise OFXInvalido("tag <OFX> não encontrada")
    raiz = _No("#raiz")
    pilha = [raiz]
    for fechando, tag, conteudo in _TOKEN.findall(texto[inicio:]):
        tag = tag.upper()
        valor = conteudo.strip()
        if fechando:
            # Fecha o agregado correspondente, se estiver na pilha.
            for i in range(len(pilha) - 1, 0, -1):
                if pilha[i].tag == tag:
                    del pilha[i:]
                    break
            continue
        if valor or tag in _FOLHAS:
            pilha[-1].valores[tag] = _desescapar(valor)
        else:
            novo = _No(tag)
            pilha[-1].filhos.append(novo)
            pilha.append(novo)
    return raiz


def _desescapar(v: str) -> str:
    return (v.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
             .replace("&apos;", "'").replace("&amp;", "&"))


# ---------- conversões ----------

def converter_valor(texto: str) -> int:
    """'-1.234,56', '1234.56', '-45,9' e '+10' viram centavos (int)."""
    t = texto.strip().replace(" ", "").replace("R$", "")
    if "," in t and "." in t:
        if t.rfind(",") > t.rfind("."):
            t = t.replace(".", "").replace(",", ".")
        else:
            t = t.replace(",", "")
    elif "," in t:
        t = t.replace(",", ".")
    try:
        return int((Decimal(t) * 100).quantize(Decimal("1")))
    except InvalidOperation as e:
        raise OFXInvalido(f"valor inválido: {texto!r}") from e


def converter_data(texto: str) -> date:
    m = re.match(r"\s*(\d{4})(\d{2})(\d{2})", texto)
    if not m:
        raise OFXInvalido(f"data inválida: {texto!r}")
    return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))


# ---------- leitura ----------

def ler(bruto: bytes) -> ArquivoOFX:
    raiz = _arvore(_decodificar(bruto))
    fi = raiz.achar("FI")
    org = fi.valores.get("ORG", "") if fi else ""
    fid = fi.valores.get("FID", "") if fi else ""

    extratos: list[Extrato] = []
    for tag, tipo in (("STMTRS", "conta"), ("CCSTMTRS", "cartao")):
        for rs in raiz.todos(tag):
            de = rs.achar("BANKACCTFROM") or rs.achar("CCACCTFROM")
            ex = Extrato(
                tipo_conta=tipo,
                numero_conta=(de.valores.get("ACCTID", "") if de else ""),
                agencia=(de.valores.get("BRANCHID", "") if de else ""),
                codigo_banco=(de.valores.get("BANKID", "") if de else ""),
                moeda=rs.valores.get("CURDEF", "BRL"),
            )
            for t in rs.todos("STMTTRN"):
                v = t.valores
                if "TRNAMT" not in v or "DTPOSTED" not in v:
                    continue
                ex.transacoes.append(Transacao(
                    data=converter_data(v["DTPOSTED"]),
                    valor_centavos=converter_valor(v["TRNAMT"]),
                    tipo=v.get("TRNTYPE", "OTHER"),
                    fitid=v.get("FITID", ""),
                    descricao=(v.get("NAME") or v.get("MEMO") or "").strip(),
                    memo=v.get("MEMO", "").strip(),
                ))
            bal = rs.achar("LEDGERBAL")
            if bal and "BALAMT" in bal.valores:
                ex.saldo_centavos = converter_valor(bal.valores["BALAMT"])
                if "DTASOF" in bal.valores:
                    ex.saldo_data = converter_data(bal.valores["DTASOF"])
            extratos.append(ex)
    if not extratos:
        raise OFXInvalido("nenhum extrato de conta ou cartão no arquivo")
    return ArquivoOFX(org=org, fid=fid, extratos=extratos)
