"""Trilha de auditoria: quem fez o quê, quando, em qual versão.

Tudo que muda a base de preços passa por aqui: publicação, reversão e
decisões da revisão. A auditoria vive na mesma base SQLite (tabela
``auditoria``) e pode também ser espelhada num arquivo JSONL.
"""
import json
from pathlib import Path

from .base_precos import _agora


def registrar(conn, acao, detalhe='', quem='', versao=None, quando=None,
              arquivo_jsonl=None):
    """Registra um evento de auditoria. Devolve o id do registro."""
    quando = quando or _agora()
    cur = conn.execute(
        'INSERT INTO auditoria (quando, quem, acao, detalhe, versao) '
        'VALUES (?,?,?,?,?)', (quando, quem, acao, detalhe, versao))
    conn.commit()
    if arquivo_jsonl:
        registro = {'quando': quando, 'quem': quem, 'acao': acao,
                    'detalhe': detalhe, 'versao': versao}
        with open(arquivo_jsonl, 'a', encoding='utf-8') as f:
            f.write(json.dumps(registro, ensure_ascii=False) + '\n')
    return cur.lastrowid


def listar(conn, versao=None, limite=100):
    """Lista os eventos de auditoria (mais recentes primeiro)."""
    if versao is None:
        rows = conn.execute(
            'SELECT * FROM auditoria ORDER BY id DESC LIMIT ?', (limite,)).fetchall()
    else:
        rows = conn.execute(
            'SELECT * FROM auditoria WHERE versao = ? ORDER BY id DESC LIMIT ?',
            (versao, limite)).fetchall()
    return [dict(r) for r in rows]
