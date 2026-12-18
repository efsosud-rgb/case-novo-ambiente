"""Backup e restauração da base SQLite (cópia consistente).

O backup usa a API de backup do próprio SQLite (``Connection.backup``),
que copia a base de forma consistente mesmo com a base em uso — não é
um ``cp`` do arquivo. A restauração preserva a base atual como
``<base>.bak`` antes de substituir, e valida o backup antes de tocar
em qualquer coisa: ele precisa ser uma base de preços válida (tabelas
``versoes``, ``precos``, ``auditoria`` e ``metricas``).
"""
import shutil
import sqlite3
from pathlib import Path

TABELAS_ESPERADAS = {'versoes', 'precos', 'auditoria', 'metricas'}


def eh_base_valida(caminho):
    """True se o arquivo é uma base de preços válida (tem as 4 tabelas)."""
    caminho = Path(caminho)
    if not caminho.exists():
        return False
    try:
        conn = sqlite3.connect(f'file:{caminho}?mode=ro', uri=True)
        try:
            tabelas = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            conn.close()
    except sqlite3.Error:
        return False
    return TABELAS_ESPERADAS <= tabelas


def fazer_backup(origem, destino):
    """Copia consistente de ``origem`` para ``destino``. Devolve o destino.

    Levanta FileNotFoundError se a base não existe e ValueError se ela
    não é uma base de preços válida.
    """
    origem, destino = Path(origem), Path(destino)
    if not origem.exists():
        raise FileNotFoundError(f'Base não encontrada: {origem}')
    if not eh_base_valida(origem):
        raise ValueError(f'{origem} não é uma base de preços válida.')
    destino.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(str(origem))
    dst = sqlite3.connect(str(destino))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return destino


def restaurar(backup, destino):
    """Restaura ``backup`` em ``destino``. Devolve (destino, preservado).

    A base atual, quando existe, é preservada como ``<destino>.bak``
    antes de ser substituída. Levanta FileNotFoundError se o backup não
    existe e ValueError se ele não é uma base de preços válida. Nada é
    alterado quando a validação falha.
    """
    backup, destino = Path(backup), Path(destino)
    if not backup.exists():
        raise FileNotFoundError(f'Backup não encontrado: {backup}')
    if not eh_base_valida(backup):
        raise ValueError(f'{backup} não é um backup válido.')
    preservado = None
    if destino.exists():
        preservado = Path(str(destino) + '.bak')
        shutil.copyfile(destino, preservado)
    shutil.copyfile(backup, destino)
    return destino, preservado
