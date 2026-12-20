"""Link direto do contrato pelo PNCP (Portal Nacional de Contratações Públicas).

Os portais SCPI não têm página pública por contrato, mas os municípios publicam os
contratos da Lei 14.133 no PNCP, que tem uma página própria para cada um (com o
arquivo do contrato anexado). Aqui buscamos os contratos do município no PNCP e
localizamos cada contrato do portal pelo número, fornecedor e data de assinatura.
"""
from __future__ import annotations

import re
import threading
import time

import requests

from municipalities_data import normalizar
from .base import Cancelado, Documento, LogFn


def _dig(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


def _num(s) -> int | None:
    """'000145' -> 145; '0162/26' -> 162; '45/2025' -> 45."""
    m = re.match(r"\D*(\d+)", str(s or ""))
    return int(m.group(1)) if m else None


def _data_iso(s: str) -> str:
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", s or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""


class BuscaPncp:
    def __init__(self, cfg: dict, log: LogFn, cancel: threading.Event | None = None):
        self.url_busca = cfg.get("url_busca", "https://pncp.gov.br/api/search/")
        self.url_app = cfg.get("url_app", "https://pncp.gov.br/app").rstrip("/")
        self.uf = cfg.get("uf", "MS")
        self.max_paginas = int(cfg.get("max_paginas", 12))
        self.tentativas = int(cfg.get("tentativas", 5))
        self.timeout = float(cfg.get("timeout", 40))
        self.log = log
        self.cancel = cancel or threading.Event()
        self.s = requests.Session()
        self.s.headers["User-Agent"] = "Mozilla/5.0 RoboTransparencia/1.0"

    def _get(self, params: dict) -> dict | None:
        # a busca do PNCP às vezes fecha a conexão sem resposta: repete com espera crescente
        for i in range(self.tentativas):
            if self.cancel.is_set():
                raise Cancelado()
            try:
                # conexão nova a cada tentativa: a busca do PNCP às vezes derruba conexões reaproveitadas
                r = self.s.get(self.url_busca, params=params, timeout=self.timeout, headers={"Connection": "close"})
                if r.status_code == 200 and r.text.strip():
                    return r.json()
            except (requests.RequestException, ValueError):
                pass
            time.sleep(min(1.5 * (i + 1), 6))
        return None

    def contratos(self, municipio: str, anos: list[int]) -> list[dict]:
        """Contratos do município publicados no PNCP (do mais novo para o mais antigo)."""
        alvo = normalizar(municipio)
        ano_min = min(anos) - 1   # inclui o ano anterior: contratos ainda vigentes
        achados: list[dict] = []
        falhas = 0
        for pag in range(1, self.max_paginas + 1):
            d = self._get({"q": municipio, "tipos_documento": "contrato", "ordenacao": "-data",
                           "pagina": pag, "tam_pagina": 100, "ufs": self.uf})
            if d is None:
                falhas += 1          # pula a página e segue: as próximas costumam responder
                if falhas >= 3:
                    break
                continue
            itens = d.get("items") or []
            if not itens:
                break
            achados.extend(x for x in itens if normalizar(x.get("municipio_nome", "")) == alvo)
            anos_pag = [int(x["ano"]) for x in itens if str(x.get("ano", "")).isdigit()]
            if anos_pag and max(anos_pag) < ano_min:
                break
        self.log(f"  PNCP: {len(achados)} contrato(s) de {municipio} publicados"
                 + (f" (busca incompleta: {falhas} página(s) sem resposta do PNCP)" if falhas else "") + ".")
        return achados

    def localizar(self, c: Documento, itens: list[dict]) -> str:
        """URL da página do contrato no PNCP, ou '' se não houver correspondência segura."""
        cnpj = _dig(c.cnpj)
        nums = {n for n in (_num(c.extras.get("numero_alt")), _num(c.numero)) if n}
        data = _data_iso(c.data)
        melhor, pontos_max = None, 0
        for x in itens:
            if c.ano and str(x.get("ano", "")) != str(c.ano):
                continue
            mesmo_num = _num(x.get("numero_contrato_empenho")) in nums
            mesmo_forn = bool(cnpj) and _dig(x.get("fornecedor_ni")) == cnpj
            mesma_data = bool(data) and x.get("data_assinatura") == data
            if not (mesmo_num or mesmo_forn):
                continue
            pontos = 2 * mesmo_num + 2 * mesmo_forn + mesma_data
            # exige dois indícios (nº + fornecedor, ou um deles + data de assinatura)
            if pontos >= 3 and pontos > pontos_max:
                melhor, pontos_max = x, pontos
        return f"{self.url_app}{melhor['item_url']}" if melhor and melhor.get("item_url") else ""


def _br(iso: str) -> str:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", iso or "")
    return f"{m.group(3)}/{m.group(2)}/{m.group(1)}" if m else ""


def _cnpj_fmt(ni: str) -> str:
    d = _dig(ni)
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}" if len(d) == 14 else (ni or "")


def documentos_pncp(itens: list[dict], anos: list[int], url_app: str = "https://pncp.gov.br/app") -> list[Documento]:
    """Converte contratos do PNCP em Documentos (para municípios sem portal municipal)."""
    docs = []
    for x in itens:
        if str(x.get("ano", "")) not in {str(a) for a in anos} or x.get("cancelado"):
            continue
        num = (x.get("numero_contrato_empenho") or "").strip()
        valor = x.get("valor_global")
        docs.append(Documento(
            tipo="contrato", numero=f"{num}/{x.get('ano')}" if num and "/" not in num else num, ano=str(x.get("ano", "")),
            data=_br(x.get("data_assinatura", "")), fornecedor=x.get("fornecedor_nome") or "",
            cnpj=_cnpj_fmt(x.get("fornecedor_ni", "")), objeto=(x.get("description") or "").strip(),
            valor=(f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") if isinstance(valor, (int, float)) else str(valor or "")),
            vigencia=_br(x.get("data_fim_vigencia", "")),
            link=f"{url_app.rstrip('/')}{x['item_url']}" if x.get("item_url") else "", origem="PNCP",
            extras={"entidade": x.get("unidade_nome") or x.get("orgao_nome") or ""}))
    return docs
