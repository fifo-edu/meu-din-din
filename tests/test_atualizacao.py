import json

from meu_din_din.atualizacao import Atualizador, URL_PADRAO
from meu_din_din.privacidade.auditoria import RegistroAuditoria

MANIFESTO = {
    "versao": "0.2.0", "notas": "Botão de importar.",
    "pagina": "https://github.com/fifo-edu/meu-din-din-versoes/releases/latest",
    "downloads": {"windows": "https://github.com/x/v0.2.0/MeuDinDin-0.2.0-windows-instalador.exe",
                  "linux": "http://inseguro.example/x.deb"},
}


def _fonte(dados, pedidos):
    def baixar(url):
        pedidos.append(url)
        if isinstance(dados, Exception):
            raise dados
        return json.dumps(dados).encode()
    return baixar


def test_avisa_versao_nova_sem_enviar_nada(tmp_path):
    pedidos = []
    a = Atualizador(tmp_path, versao_atual="0.1.2", baixar=_fonte(MANIFESTO, pedidos), sistema="windows")
    e = a.verificar()
    assert pedidos == [URL_PADRAO]                        # só lê o endereço fixo, sem parâmetros
    assert e["nova"]["versao"] == "0.2.0" and e["nova"]["link"].endswith("windows-instalador.exe")
    reg = RegistroAuditoria(tmp_path / "auditoria_saidas.jsonl")
    ent = reg.entradas()[-1]
    assert ent["finalidade"] == "verificar_atualizacao" and ent["conteudo"]["dados_enviados"] == "nenhum"
    assert reg.verificar()[0]


def test_link_sem_https_cai_na_pagina(tmp_path):
    a = Atualizador(tmp_path, versao_atual="0.1.2", baixar=_fonte(MANIFESTO, []), sistema="linux")
    assert a.verificar()["nova"]["link"] == MANIFESTO["pagina"]


def test_mesma_versao_ou_mais_antiga_nao_avisa(tmp_path):
    for v in ("0.2.0", "0.10.0"):
        a = Atualizador(tmp_path, versao_atual=v, baixar=_fonte(MANIFESTO, []), sistema="windows")
        assert a.verificar()["nova"] is None


def test_desligado_nao_consulta(tmp_path):
    pedidos = []
    a = Atualizador(tmp_path, versao_atual="0.1.2", baixar=_fonte(MANIFESTO, pedidos))
    assert a.definir(False)["ligado"] is False
    assert a.verificar()["nova"] is None and pedidos == []
    assert Atualizador(tmp_path).ligado is False            # a escolha fica gravada
    assert a.definir(True)["ligado"] is True


def test_falha_e_manifesto_invalido_sao_registrados(tmp_path):
    a = Atualizador(tmp_path, versao_atual="0.1.2", baixar=_fonte(OSError("sem internet"), []))
    e = a.verificar()
    assert e["nova"] is None and e["erro"]
    b = Atualizador(tmp_path, versao_atual="0.1.2", baixar=_fonte({"versao": "<script>"}, []))
    assert b.verificar()["nova"] is None
    eventos = [x["evento"] for x in RegistroAuditoria(tmp_path / "auditoria_saidas.jsonl").entradas()]
    assert eventos == ["falhou", "falhou"]
