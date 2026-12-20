"""Scraper configurável por perfil de portal.

Cada perfil (em config_portais.json -> "perfis") define:
  - rotas candidatas por tipo de documento (JSON/AJAX ou páginas HTML/ASP.NET);
  - dicas de preenchimento de formulário WebForms (ano, datas, botão Consultar);
  - sinônimos de colunas para mapear tabelas/JSON em campos padronizados;
  - termos para descoberta automática de links a partir da página inicial.

As subclasses (FiorilliScpiScraper, GenericScraper) só ajustam detalhes; a
lógica de coleta fica aqui para que um portal novo possa ser atendido apenas
editando o JSON, sem recompilar o .exe.
"""
from __future__ import annotations

import re
import time
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from municipalities_data import normalizar
from .base import (
    PARSER, RE_CNPJ, RE_POSTBACK, Documento, Http, LogFn, Tabela,
    campos_formulario, carregar_json, eh_webforms, extrair_tabelas,
    limpar_url, listas_de_dicts, mapear_colunas, melhor_tabela, raiz_portal, texto,
)

TIPOS = ("contratos", "ordens_servico", "empenhos")
TIPO_DOC = {"contratos": "contrato", "ordens_servico": "ordem_servico", "empenhos": "empenho"}
ROTULO = {"contratos": "Contratos", "ordens_servico": "Ordens de Serviço", "empenhos": "Empenhos"}


class PortalScraper:
    nome_perfil = "generico"

    def __init__(self, url_base: str, perfil: dict, cfg: dict, http: Http, log: LogFn, opcoes_municipio: dict | None = None):
        self.url_base = limpar_url(url_base)
        self.raiz = raiz_portal(url_base)
        self.perfil = perfil
        self.cfg = cfg
        self.http = http
        self.log = log
        self.op = opcoes_municipio or {}
        self.sinonimos = cfg.get("sinonimos_colunas", {})
        self.max_paginas = int(cfg.get("coleta", {}).get("max_paginas_por_listagem", 30))
        self._home_html: str | None = None
        self._ultimo_diag = ""

    # ------------------------------------------------------------------ API
    def coletar(self, tipo: str, ano: int) -> tuple[list[Documento], str]:
        """Retorna (documentos, url_da_listagem_utilizada)."""
        rotas = list(self.op.get("rotas", {}).get(tipo, [])) + list(self.perfil.get("rotas", {}).get(tipo, []))
        for rota in rotas:
            try:
                docs, url = self._executar_rota(rota, tipo, ano)
            except Exception as e:  # noqa: BLE001 - rota candidata pode simplesmente não existir
                if e.__class__.__name__ == "Cancelado":
                    raise
                self.log(f"    · rota {rota.get('caminho', '')[:60]} falhou: {e.__class__.__name__}")
                continue
            if docs:
                return docs, url
        if self.perfil.get("descoberta_automatica", True):
            return self._descobrir_e_coletar(tipo, ano)
        return [], ""

    # --------------------------------------------------------------- rotas
    def _formatar(self, s: str, ano: int, extra: dict | None = None) -> str:
        valores = {
            "ano": ano, "empresa": self.op.get("empresa", self.perfil.get("empresa_padrao", "1")),
            "data_ini": f"01/01/{ano}", "data_fim": f"31/12/{ano}",
            "data_ini_iso": f"{ano}-01-01", "data_fim_iso": f"{ano}-12-31",
            "mes_ini": "01", "mes_fim": "12", "dia_fim": "31",
        }
        valores.update(extra or {})
        try:
            return s.format(**valores)
        except (KeyError, IndexError, ValueError):
            return s

    def _url_rota(self, rota: dict, ano: int, extra: dict | None = None) -> str:
        cam = self._formatar(rota.get("caminho", ""), ano, extra)
        return cam if cam.startswith("http") else urljoin(self.raiz, cam)

    def _executar_rota(self, rota: dict, tipo: str, ano: int) -> tuple[list[Documento], str]:
        if rota.get("formato", "html") != "json":
            url = self._url_rota(rota, ano)
            docs = self._coletar_html(url, tipo, ano)
            self.log(f"    · [{ROTULO[tipo]} {ano}] {self._curto(url)} (HTML) → {len(docs)} registro(s)")
            return docs, url
        # Rotas JSON podem ser repetidas para cada entidade (Prefeitura, Câmara, Fundos...):
        # "por_empresa": [1, 2, ...]. O código de cada uma vem da opção do município ou da lista.
        empresas = [self.op["empresa"]] if self.op.get("empresa") else [str(e) for e in rota.get("por_empresa", [])]
        if not empresas:
            docs, url, _ = self._json_rota(rota, tipo, ano, {})
            return docs, url
        todos: list[Documento] = []
        url_ok = ""
        vazias = 0
        vistos: set = set()
        for emp in empresas:
            docs, url, status = self._json_rota(rota, tipo, ano, {"empresa": emp})
            if status >= 500 and rota.get("dividir_por_mes"):
                docs = self._json_por_mes(rota, tipo, ano, emp)
            novos = []
            for d in docs:
                k = (d.numero, d.extras.get("tipo_empenho", ""), d.data, d.fornecedor, d.valor, d.objeto[:60])
                if k not in vistos:
                    vistos.add(k)
                    novos.append(d)
            docs = novos
            if docs:
                vazias = 0
                todos.extend(docs)
                url_ok = url_ok or url
            elif status < 400:
                vazias += 1   # resposta válida porém vazia: provavelmente não há mais entidades
                if vazias >= int(rota.get("parar_apos_vazias", 2)) and todos:
                    break
        return todos, url_ok

    def _json_por_mes(self, rota: dict, tipo: str, ano: int, emp: str) -> list[Documento]:
        """Fallback para portais que dão erro 500 ao listar o ano inteiro de uma vez."""
        hoje = time.localtime()
        ultimo = hoje.tm_mon if ano == hoje.tm_year else 12
        self.log(f"    · [{ROTULO[tipo]} {ano}] entidade {emp}: ano inteiro falhou; tentando mês a mês (1–{ultimo})")
        docs: list[Documento] = []
        falhas = 0
        for mes in range(1, ultimo + 1):
            dia_fim = (31, 29 if ano % 4 == 0 else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)[mes - 1]
            extra = {"empresa": emp, "mes_ini": f"{mes:02d}", "mes_fim": f"{mes:02d}", "dia_fim": f"{dia_fim:02d}"}
            d, _, status = self._json_rota(rota, tipo, ano, extra, antes=(mes == 1))
            docs.extend(d)
            falhas = falhas + 1 if status >= 400 else 0
            if falhas >= 2 and not docs:
                break
        return docs

    @staticmethod
    def _curto(url: str) -> str:
        u = urlsplit(url)
        return u.path.rstrip("/").rsplit("/", 1)[-1] + "?" + u.query[:70]

    def _json_rota(self, rota: dict, tipo: str, ano: int, extra: dict, antes: bool = True) -> tuple[list[Documento], str, int]:
        url = self._url_rota(rota, ano, extra)
        if rota.get("antes") and antes:
            # ex.: SCPI "DefineExercicio" — fixa o exercício na sessão antes da listagem
            try:
                self.http.get(self._url_rota({"caminho": rota["antes"]}, ano, extra))
            except Exception as e:  # noqa: BLE001
                if e.__class__.__name__ == "Cancelado":
                    raise
        kw = {"timeout": (self.http.timeout[0], float(rota["timeout"]))} if rota.get("timeout") else {}
        inicio = time.time()
        try:
            r = self.http.get(url, **kw)
        except Exception as e:  # noqa: BLE001
            if e.__class__.__name__ == "Cancelado":
                raise
            self.log(f"    · [{ROTULO[tipo]} {ano}] {self._curto(url)} → falhou ({e.__class__.__name__}, {time.time() - inicio:.0f}s)")
            return [], url, 599
        self._ultimo_diag = ""
        if r.status_code < 400:
            docs = self._docs_de_json(r.text, tipo, url, ano)
            for d in docs:   # o detalhe do empenho precisa do código da entidade consultada
                if extra.get("empresa") and not d.extras.get("empresa"):
                    d.extras["empresa"] = str(extra["empresa"])
        else:
            docs = []
            m = re.search(r"<title>(.*?)</title>", r.text or "", re.S | re.I)
            if m:
                self._ultimo_diag = f" ({' '.join(m.group(1).split())[:90]})"
        ent = f" ent.{extra['empresa']}" if extra.get("empresa") else ""
        ent += f" mês {extra['mes_ini']}" if extra.get("mes_ini") else ""
        self.log(f"    · [{ROTULO[tipo]} {ano}{ent}] {self._curto(url)} → HTTP {r.status_code}, {len(r.content) / 1024:.0f} KB, "
                 f"{time.time() - inicio:.0f}s, {len(docs)} registro(s){self._ultimo_diag}")
        return docs, url, r.status_code

    # ------------------------------------------------------------- JSON
    def _docs_de_json(self, conteudo: str, tipo: str, url: str, ano: int) -> list[Documento]:
        self._ultimo_diag = ""
        dados = carregar_json(conteudo)
        if dados is None:
            self._ultimo_diag = f" (resposta não é JSON: {conteudo[:80]!r})"
            return []
        listas = listas_de_dicts(dados)
        if not listas:
            self._ultimo_diag = " (JSON sem registros — exercício não definido na sessão?)"
        else:
            self._ultimo_diag = f" | campos: {list(listas[0][0].keys())[:14]}"
        sin = self.sinonimos.get(tipo, {})
        melhor, melhor_mapa = None, {}
        for lista in listas_de_dicts(dados):
            chaves = list(lista[0].keys())
            mapa = mapear_colunas(chaves, sin)
            if len(mapa) > len(melhor_mapa):
                melhor, melhor_mapa = lista, mapa
        if not melhor or len(melhor_mapa) < 2:
            return []
        chaves = list(melhor[0].keys())
        docs = []
        for item in melhor:
            vals = ["" if item.get(k) is None else str(item.get(k)) for k in chaves]
            link = ""
            for k, v in item.items():
                if isinstance(v, str) and v.startswith(("http://", "https://", "/")) and re.search(r"link|url|arquivo|documento|pdf", k, re.I):
                    link = urljoin(self.raiz, v)
                    break
            docs.append(self._doc_de_linha(tipo, chaves, vals, [link] * len(vals), url, ano))
        return docs

    # ------------------------------------------------------------- HTML
    def _coletar_html(self, url: str, tipo: str, ano: int) -> list[Documento]:
        r = self.http.get(url)
        if r.status_code >= 400:
            return []
        html, url_atual = r.text, r.url
        sin = self.sinonimos.get(tipo, {})
        tab = melhor_tabela(extrair_tabelas(html, url_atual), sin)

        if eh_webforms(html):
            html2, url2 = self._submeter_filtro(html, url_atual, ano)
            if html2:
                tab2 = melhor_tabela(extrair_tabelas(html2, url2), sin)
                if tab2 is not None:
                    html, url_atual, tab = html2, url2, tab2
        if tab is None:
            return []

        docs = self._docs_de_tabela(tab, tipo, url_atual, ano)
        # paginação GridView (__doPostBack(..., 'Page$N'))
        paginas_vistas = {1}
        while eh_webforms(html) and len(paginas_vistas) < self.max_paginas:
            prox = self._proxima_pagina(html, paginas_vistas)
            if not prox:
                break
            alvo, arg, n = prox
            paginas_vistas.add(n)
            html_p = self._postback(html, url_atual, alvo, arg)
            if not html_p:
                break
            tab_p = melhor_tabela(extrair_tabelas(html_p, url_atual), sin)
            if tab_p is None:
                break
            html = html_p
            docs.extend(self._docs_de_tabela(tab_p, tipo, url_atual, ano))
        if len(paginas_vistas) > 1:
            self.log(f"    · {len(paginas_vistas)} páginas lidas em {ROTULO[tipo]}")
        return docs

    def _submeter_filtro(self, html: str, url: str, ano: int) -> tuple[str, str]:
        dicas = self.perfil.get("formulario", {})
        action, dados, soup = campos_formulario(html)
        if not soup.find("form"):
            return "", url

        def casa(nome: str, padroes: list[str]) -> bool:
            n = normalizar(nome)
            return any(normalizar(p) in n for p in padroes)

        alterou = False
        for nome in list(dados):
            if casa(nome, dicas.get("campos_ano", [])):
                sel = soup.find("select", attrs={"name": nome})
                if sel is None or sel.find("option", attrs={"value": str(ano)}) or sel.find("option", string=str(ano)):
                    dados[nome] = str(ano)
                    alterou = True
            elif casa(nome, dicas.get("campos_data_inicial", [])):
                dados[nome] = f"01/01/{ano}"
                alterou = True
            elif casa(nome, dicas.get("campos_data_final", [])):
                dados[nome] = f"31/12/{ano}"
                alterou = True

        botao = None
        for b in soup.find_all(["input", "button"]):
            tipo_b = (b.get("type") or "").lower()
            if b.name == "input" and tipo_b not in ("submit", "button", "image"):
                continue
            rot = b.get("value") or texto(b) or b.get("id", "")
            if any(normalizar(p) in normalizar(rot) for p in dicas.get("botoes_consulta", [])):
                botao = b
                break
        if botao is None and not alterou:
            return "", url
        if botao is not None and botao.get("name"):
            if (botao.get("type") or "").lower() == "image":
                dados[botao["name"] + ".x"] = "10"
                dados[botao["name"] + ".y"] = "10"
            else:
                dados[botao["name"]] = botao.get("value", "")
        elif botao is not None:
            m = RE_POSTBACK.search(botao.get("onclick", "") or botao.get("href", ""))
            if m:
                dados["__EVENTTARGET"], dados["__EVENTARGUMENT"] = m.group(1), m.group(2)
        destino = urljoin(url, action) if action else url
        r = self.http.post(destino, data=dados, headers={"Referer": url})
        return (r.text, r.url) if r.status_code < 400 else ("", url)

    def _proxima_pagina(self, html: str, vistas: set[int]):
        cands = []
        for m in RE_POSTBACK.finditer(html):
            alvo, arg = m.group(1), m.group(2)
            mp = re.fullmatch(r"Page\$(\d+)", arg)
            if mp and int(mp.group(1)) not in vistas:
                cands.append((int(mp.group(1)), alvo, arg))
            elif arg == "Page$Next":
                cands.append((max(vistas) + 1, alvo, arg))
        if not cands:
            return None
        n, alvo, arg = min(cands)
        return alvo, arg, n

    def _postback(self, html: str, url: str, alvo: str, arg: str) -> str:
        action, dados, _ = campos_formulario(html)
        dados["__EVENTTARGET"] = alvo
        dados["__EVENTARGUMENT"] = arg
        r = self.http.post(urljoin(url, action) if action else url, data=dados, headers={"Referer": url})
        return r.text if r.status_code < 400 else ""

    # ----------------------------------------------------- tabela -> docs
    def _docs_de_tabela(self, tab: Tabela, tipo: str, url: str, ano: int) -> list[Documento]:
        docs = []
        for vals, links in zip(tab.linhas, tab.links):
            docs.append(self._doc_de_linha(tipo, tab.cabecalho, vals, links, url, ano))
        return docs

    def _doc_de_linha(self, tipo: str, cab: list[str], vals: list[str], links: list[str], url: str, ano: int) -> Documento:
        mapa = mapear_colunas(cab, self.sinonimos.get(tipo, {}))

        def v(campo):
            i = mapa.get(campo)
            return vals[i].strip() if i is not None and i < len(vals) else ""

        doc = Documento(tipo=TIPO_DOC[tipo], origem=url)
        doc.numero = v("numero")
        doc.ano = v("ano") or str(ano)
        doc.data = v("data")
        doc.fornecedor = v("fornecedor")
        doc.cnpj = v("cnpj")
        doc.objeto = v("objeto")
        doc.valor = v("valor")
        doc.vigencia = v("vigencia")
        doc.contrato_ref = v("contrato_ref")
        doc.data = re.sub(r"\s+00:00(:00)?$", "", doc.data)
        doc.vigencia = re.sub(r"\s+00:00(:00)?$", "", doc.vigencia)
        doc.extras["historico"] = v("historico")
        doc.extras["tipo_obra"] = v("tipo_obra")
        doc.extras["tipo_empenho"] = v("tipo_empenho")
        doc.extras["numero_alt"] = v("numero_alt")
        doc.extras["entidade"] = v("entidade")
        doc.extras["empresa"] = v("empresa")
        doc.extras["linha"] = " | ".join(f"{c}: {x}" for c, x in zip(cab, vals) if x)
        if not doc.cnpj:
            m = RE_CNPJ.search(doc.fornecedor) or RE_CNPJ.search(" ".join(vals))
            doc.cnpj = m.group(0) if m else ""
        if not doc.objeto and doc.extras["historico"]:
            doc.objeto = doc.extras["historico"]
        # link: prioriza o da coluna "número", depois qualquer link da linha
        i_num = mapa.get("numero")
        if i_num is not None and i_num < len(links) and links[i_num]:
            doc.link = links[i_num]
        else:
            doc.link = next((lk for lk in links if lk), "")
        if not doc.link:
            doc.link = self.link_por_modelo(doc)
        return doc

    # ---------------------------------------------- links/detalhes por modelo
    def link_por_modelo(self, doc: Documento) -> str:
        """Link direto montado pelo modelo do perfil (perfis.<p>.links.<tipo>), se houver."""
        modelo = self.perfil.get("links", {}).get(doc.tipo, "")
        if not modelo or not doc.numero:
            return ""
        num = re.sub(r"\D", "", doc.numero.split("/")[0]) or doc.numero
        valores = {
            "ano": doc.ano, "numero": num, "tipo_empenho": doc.extras.get("tipo_empenho") or "OR",
            "empresa": re.sub(r"\D", "", doc.extras.get("empresa", "")) or
                       self.op.get("empresa", self.perfil.get("empresa_padrao", "1")),
        }
        try:
            cam = modelo.format(**valores)
        except (KeyError, IndexError, ValueError):
            return ""
        return cam if cam.startswith("http") else urljoin(self.raiz, cam)

    def detalhar(self, doc: Documento) -> bool:
        """Consulta o detalhe JSON do documento (ex.: empenho SCPI) para obter o nº do
        contrato vinculado e o histórico. Retorna True se obteve dados."""
        cfg_det = self.perfil.get("detalhe", {}).get(doc.tipo)
        url = self.link_por_modelo(doc)
        if not cfg_det or not url:
            return False
        r = self.http.get(url)
        dados = carregar_json(r.text) if r.status_code < 400 else None
        listas = listas_de_dicts(dados) if dados is not None else []
        if not listas:
            return False
        doc.extras["detalhe"] = {k: ("" if v is None else str(v).strip()) for k, v in listas[0][0].items()}
        item = {normalizar(k): v for k, v in doc.extras["detalhe"].items()}

        def campo(nome):
            for k in cfg_det.get(nome, []):
                val = item.get(normalizar(k), "")
                if val and normalizar(val) not in ("0", "NAO SE APLICA", "OUTRO NAO APLICAVEL"):
                    return val
            return ""

        doc.contrato_ref = doc.contrato_ref or campo("contrato_ref")
        # SCPI: CONTRATONUMDETALHADO "004525" = contrato nº 45 de 2025 (o nº que aparece no histórico)
        det = re.sub(r"\D", "", campo("contrato_ref_detalhado"))
        if len(det) >= 3 and int(det[:-2] or 0) > 0:
            doc.extras["contrato_ref_alt"] = f"{int(det[:-2])}/{det[-2:]}"
        hist = campo("historico")
        if hist:
            doc.extras["historico"] = hist
            doc.objeto = doc.objeto or hist
        ent = campo("entidade")
        if ent and not doc.extras.get("entidade"):
            doc.extras["entidade"] = ent
        doc.link = url
        doc.extras["detalhado"] = True
        return True

    # -------------------------------------------------- descoberta
    def pagina_inicial(self) -> str:
        if self._home_html is None:
            try:
                r = self.http.get(self.url_base)
                self._home_html = r.text if r.status_code < 400 else ""
            except Exception as e:  # noqa: BLE001
                if e.__class__.__name__ == "Cancelado":
                    raise
                self._home_html = ""
        return self._home_html

    def links_candidatos(self, tipo: str) -> list[str]:
        termos = [normalizar(t) for t in self.cfg.get("descoberta_links", {}).get(tipo, [])]
        html = self.pagina_inicial()
        if not html:
            return []
        soup = BeautifulSoup(html, PARSER)
        achados: list[tuple[int, str]] = []
        host = urlsplit(self.url_base).netloc
        for a in soup.find_all("a", href=True):
            h = a["href"].strip()
            if h.lower().startswith(("javascript:", "mailto:", "#")):
                continue
            alvo = urljoin(self.url_base, h)
            if urlsplit(alvo).netloc != host:
                continue
            rotulo = normalizar(texto(a) + " " + (a.get("title") or "") + " " + h)
            pts = sum(1 for t in termos if t in rotulo)
            if pts:
                achados.append((pts, limpar_url(alvo)))
        vistos, saida = set(), []
        for _, u in sorted(achados, key=lambda x: -x[0]):
            if u not in vistos:
                vistos.add(u)
                saida.append(u)
        return saida[: int(self.cfg.get("coleta", {}).get("max_links_descoberta", 4))]

    def _descobrir_e_coletar(self, tipo: str, ano: int) -> tuple[list[Documento], str]:
        for url in self.links_candidatos(tipo):
            try:
                docs = self._coletar_html(url, tipo, ano)
            except Exception as e:  # noqa: BLE001
                if e.__class__.__name__ == "Cancelado":
                    raise
                continue
            if docs:
                self.log(f"    · {ROTULO[tipo]} localizados por descoberta automática: {url}")
                return docs, url
        return [], ""


class FiorilliScpiScraper(PortalScraper):
    """Portais 'SCPI Transparência' (Fiorilli) — padrão da maioria dos municípios da lista."""
    nome_perfil = "fiorilli_scpi"


class GenericScraper(PortalScraper):
    """Qualquer portal: usa rotas do perfil 'generico' + descoberta de links."""
    nome_perfil = "generico"


REGISTRO: dict[str, type[PortalScraper]] = {
    "fiorilli_scpi": FiorilliScpiScraper,
    "generico": GenericScraper,
}
