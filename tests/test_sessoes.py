"""Testes das sessões de tabela: vários uploads ao mesmo tempo, cada um
com o seu estado — as decisões de uma não vazam para a outra."""
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from case_novo_ambiente.web import Interface, criar_handler
from case_novo_ambiente.web.sessoes import GerenciadorSessoes

RAIZ = Path(__file__).parent.parent
XLSX = RAIZ / 'exemplos' / 'tabela_exemplo.xlsx'
CSV = RAIZ / 'exemplos' / 'tabela_exemplo.csv'


def _decidir_tudo(interface, sessao_id):
    """Decide todas as linhas da fila de uma sessão."""
    est = interface.estado(sessao_id)
    for ln in est['para_revisao']:
        if ln.preco is not None and ln.flags and 'SUSPEITO' in ' '.join(ln.flags):
            interface.decidir(ln.chave, 'corrigir', preco_texto='13.890,00',
                              sessao_id=sessao_id)
        elif ln.preco is None:
            interface.decidir(ln.chave, 'rejeitar', sessao_id=sessao_id)
        else:
            interface.decidir(ln.chave, 'aprovar', sessao_id=sessao_id)


@unittest.skipUnless(XLSX.exists() and CSV.exists(), 'exemplos não encontrados')
class TestSessoes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = str(Path(self.tmp.name) / 'precos.db')
        self.dir = str(Path(self.tmp.name) / 'web')
        self.interface = Interface(base=self.base, diretorio=self.dir)

    def tearDown(self):
        self.tmp.cleanup()

    def _upload(self, caminho):
        return self.interface.receber_upload(caminho.name,
                                             caminho.read_bytes())

    def test_dois_uploads_duas_sessoes(self):
        self._upload(XLSX)
        id_a = self.interface.sessao_atual.id
        self._upload(CSV)
        id_b = self.interface.sessao_atual.id
        self.assertNotEqual(id_a, id_b)
        self.assertEqual(len(self.interface.listar_sessoes()), 2)
        self.assertEqual(self.interface.estado(id_a)['n_linhas'], 105)
        self.assertEqual(self.interface.estado(id_b)['n_linhas'], 105)

    def test_decisoes_nao_vazam(self):
        self._upload(XLSX)
        id_a = self.interface.sessao_atual.id
        self._upload(CSV)
        id_b = self.interface.sessao_atual.id
        # decide só na sessão A
        est_a = self.interface.estado(id_a)
        jat = [ln for ln in est_a['para_revisao'] if ln.codigo == 'JAT-02'][0]
        self.interface.decidir(jat.chave, 'corrigir', preco_texto='13.890,00',
                               sessao_id=id_a)
        self.assertEqual(len(self.interface.estado(id_a)['decisoes']), 1)
        self.assertEqual(len(self.interface.estado(id_b)['decisoes']), 0)
        # status: A em conferência, B processada
        sessoes = {s.id: s.status for s in self.interface.listar_sessoes()}
        self.assertEqual(sessoes[id_a], 'em conferência')
        self.assertEqual(sessoes[id_b], 'processada')

    def test_publicar_uma_nao_publica_a_outra(self):
        self._upload(XLSX)
        id_a = self.interface.sessao_atual.id
        self._upload(CSV)
        id_b = self.interface.sessao_atual.id
        _decidir_tudo(self.interface, id_a)
        pub = self.interface.publicar(sessao_id=id_a)
        self.assertEqual(pub.versao, 1)
        self.assertEqual(pub.n_linhas, 101)
        # B continua com pendentes e não pode publicar
        with self.assertRaises(ValueError):
            self.interface.publicar(sessao_id=id_b)
        sessoes = {s.id: s.status for s in self.interface.listar_sessoes()}
        self.assertEqual(sessoes[id_a], 'publicada')
        self.assertEqual(sessoes[id_b], 'processada')  # sem decisão nenhuma

    def test_sessao_persiste_em_disco(self):
        self._upload(XLSX)
        id_a = self.interface.sessao_atual.id
        # uma interface nova no mesmo diretório vê a sessão
        outra = Interface(base=self.base, diretorio=self.dir)
        self.assertEqual(len(outra.listar_sessoes()), 1)
        self.assertEqual(outra.estado(id_a)['n_linhas'], 105)
        self.assertEqual(outra.sessao_atual.id, id_a)

    def test_id_invalido(self):
        self.assertIsNone(self.interface.sessoes.carregar('../etc'))
        self.assertIsNone(self.interface.sessoes.carregar('xyz'))
        est = self.interface.estado('0123456789ab')
        self.assertFalse(est['tem_tabela'])

    def test_gerenciador_cria_e_lista(self):
        g = GerenciadorSessoes(self.tmp.name)
        s1 = g.criar('a.xlsx')
        s2 = g.criar('b.xlsx')
        self.assertNotEqual(s1.id, s2.id)
        self.assertEqual(len(s1.id), 12)
        self.assertEqual(len(g.listar()), 2)
        self.assertEqual(g.carregar(s1.id).arquivo, 'a.xlsx')


@unittest.skipUnless(XLSX.exists() and CSV.exists(), 'exemplos não encontrados')
class TestSessoesHTTP(unittest.TestCase):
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

    def _upload(self, caminho_arquivo):
        corpo = (b'--limite\r\n'
                 b'Content-Disposition: form-data; name="arquivo"; '
                 b'filename="' + caminho_arquivo.name.encode() + b'"\r\n'
                 b'Content-Type: application/octet-stream\r\n\r\n'
                 + caminho_arquivo.read_bytes()
                 + b'\r\n--limite--\r\n')
        return self._post('/upload', corpo,
                          'multipart/form-data; boundary=limite')

    def test_lista_e_paginas_por_sessao(self):
        # lista vazia mostra o formulário de upload
        self.assertIn('Envie a tabela', self._get('/'))
        # dois uploads: a lista mostra as duas, cada uma com link
        self._upload(XLSX)
        id_a = self.interface.sessao_atual.id
        self._upload(CSV)
        id_b = self.interface.sessao_atual.id
        lista = self._get('/')
        self.assertIn(f'/tabela/{id_a}', lista)
        self.assertIn(f'/tabela/{id_b}', lista)
        self.assertIn('processada', lista)
        # página da sessão A tem as 105 linhas
        pagina_a = self._get(f'/tabela/{id_a}')
        self.assertIn('105 linhas', pagina_a)
        self.assertIn('Fila de conferência', pagina_a)
        # decidir só na sessão A, pela rota da sessão
        est_a = self.interface.estado(id_a)
        jat = [ln for ln in est_a['para_revisao'] if ln.codigo == 'JAT-02'][0]
        dados = urllib.parse.urlencode(
            {'chave': jat.chave, 'decisao': 'corrigir',
             'preco': '13.890,00'}).encode()
        self._post(f'/tabela/{id_a}/decidir', dados,
                   'application/x-www-form-urlencoded')
        self.assertEqual(len(self.interface.estado(id_a)['decisoes']), 1)
        self.assertEqual(len(self.interface.estado(id_b)['decisoes']), 0)

    def test_monitoramento_http(self):
        pagina = self._get('/monitoramento')
        self.assertIn('Monitoramento', pagina)


if __name__ == '__main__':
    unittest.main()
