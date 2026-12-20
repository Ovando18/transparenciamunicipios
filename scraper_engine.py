"""Orquestrador da pesquisa: executa os scrapers por município em paralelo,
aplica o filtro temático (Engenharia, Agronomia e Geociências) e vincula
Ordens de Serviço e Empenhos a cada contrato relevante.

A comunicação com a interface é feita por eventos (dicts) enviados à função
`emitir`, o que mantém a GUI livre de travamentos (fila + after()).
"""
from __future__ import annotations

import re
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Callable

from municipalities_data import Municipio, normalizar
from scrapers import Cancelado, Documento, Http, criar_scraper
from scrapers.base import chave_numero, so_digitos
from scrapers.links import VerificadorLinks
from scrapers.pncp import BuscaPncp, documentos_pncp

Emissor = Callable[[dict], None]

COLUNAS_PRINCIPAIS = [
    "Município", "Entidade", "Área", "Responsável Área", "Ano", "Nº Contrato", "Data", "Contratado", "CNPJ/CPF",
    "Objeto", "Valor", "Vigência", "Termos Encontrados", "Link Contrato",
    "Ordem de Serviço", "Link Ordem de Serviço", "Empenho", "Valor Empenhado", "Link Empenho",
    "Critério de Vínculo", "Observações", "Ficha do Empenho", "URL Portal Base", "Perfil do Portal",
]
COLUNAS_DETALHE = [
    "Município", "Entidade", "Área", "Tipo", "Nº Contrato Vinculado", "Número", "Data", "Fornecedor", "CNPJ/CPF",
    "Valor", "Histórico/Objeto", "Termos Encontrados", "Link", "Ficha do Empenho", "Critério de Vínculo", "URL Portal Base",
]
COLUNAS_OCORRENCIAS = ["Município", "Área", "Situação", "Mensagem", "URL Portal Base"]


# ---------------------------------------------------------------------------
# Filtro temático
# ---------------------------------------------------------------------------
class FiltroTematico:
    def __init__(self, palavras: list[str], exclusoes: list[str] | None = None):
        self.palavras = [p for p in (x.strip() for x in palavras) if p]
        self.exclusoes = [p for p in (x.strip() for x in (exclusoes or [])) if p]
        self._re = [(p, self._compilar(p)) for p in self.palavras]
        self._re_ex = [(p, self._compilar(p)) for p in self.exclusoes]

    @staticmethod
    def _compilar(termo: str):
        t = re.escape(normalizar(termo)).replace(r"\ ", r"\s+")
        # termos curtos exigem palavra inteira; longos aceitam plural/derivação
        return re.compile(rf"\b{t}\b" if len(normalizar(termo)) <= 4 else rf"\b{t}")

    def termos(self, txt: str) -> list[str]:
        n = normalizar(txt)
        if not n:
            return []
        if any(r.search(n) for _, r in self._re_ex):
            return []
        return [p for p, r in self._re if r.search(n)]


# ---------------------------------------------------------------------------
# Vinculação
# ---------------------------------------------------------------------------
RE_CONTRATO_CITADO = re.compile(r"\b(?:CONTRATO|CONTR\.?|CT|TERMO DE CONTRATO)\W{0,6}(?:N\W{0,3}|NO\W{0,3}|NUMERO\W{0,3})?(\d{1,6})\s*/\s*(\d{2,4})")


def _fornecedor_chave(d: Documento) -> tuple[str, str]:
    cnpj = so_digitos(d.cnpj)
    nome = re.sub(r"\b(LTDA|ME|EPP|EIRELI|S\s*A|SA)\b", "", normalizar(d.fornecedor))
    nome = re.sub(r"[^A-Z0-9 ]", "", nome).strip()
    return (cnpj if len(cnpj) >= 11 else ""), nome


def _ano_int(s: str) -> int:
    m = re.search(r"(19|20)\d{2}", s or "")
    return int(m.group(0)) if m else 0


def _vigente_em(d: Documento, ano: int) -> bool:
    """Contrato com fim de vigência no ano informado ou depois (sem data: não considera vigente)."""
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", d.vigencia or "") or re.search(r"(\d{4})-(\d{2})-(\d{2})", d.vigencia or "")
    if not m:
        return False
    a = int(m.group(3)) if len(m.group(3)) == 4 else int(m.group(1))
    return a >= ano


def _completar_entidades(docs: list[Documento]) -> None:
    """Empenhos da listagem trazem só o código da entidade (EMPRESA); o nome aparece no
    detalhe de alguns. Usa os que têm os dois para preencher os demais do mesmo código."""
    nomes: dict[str, str] = {}
    for d in docs:
        if d.extras.get("empresa") and d.extras.get("entidade"):
            nomes.setdefault(d.extras["empresa"], d.extras["entidade"])
    for d in docs:
        if not d.extras.get("entidade") and d.extras.get("empresa") in nomes:
            d.extras["entidade"] = nomes[d.extras["empresa"]]


def vincular(contratos: list[Documento], docs: list[Documento], por_fornecedor: bool = True) -> dict[int, list[tuple[Documento, str]]]:
    idx_num: dict[str, list[int]] = {}
    idx_alt: dict[str, list[int]] = {}   # 2º número do contrato (ex.: SCPI CONTRATONUM)
    for i, c in enumerate(contratos):
        for idx, num in ((idx_num, c.numero), (idx_alt, c.extras.get("numero_alt", ""))):
            k = chave_numero(num, c.ano)
            if k:
                idx.setdefault(k, []).append(i)
                idx.setdefault(k.split("/")[0] + "/*", []).append(i)

    def mesma_entidade(i: int, d: Documento) -> bool:
        a, b = normalizar(contratos[i].extras.get("entidade", "")), normalizar(d.extras.get("entidade", ""))
        return not a or not b or a == b

    def buscar(idx: dict, ref: str, d: Documento) -> list[int]:
        k = chave_numero(ref, d.ano)
        achados = idx.get(k, []) or (idx.get(k.split("/")[0] + "/*", []) if "/" not in ref else [])
        return [i for i in achados if mesma_entidade(i, d)]

    res: dict[int, list[tuple[Documento, str]]] = {}
    sem_vinculo: list[Documento] = []
    for d in docs:
        alvo: list[int] = []
        crit = ""
        if d.contrato_ref:
            alvo = buscar(idx_num, d.contrato_ref, d) or buscar(idx_alt, d.contrato_ref, d)
            crit = "Nº do contrato informado no registro"
        if not alvo and d.extras.get("contrato_ref_alt"):
            alvo = buscar(idx_alt, d.extras["contrato_ref_alt"], d) or buscar(idx_num, d.extras["contrato_ref_alt"], d)
            crit = "Nº do contrato informado no registro"
        if not alvo:
            n = normalizar(" ".join([d.extras.get("historico", ""), d.objeto]))
            for m in RE_CONTRATO_CITADO.finditer(n):
                k = chave_numero(f"{m.group(1)}/{m.group(2)}")
                # o nº citado pode ser o código do portal ou o nº do contrato (SCPI: CONTRATONUM)
                alvo = [i for i in idx_num.get(k, []) + idx_alt.get(k, []) if mesma_entidade(i, d)]
                if alvo:
                    crit = "Nº do contrato citado no histórico"
                    break
        if alvo:
            for i in dict.fromkeys(alvo):
                res.setdefault(i, []).append((d, crit))
        else:
            sem_vinculo.append(d)

    if por_fornecedor:
        por_cnpj: dict[str, list[int]] = {}
        por_nome: dict[str, list[int]] = {}
        for i, c in enumerate(contratos):
            cnpj, nome = _fornecedor_chave(c)
            if cnpj:
                por_cnpj.setdefault(cnpj, []).append(i)
            if nome:
                por_nome.setdefault(nome, []).append(i)
        for d in sem_vinculo:
            cnpj, nome = _fornecedor_chave(d)
            cands, base = [], ""
            if cnpj and cnpj in por_cnpj:
                cands, base = por_cnpj[cnpj], "Mesmo fornecedor (CNPJ/CPF)"
            elif nome and nome in por_nome:
                cands, base = por_nome[nome], "Mesmo fornecedor (nome)"
            ano_d = _ano_int(d.data) or _ano_int(d.ano)
            cands = [i for i in cands if not ano_d or not _ano_int(contratos[i].ano) or ano_d >= _ano_int(contratos[i].ano)]
            cands = [i for i in cands if mesma_entidade(i, d)]
            for i in cands:
                crit = base + (" — conferir: fornecedor com vários contratos" if len(cands) > 1 else "")
                res.setdefault(i, []).append((d, crit))
    return res


# ---------------------------------------------------------------------------
# Resultado
# ---------------------------------------------------------------------------
@dataclass
class ResultadoBusca:
    principais: list[dict] = field(default_factory=list)
    ordens_servico: list[dict] = field(default_factory=list)
    empenhos: list[dict] = field(default_factory=list)
    ocorrencias: list[dict] = field(default_factory=list)
    municipios_consultados: int = 0
    parametros: dict = field(default_factory=dict)

    def resumo(self) -> dict:
        p = self.principais
        return {
            "Municípios consultados": self.municipios_consultados,
            "Contratos encontrados (filtro temático)": len(p),
            "Registros com Link de Contrato": sum(1 for r in p if r.get("Link Contrato")),
            "Registros com Ordem de Serviço": sum(1 for r in p if r.get("Ordem de Serviço")),
            "Registros com Link de OS": sum(1 for r in p if r.get("Link Ordem de Serviço")),
            "Registros com Empenho": sum(1 for r in p if r.get("Empenho")),
            "Registros com Link de Empenho": sum(1 for r in p if r.get("Link Empenho")),
            "Ordens de Serviço vinculadas": len(self.ordens_servico),
            "Empenhos relacionados": len(self.empenhos),
            "Ocorrências (falhas/sem URL)": len(self.ocorrencias),
        }


# ---------------------------------------------------------------------------
# Motor
# ---------------------------------------------------------------------------
class MotorBusca:
    def __init__(self, cfg: dict, municipios: list[Municipio], anos: list[int], emitir: Emissor,
                 palavras: list[str], exclusoes: list[str], buscar_os: bool = True, buscar_empenhos: bool = True,
                 paralelos: int | None = None):
        self.cfg = cfg
        self.municipios = municipios
        self.anos = anos
        self.emitir = emitir
        self.filtro = FiltroTematico(palavras, exclusoes)
        self.buscar_os = buscar_os
        self.buscar_emp = buscar_empenhos
        self.paralelos = max(1, int(paralelos or cfg.get("coleta", {}).get("municipios_em_paralelo", 4)))
        self.cancel = threading.Event()
        self.resultado = ResultadoBusca(parametros={"anos": anos, "palavras": self.filtro.palavras})
        self._lock = threading.Lock()

    # eventos ---------------------------------------------------------------
    def _log(self, msg: str, muni: str = ""):
        self.emitir({"tipo": "log", "msg": f"[{muni}] {msg}" if muni else msg})

    def _status(self, m: Municipio, situacao: str, **info):
        self.emitir({"tipo": "status", "municipio": m.nome, "area": m.area, "situacao": situacao, **info})

    def cancelar(self):
        self.cancel.set()

    # execução ------------------------------------------------------------
    def executar(self) -> ResultadoBusca:
        total = len(self.municipios)
        feitos = 0
        self._log(f"Iniciando pesquisa: {total} município(s), exercício(s) {', '.join(map(str, self.anos))}.")
        with ThreadPoolExecutor(max_workers=self.paralelos, thread_name_prefix="muni") as ex:
            futs = {ex.submit(self._processar, m): m for m in self.municipios}
            for fut in as_completed(futs):
                m = futs[fut]
                try:
                    fut.result()
                except Cancelado:
                    self._status(m, "Cancelado")
                except Exception as e:  # noqa: BLE001 — nunca derruba os demais municípios
                    self._registrar_ocorrencia(m, "Erro", f"{e.__class__.__name__}: {e}")
                    self._status(m, "Erro", mensagem=str(e)[:200])
                    self._log("Falha inesperada:\n" + traceback.format_exc(limit=3), m.nome)
                feitos += 1
                self.emitir({"tipo": "progresso", "feitos": feitos, "total": total})
        self.resultado.municipios_consultados = sum(1 for m in self.municipios if m.tem_url)
        self.emitir({"tipo": "fim", "cancelado": self.cancel.is_set()})
        return self.resultado

    def _registrar_ocorrencia(self, m: Municipio, situacao: str, msg: str):
        with self._lock:
            self.resultado.ocorrencias.append({
                "Município": m.nome, "Área": m.area, "Situação": situacao, "Mensagem": msg, "URL Portal Base": m.url,
            })

    def _processar(self, m: Municipio):
        if self.cancel.is_set():
            raise Cancelado()
        if not m.tem_url:
            msg = "Município sem URL de Portal da Transparência cadastrada (inclua em config_portais.json > urls_municipios)."
            self._log("⚠ " + msg, m.nome)
            if self._somente_pncp(m, "sem Portal da Transparência cadastrado"):
                return
            self._registrar_ocorrencia(m, "Sem URL", msg)
            self._status(m, "Sem URL", mensagem=msg)
            return

        self._status(m, "Conectando…")
        self._log(f"Consultando {m.url}", m.nome)
        log = lambda s: self._log(s, m.nome)  # noqa: E731
        http = Http(self.cfg.get("rede", {}), log, self.cancel)
        op = self._opcoes_municipio(m)
        try:
            sc = criar_scraper(m.url, self.cfg, http, log, op)
        except Cancelado:
            raise
        except Exception as e:  # noqa: BLE001
            msg = f"Portal inacessível: {e.__class__.__name__}: {str(e)[:160]}"
            self._log("✖ " + msg, m.nome)
            self._registrar_ocorrencia(m, "Inacessível", msg)
            if self._somente_pncp(m, "Portal da Transparência inacessível nesta pesquisa"):
                return
            self._status(m, "Inacessível", mensagem=msg)
            return

        perfil = sc.nome_perfil
        contratos_rel: list[tuple[Documento, list[str]]] = []
        todos_os: list[Documento] = []
        todos_emp: list[Documento] = []
        urls_list = {"contratos": "", "ordens_servico": "", "empenhos": ""}
        total_contratos = 0

        col = self.cfg.get("coleta", {})
        if col.get("incluir_contratos_vigentes_ano_anterior", True):
            # obras contratadas no ano anterior continuam em execução (e recebem empenhos) no ano pesquisado
            ano_ant = min(self.anos) - 1
            self._status(m, f"Contratos vigentes de {ano_ant}…", perfil=perfil)
            try:
                docs, url = sc.coletar("contratos", ano_ant)
            except Cancelado:
                raise
            except Exception as e:  # noqa: BLE001
                docs, url = [], ""
                log(f"  Contratos de {ano_ant} indisponíveis: {e.__class__.__name__}")
            vig = [d for d in docs if _vigente_em(d, min(self.anos))]
            for d in vig:
                t = self.filtro.termos(" ".join([d.objeto or d.extras.get("linha", ""), d.extras.get("tipo_obra", "")]))
                if t:
                    d.extras["vigente_anterior"] = True
                    contratos_rel.append((d, t))
            log(f"  {ano_ant}: {len(docs)} contrato(s) lidos; {len(vig)} ainda vigente(s) em {min(self.anos)}; "
                f"{len(contratos_rel)} de engenharia.")

        for ano in self.anos:
            self._status(m, f"Contratos {ano}…", perfil=perfil)
            docs, url = sc.coletar("contratos", ano)
            urls_list["contratos"] = urls_list["contratos"] or url
            total_contratos += len(docs)
            for d in docs:
                t = self.filtro.termos(" ".join([d.objeto or d.extras.get("linha", ""), d.extras.get("tipo_obra", "")]))
                if t:
                    contratos_rel.append((d, t))
            log(f"  {ano}: {len(docs)} contrato(s) lidos; {sum(1 for d, _ in contratos_rel if d.ano == str(ano) or not d.ano)} de engenharia.")

            if self.buscar_os:
                self._status(m, f"Ordens de Serviço {ano}…", perfil=perfil)
                docs, url = sc.coletar("ordens_servico", ano)
                urls_list["ordens_servico"] = urls_list["ordens_servico"] or url
                todos_os.extend(docs)
                log(f"  {ano}: {len(docs)} ordem(ns) de serviço lida(s).")
            if self.buscar_emp:
                self._status(m, f"Empenhos {ano}…", perfil=perfil)
                docs, url = sc.coletar("empenhos", ano)
                urls_list["empenhos"] = urls_list["empenhos"] or url
                todos_emp.extend(docs)
                log(f"  {ano}: {len(docs)} empenho(s) lido(s).")

        if total_contratos == 0 and not contratos_rel:
            # portal abriu mas não entregou contratos (rota mudou, bloqueio...): usa o PNCP
            log("⚠ Nenhum contrato lido no portal; buscando os contratos no PNCP.")
            if self._somente_pncp(m, "com Portal da Transparência sem listagem de contratos legível"):
                return
        contratos_rel = self._deduplicar(contratos_rel)
        contratos = [c for c, _ in contratos_rel]
        if todos_emp and contratos and hasattr(sc, "detalhar"):
            self._detalhar_empenhos(sc, contratos, todos_emp, m, log)
        por_forn = bool(self.cfg.get("coleta", {}).get("vinculo_por_fornecedor", True))
        _completar_entidades(todos_emp)
        v_os = vincular(contratos, todos_os, por_forn)
        v_emp = vincular(contratos, todos_emp, por_forn)
        if hasattr(sc, "detalhar"):
            # o detalhe oficial de cada empenho vinculado alimenta a "Ficha do Empenho"
            faltam = [d for lst in v_emp.values() for d, _ in lst if not d.extras.get("detalhe")]
            for d in faltam[:int(self.cfg.get("coleta", {}).get("max_fichas_extra_por_municipio", 100))]:
                try:
                    sc.detalhar(d)
                except Cancelado:
                    raise
                except Exception:  # noqa: BLE001
                    pass

        principais, det_os, det_emp = [], [], []
        vinculados_emp = set()
        col = self.cfg.get("coleta", {})
        verif = None
        if col.get("validar_links", True) and contratos_rel:
            self._status(m, "Verificando links…", perfil=perfil)
            verif = VerificadorLinks(self.cfg.get("rede", {}), log, self.cancel, int(col.get("max_validacoes_link_por_municipio", 80)))
        lk = lambda cands: self._link(verif, cands, m)  # noqa: E731
        pncp_itens, pncp = [], None
        cfg_pncp = self.cfg.get("pncp", {})
        if contratos_rel and cfg_pncp.get("ativo", True):
            self._status(m, "Consultando PNCP…", perfil=perfil)
            pncp = BuscaPncp(cfg_pncp, log, self.cancel)
            try:
                pncp_itens = pncp.contratos(m.nome, self.anos)
            except Cancelado:
                raise
            except Exception as e:  # noqa: BLE001
                log(f"  PNCP indisponível: {e.__class__.__name__}")
        no_pncp = 0
        for i, (c, termos) in enumerate(contratos_rel):
            oss, emps = v_os.get(i, []), v_emp.get(i, [])
            obs = []
            num = c.numero or "s/nº"
            if c.extras.get("vigente_anterior"):
                obs.append(f"Contrato de {c.ano} ainda vigente em {min(self.anos)} (vigência até {c.vigencia}).")
            link_pncp = pncp.localizar(c, pncp_itens) if pncp_itens else ""
            if link_pncp:
                no_pncp += 1
                link_c, o = link_pncp, "Link do contrato no PNCP (Portal Nacional de Contratações Públicas), com o arquivo do contrato."
            elif c.link:
                link_c, o = lk([(c.link, ""), (c.origem or urls_list["contratos"], f"Link direto do contrato não abre fora da navegação do portal (erro do servidor); substituído pela listagem de contratos — localize o nº {num}."), (m.url, "Links do contrato não abrem fora da navegação; substituído pela página inicial do portal.")])
            else:
                link_c, o = lk([(c.origem or urls_list["contratos"], ""), (m.url, "Listagem de contratos não abre fora da navegação; substituído pela página inicial do portal.")])
                if not o:
                    o = (f"O portal não tem página própria por contrato: o link abre os contratos de {c.ano} em formato "
                         f"Dados Abertos — use Ctrl+F e procure \"{num}\"." if "versaojson" in link_c.lower() else
                         f"Portal sem link direto do contrato: o link abre a listagem de contratos — localize o nº {num}.")
            obs.append(o)
            link_os, o = self._link_doc(verif, oss, m, "OS")
            obs.append(o)
            link_emp, o = self._link_doc(verif, emps, m, "empenho")
            obs.append(o)
            if len(emps) > 1:
                obs.append(f"{len(emps)} empenhos vinculados (ver aba Empenhos).")
            if len(oss) > 1:
                obs.append(f"{len(oss)} OS vinculadas (ver aba Ordens de Serviço).")
            criterios = sorted({cr for _, cr in oss + emps})
            principais.append({
                "Município": m.nome, "Entidade": c.extras.get("entidade", ""), "Área": m.area,
                "Responsável Área": m.responsavel, "Ano": c.ano,
                "Nº Contrato": c.numero, "Data": c.data, "Contratado": c.fornecedor, "CNPJ/CPF": c.cnpj,
                "Objeto": c.objeto, "Valor": c.valor, "Vigência": c.vigencia, "Termos Encontrados": ", ".join(termos),
                "Link Contrato": link_c,
                "Ordem de Serviço": "; ".join(d.numero or "s/nº" for d, _ in oss),
                "Link Ordem de Serviço": link_os,
                "Empenho": "; ".join(d.numero or "s/nº" for d, _ in emps),
                "Valor Empenhado": "; ".join(d.valor for d, _ in emps if d.valor),
                "Link Empenho": link_emp,
                "Critério de Vínculo": " | ".join(criterios),
                "Observações": " ".join(x for x in obs if x), "URL Portal Base": m.url, "Perfil do Portal": perfil,
            })
            for d, cr in oss:
                det_os.append(self._linha_det(m, "Ordem de Serviço", c.numero, d, cr, "", verif))
            for d, cr in emps:
                vinculados_emp.add(id(d))
                det_emp.append(self._linha_det(m, "Empenho", c.numero, d, cr, "", verif))

        # empenhos temáticos sem contrato localizado (ex.: dispensas, contratos não publicados)
        for d in todos_emp:
            if id(d) in vinculados_emp:
                continue
            t = self.filtro.termos(d.texto_busca())
            if t:
                det_emp.append(self._linha_det(m, "Empenho", "", d, "Sem contrato localizado (filtro temático)", ", ".join(t), verif))

        if pncp_itens:
            log(f"  PNCP: {no_pncp} de {len(contratos_rel)} contrato(s) localizados com página própria.")
        if verif is not None:
            log(f"  Links testados sem sessão: {verif.feitas}; descartados: {len(verif.motivos)}.")
            for u, mot in list(verif.motivos.items())[:6]:
                log(f"    ✖ {mot} — {u[:160]}")
        with self._lock:
            self.resultado.principais.extend(principais)
            self.resultado.ordens_servico.extend(det_os)
            self.resultado.empenhos.extend(det_emp)
        self.emitir({"tipo": "resultados", "linhas": principais})

        if total_contratos == 0:
            msg = "Nenhuma listagem de contratos reconhecida — use a aba Diagnóstico para ajustar o config_portais.json."
            log("⚠ " + msg)
            self._registrar_ocorrencia(m, "Sem dados", msg)
        self._status(
            m, "Concluído", perfil=perfil, contratos=len(principais),
            os=sum(1 for r in principais if r["Ordem de Serviço"]),
            empenhos=sum(1 for r in principais if r["Empenho"]),
            mensagem=f"{total_contratos} contratos lidos" if total_contratos else "Sem listagem de contratos reconhecida",
        )

    def _somente_pncp(self, m: Municipio, motivo: str) -> bool:
        """Sem portal municipal utilizável: busca os contratos do município no PNCP.
        Retorna True se a consulta foi feita (mesmo sem contratos de engenharia)."""
        cfg_pncp = self.cfg.get("pncp", {})
        if not cfg_pncp.get("ativo", True) or not cfg_pncp.get("usar_quando_sem_portal", True):
            return False
        log = lambda s: self._log(s, m.nome)  # noqa: E731
        self._status(m, "Consultando PNCP…", perfil="PNCP")
        busca = BuscaPncp(cfg_pncp, log, self.cancel)
        try:
            itens = busca.contratos(m.nome, self.anos)
        except Cancelado:
            raise
        except Exception as e:  # noqa: BLE001
            log(f"  PNCP indisponível: {e.__class__.__name__}")
            return False
        docs = documentos_pncp(itens, self.anos, busca.url_app)
        rel = [(d, t) for d in docs if (t := self.filtro.termos(d.objeto))]
        log(f"  PNCP: {len(docs)} contrato(s) nos exercícios pesquisados; {len(rel)} de engenharia.")
        obs = (f"Município {motivo}: contrato obtido no PNCP (Portal Nacional de Contratações Públicas). "
               "Ordens de serviço e empenhos não são publicados no PNCP.")
        principais = [{
            "Município": m.nome, "Entidade": c.extras.get("entidade", ""), "Área": m.area,
            "Responsável Área": m.responsavel, "Ano": c.ano, "Nº Contrato": c.numero, "Data": c.data,
            "Contratado": c.fornecedor, "CNPJ/CPF": c.cnpj, "Objeto": c.objeto, "Valor": c.valor,
            "Vigência": c.vigencia, "Termos Encontrados": ", ".join(t), "Link Contrato": c.link,
            "Ordem de Serviço": "", "Link Ordem de Serviço": "", "Empenho": "", "Valor Empenhado": "",
            "Link Empenho": "", "Critério de Vínculo": "", "Observações": obs,
            "URL Portal Base": m.url or "", "Perfil do Portal": "PNCP",
        } for c, t in rel]
        with self._lock:
            self.resultado.principais.extend(principais)
        self.emitir({"tipo": "resultados", "linhas": principais})
        self._registrar_ocorrencia(m, "Somente PNCP", f"{motivo}; {len(rel)} contrato(s) de engenharia obtidos no PNCP.")
        self._status(m, "Concluído (PNCP)", perfil="PNCP", contratos=len(principais), os="", empenhos="",
                     mensagem=f"{len(docs)} contratos no PNCP")
        return True

    def _detalhar_empenhos(self, sc, contratos: list[Documento], empenhos: list[Documento], m: Municipio, log):
        """Consulta o detalhe dos empenhos com chance de pertencer a um contrato relevante
        (mesmo fornecedor ou tema de engenharia), para obter o nº do contrato vinculado."""
        limite = int(self.cfg.get("coleta", {}).get("max_detalhes_empenho_por_municipio", 150))
        forn = set()
        for c in contratos:
            cnpj, nome = _fornecedor_chave(c)
            forn.update(x for x in (cnpj, nome) if x)
        mesmo_forn = [d for d in empenhos if not d.contrato_ref and any(x in forn for x in _fornecedor_chave(d) if x)]
        ids = {id(d) for d in mesmo_forn}
        tema = [d for d in empenhos if not d.contrato_ref and id(d) not in ids and self.filtro.termos(d.texto_busca())]
        cands = mesmo_forn + tema   # prioridade: fornecedores dos contratos de engenharia
        if not cands:
            return
        self._status(m, f"Detalhando {min(len(cands), limite)} empenho(s)…")
        ok = falhas = 0
        for d in cands[:limite]:
            try:
                ok += bool(sc.detalhar(d))
            except Cancelado:
                raise
            except Exception:  # noqa: BLE001
                falhas += 1
                if falhas >= 5 and ok == 0:
                    log("  Detalhe de empenho indisponível neste portal; vínculo seguirá por fornecedor.")
                    break
        com_ct = sum(1 for d in cands if d.contrato_ref)
        log(f"  {ok} empenho(s) detalhado(s); {com_ct} com nº de contrato informado pelo portal."
            + (f" (limite de {limite} atingido)" if len(cands) > limite else ""))

    def _opcoes_municipio(self, m: Municipio) -> dict:
        tabela = self.cfg.get("municipios", {})
        for nome, op in tabela.items():
            if normalizar(nome) == normalizar(m.nome) or normalizar(nome) == m.chave:
                return op
        return {}

    @staticmethod
    def _deduplicar(itens: list[tuple[Documento, list[str]]]) -> list[tuple[Documento, list[str]]]:
        vistos, saida = set(), []
        for d, t in itens:
            k = (chave_numero(d.numero, d.ano), normalizar(d.fornecedor), normalizar(d.objeto)[:80])
            if k in vistos:
                continue
            vistos.add(k)
            saida.append((d, t))
        return saida

    @staticmethod
    def _link(verif: VerificadorLinks | None, cands: list[tuple[str, str]], m: Municipio) -> tuple[str, str]:
        cands = [(u, o) for u, o in cands if u]
        if not cands:
            return "", ""
        if verif is None:
            return cands[0][0], ""
        return verif.escolher(cands)

    def _link_doc(self, verif, docs: list[tuple[Documento, str]], m: Municipio, rotulo: str) -> tuple[str, str]:
        if not docs:
            return "", ""
        d = next((d for d, _ in docs if d.link), docs[0][0])
        n = d.numero or "s/nº"
        cands = [(d.link, ""), (d.origem, f"Link direto do {rotulo} não abre fora da navegação do portal; substituído pela listagem — localize o nº {n}."),
                 (m.url, f"Links do {rotulo} não abrem fora da navegação; substituído pela página inicial do portal.")]
        return self._link(verif, cands, m)

    @classmethod
    def _linha_det(cls, m: Municipio, tipo: str, contrato: str, d: Documento, crit: str, termos: str,
                   verif: VerificadorLinks | None = None) -> dict:
        link, obs = cls._link(verif, [(d.link, ""), (d.origem, "Link direto não abre fora do portal; substituído pela listagem."),
                                     (m.url, "Substituído pela página inicial do portal.")], m)
        return {
            "Município": m.nome, "Entidade": d.extras.get("entidade", ""), "Área": m.area, "Tipo": tipo,
            "Nº Contrato Vinculado": contrato,
            "Número": d.numero, "Data": d.data, "Fornecedor": d.fornecedor, "CNPJ/CPF": d.cnpj, "Valor": d.valor,
            "Histórico/Objeto": d.objeto or d.extras.get("historico", ""), "Termos Encontrados": termos,
            "Link": link, "Critério de Vínculo": crit + (f" | {obs}" if obs else ""), "URL Portal Base": m.url,
            # campos internos (não vão para a planilha): dados oficiais para a Ficha do Empenho
            "_detalhe": d.extras.get("detalhe") or {}, "_tipo_empenho": d.extras.get("tipo_empenho", ""),
            "_ano": d.ano, "_fonte": d.link or link,
        }
