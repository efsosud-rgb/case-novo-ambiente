"""Testes do pipeline completo no PDF de exemplo.

O PDF fictício "Oficina Modelo Móveis" (tabela nº 27) é o fixture do case:
o pipeline completo deve reproduzir 105 linhas de preço, 24 produtos e
9 exceções — os mesmos números do protótipo original.
"""
import os
import unittest
from pathlib import Path

from case_novo_ambiente.pipeline import processar_arquivo

FIXTURE = Path(__file__).parent / 'fixtures' / 'Case_IA_Tabela_de_Precos_Exemplo.pdf'


@unittest.skipUnless(FIXTURE.exists(), 'fixture PDF de exemplo não encontrada')
class TestPipelinePDF(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tabela = processar_arquivo(FIXTURE)

    def test_105_linhas(self):
        self.assertEqual(len(self.tabela.linhas), 105)

    def test_24_produtos(self):
        self.assertEqual(self.tabela.n_produtos, 24)

    def test_9_excecoes(self):
        self.assertEqual(len(self.tabela.excecoes), 9)

    def test_96_sem_ressalva_4_sem_preco(self):
        self.assertEqual(self.tabela.n_sem_ressalva, 96)
        self.assertEqual(self.tabela.n_sem_preco, 4)

    def test_grade_paginas_2_e_3(self):
        grade = [ln for ln in self.tabela.linhas
                 if 'grade' in ln.fonte.lower()]
        self.assertEqual(len(grade), 75)

    def test_lista_livre_pagina_4(self):
        lista = [ln for ln in self.tabela.linhas if 'Lista livre' in ln.fonte]
        self.assertEqual(len(lista), 23)

    def test_ocr_pagina_5(self):
        ocr = [ln for ln in self.tabela.linhas if 'OCR' in ln.fonte]
        self.assertEqual(len(ocr), 7)

    def test_produto_atravessa_pagina(self):
        # IPE-03/IPE-04 estão na p. 3; o nome "Sofá Ipê" vem da p. 2.
        nomes = {ln.produto for ln in self.tabela.linhas
                 if ln.codigo in ('IPE-03', 'IPE-04')}
        self.assertEqual(nomes, {'Sofá Ipê'})

    def test_promocao_duas_vigencias(self):
        ale = [ln for ln in self.tabela.linhas if ln.codigo == 'ALE-65']
        # Freijó aparece duas vezes (promoção + preço cheio) e há ainda
        # a variação "Preto fosco": 3 linhas, 2 variações distintas.
        self.assertEqual(len(ale), 3)
        self.assertEqual(len({ln.variacao for ln in ale}), 2)
        promo = [ln for ln in ale if ln.vigencia_ate == '31/01/2027']
        cheio = [ln for ln in ale if ln.vigencia_de == '01/02/2027']
        self.assertEqual(len(promo), 1)
        self.assertEqual(len(cheio), 1)
        self.assertAlmostEqual(promo[0].preco, 1390.0)
        self.assertAlmostEqual(cheio[0].preco, 1650.0)
        preto = [ln for ln in ale if ln.variacao == 'Preto fosco']
        self.assertEqual(len(preto), 1)
        self.assertAlmostEqual(preto[0].preco, 1480.0)

    def test_tipos_de_excecao(self):
        tipos = [e.tipo for e in self.tabela.excecoes]
        self.assertIn('Correção aplicada', tipos)
        self.assertIn('Descontinuação', tipos)
        self.assertIn('Preço pós-promoção confirmado', tipos)
        self.assertIn('Página em imagem (OCR)', tipos)
        self.assertIn('Preço suspeito (possível erro de digitação)', tipos)
        self.assertEqual(tipos.count('Sem preço'), 4)

    def test_resumo(self):
        resumo = self.tabela.resumo
        self.assertEqual(resumo['Linhas de preço geradas'], 105)
        self.assertEqual(resumo['Produtos distintos (códigos)'], 24)
        self.assertEqual(resumo['Exceções na aba Conferência'], 9)


if __name__ == '__main__':
    unittest.main()
