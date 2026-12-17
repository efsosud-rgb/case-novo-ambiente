"""Planilha de saída (e leitura de volta): Preços, Conferência, Resumo, Regras.

A mesma estrutura do protótipo original, para a planilha gerada pelo
software completo ser idêntica à do case. ``ler_planilha_saida`` lê a
planilha de volta (é o que ``revisar`` e ``publicar`` usam).
"""
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

from .modelos import LinhaPreco, Excecao
from .util import fmt_brl

COLUNAS = ['Código', 'Produto', 'Configuração', 'Medidas (cm)', 'Variação',
           'Preço (R$)', 'Preço no original', 'Vigência de', 'Vigência até',
           'Status', 'Observações', 'Fonte']

REGRAS_APLICADAS = [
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
    ('Descrições parecidas apontam para o mesmo produto do cadastro (correspondência por similaridade); abaixo do limiar, vão para a conferência.',
     'Correspondência de produtos'),
    ('Depois de aprovada, a tabela atualiza o sistema sozinha (API, importação ou RPA), sem redigitação; só entra o que foi aprovado, com auditoria e reversão por versão.',
     'Publicação'),
]


def escreve_xlsx(tabela, caminho):
    """Escreve a planilha com as 4 abas. Devolve o caminho."""
    linhas, excecoes, resumo = tabela.linhas, tabela.excecoes, tabela.resumo
    wb = Workbook()
    # --- aba Preços ---
    ws = wb.active
    ws.title = 'Preços'
    hdr_fill = PatternFill('solid', fgColor='0F172A')
    hdr_font = Font(bold=True, color='FFFFFF', size=10)
    for j, c in enumerate(COLUNAS, 1):
        cell = ws.cell(row=1, column=j, value=c)
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    ws.row_dimensions[1].height = 30
    flag_fill = PatternFill('solid', fgColor='FEF3C7')
    for i, ln in enumerate(linhas, 2):
        vals = [ln.codigo, ln.produto, ln.config, ln.medidas, ln.variacao,
                ln.preco, ln.preco_original, ln.vigencia_de, ln.vigencia_ate,
                ln.status, ln.observacoes, ln.fonte]
        for j, v in enumerate(vals, 1):
            cell = ws.cell(row=i, column=j, value=v)
            cell.font = Font(size=10)
            if j == 6 and isinstance(v, (int, float)):
                cell.number_format = '#,##0.00'
            if j in (1, 6, 8, 9, 10):
                cell.alignment = Alignment(horizontal='center', vertical='center')
            else:
                cell.alignment = Alignment(vertical='center', wrap_text=True)
            if ln.flags:
                cell.fill = flag_fill
    larguras = [10, 26, 34, 16, 32, 13, 16, 12, 12, 14, 52, 22]
    for j, w in enumerate(larguras, 1):
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = f'A1:{get_column_letter(len(COLUNAS))}{len(linhas) + 1}'
    # --- aba Conferência ---
    wc = wb.create_sheet('Conferência')
    for j, c in enumerate(['Tipo', 'Onde', 'Detalhe', 'Ação necessária'], 1):
        cell = wc.cell(row=1, column=j, value=c)
        cell.fill = hdr_fill
        cell.font = hdr_font
    for i, cf in enumerate(excecoes, 2):
        for j, k in enumerate(['tipo', 'onde', 'detalhe', 'acao'], 1):
            cell = wc.cell(row=i, column=j, value=getattr(cf, k))
            cell.font = Font(size=10)
            cell.alignment = Alignment(vertical='center', wrap_text=True)
    for j, w in enumerate([34, 26, 70, 60], 1):
        wc.column_dimensions[get_column_letter(j)].width = w
    wc.freeze_panes = 'A2'
    # --- aba Resumo ---
    wr = wb.create_sheet('Resumo')
    wr['A1'] = (f'Tabela de preços — {tabela.fornecedor} '
                f'(nº {tabela.numero}, vigência a partir de {tabela.vigencia})'
                if tabela.numero else f'Tabela de preços — {tabela.fornecedor}')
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
    for j, c in enumerate(['Regra', 'Origem'], 1):
        cell = wg.cell(row=1, column=j, value=c)
        cell.fill = hdr_fill
        cell.font = hdr_font
    for i, (regra, origem) in enumerate(REGRAS_APLICADAS, 2):
        wg.cell(row=i, column=1, value=regra).font = Font(size=10)
        wg.cell(row=i, column=1).alignment = Alignment(wrap_text=True, vertical='center')
        wg.cell(row=i, column=2, value=origem).font = Font(size=10)
    wg.column_dimensions['A'].width = 110
    wg.column_dimensions['B'].width = 30
    caminho = Path(caminho)
    wb.save(caminho)
    return caminho


def ler_planilha_saida(caminho):
    """Lê uma planilha gerada por ``escreve_xlsx`` de volta.

    Retorna (linhas, excecoes) — listas de LinhaPreco e Excecao.
    """
    wb = load_workbook(Path(caminho), data_only=True)
    ws = wb['Preços']
    linhas = []
    for valores in ws.iter_rows(min_row=2, values_only=True):
        if valores[0] is None:
            continue
        flags = [f.strip() for f in str(valores[10] or '').split(';') if f.strip()]
        linhas.append(LinhaPreco(
            codigo=str(valores[0]), produto=str(valores[1] or ''),
            config=str(valores[2] or ''), medidas=str(valores[3] or ''),
            variacao=str(valores[4] or ''), preco=valores[5],
            preco_original=str(valores[6] or ''),
            vigencia_de=str(valores[7] or ''), vigencia_ate=str(valores[8] or ''),
            pagina=0, fonte=str(valores[11] or ''), flags=flags))
    excecoes = []
    if 'Conferência' in wb.sheetnames:
        wc = wb['Conferência']
        for valores in wc.iter_rows(min_row=2, values_only=True):
            if valores[0] is None:
                continue
            excecoes.append(Excecao(
                tipo=str(valores[0]), onde=str(valores[1] or ''),
                detalhe=str(valores[2] or ''), acao=str(valores[3] or '')))
    return linhas, excecoes
