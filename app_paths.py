"""Resolução de caminhos em execução normal e empacotada (PyInstaller / sys._MEIPASS)."""
from __future__ import annotations

import json
import os
import shutil
import sys

APP_NAME = "Robô Transparência CREA-MS"
VERSAO = "1.3 (16/12/2026)"
CONFIG_NAME = "config_portais.json"


def resource_path(relativo: str) -> str:
    """Caminho de um recurso embutido (assets, config padrão)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relativo)


def app_dir() -> str:
    """Pasta onde fica o .exe (ou o script) — local da config editável e das saídas."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def config_path() -> str:
    """Config externa ao lado do .exe; criada a partir da embutida na 1ª execução."""
    externo = os.path.join(app_dir(), CONFIG_NAME)
    if not os.path.exists(externo):
        embutido = resource_path(CONFIG_NAME)
        try:
            if os.path.exists(embutido) and os.path.abspath(embutido) != os.path.abspath(externo):
                shutil.copyfile(embutido, externo)
        except OSError:
            return embutido
    return externo if os.path.exists(externo) else resource_path(CONFIG_NAME)


def carregar_config() -> dict:
    with open(config_path(), "r", encoding="utf-8") as f:
        return json.load(f)


def salvar_config(cfg: dict) -> str:
    destino = os.path.join(app_dir(), CONFIG_NAME)
    with open(destino, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return destino


def pasta_diagnostico() -> str:
    p = os.path.join(app_dir(), "diagnostico")
    os.makedirs(p, exist_ok=True)
    return p
