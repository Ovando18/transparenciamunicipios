"""Infraestrutura comum dos scrapers: sessão HTTP resiliente, parsing de tabelas
HTML (inclui GridView ASP.NET), formulários WebForms (__VIEWSTATE/__doPostBack),
extração de JSON e mapeamento de colunas por sinônimos.
"""
from __future__ import annotations

import json
import re
import threading
import time
import warnings
from dataclasses import dataclass, field
from typing import Callable, Iterable
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.exceptions import InsecureRequestWarning
from urllib3.util.retry import Retry

from municipalities_data import normalizar

try:  # lxml é mais rápido; html.parser é o fallback sem dependências
    import lxml  # noqa: F401
    PARSER = "lxml"
except ImportError:  # pragma: no cover
    PARSER = "html.parser"

warnings.simplefilter("ignore", InsecureRequestWarning)

LogFn = Callable[[str], None]


class Cancelado(Exception):
    """Busca interrompida pelo usuário."""


# ---------------------------------------------------------------------------
# Registros
# ---------------------------------------------------------------------------
@dataclass
class Documento:
    """Linha genérica coletada (contrato, empenho ou ordem de serviço)."""
    tipo: str                         # contrato | empenho | ordem_servico
    numero: str = ""
    ano: str = ""
    data: str = ""
    fornecedor: str = ""
    cnpj: str = ""
    objeto: str = ""
    valor: str = ""
    vigencia: str = ""
    contrato_ref: str = ""            # nº de contrato citado pelo empenho/OS
    link: str = ""
    origem: str = ""                  # URL da listagem de onde veio
    extras: dict = field(default_factory=dict)

    def texto_busca(self) -> str:
        return " ".join([self.objeto, self.extras.get("historico", ""), self.fornecedor])


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
class Http:
    """Sessão com retry/backoff, timeouts, fallback de SSL e cancelamento."""

    def __init__(self, cfg_rede: dict, log: LogFn, cancel: threading.Event | None = None):
        self.cfg = cfg_rede
        self.log = log
        self.cancel = cancel or threading.Event()
        self.timeout = (float(cfg_rede.get("timeout_conexao", 15)), float(cfg_rede.get("timeout_leitura", 45)))
        self.permitir_inseguro = bool(cfg_rede.get("permitir_ssl_inseguro", True))
        self.verify = True
        self.s = requests.Session()
        retry = Retry(
            total=int(cfg_rede.get("tentativas", 3)),
            connect=int(cfg_rede.get("tentativas", 3)),
            read=int(cfg_rede.get("tentativas", 3)),
            backoff_factor=float(cfg_rede.get("backoff", 1.5)),
            # 500 é erro da aplicação (ex.: ASP.NET "Erro de Servidor"): repetir só desperdiça tempo
            status_forcelist=tuple(cfg_rede.get("repetir_em_status", (429, 502, 503, 504))),
            allowed_methods=frozenset(["GET", "POST", "HEAD"]),
            raise_on_status=False,
        )
        ad = HTTPAdapter(max_retries=retry, pool_connections=4, pool_maxsize=4)
        self.s.mount("http://", ad)
        self.s.mount("https://", ad)
        self.s.headers.update({
            "User-Agent": cfg_rede.get("user_agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) RoboTransparencia/1.0"),
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
            "Accept-Language": "pt-BR,pt;q=0.9",
        })
        self.pausa = float(cfg_rede.get("pausa_entre_requisicoes", 0.3))

    def _checar(self):
        if self.cancel.is_set():
            raise Cancelado()

    def request(self, metodo: str, url: str, **kw) -> requests.Response:
        self._checar()
        kw.setdefault("timeout", self.timeout)
        kw.setdefault("verify", self.verify)
        try:
            r = self.s.request(metodo, url, **kw)
        except requests.exceptions.SSLError:
            if not self.permitir_inseguro or not self.verify:
                raise
            self.log(f"  ⚠ Certificado SSL inválido em {urlsplit(url).netloc}; repetindo sem verificação.")
            self.verify = False
            kw["verify"] = False
            r = self.s.request(metodo, url, **kw)
        if self.pausa:
            time.sleep(self.pausa)
        self._checar()
        if not r.encoding or r.encoding.lower() == "iso-8859-1":
            r.encoding = r.apparent_encoding or "utf-8"
        return r

    def get(self, url, **kw):
        return self.request("GET", url, **kw)

    def post(self, url, **kw):
        return self.request("POST", url, **kw)


# ---------------------------------------------------------------------------
# Utilidades de URL / texto
# ---------------------------------------------------------------------------
def limpar_url(url: str) -> str:
    p = urlsplit(url.strip())
    return urlunsplit((p.scheme, p.netloc, p.path, p.query, ""))


def raiz_portal(url: str) -> str:
    """URL base terminando em '/' (remove Default.aspx etc.)."""
    url = limpar_url(url)
    p = urlsplit(url)
    caminho = p.path
    if not caminho.endswith("/"):
        caminho = caminho.rsplit("/", 1)[0] + "/"
    return urlunsplit((p.scheme, p.netloc, caminho, "", ""))


def texto(el) -> str:
    if el is None:
        return ""
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()


RE_CNPJ = re.compile(r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b|\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")
RE_NUM_ANO = re.compile(r"(\d{1,6})\s*/\s*(\d{4}|\d{2})\b")


def so_digitos(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def chave_numero(numero: str, ano: str = "") -> str:
    """'012/2024' -> '12/2024'; '12' + ano '2024' -> '12/2024'."""
    numero = (numero or "").strip()
    m = RE_NUM_ANO.search(numero)
    if m:
        n, a = m.group(1), m.group(2)
    else:
        n, a = so_digitos(numero), so_digitos(ano)
    if not n:
        return ""
    if len(a) == 2:
        a = "20" + a
    n = n.lstrip("0") or "0"
    return f"{n}/{a}" if a else n


# ---------------------------------------------------------------------------
# Tabelas HTML
# ---------------------------------------------------------------------------
@dataclass
class Tabela:
    cabecalho: list[str]
    linhas: list[list[str]]
    links: list[list[str]]       # link (href absoluto) por célula, "" se não houver
    postbacks: list[list[str]]   # argumento __doPostBack por célula
    id: str = ""


RE_POSTBACK = re.compile(r"__doPostBack\(\s*['\"]([^'\"]*)['\"]\s*,\s*['\"]([^'\"]*)['\"]\s*\)")


def extrair_tabelas(html: str, url_base: str, min_linhas: int = 1) -> list[Tabela]:
    soup = BeautifulSoup(html, PARSER)
    tabelas: list[Tabela] = []
    for tb in soup.find_all("table"):
        # ignora tabelas que apenas contêm outras tabelas (layout)
        if tb.find("table"):
            continue
        trs = tb.find_all("tr")
        if len(trs) < 2:
            continue
        cab_cells = trs[0].find_all(["th", "td"])
        cab = [texto(c) for c in cab_cells]
        if not any(cab):
            continue
        linhas, links, pbs = [], [], []
        for tr in trs[1:]:
            tds = tr.find_all(["td", "th"])
            if not tds:
                continue
            # linha de paginação do GridView
            if len(tds) == 1 and RE_POSTBACK.search(str(tds[0])) and "Page$" in str(tds[0]):
                continue
            vals, lk, pb = [], [], []
            for td in tds:
                vals.append(texto(td))
                href, arg = "", ""
                for a in td.find_all("a", href=True):
                    h = a["href"].strip()
                    m = RE_POSTBACK.search(h) or RE_POSTBACK.search(a.get("onclick", "") or "")
                    if m:
                        arg = arg or f"{m.group(1)}|{m.group(2)}"
                    elif not h.lower().startswith(("javascript:", "#", "mailto:")):
                        href = href or urljoin(url_base, h)
                for el in td.find_all(attrs={"onclick": True}):
                    oc = el.get("onclick", "")
                    m = re.search(r"(?:window\.open|location(?:\.href)?\s*=)\s*\(?\s*['\"]([^'\"]+)['\"]", oc)
                    if m and not href:
                        href = urljoin(url_base, m.group(1))
                lk.append(href)
                pb.append(arg)
            if any(vals):
                linhas.append(vals)
                links.append(lk)
                pbs.append(pb)
        if len(linhas) >= min_linhas:
            tabelas.append(Tabela(cab, linhas, links, pbs, tb.get("id", "")))
    return tabelas


def mapear_colunas(cabecalho: Iterable[str], sinonimos: dict[str, list[str]]) -> dict[str, int]:
    """Associa cada campo lógico ao índice da coluna cujo título casa com um sinônimo."""
    cab_n = [normalizar(c) for c in cabecalho]
    mapa: dict[str, int] = {}
    usados: set[int] = set()
    for campo, termos in sinonimos.items():
        termos_n = [normalizar(t) for t in termos]
        # 1º igualdade exata, 2º "contém"
        # a ordem dos sinônimos define a prioridade (ex.: NUMERO antes de CODIGO)
        for modo in ("igual", "contem"):
            for t in termos_n:
                for i, c in enumerate(cab_n):
                    if i not in usados and ((c == t) if modo == "igual" else (len(t) > 3 and t in c)):
                        mapa[campo] = i
                        usados.add(i)
                        break
                if campo in mapa:
                    break
            if campo in mapa:
                break
    return mapa


def pontuar_tabela(tab: Tabela, sinonimos: dict[str, list[str]]) -> int:
    m = mapear_colunas(tab.cabecalho, sinonimos)
    return len(m) * 10 + min(len(tab.linhas), 9)


def melhor_tabela(tabelas: list[Tabela], sinonimos: dict[str, list[str]], minimo_campos: int = 2) -> Tabela | None:
    melhores = sorted(tabelas, key=lambda t: pontuar_tabela(t, sinonimos), reverse=True)
    for t in melhores:
        if len(mapear_colunas(t.cabecalho, sinonimos)) >= minimo_campos:
            return t
    return None


# ---------------------------------------------------------------------------
# ASP.NET WebForms
# ---------------------------------------------------------------------------
def campos_formulario(html: str) -> tuple[str, dict[str, str], BeautifulSoup]:
    """Retorna (action, campos ocultos/inputs com valor, soup)."""
    soup = BeautifulSoup(html, PARSER)
    form = soup.find("form")
    dados: dict[str, str] = {}
    action = form.get("action", "") if form else ""
    raiz = form or soup
    for inp in raiz.find_all("input"):
        nome = inp.get("name")
        if not nome:
            continue
        tipo = (inp.get("type") or "text").lower()
        if tipo in ("submit", "button", "image", "reset", "file"):
            continue
        if tipo in ("checkbox", "radio") and not inp.has_attr("checked"):
            continue
        dados[nome] = inp.get("value", "")
    for sel in raiz.find_all("select"):
        nome = sel.get("name")
        if not nome:
            continue
        op = sel.find("option", selected=True) or sel.find("option")
        dados[nome] = op.get("value", texto(op)) if op else ""
    return action, dados, soup


def eh_webforms(html: str) -> bool:
    return "__VIEWSTATE" in html


# ---------------------------------------------------------------------------
# JSON
# ---------------------------------------------------------------------------
def carregar_json(texto_resp: str):
    t = texto_resp.strip()
    if not t or t[0] not in "[{":
        # algumas rotas devolvem JSON dentro de <pre> ou callback(...)
        m = re.search(r"(\[\s*\{.*\}\s*\]|\{.*\})", t, re.S)
        if not m:
            return None
        t = m.group(1)
    try:
        return json.loads(t)
    except ValueError:
        return None


def listas_de_dicts(obj) -> list[list[dict]]:
    """Encontra todas as listas de objetos dentro de uma estrutura JSON."""
    achadas = []

    def rec(o):
        if isinstance(o, list):
            if o and all(isinstance(x, dict) for x in o):
                achadas.append(o)
            for x in o:
                rec(x)
        elif isinstance(o, dict):
            for v in o.values():
                rec(v)

    rec(obj)
    return achadas
