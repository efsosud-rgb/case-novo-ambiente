"""Leitor de PDF (PyMuPDF): texto, palavras com posição e renderização.

O PDF é o formato mais traiçoeiro do case: a mesma tabela pode ter camada
de texto (p. 2-4) ou ser só imagem (p. 5). Este módulo só lê — quem decide
o que fazer com cada página é ``classificacao``.
"""
from pathlib import Path

import fitz  # PyMuPDF


def ler_pdf(caminho):
    """Abre o PDF e devolve o fitz.Document."""
    return fitz.open(Path(caminho))


def pagina_tem_texto(pagina):
    """True se a página tem camada de texto extraível."""
    return bool(pagina.get_text().strip())


def palavras_da_pagina(pagina):
    """Lista de (x0, y0, x1, y1, texto) das palavras da página."""
    return [(x0, y0, x1, y1, texto) for x0, y0, x1, y1, texto, *_ in
            pagina.get_text('words')]


def linhas_visuais(pagina):
    """Agrupa as palavras em linhas visuais (tolerância de 3 pt em y).

    Reaproveitado do protótipo: a extração da grade depende de saber quais
    palavras estão na mesma linha e onde cada uma começa/termina.
    """
    linhas = {}
    for x0, y0, x1, y1, texto in palavras_da_pagina(pagina):
        linhas.setdefault(round(y0 / 3), []).append((x0, y0, x1, y1, texto))
    out = []
    for _, palavras in sorted(linhas.items()):
        palavras.sort(key=lambda p: p[0])
        out.append(palavras)
    return out


def texto_da_pagina(pagina):
    return pagina.get_text()


def renderizar_pagina_png(doc, indice_pagina, caminho_saida, dpi=200):
    """Renderiza uma página como PNG (para OCR). Devolve o caminho."""
    pagina = doc[indice_pagina]
    pix = pagina.get_pixmap(dpi=dpi)
    pix.save(str(caminho_saida))
    return Path(caminho_saida)
