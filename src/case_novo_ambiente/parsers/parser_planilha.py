"""Parser de planilha/CSV/DOCX: linhas tabulares -> linhas de preço.

Recebe as linhas já lidas pela ingestão (dicts com chaves normalizadas) e
devolve dicts no mesmo formato interno dos parsers de PDF, para a montagem
final ser única. Preço pode vir como número ou como texto brasileiro.

Quando a linha não tem código, a correspondência com o catálogo é tentada
(pipeline): descrições parecidas apontam para o mesmo produto do cadastro.
Sem código e sem correspondência, a linha vai para a conferência humana
— nunca é inventado um código.
"""
from ..util import parse_brl, fmt_brl, normaliza_medidas, GRADES, VIGENCIA


def _preco_de(valor):
    """Número ou texto -> (valor float|None, flag)."""
    if valor is None or (isinstance(valor, str) and valor.strip() == ''):
        return None, None
    if isinstance(valor, (int, float)):
        return float(valor), None
    return parse_brl(str(valor))


def linhas_de_tabela(linhas_tabulares, fonte='Planilha', vigencia_de=None):
    """Converte as linhas tabulares em itens de preço (dicts)."""
    vigencia_de = vigencia_de or VIGENCIA
    itens = []
    for row in linhas_tabulares:
        codigo = str(row.get('codigo', '') or '').strip()
        produto = str(row.get('produto', '') or '').strip()
        config = str(row.get('config', '') or row.get('descricao', '') or '').strip()
        medidas = normaliza_medidas(str(row.get('medidas', '') or ''))
        variacao = str(row.get('variacao', '') or '').strip()
        if variacao in GRADES:
            variacao = f'{variacao} — {GRADES[variacao]}'
        preco_txt = row.get('preco', '')
        valor, flag = _preco_de(preco_txt)
        preco_original = row.get('preco_original') or (
            f'R$ {fmt_brl(valor)}' if valor is not None else '—')
        itens.append({
            'codigo': codigo, 'produto': produto, 'config': config,
            'medidas': medidas, 'variacao': variacao, 'preco': valor,
            'preco_original': str(preco_original),
            'vigencia_de': str(row.get('vigencia_de', '') or vigencia_de),
            'vigencia_ate': str(row.get('vigencia_ate', '') or ''),
            'pagina': 0, 'fonte': fonte,
            'flags': [flag] if flag else [],
        })
    return itens
