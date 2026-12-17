"""Testes das métricas (Mês 3 · Escala): registro por publicação e agregados."""
import tempfile
import unittest
from pathlib import Path

from case_novo_ambiente import metricas as mod_metricas
from case_novo_ambiente.base_precos import conectar
from case_novo_ambiente.modelos import LinhaPreco
from case_novo_ambiente.publicacao import publicar


def _linha(codigo, variacao, preco, flags=()):
    return LinhaPreco(codigo=codigo, produto='Produto ' + codigo,
                      variacao=variacao, preco=preco, flags=list(flags))


class TestMetricas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name) / 'precos.db'
        self.conn = conectar(str(self.base))  # conectar já cria o schema

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_publicar_registra_metrica(self):
        linhas = [_linha('A-01', 'Freijó', 100.0),
                   _linha('A-02', 'Nogueira', 200.0, flags=['preço suspeito']),
                   _linha('A-03', 'Couro', 300.0)]
        publicar(linhas, self.conn, arquivo_origem='tabela.xlsx',
                 metrica={'tempo_seg': 900.0, 'n_linhas': 3,
                          'n_excecoes': 1, 'n_rejeitadas': 0})
        rows = mod_metricas.listar(self.conn)
        self.assertEqual(len(rows), 1)
        m = rows[0]
        self.assertEqual(m['versao'], 1)
        self.assertEqual(m['n_publicadas'], 3)
        self.assertEqual(m['n_excecoes'], 1)
        self.assertAlmostEqual(m['tempo_seg'], 900.0)
        # linhas automáticas: as duas sem ressalva
        self.assertEqual(m['n_automaticas'], 2)

    def test_publicar_sem_metrica_registra_minimo(self):
        linhas = [_linha('A-01', 'Freijó', 100.0)]
        publicar(linhas, self.conn)
        rows = mod_metricas.listar(self.conn)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['n_publicadas'], 1)
        self.assertEqual(rows[0]['n_automaticas'], 1)
        self.assertIsNone(rows[0]['tempo_seg'])

    def test_resumo_agrega(self):
        for i, (exc, auto) in enumerate([(1, 2), (3, 8)]):
            linhas = ([_linha(f'A-{i}a', 'Freijó', 100.0)] * auto
                      + [_linha(f'A-{i}b', 'Couro', 300.0, flags=['preço suspeito'])] * exc)
            publicar(linhas, self.conn,
                     metrica={'tempo_seg': 600.0 * (i + 1),
                              'n_linhas': len(linhas), 'n_excecoes': exc,
                              'n_rejeitadas': 0})
        res = mod_metricas.resumo(self.conn)
        self.assertEqual(res['n_tabelas'], 2)
        self.assertEqual(res['linhas'], 14)
        self.assertEqual(res['publicadas'], 14)
        self.assertEqual(res['excecoes'], 4)
        self.assertAlmostEqual(res['pct_automaticas'], 10 / 14 * 100)
        self.assertAlmostEqual(res['excecoes_por_tabela'], 2.0)
        self.assertAlmostEqual(res['tempo_medio_min'], 15.0)  # (10+20)/2

    def test_resumo_sem_dados(self):
        res = mod_metricas.resumo(self.conn)
        self.assertEqual(res['n_tabelas'], 0)
        self.assertEqual(res['pct_automaticas'], 0.0)

    def test_tempo_desde(self):
        self.assertIsNone(mod_metricas.tempo_desde(None))
        self.assertGreaterEqual(mod_metricas.tempo_desde('2000-01-01 00:00:00'), 0.0)


if __name__ == '__main__':
    unittest.main()
