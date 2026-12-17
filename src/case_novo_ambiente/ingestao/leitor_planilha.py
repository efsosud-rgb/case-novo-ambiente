"""Leitor de planilha (openpyxl): XLSX/ODS -> lista de dicts.

Lê a primeira aba com dados (ou a aba chamada 'Preços', se existir) e
devolve uma linha por linha da tabela, com as chaves normalizadas a partir
do cabeçalho. Cabeçalhos aceitos (sem acento, minúsculos):

    codigo, produto, configuracao, descricao, medidas, variacao,
    preco, preco_original, vigencia_de, vigencia_ate, fonte

Valores numéricos de preço já vêm como número; texto 'R$ 1.234,50' também
é aceito e normalizado depois, no parser.
"""
from pathlib import Path

import openpyxl

_CABECALHOS = {
    'codigo': 'codigo', 'código': 'codigo', 'cod': 'codigo',
    'produto': 'produto', 'item': 'produto',
    'configuracao': 'config', 'configuração': 'config', 'config': 'config',
    'descricao': 'descricao', 'descrição': 'descricao',
    'medidas': 'medidas', 'medida': 'medidas', 'dimensoes': 'medidas',
    'medidas (cm)': 'medidas',
    'variacao': 'variacao', 'variação': 'variacao', 'grade': 'variacao',
    'acabamento': 'variacao', 'material': 'variacao',
    'preco': 'preco', 'preço': 'preco', 'valor': 'preco',
    'preço (r$)': 'preco', 'preco (r$)': 'preco', 'preço (r': 'preco',
    'preco_original': 'preco_original', 'preço no original': 'preco_original',
    'vigencia_de': 'vigencia_de', 'vigência de': 'vigencia_de', 'de': 'vigencia_de',
    'vigencia_ate': 'vigencia_ate', 'vigência até': 'vigencia_ate', 'ate': 'vigencia_ate',
    'fonte': 'fonte',
}


def _normaliza_cabecalho(valor):
    if valor is None:
        return ''
    return str(valor).strip().lower()


def ler_planilha(caminho):
    """Lê a planilha e devolve [{'codigo': ..., 'produto': ..., ...}, ...]."""
    wb = openpyxl.load_workbook(Path(caminho), data_only=True)
    ws = wb['Preços'] if 'Preços' in wb.sheetnames else wb.active
    linhas = list(ws.iter_rows(values_only=True))
    if not linhas:
        return []
    cabecalho = [_CABECALHOS.get(_normaliza_cabecalho(c), _normaliza_cabecalho(c))
                 for c in linhas[0]]
    out = []
    for valores in linhas[1:]:
        if all(v is None or str(v).strip() == '' for v in valores):
            continue
        linha = {}
        for chave, valor in zip(cabecalho, valores):
            if chave:
                linha[chave] = valor
        if linha:
            out.append(linha)
    return out
