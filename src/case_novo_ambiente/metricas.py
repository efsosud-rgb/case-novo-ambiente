"""Métricas e monitoramento: o que cada tabela custou e o que devolveu.

Por tabela processada (uma linha por publicação), registra:
  - tempo do recebimento à publicação (segundos);
  - % de linhas automáticas (sem conferência humana);
  - nº de exceções e nº de preços publicados.

É o que o item "Mês 3 · Escala" do roadmap pede: medir para decidir
onde investir — se o gargalo é a extração, a conferência ou a publicação.
"""
from datetime import datetime

from .base_precos import _agora


def registrar(conn, versao, arquivo_origem='', fornecedor='', tabela_n='',
              tempo_seg=None, n_linhas=0, n_automaticas=0, n_excecoes=0,
              n_publicadas=0, n_rejeitadas=0, quando=None):
    """Registra a métrica de uma publicação. Devolve o id do registro."""
    quando = quando or _agora()
    cur = conn.execute(
        'INSERT INTO metricas (quando, versao, arquivo_origem, fornecedor, '
        'tabela_n, tempo_seg, n_linhas, n_automaticas, n_excecoes, '
        'n_publicadas, n_rejeitadas) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
        (quando, versao, arquivo_origem, fornecedor, tabela_n, tempo_seg,
         n_linhas, n_automaticas, n_excecoes, n_publicadas, n_rejeitadas))
    conn.commit()
    return cur.lastrowid


def listar(conn, limite=50):
    """Lista as métricas (mais recentes primeiro)."""
    rows = conn.execute(
        'SELECT * FROM metricas ORDER BY id DESC LIMIT ?', (limite,)).fetchall()
    return [dict(r) for r in rows]


def resumo(conn):
    """Agregados das métricas. Devolve um dict com os números principais."""
    row = conn.execute(
        'SELECT COUNT(*) AS n_tabelas, '
        'COALESCE(SUM(n_linhas), 0) AS linhas, '
        'COALESCE(SUM(n_automaticas), 0) AS automaticas, '
        'COALESCE(SUM(n_excecoes), 0) AS excecoes, '
        'COALESCE(SUM(n_publicadas), 0) AS publicadas, '
        'COALESCE(SUM(n_rejeitadas), 0) AS rejeitadas, '
        'COALESCE(AVG(tempo_seg), 0) AS tempo_medio_seg '
        'FROM metricas').fetchone()
    d = dict(row)
    n_tabelas = d['n_tabelas'] or 0
    linhas = d['linhas'] or 0
    d['pct_automaticas'] = (100.0 * d['automaticas'] / linhas) if linhas else 0.0
    d['excecoes_por_tabela'] = (d['excecoes'] / n_tabelas) if n_tabelas else 0.0
    d['tempo_medio_min'] = (d['tempo_medio_seg'] or 0) / 60.0
    return d


def tempo_desde(inicio):
    """Segundos entre um instante ISO ('%Y-%m-%d %H:%M:%S') e agora.

    ``inicio`` pode ser datetime ou string ISO. Devolve None sem início.
    """
    if inicio is None:
        return None
    if isinstance(inicio, str):
        inicio = datetime.strptime(inicio, '%Y-%m-%d %H:%M:%S')
    return max(0.0, (datetime.now() - inicio).total_seconds())
