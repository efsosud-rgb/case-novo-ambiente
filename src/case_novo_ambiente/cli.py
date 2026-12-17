"""CLI do case Novo Ambiente.

Fluxo completo:
    processar <arquivo> --saida planilha.xlsx   # lê e gera a planilha
    revisar planilha.xlsx [--decisoes d.json] [--aprovar-todas] [--saida revisao.json]
    publicar planilha.xlsx --revisao revisao.json --base precos.db [--exportar dir] [--api URL]
    reverter <versao> --base precos.db
    historico --base precos.db

Tudo offline e gratuito. ``python -m case_novo_ambiente <comando> --help``
mostra as opções de cada comando.
"""
import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .auditoria import listar as listar_auditoria
from .base_precos import conectar, listar_versoes, preco_vigente, reverter as reverter_versao
from .catalogo import Catalogo
from .modelos import Decisao
from .pipeline import processar_arquivo
from .planilha import escreve_xlsx, ler_planilha_saida
from .publicacao import publicar as publicar_linhas
from .revisao import (aplicar_revisao, carregar_decisoes, linhas_para_revisao,
                      revisar_interativo, salvar_decisoes)


def _catalogo_padrao():
    caminho = Path(__file__).resolve().parent.parent.parent / 'exemplos' / 'catalogo_exemplo.json'
    if caminho.exists():
        return Catalogo.de_json(caminho)
    return None


def cmd_processar(args):
    catalogo = Catalogo.de_json(args.catalogo) if args.catalogo else _catalogo_padrao()
    tabela = processar_arquivo(args.arquivo, catalogo=catalogo)
    escreve_xlsx(tabela, args.saida)
    print(f'OK: {len(tabela.linhas)} linhas de preço em {args.saida}')
    print(f'    sem ressalva: {tabela.n_sem_ressalva} | '
          f'com ressalva: {len(tabela.linhas) - tabela.n_sem_ressalva} | '
          f'sem preço: {tabela.n_sem_preco}')
    print(f'    produtos: {tabela.n_produtos} | exceções: {len(tabela.excecoes)}')
    for i, cf in enumerate(tabela.excecoes):
        print(f'    - [{cf.tipo}] {cf.onde}')
    return 0


def cmd_revisar(args):
    linhas, excecoes = ler_planilha_saida(args.planilha)
    if args.decisoes:
        decisoes = carregar_decisoes(args.decisoes)
    elif args.aprovar_todas:
        # aprova tudo que não é suspeito nem sem preço; esses ficam pendentes
        alvo = linhas_para_revisao(linhas, excecoes)
        decisoes = {}
        for ln in alvo:
            if any('SUSPEITO' in f or 'SEM PREÇO' in f for f in ln.flags):
                continue
            decisoes[ln.chave] = Decisao(chave=ln.chave, decisao='aprovar',
                                         por=args.por)
    else:
        decisoes = revisar_interativo(linhas, excecoes, por=args.por)
    aprovadas, rejeitadas, pendentes = aplicar_revisao(linhas, excecoes, decisoes)
    salvar_decisoes(decisoes, args.saida)
    print(f'Revisão salva em {args.saida}')
    print(f'    aprovadas: {len(aprovadas)} | rejeitadas: {len(rejeitadas)} | '
          f'pendentes (não publicadas): {len(pendentes)}')
    for ln in pendentes:
        print(f'    - pendente: [{ln.codigo} · {ln.variacao}] {ln.observacoes}')
    return 0


def cmd_publicar(args):
    linhas, excecoes = ler_planilha_saida(args.planilha)
    decisoes = carregar_decisoes(args.revisao) if args.revisao else {}
    aprovadas, rejeitadas, pendentes = aplicar_revisao(linhas, excecoes, decisoes)
    if pendentes:
        print(f'ATENÇÃO: {len(pendentes)} linha(s) pendente(s) sem decisão — '
              'não serão publicadas. Revise antes ou use --forcar para publicar '
              'só as aprovadas.')
        if not args.forcar:
            return 2
    if not aprovadas:
        print('Nada aprovado para publicar.')
        return 2
    conn = conectar(args.base)
    try:
        pub = publicar_linhas(
            aprovadas, conn, arquivo_origem=str(args.planilha),
            criado_por=args.por, exportar_para=args.exportar,
            api_endpoint=args.api, api_token=args.api_token,
            arquivo_jsonl=args.auditoria)
        print(f'Publicado: versão {pub.versao} com {pub.n_linhas} preços '
              f'na base {args.base}')
        for exp in pub.exportacoes:
            print(f'    - {exp}')
        if rejeitadas:
            print(f'    rejeitadas na revisão (fora da publicação): {len(rejeitadas)}')
    finally:
        conn.close()
    return 0


def cmd_reverter(args):
    conn = conectar(args.base)
    try:
        nova = reverter_versao(conn, args.versao, criado_por=args.por)
        from .auditoria import registrar
        registrar(conn, 'reversao',
                  f'Versão {nova} criada a partir da versão {args.versao}.',
                  quem=args.por, versao=nova)
        print(f'Revertido: versão {nova} criada com o conteúdo da versão {args.versao}.')
        print('    O histórico foi preservado — dá para desfazer a reversão também.')
    finally:
        conn.close()
    return 0


def cmd_historico(args):
    conn = conectar(args.base)
    try:
        versoes = listar_versoes(conn)
        if not versoes:
            print('Nenhuma versão publicada ainda.')
            return 0
        print(f'{"Versão":>6}  {"Criado em":<19}  {"Linhas":>6}  Origem')
        for v in versoes:
            extra = f" (reversão da v{v['reversao_de']})" if v['reversao_de'] else ''
            print(f"{v['numero']:>6}  {v['criado_em']:<19}  {v['n_linhas'] or 0:>6}  "
                  f"{v['arquivo_origem'] or '-'}{extra}")
        print()
        print('Auditoria (mais recentes):')
        for ev in listar_auditoria(conn, limite=15):
            print(f"  {ev['quando']}  {ev['quem'] or '-':<12}  {ev['acao']:<22}  {ev['detalhe']}")
        if args.preco:
            codigo, _, variacao = args.preco.partition(':')
            atual = preco_vigente(conn, codigo.strip(), variacao.strip() or None)
            print()
            if atual:
                print(f"Preço vigente de {codigo} ({atual['variacao']}): "
                      f"R$ {atual['preco']} (versão {atual['versao']})")
            else:
                print(f'Sem preço vigente para {codigo}.')
    finally:
        conn.close()
    return 0


def cmd_catalogo(args):
    catalogo = Catalogo.de_json(args.arquivo) if args.arquivo else _catalogo_padrao()
    if catalogo is None:
        print('Catálogo não encontrado.')
        return 1
    print(f'{len(catalogo)} produtos no catálogo:')
    for p in catalogo.produtos:
        print(f"  {p['codigo']:<8} {p['nome']}")
    return 0


def build_parser():
    p = argparse.ArgumentParser(
        prog='case-novo-ambiente',
        description='Tabelas de preço lidas por máquina, conferidas por gente.')
    p.add_argument('--version', action='version', version=f'%(prog)s {__version__}')
    sub = p.add_subparsers(dest='comando', required=True)

    pp = sub.add_parser('processar', help='lê um arquivo e gera a planilha')
    pp.add_argument('arquivo', help='PDF, XLSX, CSV, DOCX ou imagem')
    pp.add_argument('--saida', required=True, help='planilha XLSX de saída')
    pp.add_argument('--catalogo', help='catálogo JSON (padrão: exemplos/catalogo_exemplo.json)')
    pp.set_defaults(func=cmd_processar)

    pr = sub.add_parser('revisar', help='revisão humana das exceções')
    pr.add_argument('planilha', help='planilha gerada pelo processar')
    pr.add_argument('--decisoes', help='arquivo JSON com as decisões')
    pr.add_argument('--aprovar-todas', action='store_true',
                    help='aprova tudo, exceto preço suspeito e sem preço')
    pr.add_argument('--saida', default='revisao.json', help='arquivo de revisão (JSON)')
    pr.add_argument('--por', default='', help='quem está revisando')
    pr.set_defaults(func=cmd_revisar)

    pu = sub.add_parser('publicar', help='publica os preços aprovados no sistema')
    pu.add_argument('planilha', help='planilha gerada pelo processar')
    pu.add_argument('--revisao', help='arquivo JSON da revisão')
    pu.add_argument('--base', default='precos.db', help='base SQLite (padrão: precos.db)')
    pu.add_argument('--exportar', help='diretório para exportar JSON/CSV da versão')
    pu.add_argument('--api', help='endpoint da API do ERP (POST JSON)')
    pu.add_argument('--api-token', help='token Bearer para a API')
    pu.add_argument('--auditoria', help='arquivo JSONL espelho da auditoria')
    pu.add_argument('--por', default='', help='quem está publicando')
    pu.add_argument('--forcar', action='store_true',
                    help='publica as aprovadas mesmo com pendentes')
    pu.set_defaults(func=cmd_publicar)

    pv = sub.add_parser('reverter', help='reverte para uma versão anterior')
    pv.add_argument('versao', type=int, help='número da versão para restaurar')
    pv.add_argument('--base', default='precos.db', help='base SQLite')
    pv.add_argument('--por', default='', help='quem está revertendo')
    pv.set_defaults(func=cmd_reverter)

    ph = sub.add_parser('historico', help='lista versões, auditoria e preço vigente')
    ph.add_argument('--base', default='precos.db', help='base SQLite')
    ph.add_argument('--preco', help='consulta preço vigente: CODIGO ou CODIGO:variação')
    ph.set_defaults(func=cmd_historico)

    pc = sub.add_parser('catalogo', help='lista o catálogo interno de produtos')
    pc.add_argument('--arquivo', help='catálogo JSON (padrão: o de exemplo)')
    pc.set_defaults(func=cmd_catalogo)
    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == '__main__':
    raise SystemExit(main())
