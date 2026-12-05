import json
from datetime import date
from decimal import Decimal

import pytest

from meu_din_din.privacidade import (
    Anonimizador,
    Configuracao,
    ConsultaEstabelecimento,
    EnvioBloqueado,
    IADesligada,
    PesquisaWeb,
    PortaoDeSaida,
    RegistroAuditoria,
    ResumoAgregado,
    detectar_dados_sensiveis,
)
from meu_din_din.privacidade.alertas import Alerta, Alertador
from meu_din_din.privacidade.mensagens import MensagemInvalida
from meu_din_din.privacidade.portao import exigir_https


# ---------- Anonimizador (P3) ----------

@pytest.mark.parametrize(
    "texto, tipo",
    [
        ("PIX ENVIADO 123.456.789-09", "CPF"),
        ("TED 12.345.678/0001-95", "CNPJ"),
        ("COMPRA CARTAO 4111 1111 1111 1111", "CARTAO"),
        ("FINAL ****1234", "CARTAO"),
        ("PIX fulano@exemplo.com", "EMAIL"),
        ("PIX (11) 98765-4321", "FONE"),
        ("TRANSF AG 1234 CC 56789-0", "CONTA"),
        ("PIX 123e4567-e89b-12d3-a456-426614174000", "CHAVE"),
        ("PROTOCOLO 98765432", "NUM"),
    ],
)
def test_anonimiza_cada_tipo(texto, tipo):
    a = Anonimizador()
    saida = a.anonimizar(texto)
    assert f"[{tipo}_" in saida
    assert detectar_dados_sensiveis(saida) == []
    assert a.restaurar(saida) == texto


def test_mantem_o_que_ajuda_a_classificar():
    a = Anonimizador()
    assert a.anonimizar("IFOOD *RESTAURANTE SP") == "IFOOD *RESTAURANTE SP"
    assert a.anonimizar("PAG*JOSE123") == "PAG*JOSE123"


def test_nomes_protegidos_com_e_sem_acento():
    a = Anonimizador(nomes_protegidos=["João da Silva"])
    saida = a.anonimizar("PIX RECEBIDO JOAO DA SILVA")
    assert "JOAO" not in saida.upper()
    assert "[NOME_" in saida


def test_mesmo_dado_vira_mesmo_codigo():
    a = Anonimizador()
    x = a.anonimizar("PIX 123.456.789-09")
    y = a.anonimizar("PIX 12345678909")
    assert x == y


def test_chaves_diferentes_geram_codigos_diferentes():
    assert Anonimizador().anonimizar("123.456.789-09") != Anonimizador().anonimizar(
        "123.456.789-09"
    )


# ---------- Mensagens (P1, P2) ----------

def test_descricao_longa_e_recusada():
    with pytest.raises(MensagemInvalida):
        ConsultaEstabelecimento("x" * 500, Decimal("1"), date(2026, 12, 1))


def test_resumo_com_categorias_demais_e_recusado():
    totais = {f"cat{i}": Decimal(i) for i in range(100)}
    with pytest.raises(MensagemInvalida):
        ResumoAgregado.de_dicionario("2026-11", totais)


# ---------- Portão de saída ----------

@pytest.fixture
def ambiente(tmp_path):
    enviados = []

    def transporte(conteudo):
        enviados.append(conteudo)
        return {"categoria": "Transferência", "nota": "pagamento para [ALVO]"}

    config = Configuracao(nomes_protegidos=["Carlos Teste"], pasta_dados=tmp_path)
    portao = PortaoDeSaida(config, transporte)
    return portao, enviados, config


def test_envio_anonimizado_e_registrado(ambiente):
    portao, enviados, _ = ambiente
    msg = ConsultaEstabelecimento("PIX CARLOS TESTE 123.456.789-09", Decimal("45.90"),
                                  date(2026, 11, 12))
    portao.enviar(msg, "classificar_lancamento")
    saiu = json.dumps(enviados[0])
    assert "123.456.789-09" not in saiu and "CARLOS" not in saiu.upper()
    assert enviados[0]["valor"] == "45.90"
    entradas = portao.auditoria.entradas()
    assert entradas[-1]["evento"] == "enviado"
    assert entradas[-1]["conteudo"] == enviados[0]


def test_resposta_e_restaurada_localmente(tmp_path):
    def transporte(conteudo):
        return f"Isso parece um PIX para {conteudo['descricao'].split()[-1]}"

    portao = PortaoDeSaida(Configuracao(pasta_dados=tmp_path), transporte)
    r = portao.enviar(
        ConsultaEstabelecimento("PIX 123.456.789-09", Decimal("10"), date(2026, 1, 1)), "classificar_lancamento"
    )
    assert r.endswith("123.456.789-09")


def test_ia_desligada_nao_envia_nada(ambiente):
    portao, enviados, config = ambiente
    config.ia_habilitada = False
    with pytest.raises(IADesligada):
        portao.enviar(PesquisaWeb("IFOOD"), "pesquisar_estabelecimento")
    assert enviados == []
    assert portao.auditoria.entradas()[-2]["evento"] == "ia_desligada"


@pytest.mark.parametrize("coisa", ["texto livre", b"OFXHEADER:100", {"descricao": "x"}])
def test_tipos_fora_da_lista_sao_bloqueados(ambiente, coisa):
    portao, enviados, _ = ambiente
    with pytest.raises(EnvioBloqueado):
        portao.enviar(coisa, "classificar_lancamento")
    assert enviados == []


def test_pesquisa_web_pode_ser_desligada(ambiente):
    portao, enviados, config = ambiente
    config.pesquisa_web_habilitada = False
    with pytest.raises(EnvioBloqueado):
        portao.enviar(PesquisaWeb("PADARIA"), "pesquisar_estabelecimento")
    assert enviados == []


def test_segunda_verificacao_bloqueia_o_que_escapar(ambiente, monkeypatch):
    portao, enviados, _ = ambiente
    # Simula uma falha no anonimizador: ele devolve o texto sem mexer.
    monkeypatch.setattr(portao.anonimizador, "anonimizar", lambda t: t)
    with pytest.raises(EnvioBloqueado, match="P4"):
        portao.enviar(
            ConsultaEstabelecimento("PIX 123.456.789-09", Decimal("1"), date(2026, 1, 1)), "classificar_lancamento"
        )
    assert enviados == []
    bloqueio = portao.auditoria.entradas()[-2]
    assert bloqueio["evento"] == "bloqueado" and bloqueio["conteudo"] is None


def test_resumo_agregado_sai_so_com_totais(ambiente):
    portao, enviados, _ = ambiente
    resumo = ResumoAgregado.de_dicionario(
        "2026-11", {"Delivery": Decimal("820.00"), "Mercado": Decimal("1200.50")}
    )
    portao.enviar(resumo, "analise_mensal")
    assert enviados[0]["totais"] == {"Delivery": "820.00", "Mercado": "1200.50"}


def test_exige_https():
    assert exigir_https("https://api.anthropic.com")
    with pytest.raises(EnvioBloqueado):
        exigir_https("http://api.anthropic.com")


# ---------- Auditoria (P6) ----------

def test_registro_detecta_alteracao(tmp_path):
    reg = RegistroAuditoria(tmp_path / "a.jsonl")
    for i in range(3):
        reg.registrar("enviado", f"f{i}", {"n": i})
    assert reg.verificar() == (True, None)

    linhas = reg.arquivo.read_text(encoding="utf-8").splitlines()
    adulterada = json.loads(linhas[1])
    adulterada["conteudo"] = {"n": 999}
    linhas[1] = json.dumps(adulterada, ensure_ascii=False)
    reg.arquivo.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    assert reg.verificar() == (False, 2)


def test_registro_detecta_linha_apagada(tmp_path):
    reg = RegistroAuditoria(tmp_path / "a.jsonl")
    for i in range(3):
        reg.registrar("enviado", f"f{i}", {"n": i})
    linhas = reg.arquivo.read_text(encoding="utf-8").splitlines()
    del linhas[1]
    reg.arquivo.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    assert reg.verificar() == (False, 2)


# ---------- Consulta não pedida (P9) ----------

class CanalFalso:
    def __init__(self, nome, falhar=False):
        self.nome, self.falhar, self.recebidos = nome, falhar, []

    def enviar(self, alerta):
        if self.falhar:
            raise ConnectionError("fora do ar")
        self.recebidos.append(alerta)


def _portao_com_alertas(tmp_path, *canais):
    enviados = []
    portao = PortaoDeSaida(Configuracao(pasta_dados=tmp_path), enviados.append,
                           alertador=Alertador(list(canais)))
    return portao, enviados


def test_finalidade_nao_autorizada_bloqueia_e_avisa_nos_dois_canais(tmp_path):
    email, zap = CanalFalso("email"), CanalFalso("whatsapp")
    portao, enviados = _portao_com_alertas(tmp_path, email, zap)
    with pytest.raises(EnvioBloqueado, match="P9"):
        portao.enviar(PesquisaWeb("IFOOD"), "coleta_misteriosa")
    assert enviados == []
    assert len(email.recebidos) == 1 and len(zap.recebidos) == 1
    assert "coleta_misteriosa" in zap.recebidos[0].texto()


def test_todo_bloqueio_tambem_avisa(tmp_path):
    email, zap = CanalFalso("email"), CanalFalso("whatsapp")
    portao, _ = _portao_com_alertas(tmp_path, email, zap)
    with pytest.raises(EnvioBloqueado):
        portao.enviar(b"OFXHEADER:100", "classificar_lancamento")
    assert len(email.recebidos) == 1 and len(zap.recebidos) == 1


def test_alerta_nao_leva_dado_pessoal(tmp_path, monkeypatch):
    email = CanalFalso("email")
    portao, _ = _portao_com_alertas(tmp_path, email)
    monkeypatch.setattr(portao.anonimizador, "anonimizar", lambda t: t)
    with pytest.raises(EnvioBloqueado):
        portao.enviar(ConsultaEstabelecimento("PIX 123.456.789-09", Decimal("1"),
                                              date(2026, 1, 1)), "classificar_lancamento")
    assert "123.456.789-09" not in email.recebidos[0].texto()


def test_canal_que_falha_nao_impede_o_outro_e_fica_registrado(tmp_path):
    email, zap = CanalFalso("email", falhar=True), CanalFalso("whatsapp")
    portao, enviados = _portao_com_alertas(tmp_path, email, zap)
    with pytest.raises(EnvioBloqueado):
        portao.enviar(PesquisaWeb("IFOOD"), "nao_pedida")
    assert enviados == [] and len(zap.recebidos) == 1
    registro = portao.auditoria.entradas()[-1]
    assert registro["evento"] == "alerta"
    assert registro["conteudo"]["email"].startswith("falhou")
    assert registro["conteudo"]["whatsapp"] == "ok"


def test_consulta_autorizada_nao_avisa(tmp_path):
    email = CanalFalso("email")
    portao, enviados = _portao_com_alertas(tmp_path, email)
    portao.enviar(PesquisaWeb("IFOOD"), "pesquisar_estabelecimento")
    assert len(enviados) == 1 and email.recebidos == []
