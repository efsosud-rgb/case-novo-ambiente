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
from .correcao_ocr import corrigir_tokens, vocabulario_de_catalogo, vocabulario_padrao
from .ingestao import detectar_tipo, ler_arquivo
from .ingestao.leitor_ocr import ocr_pagina_pdf
from .ingestao.leitor_pdf import texto_da_pagina
from .modelos import Excecao, LinhaPreco, Tabela
from .parsers.parser_grade import EstadoGrade, extrai_grade
from .parsers.parser_lista import extrai_lista_livre
from .parsers.parser_ocr import extrai_precos_ocr
from .parsers.parser_planilha import linhas_de_tabela
from .perfis import ArmazenamentoPerfis
from .util import (FORNECEDOR, TABELA_N, VIGENCIA, GRADES, fmt_brl,
                   normaliza_texto)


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


def _vocabulario(catalogo):
    """Vocabulário para a correção pós-OCR: do catálogo, ou o padrão."""
    if catalogo is not None:
        return vocabulario_de_catalogo(catalogo)
    return vocabulario_padrao()


def _processar_pdf(caminho, catalogo=None):
    """Pipeline do PDF: classifica cada página e aplica o parser certo.

    Devolve (linhas, exceções, info): ``info`` é o que o perfil do
    fornecedor aprende com esta tabela (layouts detectados, parser).
    """
    from .ingestao.leitor_pdf import ler_pdf
    doc = ler_pdf(caminho)
    vocab = _vocabulario(catalogo)
    excecoes = []
    itens_grade = []
    itens_lista = []
    correcoes = []
    promo_ate = None
    lancamentos = []
    layouts = []
    estado_grade = EstadoGrade()
    for pi in range(len(doc)):
        pagina = doc[pi]
        layout = classificar_pagina_pdf(pagina)
        if layout not in layouts:
            layouts.append(layout)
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
                tokens, correcoes_ocr = corrigir_tokens(tokens, vocab)
                lancamentos += extrai_precos_ocr(tokens, pagina=num,
                                                 corrigir=False)
                detalhe = (f'A página {num} não tem camada de texto; foi extraída por '
                           f'{metodo}. {len(lancamentos)} linhas de preço recuperadas.')
                if correcoes_ocr:
                    detalhe += (' Correções pós-OCR aplicadas: ' +
                                ', '.join(f'{a} → {b}' for a, b in correcoes_ocr[:10]) +
                                ('…' if len(correcoes_ocr) > 10 else '') + '.')
                excecoes.append(Excecao(
                    tipo='Página em imagem (OCR)',
                    onde=f'Lançamentos 2027 (p. {num})',
                    detalhe=detalhe,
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
    info = {'layouts': layouts, 'parser': 'pdf', 'mapeamento_colunas': {},
            'correspondencias': {}}
    return linhas, excecoes, info


def _processar_tabela(caminho, tipo, catalogo=None, perfil=None):
    """Pipeline de XLSX/CSV/DOCX: linhas tabulares -> linhas de preço.

    Devolve (linhas, exceções, info). Quando a linha não tem código, a
    correspondência é tentada primeiro pelo perfil do fornecedor (decisão
    já tomada numa tabela anterior) e só depois pelo catálogo; as
    correspondências feitas ficam em ``info['correspondencias']`` para o
    perfil aprender.
    """
    _, linhas_tab = ler_arquivo(caminho)
    itens = linhas_de_tabela(linhas_tab, fonte=f'Arquivo {tipo}')
    excecoes = []
    linhas = []
    correspondencias = {}
    colunas = sorted({k for row in linhas_tab for k in row.keys()})
    for it in itens:
        codigo = it['codigo']
        if not codigo:
            descricao = it['produto'] or it['config']
            chave_descricao = normaliza_texto(descricao or '')
            codigo_perfil = (perfil.correspondencias.get(chave_descricao)
                             if perfil is not None else None)
            if codigo_perfil:
                it['codigo'] = codigo_perfil
                it['flags'].append(
                    'Correspondência pelo perfil do fornecedor '
                    f'({codigo_perfil})')
            elif catalogo is not None:
                # sem código: tenta a correspondência pela descrição
                produto, score, decisao = catalogo.buscar_por_descricao(descricao)
                if produto is not None and decisao == 'automatica':
                    it['codigo'] = produto['codigo']
                    it['produto'] = produto['nome']
                    it['flags'].append(
                        f'Correspondência automática com o catálogo '
                        f'({produto["codigo"]}, similaridade {score:.2f})')
                    if chave_descricao:
                        correspondencias[chave_descricao] = produto['codigo']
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
    info = {'layouts': ['tabela'], 'parser': tipo,
            'mapeamento_colunas': {c: c for c in colunas},
            'correspondencias': correspondencias}
    return linhas, excecoes, info


def _processar_imagem(caminho, catalogo=None):
    """Pipeline de imagem solta: OCR -> correção pós-OCR -> parser de OCR."""
    from .ingestao.leitor_imagem import ler_imagem
    tokens = ler_imagem(caminho)
    vocab = _vocabulario(catalogo)
    tokens, correcoes = corrigir_tokens(tokens, vocab)
    lancamentos = extrai_precos_ocr(tokens, corrigir=False)
    detalhe = f'{len(lancamentos)} linhas de preço recuperadas por OCR.'
    if correcoes:
        detalhe += (' Correções pós-OCR aplicadas: ' +
                    ', '.join(f'{a} → {b}' for a, b in correcoes[:10]) +
                    ('…' if len(correcoes) > 10 else '') + '.')
    excecoes = [Excecao(
        tipo='Imagem lida por OCR',
        onde=Path(caminho).name,
        detalhe=detalhe,
        acao='Revisar os valores na conferência (o OCR pode trocar dígitos).')]
    linhas = monta_linhas([], [], lancamentos)
    regras.valida_precos(linhas, excecoes)
    info = {'layouts': ['imagem'], 'parser': 'imagem (ocr)',
            'mapeamento_colunas': {}, 'correspondencias': {}}
    return linhas, excecoes, info


def processar_arquivo(caminho, catalogo=None, fornecedor=FORNECEDOR,
                      tabela_n=TABELA_N, vigencia=VIGENCIA, perfis_dir=None,
                      base=None, limiar_historico=None):
    """Processa qualquer arquivo e devolve uma Tabela (linhas + exceções).

    Com ``perfis_dir``, o formato do fornecedor é lembrado: o perfil
    guardado é usado (correspondências já decididas) e atualizado com o
    que esta tabela ensinou. ``tabela.perfil_usado`` diz se o perfil já
    existia; ``tabela.perfil_mudou`` diz se o formato mudou.

    Com ``base`` (caminho da base SQLite ou conexão), cada preço é
    comparado com o último preço publicado do mesmo produto: divergência
    além de ``limiar_historico`` (padrão ±30%) vira exceção 'Preço fora
    do padrão (histórico)'. Sem base, não há histórico para comparar.
    """
    from .regras import LIMIAR_HISTORICO_PADRAO
    caminho = Path(caminho)
    tipo = detectar_tipo(caminho)
    perfil = None
    perfil_usado = False
    armazenamento = None
    if perfis_dir is not None:
        armazenamento = ArmazenamentoPerfis(perfis_dir)
        perfil = armazenamento.carregar(fornecedor)
        perfil_usado = perfil is not None
    if tipo == 'pdf':
        linhas, excecoes, info = _processar_pdf(caminho, catalogo)
    elif tipo in ('planilha', 'csv', 'docx'):
        linhas, excecoes, info = _processar_tabela(caminho, tipo, catalogo,
                                                   perfil=perfil)
    elif tipo == 'imagem':
        linhas, excecoes, info = _processar_imagem(caminho, catalogo)
    else:
        raise ValueError(f'Tipo não suportado: {tipo}')
    if base is not None:
        from .base_precos import conectar
        conn = base if hasattr(base, 'execute') else conectar(base)
        try:
            regras.valida_contra_historico(
                linhas, excecoes, conn,
                limiar=(LIMIAR_HISTORICO_PADRAO if limiar_historico is None
                        else limiar_historico))
        finally:
            if conn is not base:
                conn.close()
    tabela = Tabela(fornecedor=fornecedor, numero=tabela_n, vigencia=vigencia,
                    arquivo_origem=str(caminho), tipo_arquivo=tipo,
                    linhas=linhas, excecoes=excecoes,
                    perfil_usado=perfil_usado)
    tabela.montar_resumo()
    if armazenamento is not None:
        _perfil, mudou = armazenamento.atualizar(
            fornecedor, tipo_arquivo=tipo, layouts=info['layouts'],
            parser=info['parser'], mapeamento_colunas=info['mapeamento_colunas'],
            correspondencias=info['correspondencias'])
        tabela.perfil_mudou = mudou
    return tabela
