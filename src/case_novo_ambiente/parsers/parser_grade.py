"""Parser de tabela em grade (p. 2-3 do PDF de exemplo).

A tabela tem códigos e 5 colunas de preço (Grade 1-4 e Couro). O nome do
produto aparece só na primeira linha do grupo e precisa ser "carregado"
para as linhas seguintes — e, no software completo, atravessa páginas
(um grupo pode começar na p. 2 e continuar na p. 3, como Sofá Ipê).

A extração é por posição das colunas: cada preço é atribuído à coluna pela
borda direita do valor (bandas medidas na página 2). Palavras da mesma
coluna são juntadas ("sob consulta" são duas palavras).
"""
from ..ingestao.leitor_pdf import linhas_visuais
from ..util import COD_RE, normaliza_medidas

# Bandas de coluna (borda direita do valor) medidas na página 2.
COLUNAS_PRECO = [
    ('Grade 1', 470, 535),
    ('Grade 2', 540, 605),
    ('Grade 3', 610, 675),
    ('Grade 4', 680, 745),
    ('Couro', 750, 810),
]


def coluna_preco(x1):
    for nome, a, b in COLUNAS_PRECO:
        if a <= x1 <= b:
            return nome
    return None


class EstadoGrade:
    """Estado que atravessa as páginas da mesma tabela em grade."""

    def __init__(self):
        self.produto_atual = None


def extrai_grade(pagina, num_pagina, estado=None):
    """Extrai uma tabela em grade. Retorna a lista de itens (dicts).

    Cada item é um produto com um dict ``precos`` (variação -> texto do
    preço no original). A expansão para linhas de preço é feita em
    ``pipeline.monta_linhas``.
    """
    if estado is None:
        estado = EstadoGrade()
    linhas = linhas_visuais(pagina)
    itens = []
    linha_atual = None  # item em construção
    for palavras in linhas:
        texto_linha = ' '.join(p[4] for p in palavras)
        # ignora cabeçalho, rodapé e notas
        if any(k in texto_linha for k in ('Código', 'Preços em R$', 'Oficina Modelo',
                                          'Documento fictício', 'continua na próxima')):
            continue
        codigos = [p for p in palavras if COD_RE.match(p[4]) and p[0] < 60]
        if codigos:
            if linha_atual:
                itens.append(linha_atual)
            codigo = codigos[0][4]
            produto = ' '.join(p[4] for p in palavras if 90 <= p[0] < 245)
            if produto:
                estado.produto_atual = produto
            config = ' '.join(p[4] for p in palavras if 245 <= p[0] < 365)
            medidas = ' '.join(p[4] for p in palavras if 365 <= p[0] < 470)
            precos = {}
            for p in palavras:
                if p[0] >= 470:
                    col = coluna_preco(p[2])
                    if col:
                        # junta palavras da mesma coluna ("sob consulta")
                        precos[col] = (precos[col] + ' ' + p[4]).strip() if col in precos else p[4]
            linha_atual = {
                'codigo': codigo, 'produto': estado.produto_atual, 'config': config,
                'medidas': normaliza_medidas(medidas) if medidas else '',
                'precos': precos, 'pagina': num_pagina,
            }
        elif linha_atual:
            # linha de continuação (ex.: descrição da configuração)
            cont = ' '.join(p[4] for p in palavras if 245 <= p[0] < 365)
            if cont:
                linha_atual['config'] = (linha_atual['config'] + ' · ' + cont
                                         if linha_atual['config'] else cont)
    if linha_atual:
        itens.append(linha_atual)
    return itens
