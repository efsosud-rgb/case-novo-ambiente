"""ERP de demonstração: um servidor HTTP local mínimo (stdlib).

Recebe o POST da publicação (o mesmo ``--api`` do comando ``publicar``),
guarda os preços na base própria (erp.db) e expõe a consulta do preço
vigente — por página HTML e por endpoint JSON.

Não é um ERP de verdade: é o "outro lado" do fluxo, para demonstrar
que a publicação sai do app e chega ao sistema de destino. Roda só em
localhost, sem autenticação (o token Bearer, quando enviado, é aceito
e registrado, sem validação).
"""
import json
import sqlite3
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

SCHEMA = """
CREATE TABLE IF NOT EXISTS precos_erp (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quando TEXT NOT NULL,
    codigo TEXT NOT NULL,
    produto TEXT,
    variacao TEXT,
    preco REAL,
    versao INTEGER,
    fornecedor TEXT,
    tabela_n TEXT
);
CREATE INDEX IF NOT EXISTS idx_erp_codigo ON precos_erp(codigo, variacao, id);
"""


def _agora():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


class ERP:
    """A base do ERP de demonstração."""

    def __init__(self, caminho='erp.db'):
        self.caminho = caminho
        self.conn = sqlite3.connect(caminho, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self):
        self.conn.close()

    def receber(self, linhas, versao=None, fornecedor='', tabela_n=''):
        """Grava as linhas recebidas. Devolve quantas foram gravadas."""
        agora = _agora()
        n = 0
        for ln in linhas:
            self.conn.execute(
                'INSERT INTO precos_erp (quando, codigo, produto, variacao, '
                'preco, versao, fornecedor, tabela_n) '
                'VALUES (?,?,?,?,?,?,?,?)',
                (agora, ln.get('codigo'), ln.get('produto'),
                 ln.get('variacao'), ln.get('preco'), versao,
                 fornecedor or ln.get('fonte', ''), tabela_n))
            n += 1
        self.conn.commit()
        return n

    def preco_vigente(self, codigo, variacao=None):
        """Preço vigente de um produto (o último recebido). Devolve dict ou None.

        A variação guardada inclui o nome do tecido
        ('Grade 2 — Bouclé e chenille'); se a busca exata não achar nada,
        tenta por prefixo ('Grade 2').
        """
        if variacao:
            row = self.conn.execute(
                'SELECT * FROM precos_erp WHERE codigo=? AND variacao=? '
                'ORDER BY id DESC LIMIT 1', (codigo, variacao)).fetchone()
            if row is None:
                row = self.conn.execute(
                    'SELECT * FROM precos_erp WHERE codigo=? AND variacao LIKE ? '
                    'ORDER BY id DESC LIMIT 1', (codigo, variacao + '%')).fetchone()
        else:
            row = self.conn.execute(
                'SELECT * FROM precos_erp WHERE codigo=? '
                'ORDER BY id DESC LIMIT 1', (codigo,)).fetchone()
        return dict(row) if row else None

    def listar_precos(self):
        """Preço vigente de cada (codigo, variacao)."""
        rows = self.conn.execute(
            'SELECT codigo, produto, variacao, preco, quando, versao '
            'FROM precos_erp WHERE id IN '
            '(SELECT MAX(id) FROM precos_erp GROUP BY codigo, variacao) '
            'ORDER BY codigo, variacao').fetchall()
        return [dict(r) for r in rows]

    def total_recebidos(self):
        return self.conn.execute('SELECT COUNT(*) FROM precos_erp').fetchone()[0]


def _pagina_html(erp):
    precos = erp.listar_precos()
    linhas = ''.join(
        f'<tr><td>{p["codigo"]}</td><td>{p["produto"] or ""}</td>'
        f'<td>{p["variacao"] or ""}</td>'
        f'<td>{p["preco"] if p["preco"] is not None else "—"}</td>'
        f'<td>{p["quando"]}</td></tr>'
        for p in precos)
    return ('<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">'
            '<title>ERP de demonstração — preços vigentes</title>'
            '<style>body{font-family:sans-serif;max-width:900px;margin:2em auto;'
            'padding:0 1em}table{border-collapse:collapse;width:100%}'
            'th,td{border:1px solid #ccc;padding:6px 8px;text-align:left}'
            'th{background:#eee}</style></head><body>'
            '<h1>ERP de demonstração</h1>'
            f'<p>{len(precos)} preço(s) vigente(s) · '
            f'{erp.total_recebidos()} registro(s) recebido(s) no total.</p>'
            '<form method="get" action="/api/preco">'
            '<label>Código <input name="codigo" required></label> '
            '<label>Variação <input name="variacao"></label> '
            '<button type="submit">Consultar preço vigente</button></form>'
            '<table><tr><th>Código</th><th>Produto</th><th>Variação</th>'
            '<th>Preço (R$)</th><th>Recebido em</th></tr>'
            f'{linhas}</table></body></html>')


def criar_handler(erp):
    """Handler HTTP com o ERP injetado (facilita os testes)."""

    class ERPHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # silêncio no console
            pass

        def _responder(self, status, corpo, tipo='text/html; charset=utf-8'):
            data = corpo.encode('utf-8') if isinstance(corpo, str) else corpo
            self.send_response(status)
            self.send_header('Content-Type', tipo)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            partes = urlparse(self.path)
            if partes.path == '/api/preco':
                q = parse_qs(partes.query)
                codigo = (q.get('codigo') or [None])[0]
                variacao = (q.get('variacao') or [None])[0]
                if not codigo:
                    self._responder(400, json.dumps({'erro': 'informe o codigo'}),
                                    'application/json')
                    return
                p = erp.preco_vigente(codigo, variacao)
                if not p:
                    self._responder(404, json.dumps({'erro': 'preço não encontrado'}),
                                    'application/json')
                    return
                self._responder(200, json.dumps(p, ensure_ascii=False),
                                'application/json')
            elif partes.path in ('/', '/index.html'):
                self._responder(200, _pagina_html(erp))
            else:
                self._responder(404, 'não encontrado')

        def do_POST(self):
            partes = urlparse(self.path)
            if partes.path != '/api/precos':
                self._responder(404, 'não encontrado')
                return
            tamanho = int(self.headers.get('Content-Length') or 0)
            try:
                dados = json.loads(self.rfile.read(tamanho) or b'{}')
            except json.JSONDecodeError:
                self._responder(400, json.dumps({'erro': 'JSON inválido'}),
                                'application/json')
                return
            linhas = dados.get('linhas') or []
            n = erp.receber(linhas, versao=dados.get('versao'),
                            fornecedor=dados.get('fornecedor', ''),
                            tabela_n=dados.get('tabela_n', ''))
            self._responder(200, json.dumps(
                {'recebidas': n, 'status': 'ok'}, ensure_ascii=False),
                'application/json')

    return ERPHandler


def servir(porta=9000, base='erp.db', host='127.0.0.1'):
    """Sobe o ERP de demonstração. Bloqueia até Ctrl+C."""
    erp = ERP(base)
    servidor = ThreadingHTTPServer((host, porta), criar_handler(erp))
    print(f'ERP de demonstração em http://{host}:{porta}/ '
          f'(base: {base}) — Ctrl+C para parar.')
    try:
        servidor.serve_forever()
    finally:
        servidor.server_close()
        erp.close()
