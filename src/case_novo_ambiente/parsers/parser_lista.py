"""Parser de lista livre (p. 4 do PDF de exemplo).

Listas com líderes pontilhados (mesas, cadeiras, aparadores), preços com e
sem centavos, "sob consulta" e um preço promocional numa linha solta.
A página traz ainda "Correções desta edição", que são devolvidas à parte
para a camada de regras aplicar como sobrescrita.

A sutileza central: na extração de texto, o preço nem sempre está na mesma
linha da variação — quando não cabe, ele "cai" para a linha seguinte
("Freijó . . ." / "R$ 6.850,00"). Por isso a variação fica pendente
(``pendente``) até a linha do preço.
"""
import re

from ..util import parse_brl

COD_LINHA_RE = re.compile(r'^([A-Z]{3}-\d{2,3})\s*·\s*(.+)$')
PRECO_LINHA_RE = re.compile(r'^(.+?)[\s.]{3,}(?:R\$\s*([\d.,]+)|sob consulta)\s*$')
VAR_SEM_PRECO_RE = re.compile(r'^(.+?)[\s.]{3,}\s*$')
PRECO_SOLTO_RE = re.compile(r'^R\$\s*([\d.,]+)\s*$')


def extrai_lista_livre(texto_pagina, num_pagina):
    """Extrai os produtos da lista livre. Retorna (itens, correcoes, promo_ate)."""
    linhas = [l.strip() for l in texto_pagina.split('\n')]
    itens = []
    correcoes = []
    promo_ate = None
    produto = None
    descricao = None
    codigo = None
    medidas = ''
    em_correcoes = False
    ultimo_item = None
    pendente = None  # (variacao, eh_promo) aguardando o preço na próxima linha

    def emite(variacao, eh_promo, preco_txt):
        nonlocal ultimo_item
        valor, flag = parse_brl(preco_txt)
        item = {'codigo': codigo, 'produto': produto, 'descricao': descricao,
                'medidas': medidas, 'variacao': variacao, 'preco': valor,
                'preco_original': ('R$ ' + preco_txt) if preco_txt else 'sob consulta',
                'pagina': num_pagina, 'promo': eh_promo,
                'flags': [flag] if flag else []}
        itens.append(item)
        ultimo_item = item
        return item

    for linha in linhas:
        if not linha:
            continue
        if linha.startswith('Correções desta edição'):
            em_correcoes = True
            continue
        if em_correcoes:
            if linha.startswith('•'):
                correcoes.append(linha.lstrip('• ').strip())
            continue
        if linha.startswith('* Promoção'):
            m = re.search(r'(\d{2}/\d{2}/\d{4})', linha)
            if m:
                promo_ate = m.group(1)
            continue
        if linha.startswith(('Mesas, cadeiras', 'Preços em R$', 'Oficina Modelo',
                             'Documento fictício', 'Página')):
            continue
        m = COD_LINHA_RE.match(linha)
        if m:
            codigo, medidas = m.group(1), m.group(2).strip()
            pendente = None
            continue
        # variação + preço na mesma linha
        m = PRECO_LINHA_RE.match(linha)
        if m and codigo:
            variacao = m.group(1).strip().rstrip('*').strip()
            emite(variacao, '*' in m.group(1), m.group(2))
            pendente = None
            continue
        # variação com líder pontilhado, preço na próxima linha
        m = VAR_SEM_PRECO_RE.match(linha)
        if m and codigo and not linha.startswith('R$'):
            pendente = (m.group(1).strip().rstrip('*').strip(), '*' in m.group(1))
            continue
        # preço (ou "sob consulta") numa linha solta
        m = PRECO_SOLTO_RE.match(linha)
        if m and codigo:
            if pendente is not None:
                emite(pendente[0], pendente[1], m.group(1))
                pendente = None
            elif ultimo_item and ultimo_item.get('promo'):
                # preço promocional solto (ALE-65 Freijó)
                valor, _ = parse_brl(m.group(1))
                ultimo_item['preco_promo'] = valor
                ultimo_item['preco_promo_original'] = 'R$ ' + m.group(1)
            continue
        if linha == 'sob consulta' and codigo and pendente is not None:
            emite(pendente[0], pendente[1], None)
            pendente = None
            continue
        # texto: título de produto ou descrição.
        # Descrição tem ";" ou termina com "."; título é frase curta sem isso.
        if ';' in linha or linha.endswith('.'):
            descricao = linha if descricao is None else descricao + ' ' + linha
        else:
            produto = linha
            descricao = None
            codigo = None
            pendente = None
    return itens, correcoes, promo_ate
