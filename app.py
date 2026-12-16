"""Robô de Transparência — Fiscalização CREA-MS.

Interface gráfica (tkinter) para pesquisar, nos Portais da Transparência
municipais de MS, contratos de obras/serviços de Engenharia, Agronomia e
Geociências, vinculando Ordens de Serviço e Empenhos, e exportar em .xlsx.
"""
from __future__ import annotations

import datetime as dt
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk

from app_paths import APP_NAME, VERSAO, app_dir, carregar_config, config_path, pasta_diagnostico, resource_path, salvar_config
from fichas import salvar_com_fichas
from municipalities_data import AREAS_2027, Catalogo, chave_municipio, construir_catalogo, descricao_area, normalizar
from scraper_engine import MotorBusca, ResultadoBusca
from scrapers import inspecionar_html, inspecionar_url

# Paleta institucional (CREA-MS / MS)
AZUL = "#003B71"
AZUL_CLARO = "#4A86C8"
VERDE = "#1E7B3C"
DOURADO = "#C9A227"
FUNDO = "#F4F6F9"
BRANCO = "#FFFFFF"
TEXTO = "#1F2933"
CINZA = "#6B7785"

MARCADO, DESMARCADO = "☑", "☐"
COLS_TELA = ["Município", "Área", "Nº Contrato", "Contratado", "Objeto", "Valor",
             "Ordem de Serviço", "Empenho", "Link Contrato", "Link Ordem de Serviço", "Link Empenho", "Observações"]


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} — Fiscalização — versão {VERSAO}")
        self.geometry("1360x840")
        self.minsize(1100, 700)
        self.configure(bg=FUNDO)

        try:
            self.cfg = carregar_config()
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(APP_NAME, f"Erro ao ler {config_path()}:\n{e}")
            self.cfg = {}
        self.catalogo: Catalogo = construir_catalogo(self.cfg.get("urls_municipios", {}))
        self.selecionados: set[str] = set()
        self.fila: queue.Queue = queue.Queue()
        self.motor: MotorBusca | None = None
        self.resultado: ResultadoBusca | None = None
        self.linhas_tela: list[dict] = []
        self._logo_img = None

        self._estilos()
        self._menu()
        self._cabecalho()
        self._corpo()
        self._rodape()
        self._preencher_municipios()
        for aviso in self.catalogo.avisos:
            self.log("ℹ " + aviso)
        self.log(f"Configuração: {config_path()}")
        self.after(120, self._consumir_fila)
        try:
            self.iconphoto(True, tk.PhotoImage(file=resource_path(os.path.join("assets", "crea_ms_logo.png"))))
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ UI
    def _estilos(self):
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        base = ("Segoe UI", 10)
        st.configure(".", font=base, background=FUNDO, foreground=TEXTO)
        st.configure("TFrame", background=FUNDO)
        st.configure("Card.TFrame", background=BRANCO, relief="flat")
        st.configure("TLabelframe", background=FUNDO, bordercolor="#CBD5E1")
        st.configure("TLabelframe.Label", background=FUNDO, foreground=AZUL, font=("Segoe UI", 10, "bold"))
        st.configure("TLabel", background=FUNDO)
        st.configure("Muted.TLabel", foreground=CINZA, background=FUNDO, font=("Segoe UI", 9))
        st.configure("Resumo.TLabel", background=FUNDO, foreground=AZUL, font=("Segoe UI", 10, "bold"))
        st.configure("Primary.TButton", background=AZUL, foreground=BRANCO, font=("Segoe UI", 10, "bold"), padding=(14, 6))
        st.map("Primary.TButton", background=[("active", "#0B4F91"), ("disabled", "#9FB3C8")])
        st.configure("Success.TButton", background=VERDE, foreground=BRANCO, font=("Segoe UI", 10, "bold"), padding=(14, 6))
        st.map("Success.TButton", background=[("active", "#25934A"), ("disabled", "#A7C4B0")])
        st.configure("Danger.TButton", background="#A23B2A", foreground=BRANCO, padding=(10, 6))
        st.map("Danger.TButton", background=[("active", "#BF4733"), ("disabled", "#D7B2AB")])
        st.configure("TButton", padding=(8, 4))
        st.configure("Treeview", rowheight=24, background=BRANCO, fieldbackground=BRANCO)
        st.configure("Treeview.Heading", background=AZUL, foreground=BRANCO, font=("Segoe UI", 9, "bold"))
        st.map("Treeview.Heading", background=[("active", AZUL_CLARO)])
        st.map("Treeview", background=[("selected", "#D6E4F5")], foreground=[("selected", TEXTO)])
        st.configure("TNotebook", background=FUNDO)
        st.configure("TNotebook.Tab", padding=(14, 6), font=("Segoe UI", 10))
        st.map("TNotebook.Tab", background=[("selected", BRANCO)], foreground=[("selected", AZUL)])
        st.configure("Ouro.Horizontal.TProgressbar", troughcolor="#E5E9F0", background=VERDE, bordercolor="#E5E9F0")

    def _menu(self):
        mb = tk.Menu(self)
        arq = tk.Menu(mb, tearoff=0)
        arq.add_command(label="Salvar / Exportar .xlsx…", command=self.exportar)
        arq.add_command(label="Abrir pasta do aplicativo", command=lambda: self._abrir_arquivo_so(app_dir()))
        arq.add_separator()
        arq.add_command(label="Sair", command=self.destroy)
        mb.add_cascade(label="Arquivo", menu=arq)
        cfg = tk.Menu(mb, tearoff=0)
        cfg.add_command(label="Importar planilha de URLs (Município | URL)…", command=self._importar_urls)
        cfg.add_command(label="Abrir config_portais.json", command=self._abrir_config)
        cfg.add_command(label="Recarregar configuração", command=self._recarregar_config)
        mb.add_cascade(label="Configuração", menu=cfg)
        aj = tk.Menu(mb, tearoff=0)
        aj.add_command(label="Sobre", command=lambda: messagebox.showinfo(APP_NAME, (
            "Robô de Portais da Transparência — Fiscalização CREA-MS\n\n"
            "Pesquisa contratos de obras e serviços de Engenharia, Agronomia e Geociências nos portais municipais de MS, "
            "vinculando Ordens de Serviço e Empenhos.\n\nConfiguração: " + config_path())))
        mb.add_cascade(label="Ajuda", menu=aj)
        self.configure(menu=mb)

    def _cabecalho(self):
        topo = tk.Frame(self, bg=AZUL_CLARO, height=96)
        topo.pack(fill="x")
        caminho = resource_path(os.path.join("assets", "crea_ms_logo.png"))
        try:
            try:
                from PIL import Image, ImageTk
                im = Image.open(caminho)
                h = 78
                im = im.resize((int(im.width * h / im.height), h), Image.LANCZOS)
                self._logo_img = ImageTk.PhotoImage(im)
            except ImportError:
                self._logo_img = tk.PhotoImage(file=caminho).subsample(2, 2)
            tk.Label(topo, image=self._logo_img, bg=AZUL_CLARO).pack(side="left", padx=(14, 18), pady=8)
        except Exception:  # noqa: BLE001
            tk.Label(topo, text="CREA-MS", font=("Segoe UI", 26, "bold"), fg=BRANCO, bg=AZUL_CLARO).pack(side="left", padx=16)
        txt = tk.Frame(topo, bg=AZUL_CLARO)
        txt.pack(side="left", fill="y", pady=14)
        tk.Label(txt, text="Robô de Portais da Transparência — Fiscalização", font=("Segoe UI", 17, "bold"),
                 fg=BRANCO, bg=AZUL_CLARO).pack(anchor="w")
        tk.Label(txt, text="Contratos, Ordens de Serviço e Empenhos de obras e serviços de Engenharia, Agronomia e Geociências — Municípios de MS",
                 font=("Segoe UI", 10), fg="#EAF2FB", bg=AZUL_CLARO).pack(anchor="w")
        faixa = tk.Frame(self, height=4, bg=DOURADO)
        faixa.pack(fill="x")
        tk.Frame(self, height=3, bg=VERDE).pack(fill="x")

    def _corpo(self):
        pan = self._pan = ttk.PanedWindow(self, orient="horizontal")
        pan.pack(fill="both", expand=True, padx=10, pady=(10, 4))
        esq = ttk.Frame(pan, width=420)
        dir_ = ttk.Frame(pan)
        pan.add(esq, weight=0)
        pan.add(dir_, weight=1)
        self._painel_selecao(esq)
        self._painel_direito(dir_)

    # ---------------------------------------------------------- seleção
    def _painel_selecao(self, pai):
        fa = ttk.LabelFrame(pai, text=" 1. Seleção por Área (Micro-região 2027) ", padding=8)
        fa.pack(fill="x")
        self.var_area = tk.StringVar()
        valores = [f"Área {a} — {info['responsavel']}" for a, info in AREAS_2027.items()]
        cb = ttk.Combobox(fa, textvariable=self.var_area, values=valores, state="readonly", width=44)
        cb.pack(fill="x")
        cb.bind("<<ComboboxSelected>>", lambda e: self._mostrar_area())
        self.lbl_area = ttk.Label(fa, text="Selecione uma área para ver os municípios.", style="Muted.TLabel",
                                  wraplength=390, justify="left")
        self.lbl_area.pack(fill="x", pady=(6, 6))
        bt = ttk.Frame(fa)
        bt.pack(fill="x")
        ttk.Button(bt, text="Carregar área (substituir)", command=lambda: self._aplicar_area(True)).pack(side="left")
        ttk.Button(bt, text="Adicionar à seleção", command=lambda: self._aplicar_area(False)).pack(side="left", padx=6)
        ttk.Button(bt, text="Remover área", command=self._remover_area).pack(side="left")

        fm = ttk.LabelFrame(pai, text=" 2. Seleção Individual / Múltipla ", padding=8)
        fm.pack(fill="both", expand=True, pady=(8, 0))
        busca = ttk.Frame(fm)
        busca.pack(fill="x")
        ttk.Label(busca, text="Pesquisar:").pack(side="left")
        self.var_busca_muni = tk.StringVar()
        self.var_busca_muni.trace_add("write", lambda *_: self._preencher_municipios())
        ttk.Entry(busca, textvariable=self.var_busca_muni).pack(side="left", fill="x", expand=True, padx=6)
        self.var_so_url = tk.BooleanVar(value=False)
        ttk.Checkbutton(busca, text="Só com URL", variable=self.var_so_url,
                        command=self._preencher_municipios).pack(side="left")

        tf = ttk.Frame(fm)
        tf.pack(fill="both", expand=True, pady=6)
        self.tv_muni = ttk.Treeview(tf, columns=("sel", "nome", "area", "url"), show="headings", selectmode="extended", height=8)
        for c, t, w, a in (("sel", "✓", 34, "center"), ("nome", "Município", 170, "w"), ("area", "Área", 50, "center"),
                           ("url", "Portal", 110, "w")):
            self.tv_muni.heading(c, text=t)
            self.tv_muni.column(c, width=w, anchor=a, stretch=(c == "nome"))
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.tv_muni.yview)
        self.tv_muni.configure(yscrollcommand=sb.set)
        self.tv_muni.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tv_muni.tag_configure("semurl", foreground="#A23B2A")
        self.tv_muni.bind("<Button-1>", self._clique_muni)
        self.tv_muni.bind("<space>", lambda e: self._alternar_itens(self.tv_muni.selection()))

        bts = ttk.Frame(fm)
        bts.pack(fill="x")
        ttk.Button(bts, text="Marcar visíveis", command=lambda: self._marcar_visiveis(True)).pack(side="left")
        ttk.Button(bts, text="Desmarcar visíveis", command=lambda: self._marcar_visiveis(False)).pack(side="left", padx=4)
        ttk.Button(bts, text="Todos da área", command=lambda: self._aplicar_area(False)).pack(side="left")
        ttk.Button(bts, text="Limpar", command=self._limpar_selecao).pack(side="left", padx=4)
        self.lbl_sel = ttk.Label(fm, text="", style="Resumo.TLabel")
        self.lbl_sel.pack(anchor="w", pady=(6, 0))

        fp = ttk.LabelFrame(pai, text=" 3. Parâmetros ", padding=8)
        fp.pack(fill="x", pady=(8, 0))
        ano = dt.date.today().year
        anos = [str(a) for a in range(ano, ano - 12, -1)]
        ttk.Label(fp, text="Exercício de").grid(row=0, column=0, sticky="w")
        self.var_ano_ini = tk.StringVar(value=str(ano - 1))
        ttk.Combobox(fp, textvariable=self.var_ano_ini, values=anos, width=6, state="readonly").grid(row=0, column=1, padx=4)
        ttk.Label(fp, text="até").grid(row=0, column=2)
        self.var_ano_fim = tk.StringVar(value=str(ano))
        ttk.Combobox(fp, textvariable=self.var_ano_fim, values=anos, width=6, state="readonly").grid(row=0, column=3, padx=4)
        ttk.Label(fp, text="Paralelos").grid(row=0, column=4, padx=(10, 2))
        self.var_paralelo = tk.IntVar(value=int(self.cfg.get("coleta", {}).get("municipios_em_paralelo", 4)))
        ttk.Spinbox(fp, from_=1, to=12, textvariable=self.var_paralelo, width=4).grid(row=0, column=5)
        self.var_os = tk.BooleanVar(value=True)
        self.var_emp = tk.BooleanVar(value=True)
        ttk.Checkbutton(fp, text="Buscar Ordens de Serviço", variable=self.var_os).grid(row=1, column=0, columnspan=3, sticky="w", pady=(6, 0))
        ttk.Checkbutton(fp, text="Buscar Empenhos", variable=self.var_emp).grid(row=1, column=3, columnspan=3, sticky="w", pady=(6, 0))
        rede = self.cfg.get("rede", {})
        ttk.Label(fp, text="Timeout (s)").grid(row=2, column=0, sticky="w", pady=(6, 0))
        self.var_timeout = tk.IntVar(value=int(rede.get("timeout_leitura", 45)))
        ttk.Spinbox(fp, from_=5, to=300, textvariable=self.var_timeout, width=6).grid(row=2, column=1, pady=(6, 0))
        ttk.Label(fp, text="Tentativas").grid(row=2, column=2, pady=(6, 0))
        self.var_tent = tk.IntVar(value=int(rede.get("tentativas", 3)))
        ttk.Spinbox(fp, from_=0, to=10, textvariable=self.var_tent, width=4).grid(row=2, column=3, pady=(6, 0))

    def _preencher_municipios(self):
        filtro = normalizar(self.var_busca_muni.get()) if hasattr(self, "var_busca_muni") else ""
        self.tv_muni.delete(*self.tv_muni.get_children())
        for m in self.catalogo.ordenados():
            if filtro and filtro not in normalizar(m.nome) and filtro != m.area:
                continue
            if self.var_so_url.get() and not m.tem_url:
                continue
            self.tv_muni.insert("", "end", iid=m.chave, values=(
                MARCADO if m.chave in self.selecionados else DESMARCADO, m.nome, m.area or "—",
                ("config" if m.origem_url == "config" else "cadastrado") if m.tem_url else "sem portal (PNCP)"),
                tags=() if m.tem_url else ("semurl",))
        self._atualizar_contagem()

    def _atualizar_contagem(self):
        sel = [self.catalogo.municipios[k] for k in self.selecionados]
        sem = sum(1 for m in sel if not m.tem_url)
        self.lbl_sel.configure(text=f"{len(sel)} município(s) selecionado(s)" + (f" — {sem} sem URL" if sem else ""))

    def _clique_muni(self, ev):
        if self.tv_muni.identify_region(ev.x, ev.y) != "cell":
            return
        item = self.tv_muni.identify_row(ev.y)
        if item and (self.tv_muni.identify_column(ev.x) == "#1"):
            self._alternar_itens([item])
            return "break"

    def _alternar_itens(self, itens):
        for k in itens:
            if k in self.selecionados:
                self.selecionados.discard(k)
            else:
                self.selecionados.add(k)
            self.tv_muni.set(k, "sel", MARCADO if k in self.selecionados else DESMARCADO)
        self._atualizar_contagem()

    def _marcar_visiveis(self, marcar: bool):
        for k in self.tv_muni.get_children():
            (self.selecionados.add if marcar else self.selecionados.discard)(k)
        self._preencher_municipios()

    def _limpar_selecao(self):
        self.selecionados.clear()
        self._preencher_municipios()

    def _area_atual(self) -> str:
        v = self.var_area.get()
        return v.split()[1] if v else ""

    def _mostrar_area(self):
        a = self._area_atual()
        if not a:
            return
        linhas = [descricao_area(a, self.catalogo)]
        sem = [m.nome for m in self.catalogo.por_area(a) if not m.tem_url]
        if sem:
            linhas.append("Sem portal cadastrado (contratos via PNCP): " + ", ".join(sem))
        self.lbl_area.configure(text="\n".join(linhas))

    def _aplicar_area(self, substituir: bool):
        a = self._area_atual()
        if not a:
            messagebox.showinfo(APP_NAME, "Escolha uma Área no campo 1.")
            return
        if substituir:
            self.selecionados.clear()
        for bruto in AREAS_2027[a]["municipios"]:
            m = self.catalogo.municipios.get(chave_municipio(bruto))
            if m:
                self.selecionados.add(m.chave)
                if not m.tem_url:
                    self.log(f"⚠ Área {a}: {m.nome} não possui URL de portal cadastrada — será listado em Ocorrências.")
        self._preencher_municipios()

    def _remover_area(self):
        a = self._area_atual()
        for m in self.catalogo.por_area(a):
            self.selecionados.discard(m.chave)
        self._preencher_municipios()

    # ---------------------------------------------------------- direita
    def _painel_direito(self, pai):
        acoes = ttk.Frame(pai)
        acoes.pack(fill="x")
        self.bt_pesq = ttk.Button(acoes, text="🔍  Pesquisar", style="Primary.TButton", command=self.pesquisar)
        self.bt_pesq.pack(side="left")
        self.bt_cancel = ttk.Button(acoes, text="Cancelar", style="Danger.TButton", command=self.cancelar, state="disabled")
        self.bt_cancel.pack(side="left", padx=6)
        self.bt_export = ttk.Button(acoes, text="💾  Salvar / Exportar .xlsx", style="Success.TButton",
                                    command=self.exportar, state="disabled")
        self.bt_export.pack(side="left")

        self.nb = ttk.Notebook(pai)
        self.nb.pack(fill="both", expand=True, pady=(8, 0))
        self._aba_resultados()
        self._aba_andamento()
        self._aba_log()
        self._aba_palavras()
        self._aba_diagnostico()

    def _tree(self, pai, colunas, larguras=None):
        fr = ttk.Frame(pai)
        tv = ttk.Treeview(fr, columns=colunas, show="headings")
        for c in colunas:
            tv.heading(c, text=c, command=lambda c=c: self._ordenar(tv, c, False))
            tv.column(c, width=(larguras or {}).get(c, 120), anchor="w")
        sy = ttk.Scrollbar(fr, orient="vertical", command=tv.yview)
        sx = ttk.Scrollbar(fr, orient="horizontal", command=tv.xview)
        tv.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        tv.grid(row=0, column=0, sticky="nsew")
        sy.grid(row=0, column=1, sticky="ns")
        sx.grid(row=1, column=0, sticky="ew")
        fr.rowconfigure(0, weight=1)
        fr.columnconfigure(0, weight=1)
        tv.tag_configure("par", background="#F7F9FC")
        return fr, tv

    @staticmethod
    def _ordenar(tv, col, rev):
        dados = [(tv.set(k, col), k) for k in tv.get_children("")]
        dados.sort(key=lambda x: normalizar(x[0]), reverse=rev)
        for i, (_, k) in enumerate(dados):
            tv.move(k, "", i)
        tv.heading(col, command=lambda: App._ordenar(tv, col, not rev))

    def _aba_resultados(self):
        f = ttk.Frame(self.nb, padding=6)
        self.nb.add(f, text="Resultados")
        topo = ttk.Frame(f)
        topo.pack(fill="x")
        ttk.Label(topo, text="Filtrar:").pack(side="left")
        self.var_filtro = tk.StringVar()
        self.var_filtro.trace_add("write", lambda *_: self._renderizar_resultados())
        ttk.Entry(topo, textvariable=self.var_filtro, width=28).pack(side="left", padx=6)
        ttk.Label(topo, text="Município:").pack(side="left")
        self.var_filtro_muni = tk.StringVar(value="(todos)")
        self.cb_filtro_muni = ttk.Combobox(topo, textvariable=self.var_filtro_muni, values=["(todos)"], state="readonly", width=20)
        self.cb_filtro_muni.pack(side="left", padx=6)
        self.cb_filtro_muni.bind("<<ComboboxSelected>>", lambda e: self._renderizar_resultados())
        self.var_so_vinc = tk.BooleanVar(value=False)
        ttk.Checkbutton(topo, text="Só com OS/Empenho", variable=self.var_so_vinc,
                        command=self._renderizar_resultados).pack(side="left", padx=6)
        larg = {"Município": 130, "Área": 45, "Nº Contrato": 90, "Contratado": 200, "Objeto": 360, "Valor": 100,
                "Ordem de Serviço": 110, "Empenho": 110, "Link Contrato": 220, "Link Ordem de Serviço": 200, "Link Empenho": 200, "Observações": 420}
        fr, self.tv_res = self._tree(f, COLS_TELA, larg)
        fr.pack(fill="both", expand=True, pady=6)
        self.tv_res.bind("<Double-1>", self._abrir_link_resultado)
        self.tv_res.bind("<Button-3>", self._menu_resultado)
        self.lbl_resumo = ttk.Label(f, text="Nenhuma pesquisa realizada.", style="Resumo.TLabel", wraplength=760, justify="left")
        self.lbl_resumo.pack(anchor="w")
        ttk.Label(f, text="Duplo clique abre o link do contrato; botão direito permite escolher Contrato, OS ou Empenho.",
                  style="Muted.TLabel").pack(anchor="w")

    def _aba_andamento(self):
        f = ttk.Frame(self.nb, padding=6)
        self.nb.add(f, text="Andamento por município")
        cols = ["Município", "Área", "Situação", "Perfil", "Contratos", "c/ OS", "c/ Empenho", "Mensagem"]
        fr, self.tv_status = self._tree(f, cols, {"Município": 160, "Área": 50, "Situação": 150, "Perfil": 110,
                                                  "Contratos": 80, "c/ OS": 60, "c/ Empenho": 80, "Mensagem": 420})
        fr.pack(fill="both", expand=True)
        self.tv_status.tag_configure("ok", foreground=VERDE)
        self.tv_status.tag_configure("erro", foreground="#A23B2A")
        self.tv_status.tag_configure("aviso", foreground="#8A6D0B")

    def _aba_log(self):
        f = ttk.Frame(self.nb, padding=6)
        self.nb.add(f, text="Log")
        self.txt_log = tk.Text(f, wrap="word", font=("Consolas", 9), bg="#0F1E2E", fg="#D8E3F0", insertbackground=BRANCO)
        sb = ttk.Scrollbar(f, command=self.txt_log.yview)
        self.txt_log.configure(yscrollcommand=sb.set, state="disabled")
        self.txt_log.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

    def _aba_palavras(self):
        f = ttk.Frame(self.nb, padding=8)
        self.nb.add(f, text="Palavras-chave")
        ttk.Label(f, text="Termos do filtro temático (um por linha). Contratos cujo objeto contenha ao menos um termo são considerados "
                          "Engenharia/Agronomia/Geociências. Acentos e maiúsculas são ignorados; termos com até 4 letras exigem palavra inteira.",
                  style="Muted.TLabel", wraplength=880, justify="left").pack(anchor="w")
        cols = ttk.Frame(f)
        cols.pack(fill="both", expand=True, pady=6)
        e = ttk.LabelFrame(cols, text=" Incluir (palavras-chave) ", padding=4)
        e.pack(side="left", fill="both", expand=True)
        self.txt_kw = tk.Text(e, wrap="word", font=("Segoe UI", 10), height=10)
        self.txt_kw.pack(fill="both", expand=True)
        d = ttk.LabelFrame(cols, text=" Excluir (termos que descartam o registro) ", padding=4)
        d.pack(side="left", fill="both", expand=True, padx=(8, 0))
        self.txt_ex = tk.Text(d, wrap="word", font=("Segoe UI", 10), height=10)
        self.txt_ex.pack(fill="both", expand=True)
        self._carregar_palavras()
        b = ttk.Frame(f)
        b.pack(fill="x")
        ttk.Button(b, text="Salvar no config_portais.json", command=self._salvar_palavras).pack(side="left")
        ttk.Button(b, text="Restaurar do arquivo", command=self._carregar_palavras).pack(side="left", padx=6)

    def _aba_diagnostico(self):
        f = ttk.Frame(self.nb, padding=8)
        self.nb.add(f, text="Diagnóstico")
        ttk.Label(f, text="Inspecione um portal (URL) ou um HTML salvo da tela do portal (Ctrl+S no navegador) para descobrir rotas, "
                          "campos, botões e colunas, e ajustar o config_portais.json sem recompilar.",
                  style="Muted.TLabel", wraplength=880, justify="left").pack(anchor="w")
        lin = ttk.Frame(f)
        lin.pack(fill="x", pady=6)
        ttk.Label(lin, text="URL:").pack(side="left")
        self.var_diag_url = tk.StringVar()
        ttk.Entry(lin, textvariable=self.var_diag_url).pack(side="left", fill="x", expand=True, padx=6)
        bts = ttk.Frame(f)
        bts.pack(fill="x", pady=(0, 6))
        ttk.Button(bts, text="Inspecionar URL", style="Primary.TButton", command=self._diag_url).pack(side="left")
        ttk.Button(bts, text="Usar município marcado", command=self._diag_preencher).pack(side="left", padx=6)
        ttk.Button(bts, text="Abrir HTML salvo da tela do portal…", command=self._diag_arquivo).pack(side="left")
        ttk.Button(bts, text="Salvar relatório", command=self._diag_salvar).pack(side="left", padx=6)
        self.txt_diag = tk.Text(f, wrap="none", font=("Consolas", 9))
        sy = ttk.Scrollbar(f, command=self.txt_diag.yview)
        self.txt_diag.configure(yscrollcommand=sy.set)
        self.txt_diag.pack(side="left", fill="both", expand=True)
        sy.pack(side="right", fill="y")

    def _rodape(self):
        r = ttk.Frame(self, padding=(10, 4, 10, 8))
        r.pack(fill="x", side="bottom", before=self._pan)
        self.pb = ttk.Progressbar(r, style="Ouro.Horizontal.TProgressbar", mode="determinate")
        self.pb.pack(fill="x")
        self.lbl_status = ttk.Label(r, text="Pronto.", style="Muted.TLabel")
        self.lbl_status.pack(anchor="w")

    # ---------------------------------------------------------- utilidades
    def log(self, msg: str):
        self.txt_log.configure(state="normal")
        self.txt_log.insert("end", f"{dt.datetime.now():%H:%M:%S}  {msg}\n")
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")

    def _palavras(self) -> tuple[list[str], list[str]]:
        kw = [x.strip() for x in self.txt_kw.get("1.0", "end").splitlines() if x.strip()]
        ex = [x.strip() for x in self.txt_ex.get("1.0", "end").splitlines() if x.strip()]
        return kw, ex

    def _carregar_palavras(self):
        self.txt_kw.delete("1.0", "end")
        self.txt_kw.insert("1.0", "\n".join(self.cfg.get("palavras_chave", [])))
        self.txt_ex.delete("1.0", "end")
        self.txt_ex.insert("1.0", "\n".join(self.cfg.get("termos_exclusao", [])))

    def _salvar_palavras(self):
        kw, ex = self._palavras()
        self.cfg["palavras_chave"], self.cfg["termos_exclusao"] = kw, ex
        try:
            caminho = salvar_config(self.cfg)
            self.log(f"Palavras-chave salvas em {caminho} ({len(kw)} termos).")
            messagebox.showinfo(APP_NAME, f"{len(kw)} palavras-chave salvas.")
        except OSError as e:
            messagebox.showerror(APP_NAME, f"Não foi possível salvar: {e}")

    def _abrir_arquivo_so(self, caminho: str):
        try:
            if sys.platform.startswith("win"):
                os.startfile(caminho)  # noqa: S606
            elif sys.platform == "darwin":
                subprocess.Popen(["open", caminho])
            else:
                subprocess.Popen(["xdg-open", caminho])
        except OSError as e:
            messagebox.showerror(APP_NAME, str(e))

    def _abrir_config(self):
        self._abrir_arquivo_so(config_path())

    def _recarregar_config(self):
        try:
            self.cfg = carregar_config()
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(APP_NAME, f"JSON inválido: {e}")
            return
        sel = set(self.selecionados)
        self.catalogo = construir_catalogo(self.cfg.get("urls_municipios", {}))
        self.selecionados = {k for k in sel if k in self.catalogo.municipios}
        self._carregar_palavras()
        self._preencher_municipios()
        self.log("Configuração recarregada.")

    def _importar_urls(self):
        caminho = filedialog.askopenfilename(title="Planilha de URLs (Município | URL)", filetypes=[("Excel", "*.xlsx")])
        if not caminho:
            return
        try:
            from openpyxl import load_workbook
            wb = load_workbook(caminho, read_only=True, data_only=True)
            novos = {}
            for row in wb.worksheets[0].iter_rows(values_only=True):
                if not row or len(row) < 2 or not row[0] or not row[1]:
                    continue
                nome, url = str(row[0]).strip(), str(row[1]).strip().rstrip("#")
                if url.lower().startswith("http"):
                    novos[nome] = url
        except Exception as e:  # noqa: BLE001
            messagebox.showerror(APP_NAME, f"Falha ao ler a planilha: {e}")
            return
        urls = {k: v for k, v in self.cfg.get("urls_municipios", {}).items() if not k.startswith("_")}
        urls.update(novos)
        self.cfg["urls_municipios"] = urls
        salvar_config(self.cfg)
        self._recarregar_config()
        self.log(f"{len(novos)} URL(s) importadas de {os.path.basename(caminho)} e salvas na configuração.")

    # ---------------------------------------------------------- pesquisa
    def pesquisar(self):
        if not self.selecionados:
            messagebox.showwarning(APP_NAME, "Selecione ao menos um município (por Área ou individualmente).")
            return
        a1, a2 = int(self.var_ano_ini.get()), int(self.var_ano_fim.get())
        if a1 > a2:
            a1, a2 = a2, a1
        kw, ex = self._palavras()
        if not kw:
            messagebox.showwarning(APP_NAME, "Informe ao menos uma palavra-chave.")
            return
        cfg = dict(self.cfg)
        cfg["rede"] = dict(cfg.get("rede", {}), timeout_leitura=self.var_timeout.get(), tentativas=self.var_tent.get())
        munis = sorted((self.catalogo.municipios[k] for k in self.selecionados), key=lambda m: (m.area or "99", normalizar(m.nome)))

        self.tv_res.delete(*self.tv_res.get_children())
        self.tv_status.delete(*self.tv_status.get_children())
        for m in munis:
            self.tv_status.insert("", "end", iid=m.chave, values=(m.nome, m.area, "Aguardando", "", "", "", "", m.url or "Sem portal — busca no PNCP"))
        self.linhas_tela = []
        self.pb.configure(maximum=len(munis), value=0)
        self.bt_pesq.configure(state="disabled")
        self.bt_cancel.configure(state="normal")
        self.bt_export.configure(state="disabled")
        self.nb.select(1)
        self.motor = MotorBusca(cfg, munis, list(range(a1, a2 + 1)), self.fila.put, kw, ex,
                                buscar_os=self.var_os.get(), buscar_empenhos=self.var_emp.get(), paralelos=self.var_paralelo.get())
        threading.Thread(target=self._rodar_motor, daemon=True).start()

    def _rodar_motor(self):
        try:
            self.resultado = self.motor.executar()
        except Exception as e:  # noqa: BLE001
            self.fila.put({"tipo": "log", "msg": f"Erro geral: {e}"})
            self.fila.put({"tipo": "fim", "cancelado": True})

    def cancelar(self):
        if self.motor:
            self.motor.cancelar()
            self.log("Cancelamento solicitado — aguardando requisições em andamento…")
            self.bt_cancel.configure(state="disabled")

    def _consumir_fila(self):
        try:
            for _ in range(300):
                ev = self.fila.get_nowait()
                self._tratar_evento(ev)
        except queue.Empty:
            pass
        self.after(120, self._consumir_fila)

    def _tratar_evento(self, ev: dict):
        t = ev["tipo"]
        if t == "log":
            self.log(ev["msg"])
        elif t == "status":
            k = chave_municipio(ev["municipio"])
            if self.tv_status.exists(k):
                sit = ev["situacao"]
                vals = list(self.tv_status.item(k, "values"))
                vals[2] = sit
                if "perfil" in ev:
                    vals[3] = ev["perfil"]
                if "contratos" in ev:
                    vals[4], vals[5], vals[6] = ev["contratos"], ev.get("os", ""), ev.get("empenhos", "")
                if ev.get("mensagem"):
                    vals[7] = ev["mensagem"]
                tag = "ok" if sit.startswith("Concluído") else "erro" if sit in ("Erro", "Inacessível") else "aviso" if sit in ("Sem URL", "Cancelado") else ""
                self.tv_status.item(k, values=vals, tags=(tag,) if tag else ())
            self.lbl_status.configure(text=f"{ev['municipio']}: {ev['situacao']}")
        elif t == "progresso":
            self.pb.configure(value=ev["feitos"])
            self.lbl_status.configure(text=f"{ev['feitos']}/{ev['total']} município(s) processado(s)")
        elif t == "resultados":
            self.linhas_tela.extend(ev["linhas"])
            self._atualizar_filtro_muni()
            self._renderizar_resultados()
        elif t == "fim":
            self.bt_pesq.configure(state="normal")
            self.bt_cancel.configure(state="disabled")
            if self.resultado:
                self.bt_export.configure(state="normal")
                self._renderizar_resultados()
            msg = "Pesquisa cancelada." if ev.get("cancelado") else "Pesquisa concluída."
            self.log(msg)
            self.lbl_status.configure(text=msg)
            if self.linhas_tela:
                self.nb.select(0)

    def _atualizar_filtro_muni(self):
        munis = sorted({r["Município"] for r in self.linhas_tela}, key=normalizar)
        self.cb_filtro_muni.configure(values=["(todos)"] + munis)

    def _linhas_filtradas(self) -> list[dict]:
        f = normalizar(self.var_filtro.get())
        mu = self.var_filtro_muni.get()
        saida = []
        for r in self.linhas_tela:
            if mu and mu != "(todos)" and r["Município"] != mu:
                continue
            if self.var_so_vinc.get() and not (r.get("Ordem de Serviço") or r.get("Empenho")):
                continue
            if f and f not in normalizar(" ".join(str(v) for v in r.values())):
                continue
            saida.append(r)
        return saida

    def _renderizar_resultados(self):
        self.tv_res.delete(*self.tv_res.get_children())
        linhas = self._linhas_filtradas()
        for i, r in enumerate(linhas):
            self.tv_res.insert("", "end", iid=str(i), values=[r.get(c, "") for c in COLS_TELA], tags=("par",) if i % 2 else ())
        self._linhas_render = linhas
        n = len(self.linhas_tela)
        resumo = self.resultado.resumo() if self.resultado else {}
        consult = resumo.get("Municípios consultados", len({r["Município"] for r in self.linhas_tela}))
        self.lbl_resumo.configure(text=(
            f"Municípios consultados: {consult}   |   Contratos encontrados: {n} (exibindo {len(linhas)})   |   "
            f"c/ Link Contrato: {sum(1 for r in self.linhas_tela if r.get('Link Contrato'))}   |   "
            f"c/ OS: {sum(1 for r in self.linhas_tela if r.get('Ordem de Serviço'))}   |   "
            f"c/ Empenho: {sum(1 for r in self.linhas_tela if r.get('Empenho'))}"))

    def _linha_sel(self) -> dict | None:
        sel = self.tv_res.selection()
        if not sel:
            return None
        return self._linhas_render[int(sel[0])]

    def _abrir_link_resultado(self, _ev=None, coluna="Link Contrato"):
        r = self._linha_sel()
        if r and r.get(coluna):
            webbrowser.open(r[coluna])

    def _menu_resultado(self, ev):
        item = self.tv_res.identify_row(ev.y)
        if not item:
            return
        self.tv_res.selection_set(item)
        r = self._linha_sel()
        menu = tk.Menu(self, tearoff=0)
        for col in ("Link Contrato", "Link Ordem de Serviço", "Link Empenho", "URL Portal Base"):
            menu.add_command(label=f"Abrir {col}", state="normal" if r.get(col) else "disabled",
                             command=lambda c=col: self._abrir_link_resultado(coluna=c))
        menu.add_separator()
        menu.add_command(label="Copiar objeto", command=lambda: (self.clipboard_clear(), self.clipboard_append(r.get("Objeto", ""))))
        menu.tk_popup(ev.x_root, ev.y_root)

    def exportar(self):
        if not self.resultado:
            return
        filtradas = self._linhas_filtradas()
        so_filtro = False
        if len(filtradas) != len(self.linhas_tela):
            so_filtro = messagebox.askyesno(APP_NAME, f"Há um filtro ativo ({len(filtradas)} de {len(self.linhas_tela)} linhas).\n"
                                                      "Exportar apenas as linhas filtradas?")
        nome = f"CREA-MS_Transparencia_{dt.datetime.now():%Y%m%d_%H%M}.xlsx"
        caminho = filedialog.asksaveasfilename(title="Salvar planilha", defaultextension=".xlsx", initialfile=nome,
                                               initialdir=app_dir(), filetypes=[("Planilha Excel", "*.xlsx")])
        if not caminho:
            return
        try:
            n_fichas = salvar_com_fichas(self.resultado, filtradas if so_filtro else None, caminho)
        except PermissionError:
            messagebox.showerror(APP_NAME, "Não foi possível salvar: o arquivo está aberto no Excel?")
            return
        self.log(f"Planilha salva: {caminho}" + (f" (+ {n_fichas} ficha(s) de empenho na pasta "
                 f"{os.path.splitext(os.path.basename(caminho))[0]}_fichas)" if n_fichas else ""))
        if messagebox.askyesno(APP_NAME, "Planilha salva com sucesso. Deseja abri-la agora?"):
            self._abrir_arquivo_so(caminho)

    # ---------------------------------------------------------- diagnóstico
    def _diag_preencher(self):
        for k in sorted(self.selecionados):
            m = self.catalogo.municipios[k]
            if m.tem_url:
                self.var_diag_url.set(m.url)
                return
        messagebox.showinfo(APP_NAME, "Marque um município com URL na lista à esquerda.")

    def _diag_escrever(self, txt: str):
        self.txt_diag.delete("1.0", "end")
        self.txt_diag.insert("1.0", txt)

    def _diag_url(self):
        url = self.var_diag_url.get().strip()
        if not url:
            return
        self._diag_escrever(f"Inspecionando {url} …")

        def tarefa():
            try:
                rel = inspecionar_url(url, self.cfg, lambda s: self.fila.put({"tipo": "log", "msg": s}), pasta_diagnostico())
            except Exception as e:  # noqa: BLE001
                rel = f"Falha ao acessar {url}:\n{e.__class__.__name__}: {e}"
            self.after(0, lambda: self._diag_escrever(rel))

        threading.Thread(target=tarefa, daemon=True).start()

    def _diag_arquivo(self):
        caminho = filedialog.askopenfilename(title="HTML salvo da tela do portal", filetypes=[("HTML", "*.html *.htm *.aspx"), ("Todos", "*.*")])
        if not caminho:
            return
        with open(caminho, "rb") as f:
            bruto = f.read()
        for enc in ("utf-8", "cp1252", "latin-1"):
            try:
                html = bruto.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        url = self.var_diag_url.get().strip() or ("file:///" + caminho.replace("\\", "/"))
        self._diag_escrever(inspecionar_html(html, url, self.cfg))

    def _diag_salvar(self):
        caminho = os.path.join(pasta_diagnostico(), f"relatorio_{dt.datetime.now():%Y%m%d_%H%M%S}.txt")
        with open(caminho, "w", encoding="utf-8") as f:
            f.write(self.txt_diag.get("1.0", "end"))
        self.log(f"Relatório de diagnóstico salvo em {caminho}")
        messagebox.showinfo(APP_NAME, f"Relatório salvo em:\n{caminho}")


def main():
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001
            pass
    App().mainloop()


if __name__ == "__main__":
    main()
