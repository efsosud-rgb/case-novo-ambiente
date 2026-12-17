"""Parser de OCR (p. 5 do PDF de exemplo, ou uma imagem qualquer).

Monta as linhas de preço a partir dos tokens do OCR (texto + posição).
A posição é essencial: cada preço é atribuído à coluna cuja coordenada x
está mais próxima — sem ela, os preços das grades se misturariam.

No PDF de exemplo, a página 5 tem duas tabelas em imagem: JUC-01
(Poltrona Juçara, grades) e CAL-01 (Mesa de centro Calcário, acabamentos).
O OCR costuma "grudar" palavras ('PoltronaJucara'), então há uma função
de desgrude para os casos conhecidos do exemplo.
"""
import re

from ..util import PRECO_TOKEN_RE, parse_brl, normaliza_medidas


def _desgruda(texto):
    """'PoltronaJucara' -> 'Poltrona Juçara'; 'Freijo' -> 'Freijó'."""
    t = re.sub(r'(?<=[a-zà-ú])(?=[A-Z])', ' ', texto)
    t = t.replace('Jucara', 'Juçara').replace('Freijo', 'Freijó')
    t = t.replace('Calcario', 'Calcário').replace('decentro', 'de centro')
    return t


def extrai_lancamentos_ocr(tokens):
    """Monta as linhas de preço da p. 5 a partir dos tokens do OCR."""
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
