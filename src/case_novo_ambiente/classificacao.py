"""Classificação: que formato/layout é este arquivo — e esta página?

A IA não pede ao fornecedor um formato específico: ela identifica o que
chegou e escolhe o extrator certo. Para PDF, a classificação é por página,
porque o PDF de exemplo mistura três formatos num só arquivo.
"""
from pathlib import Path

from .ingestao import detectar_tipo
from .ingestao.leitor_pdf import pagina_tem_texto, palavras_da_pagina
from .util import COD_RE

# Layouts de página de PDF.
LAYOUT_GRADE = 'grade'        # tabela em grade (código + colunas de preço)
LAYOUT_LISTA = 'lista'        # lista livre com líderes pontilhados
LAYOUT_IMAGEM = 'imagem'      # página em imagem, sem camada de texto
LAYOUT_CAPA = 'capa'          # capa / condições gerais (sem preços)


def classificar_arquivo(caminho):
    """Devolve o tipo do arquivo ('pdf', 'planilha', 'csv', 'docx', 'imagem')."""
    return detectar_tipo(Path(caminho))


def classificar_pagina_pdf(pagina):
    """Classifica uma página de PDF em 'grade', 'lista', 'imagem' ou 'capa'.

    Heurísticas (medidas no PDF de exemplo):
      - sem camada de texto -> 'imagem' (precisa de OCR);
      - cabeçalho de grade ('Código' + 'Grade 1') ou vários códigos com
        preços em colunas alinhadas -> 'grade';
      - códigos seguidos de '·' (ex.: 'BAS-180 · 180 x 95 cm') -> 'lista';
      - o resto (capa, condições gerais) -> 'capa'.
    """
    texto = pagina.get_text()
    if not pagina_tem_texto(pagina):
        return LAYOUT_IMAGEM
    if 'Código' in texto and 'Grade 1' in texto:
        return LAYOUT_GRADE
    palavras = palavras_da_pagina(pagina)
    codigos = [p for p in palavras if COD_RE.match(p[4])]
    if codigos:
        # lista livre: o código vem seguido de '·' na mesma linha
        # (ex.: 'BAS-180 · 180 x 95 cm')
        import re as _re
        if any(_re.match(r'^[A-Z]{3}-\d{2,3}\s*·', ln.strip())
               for ln in texto.split('\n')):
            return LAYOUT_LISTA
        # grade: vários códigos e preços com R$ na página
        if texto.count('R$') >= 5 and len(codigos) >= 3:
            return LAYOUT_GRADE
        return LAYOUT_LISTA
    return LAYOUT_CAPA
