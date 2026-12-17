#!/usr/bin/env python3
"""
Protótipo — Case Novo Ambiente (Analista de IA e Automação de Processos)
=========================================================================
Lê a tabela de preços fictícia (PDF) da "Oficina Modelo Móveis" e gera uma
planilha com produto, variação e preço — com trilha de auditoria.

O PDF mistura três formatos, de propósito:
  * p. 2-3: tabelas em grade (estofados), com códigos e 5 colunas de preço
    (Grade 1-4 e Couro). O nome do produto aparece só na primeira linha do
    grupo e precisa ser "carregado" para as linhas seguintes.
  * p. 4: listas livres com líderes pontilhados (mesas, cadeiras, aparadores),
    preços com e sem centavos, "sob consulta" e um preço promocional numa
    linha solta.
  * p. 5: página em imagem (sem camada de texto) — precisa de OCR.
  * p. 4 ainda traz "Correções desta edição", que sobrescrevem valores
    impressos nas páginas anteriores.

O protótipo NÃO corrige silenciosamente nada que pareça erro: ele sinaliza
e deixa a decisão para a conferência humana. É esse o ponto do case — a IA
extrai e aponta, o humano decide.

Uso:
    python3 prototipo.py [caminho-do-pdf] [caminho-da-planilha]
    (sem argumentos, usa os caminhos padrão abaixo)

Dependências: PyMuPDF (fitz), openpyxl. OCR: tesseract (opcional; sem ele,
a página 5 é sinalizada como "imagem — OCR necessário" e não some da lista).
"""
import re
import subprocess
import sys
from pathlib import Path

import fitz  # PyMuPDF

try:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
except ImportError:  # pragma: no cover
    Workbook = None

PDF_PADRAO = Path('/home/hatch/workspace/user/files/Case_IA_Tabela_de_Precos_Exemplo.pdf')
XLSX_PADRAO = Path('/home/hatch/workspace/case-novo-ambiente/Tabela_Precos_Oficina_Modelo_n27.xlsx')

FORNECEDOR = 'Oficina Modelo Móveis'
TABELA_N = '27'
VIGENCIA = '04/01/2027'

# Grades de tecido (p. 1) — a variação da planilha traz o nome da grade.
GRADES = {
    'Grade 1': 'Linho misto e algodão',
    'Grade 2': 'Bouclé e chenille',
    'Grade 3': 'Veludo',
    'Grade 4': 'Linho puro',
    'Couro': 'Couro natural semianilina',
}

# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------
COD_RE = re.compile(r'^[A-Z]{3}-\d{2,3}$')
PRECO_RE = re.compile(r'^(\d{1,3}(?:\.\d{3})*,\d{2}|\d{1,3}(?:\.\d{3})*)$')


def parse_brl(texto):
    """'9.870,00' -> 9870.0 ; '2.350' -> 2350.0 ; 'sob consulta'/'—' -> None."""
    if texto is None:
        return None, None
    t = texto.strip().replace('R$', '').strip()
    if t in ('—', '-', 'sob consulta', ''):
        return None, t if t else None
    m = PRECO_RE.match(t)
    if not m:
        return None, t
    valor = float(t.replace('.', '').replace(',', '.'))
    sem_centavos = ',' not in t
    return valor, ('sem centavos no original' if sem_centavos else None)


def fmt_brl(valor):
    """1234.5 -> '1.234,50' (formato brasileiro)."""
    return f'{valor:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def normaliza_medidas(texto):
    """'180 × 95 × 80' -> '180 x 95 x 80 cm' ; 'Ø 45 × 55 cm' mantido."""
    t = texto.replace('×', 'x').replace('Ø', 'Ø ').strip()
    t = re.sub(r'(\d)\s*x\s*(\d)', r'\1 x \2', t)
    t = re.sub(r'\s+', ' ', t)
    if not t.endswith('cm'):
        t += ' cm'
    return t


# ---------------------------------------------------------------------------
# Páginas 2 e 3 — tabelas em grade
# ---------------------------------------------------------------------------
# Bandas de coluna (borda direita do valor) medidas na página 2.
COLUNAS_PRECO = [
    ('Grade 1', 470, 535),
    ('Grade 2', 540, 605),
    ('Grade 3', 610, 675),
    ('Grade 4', 680, 745),
    ('Couro', 750, 810),
]


def linhas_visuais(pagina):
    """Agrupa as palavras em linhas visuais (tolerância de 3 pt em y)."""
    linhas = {}
    for x0, y0, x1, y1, texto, *_ in pagina.get_text('words'):
        linhas.setdefault(round(y0 / 3), []).append((x0, y0, x1, y1, texto))
    out = []
    for _, palavras in sorted(linhas.items()):
        palavras.sort(key=lambda p: p[0])
        out.append(palavras)
    return out


def coluna_preco(x1):
    for nome, a, b in COLUNAS_PRECO:
        if a <= x1 <= b:
            return nome
    return None


def extrai_grade(pagina, num_pagina, linhas_out, conferencias):
    """Extrai uma tabela em grade (p. 2 ou 3). Retorna a lista de linhas."""
    linhas = linhas_visuais(pagina)
    produto_atual = None
    config_atual = None
    linha_atual = None  # dict da linha de produto em construção
    for palavras in linhas:
        y = palavras[0][1]
        # ignora cabeçalho, rodapé e notas
        texto_linha = ' '.join(p[4] for p in palavras)
        if any(k in texto_linha for k in ('Código', 'Preços em R$', 'Oficina Modelo',
                                          'Documento fictício', 'continua na próxima')):
            continue
        codigos = [p for p in palavras if COD_RE.match(p[4]) and p[0] < 60]
        if codigos:
            # fecha a linha anterior
            if linha_atual:
                linhas_out.append(linha_atual)
            codigo = codigos[0][4]
            produto = ' '.join(p[4] for p in palavras if 90 <= p[0] < 245)
            if produto:
                produto_atual = produto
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
                'codigo': codigo, 'produto': produto_atual, 'config': config,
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
        linhas_out.append(linha_atual)
    return linhas_out


# ---------------------------------------------------------------------------
# Página 4 — listas livres + correções
# ---------------------------------------------------------------------------
COD_LINHA_RE = re.compile(r'^([A-Z]{3}-\d{2,3})\s*·\s*(.+)$')
PRECO_LINHA_RE = re.compile(r'^(.+?)[\s.]{3,}(?:R\$\s*([\d.,]+)|sob consulta)\s*$')
VAR_SEM_PRECO_RE = re.compile(r'^(.+?)[\s.]{3,}\s*$')
PRECO_SOLTO_RE = re.compile(r'^R\$\s*([\d.,]+)\s*$')


def extrai_lista_livre(texto_pagina, num_pagina):
    """Extrai os produtos da p. 4. Retorna (itens, correcoes, promo_ate).

    Na extração de texto, o preço nem sempre está na mesma linha da variação:
    quando não cabe, ele "cai" para a linha seguinte ("Freijó . . ." / "R$ 6.850,00").
    Por isso a variação fica pendente (pending_variacao) até a linha do preço.
    """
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


def aplica_correcoes(itens_grade, itens_lista, correcoes, conferencias):
    """Aplica 'Correções desta edição' como sobrescrita, com registro."""
    for corr in correcoes:
        m = re.search(r'\(([A-Z]{3}-\d{2})\).*?R\$\s*(\d{1,3}(?:\.\d{3})*,\d{2})', corr)
        if m and 'couro' in corr.lower() and 'errado' in corr.lower():
            codigo, novo = m.group(1), m.group(2)
            valor, _ = parse_brl(novo)
            for row in itens_grade:
                if row['codigo'] == codigo and 'Couro' in row['precos']:
                    antigo = row['precos']['Couro']
                    row['precos']['Couro'] = novo
                    row.setdefault('correcao', {})['Couro'] = (
                        f'valor impresso {antigo} corrigido para R$ {novo} '
                        f'(Correções desta edição, p. 4)')
                    conferencias.append({
                        'tipo': 'Correção aplicada',
                        'onde': f'{codigo} · Couro (p. 2)',
                        'detalhe': f'Impresso: R$ {antigo}. Correção: R$ {novo}. '
                                   'O valor da correção prevalece.',
                        'acao': 'Aplicado automaticamente; conferente valida na revisão.'})
        if 'sai de linha' in corr:
            m2 = re.search(r'\(([A-Z]{3}-\d{2})\)', corr)
            data = re.search(r'(\d{2}/\d{2}/\d{4})', corr)
            if m2:
                conferencias.append({
                    'tipo': 'Descontinuação',
                    'onde': f'{m2.group(1)} · Travertino',
                    'detalhe': f'Sai de linha em {data.group(1) if data else "data na correção"}. '
                               'Pedidos aceitos até essa data.',
                    'acao': 'Marcar o item como descontinuado a partir da data; '
                            'não aceitar pedidos após ela.'})
        if 'volta a valer' in corr:
            m3 = re.search(r'\(([A-Z]{3}-\d{2})\)', corr)
            if m3:
                conferencias.append({
                    'tipo': 'Preço pós-promoção confirmado',
                    'onde': f'{m3.group(1)} · Freijó',
                    'detalhe': corr,
                    'acao': 'Manter as duas vigências (promoção e preço cheio).'})


# ---------------------------------------------------------------------------
# Página 5 — imagem (OCR)
# ---------------------------------------------------------------------------
VENV_PY = Path(__file__).parent / '.venv-ocr' / 'bin' / 'python'
OCR_HELPER = Path(__file__).parent / 'ocr_rapid.py'


def _desgruda(texto):
    """'PoltronaJucara' -> 'Poltrona Juçara'; 'Freijo' -> 'Freijó'."""
    import re as _re
    t = _re.sub(r'(?<=[a-zà-ú])(?=[A-Z])', ' ', texto)
    t = t.replace('Jucara', 'Juçara').replace('Juçara', 'Juçara')
    t = t.replace('Freijo', 'Freijó').replace('Calcario', 'Calcário')
    t = t.replace('decentro', 'de centro').replace('Tabela de preços', 'Tabela de preços')
    return t


def ocr_tokens_pagina5(pdf_path):
    """Extrai os tokens (texto + posição) da p. 5, que é imagem.

    Tenta, nesta ordem: RapidOCR (venv local) e tesseract TSV.
    Retorna (tokens, metodo) ou (None, motivo).
    """
    doc = fitz.open(pdf_path)
    pagina = doc[4]
    if pagina.get_text().strip():
        return None, 'a página 5 tem camada de texto (não é imagem)'
    pix = pagina.get_pixmap(dpi=200)
    img_path = Path('/tmp/case-p5-ocr.png')
    pix.save(img_path)
    # 1) RapidOCR (venv)
    if VENV_PY.exists() and OCR_HELPER.exists():
        r = subprocess.run([str(VENV_PY), str(OCR_HELPER), str(img_path)],
                           capture_output=True, text=True, timeout=180)
        if r.returncode == 0:
            try:
                import json
                tokens = json.loads(r.stdout)
                if tokens:
                    return tokens, 'OCR (RapidOCR/PaddleOCR, via venv)'
            except Exception:
                pass
    # 2) tesseract TSV (coordenadas por palavra)
    r = subprocess.run(['tesseract', str(img_path), 'stdout', '--psm', '6', '-l', 'por', 'tsv'],
                       capture_output=True, text=True, timeout=120)
    if r.returncode == 0 and r.stdout.strip():
        tokens = []
        linhas = r.stdout.splitlines()
        for ln in linhas[1:]:
            partes = ln.split('\t')
            if len(partes) == 12 and partes[11].strip():
                try:
                    x = float(partes[6]) + float(partes[8]) / 2
                    y = float(partes[7]) + float(partes[9]) / 2
                    tokens.append({'text': partes[11].strip(), 'x': x, 'y': y,
                                   'conf': float(partes[10]) / 100.0})
                except ValueError:
                    continue
        if tokens:
            return tokens, 'OCR (tesseract, por)'
    return None, 'nenhum mecanismo de OCR disponível (instale tesseract ou o venv RapidOCR)'


PRECO_TOKEN_RE = re.compile(r'^\d{1,3}(?:\.\d{3})*,\d{2}$')


def extrai_lancamentos_ocr(tokens):
    """Monta as linhas de preço da p. 5 a partir dos tokens do OCR (com posição)."""
    linhas = []

    def perto(tok, y, tol=28):
        return abs(tok['y'] - y) <= tol

    def coluna_mais_proxima(x, colunas):
        return min(colunas, key=lambda c: abs(c[1] - x))[0]

    # --- tabela 1: JUC-01 (grades) ---
    headers = {}
    for tok in tokens:
        t = tok['text'].replace(' ', '')
        if t in ('Grade1', 'Grade2', 'Grade3', 'Grade4', 'Couro'):
            headers[t.replace('Grade', 'Grade ')] = tok['x']
    juc = next((t for t in tokens if t['text'] == 'JUC-01'), None)
    if juc and len(headers) >= 4:
        y = juc['y']
        prod = next((t['text'] for t in tokens if perto(t, y) and 'Jucara' in t['text']), '')
        med = next((t['text'] for t in tokens if perto(t, y) and '×' in t['text']), '')
        precos = {}
        for tok in tokens:
            if PRECO_TOKEN_RE.match(tok['text']) and perto(tok, y):
                col = coluna_mais_proxima(tok['x'], list(headers.items()))
                precos[col] = tok['text']
        for grade in ['Grade 1', 'Grade 2', 'Grade 3', 'Grade 4', 'Couro']:
            val_txt = precos.get(grade)
            v, _ = parse_brl(val_txt) if val_txt else (None, None)
            linhas.append({
                'codigo': 'JUC-01', 'produto': _desgruda(prod) or 'Poltrona Juçara',
                'config': 'Lançamento 2027',
                'medidas': normaliza_medidas(med.replace('×', 'x')) if med else '',
                'variacao': grade, 'preco': v,
                'preco_original': ('R$ ' + val_txt) if val_txt else '—',
                'pagina': 5, 'fonte': 'OCR (p. 5, imagem)',
                'flags': (['sem preço na Grade 4 (— no original)'] if val_txt is None else [])})

    # --- tabela 2: CAL-01 (acabamentos) ---
    cal = next((t for t in tokens if t['text'] == 'CAL-01'), None)
    if cal:
        prod = next((t['text'] for t in tokens if 'Calcario' in t['text']), '')
        med = next((t['text'] for t in tokens if '×' in t['text'] and t['y'] > cal['y'] - 20
                    and t['y'] < cal['y'] + 20), '')
        for acab in ('Freijo', 'Travertino'):
            tok_acab = next((t for t in tokens if acab in t['text']), None)
            if not tok_acab:
                continue
            preco = next((t for t in tokens
                          if PRECO_TOKEN_RE.match(t['text']) and perto(t, tok_acab['y'])), None)
            v, _ = parse_brl(preco['text']) if preco else (None, None)
            linhas.append({
                'codigo': 'CAL-01', 'produto': _desgruda(prod) or 'Mesa de centro Calcário',
                'config': 'Lançamento 2027',
                'medidas': normaliza_medidas(med.replace('×', 'x')) if med else '',
                'variacao': _desgruda(acab), 'preco': v,
                'preco_original': ('R$ ' + preco['text']) if preco else '—',
                'pagina': 5, 'fonte': 'OCR (p. 5, imagem)', 'flags': []})
    return linhas


# ---------------------------------------------------------------------------
# Validações (a camada de conferência)
# ---------------------------------------------------------------------------
def valida_precos(linhas, conferencias):
    """Regras de validação sobre as linhas já extraídas."""
    # 1) monotonicidade por produto: Grade 1 < Grade 2 < Grade 3 < Grade 4 < Couro
    ordem = ['Grade 1', 'Grade 2', 'Grade 3', 'Grade 4', 'Couro']
    por_produto = {}
    for ln in linhas:
        por_produto.setdefault((ln['codigo'], ln['produto']), []).append(ln)
    for (codigo, produto), grupo in por_produto.items():
        def grade_de(ln):
            return ln['variacao'].split(' — ')[0]
        vals = {grade_de(ln): ln['preco'] for ln in grupo
                if grade_de(ln) in ordem and ln['preco'] is not None}
        seq = [(g, vals[g]) for g in ordem if g in vals]
        for (g1, v1), (g2, v2) in zip(seq, seq[1:]):
            if v2 < v1:
                esperado = None
                # palpite: dígito faltando (ex.: 1.389,00 -> 13.890,00)
                if v1 > 0 and v2 * 10 > v1 * 0.8 and v2 * 10 < v1 * 1.5:
                    esperado = v2 * 10
                for ln in grupo:
                    if grade_de(ln) == g2:
                        ln['flags'].append('PREÇO SUSPEITO')
                conferencias.append({
                    'tipo': 'Preço suspeito (possível erro de digitação)',
                    'onde': f'{codigo} · {g2}',
                    'detalhe': f'{g1}: R$ {fmt_brl(v1)}; {g2}: R$ {fmt_brl(v2)} — quebra a '
                               f'ordem crescente das grades.'
                               + (f' Palpite: R$ {fmt_brl(esperado)} (dígito faltando).'
                                  if esperado else ''),
                    'acao': 'NÃO corrigir automaticamente. Confirmar com o fornecedor '
                            'antes de publicar o preço.'})
    # 2) preços ausentes
    for ln in linhas:
        if ln['preco'] is None and 'PREÇO SUSPEITO' not in ln.get('flags', []):
            if ln.get('preco_original') in ('sob consulta', '—', None):
                motivo = ('sob consulta no original' if ln.get('preco_original') == 'sob consulta'
                          else 'sem preço no original (—)')
                ln['flags'].append('SEM PREÇO')
                conferencias.append({
                    'tipo': 'Sem preço',
                    'onde': f"{ln['codigo']} · {ln['variacao']}",
                    'detalhe': motivo + '.',
                    'acao': 'Deixar o preço em branco na planilha e pedir o valor ao '
                            'fornecedor; não publicar como zero.'})


# ---------------------------------------------------------------------------
# Montagem das linhas da planilha
# ---------------------------------------------------------------------------
def monta_linhas(itens_grade, itens_lista, lancamentos):
    linhas = []
    for row in itens_grade:
        for grade in ['Grade 1', 'Grade 2', 'Grade 3', 'Grade 4', 'Couro']:
            if grade not in row['precos']:
                continue
            txt = row['precos'][grade]
            valor, flag = parse_brl(txt)
            flags = []
            if flag:
                flags.append(flag)
            if 'correcao' in row and grade in row['correcao']:
                flags.append(row['correcao'][grade])
            linhas.append({
                'codigo': row['codigo'], 'produto': row['produto'],
                'config': row['config'], 'medidas': row['medidas'],
                'variacao': f"{grade} — {GRADES[grade]}",
                'preco': valor, 'preco_original': txt,
                'vigencia_de': VIGENCIA, 'vigencia_ate': '',
                'pagina': row['pagina'], 'fonte': f'Tabela em grade (p. {row["pagina"]})',
                'flags': flags})
    for it in itens_lista:
        # preço promocional vira uma linha própria, com vigência
        if it.get('preco_promo') is not None:
            linhas.append({
                'codigo': it['codigo'], 'produto': it['produto'],
                'config': it['descricao'] or '', 'medidas': it['medidas'],
                'variacao': it['variacao'], 'preco': it['preco_promo'],
                'preco_original': it['preco_promo_original'],
                'vigencia_de': VIGENCIA, 'vigencia_ate': '31/01/2027',
                'pagina': it['pagina'], 'fonte': 'Lista livre (p. 4)',
                'flags': [f"PROMOÇÃO até {it.get('promo_ate', '31/01/2027')} (preço cheio R$ "
                          f"{fmt_brl(it['preco'])} volta a valer depois dessa data)"]})
            linhas.append({
                'codigo': it['codigo'], 'produto': it['produto'],
                'config': it['descricao'] or '', 'medidas': it['medidas'],
                'variacao': it['variacao'], 'preco': it['preco'],
                'preco_original': it['preco_original'],
                'vigencia_de': it.get('vigencia_pos_promo', '01/02/2027'), 'vigencia_ate': '',
                'pagina': it['pagina'], 'fonte': 'Lista livre (p. 4)',
                'flags': ['Preço cheio (pós-promoção, confirmado nas Correções, p. 4)']})
        else:
            linhas.append({
                'codigo': it['codigo'], 'produto': it['produto'],
                'config': it['descricao'] or '', 'medidas': it['medidas'],
                'variacao': it['variacao'], 'preco': it['preco'],
                'preco_original': it['preco_original'],
                'vigencia_de': VIGENCIA, 'vigencia_ate': '',
                'pagina': it['pagina'], 'fonte': 'Lista livre (p. 4)',
                'flags': it.get('flags', [])})
    for ln in lancamentos:
        linhas.append({
            'codigo': ln['codigo'], 'produto': ln['produto'],
            'config': ln['config'], 'medidas': ln['medidas'],
            'variacao': (f"{ln['variacao']} — {GRADES[ln['variacao']]}"
                         if ln['variacao'] in GRADES else ln['variacao']),
            'preco': ln['preco'], 'preco_original': ln['preco_original'],
            'vigencia_de': VIGENCIA, 'vigencia_ate': '',
            'pagina': ln['pagina'], 'fonte': ln.get('fonte', 'OCR (p. 5, imagem)'),
            'flags': ln.get('flags', [])})
    return linhas


# ---------------------------------------------------------------------------
# Planilha
# ---------------------------------------------------------------------------
def escreve_xlsx(linhas, conferencias, resumo, caminho):
    wb = Workbook()
    # --- aba Preços ---
    ws = wb.active
    ws.title = 'Preços'
    cols = ['Código', 'Produto', 'Configuração', 'Medidas (cm)', 'Variação',
            'Preço (R$)', 'Preço no original', 'Vigência de', 'Vigência até',
            'Status', 'Observações', 'Fonte']
    hdr_fill = PatternFill('solid', fgColor='0F172A')
    hdr_font = Font(bold=True, color='FFFFFF', size=10)
    for j, c in enumerate(cols, 1):
        cell = ws.cell(row=1, column=j, value=c)
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    ws.row_dimensions[1].height = 30
    flag_fill = PatternFill('solid', fgColor='FEF3C7')
    for i, ln in enumerate(linhas, 2):
        status = 'OK' if not ln['flags'] else ('ATENÇÃO' if any('SUSPEITO' in f or 'SEM PREÇO' in f for f in ln['flags']) else 'OK (com nota)')
        vals = [ln['codigo'], ln['produto'], ln['config'], ln['medidas'], ln['variacao'],
                ln['preco'], ln['preco_original'], ln['vigencia_de'], ln['vigencia_ate'],
                status, '; '.join(ln['flags']), ln['fonte']]
        for j, v in enumerate(vals, 1):
            cell = ws.cell(row=i, column=j, value=v)
            cell.font = Font(size=10)
            if j == 6 and isinstance(v, (int, float)):
                cell.number_format = '#,##0.00'
            if j in (1, 6, 8, 9, 10):
                cell.alignment = Alignment(horizontal='center', vertical='center')
            else:
                cell.alignment = Alignment(vertical='center', wrap_text=True)
            if ln['flags']:
                cell.fill = flag_fill
    larguras = [10, 26, 34, 16, 32, 13, 16, 12, 12, 14, 52, 22]
    for j, w in enumerate(larguras, 1):
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = f'A1:{get_column_letter(len(cols))}{len(linhas) + 1}'
    # --- aba Conferência ---
    wc = wb.create_sheet('Conferência')
    for j, c in enumerate(['Tipo', 'Onde', 'Detalhe', 'Ação necessária'], 1):
        cell = wc.cell(row=1, column=j, value=c)
        cell.fill = hdr_fill
        cell.font = hdr_font
    for i, cf in enumerate(conferencias, 2):
        for j, k in enumerate(['tipo', 'onde', 'detalhe', 'acao'], 1):
            cell = wc.cell(row=i, column=j, value=cf[k])
            cell.font = Font(size=10)
            cell.alignment = Alignment(vertical='center', wrap_text=True)
    for j, w in enumerate([34, 26, 70, 60], 1):
        wc.column_dimensions[get_column_letter(j)].width = w
    wc.freeze_panes = 'A2'
    # --- aba Resumo ---
    wr = wb.create_sheet('Resumo')
    wr['A1'] = 'Tabela de preços — Oficina Modelo Móveis (nº 27, vigência a partir de 04/01/2027)'
    wr['A1'].font = Font(bold=True, size=12)
    r = 3
    for k, v in resumo.items():
        wr.cell(row=r, column=1, value=k).font = Font(bold=True, size=10)
        wr.cell(row=r, column=2, value=v).font = Font(size=10)
        r += 1
    wr.column_dimensions['A'].width = 44
    wr.column_dimensions['B'].width = 60
    # --- aba Regras ---
    wg = wb.create_sheet('Regras aplicadas')
    regras = [
        ('Preços em R$ por unidade, sem IPI. IPI de 5% é destacado na nota fiscal (não somado aqui).',
         'Condições gerais, p. 1'),
        ('Entrega na cidade do Rio de Janeiro; outras cidades têm frete cotado à parte.',
         'Condições gerais, p. 1'),
        ('Tecido do cliente (COM): preço da Grade 1 + 8%. Não aplicado na planilha — é regra de pedido, não de tabela.',
         'Condições gerais, p. 1, item 5'),
        ('Desconto de 3% para pagamento à vista e 30% de sinal: condições comerciais, não alteram o preço de tabela.',
         'Condições gerais, p. 1, item 4'),
        ('Correções desta edição (p. 4) prevalecem sobre os valores impressos nas p. 2-3.',
         'Correções, p. 4'),
        ('Preço sem centavos no original (ex.: R$ 2.350) foi normalizado para R$ 2.350,00 e sinalizado.',
         'Normalização'),
        ('"Sob consulta" e "—" viram preço em branco, nunca zero, e entram na fila de conferência.',
         'Regra de extração'),
        ('Preço que quebra a ordem crescente das grades é sinalizado como suspeito e NÃO é corrigido automaticamente.',
         'Validação'),
        ('Página 5 é imagem (sem texto): extraída por OCR e marcada como tal na coluna Fonte.',
         'OCR'),
    ]
    for j, c in enumerate(['Regra', 'Origem'], 1):
        cell = wg.cell(row=1, column=j, value=c)
        cell.fill = hdr_fill
        cell.font = hdr_font
    for i, (regra, origem) in enumerate(regras, 2):
        wg.cell(row=i, column=1, value=regra).font = Font(size=10)
        wg.cell(row=i, column=1).alignment = Alignment(wrap_text=True, vertical='center')
        wg.cell(row=i, column=2, value=origem).font = Font(size=10)
    wg.column_dimensions['A'].width = 110
    wg.column_dimensions['B'].width = 30
    wb.save(caminho)
    return caminho


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    pdf_path = Path(sys.argv[1]) if len(sys.argv) > 1 else PDF_PADRAO
    xlsx_path = Path(sys.argv[2]) if len(sys.argv) > 2 else XLSX_PADRAO
    if Workbook is None:
        print('ERRO: instale openpyxl (pip install openpyxl)')
        return 1
    doc = fitz.open(pdf_path)
    conferencias = []
    itens_grade = []
    for pi in (1, 2):  # páginas 2 e 3
        extrai_grade(doc[pi], pi + 1, itens_grade, conferencias)
    texto_p4 = doc[3].get_text()
    itens_lista, correcoes, promo_ate = extrai_lista_livre(texto_p4, 4)
    # vigência do preço cheio: dia seguinte ao fim da promoção
    vigencia_pos = '01/02/2027'
    if promo_ate:
        d, m_, a = map(int, promo_ate.split('/'))
        import datetime
        pos = datetime.date(a, m_, d) + datetime.timedelta(days=1)
        vigencia_pos = pos.strftime('%d/%m/%Y')
    for it in itens_lista:
        it['promo_ate'] = promo_ate or '31/01/2027'
        it['vigencia_pos_promo'] = vigencia_pos
    aplica_correcoes(itens_grade, itens_lista, correcoes, conferencias)
    # p. 5 — OCR
    tokens_ocr, metodo_ocr = ocr_tokens_pagina5(pdf_path)
    lancamentos = []
    if tokens_ocr:
        lancamentos = extrai_lancamentos_ocr(tokens_ocr)
        conferencias.append({
            'tipo': 'Página em imagem (OCR)',
            'onde': 'Lançamentos 2027 (p. 5)',
            'detalhe': f'A página 5 não tem camada de texto; foi extraída por {metodo_ocr}. '
                       f'{len(lancamentos)} linhas de preço recuperadas.',
            'acao': 'Revisar os valores da p. 5 na conferência (o OCR pode trocar dígitos).'})
    else:
        conferencias.append({
            'tipo': 'Página em imagem (OCR necessário)',
            'onde': 'Lançamentos 2027 (p. 5)',
            'detalhe': f'Não foi possível extrair texto: {metodo_ocr}. '
                       'Os lançamentos NÃO entraram na planilha.',
            'acao': 'Rodar o OCR (tesseract) ou digitar os 7 preços da p. 5 e reprocessar.'})
    linhas = monta_linhas(itens_grade, itens_lista, lancamentos)
    valida_precos(linhas, conferencias)
    n_ok = sum(1 for ln in linhas if not ln['flags'])
    n_flag = len(linhas) - n_ok
    n_sem_preco = sum(1 for ln in linhas if ln['preco'] is None)
    resumo = {
        'Fornecedor': FORNECEDOR,
        'Tabela': f'nº {TABELA_N} · vigência a partir de {VIGENCIA}',
        'Linhas de preço geradas': len(linhas),
        'Linhas sem ressalva': n_ok,
        'Linhas com ressalva (para conferência)': n_flag,
        'Linhas sem preço (sob consulta / —)': n_sem_preco,
        'Produtos distintos (códigos)': len({ln['codigo'] for ln in linhas}),
        'Itens da grade (p. 2-3)': sum(1 for ln in linhas if 'grade' in ln['fonte'].lower()),
        'Itens da lista livre (p. 4)': sum(1 for ln in linhas if 'Lista livre' in ln['fonte']),
        'Itens de lançamentos (p. 5, OCR)': len(lancamentos),
        'Exceções na aba Conferência': len(conferencias),
    }
    escreve_xlsx(linhas, conferencias, resumo, xlsx_path)
    print(f'OK: {len(linhas)} linhas de preço em {xlsx_path}')
    print(f'    sem ressalva: {n_ok} | com ressalva: {n_flag} | sem preço: {n_sem_preco}')
    print(f'    exceções: {len(conferencias)} | lançamentos (OCR p. 5): {len(lancamentos)}')
    for cf in conferencias:
        print(f"    - [{cf['tipo']}] {cf['onde']}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
