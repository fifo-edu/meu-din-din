#!/bin/bash
# Gera o pacote .deb (Ubuntu, Debian, Mint) e um .tar.gz para as outras distribuições.
# Rode na raiz do projeto depois do PyInstaller.
set -euo pipefail
VERSAO=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' meu_din_din/__init__.py)
ARQ=$(dpkg --print-architecture 2>/dev/null || echo amd64)
SAIDA=dist/instaladores
mkdir -p "$SAIDA"
PACOTE=$(mktemp -d)/meu-din-din_${VERSAO}_${ARQ}

install -d "$PACOTE/DEBIAN" "$PACOTE/opt" "$PACOTE/usr/bin" \
  "$PACOTE/usr/share/applications" "$PACOTE/usr/share/icons/hicolor/512x512/apps" "$PACOTE/usr/share/doc/meu-din-din"
cp -R dist/MeuDinDin "$PACOTE/opt/meu-din-din"
ln -s /opt/meu-din-din/MeuDinDin "$PACOTE/usr/bin/meu-din-din"
install -m 644 instaladores/linux/meu-din-din.desktop "$PACOTE/usr/share/applications/"
install -m 644 instaladores/icone-512.png "$PACOTE/usr/share/icons/hicolor/512x512/apps/meu-din-din.png"
printf 'Minha Bufunfa\nCopyright © 2026 Big Service Soluções em Informática Ltda. Todos os direitos reservados.\n' \
  > "$PACOTE/usr/share/doc/meu-din-din/copyright"
TAMANHO=$(du -sk "$PACOTE" | cut -f1)
cat > "$PACOTE/DEBIAN/control" <<CONTROL
Package: meu-din-din
Version: $VERSAO
Section: misc
Priority: optional
Architecture: $ARQ
Installed-Size: $TAMANHO
Recommends: xdg-utils
Maintainer: Big Service Soluções em Informática Ltda <suporte@meudindin.invalid>
Description: Minha Bufunfa - finanças pessoais no seu computador
 Importa extratos OFX de bancos e cartões, guarda tudo num cofre
 criptografado neste computador e mostra para onde vai o dinheiro.
CONTROL
cat > "$PACOTE/DEBIAN/prerm" <<'PRERM'
#!/bin/sh
pkill -x MeuDinDin 2>/dev/null || true
exit 0
PRERM
chmod 755 "$PACOTE/DEBIAN/prerm"
dpkg-deb --root-owner-group --build "$PACOTE" "$SAIDA/MeuDinDin-$VERSAO-linux-$ARQ.deb"
tar -C dist -czf "$SAIDA/MeuDinDin-$VERSAO-linux-$ARQ.tar.gz" MeuDinDin
echo "Pronto: $SAIDA"
