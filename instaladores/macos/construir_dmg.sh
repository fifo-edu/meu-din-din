#!/bin/bash
# Gera o .dmg da Minha Bufunfa no Mac. Rode na raiz do projeto depois do PyInstaller.
# Para assinar e autenticar na Apple, defina antes:
#   MDD_ASSINATURA="Developer ID Application: Big Service Soluções em Informática Ltda (TIME)"
#   MDD_PERFIL_NOTARIZACAO=perfil-salvo-com-notarytool-store-credentials
set -euo pipefail
VERSAO=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' meu_din_din/__init__.py)
APP="dist/Minha Bufunfa.app"
SAIDA="dist/instaladores/MeuDinDin-$VERSAO-macos.dmg"
mkdir -p dist/instaladores

if [[ -n "${MDD_ASSINATURA:-}" ]]; then
  codesign --force --deep --options runtime --timestamp --sign "$MDD_ASSINATURA" "$APP"
fi

PASTA=$(mktemp -d)
cp -R "$APP" "$PASTA/"
ln -s /Applications "$PASTA/Aplicativos"
rm -f "$SAIDA"
# O hdiutil às vezes falha com "Resource busy" nas máquinas do GitHub: tenta de novo.
for tentativa in 1 2 3 4 5; do
  if hdiutil create -volname "Minha Bufunfa" -srcfolder "$PASTA" -ov -format UDZO "$SAIDA"; then break; fi
  [[ $tentativa == 5 ]] && exit 1
  echo "hdiutil falhou, tentando de novo ($tentativa)…"; sleep $((tentativa * 5))
done
rm -rf "$PASTA"

if [[ -n "${MDD_ASSINATURA:-}" ]]; then
  codesign --sign "$MDD_ASSINATURA" --timestamp "$SAIDA"
fi
if [[ -n "${MDD_PERFIL_NOTARIZACAO:-}" ]]; then
  xcrun notarytool submit "$SAIDA" --keychain-profile "$MDD_PERFIL_NOTARIZACAO" --wait
  xcrun stapler staple "$SAIDA"
fi
echo "Pronto: $SAIDA"
