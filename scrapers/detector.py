"""Detecção automática do padrão de portal a partir da página inicial."""
from __future__ import annotations

from municipalities_data import normalizar
from .base import Http, LogFn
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


def criar_scraper(url: str, cfg: dict, http: Http, log: LogFn, opcoes_municipio: dict | None = None) -> PortalScraper:
    op = opcoes_municipio or {}
    perfis = cfg.get("perfis", {})
    nome = op.get("perfil", "auto")
    home = ""
    if nome in ("", "auto"):
        r = http.get(url)
        if r.status_code >= 400:
            raise ConnectionError(f"HTTP {r.status_code} na página inicial")
        home = r.text
        nome, pts = detectar_perfil(home, r.url, cfg)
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
