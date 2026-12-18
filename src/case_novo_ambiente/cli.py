"""CLI do case Novo Ambiente.

Fluxo completo:
    processar <arquivo> --saida planilha.xlsx   # lê e gera a planilha
    revisar planilha.xlsx [--decisoes d.json] [--aprovar-todas] [--saida revisao.json]
    publicar planilha.xlsx --revisao revisao.json --base precos.db [--exportar dir] [--api URL]
    reverter <versao> --base precos.db
    historico --base precos.db
    perfis [--diretorio perfis]                # perfis de fornecedor guardados
    monitoramento --base precos.db             # painel por período e por fornecedor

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
    from .util import FORNECEDOR
    catalogo = Catalogo.de_json(args.catalogo) if args.catalogo else _catalogo_padrao()
    tabela = processar_arquivo(args.arquivo, catalogo=catalogo,
                               fornecedor=args.fornecedor or FORNECEDOR,
                               perfis_dir=args.perfis_dir, base=args.base,
                               limiar_historico=args.limiar_historico)
    escreve_xlsx(tabela, args.saida)
    print(f'OK: {len(tabela.linhas)} linhas de preço em {args.saida}')
    print(f'    sem ressalva: {tabela.n_sem_ressalva} | '
          f'com ressalva: {len(tabela.linhas) - tabela.n_sem_ressalva} | '
          f'sem preço: {tabela.n_sem_preco}')
    print(f'    produtos: {tabela.n_produtos} | exceções: {len(tabela.excecoes)}')
    if args.perfis_dir:
        if tabela.perfil_usado:
            print('    perfil do fornecedor usado '
                  '(formato já conhecido).')
        else:
            print('    perfil do fornecedor criado '
                  f'(guardado em {args.perfis_dir}).')
        if tabela.perfil_mudou:
            print('    ATENÇÃO: o formato mudou em relação ao perfil '
                  'guardado — mudança registrada na auditoria do perfil.')
    for i, cf in enumerate(tabela.excecoes):
        print(f'    - [{cf.tipo}] {cf.onde}')
    return 0


def cmd_revisar(args):
    linhas, excecoes = ler_planilha_saida(args.planilha)
    if args.decisoes:
        decisoes = carregar_decisoes(args.decisoes)
    elif args.aprovar_todas:
        # aprova tudo que não é suspeito, sem preço nem fora do padrão;
        # esses ficam pendentes
        alvo = linhas_para_revisao(linhas, excecoes)
        decisoes = {}
        for ln in alvo:
            if any('SUSPEITO' in f or 'SEM PREÇO' in f or 'FORA DO PADRÃO' in f
                   for f in ln.flags):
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
        # métrica da tabela: o recebimento é aproximado pela data da
        # planilha (quando o processar a escreveu); o tempo é até agora
        from . import metricas as mod_metricas
        from datetime import datetime
        mtime = Path(args.planilha).stat().st_mtime
        inicio = datetime.fromtimestamp(mtime).strftime('%Y-%m-%d %H:%M:%S')
        metrica = {
            'tempo_seg': mod_metricas.tempo_desde(inicio),
            'n_linhas': len(linhas),
            'n_automaticas': sum(1 for ln in linhas if not ln.flags),
            'n_excecoes': len(excecoes),
            'n_rejeitadas': len(rejeitadas),
        }
        pub = publicar_linhas(
            aprovadas, conn, arquivo_origem=str(args.planilha),
            criado_por=args.por, exportar_para=args.exportar,
            api_endpoint=args.api, api_token=args.api_token,
            arquivo_jsonl=args.auditoria, metrica=metrica)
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


def cmd_perfis(args):
    from .perfis import ArmazenamentoPerfis
    armaz = ArmazenamentoPerfis(args.diretorio)
    perfis = armaz.listar()
    if not perfis:
        print(f'Nenhum perfil guardado em {args.diretorio}.')
        return 0
    print(f'{len(perfis)} perfil(is) em {args.diretorio}:')
    for p in perfis:
        print(f'  {p.fornecedor}')
        print(f'    arquivo: {p.tipo_arquivo or "-"} · parser: {p.parser or "-"} · '
              f'layouts: {", ".join(p.layouts) or "-"}')
        print(f'    tabelas processadas: {p.n_tabelas} · '
              f'correspondências: {len(p.correspondencias)} · '
              f'última atualização: {p.atualizado_em or "-"}')
    return 0


def cmd_monitoramento(args):
    from . import metricas as mod_metricas
    conn = conectar(args.base)
    try:
        p = mod_metricas.painel(conn, args.limiar_automaticas, args.limiar_tempo)
        geral = p['geral']
        if not geral['n_tabelas']:
            print('Nenhuma tabela publicada ainda — sem métricas.')
            return 0
        print(f"Tabelas processadas: {geral['n_tabelas']} · "
              f"linhas: {geral['linhas']} · "
              f"preços publicados: {geral['publicadas']}")
        print(f"% de linhas automáticas: {geral['pct_automaticas']:.0f}% · "
              f"exceções por tabela: {geral['excecoes_por_tabela']:.1f} · "
              f"tempo médio: {geral['tempo_medio_min']:.1f} min")
        print()
        print('Por fornecedor:')
        for f, r in p['por_fornecedor'].items():
            print(f"  {f}: {r['n_tabelas']} tabela(s), "
                  f"{r['pct_automaticas']:.0f}% automáticas, "
                  f"taxa de exceções {r['taxa_excecoes']:.0f}%, "
                  f"{r['tempo_medio_min']:.1f} min/tabela, "
                  f"{r['publicadas']} publicados")
        print()
        print('Por período:')
        for periodo, r in p['por_periodo'].items():
            print(f"  {periodo}: {r['n_tabelas']} tabela(s), "
                  f"{r['pct_automaticas']:.0f}% automáticas, "
                  f"{r['tempo_medio_min']:.1f} min/tabela, "
                  f"{r['publicadas']} publicados")
        print()
        if p['alertas']:
            print('Investigar:')
            for a in p['alertas']:
                print(f"  {a['fornecedor']}: {'; '.join(a['motivos'])}")
        else:
            print('Sem alertas: nenhum fornecedor abaixo do limiar.')
    finally:
        conn.close()
    return 0


def cmd_servir(args):
    from .web import servir as servir_web
    from .web.autenticacao import Autenticador
    autenticador = None
    if args.sem_autenticacao:
        print('AVISO: interface sem login — qualquer um com acesso à porta '
              'vê todas as tabelas. Só use em demonstração local.')
    else:
        autenticador = Autenticador(usuario=args.usuario, senha=args.senha,
                                    arquivo=args.credenciais)
        if autenticador.demo:
            print('AVISO: login de demonstração ativo (usuário demo / senha '
                  'demo). Troque as credenciais em produção — variáveis '
                  'CASE_WEB_USUARIO e CASE_WEB_SENHA, arquivo --credenciais '
                  'ou --usuario/--senha.')
    servir_web(porta=args.porta, base=args.base, diretorio=args.diretorio,
               erp_endpoint=args.erp, erp_token=args.erp_token,
               perfis_dir=args.perfis_dir, host=args.host,
               autenticador=autenticador,
               expiracao_sessoes_dias=args.expiracao_sessoes_dias)
    return 0


def cmd_erp(args):
    from .erp import servir as servir_erp
    servir_erp(porta=args.porta, base=args.base, host=args.host)
    return 0


def cmd_backup(args):
    from .backup import fazer_backup
    try:
        destino = fazer_backup(args.base, args.saida)
    except (FileNotFoundError, ValueError) as exc:
        print(f'Erro: {exc}')
        return 1
    print(f'Backup da base {args.base} salvo em {destino}.')
    return 0


def cmd_restaurar(args):
    from .backup import restaurar
    if not args.sim:
        resp = input(f'Restaurar {args.backup} em {args.base}? '
                     'A base atual será preservada como .bak. [s/N] '
                     ).strip().lower()
        if resp not in ('s', 'sim', 'y', 'yes'):
            print('Restauração cancelada — nada foi alterado.')
            return 1
    try:
        destino, preservado = restaurar(args.backup, args.base)
    except (FileNotFoundError, ValueError) as exc:
        print(f'Erro: {exc}')
        return 1
    print(f'Base restaurada de {args.backup} em {destino}.')
    if preservado:
        print(f'A base anterior foi preservada em {preservado}.')
    return 0


def cmd_metricas(args):
    from . import metricas as mod_metricas
    conn = conectar(args.base)
    try:
        res = mod_metricas.resumo(conn)
        if not res['n_tabelas']:
            print('Nenhuma tabela publicada ainda — sem métricas.')
            return 0
        print(f"Tabelas publicadas: {res['n_tabelas']}")
        print(f"Linhas de preço: {res['linhas']} "
              f"({res['pct_automaticas']:.0f}% automáticas, sem conferência)")
        print(f"Exceções: {res['excecoes']} "
              f"({res['excecoes_por_tabela']:.1f} por tabela)")
        print(f"Preços publicados: {res['publicadas']} | "
              f"rejeitados na revisão: {res['rejeitadas']}")
        print(f"Tempo médio do recebimento à publicação: "
              f"{res['tempo_medio_min']:.1f} min")
        print()
        print(f"{'Quando':<19}  {'Versão':>6}  {'Tempo':>7}  "
              f"{'Linhas':>6}  {'Autom.':>6}  {'Exc.':>4}  {'Public.':>7}")
        for m in mod_metricas.listar(conn):
            tempo = (f"{m['tempo_seg'] / 60:.1f} min"
                     if m['tempo_seg'] is not None else '-')
            print(f"{m['quando']:<19}  {m['versao']:>6}  {tempo:>7}  "
                  f"{m['n_linhas'] or 0:>6}  {m['n_automaticas'] or 0:>6}  "
                  f"{m['n_excecoes'] or 0:>4}  {m['n_publicadas'] or 0:>7}")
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
    pp.add_argument('--fornecedor', default=None,
                    help='nome do fornecedor (padrão: Oficina Modelo Móveis)')
    pp.add_argument('--perfis-dir', default=None,
                    help='diretório dos perfis de fornecedor (ex.: perfis)')
    pp.add_argument('--base', default=None,
                    help='base SQLite com preços já publicados: compara cada '
                         'preço com o último publicado (padrão: sem comparação)')
    pp.add_argument('--limiar-historico', type=float, default=None,
                    help='divergência em relação ao histórico, em fração, '
                         'acima da qual a linha vai para a conferência '
                         '(padrão: 0.30 = ±30%%)')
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

    pm = sub.add_parser('metricas', help='métricas: tempo, % automática, exceções')
    pm.add_argument('--base', default='precos.db', help='base SQLite (padrão: precos.db)')
    pm.set_defaults(func=cmd_metricas)

    pmo = sub.add_parser('monitoramento', help='painel: por período e por fornecedor, com alertas')
    pmo.add_argument('--base', default='precos.db', help='base SQLite (padrão: precos.db)')
    pmo.add_argument('--limiar-automaticas', type=float, default=80,
                     help='%% de linhas automáticas abaixo da qual sinaliza investigar (padrão: 80)')
    pmo.add_argument('--limiar-tempo', type=float, default=30,
                     help='tempo médio por tabela em minutos acima do qual sinaliza investigar (padrão: 30)')
    pmo.set_defaults(func=cmd_monitoramento)

    ppr = sub.add_parser('perfis', help='lista os perfis de fornecedor guardados')
    ppr.add_argument('--diretorio', default='perfis', help='diretório dos perfis (padrão: perfis)')
    ppr.set_defaults(func=cmd_perfis)

    ps = sub.add_parser('servir', help='interface web de conferência (localhost)')
    ps.add_argument('--porta', type=int, default=8000, help='porta (padrão: 8000)')
    ps.add_argument('--host', default='127.0.0.1',
                    help='interface de rede (padrão: 127.0.0.1; use 0.0.0.0 no Docker)')
    ps.add_argument('--base', default='precos.db', help='base SQLite (padrão: precos.db)')
    ps.add_argument('--diretorio', default=None,
                    help='diretório de trabalho dos uploads (padrão: temporário)')
    ps.add_argument('--erp', default=None,
                    help='endpoint do ERP de demonstração para a publicação '
                         '(ex.: http://127.0.0.1:9000/api/precos)')
    ps.add_argument('--erp-token', default=None, help='token Bearer para o ERP')
    ps.add_argument('--perfis-dir', default=None,
                    help='diretório dos perfis de fornecedor (padrão: perfis/ dentro do diretório de trabalho)')
    ps.add_argument('--usuario', default=None,
                    help='usuário do login (padrão: variável CASE_WEB_USUARIO, ou demo)')
    ps.add_argument('--senha', default=None,
                    help='senha do login (padrão: variável CASE_WEB_SENHA, ou demo)')
    ps.add_argument('--credenciais', default=None,
                    help='arquivo JSON com {"usuario": "...", "senha": "..."}')
    ps.add_argument('--sem-autenticacao', action='store_true',
                    help='desliga o login (só para demonstração local)')
    ps.add_argument('--expiracao-sessoes-dias', type=int, default=7,
                    help='sessões de tabela sem atividade há mais de N dias são '
                         'removidas ao iniciar (padrão: 7)')
    ps.set_defaults(func=cmd_servir)

    pe = sub.add_parser('erp', help='ERP de demonstração (localhost)')
    pe.add_argument('--porta', type=int, default=9000, help='porta (padrão: 9000)')
    pe.add_argument('--host', default='127.0.0.1',
                    help='interface de rede (padrão: 127.0.0.1; use 0.0.0.0 no Docker)')
    pe.add_argument('--base', default='erp.db', help='base SQLite do ERP (padrão: erp.db)')
    pe.set_defaults(func=cmd_erp)

    pb = sub.add_parser('backup', help='cópia consistente da base SQLite')
    pb.add_argument('--base', default='precos.db', help='base a copiar (padrão: precos.db)')
    pb.add_argument('--saida', required=True, help='arquivo do backup (ex.: backup.db)')
    pb.set_defaults(func=cmd_backup)

    pr2 = sub.add_parser('restaurar', help='restaura um backup (a base atual vira .bak)')
    pr2.add_argument('--backup', required=True, help='arquivo do backup')
    pr2.add_argument('--base', default='precos.db', help='base a restaurar (padrão: precos.db)')
    pr2.add_argument('--sim', action='store_true',
                     help='não pede confirmação')
    pr2.set_defaults(func=cmd_restaurar)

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
