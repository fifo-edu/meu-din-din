# Minha Bufunfa

Finanças pessoais que rodam no seu computador, com os [preceitos de privacidade](PRECEITOS.md)
como base de todo o código.

## Como rodar

```
pip install cryptography
python -m meu_din_din            # pede a senha do cofre na primeira vez
```

Abra http://127.0.0.1:8765 e coloque os arquivos OFX em `~/MeuDinDin/importar`.
Cada arquivo é importado sozinho e depois movido para `processados/AAAA-MM/`
(ou `erros/`, com o motivo). Use `--apagar-originais` para apagá-lo após importar.

## Backend

```
meu_din_din/
  ofx.py          leitor de OFX 1.x (SGML) e 2.x (XML), tolerante aos formatos dos bancos
  instituicoes.py reconhece o banco (código COMPE, ORG/FID, nome do arquivo) e aprende os desconhecidos
  cofre.py        SQLite em memória; no disco só um arquivo AES-256-GCM, chave derivada da senha (scrypt)
  importador.py   padrão único de lançamento, sem duplicar (FITID ou resumo), conta guardada só pelos 4 finais
  vigia.py        vigia a pasta e só importa arquivos que terminaram de ser copiados
  categorias.py   categorias por palavra-chave + regras que aprendem com as suas correções
  ofertas.py      ofertas pertinentes escolhidas no computador (P10), catálogo em ofertas_catalogo.json
  servidor.py     só 127.0.0.1, checa o Host, token para alterações, CSP que impede a página de falar com fora
```

Aberta pelo servidor local, a página lê tudo de `/api/painel` (e do orçamento, ofertas e auditoria).
Aberta fora dele (como na prévia), mostra os dados de exemplo.

API: `GET /api/resumo?mes=AAAA-MM` (ou `?de=AAAA-MM-DD&ate=AAAA-MM-DD`), `/api/contas`,
`/api/lancamentos?mes=&de=&ate=&conta=&q=`,
`/api/instituicoes`, `/api/importacoes`, `/api/orcamento?mes=`, `/api/painel`, `/api/ofertas`, `/api/auditoria`; `POST /api/instituicoes/<id>` com `{"nome": ...}`,
`POST /api/lancamentos/<id>/categoria` com `{"categoria": ...}`, `POST /api/ofertas/<id>/ocultar`,
`POST /api/orcamento` com `{"mes": "AAAA-MM", "meta": 3800, "categorias": {"Mercado": 1300}}`.

## Camada de privacidade

```
meu_din_din/privacidade/
  preceitos.py    os preceitos P1 a P9 e a configuração do usuário
  anonimizador.py troca CPF, CNPJ, cartão, conta, PIX e nomes por códigos (P3, P4)
  mensagens.py    os únicos tipos de mensagem que podem sair (P1, P2, P5)
  portao.py       o portão de saída: único caminho para a IA e a internet
  auditoria.py    registro local encadeado por hash (P6)
  alertas.py      aviso imediato por e-mail e WhatsApp (P9)
```

## Uso

```python
from meu_din_din.privacidade import (
    Alertador, CanalEmail, CanalWhatsApp, Configuracao,
    ConsultaEstabelecimento, PortaoDeSaida,
)

config = Configuracao(nomes_protegidos=["Seu Nome Completo"])
alertas = Alertador([
    CanalEmail("smtp.exemplo.com", 465, "usuario", "senha", "remetente@...", "voce@..."),
    CanalWhatsApp(token="...", id_numero_remetente="...", numero_destino="55119..."),
])
portao = PortaoDeSaida(config, transporte=chamar_claude, alertador=alertas)
portao.enviar(ConsultaEstabelecimento("PAG*JOSE123", Decimal("45.90"), date.today()),
              "classificar_lancamento")
```

`transporte` é a função que de fato chama a API. Ela recebe só o conteúdo já
anonimizado e verificado.

## WhatsApp

O canal usa a WhatsApp Cloud API da Meta. Ela exige uma conta WhatsApp Business,
um número remetente e um modelo de mensagem aprovado (padrão: `alerta_seguranca`,
com uma variável no corpo).

## Testes

```
pip install pytest
python -m pytest
```
