"""Regras de validação: a camada de conferência.

A IA extrai e aponta; o humano decide. Nenhuma regra aqui corrige
silenciosamente um preço suspeito — ela sinaliza e deixa a decisão para a
revisão. A única sobrescrita automática é a que o próprio fornecedor
mandou: "Correções desta edição" prevalece sobre o valor impresso.

Regras:
  1. Correções desta edição (p. 4) sobrescrevem valores impressos.
  2. Monotonicidade das grades: Grade 1 < Grade 2 < Grade 3 < Grade 4 < Couro.
     Quebra de ordem = preço suspeito, com palpite (dígito faltando).
  3. Preço ausente ("sob consulta" / "—") fica em branco, nunca zero.
  4. Preço fora do padrão em relação ao histórico (``valida_contra_historico``):
     diverge do último preço publicado além do limiar (±30%) = possível
     dígito trocado no OCR ou na digitação. Não corrige nada — sinaliza.
"""
import re

from .modelos import Excecao
from .util import fmt_brl, parse_brl

LIMIAR_HISTORICO_PADRAO = 0.30


def aplica_correcoes(itens_grade, itens_lista, correcoes, excecoes):
    """Aplica 'Correções desta edição' como sobrescrita, com registro.

    ``itens_grade`` é a lista de itens da grade (dicts com 'precos');
    ``correcoes`` é a lista de textos da p. 4. As exceções geradas vão
    para a lista ``excecoes`` (Excecao).
    """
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
                    excecoes.append(Excecao(
                        tipo='Correção aplicada',
                        onde=f'{codigo} · Couro (p. 2)',
                        detalhe=f'Impresso: R$ {antigo}. Correção: R$ {novo}. '
                                'O valor da correção prevalece.',
                        acao='Aplicado automaticamente; conferente valida na revisão.'))
        if 'sai de linha' in corr:
            m2 = re.search(r'\(([A-Z]{3}-\d{2})\)', corr)
            data = re.search(r'(\d{2}/\d{2}/\d{4})', corr)
            if m2:
                excecoes.append(Excecao(
                    tipo='Descontinuação',
                    onde=f'{m2.group(1)} · Travertino',
                    detalhe=f'Sai de linha em {data.group(1) if data else "data na correção"}. '
                            'Pedidos aceitos até essa data.',
                    acao='Marcar o item como descontinuado a partir da data; '
                         'não aceitar pedidos após ela.'))
        if 'volta a valer' in corr:
            m3 = re.search(r'\(([A-Z]{3}-\d{2})\)', corr)
            if m3:
                excecoes.append(Excecao(
                    tipo='Preço pós-promoção confirmado',
                    onde=f'{m3.group(1)} · Freijó',
                    detalhe=corr,
                    acao='Manter as duas vigências (promoção e preço cheio).'))


def valida_precos(linhas, excecoes):
    """Regras de validação sobre as linhas já extraídas (LinhaPreco)."""
    # 1) monotonicidade por produto: Grade 1 < Grade 2 < Grade 3 < Grade 4 < Couro
    ordem = ['Grade 1', 'Grade 2', 'Grade 3', 'Grade 4', 'Couro']
    por_produto = {}
    for ln in linhas:
        por_produto.setdefault((ln.codigo, ln.produto), []).append(ln)
    for (codigo, produto), grupo in por_produto.items():
        def grade_de(ln):
            return ln.variacao.split(' — ')[0]
        vals = {grade_de(ln): ln.preco for ln in grupo
                if grade_de(ln) in ordem and ln.preco is not None}
        seq = [(g, vals[g]) for g in ordem if g in vals]
        for (g1, v1), (g2, v2) in zip(seq, seq[1:]):
            if v2 < v1:
                esperado = None
                # palpite: dígito faltando (ex.: 1.389,00 -> 13.890,00)
                if v1 > 0 and v2 * 10 > v1 * 0.8 and v2 * 10 < v1 * 1.5:
                    esperado = v2 * 10
                for ln in grupo:
                    if grade_de(ln) == g2:
                        ln.flags.append('PREÇO SUSPEITO')
                excecoes.append(Excecao(
                    tipo='Preço suspeito (possível erro de digitação)',
                    onde=f'{codigo} · {g2}',
                    detalhe=f'{g1}: R$ {fmt_brl(v1)}; {g2}: R$ {fmt_brl(v2)} — quebra a '
                            f'ordem crescente das grades.'
                            + (f' Palpite: R$ {fmt_brl(esperado)} (dígito faltando).'
                               if esperado else ''),
                    acao='NÃO corrigir automaticamente. Confirmar com o fornecedor '
                         'antes de publicar o preço.'))
    # 2) preços ausentes
    for ln in linhas:
        if ln.preco is None and 'PREÇO SUSPEITO' not in ln.flags:
            if ln.preco_original in ('sob consulta', '—', None):
                motivo = ('sob consulta no original' if ln.preco_original == 'sob consulta'
                          else 'sem preço no original (—)')
                ln.flags.append('SEM PREÇO')
                excecoes.append(Excecao(
                    tipo='Sem preço',
                    onde=f'{ln.codigo} · {ln.variacao}',
                    detalhe=motivo + '.',
                    acao='Deixar o preço em branco na planilha e pedir o valor ao '
                         'fornecedor; não publicar como zero.'))


def valida_contra_historico(linhas, excecoes, conn, limiar=LIMIAR_HISTORICO_PADRAO):
    """Preço fora do padrão em relação ao último preço publicado.

    Para cada linha com preço, compara com o último preço publicado do
    mesmo produto (código + variação). Divergência além do limiar
    (padrão ±30%) vira exceção 'Preço fora do padrão (histórico)' e a
    linha ganha a flag 'PREÇO FORA DO PADRÃO' — ela só é publicada com
    decisão humana (o status vira ATENÇÃO). Sem histórico para o produto,
    não há o que comparar e a linha segue normal. Linhas já marcadas
    'PREÇO SUSPEITO' não são repetidas: a monotonicidade já as pegou.

    É o que pega o dígito trocado que a correção pós-OCR não toca: um
    preço lido como R$ 1.389,00 quando o último publicado era
    R$ 13.890,00 cai 90% — fora do limiar. Um reajuste legítimo dentro
    do limiar (ex.: +10%) não é sinalizado.
    """
    from .base_precos import preco_anterior
    for ln in linhas:
        if ln.preco is None or 'PREÇO SUSPEITO' in ln.flags:
            continue
        anterior = preco_anterior(conn, ln.codigo, ln.variacao)
        if anterior is None or not anterior.get('preco'):
            continue
        antigo = anterior['preco']
        variacao_pct = (ln.preco - antigo) / antigo
        if abs(variacao_pct) > limiar:
            ln.flags.append('PREÇO FORA DO PADRÃO')
            excecoes.append(Excecao(
                tipo='Preço fora do padrão (histórico)',
                onde=f'{ln.codigo} · {ln.variacao}',
                detalhe=(f'Último preço publicado: R$ {fmt_brl(antigo)} '
                         f'(versão {anterior.get("versao")}). Novo preço: '
                         f'R$ {fmt_brl(ln.preco)} — variação de '
                         f'{variacao_pct:+.0%}.'),
                acao='Confirmar com o fornecedor antes de publicar: pode ser '
                     'dígito trocado no OCR ou na digitação, ou um reajuste real.'))
