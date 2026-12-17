"""Leitor de CSV (stdlib): detecção de delimitador e cabeçalho.

Aceita ';' ou ',' (o Sniffer decide) e os mesmos cabeçalhos do leitor de
planilha. Devolve uma lista de dicts, uma por linha.
"""
import csv
from pathlib import Path

from .leitor_planilha import _CABECALHOS, _normaliza_cabecalho


def ler_csv(caminho):
    """Lê o CSV e devolve [{'codigo': ..., 'produto': ..., ...}, ...]."""
    caminho = Path(caminho)
    with open(caminho, newline='', encoding='utf-8-sig') as f:
        amostra = f.read(4096)
        f.seek(0)
        try:
            dialeto = csv.Sniffer().sniff(amostra, delimiters=';,')
        except csv.Error:
            dialeto = csv.excel
            dialeto.delimiter = ';'
        leitor = csv.DictReader(f, dialect=dialeto)
        out = []
        for linha in leitor:
            normalizada = {}
            for chave, valor in linha.items():
                if chave is None:
                    continue
                chave_norm = _CABECALHOS.get(_normaliza_cabecalho(chave),
                                             _normaliza_cabecalho(chave))
                if valor is not None and str(valor).strip() != '':
                    normalizada[chave_norm] = valor
            if normalizada:
                out.append(normalizada)
    return out
