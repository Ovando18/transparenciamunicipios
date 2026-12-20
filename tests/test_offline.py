"""Testes offline: sobe um portal simulado no padrão SCPI/ASP.NET (formulário com
__VIEWSTATE, botão Consultar, GridView paginado via __doPostBack e rota JSON de
empenhos) e executa o motor completo + exportação .xlsx.

Executar:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from openpyxl import load_workbook  # noqa: E402

from excel_exporter import exportar_xlsx  # noqa: E402
from municipalities_data import AREAS_2027, Municipio, chave_municipio, construir_catalogo, normalizar  # noqa: E402
from scraper_engine import FiltroTematico, MotorBusca  # noqa: E402
from scrapers import inspecionar_html  # noqa: E402

CONTRATOS = [
    ("012/2025", "CONSTRUTORA ALFA LTDA", "11.222.333/0001-44", "Contratação de empresa para pavimentação asfáltica e drenagem no Bairro Centro", "R$ 1.250.000,00"),
    ("013/2025", "PAPELARIA BETA", "22.333.444/0001-55", "Aquisição de material de expediente", "R$ 12.000,00"),
    ("014/2025", "ENGEPROJ LTDA", "33.444.555/0001-66", "Reforma e ampliação da Escola Municipal", "R$ 480.000,00"),
    ("015/2025", "AGRO TEC", "44.555.666/0001-77", "Serviços de georreferenciamento de imóveis rurais", "R$ 90.000,00"),
    ("016/2025", "MERCADO GAMA", "55.666.777/0001-88", "Gêneros alimentícios para merenda — obras não", "R$ 50.000,00"),
]
EMPENHOS = [
    {"NumeroEmpenho": "1001", "DataEmpenho": "10/03/2025", "NomeFornecedor": "CONSTRUTORA ALFA LTDA", "CnpjCpf": "11222333000144",
     "ValorEmpenhado": "300000,00", "Historico": "Referente ao contrato nº 12/2025 - pavimentação", "LinkDocumento": "/transparencia/emp?id=1001"},
    {"NumeroEmpenho": "1002", "DataEmpenho": "11/03/2025", "NomeFornecedor": "ENGEPROJ LTDA", "CnpjCpf": "33.444.555/0001-66",
     "ValorEmpenhado": "100000,00", "Historico": "1ª medição", "LinkDocumento": "/transparencia/emp?id=1002"},
    {"NumeroEmpenho": "1003", "DataEmpenho": "12/03/2025", "NomeFornecedor": "OUTRO", "CnpjCpf": "99999999000199",
     "ValorEmpenhado": "5000,00", "Historico": "Laudo técnico de sondagem", "LinkDocumento": ""},
]

# Formato real da API "Dados Abertos" do SCPI/Fiorilli (VersaoJson)
SCPI_CONTRATOS = [   # campos como no portal real de Cassilândia
    {"CODIGO": "0021/25", "ANO": "2025", "CONTRATONUM": "000005", "ENTIDADE": "Prefeitura Municipal de Teste",
     "FORNECEDOR": "PAVIMENTA MS LTDA", "INSMF": "12.345.678/0001-90", "VALCON": "850000,00",
     "DTASSI": "01/02/2025 00:00:00", "VIGENI": "01/02/2025 00:00:00", "VIGENF": "31/12/2025 00:00:00",
     "OBJETO_COMPLETO": "RECAPEAMENTO ASFALTICO DE VIAS URBANAS, CONFORME PROJETO", "OBJETO": "RECAPEAMENTO ASF",
     "TIPOCOOBRA": "99"},
    {"CODIGO": "0022/25", "ANO": "2025", "CONTRATONUM": "000006", "ENTIDADE": "Prefeitura Municipal de Teste",
     "FORNECEDOR": "LIMPA TUDO", "VALCON": "100000,00", "OBJETO_COMPLETO": "SERVICOS DE LIMPEZA E CONSERVACAO",
     "OBJETO": "SERVICOS DE LIMPEZA", "TIPOCOOBRA": "99"},
    {"CODIGO": "0003/25", "ANO": "2025", "CONTRATONUM": "000001", "ENTIDADE": "Câmara Municipal de Teste",
     "FORNECEDOR": "CONSTRUTORA SUL", "VALCON": "180532,14", "DTASSI": "07/03/2025 00:00:00",
     "OBJETO_COMPLETO": "EXECUÇÃO DE SERVIÇOS COMUNS DE ENGENHARIA PARA REFORMA DO PRÉDIO DA CÂMARA",
     "OBJETO": "EXECUÇÃO DE SERV", "TIPOCOOBRA": "99"},
]
# Empenhos por entidade (Empresa). Como no portal real, a listagem consolidada dá erro 500,
# e a Prefeitura (2) também dá 500 no ano inteiro — só responde mês a mês.
SCPI_DESPESAS = {
    "1": [{"EMPRESA": "1", "CODIGO": "77", "TPEM": "OR", "DATAE": "08/03/2025", "NOMEFOR": "CONSTRUTORA SUL",
           "CPFFORMATADO": "11.111.111/0001-11", "EMPENHADO": "90.000,00", "PRODU": ""}],
    "2": [{"EMPRESA": "2", "CODIGO": "501", "TPEM": "GL", "DATAE": "05/03/2025", "NOMEFOR": "PAVIMENTA MS LTDA",
           "CPFFORMATADO": "12.345.678/0001-90", "EMPENHADO": "200.000,00", "PRODU": ""},
          {"EMPRESA": "2", "CODIGO": "502", "TPEM": "OR", "DATAE": "06/04/2025", "NOMEFOR": "PAVIMENTA MS LTDA",
           "CPFFORMATADO": "12.345.678/0001-90", "EMPENHADO": "15.000,00", "PRODU": ""},
          {"EMPRESA": "2", "CODIGO": "503", "TPEM": "OR", "DATAE": "09/03/2025", "NOMEFOR": "CONSTRUTORA SUL",
           "CPFFORMATADO": "11.111.111/0001-11", "EMPENHADO": "5.000,00", "PRODU": ""},
          {"EMPRESA": "2", "CODIGO": "504", "TPEM": "GL", "DATAE": "10/03/2025", "NOMEFOR": "DRENA OBRAS LTDA",
           "CPFFORMATADO": "22.222.222/0001-22", "EMPENHADO": "300.000,00", "PRODU": ""},
          {"EMPRESA": "2", "CODIGO": "505", "TPEM": "OR", "DATAE": "11/03/2025", "NOMEFOR": "OUTRA CONSTRUTORA",
           "CPFFORMATADO": "33.333.333/0001-33", "EMPENHADO": "1.000,00", "PRODU": "OBRA DE DRENAGEM"}],
}
# chave = (Empresa, nº empenho). 501 cita o CODIGO do contrato; 77 cita o CONTRATONUM.
SCPI_DETALHES = {("2", "501"): {"NUMCONTRATO": "0021/25", "HISTORICO": "1A MEDICAO DO RECAPEAMENTO", "NOMEEMPRESA": "Prefeitura Municipal de Teste"},
                 ("2", "502"): {"NUMCONTRATO": "0", "HISTORICO": "REAJUSTE"},
                 ("1", "77"): {"NUMCONTRATO": "000001", "HISTORICO": "1A MEDICAO REFORMA DA CAMARA"},
                 ("2", "503"): {"NUMCONTRATO": "", "HISTORICO": "MATERIAL DE LIMPEZA"},
                 # como no portal real: NUMCONTRATO vazio, nº em CONTRATONUMDETALHADO (0045 + 24)
                 ("2", "504"): {"NUMCONTRATO": "", "CONTRATONUMDETALHADO": "004524",
                                "HISTORICO": "2A MEDICAO DA DRENAGEM"},
                 # só o histórico cita o contrato (nº do CONTRATONUM, não o código do portal)
                 ("2", "505"): {"NUMCONTRATO": "", "HISTORICO": "Aditivo ref. Contrato n° 45/2024 - drenagem"}}
ERRO500 = object()
# Contratos do ano anterior: o de drenagem continua vigente em 2025; o de 2024 encerrado não entra
SCPI_CONTRATOS_2024 = [
    {"CODIGO": "0950/24", "ANO": "2024", "CONTRATONUM": "000045", "ENTIDADE": "Prefeitura Municipal de Teste",
     "FORNECEDOR": "DRENA OBRAS LTDA", "INSMF": "22.222.222/0001-22", "VALCON": "2000000,00",
     "DTASSI": "10/10/2024 00:00:00", "VIGENF": "10/10/2026 00:00:00",
     "OBJETO_COMPLETO": "OBRA DE DRENAGEM PLUVIAL DO BAIRRO NOVO", "OBJETO": "OBRA DE DRENAGEM", "TIPOCOOBRA": "99"},
    {"CODIGO": "0900/24", "ANO": "2024", "CONTRATONUM": "000040", "ENTIDADE": "Prefeitura Municipal de Teste",
     "FORNECEDOR": "ANTIGA LTDA", "VALCON": "1000,00", "VIGENF": "31/12/2024 00:00:00",
     "OBJETO_COMPLETO": "REFORMA DA PRAÇA (ENCERRADO)", "OBJETO": "REFORMA", "TIPOCOOBRA": "99"},
]


def _scpi_json(u, q):
    """Responde como o SCPI: sem ConectarExercicio a API devolve lista vazia."""
    lst = (q.get("Listagem") or [""])[0]
    if lst == "DefineExercicio":
        return []
    g = lambda k: (q.get(k) or [""])[0]  # noqa: E731
    if q.get("ConectarExercicio") == ["2024"] and lst == "Contratos" and g("MostraDadosConsolidado") == "True":
        return SCPI_CONTRATOS_2024
    if q.get("ConectarExercicio") != ["2025"]:
        return []
    if "LicitacoesEContratos" in u.path and lst == "Contratos":
        return SCPI_CONTRATOS if g("MostraDadosConsolidado") == "True" else []
    if "Despesas" in u.path and lst == "DespesasGerais":
        if g("MostraDadosConsolidado") == "True":
            return ERRO500
        emp, m1, m2 = g("Empresa"), int(g("MesInicialPeriodo") or 1), int(g("MesFinalPeriodo") or 12)
        if emp == "2" and (m1, m2) == (1, 12):
            return ERRO500
        return [d for d in SCPI_DESPESAS.get(emp, []) if m1 <= int(d["DATAE"][3:5]) <= m2]
    if "Despesas" in u.path and lst == "DetalhesEmpenhoPorNumeroEmpenho":
        k = (g("Empresa"), g("intNumeroEmpenho"))
        return [dict(CODIGO=k[1], **SCPI_DETALHES[k])] if k in SCPI_DETALHES else []
    return None


def _contratos_pagina(p: int) -> str:
    linhas = CONTRATOS[:3] if p == 1 else CONTRATOS[3:]
    trs = "".join(
        f"<tr><td><a href='DetalheContrato.aspx?id={n[:3]}'>{n}</a></td><td>{f}</td><td>{c}</td><td>{o}</td><td>{v}</td><td>31/12/2025</td></tr>"
        for n, f, c, o, v in linhas)
    pager = "<tr><td colspan='6'><a href=\"javascript:__doPostBack('ctl00$grdContratos','Page$2')\">2</a></td></tr>" if p == 1 else ""
    return (f"<table id='grdContratos'><tr><th>Nº Contrato</th><th>Contratado</th><th>CNPJ/CPF</th><th>Objeto</th>"
            f"<th>Valor Global</th><th>Vigência</th></tr>{trs}{pager}</table>")


def _form(conteudo: str) -> str:
    return ("<html><body><form method='post' action='Default.aspx?AcessoIndividual=lnkContratos'>"
            "<input type='hidden' name='__VIEWSTATE' value='abc'/><input type='hidden' name='__EVENTTARGET' value=''/>"
            "<input type='hidden' name='__EVENTARGUMENT' value=''/>"
            "<select name='ctl00$cmbAno'><option value='2024'>2024</option><option value='2025' selected>2025</option></select>"
            "<input type='submit' name='ctl00$btnConsultar' value='Consultar'/>"
            f"{conteudo}</form></body></html>")


ERRO_ASPNET = ("<html><body><h1>Erro de Servidor no Aplicativo '/Transparencia'.</h1>"
               "<h2><i>Erro no tempo de execução</i></h2></body></html>")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body: str, ctype="text/html; charset=utf-8", code=200):
        b = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if "lnkContratos" in self.path:
            self.send_header("Set-Cookie", "ASP.NET_SessionId=abc; path=/")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urlsplit(self.path)
        q = parse_qs(u.query)
        if u.path.startswith("/pncp/api/search"):
            g = lambda k: (q.get(k) or [""])[0]  # noqa: E731
            itens = []
            if normalizar(g("q")) == "CASSILANDIA" and g("pagina") == "1":
                itens = [
                    # o mesmo nº em outro município não pode ser usado
                    {"municipio_nome": "Rancho Alegre", "ano": "2025", "numero_contrato_empenho": "000005",
                     "fornecedor_ni": "12345678000190", "data_assinatura": "2025-02-01", "item_url": "/contratos/999/2025/1"},
                    {"municipio_nome": "Cassilândia", "ano": "2025", "numero_contrato_empenho": "000005",
                     "fornecedor_ni": "12345678000190", "data_assinatura": "2025-02-01",
                     "item_url": "/contratos/03342920000186/2025/7"},
                    {"municipio_nome": "Cassilândia", "ano": "2025", "numero_contrato_empenho": "000099",
                     "fornecedor_ni": "99999999000199", "data_assinatura": "2025-03-07", "item_url": "/contratos/x/2025/8"},
                ]
            if normalizar(g("q")) == "PAGINADO":
                if g("pagina") == "1":
                    return self._send("", code=502)                 # página que o PNCP não entrega
                if g("pagina") == "2":
                    itens = [{"municipio_nome": "Paginado", "ano": "2025", "numero_contrato_empenho": "7",
                              "fornecedor_ni": "1", "item_url": "/contratos/p/2025/7"}]
            if normalizar(g("q")) == "SEM URL" and g("pagina") == "1":
                base = {"municipio_nome": "Sem URL", "ano": "2025", "fornecedor_nome": "PAVIMENTA MS LTDA",
                        "fornecedor_ni": "12345678000190", "data_assinatura": "2025-04-02",
                        "data_fim_vigencia": "2026-04-02", "unidade_nome": "Prefeitura de Sem URL"}
                itens = [dict(base, numero_contrato_empenho="000012", valor_global=1250000.5, cancelado=False,
                              description="PAVIMENTAÇÃO ASFÁLTICA E DRENAGEM DE VIAS", item_url="/contratos/111/2025/3"),
                         dict(base, numero_contrato_empenho="000013", valor_global=10.0, cancelado=False,
                              description="SERVIÇOS DE LIMPEZA E CONSERVAÇÃO", item_url="/contratos/111/2025/4"),
                         dict(base, numero_contrato_empenho="000014", valor_global=10.0, cancelado=True,
                              description="REFORMA DA ESCOLA", item_url="/contratos/111/2025/5")]
            return self._send(json.dumps({"items": itens, "total": len(itens)}), "application/json")
        if u.path.startswith("/scpi2/"):
            if "VersaoJson" in u.path:
                dados = _scpi_json(u, q)
                return self._send(json.dumps(dados if dados is not None and dados is not ERRO500 else []),
                                  "application/json; charset=utf-8")
            return self._send("<html><body><h1>Bem-vindo</h1></body></html>")   # nenhuma assinatura
        if u.path.startswith("/vazio/"):
            if u.path.rstrip("/").endswith("transparencia"):
                return self._send("<html><body><h1>Portal em manutenção</h1></body></html>")
            return self._send("não encontrado", code=404)
        if u.path.startswith("/scpi/"):
            if "VersaoJson" in u.path:
                dados = _scpi_json(u, q)
                if dados is ERRO500:
                    return self._send(ERRO_ASPNET, code=500)
                if dados is not None:
                    return self._send(json.dumps(dados), "application/json; charset=utf-8")
                return self._send("não encontrado", code=404)
            if q.get("AcessoIndividual"):
                return self._send(ERRO_ASPNET, code=500)  # telas HTML exigem sessão
        if u.path.endswith("DetalheContrato.aspx"):
            # como nos portais SCPI: detalhe só funciona com a sessão criada pela listagem
            if "ASP.NET_SessionId=abc" in (self.headers.get("Cookie") or ""):
                return self._send("<html><h1>Contrato</h1></html>")
            return self._send(ERRO_ASPNET, code=500)
        if u.path.endswith(("/emp", "os.aspx")):
            return self._send("<html><h1>Detalhe</h1></html>")
        if u.path.endswith("/transparencia/") or u.path.endswith("Default.aspx") and not q:
            return self._send("<html><title>Portal da Transparência - Fiorilli SCPI</title><body>"
                              "<a href='Default.aspx?AcessoIndividual=lnkContratos'>Contratos</a>"
                              "<a href='Default.aspx?AcessoIndividual=lnkOrdensDeServico'>Ordens de Serviço</a></body></html>")
        if "VersaoJson/Despesas" in u.path and q.get("Listagem") == ["DespesasGerais"]:
            return self._send(json.dumps({"Dados": EMPENHOS}), "application/json")
        if q.get("AcessoIndividual") == ["lnkContratos"]:
            return self._send(_form(""))  # exige Consultar
        if q.get("AcessoIndividual") == ["lnkOrdensDeServico"]:
            return self._send("<table><tr><th>Nº OS</th><th>Data</th><th>Contrato</th><th>Fornecedor</th><th>Objeto</th></tr>"
                              "<tr><td><a href='os.aspx?id=7'>7/2025</a></td><td>01/04/2025</td><td>014/2025</td><td>ENGEPROJ LTDA</td>"
                              "<td>Início da reforma</td></tr></table>")
        return self._send("não encontrado", code=404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        dados = parse_qs(self.rfile.read(n).decode())
        pagina = 2 if dados.get("__EVENTARGUMENT") == ["Page$2"] else 1
        if dados.get("ctl00$cmbAno") != ["2025"]:      # outro exercício: listagem vazia
            return self._send(_form("<table id='grdContratos'><tr><th>Nº Contrato</th><th>Objeto</th></tr></table>"))
        return self._send(_form(_contratos_pagina(pagina)))


class TestMotor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.url = f"http://127.0.0.1:{cls.srv.server_port}/transparencia/"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        with open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "config_portais.json"), encoding="utf-8") as f:
            cls.cfg = json.load(f)
        cls.cfg["rede"].update(tentativas=0, pausa_entre_requisicoes=0, timeout_leitura=5)
        cls.cfg["pncp"].update(url_busca=f"http://127.0.0.1:{cls.srv.server_port}/pncp/api/search/",
                               url_app="https://pncp.gov.br/app", tentativas=1)
        # o JSON de contratos/OS não existe no mock -> deve cair nas rotas HTML

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def test_catalogo(self):
        cat = construir_catalogo()
        total_area = sum(len(a["municipios"]) for a in AREAS_2027.values())
        self.assertEqual(sum(1 for m in cat.municipios.values() if m.area), total_area)
        self.assertEqual(cat.obter("PARAISO DAS ÁGUAS").url, "http://170.81.37.97:8079/transparencia/")
        self.assertEqual(cat.obter("paraíso das aguas").area, "05")
        self.assertFalse(cat.obter("ANTONIO JOÃO").tem_url)
        fora = sorted(m.nome for m in cat.municipios.values() if m.tem_url and not m.area)
        self.assertEqual(fora, ["Paranaíba", "Três Lagoas"])  # têm URL, mas não constam nas 18 áreas
        self.assertTrue(any("sem URL" in a for a in cat.avisos))

    def test_filtro(self):
        f = FiltroTematico(["obra", "pavimentação", "reforma"], ["gêneros alimentícios"])
        self.assertEqual(f.termos("PAVIMENTACAO ASFALTICA"), ["pavimentação"])
        self.assertEqual(f.termos("Obrigação acessória"), [])
        self.assertEqual(f.termos("Gêneros alimentícios — obra"), [])

    def test_pesquisa_completa(self):
        eventos = []
        m = Municipio(chave=chave_municipio("Teste"), nome="Teste", area="99", responsavel="X", url=self.url)
        sem = Municipio(chave="SEM", nome="Sem URL", area="98")
        motor = MotorBusca(self.cfg, [m, sem], [2025], eventos.append, self.cfg["palavras_chave"], self.cfg["termos_exclusao"])
        res = motor.executar()
        nums = {r["Nº Contrato"]: r for r in res.principais if r["Município"] == "Teste"}
        self.assertEqual(set(nums), {"012/2025", "014/2025", "015/2025"}, [e for e in eventos if e["tipo"] == "log"])
        alfa = nums["012/2025"]
        self.assertEqual(alfa["Empenho"], "1001")
        self.assertIn("citado no histórico", alfa["Critério de Vínculo"])
        # o detalhe do contrato dá erro ASP.NET sem sessão -> trocado pela listagem, com observação
        self.assertTrue(alfa["Link Contrato"].endswith("Default.aspx?AcessoIndividual=lnkContratos"), alfa["Link Contrato"])
        self.assertIn("localize o nº 012/2025", alfa["Observações"])
        self.assertTrue(alfa["Link Empenho"].endswith("/transparencia/emp?id=1001"))
        eng = nums["014/2025"]
        self.assertEqual(eng["Ordem de Serviço"], "7/2025")
        self.assertTrue(eng["Link Ordem de Serviço"].endswith("os.aspx?id=7"))
        self.assertEqual(eng["Empenho"], "1002")
        self.assertIn("Mesmo fornecedor", eng["Critério de Vínculo"])
        self.assertTrue(any(e["Número"] == "1003" and "Sem contrato" in e["Critério de Vínculo"] for e in res.empenhos))
        # município sem portal: contratos de engenharia buscados no PNCP
        self.assertTrue(any(o["Situação"] == "Somente PNCP" for o in res.ocorrencias))
        pncp = [r for r in res.principais if r["Município"] == "Sem URL"]
        self.assertEqual(len(pncp), 1, pncp)                       # o de limpeza e o cancelado ficam de fora
        self.assertEqual(pncp[0]["Perfil do Portal"], "PNCP")
        self.assertEqual(pncp[0]["Link Contrato"], "https://pncp.gov.br/app/contratos/111/2025/3")
        self.assertEqual(pncp[0]["Nº Contrato"], "000012/2025")
        self.assertEqual(pncp[0]["CNPJ/CPF"], "12.345.678/0001-90")
        self.assertEqual(pncp[0]["Valor"], "1.250.000,50")
        self.assertIn("PNCP", pncp[0]["Observações"])
        self.assertEqual(eventos[-1]["tipo"], "fim")

        with tempfile.TemporaryDirectory() as d:
            caminho = exportar_xlsx(res, os.path.join(d, "saida.xlsx"))
            wb = load_workbook(caminho)
            self.assertEqual(wb.sheetnames[0], "Resumo")
            ws = wb["Contratos Engenharia"]
            cab = [c.value for c in ws[1]]
            for col in ("Município", "Área", "Nº Contrato", "Objeto", "Contratado", "Valor", "Link Contrato",
                        "Ordem de Serviço", "Link Ordem de Serviço", "Empenho", "Link Empenho", "URL Portal Base"):
                self.assertIn(col, cab)
            celula = ws.cell(row=2, column=cab.index("Link Contrato") + 1)
            self.assertIsNotNone(celula.hyperlink)
            self.assertEqual(ws.freeze_panes, "C2")

    def test_portal_scpi_api_json(self):
        """Portal SCPI real: contratos e empenhos pela API Dados Abertos, vínculo pelo NUMCONTRATO do detalhe."""
        url = self.url.replace("/transparencia/", "/scpi/transparencia/")
        m = Municipio(chave="CASSILANDIA", nome="Cassilândia", area="17", responsavel="JUAREZ", url=url)
        eventos = []
        res = MotorBusca(self.cfg, [m], [2025], eventos.append, self.cfg["palavras_chave"],
                         self.cfg["termos_exclusao"]).executar()
        logs = [e["msg"] for e in eventos if e["tipo"] == "log"]
        nums = {r["Nº Contrato"]: r for r in res.principais}
        self.assertEqual(set(nums), {"0021/25", "0003/25", "0950/24"}, logs)
        r21, cam = nums["0021/25"], nums["0003/25"]
        self.assertEqual(r21["Entidade"], "Prefeitura Municipal de Teste")
        self.assertEqual(cam["Entidade"], "Câmara Municipal de Teste")
        self.assertEqual(r21["CNPJ/CPF"], "12.345.678/0001-90")
        self.assertEqual(r21["Data"], "01/02/2025")
        self.assertEqual(r21["Vigência"], "31/12/2025")
        self.assertIn("CONFORME PROJETO", r21["Objeto"])          # usa OBJETO_COMPLETO
        self.assertEqual(r21["Empenho"], "501; 502")             # 501 pelo nº; 502 pelo fornecedor
        self.assertIn("Nº do contrato informado no registro", r21["Critério de Vínculo"])
        self.assertIn("intNumeroEmpenho=501", r21["Link Empenho"])
        self.assertIn("Empresa=2", r21["Link Empenho"])           # entidade do próprio empenho
        # contrato publicado no PNCP: link direto para a página dele
        self.assertEqual(r21["Link Contrato"], "https://pncp.gov.br/app/contratos/03342920000186/2025/7")
        self.assertIn("PNCP", r21["Observações"])
        # a Câmara não publicou no PNCP: continua com a listagem Dados Abertos
        self.assertIn("Listagem=Contratos", cam["Link Contrato"])
        self.assertIn('Ctrl+F e procure "0003/25"', cam["Observações"])
        # Câmara: vínculo pelo CONTRATONUM; o 503 (mesmo fornecedor, outra entidade) não entra
        self.assertEqual(cam["Empenho"], "77", logs)
        self.assertEqual(cam["Critério de Vínculo"], "Nº do contrato informado no registro")
        self.assertIn("Empresa=1", cam["Link Empenho"])
        det = {e["Número"]: e for e in res.empenhos}
        self.assertEqual(det["501"]["Histórico/Objeto"], "1A MEDICAO DO RECAPEAMENTO")
        self.assertTrue(any("mês a mês" in l for l in logs), logs)

        # contrato de 2024 ainda vigente entra; o encerrado não
        self.assertIn("0950/24", nums)
        self.assertNotIn("0900/24", nums)
        dren = nums["0950/24"]
        self.assertIn("ainda vigente em 2025", dren["Observações"])
        # 504 vinculado pelo CONTRATONUMDETALHADO (004524 = nº 45/2024 = CONTRATONUM 000045);
        # 505 pelo nº citado no histórico ("Contrato n° 45/2024")
        self.assertEqual(dren["Empenho"], "504; 505", logs)
        self.assertEqual(dren["Critério de Vínculo"], "Nº do contrato citado no histórico | Nº do contrato informado no registro")

        # Ficha do Empenho: planilha + fichas HTML num .zip, com link relativo na planilha
        import io, zipfile
        from openpyxl import load_workbook
        from fichas import pacote_zip
        z = zipfile.ZipFile(io.BytesIO(pacote_zip(res, None, "plan.xlsx")))
        nomes = z.namelist()
        ficha = next(n for n in nomes if "empenho_501" in n)
        html_501 = z.read(ficha).decode("utf-8")
        self.assertIn("1A MEDICAO DO RECAPEAMENTO", html_501)
        self.assertIn("Não substitui a nota de empenho", html_501)
        self.assertIn("intNumeroEmpenho=501", html_501)            # fonte oficial para conferência
        self.assertIn("fichas_empenho/index.html", nomes)
        wb = load_workbook(io.BytesIO(z.read("plan.xlsx")))
        ws = wb["Contratos Engenharia"]
        cab = [c.value for c in ws[1]]
        col = cab.index("Ficha do Empenho") + 1
        valores = {ws.cell(row=i, column=cab.index("Nº Contrato") + 1).value: ws.cell(row=i, column=col)
                   for i in range(2, ws.max_row + 1)}
        self.assertEqual(valores["0021/25"].value, ficha)
        self.assertTrue(valores["0021/25"].hyperlink.target.endswith(ficha))
        self.assertNotIn("_detalhe", [c.value for c in wb["Empenhos"][1]])
        self.assertFalse(any("Ficha do Empenho" in r and r["Ficha do Empenho"] for r in res.principais))  # original intacto

    def test_http_500_sem_repeticao(self):
        """Erro 500 da aplicação não deve ser repetido (custava ~9 s por requisição)."""
        import time
        from scrapers.base import Http
        h = Http(dict(self.cfg["rede"], tentativas=3, backoff=1.5, pausa_entre_requisicoes=0), lambda s: None)
        t = time.time()
        r = h.get(self.url.replace("/transparencia/", "/scpi/transparencia/Default.aspx?AcessoIndividual=lnkObras"))
        self.assertEqual(r.status_code, 500)
        self.assertLess(time.time() - t, 1.5)

    def test_detector_pela_api_scpi(self):
        """Página inicial sem assinatura, mas a API Dados Abertos responde: é SCPI."""
        from scrapers import Http, criar_scraper
        logs = []
        url = self.url.replace("/transparencia/", "/scpi2/transparencia/")
        sc = criar_scraper(url, self.cfg, Http(self.cfg["rede"], logs.append), logs.append)
        self.assertEqual(sc.nome_perfil, "fiorilli_scpi", logs)
        docs, _ = sc.coletar("contratos", 2025)
        self.assertEqual(len(docs), 3)

    def test_portal_sem_contratos_usa_pncp(self):
        m = Municipio(chave="SEM URL", nome="Sem URL", area="98",
                      url=self.url.replace("/transparencia/", "/vazio/transparencia/"))
        res = MotorBusca(self.cfg, [m], [2025], lambda e: None, self.cfg["palavras_chave"],
                         self.cfg["termos_exclusao"]).executar()
        self.assertEqual([r["Perfil do Portal"] for r in res.principais], ["PNCP"])
        self.assertIn("sem listagem de contratos", res.principais[0]["Observações"])

    def test_pncp_pula_pagina_que_falha(self):
        from scrapers.pncp import BuscaPncp
        logs = []
        b = BuscaPncp(dict(self.cfg["pncp"], tentativas=1), logs.append)
        itens = b.contratos("Paginado", [2025])
        self.assertEqual([x["item_url"] for x in itens], ["/contratos/p/2025/7"])
        self.assertIn("1 página(s) sem resposta", logs[-1])

    def test_diagnostico_rotas_por_entidade(self):
        """O Diagnóstico testa as rotas com os mesmos parâmetros do robô (antes dava KeyError 'mes_ini')."""
        from scrapers.inspector import _testar_rotas
        from scrapers import Http
        txt = _testar_rotas(self.url.replace("/transparencia/", "/scpi/transparencia/"), self.cfg,
                            Http(self.cfg["rede"], lambda s: None))
        self.assertNotIn("KeyError", txt)
        self.assertIn("empenhos", txt)
        self.assertIn(" ent.1] HTTP 200", txt)

    def test_verificador_links(self):
        from scrapers.links import VerificadorLinks
        v = VerificadorLinks(self.cfg["rede"], lambda s: None)
        self.assertFalse(v.abre(self.url + "DetalheContrato.aspx?id=012"))
        self.assertTrue(v.abre(self.url + "emp?id=1"))
        url, obs = v.escolher([(self.url + "DetalheContrato.aspx?id=1", ""), (self.url, "trocado")])
        self.assertEqual((url, obs), (self.url, "trocado"))

    def test_inspector(self):
        rel = inspecionar_html(_form(_contratos_pagina(1)), self.url, self.cfg)
        self.assertIn("ASP.NET WebForms (__VIEWSTATE): sim", rel)
        self.assertIn("numero→'Nº Contrato'", rel)


if __name__ == "__main__":
    unittest.main()
