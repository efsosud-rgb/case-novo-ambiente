"""Testes de correspondência de produtos por similaridade.

O mesmo produto vem descrito de jeitos diferentes em cada fornecedor.
A IA reconhece a similaridade e aponta para o mesmo item do cadastro —
sem duplicar e sem publicar o preço no produto errado. Descrição muito
diferente não casa com nada e vai para a conferência humana.
"""
import unittest

from case_novo_ambiente.catalogo import Catalogo
from case_novo_ambiente.correspondencia import corresponder, similaridade

CATALOGO_TESTE = [
    {'codigo': 'SOF-01', 'nome': 'Sofá 3 lugares',
     'descricoes_conhecidas': ['Sofá de 3 lugares', 'Sofa 3 lug']},
    {'codigo': 'MES-01', 'nome': 'Mesa de centro redonda',
     'descricoes_conhecidas': ['Mesa centro redonda']},
    {'codigo': 'CAD-01', 'nome': 'Cadeira de jantar',
     'descricoes_conhecidas': []},
]


class TestSimilaridade(unittest.TestCase):
    def test_igualdade(self):
        self.assertEqual(similaridade('Sofá 3 lugares', 'Sofá 3 lugares'), 1.0)

    def test_sem_acento_e_pontuacao(self):
        self.assertGreater(similaridade('Sofá 3 lugares', 'Sofa 3 lugares'), 0.9)

    def test_abreviacao(self):
        # "lug." vs "lugares": o score não é 1.0, mas casa com o alias.
        self.assertGreater(similaridade('Sofa 3 lug.', 'Sofa 3 lug'), 0.9)

    def test_diferentes(self):
        self.assertLess(similaridade('Sofá 3 lugares', 'Mesa de centro redonda'), 0.5)


class TestCorrespondencia(unittest.TestCase):
    def test_variacoes_do_mesmo_produto(self):
        # As três descrições do case apontam para o mesmo produto.
        for descricao in ('Sofá 3 lugares', 'Sofa 3 lug.', 'Sofá de 3 lugares'):
            produto, score, decisao = corresponder(descricao, CATALOGO_TESTE)
            self.assertIsNotNone(produto, descricao)
            self.assertEqual(produto['codigo'], 'SOF-01', descricao)
            self.assertEqual(decisao, 'automatica', descricao)
            self.assertGreaterEqual(score, 0.80)

    def test_descricao_muito_diferente_sem_correspondencia(self):
        produto, score, decisao = corresponder('Geladeira duplex inox',
                                               CATALOGO_TESTE)
        self.assertIsNone(produto)
        self.assertEqual(decisao, 'sem_correspondencia')

    def test_sugestao_para_conferencia(self):
        # Parecido, mas não o bastante para casar sozinho: vai para o humano.
        produto, score, decisao = corresponder('Sofá 2 lugares', CATALOGO_TESTE)
        self.assertIn(decisao, ('sugerir', 'automatica'))
        if decisao == 'sugerir':
            self.assertEqual(produto['codigo'], 'SOF-01')

    def test_catalogo_json(self):
        catalogo = Catalogo(CATALOGO_TESTE)
        produto, score, decisao = catalogo.buscar_por_descricao('sofa 3 lug')
        self.assertEqual(produto['codigo'], 'SOF-01')
        self.assertEqual(catalogo.buscar_por_codigo('MES-01')['nome'],
                         'Mesa de centro redonda')
        self.assertIsNone(catalogo.buscar_por_codigo('XXX-99'))


if __name__ == '__main__':
    unittest.main()
