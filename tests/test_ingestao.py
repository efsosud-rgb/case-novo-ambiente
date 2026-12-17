"""Testes de ingestão: XLSX, CSV, DOCX e detecção de tipo.

A mesma tabela em XLSX e em CSV deve reproduzir as 105 linhas do PDF
(mesmos códigos, variações e preços). O DOCX é testado com uma tabela
pequena gerada no próprio teste.
"""
import csv
import tempfile
import unittest
from pathlib import Path

import docx

from case_novo_ambiente.ingestao import detectar_tipo, ler_arquivo
from case_novo_ambiente.pipeline import processar_arquivo

BASE = Path(__file__).parent.parent
XLSX = BASE / 'exemplos' / 'tabela_exemplo.xlsx'
CSV = BASE / 'exemplos' / 'tabela_exemplo.csv'
PDF = BASE / 'tests' / 'fixtures' / 'Case_IA_Tabela_de_Precos_Exemplo.pdf'


class TestDeteccao(unittest.TestCase):
    def test_pdf(self):
        self.assertEqual(detectar_tipo(PDF), 'pdf')

    def test_xlsx(self):
        self.assertEqual(detectar_tipo(XLSX), 'planilha')

    def test_csv(self):
        self.assertEqual(detectar_tipo(CSV), 'csv')

    def test_arquivo_inexistente(self):
        with self.assertRaises(FileNotFoundError):
            ler_arquivo(BASE / 'nao-existe.pdf')


@unittest.skipUnless(XLSX.exists() and CSV.exists(), 'exemplos não gerados')
class TestIngestaoTabela(unittest.TestCase):
    def test_xlsx_reproduz_105_linhas(self):
        tabela = processar_arquivo(XLSX)
        self.assertEqual(len(tabela.linhas), 105)
        self.assertEqual(tabela.n_produtos, 24)
        # os preços vêm junto, não só as contagens
        jat01 = [ln for ln in tabela.linhas
                 if ln.codigo == 'JAT-01' and ln.variacao.startswith('Grade 1')]
        self.assertEqual(len(jat01), 1)
        self.assertAlmostEqual(jat01[0].preco, 9870.0)
        self.assertEqual(jat01[0].medidas, '180 x 95 x 80 cm')

    def test_csv_reproduz_105_linhas(self):
        tabela = processar_arquivo(CSV)
        self.assertEqual(len(tabela.linhas), 105)
        self.assertEqual(tabela.n_produtos, 24)

    def test_xlsx_e_csv_iguais(self):
        t_xlsx = processar_arquivo(XLSX)
        t_csv = processar_arquivo(CSV)
        chaves_xlsx = [(ln.codigo, ln.variacao, ln.preco) for ln in t_xlsx.linhas]
        chaves_csv = [(ln.codigo, ln.variacao, ln.preco) for ln in t_csv.linhas]
        self.assertEqual(chaves_xlsx, chaves_csv)

    def test_preco_sem_centavos_no_csv(self):
        # QUA-45 Travertino: "R$ 2.350" no original -> 2350.0
        tabela = processar_arquivo(CSV)
        qua = [ln for ln in tabela.linhas
               if ln.codigo == 'QUA-45' and 'Travertino' in ln.variacao]
        self.assertEqual(len(qua), 1)
        self.assertAlmostEqual(qua[0].preco, 2350.0)


class TestDocx(unittest.TestCase):
    def test_docx_com_tabela(self):
        doc = docx.Document()
        tabela = doc.add_table(rows=1, cols=4)
        for cel, txt in zip(tabela.rows[0].cells,
                            ['Código', 'Produto', 'Variação', 'Preço']):
            cel.text = txt
        for codigo, produto, variacao, preco in [
                ('JAT-01', 'Sofá Jatobá', 'Grade 1 — Linho misto e algodão', '9870,00'),
                ('JAT-01', 'Sofá Jatobá', 'Grade 2 — Bouclé e chenille', '11200,00')]:
            celulas = tabela.add_row().cells
            for cel, txt in zip(celulas, [codigo, produto, variacao, preco]):
                cel.text = txt
        with tempfile.NamedTemporaryFile(suffix='.docx', delete=False) as f:
            caminho = Path(f.name)
        doc.save(str(caminho))
        try:
            resultado = processar_arquivo(caminho)
            self.assertEqual(len(resultado.linhas), 2)
            self.assertAlmostEqual(resultado.linhas[0].preco, 9870.0)
            self.assertEqual(resultado.linhas[0].codigo, 'JAT-01')
        finally:
            caminho.unlink(missing_ok=True)


if __name__ == '__main__':
    unittest.main()
