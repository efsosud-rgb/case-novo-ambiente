"""Leitor de imagem (PNG/JPG/...): OCR direto do arquivo.

Uma foto ou um print da tabela de preços também é entrada válida: a IA lê
por OCR e o parser de OCR monta as linhas. Devolve a lista de tokens
``{'text', 'x', 'y', 'conf'}`` — a mesma saída do OCR de página de PDF.
"""
from pathlib import Path

from .leitor_ocr import ocr_imagem


def ler_imagem(caminho):
    """Roda o OCR na imagem e devolve os tokens. Levanta RuntimeError sem OCR."""
    tokens, metodo = ocr_imagem(Path(caminho))
    if tokens is None:
        raise RuntimeError(f'Não foi possível ler a imagem por OCR: {metodo}')
    return tokens
