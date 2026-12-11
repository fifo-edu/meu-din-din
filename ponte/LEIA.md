# Ponte: servidor mínimo do link de pagamento

Programa único em Python, sem dependências (`ponte.py`). Faz duas coisas:

1. **Conexão da conta Mercado Pago.** Troca o código de autorização pelo token usando
   o segredo da aplicação da Big Service, entrega o token uma vez ao programa que
   pediu e esquece (fica no máximo 10 minutos na memória).
2. **Aviso de pago.** Guarda só código aleatório, hash da chave de quem cobrou,
   status e data. Apaga avisos com mais de 90 dias.

Não guarda nome, valor, CPF, descrição, link ou token. Não registra códigos nos logs.

## O que a Big Service precisa fazer

1. Em https://www.mercadopago.com.br/developers/panel/app, com a conta da empresa,
   criar a aplicação "Minha Bufunfa" (produto: Checkout Pro / pagamentos online).
2. Em "Redirect URL", cadastrar `https://<endereço da ponte>/mp/retorno`.
3. Guardar `Client ID` e `Client Secret` só nas variáveis de ambiente da hospedagem.

## Hospedagem

Qualquer serviço que rode Python 3.11+ com HTTPS serve. Variáveis:

| Variável | Valor |
|---|---|
| `MP_CLIENT_ID` | Client ID da aplicação |
| `MP_CLIENT_SECRET` | Client Secret da aplicação |
| `PONTE_URL` | endereço público, ex.: `https://ponte.meudindin.com.br` |
| `PONTE_BANCO` | arquivo SQLite em disco persistente, ex.: `/dados/avisos.db` |
| `PORT` | porta (a hospedagem costuma definir) |

Comando: `python ponte/ponte.py`. Saúde: `GET /saude`.

Depois de no ar, o endereço entra em `PONTE_PADRAO` (`meu_din_din/cobranca.py`)
e sai numa nova versão. Para testar antes, rode o programa com `MDD_PONTE=<endereço>`.

## Antes de liberar

Testar no ambiente de testes do Mercado Pago (usuários de teste) se o link com
`&mdd=<código>` no fim abre normalmente e se a busca por `external_reference`
encontra o pagamento.
