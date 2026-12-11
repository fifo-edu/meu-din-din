# Minha Bufunfa: app para Android e iPhone

O app roda inteiro no celular. Ele usa a mesma tela do computador (`web/index.html`) e o núcleo em TypeScript (`nucleo/src`), que dá o mesmo resultado que o Python. Nenhum dado sai do aparelho:

- O cofre fica em `cofre.mdd`, na área privada do app. É criptografado com AES-256-GCM e uma chave PBKDF2 (600 mil rodadas) tirada da senha.
- Os números de conta não são guardados inteiros, só o HMAC e os 4 últimos dígitos.
- O app não carrega nada da internet. As fontes vão dentro do app, e o CSP bloqueia qualquer conexão externa (P1).
- O app trava depois de 60 segundos em segundo plano e pede a senha de novo.
- No Android, o backup na nuvem e a cópia para outro aparelho estão desligados para o cofre.

## O que você precisa

| Para | Precisa |
|---|---|
| Android | Android Studio 2025.2.1 ou mais novo (ele já instala o JDK) e Node 22 |
| iPhone | Um Mac com Xcode 26 ou mais novo e Node 22 |
| Publicar no Google Play | Conta de desenvolvedor Google Play (taxa única de US$ 25) |
| Publicar na App Store | Apple Developer Program (US$ 99 por ano) |

O projeto do iPhone só compila em um Mac.

## Gerar o app

Rode estes comandos dentro da pasta `app/`, que precisa estar ao lado de `web/`, `nucleo/` e `meu_din_din/`:

```bash
npm install
npm run android   # monta o www/, sincroniza e abre o Android Studio
npm run ios       # o mesmo, abrindo o Xcode (só no Mac)
```

- **Android Studio:** escolha um celular ou emulador e clique em Run. Para publicar, use Build > Generate Signed App Bundle e gere o `.aab`.
- **Xcode:** em Signing & Capabilities, escolha seu time. Depois use Product > Archive e envie pelo Organizer.
- **TestFlight sem Mac:** a workflow **TestFlight (iPhone)** monta, assina e envia o app pelo GitHub Actions. O passo a passo da conta Apple e dos segredos está em [`TESTFLIGHT.md`](TESTFLIGHT.md).

Toda vez que mudar `web/index.html` ou o núcleo, rode `npm run sync` de novo.

## Importar extratos

Há dois caminhos:

1. Use o botão **Importar OFX** no app, que abre o seletor de arquivos.
2. Use **"Abrir com Minha Bufunfa"**, a partir do app do banco, do e-mail ou da pasta de arquivos:
   - No Android, o app aparece para arquivos OFX (`application/x-ofx`) e também para arquivos genéricos, porque muitos bancos mandam o OFX sem tipo. Se o arquivo não for OFX, o app avisa e não importa nada.
   - No iPhone, o app se declara como leitor de arquivos `.ofx`, pelo `CFBundleDocumentTypes` no `Info.plist`.

## Antes de publicar

- **Ícone e tela de abertura.** Os de agora são os padrões do Capacitor. Gere os definitivos com `npx @capacitor/assets generate`, a partir de um `icon.png` de 1024×1024 com a nota de asas.
- **Identificador.** O app usa `br.com.meudindin.app`. Troque-o em `capacitor.config.json` antes da primeira publicação, porque ele não muda depois.
- **Segurança de dados nas lojas.** O app não coleta nem compartilha dados, então declare isso no formulário "Data safety" do Google e em "App Privacy" da Apple.
- **Criptografia.** O `Info.plist` já diz `ITSAppUsesNonExemptEncryption = false`, porque a criptografia só protege dados do próprio usuário no aparelho, o que é isento.
- **Permissão de internet no Android.** O `AndroidManifest.xml` mantém a permissão de internet, porque o WebView do Capacitor precisa dela para abrir a própria tela. Quem impede conexões externas é o CSP da página.

## Arquivos

- `src/main.ts`: cuida do cofre no aparelho, da tela de senha, da importação e da trava automática.
- `construir.mjs`: monta o `www/` a partir de `web/index.html`, empacota o núcleo com o esbuild e copia o `sql-wasm.wasm` e as fontes.
- `android/` e `ios/`: são os projetos nativos, gerados pelo Capacitor 8.3.8 e já com a associação de `.ofx`.
- `www/`: é gerada pelo build. Não edite.
