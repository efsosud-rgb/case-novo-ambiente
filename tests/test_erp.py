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


if __name__ == '__main__':
    unittest.main()
