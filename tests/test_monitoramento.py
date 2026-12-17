"""Testes do painel de monitoramento: por fornecedor, por período e alertas."""
import tempfile
import unittest
from pathlib import Path

from case_novo_ambiente import metricas
from case_novo_ambiente.base_precos import conectar


def _registrar(conn, fornecedor, quando, tempo_seg, n_linhas, n_automaticas,
               n_excecoes, n_publicadas):
    metricas.registrar(conn, versao=1, fornecedor=fornecedor,
                       tempo_seg=tempo_seg, n_linhas=n_linhas,
                       n_automaticas=n_automaticas, n_excecoes=n_excecoes,
                       n_publicadas=n_publicadas, quando=quando)


class TestPainel(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = conectar(str(Path(self.tmp.name) / 'precos.db'))
        # fornecedor bom: 2 tabelas, 90% automáticas, 10 min cada
        _registrar(self.conn, 'Oficina Modelo', '2027-01-05 09:00:00',
                   600.0, 100, 90, 10, 100)
        _registrar(self.conn, 'Oficina Modelo', '2027-01-12 09:00:00',
                   600.0, 100, 90, 10, 100)
        # fornecedor com problema: 1 tabela, 50% automáticas, 45 min
        _registrar(self.conn, 'Fornecedor X', '2027-01-20 09:00:00',
                   2700.0, 100, 50, 50, 100)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_por_fornecedor(self):
        por = metricas.resumo_por_fornecedor(self.conn)
        self.assertEqual(set(por), {'Oficina Modelo', 'Fornecedor X'})
        self.assertEqual(por['Oficina Modelo']['n_tabelas'], 2)
        self.assertEqual(por['Oficina Modelo']['publicadas'], 200)
        self.assertAlmostEqual(por['Oficina Modelo']['pct_automaticas'], 90.0)
        self.assertAlmostEqual(por['Oficina Modelo']['tempo_medio_min'], 10.0)
        self.assertAlmostEqual(por['Fornecedor X']['taxa_excecoes'], 50.0)

    def test_por_periodo(self):
        por = metricas.resumo_por_periodo(self.conn)
        self.assertEqual(set(por), {'2027-01'})
        self.assertEqual(por['2027-01']['n_tabelas'], 3)
        self.assertEqual(por['2027-01']['publicadas'], 300)

    def test_sem_fornecedor_agrupa(self):
        _registrar(self.conn, '', '2027-01-25 09:00:00', 60.0, 10, 10, 0, 10)
        por = metricas.resumo_por_fornecedor(self.conn)
        self.assertIn('(sem fornecedor)', por)
        self.assertEqual(por['(sem fornecedor)']['n_tabelas'], 1)

    def test_alerta_por_automaticas_baixas(self):
        al = metricas.alertas(self.conn, limiar_automaticas=80,
                              limiar_tempo=30)
        fornecedores = {a['fornecedor'] for a in al}
        self.assertIn('Fornecedor X', fornecedores)
        self.assertNotIn('Oficina Modelo', fornecedores)
        a = [a for a in al if a['fornecedor'] == 'Fornecedor X'][0]
        self.assertEqual(a['status'], 'investigar')
        self.assertTrue(any('automáticas' in m for m in a['motivos']))

    def test_alerta_por_tempo_alto(self):
        al = metricas.alertas(self.conn, limiar_automaticas=40,
                              limiar_tempo=30)
        # com limiar de automáticas em 40%, só o tempo alto sinaliza
        a = [a for a in al if a['fornecedor'] == 'Fornecedor X'][0]
        self.assertTrue(any('tempo médio' in m for m in a['motivos']))
        self.assertNotIn('Oficina Modelo',
                         {a['fornecedor'] for a in al})

    def test_painel_reune_tudo(self):
        p = metricas.painel(self.conn)
        self.assertEqual(p['geral']['n_tabelas'], 3)
        self.assertEqual(p['geral']['publicadas'], 300)
        self.assertEqual(len(p['por_fornecedor']), 2)
        self.assertEqual(len(p['por_periodo']), 1)
        self.assertEqual(len(p['alertas']), 1)

    def test_painel_sem_dados(self):
        conn = conectar(':memory:')
        try:
            p = metricas.painel(conn)
            self.assertEqual(p['geral']['n_tabelas'], 0)
            self.assertEqual(p['por_fornecedor'], {})
            self.assertEqual(p['alertas'], [])
        finally:
            conn.close()


if __name__ == '__main__':
    unittest.main()
