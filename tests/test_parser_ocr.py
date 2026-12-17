"""Testes do parser de OCR genérico.

O parser não conhece os códigos de antemão: agrupa os tokens em linhas
(Y), separa as colunas da página (X), detecta o cabeçalho de grades e lê
cada linha de preço pela posição. Validado em duas páginas renderizadas
como imagem: a p. 5 (duas tabelas em imagem) e a p. 4 (lista livre em
duas colunas — o caso mais difícil, que o parser antigo não cobria).
"""
import unittest
from pathlib import Path

from case_novo_ambiente.ingestao.leitor_ocr import ocr_imagem
from case_novo_ambiente.ingestao.leitor_pdf import ler_pdf, renderizar_pagina_png
from case_novo_ambiente.parsers.parser_ocr import (
    _detectar_colunas, _filtrar_metainfo, extrai_precos_ocr)

FIXTURE = Path(__file__).parent / 'fixtures' / 'Case_IA_Tabela_de_Precos_Exemplo.pdf'


def _tokens_da_pagina(indice):
    """Renderiza a página como imagem e roda o OCR. Devolve os tokens."""
    doc = ler_pdf(FIXTURE)
    png = renderizar_pagina_png(doc, indice, f'/tmp/teste-pagina-{indice + 1}.png')
    tokens, _metodo = ocr_imagem(png)
    return tokens or []


@unittest.skipUnless(FIXTURE.exists(), 'fixture PDF de exemplo não encontrada')
class TestParserOCRPagina5(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.linhas = extrai_precos_ocr(_tokens_da_pagina(4), pagina=5)

    def test_7_linhas(self):
        self.assertEqual(len(self.linhas), 7)

    def test_juc_01_cinco_grades(self):
        juc = [ln for ln in self.linhas if ln['codigo'] == 'JUC-01']
        self.assertEqual(len(juc), 5)
        precos = {ln['variacao']: ln['preco'] for ln in juc}
        self.assertAlmostEqual(precos['Grade 1'], 5290.0)
        self.assertAlmostEqual(precos['Grade 2'], 5640.0)
        self.assertAlmostEqual(precos['Grade 3'], 6180.0)
        self.assertIsNone(precos['Grade 4'])  # '—' no original
        self.assertAlmostEqual(precos['Couro'], 7350.0)
        self.assertEqual({ln['produto'] for ln in juc}, {'Poltrona Juçara'})
        self.assertEqual({ln['medidas'] for ln in juc}, {'80 x 85 x 90 cm'})

    def test_cal_01_dois_acabamentos(self):
        cal = [ln for ln in self.linhas if ln['codigo'] == 'CAL-01']
        self.assertEqual(len(cal), 2)
        precos = {ln['variacao']: ln['preco'] for ln in cal}
        self.assertAlmostEqual(precos['Freijó'], 3780.0)
        self.assertAlmostEqual(precos['Travertino'], 4250.0)
        self.assertEqual({ln['produto'] for ln in cal}, {'Mesa de centro Calcário'})

    def test_uma_coluna(self):
        tokens = _tokens_da_pagina(4)
        self.assertEqual(len(_detectar_colunas(_filtrar_metainfo(tokens))), 1)


@unittest.skipUnless(FIXTURE.exists(), 'fixture PDF de exemplo não encontrada')
class TestParserOCRPagina4(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.linhas = extrai_precos_ocr(_tokens_da_pagina(3), pagina=4)

    def test_23_linhas(self):
        # as mesmas 23 linhas da lista livre (texto), agora lidas por OCR
        self.assertEqual(len(self.linhas), 23)

    def test_todos_os_codigos(self):
        codigos = {ln['codigo'] for ln in self.linhas}
        self.assertEqual(codigos, {'BAS-180', 'BAS-220', 'QUA-45', 'ALE-65',
                                   'ALE-75', 'SAL-01', 'ARD-160'})

    def test_precos_por_produto(self):
        precos = {}
        for ln in self.linhas:
            if ln['preco'] is not None:
                precos.setdefault(ln['codigo'], []).append(ln['preco'])
        self.assertEqual(sorted(precos['BAS-180']), [6240.0, 6850.0, 7320.0])
        self.assertEqual(sorted(precos['BAS-220']), [7450.0, 8190.0, 8760.0])
        self.assertEqual(sorted(precos['QUA-45']), [2350.0, 2480.0, 2690.0])
        self.assertEqual(sorted(precos['ALE-75']), [1560.0, 1720.0])
        self.assertEqual(len(precos['SAL-01']), 6)

    def test_promocao_dois_precos_na_mesma_linha(self):
        # ALE-65 Freijó: o token traz 'R$ 1.650,00 R$ 1.390,00' — dois preços
        ale = [ln for ln in self.linhas if ln['codigo'] == 'ALE-65']
        self.assertEqual(len(ale), 3)
        self.assertEqual(sorted(ln['preco'] for ln in ale if ln['preco']),
                         [1390.0, 1480.0, 1650.0])
        self.assertTrue(any('dois preços' in f for ln in ale for f in ln['flags']))

    def test_sem_preco_em_branco(self):
        ard = [ln for ln in self.linhas if ln['codigo'] == 'ARD-160']
        self.assertEqual(len(ard), 3)
        sem = [ln for ln in ard if ln['preco'] is None]
        self.assertEqual(len(sem), 1)
        self.assertEqual(sem[0]['variacao'], 'Laca colorida')

    def test_preco_sem_centavos_normalizado(self):
        qua = [ln for ln in self.linhas
               if ln['codigo'] == 'QUA-45' and ln['variacao'] == 'Travertino']
        self.assertEqual(len(qua), 1)
        self.assertAlmostEqual(qua[0]['preco'], 2350.0)
        self.assertTrue(any('sem centavos' in f for f in qua[0]['flags']))

    def test_duas_colunas_detectadas(self):
        tokens = _tokens_da_pagina(3)
        self.assertEqual(len(_detectar_colunas(_filtrar_metainfo(tokens))), 2)

    def test_correcoes_nao_viram_linhas(self):
        # 'Correções desta edição' (CAM-01, QUA-45, ALE-65) é meta-informação
        self.assertFalse(any(ln['codigo'] == 'CAM-01' for ln in self.linhas))


class TestParserOCRSintetico(unittest.TestCase):
    def test_tokens_sem_x0_x1_funcionam(self):
        # compatibilidade: tokens antigos só têm x/y (centro)
        tokens = [
            {'text': 'Grade 1', 'x': 100, 'y': 10, 'conf': 0.9},
            {'text': 'Grade 2', 'x': 200, 'y': 10, 'conf': 0.9},
            {'text': 'TST-01', 'x': 20, 'y': 40, 'conf': 0.9},
            {'text': 'Produto Teste', 'x': 60, 'y': 40, 'conf': 0.9},
            {'text': '10,00', 'x': 100, 'y': 40, 'conf': 0.9},
            {'text': '20,00', 'x': 200, 'y': 40, 'conf': 0.9},
        ]
        linhas = extrai_precos_ocr(tokens, pagina=1)
        self.assertEqual(len(linhas), 2)
        self.assertEqual({ln['variacao'] for ln in linhas}, {'Grade 1', 'Grade 2'})
        self.assertEqual({ln['codigo'] for ln in linhas}, {'TST-01'})

    def test_sem_tokens_sem_linhas(self):
        self.assertEqual(extrai_precos_ocr([]), [])


if __name__ == '__main__':
    unittest.main()
