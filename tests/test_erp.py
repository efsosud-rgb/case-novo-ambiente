"""Testes do ERP de demonstração: base própria, POST da publicação e consulta."""
import json
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from case_novo_ambiente.erp import ERP, criar_handler
from case_novo_ambiente.modelos import LinhaPreco
from case_novo_ambiente.publicacao import post_para_api

LINHAS = [
    {'codigo': 'A-01', 'produto': 'Produto A-01', 'variacao': 'Freijó',
     'preco': 100.0, 'fonte': 'tabela.xlsx'},
    {'codigo': 'A-01', 'produto': 'Produto A-01', 'variacao': 'Nogueira',
     'preco': 200.0, 'fonte': 'tabela.xlsx'},
]


class TestERPBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.erp = ERP(str(Path(self.tmp.name) / 'erp.db'))

    def tearDown(self):
        self.erp.close()
        self.tmp.cleanup()

    def test_receber_e_consultar(self):
        n = self.erp.receber(LINHAS, versao=1)
        self.assertEqual(n, 2)
        p = self.erp.preco_vigente('A-01', 'Freijó')
        self.assertIsNotNone(p)
        self.assertAlmostEqual(p['preco'], 100.0)
        self.assertEqual(p['versao'], 1)

    def test_preco_vigente_eh_o_ultimo(self):
        self.erp.receber(LINHAS)
        self.erp.receber([{'codigo': 'A-01', 'produto': 'Produto A-01',
                           'variacao': 'Freijó', 'preco': 120.0}])
        self.assertAlmostEqual(self.erp.preco_vigente('A-01', 'Freijó')['preco'],
                               120.0)

    def test_preco_inexistente(self):
        self.assertIsNone(self.erp.preco_vigente('ZZ-99'))

    def test_listar_precos(self):
        self.erp.receber(LINHAS)
        self.erp.receber([{'codigo': 'A-01', 'produto': 'Produto A-01',
                           'variacao': 'Freijó', 'preco': 120.0}])
        precos = self.erp.listar_precos()
        self.assertEqual(len(precos), 2)  # 2 variações, preço vigente cada
        freijo = [p for p in precos if p['variacao'] == 'Freijó'][0]
        self.assertAlmostEqual(freijo['preco'], 120.0)
        self.assertEqual(self.erp.total_recebidos(), 3)


class TestERPServidor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.erp = ERP(str(Path(cls.tmp.name) / 'erp.db'))
        cls.servidor = ThreadingHTTPServer(('127.0.0.1', 0),
                                           criar_handler(cls.erp))
        cls.porta = cls.servidor.server_address[1]
        cls.thread = threading.Thread(target=cls.servidor.serve_forever,
                                      daemon=True)
        cls.thread.start()
        cls.base = f'http://127.0.0.1:{cls.porta}'

    @classmethod
    def tearDownClass(cls):
        cls.servidor.shutdown()
        cls.servidor.server_close()
        cls.erp.close()
        cls.tmp.cleanup()

    def test_post_para_api_chega_no_erp(self):
        # o mesmo cliente que o comando publicar usa
        linhas = [LinhaPreco(codigo=d['codigo'], produto=d['produto'],
                              variacao=d['variacao'], preco=d['preco'])
                   for d in LINHAS]
        status, corpo = post_para_api(linhas, self.base + '/api/precos')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(corpo)['recebidas'], 2)
        p = self.erp.preco_vigente('A-01', 'Nogueira')
        self.assertAlmostEqual(p['preco'], 200.0)

    def test_get_preco_json(self):
        self.erp.receber(LINHAS)
        with urllib.request.urlopen(
                self.base + '/api/preco?codigo=A-01&variacao=Freij%C3%B3') as r:
            dados = json.loads(r.read())
        self.assertAlmostEqual(dados['preco'], 100.0)

    def test_get_pagina_html(self):
        self.erp.receber(LINHAS)
        with urllib.request.urlopen(self.base + '/') as r:
            html = r.read().decode('utf-8')
        self.assertIn('ERP de demonstração', html)
        self.assertIn('A-01', html)

    def test_post_json_invalido(self):
        req = urllib.request.Request(self.base + '/api/precos', data=b'{',
                                     method='POST')
        req.add_header('Content-Type', 'application/json')
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req)
        self.assertEqual(ctx.exception.code, 400)


class TestERPVigencia(unittest.TestCase):
    """A ALE-65 Freijó tem duas linhas (promoção e preço cheio): as duas
    têm que aparecer no ERP, cada uma na sua vigência."""

    ALE = [
        {'codigo': 'ALE-65', 'produto': 'Banqueta Alecrim', 'variacao': 'Freijó',
         'preco': 1390.0, 'vigencia_de': '04/01/2027',
         'vigencia_ate': '31/01/2027', 'fonte': 'tabela.xlsx'},
        {'codigo': 'ALE-65', 'produto': 'Banqueta Alecrim', 'variacao': 'Freijó',
         'preco': 1650.0, 'vigencia_de': '01/02/2027',
         'vigencia_ate': '', 'fonte': 'tabela.xlsx'},
    ]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.erp = ERP(str(Path(self.tmp.name) / 'erp.db'))

    def tearDown(self):
        self.erp.close()
        self.tmp.cleanup()

    def test_duas_vigencias_viram_dois_precos_vigentes(self):
        self.erp.receber(self.ALE, versao=1)
        precos = [p for p in self.erp.listar_precos()
                  if p['codigo'] == 'ALE-65']
        self.assertEqual(len(precos), 2)
        self.assertEqual(sorted(p['preco'] for p in precos), [1390.0, 1650.0])

    def test_preco_por_data(self):
        self.erp.receber(self.ALE, versao=1)
        # na promoção: R$ 1.390,00
        p = self.erp.preco_vigente('ALE-65', 'Freijó', data='2027-01-15')
        self.assertAlmostEqual(p['preco'], 1390.0)
        # depois da promoção: R$ 1.650,00 (aceita dd/mm/aaaa também)
        p = self.erp.preco_vigente('ALE-65', 'Freijó', data='10/02/2027')
        self.assertAlmostEqual(p['preco'], 1650.0)

    def test_sem_data_vale_o_ultimo_recebido(self):
        self.erp.receber(self.ALE, versao=1)
        p = self.erp.preco_vigente('ALE-65', 'Freijó')
        self.assertAlmostEqual(p['preco'], 1650.0)

    def test_data_fora_da_vigencia_nao_acha(self):
        self.erp.receber(self.ALE, versao=1)
        # antes de qualquer vigência: nenhum preço cobre a data
        self.assertIsNone(
            self.erp.preco_vigente('ALE-65', 'Freijó', data='2026-12-01'))

    def test_migracao_de_base_antiga(self):
        # base criada com o schema antigo (sem as colunas de vigência)
        import sqlite3
        caminho = str(Path(self.tmp.name) / 'erp-antigo.db')
        conn = sqlite3.connect(caminho)
        conn.executescript(
            'CREATE TABLE precos_erp (id INTEGER PRIMARY KEY AUTOINCREMENT, '
            'quando TEXT, codigo TEXT, produto TEXT, variacao TEXT, '
            'preco REAL, versao INTEGER, fornecedor TEXT, tabela_n TEXT);')
        conn.execute(
            "INSERT INTO precos_erp (quando, codigo, produto, variacao, preco) "
            "VALUES ('2026-12-01', 'A-01', 'Produto A-01', 'Freijó', 100.0)")
        conn.commit()
        conn.close()
        erp = ERP(caminho)  # abre e migra
        try:
            self.assertAlmostEqual(
                erp.preco_vigente('A-01', 'Freijó')['preco'], 100.0)
            erp.receber(self.ALE, versao=2)
            self.assertEqual(
                len([p for p in erp.listar_precos()
                     if p['codigo'] == 'ALE-65']), 2)
        finally:
            erp.close()


class TestPayloadCompleto(unittest.TestCase):
    """O POST da publicação leva versão, fornecedor, tabela, data/hora e
    quem publicou — e o ERP guarda e exibe esses campos."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.erp = ERP(str(Path(cls.tmp.name) / 'erp.db'))
        cls.servidor = ThreadingHTTPServer(('127.0.0.1', 0),
                                           criar_handler(cls.erp))
        cls.porta = cls.servidor.server_address[1]
        cls.thread = threading.Thread(target=cls.servidor.serve_forever,
                                      daemon=True)
        cls.thread.start()
        cls.base = f'http://127.0.0.1:{cls.porta}'

    @classmethod
    def tearDownClass(cls):
        cls.servidor.shutdown()
        cls.servidor.server_close()
        cls.erp.close()
        cls.tmp.cleanup()

    def test_post_com_metadados(self):
        linhas = [LinhaPreco(codigo=d['codigo'], produto=d['produto'],
                              variacao=d['variacao'], preco=d['preco'])
                   for d in LINHAS]
        status, corpo = post_para_api(
            linhas, self.base + '/api/precos', versao=3,
            fornecedor='Oficina Modelo Móveis', tabela_n='27',
            criado_por='eric')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(corpo)['recebidas'], 2)
        precos = [p for p in self.erp.listar_precos()
                  if p['codigo'] == 'A-01']
        self.assertEqual(len(precos), 2)
        self.assertEqual(precos[0]['versao'], 3)
        self.assertEqual(precos[0]['fornecedor'], 'Oficina Modelo Móveis')
        self.assertEqual(precos[0]['tabela_n'], '27')
        self.assertEqual(precos[0]['publicado_por'], 'eric')
        html = urllib.request.urlopen(self.base + '/').read().decode('utf-8')
        self.assertIn('eric', html)
        self.assertIn('tabela 27', html)


if __name__ == '__main__':
    unittest.main()
