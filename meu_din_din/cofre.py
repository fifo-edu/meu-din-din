"""Banco de dados local criptografado.

O SQLite roda só na memória. No disco fica apenas um arquivo cifrado com
AES-256-GCM, cuja chave é derivada da sua senha com scrypt. Sem a senha, o
arquivo é ilegível; se alguém alterar um byte dele, a abertura falha.

Formato do arquivo: b"MDD1" + sal (16) + nonce (12) + dados cifrados.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import threading
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_MAGICO = b"MDD1"
_SCRYPT = dict(n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)

ESQUEMA = """
CREATE TABLE IF NOT EXISTS instituicoes (
    id INTEGER PRIMARY KEY,
    impressao TEXT UNIQUE NOT NULL,
    nome TEXT NOT NULL,
    codigo_banco TEXT,
    reconhecida_por TEXT,
    confirmada INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS contas (
    id INTEGER PRIMARY KEY,
    instituicao_id INTEGER NOT NULL REFERENCES instituicoes(id),
    tipo TEXT NOT NULL CHECK (tipo IN ('conta', 'cartao')),
    numero_hash TEXT UNIQUE NOT NULL,
    final TEXT NOT NULL,
    apelido TEXT,
    moeda TEXT NOT NULL DEFAULT 'BRL',
    saldo_centavos INTEGER,
    saldo_data TEXT
);
CREATE TABLE IF NOT EXISTS lancamentos (
    id INTEGER PRIMARY KEY,
    conta_id INTEGER NOT NULL REFERENCES contas(id),
    chave TEXT UNIQUE NOT NULL,
    fitid TEXT,
    data TEXT NOT NULL,
    valor_centavos INTEGER NOT NULL,
    tipo TEXT,
    descricao TEXT NOT NULL,
    memo TEXT,
    categoria TEXT,
    categoria_origem TEXT,
    importacao_id INTEGER REFERENCES importacoes(id)
);
CREATE INDEX IF NOT EXISTS lanc_data ON lancamentos(data);
CREATE TABLE IF NOT EXISTS importacoes (
    id INTEGER PRIMARY KEY,
    arquivo_hash TEXT UNIQUE NOT NULL,
    nome_arquivo TEXT NOT NULL,
    quando TEXT NOT NULL,
    novos INTEGER NOT NULL,
    repetidos INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS orcamentos (
    mes TEXT PRIMARY KEY,
    total_centavos INTEGER NOT NULL CHECK (total_centavos > 0),
    categorias TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS regras (
    assinatura TEXT PRIMARY KEY,
    categoria TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ofertas_ocultas (
    id TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS dividas (
    id INTEGER PRIMARY KEY,
    nome TEXT NOT NULL,
    saldo_centavos INTEGER NOT NULL DEFAULT 0,
    juros_mes REAL,
    parcela_centavos INTEGER,
    pagas INTEGER,
    total INTEGER,
    conta_id INTEGER UNIQUE REFERENCES contas(id),   -- preenchido: ajustes da conta (cheque especial) ou do cartão
    atualizado TEXT NOT NULL,
    canal TEXT,              -- conta, cartao, boleto, emprestimo, pessoa, outro
    classificacao TEXT,      -- em_dia, atrasada, negociando, acordo (vazio: automática)
    vencimento TEXT,         -- boleto/dívida: AAAA-MM-DD; cartão: dia do mês
    codigo_barras TEXT       -- boleto lido pela linha digitável (some da lista quando o pagamento aparece no extrato)
);
CREATE TABLE IF NOT EXISTS gateway (
    nome TEXT PRIMARY KEY,               -- 'mercadopago'
    token TEXT NOT NULL,
    renovacao TEXT,
    expira TEXT,
    conta TEXT,
    conectado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cobrancas (
    id INTEGER PRIMARY KEY,
    sentido TEXT NOT NULL CHECK (sentido IN ('receber', 'pagar')),
    descricao TEXT NOT NULL,
    pessoa TEXT,                         -- quem paga (ou a quem pagar); só no cofre, não sai
    valor_centavos INTEGER NOT NULL,
    codigo TEXT UNIQUE NOT NULL,         -- aleatório; vai no link (mdd=...)
    chave TEXT,                          -- só de quem cobra: prova para marcar como paga
    link TEXT,
    status TEXT NOT NULL DEFAULT 'aberta' CHECK (status IN ('aberta', 'paga', 'cancelada')),
    criada TEXT NOT NULL,
    paga_em TEXT,
    forma TEXT
);
CREATE TABLE IF NOT EXISTS segredos (
    nome TEXT PRIMARY KEY,
    valor BLOB NOT NULL
);
"""


class SenhaIncorreta(Exception):
    pass


def _derivar(senha: str, sal: bytes) -> bytes:
    return hashlib.scrypt(senha.encode(), salt=sal, **_SCRYPT)


class Cofre:
    def __init__(self, arquivo: Path, senha: str):
        if len(senha) < 8:
            raise ValueError("a senha precisa ter pelo menos 8 caracteres")
        self.arquivo = Path(arquivo)
        self.trava = threading.RLock()
        self.conexao = sqlite3.connect(":memory:", check_same_thread=False)
        self.conexao.row_factory = sqlite3.Row
        if self.arquivo.exists():
            dados = self.arquivo.read_bytes()
            if dados[:4] != _MAGICO:
                raise SenhaIncorreta("arquivo não é um cofre da Minha Bufunfa")
            self._sal = dados[4:20]
            self._chave = _derivar(senha, self._sal)
            try:
                claro = AESGCM(self._chave).decrypt(dados[20:32], dados[32:], _MAGICO)
            except InvalidTag as e:
                raise SenhaIncorreta("senha incorreta ou arquivo alterado") from e
            self.conexao.deserialize(claro)
        else:
            self._sal = secrets.token_bytes(16)
            self._chave = _derivar(senha, self._sal)
        self.conexao.executescript(ESQUEMA)
        # cofres de versões anteriores: acrescenta colunas novas
        for tabela, coluna in (("cobrancas", "pessoa"), ("dividas", "canal"), ("dividas", "classificacao"),
                               ("dividas", "vencimento"), ("dividas", "codigo_barras")):
            if coluna not in {r[1] for r in self.conexao.execute(f"PRAGMA table_info({tabela})")}:
                self.conexao.execute(f"ALTER TABLE {tabela} ADD COLUMN {coluna} TEXT")
        self.conexao.execute("PRAGMA foreign_keys = ON")

    def segredo(self, nome: str) -> bytes:
        """Segredo aleatório guardado dentro do cofre (ex.: chave de HMAC das contas)."""
        with self.trava:
            linha = self.conexao.execute("SELECT valor FROM segredos WHERE nome=?", (nome,)).fetchone()
            if linha:
                return bytes(linha["valor"])
            valor = secrets.token_bytes(32)
            self.conexao.execute("INSERT INTO segredos VALUES (?, ?)", (nome, valor))
            return valor

    def hash_numero(self, texto: str) -> str:
        return hmac.new(self.segredo("contas"), texto.encode(), hashlib.sha256).hexdigest()

    def salvar(self) -> None:
        """Grava o cofre cifrado de forma atômica (nunca deixa arquivo pela metade)."""
        with self.trava:
            self.conexao.commit()
            claro = self.conexao.serialize()
            nonce = secrets.token_bytes(12)
            cifrado = AESGCM(self._chave).encrypt(nonce, claro, _MAGICO)
            self.arquivo.parent.mkdir(parents=True, exist_ok=True)
            temp = self.arquivo.with_suffix(".tmp")
            with open(temp, "wb") as f:
                f.write(_MAGICO + self._sal + nonce + cifrado)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(temp, 0o600)
            os.replace(temp, self.arquivo)

    def consultar(self, sql: str, params: tuple = ()) -> list[dict]:
        with self.trava:
            return [dict(r) for r in self.conexao.execute(sql, params).fetchall()]

    def fechar(self) -> None:
        self.salvar()
        self.conexao.close()
