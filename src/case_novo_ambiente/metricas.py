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


def _resumo_de(rows):
    """Agregados de uma lista de registros de métricas (dicts)."""
    n_tabelas = len(rows)
    linhas = sum(r['n_linhas'] or 0 for r in rows)
    automaticas = sum(r['n_automaticas'] or 0 for r in rows)
    excecoes = sum(r['n_excecoes'] or 0 for r in rows)
    publicadas = sum(r['n_publicadas'] or 0 for r in rows)
    tempos = [r['tempo_seg'] for r in rows if r.get('tempo_seg') is not None]
    return {
        'n_tabelas': n_tabelas,
        'linhas': linhas,
        'automaticas': automaticas,
        'excecoes': excecoes,
        'publicadas': publicadas,
        'pct_automaticas': (100.0 * automaticas / linhas) if linhas else 0.0,
        'taxa_excecoes': (100.0 * excecoes / linhas) if linhas else 0.0,
        'tempo_medio_min': (sum(tempos) / len(tempos) / 60.0) if tempos else 0.0,
    }


def resumo_por_fornecedor(conn):
    """Um resumo por fornecedor. Sem fornecedor, agrupa em '(sem fornecedor)'."""
    rows = listar(conn, limite=10000)
    grupos = {}
    for r in rows:
        chave = (r.get('fornecedor') or '').strip() or '(sem fornecedor)'
        grupos.setdefault(chave, []).append(r)
    return {fornecedor: _resumo_de(rs)
            for fornecedor, rs in sorted(grupos.items())}


def resumo_por_periodo(conn):
    """Um resumo por mês (``quando`` no formato aaaa-mm-dd hh:mm:ss)."""
    rows = listar(conn, limite=10000)
    grupos = {}
    for r in rows:
        periodo = (r.get('quando') or '')[:7] or '(sem data)'
        grupos.setdefault(periodo, []).append(r)
    return {periodo: _resumo_de(rs)
            for periodo, rs in sorted(grupos.items())}


def alertas(conn, limiar_automaticas=80, limiar_tempo=30):
    """Fornecedores para investigar.

    Sinaliza quando a % de linhas automáticas cai abaixo do limiar ou o
    tempo médio por tabela sobe acima do limiar (minutos): é o sintoma
    típico de um formato de fornecedor que mudou.
    """
    resultado = []
    for fornecedor, r in resumo_por_fornecedor(conn).items():
        motivos = []
        if r['n_tabelas'] and r['pct_automaticas'] < limiar_automaticas:
            motivos.append(
                f'% de linhas automáticas {r["pct_automaticas"]:.0f}% '
                f'< {limiar_automaticas}%')
        if r['tempo_medio_min'] > limiar_tempo:
            motivos.append(
                f'tempo médio por tabela {r["tempo_medio_min"]:.0f} min '
                f'> {limiar_tempo} min')
        if motivos:
            resultado.append({
                'fornecedor': fornecedor,
                'status': 'investigar',
                'motivos': motivos,
                'pct_automaticas': r['pct_automaticas'],
                'tempo_medio_min': r['tempo_medio_min'],
                'n_tabelas': r['n_tabelas'],
            })
    return resultado


def painel(conn, limiar_automaticas=80, limiar_tempo=30):
    """O painel de monitoramento completo: geral, por fornecedor, por
    período e alertas. É o que o CLI e a página web mostram."""
    return {
        'geral': resumo(conn),
        'por_fornecedor': resumo_por_fornecedor(conn),
        'por_periodo': resumo_por_periodo(conn),
        'alertas': alertas(conn, limiar_automaticas, limiar_tempo),
    }
