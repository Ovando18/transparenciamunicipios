"""Verificação de links "navegáveis".

Muitos portais ASP.NET (ex.: SCPI) geram links de detalhe que só funcionam
dentro da navegação do portal: a página depende de dados guardados na sessão de
quem veio pela listagem. Aberto direto no navegador do fiscal (sem essa sessão),
o servidor responde "Erro de Servidor no Aplicativo '/Transparencia'".

O verificador abre cada link com uma sessão NOVA (sem cookies), como um
navegador recém-aberto, e escolhe o primeiro candidato que realmente abre:
link direto → página da listagem → página inicial do portal.
"""
from __future__ import annotations

import threading
from urllib.parse import urlsplit

from municipalities_data import normalizar
from .base import Cancelado, Http, LogFn, carregar_json, listas_de_dicts

MARCAS_ERRO = [
    "ERRO DE SERVIDOR NO APLICATIVO", "SERVER ERROR IN '/", "ERRO NO TEMPO DE EXECUCAO", "RUNTIME ERROR",
    "REFERENCIA DE OBJETO NAO DEFINIDA", "OBJECT REFERENCE NOT SET", "SESSAO EXPIRADA", "SESSAO EXPIROU",
    "SESSION EXPIRED", "SESSION HAS EXPIRED", "YELLOW SCREEN",
]


def pagina_de_erro(html: str) -> bool:
    trecho = normalizar(html[:20000])
    return any(m in trecho for m in MARCAS_ERRO)


class VerificadorLinks:
    def __init__(self, cfg_rede: dict, log: LogFn, cancel: threading.Event | None = None, maximo: int = 80):
        rede = dict(cfg_rede, tentativas=1, pausa_entre_requisicoes=0.1)
        self.http = Http(rede, lambda s: None, cancel)
        self.http.timeout = (10.0, 25.0)
        self.log = log
        self.maximo = maximo
        self.feitas = 0
        self.cache: dict[str, bool] = {}
        self.por_caminho: dict[str, list[int]] = {}   # caminho -> [abriu, falhou]
        self.motivos: dict[str, str] = {}

    def abre(self, url: str) -> bool:
        if not url or not url.lower().startswith(("http://", "https://")):
            return False
        if url in self.cache:
            return self.cache[url]
        p = urlsplit(url)
        caminho = f"{p.scheme}://{p.netloc}{p.path}".lower()
        ok, falha = self.por_caminho.setdefault(caminho, [0, 0])
        # mesmo tipo de página já testado 3x com o mesmo resultado: assume o padrão
        if falha >= 3 and ok == 0:
            return self._guardar(url, caminho, False, contar=False)
        if ok >= 3 and falha == 0:
            return self._guardar(url, caminho, True, contar=False)
        if self.feitas >= self.maximo:
            return True  # limite atingido: não descarta o link sem testar
        self.feitas += 1
        try:
            r = self.http.get(url)
            tipo = r.headers.get("Content-Type", "").lower()
            final = urlsplit(r.url)
            voltou_inicio = bool(p.query) and not final.query and final.path.lower() != p.path.lower()
            motivo = ""
            if r.status_code >= 400:
                motivo = f"HTTP {r.status_code}" + (" (erro ASP.NET)" if pagina_de_erro(r.text) else "")
            elif voltou_inicio:
                motivo = f"redirecionou para {r.url}"
            elif "json" in tipo or r.text.lstrip()[:1] in ("[", "{"):
                # rota de Dados Abertos: vale se trouxe dados (lista vazia = sessão/exercício não definido)
                dados = carregar_json(r.text)
                if dados is None or not listas_de_dicts(dados):
                    motivo = f"JSON vazio sem sessão ({r.text.strip()[:40]!r})"
            elif pagina_de_erro(r.text):
                motivo = "página de erro do servidor"
            bom = not motivo
        except Cancelado:
            raise
        except Exception as e:  # noqa: BLE001
            bom, motivo = False, f"{e.__class__.__name__}"
        if motivo:
            self.motivos[url] = motivo
        return self._guardar(url, caminho, bom)

    def _guardar(self, url: str, caminho: str, bom: bool, contar: bool = True) -> bool:
        self.cache[url] = bom
        if contar:
            self.por_caminho[caminho][0 if bom else 1] += 1
        return bom

    def escolher(self, candidatos: list[tuple[str, str]]) -> tuple[str, str]:
        """candidatos: [(url, rótulo)] em ordem de preferência.
        Retorna (url_escolhida, observação) — observação vazia se o 1º candidato abriu."""
        vistos = []
        for url, rotulo in candidatos:
            if not url or url in vistos:
                continue
            vistos.append(url)
            if self.abre(url):
                if len(vistos) == 1:
                    return url, ""
                return url, rotulo
        # nada abriu: mantém o último candidato (normalmente a página inicial do portal)
        return (vistos[-1] if vistos else ""), "Nenhum link do portal abriu fora da navegação; acesse pelo portal."
