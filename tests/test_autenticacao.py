"""Testes de autenticação e expiração de sessão da interface web.

Login com usuário e senha (env, arquivo ou padrão demo/demo), sessões
de navegador com expiração (8h) e expiração das sessões de tabela sem
atividade (7 dias, com limpeza ao iniciar).
"""
import http.client
import json
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

from case_novo_ambiente.web.autenticacao import Autenticador, COOKIE_NOME
from case_novo_ambiente.web import Interface, criar_handler
from case_novo_ambiente.web.sessoes import GerenciadorSessoes

EXEMPLO_XLSX = Path(__file__).parent.parent / 'exemplos' / 'tabela_exemplo.xlsx'


class TestAutenticador(unittest.TestCase):
    def test_demo_padrao(self):
        a = Autenticador()
        self.assertTrue(a.demo)
        self.assertIsNotNone(a.verificar('demo', 'demo'))
        self.assertIsNone(a.verificar('demo', 'errada'))
        self.assertIsNone(a.verificar('outro', 'demo'))
        self.assertIsNone(a.verificar('', ''))
        self.assertIsNone(a.verificar(None, None))

    def test_credenciais_por_argumento(self):
        a = Autenticador(usuario='eric', senha='segredo')
        self.assertFalse(a.demo)
        self.assertIsNotNone(a.verificar('eric', 'segredo'))
        self.assertIsNone(a.verificar('demo', 'demo'))

    def test_credenciais_por_variavel_de_ambiente(self):
        import os
        os.environ['CASE_WEB_USUARIO'] = 'ana'
        os.environ['CASE_WEB_SENHA'] = 'x123'
        try:
            a = Autenticador()
            self.assertFalse(a.demo)
            self.assertIsNotNone(a.verificar('ana', 'x123'))
            self.assertIsNone(a.verificar('demo', 'demo'))
        finally:
            del os.environ['CASE_WEB_USUARIO']
            del os.environ['CASE_WEB_SENHA']

    def test_credenciais_por_arquivo(self):
        with tempfile.TemporaryDirectory() as tmp:
            arq = Path(tmp) / 'cred.json'
            arq.write_text(json.dumps({'usuario': 'bia', 'senha': 's3nha'}),
                           encoding='utf-8')
            a = Autenticador(arquivo=str(arq))
            self.assertFalse(a.demo)
            self.assertIsNotNone(a.verificar('bia', 's3nha'))
            self.assertIsNone(a.verificar('bia', 'errada'))
        with self.assertRaises(FileNotFoundError):
            Autenticador(arquivo='/tmp/nao-existe-cred.json')

    def test_token_valido_e_sair(self):
        a = Autenticador()
        token = a.verificar('demo', 'demo')
        self.assertEqual(a.validar(token), 'demo')
        self.assertIsNone(a.validar('token-invalido'))
        a.sair(token)
        self.assertIsNone(a.validar(token))

    def test_token_expira(self):
        a = Autenticador(ttl_seg=0)  # expira na hora
        token = a.verificar('demo', 'demo')
        self.assertIsNotNone(token)
        self.assertIsNone(a.validar(token))


class TestExpiracaoSessoesTabela(unittest.TestCase):
    def test_limpar_expiradas(self):
        with tempfile.TemporaryDirectory() as tmp:
            g = GerenciadorSessoes(tmp)
            velha = g.criar('velha.xlsx')
            velha.ultima_atividade = (
                datetime.now() - timedelta(days=30)).strftime(
                    '%Y-%m-%d %H:%M:%S')
            g.salvar(velha)
            nova = g.criar('nova.xlsx')
            self.assertEqual(g.limpar_expiradas(dias=7), 1)
            self.assertIsNone(g.carregar(velha.id))
            self.assertIsNotNone(g.carregar(nova.id))
            self.assertFalse((g.diretorio_da(velha.id)).exists())

    def test_interface_limpa_ao_iniciar(self):
        with tempfile.TemporaryDirectory() as tmp:
            web_dir = Path(tmp) / 'web'
            g = GerenciadorSessoes(web_dir)
            velha = g.criar('velha.xlsx')
            velha.ultima_atividade = (
                datetime.now() - timedelta(days=30)).strftime(
                    '%Y-%m-%d %H:%M:%S')
            g.salvar(velha)
            Interface(base=str(Path(tmp) / 'precos.db'),
                      diretorio=str(web_dir))
            self.assertIsNone(g.carregar(velha.id))


@unittest.skipUnless(EXEMPLO_XLSX.exists(), 'exemplo XLSX não encontrado')
class TestLoginHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = str(Path(cls.tmp.name) / 'precos.db')
        cls.interface = Interface(base=cls.base,
                                  diretorio=str(Path(cls.tmp.name) / 'web'))
        cls.autenticador = Autenticador()  # demo / demo
        cls.servidor = ThreadingHTTPServer(
            ('127.0.0.1', 0),
            criar_handler(cls.interface, cls.autenticador))
        cls.porta = cls.servidor.server_address[1]
        cls.thread = threading.Thread(target=cls.servidor.serve_forever,
                                      daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.servidor.shutdown()
        cls.servidor.server_close()
        cls.tmp.cleanup()

    def _req(self, metodo, caminho, corpo=None, cabecalhos=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.porta, timeout=10)
        conn.request(metodo, caminho, body=corpo, headers=cabecalhos or {})
        resp = conn.getresponse()
        dados = resp.read()
        status, headers = resp.status, dict(resp.getheaders())
        conn.close()
        return status, headers, dados.decode('utf-8', 'replace')

    def _login(self, usuario='demo', senha='demo'):
        import urllib.parse
        corpo = urllib.parse.urlencode(
            {'usuario': usuario, 'senha': senha}).encode()
        status, headers, _ = self._req(
            'POST', '/login', corpo,
            {'Content-Type': 'application/x-www-form-urlencoded'})
        self.assertEqual(status, 303)
        cookie = headers.get('Set-Cookie', '')
        self.assertIn(COOKIE_NOME + '=', cookie)
        self.assertIn('HttpOnly', cookie)
        return {'Cookie': cookie.split(';')[0]}

    def test_sem_login_redireciona_para_login(self):
        status, headers, _ = self._req('GET', '/')
        self.assertEqual(status, 303)
        self.assertEqual(headers.get('Location'), '/login')
        status, _, corpo = self._req('GET', '/login')
        self.assertEqual(status, 200)
        self.assertIn('Entrar', corpo)
        self.assertIn('demo', corpo)  # aviso do login de demonstração

    def test_login_errado_nao_entra(self):
        import urllib.parse
        corpo = urllib.parse.urlencode(
            {'usuario': 'demo', 'senha': 'errada'}).encode()
        status, headers, pagina = self._req(
            'POST', '/login', corpo,
            {'Content-Type': 'application/x-www-form-urlencoded'})
        self.assertEqual(status, 200)  # volta ao formulário, com erro
        self.assertNotIn(COOKIE_NOME + '=', headers.get('Set-Cookie', ''))
        self.assertIn('Usuário ou senha inválidos', pagina)

    def test_login_certo_e_fluxo_com_cookie(self):
        headers = self._login()
        status, _, pagina = self._req('GET', '/', cabecalhos=headers)
        self.assertEqual(status, 200)
        self.assertIn('Envie a tabela', pagina)
        self.assertIn('logado como demo', pagina)
        # upload com o cookie funciona
        corpo = (b'--limite\r\n'
                 b'Content-Disposition: form-data; name="arquivo"; '
                 b'filename="tabela_exemplo.xlsx"\r\n'
                 b'Content-Type: application/octet-stream\r\n\r\n'
                 + EXEMPLO_XLSX.read_bytes()
                 + b'\r\n--limite--\r\n')
        status, headers2, _ = self._req(
            'POST', '/upload', corpo,
            {'Content-Type': 'multipart/form-data; boundary=limite',
             **headers})
        self.assertEqual(status, 303)
        status, _, pagina = self._req('GET', '/', cabecalhos=headers)
        self.assertIn('processada', pagina)
        import re
        m = re.search(r'/tabela/([0-9a-f]+)', pagina)
        self.assertIsNotNone(m, 'a lista devia ter o link da tabela')
        status, _, pagina = self._req('GET', f'/tabela/{m.group(1)}',
                                      cabecalhos=headers)
        self.assertEqual(status, 200)
        self.assertIn('105 linhas', pagina)

    def test_sair_invalida_o_cookie(self):
        headers = self._login()
        status, headers2, _ = self._req('POST', '/sair', b'',
                                        {'Content-Type':
                                         'application/x-www-form-urlencoded',
                                         **headers})
        self.assertEqual(status, 303)
        self.assertEqual(headers2.get('Location'), '/login')
        # o cookie antigo não vale mais
        status, headers3, _ = self._req('GET', '/', cabecalhos=headers)
        self.assertEqual(status, 303)
        self.assertEqual(headers3.get('Location'), '/login')

    def test_post_sem_login_redireciona(self):
        status, headers, _ = self._req(
            'POST', '/upload', b'',
            {'Content-Type': 'application/x-www-form-urlencoded'})
        self.assertEqual(status, 303)
        self.assertEqual(headers.get('Location'), '/login')


if __name__ == '__main__':
    unittest.main()
