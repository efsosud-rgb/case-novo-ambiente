"""Testes de publicação, reversão e auditoria.

Publicar grava uma versão na base SQLite; reverter cria uma NOVA versão
com o conteúdo da versão anterior (o histórico nunca é apagado); cada
evento fica registrado na auditoria.
"""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from case_novo_ambiente import auditoria as mod_auditoria
from case_novo_ambiente.base_precos import (conectar, linhas_da_versao,
                                            listar_versoes, preco_vigente,
                                            reverter, ultima_versao)
from case_novo_ambiente.modelos import LinhaPreco
from case_novo_ambiente.publicacao import exportar_csv, exportar_json, publicar
from case_novo_ambiente.revisao import aplicar_revisao
from case_novo_ambiente.modelos import Decisao


def _linhas(n=3, preco_base=1000.0):
    return [LinhaPreco(codigo=f'T-{i:02d}', produto=f'Produto {i}',
                       variacao='Grade 1 — A', preco=preco_base + i * 100.0,
                       preco_original=f'R$ {preco_base + i * 100.0:,.2f}',
                       vigencia_de='04/01/2027', fonte='teste')
            for i in range(1, n + 1)]


class TestPublicacao(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name) / 'precos.db'
        self.conn = conectar(self.base)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_publicar_cria_versao_1(self):
        pub = publicar(_linhas(), self.conn, tabela_n='27',
                       fornecedor='Teste', criado_por='eric')
        self.assertEqual(pub.versao, 1)
        self.assertEqual(pub.n_linhas, 3)
        self.assertEqual(ultima_versao(self.conn), 1)
        linhas = linhas_da_versao(self.conn, 1)
        self.assertEqual(len(linhas), 3)
        self.assertAlmostEqual(linhas[0]['preco'], 1100.0)

    def test_segunda_publicacao_versao_2(self):
        publicar(_linhas(), self.conn, tabela_n='27')
        pub2 = publicar(_linhas(preco_base=2000.0), self.conn, tabela_n='27')
        self.assertEqual(pub2.versao, 2)
        atual = preco_vigente(self.conn, 'T-01')
        self.assertAlmostEqual(atual['preco'], 2100.0)
        self.assertEqual(atual['versao'], 2)

    def test_preco_vigente_por_variacao(self):
        linhas = [LinhaPreco(codigo='T-01', produto='P', variacao='Grade 1 — A',
                             preco=100.0, vigencia_de='04/01/2027'),
                   LinhaPreco(codigo='T-01', produto='P', variacao='Grade 2 — B',
                             preco=200.0, vigencia_de='04/01/2027')]
        publicar(linhas, self.conn)
        g2 = preco_vigente(self.conn, 'T-01', 'Grade 2 — B')
        self.assertAlmostEqual(g2['preco'], 200.0)
        self.assertIsNone(preco_vigente(self.conn, 'ZZ-99'))

    def test_reverter_cria_nova_versao_com_conteudo_antigo(self):
        publicar(_linhas(preco_base=1000.0), self.conn, tabela_n='27')
        publicar(_linhas(preco_base=2000.0), self.conn, tabela_n='27')
        nova = reverter(self.conn, 1, criado_por='eric')
        self.assertEqual(nova, 3)  # nova versão, não sobrescrita
        atual = preco_vigente(self.conn, 'T-01')
        self.assertAlmostEqual(atual['preco'], 1100.0)  # voltou ao valor da v1
        versoes = listar_versoes(self.conn)
        self.assertEqual(len(versoes), 3)  # histórico preservado
        self.assertEqual(versoes[0]['reversao_de'], 1)

    def test_reverter_versao_inexistente_erro(self):
        with self.assertRaises(ValueError):
            reverter(self.conn, 99)

    def test_auditoria_registrada(self):
        publicar(_linhas(), self.conn, tabela_n='27', criado_por='eric')
        eventos = mod_auditoria.listar(self.conn)
        self.assertTrue(any(e['acao'] == 'publicacao' for e in eventos))
        self.assertTrue(any('eric' in (e['quem'] or '') for e in eventos))

    def test_exportacao_json_csv(self):
        linhas = _linhas()
        j = exportar_json(linhas, Path(self.tmp.name) / 'pub.json')
        c = exportar_csv(linhas, Path(self.tmp.name) / 'pub.csv')
        self.assertTrue(j.exists())
        self.assertTrue(c.exists())
        import json
        dados = json.loads(j.read_text(encoding='utf-8'))
        self.assertEqual(len(dados), 3)
        self.assertEqual(dados[0]['codigo'], 'T-01')


class TestRevisaoPublicacao(unittest.TestCase):
    def test_suspeito_sem_decisao_nao_publica(self):
        linhas = [
            LinhaPreco(codigo='JAT-02', produto='Sofá', variacao='Grade 2 — B',
                       preco=1389.0, flags=['PREÇO SUSPEITO']),
            LinhaPreco(codigo='JAT-02', produto='Sofá', variacao='Grade 1 — A',
                       preco=12950.0),
        ]
        aprovadas, rejeitadas, pendentes = aplicar_revisao(linhas, [], {})
        self.assertEqual(len(aprovadas), 1)   # só a Grade 1
        self.assertEqual(len(pendentes), 1)   # a suspeita fica pendente
        self.assertEqual(pendentes[0].variacao, 'Grade 2 — B')

    def test_corrigir_na_revisao_publica_valor_corrigido(self):
        linhas = [
            LinhaPreco(codigo='JAT-02', produto='Sofá', variacao='Grade 2 — B',
                       preco=1389.0, flags=['PREÇO SUSPEITO']),
        ]
        decisoes = {linhas[0].chave: Decisao(chave=linhas[0].chave,
                                             decisao='corrigir',
                                             preco_corrigido=13890.0,
                                             por='eric')}
        aprovadas, _, pendentes = aplicar_revisao(linhas, [], decisoes)
        self.assertEqual(len(aprovadas), 1)
        self.assertEqual(len(pendentes), 0)
        self.assertAlmostEqual(aprovadas[0].preco, 13890.0)

    def test_ressalva_informativa_aprova_sozinha(self):
        # Correção aplicada / sem centavos / promoção são notas, não bloqueios.
        linhas = [
            LinhaPreco(codigo='CAM-01', produto='Poltrona',
                       variacao='Couro — Couro natural semianilina', preco=7940.0,
                       flags=['valor impresso 7.490,00 corrigido para R$ 7.940,00']),
            LinhaPreco(codigo='QUA-45', produto='Mesa', variacao='Travertino',
                       preco=2350.0, flags=['sem centavos no original']),
        ]
        aprovadas, _, pendentes = aplicar_revisao(linhas, [], {})
        self.assertEqual(len(aprovadas), 2)
        self.assertEqual(len(pendentes), 0)


if __name__ == '__main__':
    unittest.main()
