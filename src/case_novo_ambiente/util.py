"""Utilidades compartilhadas: moeda brasileira, medidas, texto e constantes.

Reaproveitado do protótipo original (``prototipo.py``), com os mesmos
comportamentos — inclusive as armadilhas que o case testa de propósito.
"""
import re
import unicodedata

FORNECEDOR = 'Oficina Modelo Móveis'
TABELA_N = '27'
VIGENCIA = '04/01/2027'

# Grades de tecido (p. 1 do PDF de exemplo) — a variação traz o nome da grade.
GRADES = {
    'Grade 1': 'Linho misto e algodão',
    'Grade 2': 'Bouclé e chenille',
    'Grade 3': 'Veludo',
    'Grade 4': 'Linho puro',
    'Couro': 'Couro natural semianilina',
}

# Códigos de produto: 3 letras + 2 ou 3 dígitos (BAS-180, ARD-160).
COD_RE = re.compile(r'^[A-Z]{3}-\d{2,3}$')
COD_TXT_RE = re.compile(r'\b([A-Z]{3}-\d{2,3})\b')
PRECO_RE = re.compile(r'^(\d+(?:\.\d{3})*,\d{2}|\d+(?:\.\d{3})*)$')
PRECO_TOKEN_RE = re.compile(r'^\d{1,3}(?:\.\d{3})*,\d{2}$')


def parse_brl(texto):
    """'9.870,00' -> (9870.0, None) ; '2.350' -> (2350.0, 'sem centavos...').

    'sob consulta' / '—' / vazio -> (None, <motivo>). Preço ausente é
    representado por None — nunca zero.
    """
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
    if not texto:
        return ''
    t = texto.replace('×', 'x').replace('Ø', 'Ø ').strip()
    t = re.sub(r'(\d)\s*x\s*(\d)', r'\1 x \2', t)
    t = re.sub(r'\s+', ' ', t)
    if not t.endswith('cm'):
        t += ' cm'
    return t


def normaliza_texto(texto):
    """Normaliza uma descrição para comparação por similaridade.

    Minúsculas, sem acento, sem pontuação, espaços colapsados.
    'Sofá 3 lugares' -> 'sofa 3 lugares'; 'Sofa 3 lug.' -> 'sofa 3 lug'.
    """
    if not texto:
        return ''
    t = unicodedata.normalize('NFKD', texto)
    t = ''.join(c for c in t if not unicodedata.combining(c))
    t = t.lower()
    t = re.sub(r'[^a-z0-9]+', ' ', t)
    return re.sub(r'\s+', ' ', t).strip()
