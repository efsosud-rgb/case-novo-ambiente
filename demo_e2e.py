"""Demonstração de ponta a ponta (o fluxo do README):
ERP (9000) + interface web (8000) -> upload do PDF de exemplo ->
conferência -> publicar -> ERP recebe os preços -> métricas.
Roda os dois servidores em threads e usa HTTP de verdade.
"""
import json
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

APP = Path(__file__).parent
VENV = APP / '.venv' / 'bin' / 'python'
PDF = APP / 'tests' / 'fixtures' / 'Case_IA_Tabela_de_Precos_Exemplo.pdf'
XLSX = APP / 'exemplos' / 'tabela_exemplo.xlsx'

tmp = Path(tempfile.mkdtemp(prefix='demo-case-'))
base = tmp / 'precos.db'
erp_base = tmp / 'erp.db'
web_dir = tmp / 'web'


def rodar(args, nome):
    p = subprocess.Popen([str(VENV), '-m', 'case_novo_ambiente'] + args,
                         cwd=APP, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)
    print(f'[{nome}] pid {p.pid}')
    return p


def get(url):
    req = urllib.request.Request(url, headers=COOKIE)
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read().decode('utf-8')


def post(url, dados, tipo):
    req = urllib.request.Request(url, data=dados, method='POST')
    req.add_header('Content-Type', tipo)
    for k, v in COOKIE.items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode('utf-8')


COOKIE = {}


def login(usuario, senha):
    """Login na interface web; guarda o cookie de sessão para os próximos
    requests. Sem ele, a interface redireciona para /login."""
    import http.client
    dados = urllib.parse.urlencode(
        {'usuario': usuario, 'senha': senha}).encode()
    conn = http.client.HTTPConnection('127.0.0.1', 8000, timeout=10)
    conn.request('POST', '/login', body=dados, headers={
        'Content-Type': 'application/x-www-form-urlencoded'})
    resp = conn.getresponse()
    cookie = resp.headers.get('Set-Cookie', '')
    status = resp.status
    resp.read()
    conn.close()
    assert status == 303, f'login devia redirecionar, veio {status}'
    assert 'sessao_web=' in cookie, 'o login devia devolver o cookie'
    COOKIE['Cookie'] = cookie.split(';')[0]


def esperar(url, tentativas=30):
    for _ in range(tentativas):
        try:
            get(url)
            return True
        except Exception:
            time.sleep(0.5)
    return False


erp = rodar(['erp', '--porta', '9000', '--base', str(erp_base)], 'ERP')
web = rodar(['servir', '--porta', '8000', '--base', str(base),
             '--diretorio', str(web_dir),
             '--erp', 'http://127.0.0.1:9000/api/precos'], 'WEB')
try:
    assert esperar('http://127.0.0.1:9000/'), 'ERP não subiu'
    assert esperar('http://127.0.0.1:8000/'), 'WEB não subiu'
    print('Ambos os servidores no ar.')

    # 0. login (demo / demo): sem cookie, a interface mostra a página de login
    sem_cookie = get('http://127.0.0.1:8000/')
    assert 'Entrar' in sem_cookie, 'sem login devia mostrar a página de login'
    login('demo', 'demo')
    print('Login demo/demo OK.')

    # 1. upload do PDF de exemplo
    corpo = (b'--limite\r\n'
             b'Content-Disposition: form-data; name="arquivo"; '
             b'filename="Case_IA_Tabela_de_Precos_Exemplo.pdf"\r\n'
             b'Content-Type: application/pdf\r\n\r\n'
             + PDF.read_bytes() + b'\r\n--limite--\r\n')
    t0 = time.time()
    pagina = post('http://127.0.0.1:8000/upload', corpo,
                  'multipart/form-data; boundary=limite')
    print(f'Upload + processamento: {time.time() - t0:.1f}s')
    m = re.search(r'(\d+) linhas', pagina)
    print('Linhas extraídas:', m.group(1) if m else '?')
    assert '105 linhas' in pagina, 'esperava 105 linhas'
    assert 'JAT-02' in pagina and 'Fila de conferência' in pagina

    # 2. decisões: corrige o preço suspeito, rejeita as sem preço,
    #    aprova as demais (preços válidos que só precisam de confirmação)
    itens = re.findall(
        r'Preço detectado: <strong>([^<]+)</strong>.*?'
        r'name="chave" value="([^"]+)"', pagina, re.DOTALL)
    print(f'Linhas na fila de conferência: {len(itens)}')
    for preco_txt, chave in itens:
        codigo = chave.split('|')[0]
        if codigo == 'JAT-02':
            decisao, preco = 'corrigir', '13.890,00'
        elif preco_txt.strip() == '—':
            decisao, preco = 'rejeitar', ''
        else:
            decisao, preco = 'aprovar', ''
        dados = urllib.parse.urlencode(
            {'chave': chave, 'decisao': decisao, 'preco': preco}).encode()
        post('http://127.0.0.1:8000/decidir', dados,
             'application/x-www-form-urlencoded')
    print('Decisões registradas.')

    # 3. publicar
    pagina = post('http://127.0.0.1:8000/publicar', b'',
                  'application/x-www-form-urlencoded')
    assert 'Publicado!' in pagina, pagina[:500]
    m = re.search(r'Versão <strong>(\d+)</strong> — (\d+) preço', pagina)
    print(f'Publicado: versão {m.group(1)}, {m.group(2)} preços')
    assert 'API http://127.0.0.1:9000/api/precos: HTTP 200' in pagina, \
        'o POST para o ERP não foi confirmado na página'

    # 4. ERP recebeu os preços?
    with urllib.request.urlopen(
            'http://127.0.0.1:9000/api/preco?codigo=JAT-02&variacao=Grade+2') as r:
        preco_erp = json.loads(r.read())
    print('Preço no ERP — JAT-02 Grade 2:', preco_erp['preco'])
    assert preco_erp['preco'] == 13890.0
    erp_html = get('http://127.0.0.1:9000/')
    m = re.search(r'(\d+) preço\(s\) vigente', erp_html)
    print('Preços vigentes no ERP:', m.group(1) if m else '?')

    # 5. histórico + métricas
    hist = get('http://127.0.0.1:8000/historico')
    assert '1 tabela(s)' in hist
    m = re.search(r'(\d+)% automáticas', hist)
    print('Métricas — % automáticas:', m.group(1) if m else '?')
    m = re.search(r'tempo médio do recebimento à publicação: ([\d.]+) min', hist)
    print('Métricas — tempo médio:', m.group(1), 'min' if m else '?')

    # 6. métricas pelo CLI
    out = subprocess.run([str(VENV), '-m', 'case_novo_ambiente', 'metricas',
                          '--base', str(base)], cwd=APP, capture_output=True,
                         text=True, timeout=30)
    print('--- metricas (CLI) ---')
    print(out.stdout)
    assert 'Tabelas publicadas: 1' in out.stdout

    # 7. segunda tabela ao mesmo tempo (sessão própria): o XLSX de exemplo
    corpo = (b'--limite\r\n'
             b'Content-Disposition: form-data; name="arquivo"; '
             b'filename="tabela_exemplo.xlsx"\r\n'
             b'Content-Type: application/octet-stream\r\n\r\n'
             + XLSX.read_bytes() + b'\r\n--limite--\r\n')
    pagina2 = post('http://127.0.0.1:8000/upload', corpo,
                   'multipart/form-data; boundary=limite')
    assert '105 linhas' in pagina2, 'segunda sessão: esperava 105 linhas'
    m = re.search(r'/tabela/([0-9a-f]{12})', pagina2)
    # o id da sessão aparece nos formulários da página
    assert m, 'a página da sessão não traz o id na URL dos formulários'
    sessao2 = m.group(1)
    print('Segunda sessão criada:', sessao2)
    # a lista mostra as duas tabelas
    lista = get('http://127.0.0.1:8000/')
    assert 'Case_IA_Tabela_de_Precos_Exemplo.pdf' in lista
    assert 'tabela_exemplo.xlsx' in lista
    print('Lista de sessões: 2 tabelas.')
    # decisões só na segunda sessão
    itens2 = re.findall(
        r'Preço detectado: <strong>([^<]+)</strong>.*?'
        r'name="chave" value="([^"]+)"', pagina2, re.DOTALL)
    for preco_txt, chave in itens2:
        codigo = chave.split('|')[0]
        if codigo == 'JAT-02':
            decisao, preco = 'corrigir', '13.890,00'
        elif preco_txt.strip() == '—':
            decisao, preco = 'rejeitar', ''
        else:
            decisao, preco = 'aprovar', ''
        dados = urllib.parse.urlencode(
            {'chave': chave, 'decisao': decisao, 'preco': preco}).encode()
        post(f'http://127.0.0.1:8000/tabela/{sessao2}/decidir', dados,
             'application/x-www-form-urlencoded')
    pagina2 = post(f'http://127.0.0.1:8000/tabela/{sessao2}/publicar', b'',
                   'application/x-www-form-urlencoded')
    assert 'Publicado!' in pagina2
    m = re.search(r'Versão <strong>(\d+)</strong> — (\d+) preço', pagina2)
    print(f'Segunda sessão publicada: versão {m.group(1)}, {m.group(2)} preços')

    # 8. ERP com vigência: os 101 publicados são 101 vigentes, e a ALE-65
    #    Freijó aparece duas vezes, cada uma na sua vigência
    erp_html = get('http://127.0.0.1:9000/')
    m = re.search(r'(\d+) preço\(s\) vigente', erp_html)
    print('Preços vigentes no ERP (após 2 publicações):',
          m.group(1) if m else '?')
    assert m and m.group(1) == '101', 'esperava 101 preços vigentes no ERP'
    def preco_em_data(data):
        q = urllib.parse.urlencode(
            {'codigo': 'ALE-65', 'variacao': 'Freijó', 'data': data})
        with urllib.request.urlopen(
                f'http://127.0.0.1:9000/api/preco?{q}') as r:
            return json.loads(r.read())

    promo = preco_em_data('2027-01-15')
    cheio = preco_em_data('2027-02-10')
    print('ALE-65 Freijó em 15/01/2027:', promo['preco'],
          '| em 10/02/2027:', cheio['preco'])
    assert promo['preco'] == 1390.0 and cheio['preco'] == 1650.0

    # 9. monitoramento: 2 tabelas, por fornecedor e por período
    mon = get('http://127.0.0.1:8000/monitoramento')
    assert '2 tabela(s)' in mon, 'o painel devia mostrar 2 tabelas'
    assert 'Oficina Modelo' in mon, 'o painel devia mostrar o fornecedor'
    assert 'Sem alertas' in mon, 'não devia haver alerta com 2 tabelas boas'
    out = subprocess.run([str(VENV), '-m', 'case_novo_ambiente',
                          'monitoramento', '--base', str(base)],
                         cwd=APP, capture_output=True, text=True, timeout=30)
    print('--- monitoramento (CLI) ---')
    print(out.stdout)
    assert 'Tabelas processadas: 2' in out.stdout
    assert 'Oficina Modelo' in out.stdout
    print('DEMO OK')
finally:
    web.terminate()
    erp.terminate()
    web.wait(timeout=5)
    erp.wait(timeout=5)
