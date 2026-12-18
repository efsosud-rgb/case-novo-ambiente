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
import re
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
    tabela_n TEXT,
    vigencia_de TEXT,
    vigencia_ate TEXT,
    publicado_por TEXT
);
CREATE INDEX IF NOT EXISTS idx_erp_codigo ON precos_erp(codigo, variacao, id);
"""


def _agora():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _para_iso(data):
    """'2027-02-01' ou '01/02/2027' -> '2027-02-01'. None se inválida."""
    if not data:
        return None
    data = str(data).strip()
    if re.match(r'^\d{4}-\d{2}-\d{2}$', data):
        return data
    m = re.match(r'^(\d{2})/(\d{2})/(\d{4})$', data)
    if m:
        return f'{m.group(3)}-{m.group(2)}-{m.group(1)}'
    return None


def _vigencia_cobre(data_iso, vigencia_de, vigencia_ate):
    """True se a data (ISO) está dentro da vigência (dd/mm/aaaa).

    Vigência vazia vale sempre: sem 'de' não há início, sem 'até' não há fim.
    """
    de = _para_iso(vigencia_de)
    ate = _para_iso(vigencia_ate)
    if de and data_iso < de:
        return False
    if ate and data_iso > ate:
        return False
    return True


class ERP:
    """A base do ERP de demonstração."""

    def __init__(self, caminho='erp.db'):
        self.caminho = caminho
        self.conn = sqlite3.connect(caminho, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        # migração: bases criadas antes da vigência / do publicado_por
        # não têm as colunas
        cols = {r[1] for r in
                self.conn.execute('PRAGMA table_info(precos_erp)')}
        for col in ('vigencia_de', 'vigencia_ate', 'publicado_por'):
            if col not in cols:
                self.conn.execute(
                    f'ALTER TABLE precos_erp ADD COLUMN {col} TEXT')
        self.conn.commit()

    def close(self):
        self.conn.close()

    def receber(self, linhas, versao=None, fornecedor='', tabela_n='',
                publicado_por=''):
        """Grava as linhas recebidas (com vigência). Devolve quantas foram."""
        agora = _agora()
        n = 0
        for ln in linhas:
            self.conn.execute(
                'INSERT INTO precos_erp (quando, codigo, produto, variacao, '
                'preco, versao, fornecedor, tabela_n, vigencia_de, '
                'vigencia_ate, publicado_por) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                (agora, ln.get('codigo'), ln.get('produto'),
                 ln.get('variacao'), ln.get('preco'), versao,
                 fornecedor or ln.get('fonte', ''), tabela_n,
                 ln.get('vigencia_de') or '', ln.get('vigencia_ate') or '',
                 publicado_por))
            n += 1
        self.conn.commit()
        return n

    def preco_vigente(self, codigo, variacao=None, data=None):
        """Preço vigente de um produto. Devolve dict ou None.

        Sem ``data``: o último preço recebido (o que está "em vigor" no
        cadastro). Com ``data`` ('2027-02-01' ou '01/02/2027'): o último
        preço cuja vigência cobre essa data — é o que faz a ALE-65 Freijó
        valer R$ 1.390,00 até 31/01/2027 e R$ 1.650,00 a partir de
        01/02/2027. A variação guardada inclui o nome do tecido
        ('Grade 2 — Bouclé e chenille'); se a busca exata não achar nada,
        tenta por prefixo ('Grade 2').
        """
        data_iso = _para_iso(data) if data else None
        if variacao:
            rows = self.conn.execute(
                'SELECT * FROM precos_erp WHERE codigo=? AND variacao=? '
                'ORDER BY id DESC', (codigo, variacao)).fetchall()
            if not rows:
                rows = self.conn.execute(
                    'SELECT * FROM precos_erp WHERE codigo=? AND variacao LIKE ? '
                    'ORDER BY id DESC', (codigo, variacao + '%')).fetchall()
        else:
            rows = self.conn.execute(
                'SELECT * FROM precos_erp WHERE codigo=? '
                'ORDER BY id DESC', (codigo,)).fetchall()
        for row in rows:
            d = dict(row)
            if data_iso is None or _vigencia_cobre(
                    data_iso, d.get('vigencia_de'), d.get('vigencia_ate')):
                return d
        return None

    def listar_precos(self):
        """Preço vigente de cada (codigo, variacao, vigencia_de).

        A vigência faz parte da chave: a ALE-65 Freijó aparece duas vezes
        (promoção até 31/01/2027 e preço cheio a partir de 01/02/2027),
        cada uma com seu preço.
        """
        rows = self.conn.execute(
            'SELECT codigo, produto, variacao, preco, quando, versao, '
            'fornecedor, tabela_n, publicado_por, '
            'vigencia_de, vigencia_ate '
            'FROM precos_erp WHERE id IN '
            '(SELECT MAX(id) FROM precos_erp '
            'GROUP BY codigo, variacao, vigencia_de) '
            'ORDER BY codigo, variacao, vigencia_de').fetchall()
        return [dict(r) for r in rows]

    def total_recebidos(self):
        return self.conn.execute('SELECT COUNT(*) FROM precos_erp').fetchone()[0]


def _pagina_html(erp):
    precos = erp.listar_precos()
    linhas = ''.join(
        f'<tr><td>{p["codigo"]}</td><td>{p["produto"] or ""}</td>'
        f'<td>{p["variacao"] or ""}</td>'
        f'<td>{p["preco"] if p["preco"] is not None else "—"}</td>'
        f'<td>{p.get("vigencia_de") or ""}'
        f'{" até " + p["vigencia_ate"] if p.get("vigencia_ate") else ""}</td>'
        f'<td>{p.get("fornecedor") or ""}'
        f'{" · tabela " + p["tabela_n"] if p.get("tabela_n") else ""}</td>'
        f'<td>{p.get("publicado_por") or ""}</td>'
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
            '<label>Data <input name="data" placeholder="2027-02-01"></label> '
            '<button type="submit">Consultar preço vigente</button></form>'
            '<p>Com data, o preço é o da vigência que cobre aquela data '
            '(ex.: ALE-65 Freijó vale R$ 1.390,00 até 31/01/2027 e '
            'R$ 1.650,00 a partir de 01/02/2027). Sem data, vale o último '
            'preço recebido.</p>'
            '<table><tr><th>Código</th><th>Produto</th><th>Variação</th>'
            '<th>Preço (R$)</th><th>Vigência</th><th>Fornecedor · tabela</th>'
            '<th>Publicado por</th><th>Recebido em</th></tr>'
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
                data = (q.get('data') or [None])[0]
                if not codigo:
                    self._responder(400, json.dumps({'erro': 'informe o codigo'}),
                                    'application/json')
                    return
                p = erp.preco_vigente(codigo, variacao, data=data)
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
                            tabela_n=dados.get('tabela_n', ''),
                            publicado_por=dados.get('publicado_por', ''))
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
