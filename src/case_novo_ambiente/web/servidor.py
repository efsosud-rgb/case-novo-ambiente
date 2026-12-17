"""Servidor HTTP da interface de conferência (stdlib, sem dependência).

Rotas:
  GET  /                  lista de tabelas (sessões) + upload
  GET  /tabela/<id>       conferência de uma tabela (fila, linhas, publicar)
  GET  /historico         versões, auditoria, métricas, consulta de preço
  GET  /monitoramento     painel por fornecedor e por período, com alertas
  POST /upload            recebe o arquivo (multipart/form-data)
  POST /tabela/<id>/decidir   registra uma decisão (aprovar/corrigir/rejeitar)
  POST /tabela/<id>/publicar  publica os aprovados
  POST /decidir /publicar     legados: operam na sessão atual

O parser multipart é mínimo e próprio (o módulo ``cgi`` está obsoleto
e será removido do Python): separa as partes pelo boundary, lê os
cabeçalhos e devolve o arquivo. Formulários comuns usam
application/x-www-form-urlencoded, lido com parse_qs.
"""
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .interface import Interface
from .paginas import (pagina_historico, pagina_inicial, pagina_lista_sessoes,
                      pagina_monitoramento, pagina_tabela)


def extrair_arquivo_multipart(corpo, content_type):
    """Extrai (nome_arquivo, bytes) do campo 'arquivo' de um multipart.

    Devolve (None, None) quando não há arquivo. Levanta ValueError se o
    corpo não for multipart.
    """
    m = re.search(r'boundary=([^;]+)', content_type or '')
    if not m:
        raise ValueError('Content-Type sem boundary (esperado multipart/form-data)')
    limite = ('--' + m.group(1).strip().strip('"')).encode()
    partes = corpo.split(limite)
    for parte in partes:
        if b'Content-Disposition' not in parte:
            continue
        cabecalho, _, dados = parte.partition(b'\r\n\r\n')
        if b'name="arquivo"' not in cabecalho:
            continue
        nome = re.search(rb'filename="([^"]*)"', cabecalho)
        if not nome or not nome.group(1):
            return None, None
        # tira o \r\n final da parte
        if dados.endswith(b'\r\n'):
            dados = dados[:-2]
        return nome.group(1).decode('utf-8', 'replace'), dados
    return None, None


def criar_handler(interface):
    """Handler HTTP com a Interface injetada (facilita os testes)."""

    class WebHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # silêncio no console
            pass

        def _responder(self, status, corpo, tipo='text/html; charset=utf-8'):
            data = corpo.encode('utf-8') if isinstance(corpo, str) else corpo
            self.send_response(status)
            self.send_header('Content-Type', tipo)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _redirecionar(self, destino):
            self.send_response(303)
            self.send_header('Location', destino)
            self.send_header('Content-Length', '0')
            self.end_headers()

        def _ler_corpo(self):
            tamanho = int(self.headers.get('Content-Length') or 0)
            return self.rfile.read(tamanho) if tamanho else b''

        def do_GET(self):
            partes = urlparse(self.path)
            if partes.path in ('/', '/index.html'):
                self._responder(200, pagina_lista_sessoes(
                    interface.listar_sessoes(), erro=interface.erro))
            elif partes.path.startswith('/tabela/'):
                sessao_id = partes.path[len('/tabela/'):].strip('/')
                self._responder(200, pagina_tabela(
                    interface.estado(sessao_id)))
            elif partes.path == '/historico':
                q = parse_qs(partes.query)
                codigo = (q.get('codigo') or [None])[0]
                variacao = (q.get('variacao') or [None])[0]
                consulta = None
                if codigo:
                    consulta = {'codigo': codigo, 'variacao': variacao,
                                'resultado': interface.consultar_preco(
                                    codigo, variacao)}
                self._responder(200, pagina_historico(interface.historico(),
                                                      consulta))
            elif partes.path == '/monitoramento':
                self._responder(200, pagina_monitoramento(
                    interface.monitoramento()))
            else:
                self._responder(404, '<h1>Não encontrado</h1>')

        def _destino_sessao(self, sessao_id=None):
            """Para onde voltar depois de decidir/publicar: a página da sessão."""
            sessao = interface.sessao_atual
            if sessao_id:
                sessao = interface.sessoes.carregar(sessao_id) or sessao
            if sessao is not None:
                return f'/tabela/{sessao.id}'
            return '/'

        def _decidir(self, campos, sessao_id=None):
            chave = (campos.get('chave') or [''])[0]
            decisao = (campos.get('decisao') or [''])[0]
            preco = (campos.get('preco') or [''])[0]
            try:
                interface.decidir(chave, decisao, preco_texto=preco,
                                  sessao_id=sessao_id)
            except ValueError as exc:
                interface.erro = str(exc)

        def _publicar(self, sessao_id=None):
            try:
                interface.publicar(sessao_id=sessao_id)
            except ValueError as exc:
                interface.erro = str(exc)

        def do_POST(self):
            partes = urlparse(self.path)
            corpo = self._ler_corpo()
            try:
                if partes.path == '/upload':
                    nome, dados = extrair_arquivo_multipart(
                        corpo, self.headers.get('Content-Type'))
                    if nome is None:
                        interface.erro = 'Nenhum arquivo enviado.'
                        self._redirecionar('/')
                    else:
                        try:
                            interface.receber_upload(nome, dados)
                        except Exception:
                            pass  # o erro já está em interface.erro
                        self._redirecionar(self._destino_sessao())
                elif partes.path == '/decidir':
                    campos = parse_qs(corpo.decode('utf-8', 'replace'))
                    self._decidir(campos)
                    self._redirecionar(self._destino_sessao())
                elif partes.path == '/publicar':
                    self._publicar()
                    self._redirecionar(self._destino_sessao())
                elif partes.path.startswith('/tabela/'):
                    resto = partes.path[len('/tabela/'):].strip('/').split('/')
                    if len(resto) == 2 and resto[1] == 'decidir':
                        campos = parse_qs(corpo.decode('utf-8', 'replace'))
                        self._decidir(campos, sessao_id=resto[0])
                        self._redirecionar(self._destino_sessao(resto[0]))
                    elif len(resto) == 2 and resto[1] == 'publicar':
                        self._publicar(sessao_id=resto[0])
                        self._redirecionar(self._destino_sessao(resto[0]))
                    else:
                        self._responder(404, '<h1>Não encontrado</h1>')
                else:
                    self._responder(404, '<h1>Não encontrado</h1>')
            except Exception as exc:  # erro inesperado: mostra na página
                interface.erro = f'Erro interno: {exc}'
                self._redirecionar('/')

    return WebHandler


def servir(porta=8000, base='precos.db', diretorio=None, erp_endpoint=None,
           erp_token=None, host='127.0.0.1', perfis_dir=None):
    """Sobe a interface web de conferência. Bloqueia até Ctrl+C."""
    interface = Interface(base=base, diretorio=diretorio,
                          erp_endpoint=erp_endpoint, erp_token=erp_token,
                          perfis_dir=perfis_dir)
    servidor = ThreadingHTTPServer((host, porta), criar_handler(interface))
    print(f'Interface de conferência em http://{host}:{porta}/ '
          f'(base: {base}) — Ctrl+C para parar.')
    if erp_endpoint:
        print(f'Publicação também envia ao ERP: {erp_endpoint}')
    try:
        servidor.serve_forever()
    finally:
        servidor.server_close()
