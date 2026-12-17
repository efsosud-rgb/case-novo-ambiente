"""Pipeline: orquestra ingestão -> classificação -> parsers -> regras
-> correspondência -> montagem das linhas.

Para PDF, o fluxo é por página (o PDF de exemplo mistura três formatos):
grade (p. 2-3), lista livre (p. 4) e imagem com OCR (p. 5). Para XLSX,
CSV e DOCX, as linhas tabulares vão direto ao parser de planilha. Para
imagem solta, o OCR alimenta o parser de OCR.

A montagem final (``monta_linhas``) é a mesma do protótipo original:
cada item da grade vira 5 linhas (uma por variação), o preço promocional
vira duas linhas (promoção + preço cheio, com vigências), e os lançamentos
de OCR entram como estão.
"""
import datetime
from pathlib import Path

from . import regras
from .catalogo import Catalogo
from .classificacao import LAYOUT_GRADE, LAYOUT_LISTA, LAYOUT_IMAGEM, classificar_pagina_pdf
from .ingestao import detectar_tipo, ler_arquivo
from .ingestao.leitor_ocr import ocr_pagina_pdf
from .ingestao.leitor_pdf import texto_da_pagina
from .modelos import Excecao, LinhaPreco, Tabela
from .parsers.parser_grade import EstadoGrade, extrai_grade
from .parsers.parser_lista import extrai_lista_livre
from .parsers.parser_ocr import extrai_precos_ocr
from .parsers.parser_planilha import linhas_de_tabela
from .util import FORNECEDOR, TABELA_N, VIGENCIA, GRADES, fmt_brl


def monta_linhas(itens_grade, itens_lista, lancamentos, vigencia_pos_promo='01/02/2027'):
    """Monta a lista final de LinhaPreco a partir dos itens extraídos."""
    linhas = []
    for row in itens_grade:
        for grade in ['Grade 1', 'Grade 2', 'Grade 3', 'Grade 4', 'Couro']:
            if grade not in row['precos']:
                continue
            txt = row['precos'][grade]
            from .util import parse_brl
            valor, flag = parse_brl(txt)
            flags = []
            if flag:
                flags.append(flag)
            if 'correcao' in row and grade in row['correcao']:
                flags.append(row['correcao'][grade])
            linhas.append(LinhaPreco(
                codigo=row['codigo'], produto=row['produto'] or '',
                config=row['config'], medidas=row['medidas'],
                variacao=f'{grade} — {GRADES[grade]}',
                preco=valor, preco_original=txt,
                vigencia_de=VIGENCIA, vigencia_ate='',
                pagina=row['pagina'], fonte=f"Tabela em grade (p. {row['pagina']})",
                flags=flags))
    for it in itens_lista:
        if it.get('preco_promo') is not None:
            linhas.append(LinhaPreco(
                codigo=it['codigo'], produto=it['produto'] or '',
                config=it['descricao'] or '', medidas=it['medidas'],
                variacao=it['variacao'], preco=it['preco_promo'],
                preco_original=it['preco_promo_original'],
                vigencia_de=VIGENCIA, vigencia_ate=it.get('promo_ate', '31/01/2027'),
                pagina=it['pagina'], fonte='Lista livre (p. 4)',
                flags=[f"PROMOÇÃO até {it.get('promo_ate', '31/01/2027')} (preço cheio R$ "
                       f"{fmt_brl(it['preco'])} volta a valer depois dessa data)"]))
            linhas.append(LinhaPreco(
                codigo=it['codigo'], produto=it['produto'] or '',
                config=it['descricao'] or '', medidas=it['medidas'],
                variacao=it['variacao'], preco=it['preco'],
                preco_original=it['preco_original'],
                vigencia_de=it.get('vigencia_pos_promo', vigencia_pos_promo),
                vigencia_ate='',
                pagina=it['pagina'], fonte='Lista livre (p. 4)',
                flags=['Preço cheio (pós-promoção, confirmado nas Correções, p. 4)']))
        else:
            linhas.append(LinhaPreco(
                codigo=it['codigo'], produto=it['produto'] or '',
                config=it['descricao'] or '', medidas=it['medidas'],
                variacao=it['variacao'], preco=it['preco'],
                preco_original=it['preco_original'],
                vigencia_de=VIGENCIA, vigencia_ate='',
                pagina=it['pagina'], fonte='Lista livre (p. 4)',
                flags=list(it.get('flags', []))))
    for ln in lancamentos:
        variacao = ln['variacao']
        linhas.append(LinhaPreco(
            codigo=ln['codigo'], produto=ln['produto'],
            config=ln['config'], medidas=ln['medidas'],
            variacao=(f'{variacao} — {GRADES[variacao]}'
                      if variacao in GRADES else variacao),
            preco=ln['preco'], preco_original=ln['preco_original'],
            vigencia_de=VIGENCIA, vigencia_ate='',
            pagina=ln['pagina'], fonte=ln.get('fonte', 'OCR (p. 5, imagem)'),
            flags=list(ln.get('flags', []))))
    return linhas


def _processar_pdf(caminho, catalogo=None):
    """Pipeline do PDF: classifica cada página e aplica o parser certo."""
    from .ingestao.leitor_pdf import ler_pdf
    doc = ler_pdf(caminho)
    excecoes = []
    itens_grade = []
    itens_lista = []
    correcoes = []
    promo_ate = None
    lancamentos = []
    estado_grade = EstadoGrade()
    for pi in range(len(doc)):
        pagina = doc[pi]
        layout = classificar_pagina_pdf(pagina)
        num = pi + 1
        if layout == LAYOUT_GRADE:
            itens_grade += extrai_grade(pagina, num, estado_grade)
        elif layout == LAYOUT_LISTA:
            itens, corr, promo = extrai_lista_livre(texto_da_pagina(pagina), num)
            itens_lista += itens
            correcoes += corr
            promo_ate = promo_ate or promo
        elif layout == LAYOUT_IMAGEM:
            tokens, metodo = ocr_pagina_pdf(doc, pi)
            if tokens:
                lancamentos += extrai_precos_ocr(tokens, pagina=num)
                excecoes.append(Excecao(
                    tipo='Página em imagem (OCR)',
                    onde=f'Lançamentos 2027 (p. {num})',
                    detalhe=f'A página {num} não tem camada de texto; foi extraída por '
                            f'{metodo}. {len(lancamentos)} linhas de preço recuperadas.',
                    acao='Revisar os valores da p. 5 na conferência (o OCR pode trocar dígitos).'))
            else:
                excecoes.append(Excecao(
                    tipo='Página em imagem (OCR necessário)',
                    onde=f'Lançamentos 2027 (p. {num})',
                    detalhe=f'Não foi possível extrair texto: {metodo}. '
                            'Os lançamentos NÃO entraram na planilha.',
                    acao='Rodar o OCR (tesseract) ou digitar os preços da p. 5 e reprocessar.'))
        # LAYOUT_CAPA: capa e condições gerais — nada a extrair.
    # vigência do preço cheio: dia seguinte ao fim da promoção
    vigencia_pos = '01/02/2027'
    if promo_ate:
        d, m_, a = map(int, promo_ate.split('/'))
        pos = datetime.date(a, m_, d) + datetime.timedelta(days=1)
        vigencia_pos = pos.strftime('%d/%m/%Y')
    for it in itens_lista:
        it['promo_ate'] = promo_ate or '31/01/2027'
        it['vigencia_pos_promo'] = vigencia_pos
    regras.aplica_correcoes(itens_grade, itens_lista, correcoes, excecoes)
    linhas = monta_linhas(itens_grade, itens_lista, lancamentos,
                          vigencia_pos_promo=vigencia_pos)
    regras.valida_precos(linhas, excecoes)
    return linhas, excecoes


def _processar_tabela(caminho, tipo, catalogo=None):
    """Pipeline de XLSX/CSV/DOCX: linhas tabulares -> linhas de preço."""
    _, linhas_tab = ler_arquivo(caminho)
    itens = linhas_de_tabela(linhas_tab, fonte=f'Arquivo {tipo}')
    excecoes = []
    linhas = []
    for it in itens:
        codigo = it['codigo']
        if not codigo and catalogo is not None:
            # sem código: tenta a correspondência pela descrição
            descricao = it['produto'] or it['config']
            produto, score, decisao = catalogo.buscar_por_descricao(descricao)
            if produto is not None and decisao == 'automatica':
                it['codigo'] = produto['codigo']
                it['produto'] = produto['nome']
                it['flags'].append(
                    f'Correspondência automática com o catálogo '
                    f'({produto["codigo"]}, similaridade {score:.2f})')
            else:
                excecoes.append(Excecao(
                    tipo='Produto sem correspondência no catálogo',
                    onde=descricao or '(linha sem descrição)',
                    detalhe=(f'Nenhum produto do catálogo parecido o bastante '
                             f'(melhor score {score:.2f}).'),
                    acao='Identificar o produto no cadastro e informar o código; '
                         'a linha não é publicada sem código.'))
        linhas.append(LinhaPreco(
            codigo=it['codigo'], produto=it['produto'] or '',
            config=it['config'], medidas=it['medidas'],
            variacao=it['variacao'], preco=it['preco'],
            preco_original=it['preco_original'],
            vigencia_de=it['vigencia_de'], vigencia_ate=it['vigencia_ate'],
            pagina=0, fonte=it['fonte'], flags=list(it.get('flags', []))))
    regras.valida_precos(linhas, excecoes)
    return linhas, excecoes


def _processar_imagem(caminho, catalogo=None):
    """Pipeline de imagem solta: OCR -> parser de OCR genérico."""
    from .ingestao.leitor_imagem import ler_imagem
    tokens = ler_imagem(caminho)
    lancamentos = extrai_precos_ocr(tokens)
    excecoes = [Excecao(
        tipo='Imagem lida por OCR',
        onde=Path(caminho).name,
        detalhe=f'{len(lancamentos)} linhas de preço recuperadas por OCR.',
        acao='Revisar os valores na conferência (o OCR pode trocar dígitos).')]
    linhas = monta_linhas([], [], lancamentos)
    regras.valida_precos(linhas, excecoes)
    return linhas, excecoes


def processar_arquivo(caminho, catalogo=None, fornecedor=FORNECEDOR,
                      tabela_n=TABELA_N, vigencia=VIGENCIA):
    """Processa qualquer arquivo e devolve uma Tabela (linhas + exceções)."""
    caminho = Path(caminho)
    tipo = detectar_tipo(caminho)
    if tipo == 'pdf':
        linhas, excecoes = _processar_pdf(caminho, catalogo)
    elif tipo in ('planilha', 'csv', 'docx'):
        linhas, excecoes = _processar_tabela(caminho, tipo, catalogo)
    elif tipo == 'imagem':
        linhas, excecoes = _processar_imagem(caminho, catalogo)
    else:
        raise ValueError(f'Tipo não suportado: {tipo}')
    tabela = Tabela(fornecedor=fornecedor, numero=tabela_n, vigencia=vigencia,
                    arquivo_origem=str(caminho), tipo_arquivo=tipo,
                    linhas=linhas, excecoes=excecoes)
    tabela.montar_resumo()
    return tabela
