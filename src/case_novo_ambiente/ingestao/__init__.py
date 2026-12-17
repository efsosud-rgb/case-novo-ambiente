"""Ingestão: detecta o tipo de arquivo e despacha para o leitor certo.

A IA lê qualquer tipo de arquivo — PDF, planilha, CSV, Word ou imagem.
Cada leitor devolve a matéria-prima do seu formato; a classificação e os
parsers (``classificacao`` e ``parsers``) transformam isso em linhas de preço.
"""
from pathlib import Path

from .leitor_pdf import ler_pdf
from .leitor_planilha import ler_planilha
from .leitor_csv import ler_csv
from .leitor_docx import ler_docx
from .leitor_imagem import ler_imagem

# Extensão -> tipo interno. A detecção por conteúdo (magic bytes) confirma
# PDF e ZIP (XLSX/DOCX) quando a extensão falta ou mente.
POR_EXTENSAO = {
    '.pdf': 'pdf',
    '.xlsx': 'planilha', '.xls': 'planilha', '.ods': 'planilha',
    '.csv': 'csv', '.tsv': 'csv',
    '.docx': 'docx', '.doc': 'docx',
    '.png': 'imagem', '.jpg': 'imagem', '.jpeg': 'imagem',
    '.webp': 'imagem', '.tif': 'imagem', '.tiff': 'imagem', '.bmp': 'imagem',
}

__all__ = ['detectar_tipo', 'ler_arquivo', 'POR_EXTENSAO']


def detectar_tipo(caminho):
    """Devolve o tipo interno do arquivo ('pdf', 'planilha', 'csv', 'docx', 'imagem').

    Usa a extensão primeiro e confirma com os magic bytes quando possível
    (PDF começa com %PDF; XLSX/DOCX são ZIP).
    """
    caminho = Path(caminho)
    tipo = POR_EXTENSAO.get(caminho.suffix.lower())
    try:
        with open(caminho, 'rb') as f:
            inicio = f.read(8)
    except OSError:
        inicio = b''
    if inicio.startswith(b'%PDF'):
        return 'pdf'
    if inicio.startswith(b'PK\x03\x04'):
        # ZIP: XLSX ou DOCX — a extensão decide; sem ela, assume planilha.
        if tipo in ('planilha', 'docx'):
            return tipo
        return 'planilha'
    if tipo:
        return tipo
    raise ValueError(f'Não foi possível identificar o tipo do arquivo: {caminho}')


def ler_arquivo(caminho):
    """Lê o arquivo e devolve (tipo, conteúdo).

    O conteúdo depende do tipo:
      pdf      -> fitz.Document (aberto)
      planilha -> lista de dicts (uma por linha da tabela)
      csv      -> lista de dicts (uma por linha)
      docx     -> lista de dicts (uma por linha de tabela do documento)
      imagem   -> lista de tokens OCR {'text','x','y','conf'}
    Levanta ValueError para tipo desconhecido e FileNotFoundError se não existe.
    """
    caminho = Path(caminho)
    if not caminho.exists():
        raise FileNotFoundError(f'Arquivo não encontrado: {caminho}')
    tipo = detectar_tipo(caminho)
    if tipo == 'pdf':
        return tipo, ler_pdf(caminho)
    if tipo == 'planilha':
        return tipo, ler_planilha(caminho)
    if tipo == 'csv':
        return tipo, ler_csv(caminho)
    if tipo == 'docx':
        return tipo, ler_docx(caminho)
    if tipo == 'imagem':
        return tipo, ler_imagem(caminho)
    raise ValueError(f'Tipo não suportado: {tipo}')
