"""Testes da interface web de conferência: fluxo completo (upload → revisão → publicar → histórico)."""
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from case_novo_ambiente.web import Interface, criar_handler
from case_novo_ambiente.web.servidor import extrair_arquivo_multipart

EXEMPLO_XLSX = Path(__file__).parent.parent / 'exemplos' / 'tabela_exemplo.xlsx'


def _decidir_tudo(interface):
    """Decide todas as linhas da fila: corrige o preço suspeito, rejeita as sem preço."""
    est = interface.estado()
    for ln in est['para_revisao']:
        if ln.preco is not None and ln.flags and 'SUSPEITO' in ' '.join(ln.flags):
            interface.decidir(ln.chave, 'corrigir', preco_texto='13.890,00')
        elif ln.preco is None:
            interface.decidir(ln.chave, 'rejeitar')
        else:
            interface.decidir(ln.chave, 'aprovar')


@unittest.skipUnless(EXEMPLO_XLSX.exists(), 'exemplo XLSX não encontrado')
class TestInterface(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = str(Path(self.tmp.name) / 'precos.db')
        self.interface = Interface(base=self.base,
                                   diretorio=str(Path(self.tmp.name) / 'web'))

    def tearDown(self):
        self.tmp.cleanup()

    def _upload(self):
        return self.interface.receber_upload('tabela_exemplo.xlsx',
                                             EXEMPLO_XLSX.read_bytes())

    def test_upload_processa_105_linhas(self):
        tabela = self._upload()
        self.assertEqual(len(tabela.linhas), 105)
        est = self.interface.estado()
        self.assertTrue(est['tem_tabela'])
        self.assertEqual(est['n_linhas'], 105)
        self.assertEqual(len(est['excecoes']), 5)
        self.assertGreaterEqual(len(est['para_revisao']), 5)

    def test_publicar_bloqueia_com_pendentes(self):
        self._upload()
        with self.assertRaises(ValueError) as ctx:
            self.interface.publicar()
        self.assertIn('sem decisão', str(ctx.exception))

    def test_decidir_corrigir_e_publicar(self):
        self._upload()
        est = self.interface.estado()
        jat = [ln for ln in est['para_revisao'] if ln.codigo == 'JAT-02'][0]
        self.interface.decidir(jat.chave, 'corrigir', preco_texto='13.890,00')
        # as sem preço são rejeitadas
        for ln in est['para_revisao']:
            if ln.preco is None:
                self.interface.decidir(ln.chave, 'rejeitar')
        pub = self.interface.publicar()
        self.assertEqual(pub.versao, 1)
        self.assertEqual(pub.n_linhas, 101)  # 100 automáticas + JAT-02 corrigido
        vigente = self.interface.consultar_preco('JAT-02', 'Grade 2')
        self.assertAlmostEqual(vigente['preco'], 13890.0)

    def test_decidir_valor_invalido(self):
        self._upload()
        est = self.interface.estado()
        ln = est['para_revisao'][0]
        with self.assertRaises(ValueError):
            self.interface.decidir(ln.chave, 'corrigir', preco_texto='abc')

    def test_historico_e_metricas(self):
        self._upload()
        _decidir_tudo(self.interface)
        self.interface.publicar()
        hist = self.interface.historico()
        self.assertEqual(len(hist['versoes']), 1)
        self.assertEqual(hist['versoes'][0]['n_linhas'], 101)
        m = hist['metricas']
        self.assertEqual(m['n_tabelas'], 1)
        self.assertEqual(m['linhas'], 105)
        self.assertEqual(m['publicadas'], 101)
        self.assertEqual(m['rejeitadas'], 4)
        self.assertAlmostEqual(m['pct_automaticas'], 100 / 105 * 100)
        self.assertIsNotNone(m['tempo_medio_seg'])
        self.assertTrue(any(ev['acao'] == 'publicacao'
                            for ev in hist['auditoria']))

    def test_sem_tabela_estado_vazio(self):
        est = self.interface.estado()
        self.assertFalse(est['tem_tabela'])
        with self.assertRaises(ValueError):
            self.interface.publicar()


class TestMultipart(unittest.TestCase):
    def test_extrair_arquivo(self):
        corpo = (b'--limite\r\n'
                 b'Content-Disposition: form-data; name="arquivo"; '
                 b'filename="tabela.xlsx"\r\n'
                 b'Content-Type: application/octet-stream\r\n\r\n'
                 b'CONTEUDO-DO-ARQUIVO\r\n--limite--\r\n')
        nome, dados = extrair_arquivo_multipart(
            corpo, 'multipart/form-data; boundary=limite')
        self.assertEqual(nome, 'tabela.xlsx')
        self.assertEqual(dados, b'CONTEUDO-DO-ARQUIVO')

    def test_sem_arquivo(self):
        corpo = (b'--limite\r\n'
                 b'Content-Disposition: form-data; name="outro"\r\n\r\n'
                 b'x\r\n--limite--\r\n')
        nome, dados = extrair_arquivo_multipart(
            corpo, 'multipart/form-data; boundary=limite')
        self.assertIsNone(nome)


@unittest.skipUnless(EXEMPLO_XLSX.exists(), 'exemplo XLSX não encontrado')
class TestWebHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = str(Path(cls.tmp.name) / 'precos.db')
        cls.interface = Interface(base=cls.base,
                                  diretorio=str(Path(cls.tmp.name) / 'web'))
        cls.servidor = ThreadingHTTPServer(('127.0.0.1', 0),
                                           criar_handler(cls.interface))
        cls.porta = cls.servidor.server_address[1]
        cls.thread = threading.Thread(target=cls.servidor.serve_forever,
                                      daemon=True)
        cls.thread.start()
        cls.url = f'http://127.0.0.1:{cls.porta}'

    @classmethod
    def tearDownClass(cls):
        cls.servidor.shutdown()
        cls.servidor.server_close()
        cls.tmp.cleanup()

    def _get(self, caminho):
        with urllib.request.urlopen(self.url + caminho) as r:
            return r.read().decode('utf-8')

    def _post(self, caminho, dados, tipo):
        req = urllib.request.Request(self.url + caminho, data=dados,
                                     method='POST')
        req.add_header('Content-Type', tipo)
        with urllib.request.urlopen(req) as r:
            return r.read().decode('utf-8')

    def test_fluxo_completo_pelo_http(self):
        # 1. página inicial sem tabela
        self.assertIn('Envie a tabela', self._get('/'))
        # 2. upload (multipart)
        corpo = (b'--limite\r\n'
                 b'Content-Disposition: form-data; name="arquivo"; '
                 b'filename="tabela_exemplo.xlsx"\r\n'
                 b'Content-Type: application/octet-stream\r\n\r\n'
                 + EXEMPLO_XLSX.read_bytes()
                 + b'\r\n--limite--\r\n')
        pagina = self._post('/upload', corpo,
                            'multipart/form-data; boundary=limite')
        self.assertIn('105 linhas', pagina)
        self.assertIn('Fila de conferência', pagina)
        self.assertIn('JAT-02', pagina)
        # 3. decisões (via HTTP) — as chaves vêm do estado da interface
        for ln in self.interface.estado()['para_revisao']:
            if ln.preco is not None:
                dados = urllib.parse.urlencode(
                    {'chave': ln.chave, 'decisao': 'corrigir',
                     'preco': '13.890,00'}).encode()
            else:
                dados = urllib.parse.urlencode(
                    {'chave': ln.chave, 'decisao': 'rejeitar'}).encode()
            self._post('/decidir', dados,
                       'application/x-www-form-urlencoded')
        # 4. publicar
        pagina = self._post('/publicar', b'', 'application/x-www-form-urlencoded')
        self.assertIn('Publicado!', pagina)
        self.assertIn('Versão', pagina)
        # 5. histórico + consulta de preço vigente
        hist = self._get('/historico')
        self.assertIn('101', hist)
        consulta = self._get('/historico?codigo=JAT-02&variacao=Grade+2')
        self.assertIn('13.890', consulta)


if __name__ == '__main__':
    unittest.main()
