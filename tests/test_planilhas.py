"""Confere os dados embutidos em municipalities_data.py com as planilhas originais em dados/."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from openpyxl import load_workbook  # noqa: E402

from municipalities_data import AREAS_2027, URLS_PORTAIS, normalizar  # noqa: E402

DADOS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dados")


class TestPlanilhas(unittest.TestCase):
    def test_urls(self):
        ws = load_workbook(os.path.join(DADOS, "Robo_1_transp.xlsx"), read_only=True).worksheets[0]
        planilha = {normalizar(n): u.strip().rstrip("#") for n, u in list(ws.iter_rows(values_only=True))[1:] if n}
        self.assertEqual(planilha, {normalizar(n): u for n, u in URLS_PORTAIS.items()})

    def test_areas_2027(self):
        # aba "Programação Fiscalização", coluna 2027 = áreas confirmadas (dados/REGIOES_FISCALIZACAO_2027.jpg)
        ws = load_workbook(os.path.join(DADOS, "DIVISAO_MUNICIPIOS_2027_Sorteado.xlsx"), data_only=True)["Programação Fiscalização"]
        vistas, col = set(), None
        for r in ws.iter_rows(values_only=True):
            if r[4] == "N.":
                col = list(r).index(2027)
                continue
            if not isinstance(r[4], int):
                continue
            a = f"{r[4]:02d}"
            vistas.add(a)
            munis = sorted(normalizar(x) for x in re.split(r",\s*|\s+E\s+", r[5]) if x.strip())
            self.assertEqual(munis, sorted(normalizar(x) for x in AREAS_2027[a]["municipios"]), a)
            self.assertEqual(normalizar(r[col]), normalizar(AREAS_2027[a]["responsavel"]), a)
        self.assertEqual(vistas, set(AREAS_2027))


if __name__ == "__main__":
    unittest.main()
