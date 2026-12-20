"""Detecção automática do padrão de portal a partir da página inicial."""
from __future__ import annotations

import time
from urllib.parse import urljoin

from municipalities_data import normalizar
from .base import Http, LogFn, carregar_json, raiz_portal
from .portal_scraper import REGISTRO, PortalScraper


def detectar_perfil(html: str, url: str, cfg: dict) -> tuple[str, int]:
    """Retorna (nome_do_perfil, pontuação) com base nas 'assinaturas' de cada perfil."""
    alvo = normalizar(html[:300_000] + " " + url)
    melhor, pts_melhor = "generico", 0
    for nome, perfil in cfg.get("perfis", {}).items():
        pts = sum(1 for a in perfil.get("assinaturas", []) if normalizar(a) in alvo)
        if pts > pts_melhor:
            melhor, pts_melhor = nome, pts
    return melhor, pts_melhor


def _api_scpi_responde(url: str, http: Http) -> bool:
    """O SCPI responde JSON em VersaoJson/... mesmo quando a página inicial é lenta ou diferente."""
    teste = urljoin(raiz_portal(url), f"VersaoJson/LicitacoesEContratos/?Listagem=DefineExercicio"
                                      f"&ConectarExercicio={time.localtime().tm_year}")
    try:
        r = http.get(teste)
    except Exception as e:  # noqa: BLE001
        if e.__class__.__name__ == "Cancelado":
            raise
        return False
    return r.status_code < 400 and carregar_json(r.text) is not None


def criar_scraper(url: str, cfg: dict, http: Http, log: LogFn, opcoes_municipio: dict | None = None) -> PortalScraper:
    op = opcoes_municipio or {}
    perfis = cfg.get("perfis", {})
    nome = op.get("perfil", "auto")
    home = ""
    if nome in ("", "auto"):
        erro = None
        try:
            r = http.get(url)
            if r.status_code >= 400:
                erro = ConnectionError(f"HTTP {r.status_code} na página inicial")
            else:
                home = r.text
        except Exception as e:  # noqa: BLE001
            if e.__class__.__name__ == "Cancelado":
                raise
            erro = e
        nome, pts = detectar_perfil(home, url, cfg) if home else ("generico", 0)
        if nome == "generico" and "fiorilli_scpi" in perfis and _api_scpi_responde(url, http):
            nome = "fiorilli_scpi"
            log("  Perfil detectado: fiorilli_scpi (a API Dados Abertos do SCPI respondeu)"
                + (f"; a página inicial falhou: {erro.__class__.__name__}" if erro else ""))
        elif erro is not None:
            raise erro
        else:
            log(f"  Perfil detectado: {nome} (assinaturas: {pts})")
    else:
        log(f"  Perfil definido na configuração: {nome}")
    perfil = perfis.get(nome) or perfis.get("generico", {})
    classe = REGISTRO.get(nome, REGISTRO.get(perfil.get("classe", "generico"), PortalScraper))
    sc = classe(url, perfil, cfg, http, log, op)
    sc.nome_perfil = nome
    if home:
        sc._home_html = home
    return sc
