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
from municipalities_data import AREAS_2027, Municipio, chave_municipio, construir_catalogo  # noqa: E402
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
        if "VersaoJson/Despesas" in u.path:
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
        assert dados.get("ctl00$cmbAno") == ["2025"], dados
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
        nums = {r["Nº Contrato"]: r for r in res.principais}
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
        self.assertTrue(any(o["Situação"] == "Sem URL" for o in res.ocorrencias))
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
