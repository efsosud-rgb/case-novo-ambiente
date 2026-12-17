"""Páginas HTML da interface de conferência.

HTML simples, CSS mínimo inline, sem JavaScript e sem framework: cada
ação é um formulário que faz POST e volta (redirect) para a página.
"""
import html

CSS = """
body{font-family:sans-serif;max-width:1100px;margin:1.5em auto;padding:0 1em;
     color:#222}
h1{font-size:1.4em} h2{font-size:1.15em;margin-top:1.5em}
nav{margin-bottom:1em} nav a{margin-right:1em}
table{border-collapse:collapse;width:100%;margin:.5em 0}
th,td{border:1px solid #ccc;padding:5px 8px;text-align:left;font-size:.92em}
th{background:#eee}
tr.atencao td{background:#fff3cd}
tr.ok td{background:#f2fbf2}
.badge{display:inline-block;padding:1px 7px;border-radius:10px;font-size:.8em}
.badge.atencao{background:#f0ad4e;color:#fff}
.badge.ok{background:#5cb85c;color:#fff}
.erro{background:#f8d7da;border:1px solid #f5c6cb;padding:.7em;margin:.7em 0}
.sucesso{background:#d4edda;border:1px solid #c3e6cb;padding:.7em;margin:.7em 0}
.aviso{background:#fff3cd;border:1px solid #ffeeba;padding:.7em;margin:.7em 0}
form.inline{display:inline}
input[type=text]{padding:4px 6px}
button{padding:5px 12px;cursor:pointer}
button.publicar{background:#28a745;color:#fff;border:0;font-size:1.05em;
                padding:8px 20px}
button:disabled{opacity:.5;cursor:not-allowed}
.muted{color:#666;font-size:.9em}
"""


def _base(titulo, corpo):
    return ('<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">'
            f'<title>{html.escape(titulo)}</title><style>{CSS}</style></head>'
            f'<body><nav><a href="/">Conferência</a>'
            f'<a href="/historico">Histórico</a></nav>'
            f'<h1>{html.escape(titulo)}</h1>{corpo}</body></html>')


def _fmt_preco(preco):
    if preco is None:
        return '—'
    return f'R$ {preco:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def _linha_tabela(ln, decisao=None):
    cls = 'atencao' if ln.flags else 'ok'
    badge = ('<span class="badge atencao">atenção</span>'
             if ln.flags else '<span class="badge ok">ok</span>')
    dec = ''
    if decisao:
        valor = (f' → R$ {decisao.preco_corrigido:,.2f}'.replace(',', 'X')
                 .replace('.', ',').replace('X', '.')
                 if decisao.preco_corrigido is not None else '')
        dec = (f'<br><span class="muted">Decisão: {decisao.decisao}{valor} '
               f'({html.escape(decisao.por or "")})</span>')
    return (f'<tr class="{cls}"><td>{html.escape(ln.codigo)}</td>'
            f'<td>{html.escape(ln.produto)}</td>'
            f'<td>{html.escape(ln.variacao)}</td>'
            f'<td>{_fmt_preco(ln.preco)}</td>'
            f'<td>{html.escape(ln.vigencia_de or "")}'
            f'{" até " + html.escape(ln.vigencia_ate) if ln.vigencia_ate else ""}</td>'
            f'<td>{badge} {html.escape(ln.observacoes)}{dec}</td></tr>')


def pagina_inicial(est):
    """Página única: upload, resumo, fila de conferência, linhas, publicar."""
    corpo = ''
    if est.get('erro'):
        corpo += f'<div class="erro">{html.escape(est["erro"])}</div>'
    corpo += ('<form method="post" action="/upload" enctype="multipart/form-data">'
              '<label>Arquivo da tabela (PDF, XLSX, CSV, DOCX ou imagem): '
              '<input type="file" name="arquivo" required></label> '
              '<button type="submit">Enviar e processar</button></form>')
    if not est.get('tem_tabela'):
        corpo += ('<p class="muted">Envie a tabela do fornecedor para começar. '
                  'O app lê o arquivo, gera a planilha e mostra as linhas '
                  'que precisam de conferência humana.</p>')
        return _base('Conferência de tabelas de preço', corpo)

    corpo += (f'<p><strong>Arquivo:</strong> {html.escape(est["arquivo"])} '
              f'· recebido em {html.escape(est["recebido_em"] or "")}<br>'
              f'<strong>{est["n_linhas"]} linhas</strong> · '
              f'{est["n_automaticas"]} automáticas (sem conferência) · '
              f'{len(est["para_revisao"])} para conferir · '
              f'{len(est["excecoes"])} exceções</p>')
    if est.get('ultima_publicacao'):
        pub = est['ultima_publicacao']
        corpo += (f'<div class="sucesso">Publicado! Versão '
                  f'<strong>{pub.versao}</strong> — {pub.n_linhas} preço(s).'
                  + ''.join(f'<br>{html.escape(s)}'
                            for s in (pub.exportacoes or []))
                  + '</div>')

    # -- fila de conferência --
    corpo += '<h2>Fila de conferência</h2>'
    if not est['para_revisao']:
        corpo += '<p>Nenhuma linha precisa de conferência — tudo automático.</p>'
    else:
        for ln in est['para_revisao']:
            dec = est['decisoes'].get(ln.chave)
            corpo += (f'<div style="border:1px solid #ccc;padding:.6em;margin:.5em 0">'
                      f'<strong>{html.escape(ln.codigo)} · '
                      f'{html.escape(ln.produto)} · '
                      f'{html.escape(ln.variacao)}</strong><br>'
                      f'Preço detectado: <strong>{_fmt_preco(ln.preco)}</strong>'
                      f' <span class="muted">({html.escape(ln.preco_original)})</span><br>'
                      f'<span class="muted">{html.escape(ln.observacoes)}</span>')
            if dec:
                corpo += (f'<br><span class="muted">Decisão atual: '
                          f'{html.escape(dec.decisao)}'
                          + (f' → {_fmt_preco(dec.preco_corrigido)}'
                             if dec.preco_corrigido is not None else '')
                          + '</span>')
            corpo += (f'<form method="post" action="/decidir">'
                      f'<input type="hidden" name="chave" '
                      f'value="{html.escape(ln.chave, quote=True)}"> '
                      f'<label>Corrigir para: <input type="text" name="preco" '
                      f'placeholder="13.890,00" size="12"></label> '
                      f'<button type="submit" name="decisao" value="aprovar">'
                      f'Aprovar</button> '
                      f'<button type="submit" name="decisao" value="corrigir">'
                      f'Corrigir valor</button> '
                      f'<button type="submit" name="decisao" value="rejeitar">'
                      f'Rejeitar</button></form></div>')

    # -- exceções detectadas --
    if est['excecoes']:
        corpo += '<h2>Exceções detectadas</h2><table><tr><th>Tipo</th><th>Onde</th>'
        corpo += '<th>Detalhe</th><th>Ação sugerida</th></tr>'
        for exc in est['excecoes']:
            corpo += (f'<tr><td>{html.escape(exc.tipo)}</td>'
                      f'<td>{html.escape(exc.onde)}</td>'
                      f'<td>{html.escape(exc.detalhe)}</td>'
                      f'<td>{html.escape(exc.acao)}</td></tr>')
        corpo += '</table>'

    # -- todas as linhas --
    corpo += '<h2>Linhas extraídas</h2>'
    corpo += ('<table><tr><th>Código</th><th>Produto</th><th>Variação</th>'
              '<th>Preço</th><th>Vigência</th><th>Observações</th></tr>')
    for ln in est['linhas']:
        corpo += _linha_tabela(ln, est['decisoes'].get(ln.chave))
    corpo += '</table>'

    # -- publicar --
    corpo += '<h2>Publicar</h2>'
    if est['pendentes']:
        corpo += (f'<div class="aviso">{len(est["pendentes"])} linha(s) '
                  f'ainda sem decisão — decida na fila acima antes de publicar.'
                  f'</div>')
    corpo += (f'<p>{len(est["aprovadas"])} aprovada(s) · '
              f'{len(est["rejeitadas"])} rejeitada(s) · '
              f'{len(est["pendentes"])} pendente(s)</p>'
              f'<form method="post" action="/publicar">'
              f'<button type="submit" class="publicar" '
              f'{"disabled" if est["pendentes"] or not est["aprovadas"] else ""}>'
              f'Publicar aprovados</button></form>'
              f'<p class="muted">Publicar grava os aprovados na base SQLite '
              f'(nova versão) e, se o ERP de demonstração estiver configurado, '
              f'envia os preços para ele.</p>')
    return _base('Conferência de tabelas de preço', corpo)


def pagina_historico(hist, consulta=None):
    """Versões, auditoria, métricas e consulta de preço vigente."""
    corpo = ''
    if hist.get('ultima_publicacao'):
        pub = hist['ultima_publicacao']
        corpo += (f'<div class="sucesso">Última publicação: versão '
                  f'<strong>{pub.versao}</strong> — {pub.n_linhas} preço(s).'
                  + ''.join(f'<br>{html.escape(s)}'
                            for s in (pub.exportacoes or []))
                  + '</div>')
    m = hist['metricas']
    corpo += '<h2>Métricas</h2>'
    if not m['n_tabelas']:
        corpo += '<p class="muted">Nenhuma tabela publicada ainda.</p>'
    else:
        corpo += (f'<p><strong>{m["n_tabelas"]} tabela(s)</strong> · '
                  f'{m["linhas"]} linha(s) · '
                  f'{m["pct_automaticas"]:.0f}% automáticas · '
                  f'{m["excecoes"]} exceções '
                  f'({m["excecoes_por_tabela"]:.1f} por tabela) · '
                  f'{m["publicadas"]} preço(s) publicado(s) · '
                  f'{m["rejeitadas"]} rejeitado(s) · '
                  f'tempo médio do recebimento à publicação: '
                  f'{m["tempo_medio_min"]:.1f} min</p>')
        corpo += ('<table><tr><th>Quando</th><th>Versão</th><th>Tempo</th>'
                  '<th>Linhas</th><th>Automáticas</th><th>Exceções</th>'
                  '<th>Publicados</th></tr>')
        for r in hist['metricas_lista']:
            tempo = (f'{r["tempo_seg"] / 60:.1f} min'
                     if r['tempo_seg'] is not None else '—')
            corpo += (f'<tr><td>{html.escape(r["quando"] or "")}</td>'
                      f'<td>{r["versao"]}</td><td>{tempo}</td>'
                      f'<td>{r["n_linhas"] or 0}</td>'
                      f'<td>{r["n_automaticas"] or 0}</td>'
                      f'<td>{r["n_excecoes"] or 0}</td>'
                      f'<td>{r["n_publicadas"] or 0}</td></tr>')
        corpo += '</table>'

    corpo += '<h2>Versões</h2>'
    if not hist['versoes']:
        corpo += '<p class="muted">Nenhuma versão publicada.</p>'
    else:
        corpo += ('<table><tr><th>Versão</th><th>Criada em</th><th>Tabela</th>'
                  '<th>Fornecedor</th><th>Linhas</th></tr>')
        for v in hist['versoes']:
            corpo += (f'<tr><td>{v["numero"]}</td>'
                      f'<td>{html.escape(v["criado_em"] or "")}</td>'
                      f'<td>{html.escape(v["tabela_n"] or "")}</td>'
                      f'<td>{html.escape(v["fornecedor"] or "")}</td>'
                      f'<td>{v["n_linhas"]}</td></tr>')
        corpo += '</table>'

    corpo += '<h2>Consultar preço vigente</h2>'
    corpo += ('<form method="get" action="/historico">'
              '<label>Código <input type="text" name="codigo" required></label> '
              '<label>Variação <input type="text" name="variacao"></label> '
              '<button type="submit">Consultar</button></form>')
    if consulta is not None:
        if consulta['resultado'] is None:
            corpo += ('<p class="aviso">Preço não encontrado para '
                      f'{html.escape(consulta["codigo"])}'
                      + (f' · {html.escape(consulta["variacao"])}'
                         if consulta['variacao'] else '') + '.</p>')
        else:
            r = consulta['resultado']
            vig = ''
            if r.get('vigencia_de'):
                vig = f', vigência a partir de {html.escape(r["vigencia_de"])}'
            corpo += (f'<p>Preço vigente de '
                      f'<strong>{html.escape(r["codigo"])} · '
                      f'{html.escape(r["variacao"] or "")}</strong>: '
                      f'<strong>{_fmt_preco(r["preco"])}</strong> '
                      f'(versão {r["versao"]}{vig})</p>')

    corpo += '<h2>Auditoria</h2>'
    if not hist['auditoria']:
        corpo += '<p class="muted">Sem eventos.</p>'
    else:
        corpo += ('<table><tr><th>Quando</th><th>Quem</th><th>Ação</th>'
                  '<th>Detalhe</th><th>Versão</th></tr>')
        for ev in hist['auditoria']:
            corpo += (f'<tr><td>{html.escape(ev["quando"] or "")}</td>'
                      f'<td>{html.escape(ev["quem"] or "")}</td>'
                      f'<td>{html.escape(ev["acao"])}</td>'
                      f'<td>{html.escape(ev["detalhe"] or "")}</td>'
                      f'<td>{ev["versao"] or ""}</td></tr>')
        corpo += '</table>'
    return _base('Histórico — versões, auditoria e métricas', corpo)
