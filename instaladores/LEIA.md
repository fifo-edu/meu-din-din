# Instaladores da Minha Bufunfa para computador

O programa de computador é o servidor Python, que vigia a pasta de extratos. Ele é empacotado com o PyInstaller, então quem instala não precisa ter o Python. O programa não abre janela de terminal. A tela é o navegador, sempre no endereço `127.0.0.1`, que só esta máquina alcança.

Editora e dona dos direitos: **Big Service Soluções em Informática Ltda**.

## Como funciona para o usuário

1. Ao abrir o ícone, o navegador mostra a tela de senha. Na primeira vez, o usuário cria a senha do cofre.
2. Os extratos OFX vão para a pasta **Meu Din Din › Importar**, dentro da pasta pessoal do usuário. A pasta manteve o nome antigo de propósito, para não perder os extratos e o cofre de quem já usa o programa. O programa importa cada arquivo e o move para `processados/`.
3. O cofre trava sozinho depois de 15 minutos sem uso. Em Privacidade há dois botões, **Travar agora** e **Fechar a Minha Bufunfa**.
4. Se o programa já estiver aberto, clicar de novo no ícone só reabre a página.

O cofre fica num lugar diferente em cada sistema:

| Sistema | Cofre e registro |
|---|---|
| Windows | `%LOCALAPPDATA%\Meu Din Din` |
| macOS | `~/Library/Application Support/Meu Din Din` |
| Linux | `~/.local/share/meu-din-din` |

Desinstalar o programa não apaga o cofre nem os extratos.

## Atualizar quem já instalou

Basta rodar o instalador da versão nova, como numa primeira instalação. O cofre, a senha e os extratos continuam como estavam.

- **Windows:** o instalador reconhece a versão anterior e instala na mesma pasta. Se o programa estiver aberto, ele o fecha antes. Nada se perde, porque toda alteração já é gravada no cofre na hora. Cada build no GitHub testa isso num Windows de verdade: instala, cria dados, instala por cima com o programa aberto e confere senha e lançamentos.
- **macOS:** arraste o app novo para Aplicativos e escolha "Substituir".
- **Linux:** `sudo apt install ./MeuDinDin-<versão>-linux-amd64.deb`. O pacote novo substitui o antigo.

## Aviso de nova versão

O programa de computador avisa quando sai uma versão nova. Ele mostra uma faixa no topo da tela com o link de download.

- **Como consulta:** uma vez por dia, ele lê `https://github.com/fifo-edu/meu-din-din-versoes/releases/latest/download/versao.json`. Nada do usuário é enviado, e cada consulta aparece no registro de saídas.
- **Como desligar:** em Privacidade, no interruptor "Procurar atualizações".
- **O que ele não faz:** não baixa nem instala nada sozinho.

**Configurar uma vez:**
1. Crie o repositório **público** `fifo-edu/meu-din-din-versoes`, com um README. Ele guarda só os instaladores.
2. Crie um token "fine-grained" só para esse repositório, com Contents em Read and write.
3. Salve o token como o segredo `ATUALIZA_2` (também aceita `ATUALIZA` ou `VERSOES_TOKEN`) no repositório privado `meu-din-din`.

**Publicar uma versão:**
1. Troque o número em `meu_din_din/__init__.py`. Ele é o único lugar da versão, e os instaladores leem dele.
2. Em Actions › Instaladores › Run workflow, marque **publicar** e escreva em **notas** o que mudou.
3. O workflow testa, gera os instaladores e faz duas publicações:
   - um rascunho no repositório privado;
   - a versão pública, com o `versao.json`, no repositório de versões.

   Os programas instalados avisam em até um dia.

## O que sai para cada sistema

| Sistema | Arquivo | Instalação |
|---|---|---|
| Windows 10/11 (64 bits) | `MeuDinDin-0.1.1-windows-instalador.exe` | Assistente em português. Instala só para o usuário, sem pedir administrador. Cria atalhos e pode abrir junto com o Windows. |
| macOS 11 ou mais novo | `MeuDinDin-0.1.1-macos-apple-silicon.dmg` e `MeuDinDin-0.1.1-macos-intel.dmg` | Arrastar para Aplicativos. |
| Linux (Ubuntu, Debian, Mint) | `MeuDinDin-0.1.1-linux-amd64.deb` | Abrir o arquivo com duplo clique, ou rodar `sudo apt install ./MeuDinDin-0.1.1-linux-amd64.deb`. |
| Outras distribuições Linux | `MeuDinDin-0.1.1-linux-amd64.tar.gz` | Descompactar e rodar `MeuDinDin/MeuDinDin`. |

Cada instalador só pode ser gerado no próprio sistema. O caminho mais simples é o GitHub Actions, que gera os três de uma vez.

## Gerar no GitHub (recomendado)

O arquivo `.github/workflows/instaladores.yml` já está pronto.

1. Suba o projeto para um repositório privado no GitHub.
2. Na aba **Actions**, rode **Instaladores** com o botão "Run workflow". Os arquivos aparecem em "Artifacts" no fim da execução.
3. Para lançar uma versão, crie uma tag, por exemplo `git tag v0.1.1` seguido de `git push --tags`. O workflow cria uma Release em rascunho com os instaladores anexados.

## Gerar na própria máquina

Rode tudo na raiz do projeto, com Python 3.11 ou mais novo:

```bash
pip install "cryptography>=42" "pyinstaller==6.22.*"
pyinstaller --noconfirm instaladores/meu-din-din.spec
```

Depois rode o passo do seu sistema:

- **Windows:** instale o [Inno Setup 6](https://jrsoftware.org/isinfo.php) e rode `iscc instaladores\windows\meu-din-din.iss`.
- **macOS:** `bash instaladores/macos/construir_dmg.sh`
- **Linux:** `bash instaladores/linux/construir_deb.sh`

Os arquivos ficam em `dist/instaladores/`.

## Assinatura digital (para não aparecer aviso de segurança)

Sem assinatura, os instaladores funcionam, mas o sistema avisa:

- **Windows:** o SmartScreen mostra "O Windows protegeu o computador". O usuário precisa clicar em "Mais informações" e depois em "Executar assim mesmo".
  - Para tirar o aviso, compre um certificado de assinatura de código em nome da Big Service (Certum, Sectigo, DigiCert ou outra certificadora).
  - Depois salve no GitHub os segredos `WINDOWS_CERT_PFX_BASE64` (o arquivo .pfx em base64) e `WINDOWS_CERT_SENHA`. O workflow passa a assinar sozinho.
  - Hoje, muitos certificados vêm num token físico ou na nuvem. Nesse caso, o passo de assinar muda conforme o fornecedor.
- **macOS:** o Gatekeeper bloqueia o primeiro uso. O usuário precisa abrir com o botão direito e escolher "Abrir", ou liberar em Ajustes › Privacidade e Segurança.
  - Para tirar o aviso, use a mesma conta Apple Developer do app de iPhone (US$ 99 por ano). Crie um certificado "Developer ID Application" e, no Mac, rode:

```bash
export MDD_ASSINATURA="Developer ID Application: Big Service Soluções em Informática Ltda (SEU_TIME)"
export MDD_PERFIL_NOTARIZACAO=meu-perfil   # criado antes com: xcrun notarytool store-credentials
bash instaladores/macos/construir_dmg.sh
```

- **Linux:** não precisa de assinatura.

## Antes de publicar

- O e-mail do mantenedor no `.deb` é provisório (`suporte@meudindin.invalid`). Troque-o em `instaladores/linux/construir_deb.sh`.
- A versão fica só em `meu_din_din/__init__.py`. O `.spec`, o Inno Setup e os scripts do Mac e do Linux leem dela.

## Arquivos

- `meu_din_din/desktop.py`: o programa de computador. Ele cuida da tela de senha, da trava por inatividade e de abrir uma instância só.
- `web/trava.html`: a tela de senha.
- `instaladores/meu-din-din.spec`: a receita do PyInstaller.
- `instaladores/icone.*`: o ícone da nota com asas, em PNG, ICO (Windows) e ICNS (Mac).
- `instaladores/windows`, `macos` e `linux`: os scripts de cada instalador.
