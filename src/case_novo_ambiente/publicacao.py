"""Publicação: a tabela aprovada atualiza o sistema — sem redigitar.

Três saídas, em ordem de preferência:
  (a) base local SQLite (o "ERP" de demonstração, versionado);
  (b) exportação JSON/CSV da versão publicada;
  (c) cliente HTTP genérico para a API do ERP real (endpoint configurável;
      sem servidor real aqui — só o cliente, com documentação no README).

Só entra o que foi aprovado na revisão. A publicação registra auditoria
e devolve um ``Publicacao`` com o número da versão.
"""
import csv
import json
import os
import urllib.request
import urllib.error
from pathlib import Path

from . import auditoria as mod_auditoria
from . import metricas as mod_metricas
from .base_precos import publicar_versao
from .modelos import Publicacao


def exportar_json(linhas, caminho):
    dados = [ln.para_dict() for ln in linhas]
    Path(caminho).write_text(json.dumps(dados, ensure_ascii=False, indent=2),
                             encoding='utf-8')
    return Path(caminho)


def exportar_csv(linhas, caminho):
    campos = ['codigo', 'produto', 'config', 'medidas', 'variacao', 'preco',
              'preco_original', 'vigencia_de', 'vigencia_ate', 'fonte']
    with open(caminho, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=campos, delimiter=';')
        w.writeheader()
        for ln in linhas:
            d = ln.para_dict()
            w.writerow({c: d.get(c, '') for c in campos})
    return Path(caminho)


def post_para_api(linhas, endpoint, token=None, timeout=30, versao=None,
                  fornecedor='', tabela_n='', criado_por=''):
    """Envia as linhas aprovadas para a API do ERP.

    POST {endpoint} com JSON: {"versao", "fornecedor", "tabela_n",
    "publicado_em", "publicado_por", "linhas": [...]}. O token vai no
    header Authorization (Bearer) quando informado. Devolve
    (status_http, corpo). Levanta URLError se o endpoint não responde.
    """
    from datetime import datetime
    corpo = json.dumps({
        'versao': versao,
        'fornecedor': fornecedor,
        'tabela_n': tabela_n,
        'publicado_em': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'publicado_por': criado_por,
        'linhas': [ln.para_dict() for ln in linhas],
    }, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(endpoint, data=corpo, method='POST')
    req.add_header('Content-Type', 'application/json')
    if token:
        req.add_header('Authorization', f'Bearer {token}')
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read().decode('utf-8', 'replace')


def publicar(linhas_aprovadas, conn, arquivo_origem='', tabela_n='',
             fornecedor='', criado_por='', exportar_para=None,
             api_endpoint=None, api_token=None, arquivo_jsonl=None,
             metrica=None):
    """Publica as linhas aprovadas. Devolve um ``Publicacao``.

    ``exportar_para`` é um diretório (gera ``publicacao-v<N>.json`` e
    ``publicacao-v<N>.csv``). ``api_endpoint`` dispara o POST para o ERP;
    se ele falhar, a publicação local NÃO é desfeita — o erro é registrado
    na auditoria e devolvido no objeto (campo ``exportacoes`` com o erro).
    ``metrica`` é um dict opcional com o contexto da tabela
    (tempo_seg, n_linhas, n_excecoes, n_rejeitadas); sem ele, a métrica
    é registrada com o que a publicação sabe (n_publicadas e
    n_automaticas das linhas aprovadas sem ressalva).
    """
    versao = publicar_versao(conn, linhas_aprovadas,
                             arquivo_origem=arquivo_origem, tabela_n=tabela_n,
                             fornecedor=fornecedor, criado_por=criado_por)
    pub = Publicacao(versao=versao, criado_em='', arquivo_origem=arquivo_origem,
                     tabela_n=tabela_n, fornecedor=fornecedor,
                     criado_por=criado_por, n_linhas=len(linhas_aprovadas))
    mod_auditoria.registrar(
        conn, 'publicacao',
        f'Versão {versao}: {len(linhas_aprovadas)} preços publicados '
        f'(tabela {tabela_n or "-"}, origem {arquivo_origem or "-"}).',
        quem=criado_por, versao=versao, arquivo_jsonl=arquivo_jsonl)
    met = dict(metrica or {})
    mod_metricas.registrar(
        conn, versao, arquivo_origem=arquivo_origem, fornecedor=fornecedor,
        tabela_n=tabela_n,
        tempo_seg=met.get('tempo_seg'),
        n_linhas=met.get('n_linhas', len(linhas_aprovadas)),
        n_automaticas=met.get(
            'n_automaticas',
            sum(1 for ln in linhas_aprovadas if not ln.flags)),
        n_excecoes=met.get('n_excecoes', 0),
        n_publicadas=len(linhas_aprovadas),
        n_rejeitadas=met.get('n_rejeitadas', 0))
    if exportar_para:
        dest = Path(exportar_para)
        dest.mkdir(parents=True, exist_ok=True)
        j = exportar_json(linhas_aprovadas, dest / f'publicacao-v{versao}.json')
        c = exportar_csv(linhas_aprovadas, dest / f'publicacao-v{versao}.csv')
        pub.exportacoes += [str(j), str(c)]
    if api_endpoint:
        try:
            status, corpo = post_para_api(
                linhas_aprovadas, api_endpoint, api_token,
                versao=versao, fornecedor=fornecedor, tabela_n=tabela_n,
                criado_por=criado_por)
            pub.exportacoes.append(f'API {api_endpoint}: HTTP {status}')
            mod_auditoria.registrar(
                conn, 'publicacao_api',
                f'Versão {versao} enviada para {api_endpoint} (HTTP {status}).',
                quem=criado_por, versao=versao, arquivo_jsonl=arquivo_jsonl)
        except Exception as exc:  # a API falhou; a base local continua valendo
            pub.exportacoes.append(f'API {api_endpoint}: ERRO ({exc})')
            mod_auditoria.registrar(
                conn, 'publicacao_api_erro',
                f'Versão {versao} NÃO chegou a {api_endpoint}: {exc}. '
                'A base local está atualizada; reenviar quando a API voltar.',
                quem=criado_por, versao=versao, arquivo_jsonl=arquivo_jsonl)
    return pub
