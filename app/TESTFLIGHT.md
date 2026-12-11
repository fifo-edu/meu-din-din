# Publicar o app do iPhone no TestFlight

Este guia leva a Minha Bufunfa do zero até o TestFlight, sem precisar de um Mac.
Quem compila e envia é o GitHub Actions (workflow **TestFlight (iPhone)**, em
`.github/workflows/testflight.yml`). Você só faz a parte da Apple uma vez e grava
7 segredos no GitHub.

Tempo total: de 1 a 3 semanas, quase todo esperando o D-U-N-S e a Apple aprovar a conta.
Depois disso, cada envio leva uns 20 minutos e é um clique.

---

## 1. Abrir a conta Apple Developer da Big Service

A conta precisa ser de **organização**, em nome da Big Service Soluções em Informática Ltda,
para o app aparecer como sendo da empresa.

**Antes de começar, tenha em mãos:**

- **Número D-U-N-S da empresa.** É gratuito. Consulte se a Big Service já tem um em
  <https://developer.apple.com/enroll/duns-lookup/>. Se não tiver, peça pela mesma página.
  A Dun & Bradstreet pode levar até 5 dias úteis (às vezes mais) e pode ligar para confirmar dados.
  Use o nome jurídico e o endereço exatamente como estão no CNPJ.
- **Um Apple ID** da pessoa que vai inscrever a empresa, com verificação em duas etapas ligada.
  Essa pessoa precisa ter autoridade para assinar contratos pela Big Service (sócio ou procurador).
- **Site da empresa** no ar, com o mesmo nome da empresa, e um **e-mail com o domínio da empresa**.
- **Cartão de crédito internacional** para a anuidade de **US$ 99**.

**Inscrição:**

1. Entre em <https://developer.apple.com/programs/enroll/> (ou pelo app **Apple Developer** no iPhone) com o Apple ID.
2. Escolha **Organization**, preencha o D-U-N-S e os dados da empresa.
3. A Apple confere os dados e pode ligar para a empresa. Atenda e confirme.
4. Quando aprovarem, pague os US$ 99. A conta fica ativa em até 48 horas.
5. Em <https://appstoreconnect.apple.com>, abra **Business** (Negócios) e aceite os contratos que aparecerem.

## 2. Registrar o identificador e criar o app

O app usa o identificador **`br.com.meudindin.app`**. Ele não pode mudar depois do primeiro envio.
Se a Big Service preferir outro (por exemplo `br.com.bigservice.meudindin`), avise antes:
é preciso trocar no `app/capacitor.config.json`, no projeto do iPhone e na workflow.

1. Em <https://developer.apple.com/account/resources/identifiers/list>, clique em **+**,
   escolha **App IDs** e depois **App**.
2. Descrição: `Minha Bufunfa`. Bundle ID: **Explicit**, `br.com.meudindin.app`. Não marque nenhuma capacidade extra. Salve.
3. Em <https://appstoreconnect.apple.com/apps>, clique em **+** e em **Novo app**:
   - Plataforma: **iOS**
   - Nome: `Minha Bufunfa` (se já existir na loja, use uma variação, como `Minha Bufunfa Finanças`). Se o app já foi criado como `Meu Din Din`, troque o nome em App Store Connect › Informações do app; o Bundle ID e o SKU continuam os mesmos
   - Idioma principal: **Português (Brasil)**
   - Bundle ID: `br.com.meudindin.app`
   - SKU: `meu-din-din`
   - Acesso: **Acesso total**

## 3. Criar a chave da API (para o GitHub enviar o build)

1. No App Store Connect, vá em **Usuários e acesso > Integrações > App Store Connect API**.
2. Na aba **Chaves da equipe**, clique em **+**. Nome: `GitHub TestFlight`. Acesso: **App Manager**.
3. Baixe o arquivo `AuthKey_XXXXXXXXXX.p8`. **A Apple só deixa baixar uma vez.** Guarde em lugar seguro.
4. Anote o **ID da chave** (Key ID, 10 caracteres) e o **ID do emissor** (Issuer ID, no topo da página).

## 4. Criar o certificado de distribuição (sem Mac)

Os comandos abaixo funcionam no Windows (no **Git Bash**, que vem com o Git), no Linux e no Mac.
Faça numa pasta só sua, fora do repositório.

```bash
openssl genrsa -out distribuicao.key 2048
openssl req -new -key distribuicao.key -out distribuicao.csr -subj "/CN=Big Service/C=BR"
```

1. Em <https://developer.apple.com/account/resources/certificates/list>, clique em **+**,
   escolha **Apple Distribution** e envie o `distribuicao.csr`.
2. Baixe o certificado (`distribution.cer`) para a mesma pasta e rode:

```bash
openssl x509 -inform DER -in distribution.cer -out distribuicao.pem
openssl pkcs12 -export -legacy -inkey distribuicao.key -in distribuicao.pem -out distribuicao.p12
```

O último comando pede uma senha. Crie uma forte e anote: ela vira o segredo `IOS_CERT_SENHA`.
Se o `openssl` reclamar do `-legacy`, rode de novo sem essa opção.

Guarde o `distribuicao.key` e o `distribuicao.p12` em lugar seguro. O certificado vale 1 ano.

## 5. Criar o perfil de distribuição

1. Em <https://developer.apple.com/account/resources/profiles/list>, clique em **+**.
2. Escolha **App Store Connect** (em Distribution).
3. App ID: `br.com.meudindin.app`. Certificado: o que você acabou de criar.
4. Nome: `Minha Bufunfa App Store`. Baixe o arquivo `.mobileprovision`.

## 6. Descobrir o Team ID

Em <https://developer.apple.com/account>, em **Membership details**, copie o **Team ID** (10 caracteres).

## 7. Gravar os segredos no GitHub

No repositório, vá em **Settings > Secrets and variables > Actions > New repository secret**
e crie estes 7 segredos. O GitHub esconde os valores; nem a workflow nem o Claude conseguem lê-los de volta.

| Nome do segredo | O que colar |
|---|---|
| `APPLE_TEAM_ID` | O Team ID (passo 6) |
| `ASC_KEY_ID` | O ID da chave (passo 3) |
| `ASC_ISSUER_ID` | O ID do emissor (passo 3) |
| `ASC_KEY_P8` | O conteúdo inteiro do `AuthKey_XXXXXXXXXX.p8`, aberto no Bloco de Notas, com as linhas `BEGIN` e `END` |
| `IOS_CERT_P12_BASE64` | O `distribuicao.p12` convertido em texto (veja abaixo) |
| `IOS_CERT_SENHA` | A senha que você criou no passo 4 |
| `IOS_PERFIL_BASE64` | O `.mobileprovision` convertido em texto (veja abaixo) |

Para converter um arquivo em texto e já copiar:

- **Windows (PowerShell):**
  `[Convert]::ToBase64String([IO.File]::ReadAllBytes("$PWD\distribuicao.p12")) | Set-Clipboard`
- **Mac:** `base64 -i distribuicao.p12 | pbcopy`
- **Linux:** `base64 -w0 distribuicao.p12`

Repita com o arquivo `.mobileprovision` (troque o nome do arquivo no comando).

## 8. Enviar ao TestFlight

1. No GitHub, abra **Actions > TestFlight (iPhone) > Run workflow**.
2. Deixe a versão em branco para usar a do `app/package.json`, ou escreva uma (ex.: `0.1.0`). Clique em **Run workflow**.
3. Em uns 20 minutos a execução fica verde. A Apple ainda leva de 5 a 30 minutos para processar o build.
4. No App Store Connect, abra o app e a aba **TestFlight**:
   - **Teste interno:** crie um grupo, adicione pessoas da equipe (até 100, precisam estar em Usuários e acesso). Não passa por revisão.
   - **Teste externo:** qualquer pessoa por e-mail ou link público (até 10 mil). O primeiro build passa por uma revisão rápida da Apple, que pede uma descrição do teste e um contato.
5. Quem vai testar instala o app **TestFlight** no iPhone e aceita o convite.

Cada build fica disponível por 90 dias. O número do build é a data e a hora do envio, então nunca repete.

## Se algo der errado

| Mensagem | O que fazer |
|---|---|
| `Faltam segredos do repositório` | Confira os nomes no passo 7, letra por letra. |
| `No signing certificate "Apple Distribution" found` | O `IOS_CERT_P12_BASE64` ou a `IOS_CERT_SENHA` não batem. Gere o `.p12` de novo. |
| `No profile for team ... matching` | O perfil não é do tipo App Store, não usa este certificado ou é de outro Bundle ID. Refaça o passo 5. |
| `Authentication failed` / `401` no envio | Confira `ASC_KEY_ID`, `ASC_ISSUER_ID` e se o `.p8` foi colado inteiro. |
| `No suitable application records were found` | O app ainda não foi criado no App Store Connect (passo 2). |
| `You have not accepted the latest agreement` | Aceite os contratos em App Store Connect > Business. |

O log completo da compilação fica em **Artifacts** da execução, com o nome `log-xcodebuild`.

## Todo ano

O certificado e o perfil vencem em 1 ano. Repita os passos 4 e 5 e troque
`IOS_CERT_P12_BASE64`, `IOS_CERT_SENHA` e `IOS_PERFIL_BASE64`. A anuidade de US$ 99 também é renovada todo ano.
