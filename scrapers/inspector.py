"""Modo de inspeção/diagnóstico.

Analisa uma URL de portal ou um arquivo HTML salvo ("Salvar página como..." no
navegador) e produz um relatório com: perfil detectado, formulários e campos
(ASP.NET), botões de consulta, links candidatos a Contratos/OS/Empenhos e as
tabelas encontradas com o mapeamento de colunas sugerido. O relatório indica o
que ajustar em config_portais.json.
"""
from __future__ import annotations

import os
import time

from bs4 import BeautifulSoup

from municipalities_data import normalizar
from .base import PARSER, Http, LogFn, campos_formulario, eh_webforms, extrair_tabelas, mapear_colunas, texto
from .detector import detectar_perfil


def inspecionar_html(html: str, url: str, cfg: dict) -> str:
    L: list[str] = []
    perfil, pts = detectar_perfil(html, url, cfg)
    soup = BeautifulSoup(html, PARSER)
    L.append(f"URL/arquivo: {url}")
    L.append(f"Título: {texto(soup.title) if soup.title else '-'}")
    L.append(f"Tamanho do HTML: {len(html):,} caracteres".replace(",", "."))
    L.append(f"Perfil detectado: {perfil} (assinaturas encontradas: {pts})")
    L.append(f"ASP.NET WebForms (__VIEWSTATE): {'sim' if eh_webforms(html) else 'não'}")
    if "<script" in html.lower() and len(soup.find_all("table")) == 0:
        L.append("⚠ Página sem tabelas e com scripts: conteúdo pode ser renderizado via JavaScript/AJAX.")
        L.append("  Dica: abra o portal no navegador, F12 > Rede (XHR/Fetch), e copie a URL da requisição JSON")
        L.append("  para 'rotas' do perfil, com \"formato\": \"json\".")

    L.append("\n=== FORMULÁRIO / CAMPOS ===")
    _, dados, _ = campos_formulario(html)
    for nome, valor in dados.items():
        if nome.startswith("__"):
            L.append(f"  {nome} = <{len(valor)} chars>")
        else:
            L.append(f"  {nome} = {valor[:60]!r}")
    for sel in soup.find_all("select"):
        ops = [texto(o) for o in sel.find_all("option")][:12]
        L.append(f"  [select] {sel.get('name')}: {ops}")
    for b in soup.find_all(["input", "button"]):
        if b.name == "input" and (b.get("type") or "").lower() not in ("submit", "button", "image"):
            continue
        L.append(f"  [botão] name={b.get('name')} id={b.get('id')} valor={(b.get('value') or texto(b))!r}")

    L.append("\n=== LINKS CANDIDATOS ===")
    termos = cfg.get("descoberta_links", {})
    for a in soup.find_all("a", href=True):
        rot = normalizar(texto(a) + " " + a["href"])
        tipos = [t for t, ts in termos.items() if any(normalizar(x) in rot for x in ts)]
        if tipos:
            L.append(f"  [{','.join(tipos)}] {texto(a)[:60]!r} -> {a['href'][:150]}")

    L.append("\n=== TABELAS ===")
    sin = cfg.get("sinonimos_colunas", {})
    tabelas = extrair_tabelas(html, url)
    if not tabelas:
        L.append("  Nenhuma tabela de dados encontrada.")
    for i, t in enumerate(tabelas, 1):
        L.append(f"\n  Tabela {i} (id={t.id or '-'}): {len(t.linhas)} linhas")
        L.append(f"    Cabeçalho: {t.cabecalho}")
        for tipo, s in sin.items():
            mapa = mapear_colunas(t.cabecalho, s)
            if mapa:
                L.append(f"    Mapeamento p/ {tipo}: " + ", ".join(f"{k}→'{t.cabecalho[v]}'" for k, v in mapa.items()))
        for vals, lks in list(zip(t.linhas, t.links))[:3]:
            L.append(f"    ex.: {vals[:8]}")
            if any(lks):
                L.append(f"         links: {[x for x in lks if x][:3]}")
        nlinks = sum(1 for lk in t.links if any(lk))
        npb = sum(1 for pb in t.postbacks if any(pb))
        L.append(f"    Linhas com link direto: {nlinks} | com __doPostBack: {npb}")

    L.append("\n=== COMO AJUSTAR ===")
    L.append("  • Colunas não reconhecidas: inclua o título exato em 'sinonimos_colunas' do tipo correspondente.")
    L.append("  • Rota diferente: inclua em perfis.<perfil>.rotas.<tipo> ou em municipios.<Nome>.rotas.<tipo>.")
    L.append("  • Campo de ano/data/botão não preenchido: ajuste perfis.<perfil>.formulario.")
    return "\n".join(L)


def _testar_rotas(url: str, cfg: dict, http: Http) -> str:
    """Executa as rotas JSON do perfil detectado e informa quantos registros/campos vieram."""
    import datetime as dt
    from urllib.parse import urljoin

    from .base import carregar_json, listas_de_dicts, raiz_portal
    L = ["\n=== TESTE DAS ROTAS DE DADOS (API) ==="]
    raiz = raiz_portal(url)
    ano = dt.date.today().year
    for nome, perfil in cfg.get("perfis", {}).items():
        for tipo, rotas in perfil.get("rotas", {}).items():
            for rota in rotas:
                if rota.get("formato") != "json":
                    continue
                consolidado = "MostraDadosConsolidado=True" in rota.get("caminho", "")
                entidades = [str(e) for e in rota.get("por_empresa", [])] or [str(perfil.get("empresa_padrao", "1"))]
                for a in (ano, ano - 1):
                    vazias = 0
                    for emp in entidades:
                        # mesmos valores-padrão do robô (ano inteiro), por entidade quando a rota pede
                        vals = {"ano": a, "empresa": emp, "mes_ini": "01", "mes_fim": "12", "dia_fim": "31",
                                "data_ini": f"01/01/{a}", "data_fim": f"31/12/{a}",
                                "data_ini_iso": f"{a}-01-01", "data_fim_iso": f"{a}-12-31"}
                        rot = f"{nome}/{tipo} {a}" + (" consolidado" if consolidado else f" ent.{emp}")
                        try:
                            if rota.get("antes"):
                                http.get(urljoin(raiz, rota["antes"].format(**vals)))
                            u = urljoin(raiz, rota["caminho"].format(**vals))
                            resp = http.get(u)
                            dados = carregar_json(resp.text)
                            listas = listas_de_dicts(dados) if dados is not None else []
                            n = max((len(x) for x in listas), default=0)
                            chaves = list(listas[0][0].keys())[:25] if listas else []
                            L.append(f"  [{rot}] HTTP {resp.status_code} — {n} registro(s)")
                            if chaves:
                                L.append(f"      campos: {chaves}")
                            vazias = 0 if n else vazias + 1
                        except Exception as e:  # noqa: BLE001
                            if e.__class__.__name__ == "Cancelado":
                                raise
                            L.append(f"  [{rot}] falhou: {e.__class__.__name__}: {str(e)[:120]}")
                            vazias += 1
                        if vazias >= 2 and len(entidades) > 1:
                            break
    return "\n".join(L)


def inspecionar_url(url: str, cfg: dict, log: LogFn, pasta_saida: str | None = None) -> str:
    http = Http(cfg.get("rede", {}), log)
    r = http.get(url)
    rel = [f"HTTP {r.status_code} — URL final: {r.url}", f"Content-Type: {r.headers.get('Content-Type', '-')}", ""]
    rel.append(inspecionar_html(r.text, r.url, cfg))
    rel.append(_testar_rotas(url, cfg, http))
    if pasta_saida:
        base = os.path.join(pasta_saida, time.strftime("inspecao_%Y%m%d_%H%M%S"))
        with open(base + ".html", "w", encoding="utf-8") as f:
            f.write(r.text)
        rel.append(f"\nHTML bruto salvo em: {base}.html")
    return "\n".join(rel)
