"""Importa arquivos OFX para o cofre, no padrão único de lançamento.

- Reimportar o mesmo arquivo não faz nada.
- Arquivos com períodos sobrepostos não duplicam lançamentos: a chave de cada
  lançamento é (conta, FITID), ou um resumo de data, valor e descrição quando o
  banco não manda FITID.
- O número da conta nunca é guardado inteiro: só os 4 últimos dígitos e um HMAC.
"""

from __future__ import annotations

import hashlib
import shutil
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import categorias, instituicoes, ofx
from .cofre import Cofre

EXTENSOES = {".ofx", ".qfx"}


@dataclass
class Resultado:
    arquivo: str
    situacao: str            # "importado", "ja_importado" ou "erro"
    novos: int = 0
    repetidos: int = 0
    instituicoes: tuple[str, ...] = ()
    erro: str = ""


def _hash_arquivo(bruto: bytes) -> str:
    return hashlib.sha256(bruto).hexdigest()


def _instituicao(cofre: Cofre, arq: ofx.ArquivoOFX, ex: ofx.Extrato, nome_arquivo: str) -> tuple[int, str]:
    compe = instituicoes.normalizar_compe(ex.codigo_banco)
    digital = instituicoes.impressao_digital(compe, arq.org, arq.fid, ex.tipo_conta)
    linha = cofre.conexao.execute(
        "SELECT id, nome FROM instituicoes WHERE impressao=?", (digital,)
    ).fetchone()
    if linha:
        return linha["id"], linha["nome"]
    nome, como = instituicoes.reconhecer(compe, arq.org, arq.fid, nome_arquivo)
    confirmada = 1 if nome else 0
    if not nome:
        pista = arq.org or arq.fid or compe or Path(nome_arquivo).stem
        nome = f"Instituição desconhecida ({pista})"
    cur = cofre.conexao.execute(
        "INSERT INTO instituicoes (impressao, nome, codigo_banco, reconhecida_por, confirmada)"
        " VALUES (?, ?, ?, ?, ?)",
        (digital, nome, compe or None, como, confirmada),
    )
    return cur.lastrowid, nome


def _conta(cofre: Cofre, inst_id: int, ex: ofx.Extrato) -> int:
    numero = "".join(ch for ch in ex.numero_conta if ch.isalnum()) or "sem-numero"
    chave = cofre.hash_numero(f"{inst_id}|{ex.tipo_conta}|{ex.agencia}|{numero}")
    linha = cofre.conexao.execute("SELECT id FROM contas WHERE numero_hash=?", (chave,)).fetchone()
    if linha:
        conta_id = linha["id"]
    else:
        conta_id = cofre.conexao.execute(
            "INSERT INTO contas (instituicao_id, tipo, numero_hash, final, moeda) VALUES (?, ?, ?, ?, ?)",
            (inst_id, ex.tipo_conta, chave, numero[-4:], ex.moeda or "BRL"),
        ).lastrowid
    if ex.saldo_centavos is not None:
        data = ex.saldo_data.isoformat() if ex.saldo_data else None
        cofre.conexao.execute(
            "UPDATE contas SET saldo_centavos=?, saldo_data=? WHERE id=? "
            "AND (saldo_data IS NULL OR ? IS NULL OR saldo_data <= ?)",
            (ex.saldo_centavos, data, conta_id, data, data),
        )
    return conta_id


def importar_bytes(cofre: Cofre, bruto: bytes, nome_arquivo: str) -> Resultado:
    digest = _hash_arquivo(bruto)
    with cofre.trava:
        if cofre.conexao.execute(
            "SELECT 1 FROM importacoes WHERE arquivo_hash=?", (digest,)
        ).fetchone():
            return Resultado(nome_arquivo, "ja_importado")
        try:
            arq = ofx.ler(bruto)
        except ofx.OFXInvalido as e:
            return Resultado(nome_arquivo, "erro", erro=str(e))

        cur = cofre.conexao.execute(
            "INSERT INTO importacoes (arquivo_hash, nome_arquivo, quando, novos, repetidos)"
            " VALUES (?, ?, ?, 0, 0)",
            (digest, nome_arquivo, datetime.now().isoformat(timespec="seconds")),
        )
        imp_id = cur.lastrowid
        novos = repetidos = 0
        nomes: list[str] = []
        try:
            for ex in arq.extratos:
                inst_id, nome = _instituicao(cofre, arq, ex, nome_arquivo)
                nomes.append(nome)
                conta_id = _conta(cofre, inst_id, ex)
                vistos: Counter[tuple] = Counter()
                for t in ex.transacoes:
                    if t.fitid:
                        base = f"{conta_id}|fitid|{t.fitid}"
                    else:
                        tupla = (t.data.isoformat(), t.valor_centavos, t.descricao)
                        vistos[tupla] += 1  # lançamentos idênticos no mesmo dia são distintos
                        base = f"{conta_id}|sem-fitid|{'|'.join(map(str, tupla))}|{vistos[tupla]}"
                    chave = hashlib.sha256(base.encode()).hexdigest()
                    cur = cofre.conexao.execute(
                        "INSERT OR IGNORE INTO lancamentos (conta_id, chave, fitid, data, valor_centavos,"
                        " tipo, descricao, memo, importacao_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (conta_id, chave, t.fitid or None, t.data.isoformat(), t.valor_centavos,
                         t.tipo, t.descricao, t.memo, imp_id),
                    )
                    if cur.rowcount:
                        novos += 1
                    else:
                        repetidos += 1
            cofre.conexao.execute(
                "UPDATE importacoes SET novos=?, repetidos=? WHERE id=?", (novos, repetidos, imp_id)
            )
            categorias.categorizar_pendentes(cofre)
            cofre.salvar()
        except Exception:
            cofre.conexao.rollback()
            raise
    return Resultado(nome_arquivo, "importado", novos, repetidos, tuple(dict.fromkeys(nomes)))


def importar_arquivo(cofre: Cofre, caminho: Path, pasta_destino: Path | None = None,
                     apagar_original: bool = False) -> Resultado:
    """Importa um arquivo da pasta e o tira de lá (para processados/ ou erros/)."""
    caminho = Path(caminho)
    res = importar_bytes(cofre, caminho.read_bytes(), caminho.name)
    base = pasta_destino or caminho.parent
    if res.situacao == "erro":
        destino = base / "erros"
        destino.mkdir(exist_ok=True)
        shutil.move(caminho, _livre(destino / caminho.name))
        (destino / (caminho.name + ".motivo.txt")).write_text(res.erro, encoding="utf-8")
    elif apagar_original:
        caminho.unlink()
    else:
        destino = base / "processados" / datetime.now().strftime("%Y-%m")
        destino.mkdir(parents=True, exist_ok=True)
        shutil.move(caminho, _livre(destino / caminho.name))
    return res


def _livre(alvo: Path) -> Path:
    if not alvo.exists():
        return alvo
    i = 2
    while (novo := alvo.with_name(f"{alvo.stem} ({i}){alvo.suffix}")).exists():
        i += 1
    return novo
