"""Base de preços (SQLite): o "ERP" de demonstração, versionado.

Cada publicação é uma versão. Nada é apagado: reverter cria uma NOVA
versão com o conteúdo de uma versão anterior — o histórico fica intacto
e dá para desfazer a reversão também. É a mesma ideia da trilha de
auditoria: quem aprovou, quando, qual versão da tabela, o que mudou.
"""
import sqlite3
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS versoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    numero INTEGER NOT NULL UNIQUE,
    criado_em TEXT NOT NULL,
    arquivo_origem TEXT,
    tabela_n TEXT,
    fornecedor TEXT,
    criado_por TEXT,
    n_linhas INTEGER,
    reversao_de INTEGER
);
CREATE TABLE IF NOT EXISTS precos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    versao INTEGER NOT NULL REFERENCES versoes(numero),
    codigo TEXT NOT NULL,
    produto TEXT,
    config TEXT,
    medidas TEXT,
    variacao TEXT,
    preco REAL,
    vigencia_de TEXT,
    vigencia_ate TEXT,
    fonte TEXT
);
CREATE TABLE IF NOT EXISTS auditoria (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quando TEXT NOT NULL,
    quem TEXT,
    acao TEXT NOT NULL,
    detalhe TEXT,
    versao INTEGER
);
CREATE TABLE IF NOT EXISTS metricas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    quando TEXT NOT NULL,
    versao INTEGER NOT NULL,
    arquivo_origem TEXT,
    fornecedor TEXT,
    tabela_n TEXT,
    tempo_seg REAL,
    n_linhas INTEGER,
    n_automaticas INTEGER,
    n_excecoes INTEGER,
    n_publicadas INTEGER,
    n_rejeitadas INTEGER
);
CREATE INDEX IF NOT EXISTS idx_precos_codigo ON precos(codigo, variacao, versao);
"""


def _agora():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def conectar(caminho):
    """Abre (e cria, se preciso) a base SQLite. Devolve a conexão."""
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(caminho))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def ultima_versao(conn):
    row = conn.execute('SELECT MAX(numero) AS n FROM versoes').fetchone()
    return row['n'] or 0


def publicar_versao(conn, linhas, arquivo_origem='', tabela_n='', fornecedor='',
                    criado_por='', reversao_de=None, quando=None):
    """Grava as linhas como uma nova versão. Devolve o número da versão."""
    numero = ultima_versao(conn) + 1
    quando = quando or _agora()
    conn.execute(
        'INSERT INTO versoes (numero, criado_em, arquivo_origem, tabela_n, '
        'fornecedor, criado_por, n_linhas, reversao_de) VALUES (?,?,?,?,?,?,?,?)',
        (numero, quando, arquivo_origem, tabela_n, fornecedor, criado_por,
         len(linhas), reversao_de))
    for ln in linhas:
        conn.execute(
            'INSERT INTO precos (versao, codigo, produto, config, medidas, '
            'variacao, preco, vigencia_de, vigencia_ate, fonte) '
            'VALUES (?,?,?,?,?,?,?,?,?,?)',
            (numero, ln.codigo, ln.produto, ln.config, ln.medidas, ln.variacao,
             ln.preco, ln.vigencia_de, ln.vigencia_ate, ln.fonte))
    conn.commit()
    return numero


def linhas_da_versao(conn, numero):
    """Devolve as linhas de uma versão como lista de dicts."""
    rows = conn.execute(
        'SELECT * FROM precos WHERE versao = ? ORDER BY codigo, variacao',
        (numero,)).fetchall()
    return [dict(r) for r in rows]


def reverter(conn, numero_origem, criado_por='', quando=None):
    """Reverte para uma versão anterior, criando uma NOVA versão com o
    conteúdo dela. Devolve o número da nova versão.

    Levanta ValueError se a versão de origem não existe.
    """
    origem = conn.execute('SELECT * FROM versoes WHERE numero = ?',
                          (numero_origem,)).fetchone()
    if origem is None:
        raise ValueError(f'Versão {numero_origem} não existe.')
    linhas = linhas_da_versao(conn, numero_origem)
    from .modelos import LinhaPreco
    objs = [LinhaPreco(codigo=r['codigo'], produto=r['produto'] or '',
                       config=r['config'] or '', medidas=r['medidas'] or '',
                       variacao=r['variacao'] or '', preco=r['preco'],
                       vigencia_de=r['vigencia_de'] or '',
                       vigencia_ate=r['vigencia_ate'] or '',
                       fonte=r['fonte'] or '') for r in linhas]
    nova = publicar_versao(
        conn, objs, arquivo_origem=origem['arquivo_origem'] or '',
        tabela_n=origem['tabela_n'] or '', fornecedor=origem['fornecedor'] or '',
        criado_por=criado_por, reversao_de=numero_origem, quando=quando or _agora())
    return nova


def preco_vigente(conn, codigo, variacao=None, data=None):
    """Preço vigente de um produto (última versão que o contém).

    Se ``variacao`` for dada, filtra por ela. ``data`` (dd/mm/aaaa) filtra
    pela vigência; sem ela, vale a última versão. Devolve o dict da linha
    ou None.
    """
    sql = ('SELECT * FROM precos WHERE codigo = ? '
           'AND versao = (SELECT MAX(versao) FROM precos WHERE codigo = ?)')
    params = [codigo, codigo]
    if variacao:
        sql += ' AND variacao = ?'
        params.append(variacao)
    if data:
        sql += ' AND (vigencia_de = "" OR vigencia_de <= ?) AND (vigencia_ate = "" OR vigencia_ate >= ?)'
        params += [data, data]
    sql += ' ORDER BY variacao LIMIT 1'
    row = conn.execute(sql, params).fetchone()
    return dict(row) if row else None


def preco_anterior(conn, codigo, variacao=None):
    """Último preço publicado de um produto (para a validação de histórico).

    Tenta a variação exata e, se não achar, por prefixo da grade
    ('Grade 2 — Bouclé e chenille' -> 'Grade 2'), como a consulta da
    interface web. Devolve o dict da linha ou None.
    """
    p = preco_vigente(conn, codigo, variacao)
    if p is not None or not variacao:
        return p
    grade = variacao.split(' — ')[0]
    row = conn.execute(
        'SELECT * FROM precos WHERE codigo = ? AND variacao LIKE ? '
        'AND versao = (SELECT MAX(versao) FROM precos WHERE codigo = ?) '
        'ORDER BY variacao LIMIT 1',
        (codigo, grade + '%', codigo)).fetchone()
    return dict(row) if row else None


def listar_versoes(conn):
    """Lista as versões (mais recente primeiro), como lista de dicts."""
    rows = conn.execute(
        'SELECT * FROM versoes ORDER BY numero DESC').fetchall()
    return [dict(r) for r in rows]
