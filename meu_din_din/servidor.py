"""Servidor local: entrega o frontend e a API.

Camadas de segurança:
  - escuta só em 127.0.0.1 (nada de fora da máquina alcança)
  - recusa pedidos cujo Host não seja 127.0.0.1/localhost (contra DNS rebinding)
  - alterações (POST) exigem um token que muda a cada vez que o servidor sobe e
    só é entregue dentro da própria página
  - cabeçalhos que impedem a página de carregar ou enviar algo para fora (CSP)
"""

from __future__ import annotations

import base64
import hashlib
import binascii
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import boleto, categorias, cobranca, ofertas
from .cofre import Cofre
from .importador import importar_bytes

# Fora da meta de gastos variáveis: contas fixas, receitas, faturas, investimentos e transferências.
CATEGORIAS_FIXAS = tuple(sorted(categorias.FIXAS | categorias.FORA_DOS_GASTOS | {"Transferência"}))

# Lançamentos de encargos do cheque especial (juros, IOF) na conta corrente.
ENCARGOS = re.compile(r"JUROS|IOF|ENCARGO|CHEQUE ESPECIAL|LIMITE", re.I)

MAX_IMPORTAR = 20 * 1024 * 1024   # um OFX em base64 dentro de JSON

PASTA_WEB = Path(__file__).resolve().parent.parent / "web"

CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
       "base-uri 'none'; form-action 'self'")


def _intervalo(de: str | None, ate: str | None) -> tuple[str, str] | None:
    """Período personalizado: datas AAAA-MM-DD, com início antes do fim."""
    if not de and not ate:
        return None
    for d in (de, ate):
        if not d or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
            raise ValueError("de e ate devem ser AAAA-MM-DD")
        date.fromisoformat(d)
    if de > ate:
        raise ValueError("a data inicial deve vir antes da final")
    return de, ate


def _reais(centavos: int | None) -> float | None:
    return None if centavos is None else centavos / 100


class API:
    """Consultas usadas pelo frontend. Separadas do HTTP para facilitar os testes."""

    def __init__(self, cofre: Cofre, pasta_dados: Path | None = None, pasta_importar: Path | None = None,
                 atualizador=None, ponte_url: str | None = None, requisitar_mp=None, requisitar_ponte=None):
        self.cofre = cofre
        self.ponte_url = ponte_url
        self._req_mp = requisitar_mp or cobranca._requisitar
        self._req_ponte = requisitar_ponte or cobranca._requisitar_ponte
        self._conexao_pendente: str | None = None
        self.atualizador = atualizador
        self.pasta_dados = pasta_dados
        self.pasta_importar = pasta_importar

    def atualizacao(self) -> dict:
        if self.atualizador is None:
            return {"ligado": False, "disponivel": False}
        return {"disponivel": True, **self.atualizador.estado()}

    def configurar_atualizacao(self, ligado) -> dict:
        if self.atualizador is None:
            raise LookupError("este servidor não procura atualizações")
        if not isinstance(ligado, bool):
            raise ValueError("ligado deve ser verdadeiro ou falso")
        return {"disponivel": True, **self.atualizador.definir(ligado)}

    def verificar_atualizacao(self) -> dict:
        if self.atualizador is None:
            raise LookupError("este servidor não procura atualizações")
        return {"disponivel": True, **self.atualizador.verificar()}

    # ---- Dívidas, separadas por canal ----
    # Automáticas: conta corrente com saldo negativo (até ser coberta) e fatura de cartão em aberto
    # (só conta no total quando atrasada). À mão: empréstimos, boletos etc. Links a pagar: pessoas.
    def _hoje(self) -> date:
        return date.today()

    def dividas(self) -> list[dict]:
        hoje = self._hoje()
        cfg = {r["conta_id"]: r for r in self.cofre.consultar("SELECT * FROM dividas WHERE conta_id IS NOT NULL")}
        res: list[dict] = []

        def item(**k):
            classe = k.pop("classe_salva", None) or ("atrasada" if k["atrasada"] else "em_dia")
            base = {"id": None, "conta_id": None, "juros": None, "parcela": None, "pagas": None, "total": None,
                    "encargos_30d": None, "vencimento": None, "cobranca_id": None}
            base.update(k)
            base["classificacao"] = classe
            base["classificacao_auto"] = not k.get("_salva", False)
            base.pop("_salva", None)
            if "no_total" not in k:
                base["no_total"] = True
            return base

        for c in self.contas():
            if (c["saldo"] or 0) >= 0:
                continue
            g = cfg.get(c["id"], {})
            if c["tipo"] == "conta":
                desde = (date.fromisoformat(c["saldo_data"]) if c["saldo_data"] else hoje) - timedelta(days=30)
                encargos = sum(-l["valor_centavos"] for l in self.cofre.consultar(
                    "SELECT valor_centavos, descricao FROM lancamentos WHERE conta_id=? AND data>=? AND valor_centavos<0",
                    (c["id"], desde.isoformat())) if ENCARGOS.search(l["descricao"] or ""))
                res.append(item(origem="cheque_especial", canal="conta", conta_id=c["id"],
                                nome=f"Cheque especial · {c['nome']}", saldo=round(-c["saldo"], 2),
                                juros=g.get("juros_mes"), encargos_30d=_reais(encargos), atrasada=False,
                                classe_salva=g.get("classificacao"), _salva=bool(g.get("classificacao"))))
            else:
                dia = int(g["vencimento"]) if (g.get("vencimento") or "").isdigit() else None
                atrasada = False
                if dia:
                    import calendar
                    venc = hoje.replace(day=min(dia, calendar.monthrange(hoje.year, hoje.month)[1]))
                    if hoje > venc:
                        atrasada = not self.cofre.consultar(
                            "SELECT 1 FROM lancamentos WHERE categoria='Pagamento de fatura' AND data>=? LIMIT 1",
                            ((venc - timedelta(days=15)).isoformat(),))
                classe = g.get("classificacao") or ("atrasada" if atrasada else "em_dia")
                res.append(item(origem="cartao", canal="cartao", conta_id=c["id"], nome=f"Fatura · {c['nome']}",
                                saldo=round(-c["saldo"], 2), juros=g.get("juros_mes"),
                                vencimento=str(dia) if dia else None, atrasada=atrasada,
                                classe_salva=g.get("classificacao"), _salva=bool(g.get("classificacao")),
                                no_total=classe != "em_dia"))
        pagos = self._boletos_pagos()
        for r in self.cofre.consultar("SELECT * FROM dividas WHERE conta_id IS NULL ORDER BY id"):
            if r["id"] in pagos:
                continue
            venc = r["vencimento"] if r["vencimento"] and re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["vencimento"]) else None
            res.append(item(origem="manual", canal=r["canal"] or "emprestimo", id=r["id"], nome=r["nome"],
                            saldo=_reais(r["saldo_centavos"]), juros=r["juros_mes"],
                            parcela=_reais(r["parcela_centavos"]), pagas=r["pagas"], total=r["total"],
                            vencimento=venc, atrasada=bool(venc and venc < hoje.isoformat()),
                            classe_salva=r["classificacao"], _salva=bool(r["classificacao"])))
        for c in self.cofre.consultar("SELECT * FROM cobrancas WHERE sentido='pagar' AND status='aberta' ORDER BY id"):
            res.append(item(origem="link", canal="pessoa", cobranca_id=c["id"],
                            nome=(f"{c['pessoa']} · " if c["pessoa"] else "") + c["descricao"],
                            saldo=_reais(c["valor_centavos"]), atrasada=False))
        for d in res:
            d.pop("atrasada", None)
        return res

    def _boletos_pagos(self) -> set[int]:
        """Boletos lidos (com código de barras) cujo pagamento já aparece no extrato: mesmo valor,
        de 45 dias antes do vencimento em diante. Cada lançamento quita um boleto só."""
        pagos, usados = set(), set()
        for b in self.cofre.consultar("SELECT id, saldo_centavos, vencimento, atualizado FROM dividas"
                                      " WHERE conta_id IS NULL AND codigo_barras IS NOT NULL"
                                      " ORDER BY COALESCE(vencimento, atualizado), id"):
            ref = (b["vencimento"] or b["atualizado"])[:10]
            desde = (date.fromisoformat(ref) - timedelta(days=45)).isoformat()
            for l in self.cofre.consultar("SELECT id FROM lancamentos WHERE valor_centavos=? AND data>=? ORDER BY data, id",
                                          (-b["saldo_centavos"], desde)):
                if l["id"] not in usados:
                    usados.add(l["id"])
                    pagos.add(b["id"])
                    break
        return pagos

    def ler_boleto(self, d: dict) -> dict:
        if d.get("pdf"):
            try:
                bruto = base64.b64decode(d["pdf"], validate=True)
            except (binascii.Error, ValueError):
                raise ValueError("arquivo inválido") from None
            r = boleto.ler_pdf(bruto, self._hoje())
        else:
            r = boleto.ler(str(d.get("texto") or ""), self._hoje())
        r["ja_lancado"] = bool(self.cofre.consultar("SELECT 1 FROM dividas WHERE codigo_barras=?", (r["codigo_barras"],)))
        return r

    CANAIS = ("conta", "cartao", "boleto", "emprestimo", "pessoa", "outro")
    CLASSES = ("em_dia", "atrasada", "negociando", "acordo")

    def salvar_divida(self, d: dict) -> list[dict]:
        def num(chave, minimo=0.0, maximo=1e9, obrigatorio=False):
            v = d.get(chave)
            if v in (None, ""):
                if obrigatorio:
                    raise ValueError(f"informe {chave}")
                return None
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not (minimo <= v <= maximo):
                raise ValueError(f"valor inválido em {chave}")
            return v
        juros = num("juros", 0, 100)
        classe = d.get("classificacao") or None
        if classe is not None and classe not in self.CLASSES:
            raise ValueError("classificação inválida")
        agora = datetime.now().isoformat(timespec="seconds")
        with self.cofre.trava:
            if d.get("conta_id") is not None:          # ajustes de conta (cheque especial) ou cartão
                conta = int(d["conta_id"])
                linha = self.cofre.consultar("SELECT tipo FROM contas WHERE id=?", (conta,))
                if not linha:
                    raise LookupError("conta não encontrada")
                atual = (self.cofre.consultar("SELECT * FROM dividas WHERE conta_id=?", (conta,)) or [{}])[0]
                venc = atual.get("vencimento")
                if "vencimento" in d:
                    v = d["vencimento"]
                    if v in (None, ""):
                        venc = None
                    elif isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 31:
                        venc = str(v)
                    else:
                        raise ValueError("dia de vencimento inválido (1 a 31)")
                valores = (juros if "juros" in d else atual.get("juros_mes"),
                           classe if "classificacao" in d else atual.get("classificacao"), venc)
                self.cofre.conexao.execute(
                    "INSERT INTO dividas (nome, juros_mes, classificacao, vencimento, conta_id, canal, atualizado)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(conta_id) DO UPDATE SET juros_mes=excluded.juros_mes,"
                    " classificacao=excluded.classificacao, vencimento=excluded.vencimento, atualizado=excluded.atualizado",
                    ("Cartão" if linha[0]["tipo"] == "cartao" else "Cheque especial", *valores, conta,
                     "cartao" if linha[0]["tipo"] == "cartao" else "conta", agora))
            else:
                nome = str(d.get("nome") or "").strip()
                if not 1 <= len(nome) <= 80:
                    raise ValueError("dê um nome à dívida (até 80 letras)")
                canal = d.get("canal") or "emprestimo"
                if canal not in self.CANAIS:
                    raise ValueError("canal inválido")
                venc = d.get("vencimento") or None
                if venc is not None:
                    if not isinstance(venc, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", venc):
                        raise ValueError("vencimento deve ser AAAA-MM-DD")
                    date.fromisoformat(venc)
                saldo = num("saldo", 0, 1e9, obrigatorio=True)
                parcela = num("parcela", 0.01, 1e8)
                pagas, total = num("pagas", 0, 1200), num("total", 1, 1200)
                if pagas is not None and total is not None and pagas > total:
                    raise ValueError("parcelas pagas maior que o total")
                barras = d.get("codigo_barras") or None
                if barras is not None:
                    if not isinstance(barras, str) or not re.fullmatch(r"\d{44}", barras):
                        raise ValueError("código de barras inválido")
                    if not d.get("id") and self.cofre.consultar("SELECT 1 FROM dividas WHERE codigo_barras=?", (barras,)):
                        raise ValueError("esse boleto já está lançado")
                valores = (nome, round(saldo * 100), juros, None if parcela is None else round(parcela * 100),
                           None if pagas is None else int(pagas), None if total is None else int(total), agora,
                           canal, classe, venc, barras)
                if d.get("id"):
                    cur = self.cofre.conexao.execute(
                        "UPDATE dividas SET nome=?, saldo_centavos=?, juros_mes=?, parcela_centavos=?, pagas=?,"
                        " total=?, atualizado=?, canal=?, classificacao=?, vencimento=?, codigo_barras=COALESCE(?, codigo_barras)"
                        " WHERE id=? AND conta_id IS NULL",
                        (*valores, int(d["id"])))
                    if not cur.rowcount:
                        raise LookupError("dívida não encontrada")
                else:
                    self.cofre.conexao.execute(
                        "INSERT INTO dividas (nome, saldo_centavos, juros_mes, parcela_centavos, pagas, total,"
                        " atualizado, canal, classificacao, vencimento, codigo_barras) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", valores)
            self.cofre.salvar()
        return self.dividas()

    def apagar_divida(self, divida_id: int) -> list[dict]:
        with self.cofre.trava:
            cur = self.cofre.conexao.execute("DELETE FROM dividas WHERE id=? AND conta_id IS NULL", (divida_id,))
            if not cur.rowcount:
                raise LookupError("dívida não encontrada")
            self.cofre.salvar()
        return self.dividas()

    # ---- Link de pagamento (Mercado Pago da própria pessoa + servidor de aviso) ----
    def _auditoria(self):
        if not self.pasta_dados:
            return None
        from .privacidade.auditoria import RegistroAuditoria
        return RegistroAuditoria(Path(self.pasta_dados) / "auditoria_saidas.jsonl")

    def _ponte(self) -> cobranca.Ponte:
        if not self.ponte_url:
            raise LookupError("o link de pagamento ainda não está disponível nesta versão")
        return cobranca.Ponte(self.ponte_url, self._req_ponte, self._auditoria())

    def _mp(self) -> cobranca.MercadoPago:
        g = self.cofre.consultar("SELECT * FROM gateway WHERE nome='mercadopago'")
        if not g:
            raise LookupError("conecte sua conta Mercado Pago primeiro")
        g = g[0]
        if g["renovacao"] and g["expira"] and g["expira"] < (datetime.now() + timedelta(days=15)).isoformat():
            try:
                self._guardar_token(self._ponte().renovar(g["renovacao"]))
                g = self.cofre.consultar("SELECT * FROM gateway WHERE nome='mercadopago'")[0]
            except Exception:
                pass   # tenta de novo na próxima consulta; o token atual ainda vale
        return cobranca.MercadoPago(g["token"], self._req_mp, self._auditoria())

    def _guardar_token(self, t: dict, conta: str | None = None) -> None:
        token = str(t.get("access_token") or "")
        if not cobranca.token_valido(token):
            raise ValueError("o Mercado Pago devolveu um token inválido")
        expira = (datetime.now() + timedelta(seconds=int(t.get("expires_in") or 15552000))).isoformat(timespec="seconds")
        with self.cofre.trava:
            self.cofre.conexao.execute(
                "INSERT INTO gateway (nome, token, renovacao, expira, conta, conectado) VALUES ('mercadopago', ?, ?, ?, ?, ?)"
                " ON CONFLICT(nome) DO UPDATE SET token=excluded.token, renovacao=excluded.renovacao,"
                " expira=excluded.expira, conta=COALESCE(excluded.conta, gateway.conta)",
                (token, t.get("refresh_token"), expira, conta, datetime.now().isoformat(timespec="seconds")))
            self.cofre.salvar()

    def cobrancas(self) -> dict:
        g = self.cofre.consultar("SELECT conta, conectado FROM gateway WHERE nome='mercadopago'")
        itens = [{"id": c["id"], "sentido": c["sentido"], "descricao": c["descricao"],
                  "pessoa": c["pessoa"], "valor": _reais(c["valor_centavos"]), "status": c["status"], "criada": c["criada"],
                  "paga_em": c["paga_em"], "forma": c["forma"],
                  "link": c["link"] if c["sentido"] == "receber" else None}
                 for c in self.cofre.consultar("SELECT * FROM cobrancas WHERE status != 'cancelada' ORDER BY id DESC")]
        return {"disponivel": bool(self.ponte_url), "conectado": g[0] if g else None,
                "pendente": self._conexao_pendente is not None, "itens": itens}

    def mp_conectar(self) -> dict:
        ponte = self._ponte()
        self._conexao_pendente = secrets.token_hex(24)
        return {"url": ponte.endereco_conexao(self._conexao_pendente)}

    def mp_concluir(self) -> dict:
        if not self._conexao_pendente:
            raise LookupError("nenhuma conexão em andamento")
        t = self._ponte().buscar_token(self._conexao_pendente)
        if t:
            self._guardar_token(t)
            self._conexao_pendente = None
            try:
                conta = self._mp().conta()["apelido"]
                with self.cofre.trava:
                    self.cofre.conexao.execute("UPDATE gateway SET conta=? WHERE nome='mercadopago'", (conta,))
                    self.cofre.salvar()
            except cobranca.ErroGateway:
                pass
        return self.cobrancas()

    def mp_desconectar(self) -> dict:
        with self.cofre.trava:
            self.cofre.conexao.execute("DELETE FROM gateway WHERE nome='mercadopago'")
            self.cofre.salvar()
        self._conexao_pendente = None
        return self.cobrancas()

    @staticmethod
    def _pessoa(d: dict) -> str | None:
        p = re.sub(r"\s+", " ", str(d.get("pessoa") or "")).strip()
        if len(p) > 60:
            raise ValueError("nome grande demais (até 60 letras)")
        return p or None

    @staticmethod
    def _valor_desc(d: dict) -> tuple[int, str]:
        v = d.get("valor")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0.01 <= v <= 1e6:
            raise ValueError("valor inválido")
        desc = re.sub(r"\s+", " ", str(d.get("descricao") or "")).strip()
        if not 1 <= len(desc) <= 60:
            raise ValueError("escreva uma descrição curta (até 60 letras)")
        return round(v * 100), desc

    def criar_cobranca(self, d: dict) -> dict:
        centavos, desc = self._valor_desc(d)
        pessoa = self._pessoa(d)
        mp, ponte = self._mp(), self._ponte()
        codigo, chave = secrets.token_hex(16), secrets.token_hex(24)
        ponte.criar_aviso(codigo, hashlib.sha256(chave.encode()).hexdigest())
        r = mp.criar_link(centavos, desc, codigo)
        link = r["link"] + ("&" if "?" in r["link"] else "?") + "mdd=" + codigo
        with self.cofre.trava:
            self.cofre.conexao.execute(
                "INSERT INTO cobrancas (sentido, descricao, pessoa, valor_centavos, codigo, chave, link, criada)"
                " VALUES ('receber', ?, ?, ?, ?, ?, ?, ?)",
                (desc, pessoa, centavos, codigo, chave, link, datetime.now().isoformat(timespec="seconds")))
            self.cofre.salvar()
        return self.cobrancas()

    def registrar_pagamento(self, d: dict) -> dict:
        """Quem vai pagar guarda o link recebido, para dar baixa sozinho quando pagar."""
        centavos, desc = self._valor_desc(d)
        pessoa = self._pessoa(d)
        codigo = cobranca.codigo_do_link(str(d.get("link") or ""))
        if not codigo:
            raise ValueError("esse link não veio da Minha Bufunfa")
        with self.cofre.trava:
            if self.cofre.consultar("SELECT 1 FROM cobrancas WHERE codigo=?", (codigo,)):
                raise ValueError("esse link já está na lista")
            self.cofre.conexao.execute(
                "INSERT INTO cobrancas (sentido, descricao, pessoa, valor_centavos, codigo, criada)"
                " VALUES ('pagar', ?, ?, ?, ?, ?)", (desc, pessoa, centavos, codigo, datetime.now().isoformat(timespec="seconds")))
            self.cofre.salvar()
        return self.cobrancas()

    def _baixar(self, cid: int, forma: str, quando: str | None = None) -> None:
        self.cofre.conexao.execute("UPDATE cobrancas SET status='paga', paga_em=?, forma=? WHERE id=? AND status='aberta'",
                                   (quando or datetime.now().isoformat(timespec="seconds"), forma, cid))

    def verificar_cobrancas(self) -> dict:
        abertas = self.cofre.consultar("SELECT * FROM cobrancas WHERE status='aberta'")
        if not abertas:
            return self.cobrancas()
        erros, baixas = [], []
        for c in abertas:   # rede fora da trava do cofre, para a tela não congelar
            try:
                if c["sentido"] == "receber":
                    p = self._mp().consultar(c["codigo"])
                    if p:
                        baixas.append((c["id"], p["forma"], p["pago_em"] or None))
                        try:
                            self._ponte().marcar_paga(c["codigo"], c["chave"])
                        except cobranca.ErroGateway:
                            pass
                elif self._ofx_confere(c):
                    baixas.append((c["id"], "extrato", None))
                elif self.ponte_url and self._ponte().status(c["codigo"]) == "paga":
                    baixas.append((c["id"], "aviso", None))
            except (cobranca.ErroGateway, LookupError) as e:
                erros.append(str(e))
        if baixas:
            with self.cofre.trava:
                for b in baixas:
                    self._baixar(*b)
                self.cofre.salvar()
        return {**self.cobrancas(), "erro": erros[0] if erros else None}

    def _ofx_confere(self, c: dict) -> bool:
        return bool(self.cofre.consultar(
            "SELECT 1 FROM lancamentos WHERE valor_centavos=? AND data>=? AND"
            " (UPPER(descricao) LIKE '%MERCADO%PAGO%' OR UPPER(descricao) LIKE '%MERCADOPAGO%')",
            (-c["valor_centavos"], c["criada"][:10])))

    def confirmar_cobranca(self, cid: int) -> dict:
        with self.cofre.trava:
            if not self.cofre.consultar("SELECT 1 FROM cobrancas WHERE id=? AND status='aberta'", (cid,)):
                raise LookupError("cobrança não encontrada")
            self._baixar(cid, "manual")
            self.cofre.salvar()
        return self.cobrancas()

    def cancelar_cobranca(self, cid: int) -> dict:
        with self.cofre.trava:
            cur = self.cofre.conexao.execute(
                "UPDATE cobrancas SET status='cancelada' WHERE id=? AND status='aberta'", (cid,))
            if not cur.rowcount:
                raise LookupError("cobrança não encontrada")
            self.cofre.salvar()
        return self.cobrancas()

    def pasta(self) -> dict:
        return {"caminho": str(self.pasta_importar) if self.pasta_importar else None}

    def abrir_pasta(self) -> dict:
        """Abre a pasta de importação no gerenciador de arquivos do computador."""
        if not self.pasta_importar:
            raise LookupError("este servidor não tem pasta de importação")
        self.pasta_importar.mkdir(parents=True, exist_ok=True)
        alvo = str(self.pasta_importar)
        if sys.platform == "win32":
            os.startfile(alvo)  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", alvo],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True}

    def importar(self, nome: str, dados_b64: str) -> dict:
        """Importa um OFX escolhido na tela (o mesmo caminho dos arquivos da pasta)."""
        nome = Path(str(nome or "extrato.ofx")).name[:120] or "extrato.ofx"
        try:
            bruto = base64.b64decode(dados_b64 or "", validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("arquivo inválido") from None
        if not bruto:
            raise ValueError("arquivo vazio")
        r = importar_bytes(self.cofre, bruto, nome)
        return {"arquivo": r.arquivo, "situacao": r.situacao, "novos": r.novos,
                "repetidos": r.repetidos, "instituicoes": list(r.instituicoes), "erro": r.erro}

    def contas(self) -> list[dict]:
        linhas = self.cofre.consultar(
            "SELECT c.id, i.nome AS instituicao, c.tipo, c.final, c.apelido, c.saldo_centavos,"
            " c.saldo_data, (SELECT COUNT(*) FROM lancamentos l WHERE l.conta_id=c.id) AS lancamentos"
            " FROM contas c JOIN instituicoes i ON i.id=c.instituicao_id ORDER BY i.nome, c.tipo")
        for l in linhas:
            l["saldo"] = _reais(l.pop("saldo_centavos"))
            l["nome"] = l["apelido"] or f"{l['instituicao']} · {'cartão' if l['tipo']=='cartao' else 'conta'} final {l['final']}"
        return linhas

    def lancamentos(self, mes: str | None = None, conta: int | None = None,
                    busca: str | None = None, limite: int = 500,
                    de: str | None = None, ate: str | None = None) -> list[dict]:
        sql = ("SELECT l.id, l.data, l.valor_centavos, l.descricao, l.memo, l.tipo, l.categoria,"
               " l.categoria_origem, l.conta_id FROM lancamentos l WHERE 1=1")
        params: list = []
        if mes:
            if not re.fullmatch(r"\d{4}-\d{2}", mes):
                raise ValueError("mes deve ser AAAA-MM")
            sql += " AND substr(l.data,1,7)=?"
            params.append(mes)
        if intervalo := _intervalo(de, ate):
            sql += " AND l.data BETWEEN ? AND ?"
            params += list(intervalo)
        if conta:
            sql += " AND l.conta_id=?"
            params.append(int(conta))
        if busca:
            sql += " AND (l.descricao LIKE ? OR l.memo LIKE ?)"
            params += [f"%{busca}%"] * 2
        sql += " ORDER BY l.data DESC, l.id DESC LIMIT ?"
        params.append(min(int(limite), 5000))
        linhas = self.cofre.consultar(sql, tuple(params))
        for l in linhas:
            l["valor"] = _reais(l.pop("valor_centavos"))
        return linhas

    def resumo(self, mes: str | None = None, de: str | None = None, ate: str | None = None) -> dict:
        intervalo = _intervalo(de, ate)
        if intervalo:
            filtro, params, mes = "data BETWEEN ? AND ?", intervalo, None
        else:
            mes = mes or date.today().strftime("%Y-%m")
            if not re.fullmatch(r"\d{4}-\d{2}", mes):
                raise ValueError("mes deve ser AAAA-MM")
            filtro, params = "substr(data,1,7)=?", (mes,)
        tot = self.cofre.consultar(
            "SELECT COALESCE(SUM(CASE WHEN valor_centavos<0 THEN -valor_centavos END),0) AS saidas,"
            " COALESCE(SUM(CASE WHEN valor_centavos>0 THEN valor_centavos END),0) AS entradas,"
            f" COUNT(*) AS n FROM lancamentos WHERE {filtro}", tuple(params))[0]
        contas = self.contas()
        em_conta = sum(c["saldo"] or 0 for c in contas if c["tipo"] == "conta")
        faturas = sum(-(c["saldo"] or 0) for c in contas if c["tipo"] == "cartao" and (c["saldo"] or 0) < 0)
        return {
            "mes": mes,
            "de": intervalo[0] if intervalo else None,
            "ate": intervalo[1] if intervalo else None,
            "entradas": _reais(tot["entradas"]),
            "saidas": _reais(tot["saidas"]),
            "lancamentos": tot["n"],
            "saldo_em_conta": round(em_conta, 2),
            "faturas_abertas": round(faturas, 2),
            "saldo_consolidado": round(em_conta - faturas, 2),
            "instituicoes": len({c["instituicao"] for c in contas}),
        }

    def instituicoes(self) -> list[dict]:
        return self.cofre.consultar(
            "SELECT id, nome, codigo_banco, reconhecida_por, confirmada FROM instituicoes ORDER BY nome")

    def nomear_instituicao(self, inst_id: int, nome: str) -> dict:
        nome = (nome or "").strip()
        if not 1 <= len(nome) <= 60:
            raise ValueError("nome deve ter de 1 a 60 caracteres")
        with self.cofre.trava:
            cur = self.cofre.conexao.execute(
                "UPDATE instituicoes SET nome=?, confirmada=1, reconhecida_por='usuário' WHERE id=?",
                (nome, int(inst_id)))
            if not cur.rowcount:
                raise LookupError("instituição não encontrada")
            self.cofre.salvar()
        return {"id": int(inst_id), "nome": nome}

    def orcamento(self, mes: str | None = None) -> dict:
        """Meta de gastos variáveis do mês e quanto já foi usado (fixos ficam fora)."""
        mes = mes or date.today().strftime("%Y-%m")
        if not re.fullmatch(r"\d{4}-\d{2}", mes):
            raise ValueError("mes deve ser AAAA-MM")
        linha = self.cofre.consultar("SELECT * FROM orcamentos WHERE mes=?", (mes,))
        if not linha:
            return {"mes": mes, "meta": None, "categorias": {}, "gasto": None, "percentual": None}
        cats = json.loads(linha[0]["categorias"])
        fixas = set(CATEGORIAS_FIXAS)
        gastos = self.cofre.consultar(
            "SELECT COALESCE(categoria, 'Sem categoria') AS c, -SUM(valor_centavos) AS v FROM lancamentos"
            " WHERE substr(data,1,7)=? AND valor_centavos<0 GROUP BY c", (mes,))
        por_cat = {g["c"]: g["v"] / 100 for g in gastos if g["c"] not in fixas}
        gasto = round(sum(por_cat.values()), 2)
        meta = linha[0]["total_centavos"] / 100
        return {
            "mes": mes, "meta": meta, "gasto": gasto,
            "percentual": round(gasto / meta * 100, 1),
            "categorias": {c: {"meta": m, "gasto": round(por_cat.get(c, 0), 2),
                               "percentual": round(por_cat.get(c, 0) / m * 100, 1)}
                           for c, m in cats.items()},
        }

    def salvar_orcamento(self, mes: str, meta: float, categorias: dict | None = None) -> dict:
        if not re.fullmatch(r"\d{4}-\d{2}", mes or ""):
            raise ValueError("mes deve ser AAAA-MM")
        if not isinstance(meta, (int, float)) or meta <= 0:
            raise ValueError("a meta deve ser maior que zero")
        limpas = {}
        for c, v in (categorias or {}).items():
            if not isinstance(c, str) or not 1 <= len(c) <= 60 or not isinstance(v, (int, float)) or v <= 0:
                raise ValueError(f"meta inválida para a categoria {c!r}")
            limpas[c] = round(float(v), 2)
        with self.cofre.trava:
            self.cofre.conexao.execute(
                "INSERT INTO orcamentos (mes, total_centavos, categorias) VALUES (?, ?, ?)"
                " ON CONFLICT(mes) DO UPDATE SET total_centavos=excluded.total_centavos,"
                " categorias=excluded.categorias",
                (mes, round(meta * 100), json.dumps(limpas, ensure_ascii=False)))
            self.cofre.salvar()
        return self.orcamento(mes)

    def painel(self) -> dict:
        """Tudo o que a tela precisa de uma vez: os 3 meses mais recentes com dados."""
        ultimo = self.cofre.consultar("SELECT MAX(substr(data,1,7)) AS m FROM lancamentos")[0]["m"]
        ultimo = ultimo or date.today().strftime("%Y-%m")
        ref = date.fromisoformat(ultimo + "-01")
        # O mês corrente ainda está pela metade: a comparação usa o último mês fechado.
        if ultimo == date.today().strftime("%Y-%m") and self.cofre.consultar(
                "SELECT 1 FROM lancamentos WHERE substr(data,1,7) < ? LIMIT 1", (ultimo,)):
            ref = date(ref.year - (ref.month == 1), 12 if ref.month == 1 else ref.month - 1, 1)
        meses = []
        for k in (2, 1, 0):
            a, m = ref.year, ref.month - k
            while m < 1:
                a, m = a - 1, m + 12
            meses.append(f"{a:04d}-{m:02d}")
        contas = self.contas()
        nomes = {c["id"]: c["nome"] for c in contas}
        lanc = self.cofre.consultar(
            "SELECT id, data, valor_centavos, descricao, categoria, categoria_origem, conta_id FROM lancamentos"
            " WHERE substr(data,1,7) BETWEEN ? AND ? ORDER BY data DESC, id DESC LIMIT 3000", (meses[0], max(ultimo, meses[-1])))
        fora = categorias.FORA_DOS_GASTOS
        por_cat: dict[str, dict[str, float]] = {}
        entradas = {m: 0.0 for m in meses}
        for l in lanc:
            m, cat, v = l["data"][:7], l["categoria"] or "Sem categoria", l["valor_centavos"] / 100
            if m not in entradas:
                continue
            if v < 0 and cat not in fora:
                por_cat.setdefault(cat, {k: 0.0 for k in meses})[m] += -v
            elif v > 0 and cat not in ("Investimento", "Pagamento de fatura"):
                entradas[m] += v
        return {
            "meses": meses,
            "contas": contas,
            "lancamentos": [{
                "id": l["id"], "data": l["data"], "descricao": l["descricao"],
                "categoria": l["categoria"] or "Sem categoria",
                "automatica": l["categoria_origem"] == "regra", "conta": nomes.get(l["conta_id"], "?"),
                "valor": l["valor_centavos"] / 100} for l in lanc],
            "categorias": {c: {m: round(v, 2) for m, v in vals.items()} for c, vals in por_cat.items()},
            "entradas": {m: round(v, 2) for m, v in entradas.items()},
            "fixas": self.fixas(),
            "importacoes": len(self.importacoes()),
            "fixas_categorias": sorted(CATEGORIAS_FIXAS),
        }

    def fixas(self) -> list[dict]:
        """Contas que se repetem todo mês, uma vez por mês e com valor parecido.

        Categorias de conta fixa (moradia, assinaturas, dívidas) bastam 2 meses com até 15% de
        variação; as demais precisam de 3 meses com até 5%, para não confundir hábito com conta.
        """
        linhas = self.cofre.consultar(
            "SELECT l.data, l.descricao, l.valor_centavos, l.categoria, l.conta_id FROM lancamentos l"
            " WHERE l.valor_centavos<0 AND l.data >= date((SELECT MAX(data) FROM lancamentos), '-4 months')"
            " ORDER BY l.data")
        nomes = {c["id"]: (c["nome"], c["tipo"]) for c in self.contas()}
        grupos: dict[str, list[dict]] = {}
        for l in linhas:
            if l["categoria"] in ("Pagamento de fatura", "Investimento"):
                continue
            ass = categorias.assinatura(l["descricao"])
            if ass:
                grupos.setdefault(f"{l['conta_id']}|{ass}", []).append(l)
        fixas = []
        for itens in grupos.values():
            meses = {i["data"][:7] for i in itens}
            if len(meses) != len(itens):          # mais de uma vez no mesmo mês: é hábito, não conta
                continue
            fixa_por_categoria = itens[-1]["categoria"] in categorias.FIXAS
            if len(meses) < (2 if fixa_por_categoria else 3):
                continue
            valores = sorted(-i["valor_centavos"] for i in itens)
            mediana = valores[len(valores) // 2]
            tolerancia = 0.15 if fixa_por_categoria else 0.05
            if any(abs(v - mediana) > tolerancia * mediana for v in valores):
                continue
            ult = itens[-1]
            nome, tipo = nomes.get(ult["conta_id"], ("?", "conta"))
            fixas.append({"nome": ult["descricao"], "categoria": ult["categoria"] or "Sem categoria",
                          "dia": int(ult["data"][8:10]), "valor": -ult["valor_centavos"] / 100,
                          "conta": nome, "tipo_conta": tipo})
        return sorted(fixas, key=lambda f: f["dia"])

    def auditoria(self) -> list[dict]:
        """Últimas saídas registradas pelo portão de privacidade (P6)."""
        if not self.pasta_dados:
            return []
        arq = Path(self.pasta_dados) / "auditoria_saidas.jsonl"
        if not arq.exists():
            return []
        linhas = arq.read_text(encoding="utf-8").splitlines()[-50:]
        return [json.loads(l) for l in reversed(linhas) if l.strip()]

    def ofertas(self) -> list[dict]:
        ocultas = {o["id"] for o in self.cofre.consultar("SELECT id FROM ofertas_ocultas")}
        return ofertas.escolher(self.painel(), ocultas)

    def ocultar_oferta(self, oferta_id: str) -> dict:
        if not re.fullmatch(r"[a-z0-9-]{1,60}", oferta_id or ""):
            raise ValueError("oferta inválida")
        with self.cofre.trava:
            self.cofre.conexao.execute("INSERT OR IGNORE INTO ofertas_ocultas VALUES (?)", (oferta_id,))
            self.cofre.salvar()
        return {"id": oferta_id, "oculta": True}

    def corrigir_categoria(self, lancamento_id: int, categoria: str) -> dict:
        return categorias.corrigir(self.cofre, lancamento_id, categoria)

    def importacoes(self) -> list[dict]:
        return self.cofre.consultar(
            "SELECT id, nome_arquivo, quando, novos, repetidos FROM importacoes ORDER BY id DESC LIMIT 100")


class Sessao:
    """Guarda a API enquanto o cofre está aberto. Com o cofre fechado, só a tela de senha responde.

    abrir(senha) abre o cofre e devolve a API (levanta ValueError se a senha não serve).
    ao_travar() salva e fecha o cofre. cofre_existe() diz se é a primeira vez.
    """

    def __init__(self, abrir: Callable[[str], API] | None = None, ao_travar: Callable[[], None] | None = None,
                 cofre_existe: Callable[[], bool] = lambda: True, api: API | None = None):
        self._abrir, self._ao_travar, self.cofre_existe = abrir, ao_travar, cofre_existe
        self.api = api
        self.ultimo_uso = time.monotonic()
        self._trava = threading.Lock()
        self.encerrar: Callable[[], None] = lambda: None   # o servidor preenche

    def abrir(self, senha: str) -> None:
        if self._abrir is None:
            raise ValueError("este servidor não abre cofres")
        with self._trava:
            if self.api is None:
                self.api = self._abrir(senha)
            self.ultimo_uso = time.monotonic()

    def travar(self) -> None:
        with self._trava:
            if self.api is not None and self._ao_travar is not None:
                self.api = None
                self._ao_travar()

    def ocioso_ha(self) -> float:
        return time.monotonic() - self.ultimo_uso


def criar_servidor(api: API | Sessao, porta: int = 8765, pasta_web: Path = PASTA_WEB) -> ThreadingHTTPServer:
    sessao = api if isinstance(api, Sessao) else Sessao(api=api)
    token = secrets.token_urlsafe(32)
    hosts_validos: set[str] = set()  # preenchido depois do bind, com a porta real

    class Manipulador(BaseHTTPRequestHandler):
        server_version = "MeuDinDin"
        sys_version = ""

        def log_message(self, fmt, *args):  # não registra URLs com filtros pessoais
            pass

        def _cabecalhos(self, status: int, tipo: str, tamanho: int) -> None:
            self.send_response(status)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(tamanho))
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()

        def _json(self, dados, status: int = 200) -> None:
            corpo = json.dumps(dados, ensure_ascii=False).encode()
            self._cabecalhos(status, "application/json; charset=utf-8", len(corpo))
            self.wfile.write(corpo)

        def _host_ok(self) -> bool:
            if self.headers.get("Host", "") in hosts_validos:
                return True
            self._json({"erro": "host não permitido"}, HTTPStatus.FORBIDDEN)
            return False

        def _travado(self) -> bool:
            self._json({"erro": "cofre travado"}, HTTPStatus.LOCKED)
            return True

        def do_GET(self):
            if not self._host_ok():
                return
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            api = sessao.api
            if api is not None and url.path.startswith("/api/"):
                sessao.ultimo_uso = time.monotonic()
            try:
                if url.path == "/api/ping":
                    self._json({"app": "meu-din-din", "aberto": api is not None})
                elif url.path in ("/", "/index.html") and api is None:
                    html = (pasta_web / "trava.html").read_text(encoding="utf-8")
                    novo = "0" if sessao.cofre_existe() else "1"
                    html = html.replace("</head>", f'<meta name="mdd-token" content="{token}">\n'
                                                   f'<meta name="mdd-novo" content="{novo}">\n</head>', 1)
                    corpo = html.encode()
                    self._cabecalhos(200, "text/html; charset=utf-8", len(corpo))
                    self.wfile.write(corpo)
                elif url.path.startswith("/api/") and api is None:
                    self._travado()
                elif url.path in ("/", "/index.html"):
                    html = (pasta_web / "index.html").read_text(encoding="utf-8")
                    html = re.sub(r"<link[^>]+fonts\.(googleapis|gstatic)\.com[^>]*>\s*", "", html)
                    html = html.replace("</head>", f'<meta name="mdd-token" content="{token}">\n</head>', 1)
                    corpo = html.encode()
                    self._cabecalhos(200, "text/html; charset=utf-8", len(corpo))
                    self.wfile.write(corpo)
                elif url.path == "/favicon.png" and (pasta_web / "favicon.png").is_file():
                    corpo = (pasta_web / "favicon.png").read_bytes()
                    self._cabecalhos(200, "image/png", len(corpo))
                    self.wfile.write(corpo)
                elif m := re.fullmatch(r"/fontes/([A-Za-z0-9-]+\.(woff2|css))", url.path):
                    arq = pasta_web / "fontes" / m.group(1)
                    if not arq.is_file():
                        self._json({"erro": "não encontrado"}, HTTPStatus.NOT_FOUND)
                        return
                    corpo = arq.read_bytes()
                    tipo = "font/woff2" if m.group(2) == "woff2" else "text/css; charset=utf-8"
                    self._cabecalhos(200, tipo, len(corpo))
                    self.wfile.write(corpo)
                elif url.path == "/api/resumo":
                    self._json(api.resumo(q.get("mes"), q.get("de"), q.get("ate")))
                elif url.path == "/api/contas":
                    self._json(api.contas())
                elif url.path == "/api/lancamentos":
                    self._json(api.lancamentos(q.get("mes"), q.get("conta"), q.get("q"),
                                               int(q.get("limite", 500)), q.get("de"), q.get("ate")))
                elif url.path == "/api/instituicoes":
                    self._json(api.instituicoes())
                elif url.path == "/api/orcamento":
                    self._json(api.orcamento(q.get("mes")))
                elif url.path == "/api/painel":
                    self._json(api.painel())
                elif url.path == "/api/ofertas":
                    self._json(api.ofertas())
                elif url.path == "/api/auditoria":
                    self._json(api.auditoria())
                elif url.path == "/api/dividas":
                    self._json(api.dividas())
                elif url.path == "/api/cobrancas":
                    self._json(api.cobrancas())
                elif url.path == "/api/atualizacao":
                    self._json(api.atualizacao())
                elif url.path == "/api/pasta":
                    self._json(api.pasta())
                elif url.path == "/api/importacoes":
                    self._json(api.importacoes())
                else:
                    self._json({"erro": "não encontrado"}, HTTPStatus.NOT_FOUND)
            except ValueError as e:
                self._json({"erro": str(e)}, HTTPStatus.BAD_REQUEST)

        def do_POST(self):
            # Lê o corpo antes de qualquer recusa: responder sem ler faz o Windows derrubar a conexão.
            limite = MAX_IMPORTAR if urlparse(self.path).path in ("/api/importar", "/api/boleto/ler") else 64 * 1024
            tamanho = min(int(self.headers.get("Content-Length", 0) or 0), limite)
            bruto = self.rfile.read(tamanho) if tamanho > 0 else b""
            if not self._host_ok():
                return
            if not secrets.compare_digest(self.headers.get("X-MDD-Token", ""), token):
                self._json({"erro": "token inválido"}, HTTPStatus.FORBIDDEN)
                return
            caminho = urlparse(self.path).path
            api = sessao.api
            try:
                corpo = json.loads(bruto or b"{}")
                if caminho == "/api/abrir":
                    try:
                        sessao.abrir(str(corpo.get("senha", "")))
                    except ValueError as e:
                        time.sleep(1.5)   # freia tentativas em série
                        self._json({"erro": str(e)}, HTTPStatus.FORBIDDEN)
                        return
                    self._json({"ok": True})
                    return
                if caminho == "/api/travar":
                    sessao.travar()
                    self._json({"ok": True})
                    return
                if caminho == "/api/encerrar":
                    self._json({"ok": True})
                    threading.Thread(target=sessao.encerrar, daemon=True).start()
                    return
                if api is None:
                    self._travado()
                    return
                sessao.ultimo_uso = time.monotonic()
                m = re.fullmatch(r"/api/instituicoes/(\d+)", urlparse(self.path).path)
                if m:
                    self._json(api.nomear_instituicao(int(m.group(1)), corpo.get("nome", "")))
                elif mc := re.fullmatch(r"/api/lancamentos/(\d+)/categoria", urlparse(self.path).path):
                    self._json(api.corrigir_categoria(int(mc.group(1)), corpo.get("categoria", "")))
                elif mo := re.fullmatch(r"/api/ofertas/([a-z0-9-]+)/ocultar", urlparse(self.path).path):
                    self._json(api.ocultar_oferta(mo.group(1)))
                elif caminho == "/api/importar":
                    self._json(api.importar(corpo.get("nome", ""), corpo.get("dados", "")))
                elif caminho == "/api/dividas":
                    self._json(api.salvar_divida(corpo))
                elif caminho == "/api/boleto/ler":
                    self._json(api.ler_boleto(corpo))
                elif md := re.fullmatch(r"/api/dividas/(\d+)/apagar", caminho):
                    self._json(api.apagar_divida(int(md.group(1))))
                elif caminho == "/api/cobrancas":
                    self._json(api.criar_cobranca(corpo))
                elif caminho == "/api/cobrancas/pagar":
                    self._json(api.registrar_pagamento(corpo))
                elif caminho == "/api/cobrancas/verificar":
                    self._json(api.verificar_cobrancas())
                elif mcb := re.fullmatch(r"/api/cobrancas/(\d+)/(confirmar|cancelar)", caminho):
                    f = api.confirmar_cobranca if mcb.group(2) == "confirmar" else api.cancelar_cobranca
                    self._json(f(int(mcb.group(1))))
                elif caminho == "/api/mp/conectar":
                    self._json(api.mp_conectar())
                elif caminho == "/api/mp/concluir":
                    self._json(api.mp_concluir())
                elif caminho == "/api/mp/desconectar":
                    self._json(api.mp_desconectar())
                elif caminho == "/api/atualizacao":
                    self._json(api.configurar_atualizacao(corpo.get("ligado")))
                elif caminho == "/api/atualizacao/verificar":
                    self._json(api.verificar_atualizacao())
                elif caminho == "/api/pasta/abrir":
                    self._json(api.abrir_pasta())
                elif urlparse(self.path).path == "/api/orcamento":
                    self._json(api.salvar_orcamento(corpo.get("mes", ""), corpo.get("meta"),
                                                    corpo.get("categorias")))
                else:
                    self._json({"erro": "não encontrado"}, HTTPStatus.NOT_FOUND)
            except (ValueError, json.JSONDecodeError) as e:
                self._json({"erro": str(e)}, HTTPStatus.BAD_REQUEST)
            except LookupError as e:
                self._json({"erro": str(e)}, HTTPStatus.NOT_FOUND)
            except cobranca.ErroGateway as e:
                self._json({"erro": str(e)}, HTTPStatus.BAD_GATEWAY)

    servidor = ThreadingHTTPServer(("127.0.0.1", porta), Manipulador)
    real = servidor.server_address[1]
    hosts_validos.update({f"127.0.0.1:{real}", f"localhost:{real}"})
    servidor.token = token  # type: ignore[attr-defined]
    servidor.sessao = sessao  # type: ignore[attr-defined]
    return servidor
