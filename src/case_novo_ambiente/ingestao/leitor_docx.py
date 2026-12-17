"""Leitor de Word (python-docx): tabelas do documento -> lista de dicts.

Lê todas as tabelas do documento; a primeira linha de cada tabela é o
cabeçalho (mesmos nomes aceitos pelo leitor de planilha). Texto fora de
tabelas é ignorado — a tabela de preços vem em tabela, não em parágrafo.
"""
from pathlib import Path

import docx

from .leitor_planilha import _CABECALHOS, _normaliza_cabecalho


def ler_docx(caminho):
    """Lê as tabelas do DOCX e devolve [{'codigo': ..., ...}, ...]."""
    documento = docx.Document(str(Path(caminho)))
    out = []
    for tabela in documento.tables:
        linhas = [[cel.text.strip() for cel in linha.cells] for linha in tabela.rows]
        if not linhas:
            continue
        cabecalho = [_CABECALHOS.get(_normaliza_cabecalho(c), _normaliza_cabecalho(c))
                     for c in linhas[0]]
        for valores in linhas[1:]:
            if all(v == '' for v in valores):
                continue
            linha = {chave: valor for chave, valor in zip(cabecalho, valores)
                     if chave and valor != ''}
            if linha:
                out.append(linha)
    return out
