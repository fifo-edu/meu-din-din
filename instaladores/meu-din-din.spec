# PyInstaller: gera o programa da Minha Bufunfa para o sistema em que roda.
#   pyinstaller --noconfirm instaladores/meu-din-din.spec   (rodar na raiz do projeto)
import sys
from pathlib import Path

RAIZ = Path(SPECPATH).parent
import re as _re
VERSAO = _re.search(r'__version__ = "([^"]+)"', (RAIZ / "meu_din_din" / "__init__.py").read_text()).group(1)
EDITORA = "Big Service Soluções em Informática Ltda"

dados = [
    (str(RAIZ / "web" / "index.html"), "web"),
    (str(RAIZ / "web" / "trava.html"), "web"),
    (str(RAIZ / "web" / "favicon.png"), "web"),
    (str(RAIZ / "web" / "fontes"), "web/fontes"),
    (str(RAIZ / "meu_din_din" / "ofertas_catalogo.json"), "meu_din_din"),
]

def _versao_windows() -> str:
    """Gera os dados de versão do .exe a partir de meu_din_din/__init__.py."""
    n = (tuple(int(x) for x in VERSAO.split(".")) + (0, 0, 0, 0))[:4]
    modelo = (RAIZ / "instaladores" / "windows" / "versao.txt").read_text(encoding="utf-8")
    texto = modelo.replace("(0, 1, 1, 0)", str(n)).replace("0.1.1", VERSAO)
    saida = Path(workpath) / "versao_windows.txt"
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(texto, encoding="utf-8")
    return str(saida)


a = Analysis(
    [str(RAIZ / "instaladores" / "iniciar.py")],
    pathex=[str(RAIZ)],
    datas=dados,
    excludes=["tkinter", "unittest", "pydoc", "test"],
    noarchive=False,
)
pyz = PYZ(a.pure)
icone = str(RAIZ / "instaladores" / ("icone.ico" if sys.platform == "win32" else "icone.icns" if sys.platform == "darwin" else "icone.png"))

exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="MeuDinDin",
    console=False,            # sem janela de terminal
    icon=icone,
    version=_versao_windows() if sys.platform == "win32" else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="MeuDinDin")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Minha Bufunfa.app",
        icon=icone,
        bundle_identifier="br.com.bigservice.meudindin",
        version=VERSAO,
        info_plist={
            "CFBundleDisplayName": "Minha Bufunfa",
            "CFBundleShortVersionString": VERSAO,
            "NSHumanReadableCopyright": f"© 2026 {EDITORA}",
            "LSUIElement": True,                 # roda em segundo plano, a tela é o navegador
            "LSMinimumSystemVersion": "11.0",
        },
    )
