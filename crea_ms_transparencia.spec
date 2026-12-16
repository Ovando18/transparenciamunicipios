# -*- mode: python ; coding: utf-8 -*-
# Gera um executável único (onefile, sem console) com logo e config embutidos.
# Uso:  pyinstaller --noconfirm --clean crea_ms_transparencia.spec

a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('assets/crea_ms_logo.png', 'assets'),
        ('assets/crea_ms.ico', 'assets'),
        ('config_portais.json', '.'),
    ],
    hiddenimports=['scrapers.base', 'scrapers.portal_scraper', 'scrapers.detector', 'scrapers.inspector',
                   'PIL._tkinter_finder', 'lxml.etree', 'lxml._elementpath'],
    excludes=['pandas', 'numpy', 'matplotlib', 'scipy', 'pytest', 'streamlit'],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name='RoboTransparencia_CREA-MS',
    icon='assets/crea_ms.ico',
    console=False,
    upx=False,
    runtime_tmpdir=None,
)
