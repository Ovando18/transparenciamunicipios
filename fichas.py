"""Ficha do Empenho em HTML (imprimível / "Salvar como PDF" no navegador).

Os portais SCPI não oferecem link público para a nota de empenho oficial: a tela da
nota só abre dentro da navegação do portal. A ficha reúne, em formato de documento,
os dados OFICIAIS que o próprio portal publica na API Dados Abertos (detalhe do
empenho), com o link da fonte para conferência. Ela não substitui a nota oficial.
"""
from __future__ import annotations

import datetime as dt
import html
import io
import re
import zipfile

from municipalities_data import normalizar

# (título da seção, [(campo do JSON, rótulo)])
SECOES = [
    ("Identificação", [("NEMPG", "Nº do empenho (geral)"), ("TPEM", "Tipo"), ("DATAE", "Data de emissão"),
                       ("ANO", "Exercício"), ("PKEMP", "Código interno"), ("FICHA", "Ficha orçamentária")]),
    ("Credor", [("NOME", "Nome / Razão social"), ("NOMEFOR", "Nome / Razão social"), ("INSMF", "CNPJ/CPF"),
                ("CPFFORMATADO", "CNPJ/CPF")]),
    ("Valores", [("EMPENHADO", "Valor empenhado"), ("LIQUIDADO", "Valor liquidado"), ("PAGO", "Valor pago")]),
    ("Licitação e contrato", [("LICIT", "Modalidade"), ("NUMLIC", "Nº da licitação"), ("PROCLIC", "Processo licitatório"),
                              ("PROC", "Processo"), ("NUMCONTRATO", "Contrato (código no portal)"),
                              ("CONTRATONUMDETALHADO", "Contrato (nº detalhado)"), ("VIGENI", "Vigência — início"),
                              ("VIGENF", "Vigência — fim"), ("CONTRATOVENCIMENTOATUAL", "Vencimento atual do contrato"),
                              ("TERMO", "Termo aditivo"), ("NUMCONV", "Convênio"), ("ANOCONVENIO", "Ano do convênio")]),
    ("Classificação da despesa", [("PODER", "Poder"), ("ORGAO", "Órgão"), ("UNIDADE", "Unidade"), ("FUNCAO", "Função"),
                                  ("SUBFUNCAO", "Subfunção"), ("PROGRAMA", "Programa"),
                                  ("PROJETOATIVIDADE", "Projeto/Atividade"), ("NATUREZA", "Natureza da despesa"),
                                  ("CATEGORIAECONOMICA", "Categoria econômica"), ("GRUPONATUREZA", "Grupo"),
                                  ("MODALIDADEAPLICACAO", "Modalidade de aplicação"), ("ELEMENTO", "Elemento"),
                                  ("DESDOBRO", "Desdobramento"), ("FONGRUPO", "Fonte (grupo)"),
                                  ("FONCODIGO", "Fonte (código)"), ("FONTE_STN", "Fonte STN"), ("VINCULO", "Vínculo")]),
]
VALORES = {"EMPENHADO", "LIQUIDADO", "PAGO"}

CSS = """
body{font-family:Segoe UI,Arial,sans-serif;color:#1d2733;max-width:900px;margin:24px auto;padding:0 16px}
header{border-bottom:4px solid #003B71;padding-bottom:8px;margin-bottom:12px}
h1{font-size:20px;color:#003B71;margin:0}h2{font-size:15px;color:#fff;background:#003B71;padding:5px 8px;margin:18px 0 0}
.sub{color:#555;font-size:13px;margin-top:4px}.aviso{background:#FFF8E1;border-left:4px solid #C9A227;padding:8px 10px;
font-size:12.5px;margin:10px 0;overflow-wrap:anywhere}table{border-collapse:collapse;width:100%;font-size:13.5px}
td{border-bottom:1px solid #dde3ea;padding:5px 8px;vertical-align:top}td.k{width:34%;color:#44515f;background:#f4f7fa}
.hist{white-space:pre-wrap;border:1px solid #dde3ea;padding:8px;font-size:13.5px}
.valor{font-weight:600}a{color:#0563C1}button{margin:8px 0;padding:6px 14px}
@media print{button{display:none}body{margin:0}h2{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
"""


def _data(v: str) -> str:
    return re.sub(r"\s+00:00(:00)?$", "", v or "")


def _moeda(v: str) -> str:
    t = (v or "").strip()
    if not t:
        return ""
    try:
        n = float(t.replace(".", "").replace(",", ".")) if "," in t else float(t)
    except ValueError:
        return t
    return "R$ " + f"{n:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def nome_ficha(lin: dict) -> str:
    base = "_".join(x for x in (lin.get("Município", ""), lin.get("_ano", ""),
                                 f"empenho_{lin.get('Número', '')}", lin.get("_tipo_empenho", "")) if x)
    base = re.sub(r"[^A-Za-z0-9_]+", "_", normalizar(base).lower()).strip("_")
    return base + ".html"


def ficha_html(lin: dict) -> str:
    det = dict(lin.get("_detalhe") or {})
    e = html.escape
    num = lin.get("Número", "")
    titulo = f"Empenho nº {num}" + (f"/{lin['_ano']}" if lin.get("_ano") else "")
    linhas_html = []
    usados = set()
    for secao, campos in SECOES:
        tr = []
        vistos_rot = set()
        for k, rot in campos:
            v = det.get(k, "")
            usados.add(k)
            if not v or rot in vistos_rot:
                continue
            vistos_rot.add(rot)
            v = _moeda(v) if k in VALORES else _data(v)
            cls = " class='valor'" if k in VALORES else ""
            tr.append(f"<tr><td class='k'>{e(rot)}</td><td{cls}>{e(v)}</td></tr>")
        if secao == "Identificação":
            tr.insert(0, f"<tr><td class='k'>Entidade</td><td>{e(lin.get('Entidade', '') or '—')}</td></tr>")
            tr.insert(0, f"<tr><td class='k'>Nº do empenho (portal)</td><td>{e(num)}</td></tr>")
        if secao == "Licitação e contrato" and lin.get("Nº Contrato Vinculado"):
            tr.insert(0, f"<tr><td class='k'>Contrato vinculado pelo robô</td><td>{e(lin['Nº Contrato Vinculado'])} "
                         f"<small>({e(lin.get('Critério de Vínculo', '').split(' | ')[0])})</small></td></tr>")
        if tr:
            linhas_html.append(f"<h2>{e(secao)}</h2><table>{''.join(tr)}</table>")
    hist = det.get("HISTORICO") or lin.get("Histórico/Objeto", "")
    usados.add("HISTORICO")
    if hist:
        linhas_html.append(f"<h2>Histórico</h2><div class='hist'>{e(hist)}</div>")
    outros = [(k, v) for k, v in det.items() if k not in usados and v]
    if outros:
        linhas_html.append("<h2>Demais campos publicados</h2><table>" + "".join(
            f"<tr><td class='k'>{e(k)}</td><td>{e(_data(v))}</td></tr>" for k, v in outros) + "</table>")
    if not det:
        linhas_html.append("<h2>Dados do empenho</h2><table>" + "".join(
            f"<tr><td class='k'>{e(k)}</td><td>{e(str(lin.get(k, '')))}</td></tr>"
            for k in ("Data", "Fornecedor", "CNPJ/CPF", "Valor", "Histórico/Objeto") if lin.get(k)) + "</table>"
            "<p class='sub'>O detalhe oficial deste empenho não foi obtido nesta pesquisa.</p>")
    fonte = lin.get("_fonte") or lin.get("Link", "")
    return f"""<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">
<title>{e(titulo)} — {e(lin.get('Município', ''))}</title><style>{CSS}</style></head><body>
<header><h1>Ficha do Empenho — {e(lin.get('Município', ''))}/MS</h1>
<div class="sub">{e(titulo)} · {e(lin.get('Entidade', '') or '')}</div></header>
<div class="aviso">Dados oficiais publicados pelo Portal da Transparência do município (API Dados Abertos), organizados
em ficha pelo Robô Transparência CREA-MS em {dt.datetime.now():%d/%m/%Y %H:%M}. <b>Não substitui a nota de empenho
oficial.</b> Fonte: <a href="{e(fonte)}">{e(fonte)}</a></div>
<button onclick="window.print()">Imprimir / Salvar como PDF</button>
{''.join(linhas_html)}
</body></html>"""


def preparar_fichas(res, linhas_principais: list[dict] | None = None,
                    pasta: str = "fichas_empenho") -> tuple[dict[str, str], list[dict], list[dict]]:
    """Gera as fichas dos empenhos vinculados. Retorna ({caminho: html}, principais, empenhos),
    com cópias das linhas em que a coluna "Ficha do Empenho" aponta para o arquivo
    (caminho relativo à planilha). As linhas originais não são alteradas."""
    arquivos: dict[str, str] = {}
    por_contrato: dict[tuple, str] = {}
    empenhos = []
    for lin in res.empenhos:
        lin = dict(lin)
        if lin.get("Nº Contrato Vinculado") or lin.get("_detalhe"):
            caminho = f"{pasta}/{nome_ficha(lin)}"
            arquivos[caminho] = ficha_html(lin)
            lin["Ficha do Empenho"] = caminho
            chave = (lin.get("Município"), lin.get("Entidade") or "", lin.get("Nº Contrato Vinculado"))
            por_contrato.setdefault(chave, caminho)
        empenhos.append(lin)
    principais = []
    for lin in (linhas_principais if linhas_principais is not None else res.principais):
        lin = dict(lin)
        chave = (lin.get("Município"), lin.get("Entidade") or "", lin.get("Nº Contrato"))
        if chave in por_contrato:
            lin["Ficha do Empenho"] = por_contrato[chave]
        principais.append(lin)
    if arquivos:
        itens = "".join(f"<li><a href='{html.escape(c.split('/', 1)[1])}'>{html.escape(c.split('/', 1)[1])}</a></li>"
                        for c in sorted(arquivos))
        arquivos[f"{pasta}/index.html"] = (f"<!DOCTYPE html><html lang='pt-BR'><head><meta charset='utf-8'>"
                                           f"<title>Fichas de empenho</title><style>{CSS}</style></head><body>"
                                           f"<h1>Fichas de empenho ({len(arquivos)})</h1><ul>{itens}</ul></body></html>")
    return arquivos, principais, empenhos


def pacote_zip(res, linhas_principais: list[dict] | None, nome_xlsx: str) -> bytes:
    """Planilha + fichas num .zip (os links da coluna "Ficha do Empenho" funcionam
    depois de extrair o .zip, com a planilha e a pasta lado a lado)."""
    from excel_exporter import exportar_xlsx
    arquivos, principais, empenhos = preparar_fichas(res, linhas_principais)
    buf_x = io.BytesIO()
    exportar_xlsx(res, buf_x, principais, empenhos=empenhos)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(nome_xlsx, buf_x.getvalue())
        for caminho, conteudo in arquivos.items():
            z.writestr(caminho, conteudo)
    return buf.getvalue()


def salvar_com_fichas(res, linhas_principais: list[dict] | None, caminho_xlsx: str) -> int:
    """Versão desktop: salva a planilha e a pasta "<nome>_fichas" ao lado dela."""
    import os
    from excel_exporter import exportar_xlsx
    pasta = os.path.splitext(os.path.basename(caminho_xlsx))[0] + "_fichas"
    arquivos, principais, empenhos = preparar_fichas(res, linhas_principais, pasta)
    base = os.path.dirname(os.path.abspath(caminho_xlsx))
    for rel, conteudo in arquivos.items():
        destino = os.path.join(base, *rel.split("/"))
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        with open(destino, "w", encoding="utf-8") as f:
            f.write(conteudo)
    exportar_xlsx(res, caminho_xlsx, principais, empenhos=empenhos)
    return len(arquivos) - (1 if arquivos else 0)
