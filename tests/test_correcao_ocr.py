"""Testes da correção pós-OCR: palavras lidas com erro de um caractere
são corrigidas contra o vocabulário; ambiguidade não é corrigida."""
import unittest
from pathlib import Path

from case_novo_ambiente.correcao_ocr import (
    _levenshtein, corrigir_palavra, corrigir_tokens, vocabulario_padrao)
from case_novo_ambiente.ingestao.leitor_ocr import ocr_imagem
from case_novo_ambiente.ingestao.leitor_pdf import (
    ler_pdf, renderizar_pagina_png)
from case_novo_ambiente.parsers.parser_ocr import extrai_precos_ocr

FIXTURE = Path(__file__).parent / 'fixtures' / 'Case_IA_Tabela_de_Precos_Exemplo.pdf'


def _tokens_da_pagina(indice):
    doc = ler_pdf(FIXTURE)
    png = renderizar_pagina_png(doc, indice, f'/tmp/teste-corr-pagina-{indice + 1}.png')
    tokens, _metodo = ocr_imagem(png)
    return tokens or []


class TestLevenshtein(unittest.TestCase):
    def test_iguais(self):
        self.assertEqual(_levenshtein('freijo', 'freijo', 2), 0)

    def test_um_caractere(self):
        self.assertEqual(_levenshtein('freij6', 'freijo', 2), 1)
        self.assertEqual(_levenshtein('m6veis', 'moveis', 2), 1)

    def test_corte(self):
        # distância real é 5; com limite 2, devolve > 2 sem calcular tudo
        self.assertGreater(_levenshtein('apartirde04', 'promocao', 2), 2)


class TestCorrigirPalavra(unittest.TestCase):
    def setUp(self):
        self.vocab = vocabulario_padrao()

    def test_digito_trocado_por_letra(self):
        # o caso real: 'Freij6' por 'Freijó' (6 por ó)
        nova, corrigiu = corrigir_palavra('Freij6', self.vocab)
        self.assertTrue(corrigiu)
        self.assertEqual(nova, 'Freijó')

    def test_digito_no_meio(self):
        nova, corrigiu = corrigir_palavra('M6veis', self.vocab)
        self.assertTrue(corrigiu)
        self.assertEqual(nova, 'Móveis')

    def test_acento_restaurado(self):
        # 'Jucara' é 'Juçara' sem acento: volta à grafia canônica
        nova, corrigiu = corrigir_palavra('Jucara', self.vocab)
        self.assertTrue(corrigiu)
        self.assertEqual(nova, 'Juçara')
        nova, corrigiu = corrigir_palavra('Calcario', self.vocab)
        self.assertEqual(nova, 'Calcário')

    def test_palavra_certa_nao_muda(self):
        for palavra in ['Freijó', 'Travertino', 'Grade', 'Couro', 'Mesa']:
            nova, corrigiu = corrigir_palavra(palavra, self.vocab)
            self.assertEqual(nova, palavra)
            self.assertFalse(corrigiu)

    def test_digito_final_significativo_nao_muda(self):
        # 'Grade1' não é erro: o dígito é o número da grade
        nova, corrigiu = corrigir_palavra('Grade1', self.vocab)
        self.assertEqual(nova, 'Grade1')
        self.assertFalse(corrigiu)

    def test_codigo_preco_e_medida_nao_mudam(self):
        for palavra in ['ALE-65', '1.650,00', '180x90cm']:
            nova, corrigiu = corrigir_palavra(palavra, self.vocab)
            self.assertEqual(nova, palavra)
            self.assertFalse(corrigiu)

    def test_palavra_certa_fora_do_vocabulario_nao_muda(self):
        # 'Marfim' não está no catálogo: sem candidato claro, não corrige
        nova, corrigiu = corrigir_palavra('Marfim', self.vocab)
        self.assertEqual(nova, 'Marfim')
        self.assertFalse(corrigiu)

    def test_palavra_certa_nao_vira_outra(self):
        # 'valor', 'linha' e 'pregos' são palavras certas: não podem virar
        # 'valer', 'Linho' e 'Preços' só porque estão a 1 edição de distância
        for palavra in ['valor', 'linha', 'pregos', 'valem']:
            nova, corrigiu = corrigir_palavra(palavra, self.vocab)
            self.assertEqual(nova, palavra)
            self.assertFalse(corrigiu)


class TestCorrigirTokens(unittest.TestCase):
    def test_corrige_sem_alterar_o_original(self):
        tokens = [{'text': 'Freij6*', 'x': 1, 'y': 2, 'conf': 0.9}]
        novos, correcoes = corrigir_tokens(tokens)
        self.assertEqual(tokens[0]['text'], 'Freij6*')
        self.assertEqual(novos[0]['text'], 'Freijó*')
        self.assertEqual(correcoes, [('Freij6', 'Freijó')])

    def test_sem_tokens_sem_correcao(self):
        self.assertEqual(corrigir_tokens([]), ([], []))


@unittest.skipUnless(FIXTURE.exists(), 'fixture PDF de exemplo não encontrada')
class TestCorrecaoPagina4(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tokens = _tokens_da_pagina(3)

    def test_freijo_sai_correto(self):
        # a p. 4 renderizada como imagem: 'Freij6' vira 'Freijó'
        linhas = extrai_precos_ocr(self.tokens, pagina=4)
        self.assertEqual(len(linhas), 23)
        variacoes = {ln['variacao'] for ln in linhas}
        self.assertIn('Freijó', variacoes)
        self.assertFalse(any('Freij6' in v for v in variacoes))

    def test_precos_inalterados(self):
        linhas = extrai_precos_ocr(self.tokens, pagina=4)
        precos = sorted(ln['preco'] for ln in linhas if ln['preco'])
        self.assertEqual(precos[0], 1390.0)
        self.assertEqual(precos[-1], 8760.0)


if __name__ == '__main__':
    unittest.main()
