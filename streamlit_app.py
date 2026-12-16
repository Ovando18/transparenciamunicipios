"""Versão web (Streamlit) do Robô de Portais da Transparência — CREA-MS.

Reaproveita o mesmo motor (scraper_engine / scrapers / excel_exporter) da
versão desktop. Executar localmente:  streamlit run streamlit_app.py
"""
from __future__ import annotations

import datetime as dt
import io
import queue
import threading
import time

import streamlit as st

from app_paths import VERSAO, carregar_config, resource_path
from excel_exporter import exportar_xlsx
from fichas import pacote_zip
from municipalities_data import AREAS_2027, chave_municipio, construir_catalogo, descricao_area, normalizar
from scraper_engine import MotorBusca
from scrapers import inspecionar_html, inspecionar_url

LOGO = resource_path("assets/crea_ms_logo.png")
st.set_page_config(page_title="Robô Transparência CREA-MS", page_icon=resource_path("assets/crea_ms.ico"), layout="wide")

st.markdown("""
<style>
.cabecalho {background:#4A86C8;border-bottom:4px solid #C9A227;box-shadow:0 3px 0 #1E7B3C;
            padding:14px 20px;border-radius:6px;margin-bottom:12px;color:#fff}
.cabecalho h1 {font-size:1.6rem;margin:0;color:#fff}
.cabecalho p {margin:2px 0 0 0;color:#EAF2FB}
div[data-testid="stMetricValue"] {color:#003B71}
/* listas suspensas sempre opacas (em alguns celulares o texto do fundo aparecia através da lista) */
div[data-baseweb="popover"], div[data-baseweb="popover"] > div, div[data-baseweb="popover"] ul,
div[data-baseweb="menu"], [role="listbox"], div:has(> [role="listbox"]), div:has(> div > [role="listbox"])
  {background-color:#FFFFFF !important; opacity:1 !important}
div[data-baseweb="popover"] {z-index:1000010 !important; box-shadow:0 6px 18px rgba(0,0,0,.18) !important}
/* durante a pesquisa a barra lateral não fica "apagada" */
section[data-testid="stSidebar"] [data-stale="true"] {opacity:1 !important}
</style>""", unsafe_allow_html=True)


@st.cache_data
def _cfg() -> dict:
    return carregar_config()


cfg = _cfg()
catalogo = construir_catalogo(cfg.get("urls_municipios", {}))
ss = st.session_state
ss.setdefault("municipios", [])
ss.setdefault("resultado", None)
ss.setdefault("status", {})
ss.setdefault("log", [])
ss.setdefault("palavras", "\n".join(cfg.get("palavras_chave", [])))
ss.setdefault("exclusoes", "\n".join(cfg.get("termos_exclusao", [])))

# ------------------------------------------------------------------ cabeçalho
c1, c2 = st.columns([1, 3], vertical_alignment="center")
with c1:
    st.image(LOGO, width=300)
with c2:
    st.markdown("<div class='cabecalho'><h1>Robô de Portais da Transparência — Fiscalização</h1>"
                "<p>Contratos, Ordens de Serviço e Empenhos de obras e serviços de Engenharia, Agronomia e "
                "Geociências — Municípios de MS</p></div>", unsafe_allow_html=True)

# ------------------------------------------------------------------ seleção
nomes = {m.chave: m for m in catalogo.ordenados()}


def _rotulo(chave: str) -> str:
    m = nomes[chave]
    return f"{m.nome} (Área {m.area or '—'})" + ("" if m.tem_url else " — via PNCP")


def _aplicar_areas(substituir: bool):
    chaves = [chave_municipio(b) for a in ss.get("areas_sel", []) for b in AREAS_2027[a]["municipios"]]
    base = [] if substituir else list(ss.municipios)
    ss.municipios = list(dict.fromkeys(base + [k for k in chaves if k in nomes]))


with st.sidebar:
    st.caption(f"Versão {VERSAO}")
    st.header("1. Seleção por Área (2027)")
    st.multiselect("Áreas", list(AREAS_2027), key="areas_sel", placeholder="Escolha uma ou mais áreas…",
                   format_func=lambda a: f"Área {a} — {AREAS_2027[a]['responsavel']}")
    for a in ss.get("areas_sel", []):
        sem = [m.nome for m in catalogo.por_area(a) if not m.tem_url]
        st.caption(descricao_area(a, catalogo) + (f"  \nSem portal cadastrado (contratos via PNCP): {', '.join(sem)}" if sem else ""))
    b1, b2 = st.columns(2)
    b1.button("Carregar áreas", on_click=_aplicar_areas, args=(True,), width="stretch")
    b2.button("Adicionar", on_click=_aplicar_areas, args=(False,), width="stretch")

    st.header("2. Municípios")
    st.multiselect("Seleção individual / múltipla", list(nomes), key="municipios", format_func=_rotulo,
                   placeholder="Digite para pesquisar…")
    sel = [nomes[k] for k in ss.municipios]
    if sel:
        sem_url = sum(1 for m in sel if not m.tem_url)
        st.caption(f"{len(sel)} selecionado(s)" + (f" — {sem_url} sem URL" if sem_url else ""))

    st.header("3. Parâmetros")
    ano = dt.date.today().year
    anos = list(range(ano, ano - 12, -1))
    ca, cb = st.columns(2)
    ano_ini = ca.selectbox("Exercício de", anos, index=1)
    ano_fim = cb.selectbox("até", anos, index=0)
    buscar_os = st.checkbox("Buscar Ordens de Serviço", True)
    buscar_emp = st.checkbox("Buscar Empenhos", True)
    rede = cfg.get("rede", {})
    timeout = st.number_input("Timeout de leitura (s)", 5, 300, int(rede.get("timeout_leitura", 45)))
    tentativas = st.number_input("Tentativas", 0, 10, int(rede.get("tentativas", 3)))
    paralelos = st.number_input("Municípios em paralelo", 1, 12, int(cfg.get("coleta", {}).get("municipios_em_paralelo", 4)))

pesquisar = st.button("🔍 Pesquisar", type="primary", disabled=not ss.municipios)
aba_res, aba_and, aba_log, aba_kw, aba_diag = st.tabs(
    ["Resultados", "Andamento por município", "Log", "Palavras-chave", "Diagnóstico"])

with aba_kw:
    st.caption("Um termo por linha. Acentos e maiúsculas são ignorados; termos com até 4 letras exigem palavra inteira. "
               "Alterações valem para esta sessão; para torná-las padrão, edite config_portais.json no repositório.")
    k1, k2 = st.columns(2)
    k1.text_area("Incluir (palavras-chave)", key="palavras", height=380)
    k2.text_area("Excluir (termos que descartam o registro)", key="exclusoes", height=380)

# ------------------------------------------------------------------ pesquisa


def _tabela_status():
    return [{"Município": k, **v} for k, v in ss.status.items()]


if pesquisar:
    kw = [x.strip() for x in ss.palavras.splitlines() if x.strip()]
    ex = [x.strip() for x in ss.exclusoes.splitlines() if x.strip()]
    a1, a2 = sorted((int(ano_ini), int(ano_fim)))
    cfg_exec = dict(cfg, rede=dict(rede, timeout_leitura=int(timeout), tentativas=int(tentativas)))
    munis = sorted(sel, key=lambda m: (m.area or "99", normalizar(m.nome)))
    fila: queue.Queue = queue.Queue()
    motor = MotorBusca(cfg_exec, munis, list(range(a1, a2 + 1)), fila.put, kw, ex,
                       buscar_os=buscar_os, buscar_empenhos=buscar_emp, paralelos=int(paralelos))
    ss.status = {m.nome: {"Área": m.area, "Situação": "Aguardando", "Perfil": "", "Contratos": "",
                          "c/ OS": "", "c/ Empenho": "", "Mensagem": m.url or "Sem portal — busca no PNCP"} for m in munis}
    ss.log, ss.resultado = [], None
    caixa = {}
    th = threading.Thread(target=lambda: caixa.setdefault("res", motor.executar()), daemon=True)
    th.start()

    barra = st.progress(0.0, text="Iniciando…")
    with aba_and:
        ph_status = st.empty()
    with aba_log:
        ph_log = st.empty()
    fim = False
    ultimo = 0.0
    while not fim:
        try:
            ev = fila.get(timeout=0.3)
        except queue.Empty:
            ev = None
        if ev:
            t = ev["tipo"]
            if t == "log":
                ss.log.append(f"{dt.datetime.now():%H:%M:%S}  {ev['msg']}")
            elif t == "status":
                d = ss.status.setdefault(ev["municipio"], {})
                d["Situação"] = ev["situacao"]
                d["Perfil"] = ev.get("perfil", d.get("Perfil", ""))
                if "contratos" in ev:
                    d["Contratos"], d["c/ OS"], d["c/ Empenho"] = (str(ev.get(k, "")) for k in ("contratos", "os", "empenhos"))
                if ev.get("mensagem"):
                    d["Mensagem"] = ev["mensagem"]
            elif t == "progresso":
                barra.progress(ev["feitos"] / ev["total"], text=f"{ev['feitos']}/{ev['total']} município(s) processado(s)")
            elif t == "fim":
                fim = True
        if fim or time.time() - ultimo > 1.0:
            ph_status.dataframe(_tabela_status(), hide_index=True, width="stretch")
            ph_log.code("\n".join(ss.log[-400:]) or "…", language=None)
            ultimo = time.time()
    th.join(timeout=5)
    ss.resultado = caixa.get("res")
    barra.progress(1.0, text="Pesquisa concluída.")

# ------------------------------------------------------------------ exibição
res = ss.resultado
with aba_and:
    if not pesquisar and ss.status:
        st.dataframe(_tabela_status(), hide_index=True, width="stretch")
with aba_log:
    if not pesquisar:
        st.code("\n".join(ss.log[-400:]) or "Nenhuma pesquisa realizada.", language=None)
    if ss.log:
        st.download_button("⬇ Baixar log completo (.txt)", f"Versão {VERSAO}\n" + "\n".join(ss.log),
                           file_name=f"log_robo_{dt.datetime.now():%Y%m%d_%H%M}.txt")

with aba_res:
    if res is None:
        st.info("Selecione municípios (por Área ou individualmente) e clique em **Pesquisar**.")
    else:
        r = res.resumo()
        m = st.columns(5)
        m[0].metric("Municípios consultados", r["Municípios consultados"])
        m[1].metric("Contratos encontrados", r["Contratos encontrados (filtro temático)"])
        m[2].metric("c/ Link de Contrato", r["Registros com Link de Contrato"])
        m[3].metric("c/ Ordem de Serviço", r["Registros com Ordem de Serviço"])
        m[4].metric("c/ Empenho", r["Registros com Empenho"])

        f1, f2, f3 = st.columns([3, 2, 1], vertical_alignment="bottom")
        filtro = normalizar(f1.text_input("Filtrar"))
        munis_res = sorted({x["Município"] for x in res.principais}, key=normalizar)
        f_mun = f2.multiselect("Município", munis_res, placeholder="Todos")
        so_vinc = f3.checkbox("Só com OS/Empenho")
        linhas = [x for x in res.principais
                  if (not f_mun or x["Município"] in f_mun)
                  and (not so_vinc or x["Ordem de Serviço"] or x["Empenho"])
                  and (not filtro or filtro in normalizar(" ".join(str(v) for v in x.values())))]
        link = lambda t: st.column_config.LinkColumn(t, display_text="abrir")  # noqa: E731
        st.dataframe(linhas, hide_index=True, width="stretch", height=480, column_config={
            "Link Contrato": link("Link Contrato"), "Link Ordem de Serviço": link("Link OS"),
            "Link Empenho": link("Link Empenho"), "URL Portal Base": st.column_config.LinkColumn("Portal"),
            "Objeto": st.column_config.TextColumn("Objeto", width="large"),
        })
        st.caption(f"Exibindo {len(linhas)} de {len(res.principais)} contrato(s).")

        so_filtradas = linhas if len(linhas) != len(res.principais) else None
        nome = f"CREA-MS_Transparencia_{dt.datetime.now():%Y%m%d_%H%M}"
        b1, b2 = st.columns(2)
        b1.download_button("💾 Baixar planilha + fichas de empenho (.zip)", pacote_zip(res, so_filtradas, nome + ".xlsx"),
                           type="primary", file_name=nome + ".zip", mime="application/zip", width="stretch")
        buf = io.BytesIO()
        exportar_xlsx(res, buf, so_filtradas)
        b2.download_button("Baixar só a planilha (.xlsx)", buf.getvalue(), file_name=nome + ".xlsx", width="stretch",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        st.caption("O .zip traz a planilha e a pasta **fichas_empenho**: extraia tudo na mesma pasta e a coluna "
                   "\"Ficha do Empenho\" abre cada empenho em formato de documento (imprimível / PDF).")
        with st.expander(f"Ordens de Serviço ({len(res.ordens_servico)}) · Empenhos ({len(res.empenhos)}) · "
                         f"Ocorrências ({len(res.ocorrencias)})"):
            st.subheader("Ordens de Serviço")
            st.dataframe(res.ordens_servico, hide_index=True, width="stretch", column_config={"Link": link("Link")})
            st.subheader("Empenhos")
            st.dataframe([{k: v for k, v in x.items() if not k.startswith("_")} for x in res.empenhos],
                         hide_index=True, width="stretch", column_config={"Link": link("Link")})
            st.subheader("Ocorrências")
            st.dataframe(res.ocorrencias, hide_index=True, width="stretch")

with aba_diag:
    st.caption("Inspecione um portal (URL) ou envie o HTML salvo da tela do portal (Ctrl+S no navegador) para descobrir "
               "rotas, campos, botões e colunas e ajustar o config_portais.json.")
    urls_sel = [m.url for m in sel if m.tem_url]
    url = st.text_input("URL do portal", value=urls_sel[0] if urls_sel else "")
    d1, d2 = st.columns(2)
    if d1.button("Inspecionar URL", disabled=not url):
        with st.spinner("Acessando o portal…"):
            try:
                ss.diag = inspecionar_url(url, cfg, lambda s: None)
            except Exception as e:  # noqa: BLE001
                ss.diag = f"Falha ao acessar {url}:\n{e.__class__.__name__}: {e}"
    arq = d2.file_uploader("HTML salvo da tela do portal", type=["html", "htm", "aspx"])
    if arq is not None:
        bruto = arq.getvalue()
        for enc in ("utf-8", "cp1252", "latin-1"):
            try:
                html = bruto.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        ss.diag = inspecionar_html(html, url or arq.name, cfg)
    if ss.get("diag"):
        st.code(ss.diag, language=None)
        st.download_button("Baixar relatório", ss.diag, file_name="diagnostico_portal.txt")
