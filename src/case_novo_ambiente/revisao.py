"""Revisão humana: a fila de conferência.

O humano não revisa 105 linhas — revisa as 9 exceções. Cada decisão fica
registrada num arquivo JSON (quem, quando, o que decidiu). Só as linhas
aprovadas seguem para a publicação; preço suspeito e sem preço nunca são
publicados sem uma decisão explícita.

Decisões possíveis por exceção:
  aprovar  — a linha entra na publicação como está;
  corrigir — a linha entra com o preço informado em ``preco_corrigido``;
  rejeitar — a linha NÃO entra na publicação.

Linhas sem nenhuma exceção são aprovadas automaticamente. Linhas com
ressalvas informativas ("OK (com nota)": correção aplicada, preço sem
centavos, promoção) também seguem — a nota fica registrada na planilha.
Só as linhas com status ATENÇÃO (PREÇO SUSPEITO, SEM PREÇO ou PREÇO FORA
DO PADRÃO) ficam pendentes sem decisão explícita: essas nunca são
publicadas no escuro.
"""
import json
from datetime import datetime
from pathlib import Path

from .modelos import Decisao


def _agora():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def carregar_decisoes(caminho):
    """Lê um arquivo de decisões JSON. Devolve {chave: Decisao}."""
    dados = json.loads(Path(caminho).read_text(encoding='utf-8'))
    decisoes = {}
    for d in dados.get('decisoes', []):
        dec = Decisao(chave=d['chave'], decisao=d['decisao'],
                      preco_corrigido=d.get('preco_corrigido'),
                      observacao=d.get('observacao', ''),
                      por=d.get('por', ''), quando=d.get('quando', ''))
        decisoes[dec.chave] = dec
    return decisoes


def salvar_decisoes(decisoes, caminho):
    """Grava as decisões em JSON. ``decisoes`` é um dict {chave: Decisao}."""
    dados = {'gerado_em': _agora(), 'decisoes': [
        {'chave': d.chave, 'decisao': d.decisao,
         'preco_corrigido': d.preco_corrigido, 'observacao': d.observacao,
         'por': d.por, 'quando': d.quando or _agora()}
        for d in decisoes.values()]}
    Path(caminho).write_text(json.dumps(dados, ensure_ascii=False, indent=2),
                             encoding='utf-8')
    return Path(caminho)


def _chave_da_excecao(excecao):
    """A exceção aponta para uma linha pelo campo 'onde' (ex.: 'JAT-02 · Grade 2').

    Devolve a chave da linha (codigo|variacao|vigencia) quando dá para
    identificar, ou None quando a exceção é genérica (ex.: página em imagem).
    """
    onde = excecao.onde or ''
    partes = [p.strip() for p in onde.split('·')]
    if len(partes) >= 2:
        import re
        m = re.match(r'^([A-Z]{3}-\d{2,3})', partes[0])
        if m:
            return m.group(1), partes[1].split('(')[0].strip()
    return None, None


def linhas_para_revisao(linhas, excecoes):
    """Devolve as linhas que precisam de decisão humana.

    Uma linha precisa de decisão se tem flag (PREÇO SUSPEITO, SEM PREÇO,
    ou qualquer outra ressalva) ou se uma exceção aponta para ela.
    """
    marcadas = set()
    for exc in excecoes:
        codigo, variacao = _chave_da_excecao(exc)
        if codigo:
            for ln in linhas:
                if ln.codigo == codigo and ln.variacao.startswith(variacao):
                    marcadas.add(ln.chave)
    return [ln for ln in linhas if ln.flags or ln.chave in marcadas]


def aplicar_revisao(linhas, excecoes, decisoes):
    """Aplica as decisões e devolve (aprovadas, rejeitadas, pendentes).

    ``decisoes`` é um dict {chave_da_linha: Decisao} ou {f'exc:{i}': Decisao}.
    Linhas sem flag e sem decisão são aprovadas automaticamente. Linhas com
    flag e sem decisão ficam pendentes (não publicadas).
    """
    # decisões por exceção -> traduz para chaves de linha
    por_linha = dict(decisoes)
    for i, exc in enumerate(excecoes):
        dec = decisoes.get(f'exc:{i}')
        if dec is None:
            continue
        codigo, variacao = _chave_da_excecao(exc)
        if codigo:
            for ln in linhas:
                if ln.codigo == codigo and ln.variacao.startswith(variacao):
                    por_linha[ln.chave] = dec
    aprovadas, rejeitadas, pendentes = [], [], []
    for ln in linhas:
        dec = por_linha.get(ln.chave)
        if dec is not None:
            if dec.decisao == 'aprovar':
                aprovadas.append(ln)
            elif dec.decisao == 'corrigir':
                from .modelos import LinhaPreco
                from .util import fmt_brl
                copia = LinhaPreco(**ln.para_dict())
                copia.preco = dec.preco_corrigido
                copia.preco_original = (f'R$ {fmt_brl(dec.preco_corrigido)}'
                                        if dec.preco_corrigido is not None
                                        else ln.preco_original)
                copia.flags = [f for f in ln.flags if 'SUSPEITO' not in f] + ['Preço corrigido na revisão']
                aprovadas.append(copia)
            else:  # rejeitar
                rejeitadas.append(ln)
        elif ln.status != 'ATENÇÃO':
            aprovadas.append(ln)
        else:
            pendentes.append(ln)
    return aprovadas, rejeitadas, pendentes


def revisar_interativo(linhas, excecoes, por=''):
    """Revisão guiada no terminal: pergunta exceção por exceção.

    Devolve o dict {chave: Decisao}. Preço suspeito e sem preço pedem
    decisão explícita; as demais exceções podem ser aprovadas em bloco.
    """
    alvo = linhas_para_revisao(linhas, excecoes)
    print(f'{len(alvo)} linha(s) para revisar ({len(excecoes)} exceções).')
    decisoes = {}
    for ln in alvo:
        print(f'\n[{ln.codigo} · {ln.variacao}] preço: '
              f'{ln.preco if ln.preco is not None else "(sem preço)"} '
              f'— {ln.observacoes}')
        while True:
            resp = input('  aprovar [a], corrigir preço [c], rejeitar [r]? ').strip().lower()
            if resp in ('a', 'c', 'r'):
                break
            print('  Responda a, c ou r.')
        if resp == 'a':
            decisoes[ln.chave] = Decisao(chave=ln.chave, decisao='aprovar', por=por, quando=_agora())
        elif resp == 'r':
            decisoes[ln.chave] = Decisao(chave=ln.chave, decisao='rejeitar', por=por, quando=_agora())
        else:
            novo = input('  Novo preço (R$, ex.: 13890,00): ').strip().replace('.', '').replace(',', '.')
            try:
                valor = float(novo)
            except ValueError:
                print('  Valor inválido — linha rejeitada.')
                decisoes[ln.chave] = Decisao(chave=ln.chave, decisao='rejeitar', por=por, quando=_agora())
                continue
            decisoes[ln.chave] = Decisao(chave=ln.chave, decisao='corrigir',
                                         preco_corrigido=valor, por=por, quando=_agora())
    return decisoes
