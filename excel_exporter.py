"""Exportação dos resultados para .xlsx (openpyxl) com hiperlinks nativos,
cabeçalho estilizado, largura automática, filtro e painel congelado."""
from __future__ import annotations

import datetime as dt

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from scraper_engine import COLUNAS_DETALHE, COLUNAS_OCORRENCIAS, COLUNAS_PRINCIPAIS, ResultadoBusca

AZUL = "003B71"
VERDE = "1E7B3C"
DOURADO = "C9A227"
CINZA = "F2F5F9"

COLUNAS_LINK = {"Link Contrato", "Link Ordem de Serviço", "Link Empenho", "Link", "URL Portal Base", "Ficha do Empenho"}
LARGURA_MAX = {"Objeto": 70, "Histórico/Objeto": 70, "Mensagem": 90, "Observações": 50, "Critério de Vínculo": 45}


def _valido(url: str) -> bool:
    # links web ou arquivos relativos à planilha (fichas de empenho, ex.: "pasta/arquivo.html")
    return isinstance(url, str) and (url.lower().startswith(("http://", "https://")) or url.lower().endswith(".html"))


def _aba(wb: Workbook, titulo: str, colunas: list[str], linhas: list[dict], cor: str, primeira: bool = False):
    ws = wb.active if primeira else wb.create_sheet()
    ws.title = titulo
    borda = Border(bottom=Side(style="thin", color="D0D7E2"))
    ws.append(colunas)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=cor)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 32

    fonte_link = Font(color="0563C1", underline="single")
    zebra = PatternFill("solid", fgColor=CINZA)
    for i, lin in enumerate(linhas, start=2):
        for j, col in enumerate(colunas, start=1):
            v = lin.get(col, "")
            cel = ws.cell(row=i, column=j, value=v if v != "" else None)
            cel.alignment = Alignment(vertical="top", wrap_text=col in LARGURA_MAX)
            cel.border = borda
            if i % 2 == 0:
                cel.fill = zebra
            if col in COLUNAS_LINK and _valido(v):
                cel.hyperlink = v
                cel.font = fonte_link  # URL visível (fácil de copiar) + hiperlink nativo do Excel

    for j, col in enumerate(colunas, start=1):
        maior = max([len(str(col))] + [len(str(l.get(col, "") or "")) for l in linhas[:2000]])
        limite = LARGURA_MAX.get(col, 60 if col in COLUNAS_LINK else 40)
        ws.column_dimensions[get_column_letter(j)].width = max(10, min(limite, maior + 2))
    ws.freeze_panes = "C2" if "Município" in colunas[:1] and len(colunas) > 2 else "A2"
    if linhas:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(colunas))}{len(linhas) + 1}"
    return ws


def exportar_xlsx(res: ResultadoBusca, caminho: str, linhas_principais: list[dict] | None = None,
                  empenhos: list[dict] | None = None) -> str:
    """Gera a planilha. `linhas_principais` permite exportar só o que está filtrado na tela."""
    wb = Workbook()
    principais = linhas_principais if linhas_principais is not None else res.principais
    _aba(wb, "Contratos Engenharia", COLUNAS_PRINCIPAIS, principais, "003B71", primeira=True)
    _aba(wb, "Ordens de Serviço", COLUNAS_DETALHE, res.ordens_servico, VERDE)
    _aba(wb, "Empenhos", COLUNAS_DETALHE, empenhos if empenhos is not None else res.empenhos, VERDE)
    _aba(wb, "Ocorrências", COLUNAS_OCORRENCIAS, res.ocorrencias, "8A6D0B")

    ws = wb.create_sheet("Resumo")
    ws["A1"] = "CREA-MS — Pesquisa em Portais da Transparência (Engenharia, Agronomia e Geociências)"
    ws["A1"].font = Font(bold=True, size=13, color=AZUL)
    ws["A2"] = f"Gerado em {dt.datetime.now():%d/%m/%Y %H:%M}"
    ws["A3"] = "Exercícios: " + ", ".join(map(str, res.parametros.get("anos", [])))
    linha = 5
    for k, v in res.resumo().items():
        ws.cell(row=linha, column=1, value=k).font = Font(bold=True)
        ws.cell(row=linha, column=2, value=v)
        linha += 1
    linha += 1
    ws.cell(row=linha, column=1, value="Palavras-chave utilizadas").font = Font(bold=True, color=VERDE)
    ws.cell(row=linha, column=2, value=", ".join(res.parametros.get("palavras", []))).alignment = Alignment(wrap_text=True)
    linha += 2
    ws.cell(row=linha, column=1, value="Nota").font = Font(bold=True, color="8A6D0B")
    ws.cell(row=linha, column=2, value=(
        "Vínculos com critério 'Mesmo fornecedor' são indícios e devem ser conferidos no portal. "
        "Links que apontam para a listagem indicam que o portal não expõe link direto do documento.")
    ).alignment = Alignment(wrap_text=True)
    ws.column_dimensions["A"].width = 42
    ws.column_dimensions["B"].width = 110
    wb.move_sheet("Resumo", offset=-(len(wb.sheetnames) - 1))
    wb.active = 1

    wb.save(caminho)
    return caminho
