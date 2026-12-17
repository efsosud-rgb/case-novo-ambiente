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
    with urllib.request.urlopen(url, timeout=10) as r:
        return r.read().decode('utf-8')


def post(url, dados, tipo):
    req = urllib.request.Request(url, data=dados, method='POST')
    req.add_header('Content-Type', tipo)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode('utf-8')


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
    print('DEMO OK')
finally:
    web.terminate()
    erp.terminate()
    web.wait(timeout=5)
    erp.wait(timeout=5)
