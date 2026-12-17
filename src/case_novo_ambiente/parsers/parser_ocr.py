"""Parser de OCR genérico: monta linhas de preço a partir de tokens (texto + posição).

Não conhece os códigos de antemão: agrupa os tokens em linhas visuais
(coordenada Y), separa as colunas da página (coordenada X), detecta o
cabeçalho de grades (se houver) e lê cada linha de preço — código, produto,
medidas, variação e preço — pela posição.

Como funciona, em ordem:
  1. Metainformação fora: rodapé e a seção 'Correções desta edição'
     são removidos antes de tudo (os códigos das correções criariam
     uma coluna fantasma no meio da página).
  2. Colunas: os intervalos [x0, x1] dos tokens são fundidos; um vão
     entre dois intervalos é a fronteira entre duas colunas da página
     (a p. 4 do exemplo tem um vão de ~65 pt entre as colunas; a p. 5
     não tem vão nenhum). Sem vão claro, a página é uma coluna só.
  3. Linhas: dentro de cada coluna, os tokens são agrupados por y
     (tolerância de 22 pt a 200 dpi — uma linha visual ocupa ~20 pt).
  3. Cabeçalho: uma linha com 'Grade 1'..'Grade 4'/'Couro' define as
     colunas de grade; uma linha com 'Preço'/'Acabamento' zera as grades.
  4. Linha com código: abre um bloco de produto. O nome do produto são
     os tokens entre o código e as medidas; a variação são os tokens entre
     as medidas e o preço. Se há cabeçalho de grades, cada preço da linha
     vira uma linha (uma por grade); se há um preço só, vira uma linha
     com a variação da linha.
  5. Linha sem código, com preço: variação do produto atual (o texto da
     linha, sem o preço, é a variação). Medidas e nome do produto são
     herdados do bloco.
  6. Linha sem código e sem preço: título (nome do produto, se for curta,
     de 1-2 tokens) ou descrição (vai para a configuração do produto).
  7. A seção 'Correções desta edição' e o rodapé encerram a leitura da
     coluna: são meta-informação, não linhas de preço.

Limitações honestas: a detecção de colunas depende de os códigos das
colunas estarem separados; o nome do produto vem do título mais recente
quando ele não está na linha do código; o OCR pode trocar letras
(ex.: 'Freij6' por 'Freijo') e o humano confere na revisão. Preços sem
centavos ('R$ 2.350') e 'sob consulta' são tratados como no resto do
pacote: o primeiro é normalizado, o segundo fica em branco, nunca zero.
"""
import re
import unicodedata

from ..util import COD_TXT_RE, parse_brl, normaliza_medidas

# Preço dentro de um token de OCR: 'R$ 1.650,00', 'R$ 2.350' (sem centavos)
# ou 'R$ 1.650,00 R$ 1.390,00' (dois preços num token só, caso de promoção).
_PRECO_COM_RS_RE = re.compile(
    r'R\$\s*(\d{1,3}(?:\.\d{3})*,\d{2}|\d{1,3}(?:\.\d{3})*)')
_PRECO_SOLTO_RE = re.compile(r'^\d{1,3}(?:\.\d{3})*,\d{2}$')
_PRECO_QUALQUER_RE = re.compile(
    r'R\$\s*\d{1,3}(?:\.\d{3})*(?:,\d{2})?|\b\d{1,3}(?:\.\d{3})*,\d{2}\b')
_MEDIDAS_RE = re.compile(r'(\d+)\s*[×x]\s*(\d+)(?:\s*[×x]\s*(\d+))?\s*(?:cm)?')
_GRADE_RE = re.compile(r'^Grade\s*(\d)$')
_TOL_Y = 22          # tolerância (pt, a 200 dpi) para agrupar uma linha visual


def _desgruda(texto):
    """'PoltronaJucara' -> 'Poltrona Juçara'; 'Freijo' -> 'Freijó'."""
    t = re.sub(r'(?<=[a-zà-ú])(?=[A-Z])', ' ', texto)
    t = t.replace('Jucara', 'Juçara').replace('Freijo', 'Freijó')
    t = t.replace('Calcario', 'Calcário').replace('decentro', 'de centro')
    t = t.replace('Mesalateral', 'Mesa lateral')
    t = t.replace('Mesadejantar', 'Mesa de jantar')
    t = t.replace('Marmore', 'Mármore')
    return t


def _normaliza_para_busca(texto):
    """Texto sem acento e em minúsculas, para comparar títulos e seções."""
    t = unicodedata.normalize('NFKD', texto)
    t = ''.join(c for c in t if not unicodedata.combining(c))
    return t.lower()


def _precos_no_texto(texto):
    """Extrai os preços (como texto, ex.: '1.650,00') de um token de OCR."""
    achados = _PRECO_COM_RS_RE.findall(texto)
    if achados:
        return achados
    if _PRECO_SOLTO_RE.match(texto.strip()):
        return [texto.strip()]
    return []


def _tem_preco(texto):
    return bool(_precos_no_texto(texto))


def _medidas_no_texto(texto):
    """Extrai medidas ('180×90x76cm' -> '180 x 90 x 76 cm') de um texto.

    Zeros à esquerda são removidos ('045' -> '45', artefato de OCR).
    """
    m = _MEDIDAS_RE.search(texto)
    if not m:
        return ''
    partes = [str(int(g)) for g in m.groups() if g]
    return normaliza_medidas(' x '.join(partes))


def _limpa_variacao(texto):
    """Tira preço, 'sob consulta' e marcadores ('*', '...') de uma variação."""
    t = _PRECO_QUALQUER_RE.sub('', texto)
    t = re.sub(r'(?i)sob consulta', '', t)
    return _desgruda(t).strip(' ·*-.').strip()


def _agrupar_linhas(tokens, tol_y=_TOL_Y):
    """Agrupa os tokens em linhas visuais, por y. Devolve [[token, ...]]."""
    ordenados = sorted(tokens, key=lambda t: (t['y'], t['x']))
    linhas = []
    for tok in ordenados:
        if linhas and tok['y'] - linhas[-1][0]['y'] <= tol_y:
            linhas[-1].append(tok)
        else:
            linhas.append([tok])
    for linha in linhas:
        linha.sort(key=lambda t: t['x'])
    return linhas


def _filtrar_metainfo(tokens):
    """Remove rodapé e a seção 'Correções desta edição' dos tokens.

    O rodapé é identificado pelo conteúdo ('Página', 'Documento') e,
    numa página real (alta), pela posição (y > 92% do máximo). A posição
    sozinha não vale para um conjunto sintético de tokens, onde o maior
    y é uma linha de dados — por isso o corte por posição só se aplica
    quando a página é alta (y_max > 500). As correções são
    meta-informação no fim da página: a partir do primeiro token com
    'correç', tudo abaixo é correção, não linha de preço. Sem essas
    filtragens, os códigos das correções (CAM-01, ALE-65...) criariam
    uma coluna fantasma no meio da página.
    """
    if not tokens:
        return []
    y_max = max(t['y'] for t in tokens)
    y_corte = None
    for tok in sorted(tokens, key=lambda t: t['y']):
        if 'correco' in _normaliza_para_busca(tok['text']):
            y_corte = tok['y']
            break

    def _eh_rodape(tok):
        norm = _normaliza_para_busca(tok['text'])
        if 'pagina' in norm or 'documento' in norm:
            return True
        return y_max > 500 and tok['y'] > 0.92 * y_max

    return [t for t in tokens
            if not _eh_rodape(t) and (y_corte is None or t['y'] < y_corte)]


def _detectar_colunas(tokens):
    """Separa os tokens em colunas da página.

    Dois sinais combinados: (1) os códigos de produto se agrupam por x —
    um vão > 300 pt entre grupos de códigos indica outra coluna; (2) a
    fronteira entre duas colunas é o maior vão da cobertura horizontal
    ([x0, x1] dos tokens) entre os dois grupos de códigos (a p. 4 do
    exemplo tem um vão de ~65 pt entre as colunas; a p. 5 não tem vão
    nenhum). Sem grupos de códigos separados, a página é uma coluna só
    — o que também protege conjuntos sintéticos de tokens, onde um vão
    qualquer não significa outra coluna.
    """
    if not tokens:
        return []
    codigos = [t for t in tokens if COD_TXT_RE.search(t['text'])]
    if len(codigos) < 2:
        return [list(tokens)]
    xs = sorted(t['x'] for t in codigos)
    grupos = [[xs[0]]]
    for x in xs[1:]:
        if x - grupos[-1][-1] > 300:
            grupos.append([x])
        else:
            grupos[-1].append(x)
    if len(grupos) < 2:
        return [list(tokens)]

    def _intervalo(tok):
        if 'x0' in tok and 'x1' in tok:
            return tok['x0'], tok['x1']
        return tok['x'] - 20, tok['x'] + 20

    intervalos = sorted(_intervalo(t) for t in tokens)
    fundidos = []
    for a, b in intervalos:
        if fundidos and a <= fundidos[-1][1]:
            fundidos[-1] = (fundidos[-1][0], max(fundidos[-1][1], b))
        else:
            fundidos.append((a, b))
    limites = []
    for a, b in zip(grupos, grupos[1:]):
        lo, hi = max(a), min(b)
        melhor = None
        for i in range(len(fundidos) - 1):
            g0, g1 = fundidos[i][1], fundidos[i + 1][0]
            if g0 >= lo and g1 <= hi and (melhor is None or g1 - g0 > melhor[0]):
                melhor = (g1 - g0, (g0 + g1) / 2)
        if melhor and melhor[0] >= 40:
            limites.append(melhor[1])
        else:
            limites.append((lo + hi) / 2)
    colunas = [[] for _ in range(len(limites) + 1)]
    for t in tokens:
        x = t.get('x0', t['x'])
        i = sum(1 for lim in limites if x >= lim)
        colunas[i].append(t)
    return [c for c in colunas if c]


def _texto_da_linha(linha):
    return ' '.join(t['text'] for t in linha)


def _eh_cabecalho_grade(linha):
    """Devolve {grade: x} se a linha é cabeçalho de grades, senão None."""
    grades = {}
    for tok in linha:
        t = tok['text'].replace(' ', '')
        m = _GRADE_RE.match(t)
        if m:
            grades[f'Grade {m.group(1)}'] = tok['x']
        elif t == 'Couro':
            grades['Couro'] = tok['x']
    return grades if len(grades) >= 2 else None


def _eh_cabecalho_preco(linha):
    """True se a linha é cabeçalho de preço/acabamento (zera as grades)."""
    texto = _normaliza_para_busca(_texto_da_linha(linha))
    return 'preco' in texto or 'acabamento' in texto


def _eh_titulo(linha):
    """True se a linha pode ser o título/nome de um produto.

    Curta (1-2 tokens, 2-5 palavras), sem código, sem preço, sem ';'
    (descrição) e sem palavras de seção ('Preços', 'Correções',
    'Página', 'Documento'). Não termina com '.' (fragmento de frase,
    como 'preta.' — continuação de uma descrição).
    """
    if len(linha) > 2:
        return False
    texto = _texto_da_linha(linha)
    norm = _normaliza_para_busca(texto)
    if any(p in norm for p in ('preco', 'correco', 'pagina', 'documento')):
        return False
    if texto.strip().startswith('*') or ';' in texto:
        return False
    if texto.strip().endswith('.'):
        return False
    if len(texto) > 45:
        return False
    palavras = _desgruda(texto).split()
    return 2 <= len(palavras) <= 5


def _partes_da_linha_codigo(linha):
    """Separa uma linha com código em (produto, medidas, variacao, precos, config).

    Layout da linha: [código] [produto] [medidas] [variação] [preço].
    O token do código pode trazer texto grudado ('ALE-65 · Assento a 65 cm'):
    o que sobra dele, sem medidas e sem preço, vira a configuração.
    Devolve (produto, medidas, variacao, [(preco_txt, token), ...], config).
    """
    idx_codigo = None
    for i, tok in enumerate(linha):
        if COD_TXT_RE.search(tok['text']):
            idx_codigo = i
            break
    idx_medidas = None
    for i, tok in enumerate(linha):
        if _MEDIDAS_RE.search(tok['text']):
            idx_medidas = i
            break
    precos = [(p, tok) for tok in linha for p in _precos_no_texto(tok['text'])]
    idx_preco = None
    if precos:
        idx_preco = min(linha.index(tok) for _, tok in precos)
    fim_produto = idx_medidas if idx_medidas is not None else idx_preco
    if fim_produto is None:
        fim_produto = len(linha)
    produto = _desgruda(' '.join(
        t['text'] for t in linha[idx_codigo + 1:fim_produto])).strip(' ·.-')
    medidas = ''
    if idx_medidas is not None:
        medidas = _medidas_no_texto(linha[idx_medidas]['text'])
    inicio_var = idx_medidas + 1 if idx_medidas is not None else fim_produto
    fim_var = idx_preco if idx_preco is not None else len(linha)
    variacao = _limpa_variacao(' '.join(
        t['text'] for t in linha[inicio_var:fim_var]))
    # texto grudado no token do código, sem código/medidas/preço -> config
    tok_codigo = linha[idx_codigo]['text']
    config = _PRECO_QUALQUER_RE.sub('', tok_codigo)
    config = COD_TXT_RE.sub('', config)
    config = _MEDIDAS_RE.sub('', config)
    config = _desgruda(config).strip(' ·.-')
    return produto, medidas, variacao, precos, config


def extrai_precos_ocr(tokens, pagina=0, fonte=None, corrigir=True,
                      vocabulario=None):
    """Monta as linhas de preço a partir dos tokens do OCR.

    Devolve uma lista de dicts no formato que ``monta_linhas`` espera
    (codigo, produto, config, medidas, variacao, preco, preco_original,
    pagina, fonte, flags).

    Com ``corrigir=True`` (padrão), as palavras lidas passam pela correção
    pós-OCR (``correcao_ocr``) antes do parser: "Freij6" vira "Freijó",
    "Jucara" vira "Juçara". ``vocabulario=None`` usa o vocabulário padrão
    (catálogo de exemplo + termos do domínio); passe ``corrigir=False``
    para desligar.
    """
    if not tokens:
        return []
    if corrigir:
        from ..correcao_ocr import corrigir_tokens
        tokens, _correcoes = corrigir_tokens(tokens, vocabulario)
    fonte = fonte or (f'OCR (p. {pagina}, imagem)' if pagina else 'OCR (imagem)')
    tokens = _filtrar_metainfo(tokens)
    if not tokens:
        return []
    resultado = []
    for coluna in _detectar_colunas(tokens):
        linhas = _agrupar_linhas(coluna)
        grades = {}          # colunas de grade do cabeçalho atual
        titulo = ''          # nome do produto (título mais recente)
        produto = None       # bloco atual: dict com codigo/produto/medidas/config
        for linha in linhas:
            texto = _texto_da_linha(linha)
            norm = _normaliza_para_busca(texto)
            if 'correco' in norm:
                break  # 'Correções desta edição': fim das linhas de preço
            cab = _eh_cabecalho_grade(linha)
            if cab:
                grades = cab
                continue
            if _eh_cabecalho_preco(linha):
                grades = {}
                continue
            m_cod = COD_TXT_RE.search(texto)
            precos_txt = [p for tok in linha for p in _precos_no_texto(tok['text'])]
            sem_preco = 'sob consulta' in norm
            if m_cod:
                # --- linha com código: abre um bloco de produto ---
                codigo = m_cod.group(1)
                nome_linha, medidas, variacao, precos, config = _partes_da_linha_codigo(linha)
                nome = nome_linha or titulo
                produto = {'codigo': codigo, 'produto': nome,
                           'medidas': medidas, 'config': config}
                if precos:
                    if grades:
                        # tabela de grades: um preço por coluna (só as
                        # grades do cabeçalho; a que não tem preço vira
                        # 'sem preço', nunca zero)
                        por_grade = {}
                        for p, tok in precos:
                            col = min(grades, key=lambda g: abs(grades[g] - tok['x']))
                            por_grade[col] = p
                        for grade in ['Grade 1', 'Grade 2', 'Grade 3', 'Grade 4', 'Couro']:
                            if grade not in grades:
                                continue
                            val_txt = por_grade.get(grade)
                            v, _ = parse_brl(val_txt) if val_txt else (None, None)
                            resultado.append({
                                'codigo': codigo, 'produto': produto['produto'],
                                'config': produto['config'], 'medidas': medidas,
                                'variacao': grade, 'preco': v,
                                'preco_original': ('R$ ' + val_txt) if val_txt else '—',
                                'pagina': pagina, 'fonte': fonte,
                                'flags': ([f'sem preço na {grade} (— no original)']
                                          if val_txt is None else [])})
                    else:
                        # um preço só: a variação é o texto entre medidas e preço
                        variacao = variacao or 'Única'
                        for p, _tok in precos:
                            v, flag = parse_brl(p)
                            flags = [flag] if flag else []
                            resultado.append({
                                'codigo': codigo, 'produto': produto['produto'],
                                'config': produto['config'], 'medidas': medidas,
                                'variacao': variacao, 'preco': v,
                                'preco_original': 'R$ ' + p,
                                'pagina': pagina, 'fonte': fonte, 'flags': flags})
                elif sem_preco:
                    resultado.append({
                        'codigo': codigo, 'produto': produto['produto'],
                        'config': produto['config'], 'medidas': medidas,
                        'variacao': variacao or 'Única',
                        'preco': None, 'preco_original': 'sob consulta',
                        'pagina': pagina, 'fonte': fonte, 'flags': []})
                continue
            if precos_txt or sem_preco:
                # --- linha de variação do produto atual ---
                if produto is None:
                    continue
                variacao = _limpa_variacao(texto) or 'Única'
                if precos_txt:
                    for p in precos_txt:
                        v, flag = parse_brl(p)
                        flags = [flag] if flag else []
                        if len(precos_txt) > 1:
                            flags.append('dois preços na mesma linha — verificar se é promoção')
                        resultado.append({
                            'codigo': produto['codigo'], 'produto': produto['produto'],
                            'config': produto['config'], 'medidas': produto['medidas'],
                            'variacao': variacao, 'preco': v,
                            'preco_original': 'R$ ' + p,
                            'pagina': pagina, 'fonte': fonte, 'flags': flags})
                else:
                    resultado.append({
                        'codigo': produto['codigo'], 'produto': produto['produto'],
                        'config': produto['config'], 'medidas': produto['medidas'],
                        'variacao': variacao, 'preco': None,
                        'preco_original': 'sob consulta',
                        'pagina': pagina, 'fonte': fonte, 'flags': []})
                continue
            # --- linha sem código e sem preço: título ou descrição ---
            if _eh_titulo(linha):
                titulo = _desgruda(texto).strip()
            elif produto is not None and len(texto) > 10:
                produto['config'] = _desgruda(texto).strip()
    return resultado


def extrai_lancamentos_ocr(tokens):
    """Compatibilidade: o parser antigo da p. 5. Hoje é o parser genérico."""
    return extrai_precos_ocr(tokens, pagina=5)
