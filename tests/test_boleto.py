"""Boleto pelo padrão Febraban: linha digitável, código de barras, PDF e baixa pelo extrato."""

import base64
import zlib
from datetime import date

import pytest

from meu_din_din import boleto
from meu_din_din.boleto import BoletoInvalido, _mod10, _mod11_arrecadacao, _mod11_bancario
from meu_din_din.cofre import Cofre
from meu_din_din.servidor import API

HOJE = date(2026, 12, 9)


def fazer_bancario(banco="341", venc=date(2026, 12, 15), valor_centavos=23045, livre="1" * 25):
    fator = 1000 + (venc - date(2025, 2, 22)).days
    sem_dv = f"{banco}9{fator:04d}{valor_centavos:010d}{livre}"
    dv = _mod11_bancario(sem_dv)
    barras = sem_dv[:4] + str(dv) + sem_dv[4:]
    c1 = barras[:4] + barras[19:24]
    c2, c3 = barras[24:34], barras[34:44]
    linha = (c1 + str(_mod10(c1)) + c2 + str(_mod10(c2)) + c3 + str(_mod10(c3)) + barras[4] + barras[5:19])
    return barras, linha


def fazer_arrecadacao(segmento="3", valor_centavos=18790, venc="20261220"):
    corpo = f"8{segmento}8" + f"{valor_centavos:011d}" + "0048" + venc + "12345678901234567"
    corpo = corpo[:43]
    dv = _mod11_arrecadacao(corpo)
    barras = corpo[:3] + str(dv) + corpo[3:]
    blocos = [barras[i:i + 11] for i in range(0, 44, 11)]
    linha = "".join(b + str(_mod11_arrecadacao(b)) for b in blocos)
    return barras, linha


def test_linha_digitavel_bancaria():
    barras, linha = fazer_bancario()
    fmt = f"{linha[:5]}.{linha[5:10]} {linha[10:15]}.{linha[15:21]} {linha[21:26]}.{linha[26:32]} {linha[32]} {linha[33:]}"
    r = boleto.ler(fmt, HOJE)
    assert r == {"tipo": "bancario", "codigo_barras": barras, "banco_codigo": "341", "emissor": "Itaú",
                 "valor": 230.45, "vencimento": "2026-12-15"}
    assert boleto.ler(barras, HOJE) == r                        # código de barras dá o mesmo resultado


def test_fator_do_primeiro_ciclo():
    # vencimento em 2024 (fator antigo, antes da virada de 2025)
    venc = date(2024, 5, 10)
    fator = (venc - date(1997, 10, 7)).days
    sem_dv = f"0019{fator:04d}{1000:010d}" + "2" * 25
    dv = _mod11_bancario(sem_dv)
    barras = sem_dv[:4] + str(dv) + sem_dv[4:]
    assert boleto.ler(barras, date(2024, 5, 1))["vencimento"] == "2024-05-10"


def test_erros_de_digitacao():
    _, linha = fazer_bancario()
    errada = linha[:12] + str((int(linha[12]) + 1) % 10) + linha[13:]
    with pytest.raises(BoletoInvalido):
        boleto.ler(errada, HOJE)
    with pytest.raises(BoletoInvalido):
        boleto.ler("123", HOJE)


def test_conta_de_consumo():
    barras, linha = fazer_arrecadacao()
    r = boleto.ler(linha, HOJE)
    assert r["tipo"] == "arrecadacao" and r["emissor"] == "Energia elétrica e gás"
    assert r["valor"] == 187.90 and r["vencimento"] == "2026-12-20" and r["codigo_barras"] == barras


def _pdf(texto: str) -> bytes:
    conteudo = zlib.compress(f"BT /F1 9 Tf 10 10 Td ({texto}) Tj ET".encode("latin-1"))
    return (b"%PDF-1.4\n1 0 obj << /Length " + str(len(conteudo)).encode() + b" /Filter /FlateDecode >>\nstream\n"
            + conteudo + b"\nendstream\nendobj\n%%EOF")


def test_pdf_do_boleto():
    _, linha = fazer_bancario(valor_centavos=9990)
    fmt = f"{linha[:5]}.{linha[5:10]} {linha[10:15]}.{linha[15:21]} {linha[21:26]}.{linha[26:32]} {linha[32]} {linha[33:]}"
    assert boleto.ler_pdf(_pdf("Recibo do pagador  " + fmt), HOJE)["valor"] == 99.90
    with pytest.raises(BoletoInvalido):
        boleto.ler_pdf(_pdf("sem boleto aqui"), HOJE)


def test_lancar_e_baixar_pelo_extrato(tmp_path):
    from tests.test_backend import OFX_SGML
    from meu_din_din.importador import importar_bytes
    api = API(Cofre(tmp_path / "c.mdd", "senha-de-teste-123"), tmp_path)
    api._hoje = lambda: date(2026, 11, 20)
    barras, linha = fazer_bancario(venc=date(2026, 11, 28), valor_centavos=31872)
    r = api.ler_boleto({"pdf": base64.b64encode(_pdf(linha)).decode()})
    assert r["valor"] == 318.72 and not r["ja_lancado"]
    api.salvar_divida({"nome": "Boleto Itaú", "saldo": r["valor"], "canal": "boleto", "vencimento": r["vencimento"],
                       "codigo_barras": r["codigo_barras"]})
    assert api.ler_boleto({"texto": linha})["ja_lancado"]
    with pytest.raises(ValueError):
        api.salvar_divida({"nome": "De novo", "saldo": 1, "canal": "boleto", "codigo_barras": barras})
    assert [d["nome"] for d in api.dividas()] == ["Boleto Itaú"]
    importar_bytes(api.cofre, OFX_SGML, "a.ofx")      # traz um débito de 318,72 em 25/11
    assert api.dividas() == []


def test_amostra_de_paridade_em_dia():
    """amostras/boletos_esperado.json (usado pelo teste do celular) continua igual ao Python."""
    import json
    from pathlib import Path
    d = json.loads((Path(__file__).resolve().parent.parent / "amostras" / "boletos_esperado.json").read_text(encoding="utf-8"))
    for c in d["casos"]:
        if "erro" in c:
            with pytest.raises(BoletoInvalido, match=c["erro"]):
                boleto.ler(c["entrada"], date.fromisoformat(c["hoje"]))
        else:
            assert boleto.ler(c["entrada"], date.fromisoformat(c["hoje"])) == c["esperado"]
    assert boleto.ler_pdf(base64.b64decode(d["pdf"]), HOJE) == d["pdf_esperado"]
