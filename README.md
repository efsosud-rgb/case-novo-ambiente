# Case Novo Ambiente — Tabelas de preço lidas por máquina, conferidas por gente

Software completo do case prático para a vaga de **Analista de IA e
Automação de Processos** da Novo Ambiente. O problema: todo mês chegam
tabelas de preço de fornecedores — cada uma num formato — e hoje alguém
confere e digita os preços. Este pacote lê qualquer arquivo, extrai os
preços, aponta as exceções para um humano decidir e, depois de aprovado,
atualiza o sistema sozinho, sem redigitação.

## O que ele faz

```
PDF / XLSX / CSV / DOCX / imagem
    -> ingestão (detecta o tipo e lê)
    -> classificação (que formato/layout é este?)
    -> parsers (grade, lista livre, OCR, planilha)
    -> regras (correções, monotonicidade, sem preço, normalização)
    -> correspondência (descrições parecidas = mesmo produto)
    -> planilha (Preços, Conferência, Resumo, Regras aplicadas)
    -> revisão humana (só as exceções)
    -> publicação (base SQLite versionada + auditoria + exportação)
```

- **Lê qualquer arquivo.** PDF, planilha, CSV, Word ou imagem: a IA
  identifica o tipo e o formato, e extrai do mesmo jeito. Não precisa
  pedir ao fornecedor para mandar num formato específico.
- **Correspondência de produtos.** O mesmo produto vem descrito de jeitos
  diferentes em cada fornecedor ("Sofá 3 lugares", "Sofa 3 lug.", "Sofá de
  3 lugares"). A similaridade aponta para o mesmo item do cadastro — sem
  duplicar e sem publicar o preço no produto errado. Abaixo do limiar, vai
  para a conferência humana.
- **A IA extrai e aponta; o humano decide.** Preço suspeito nunca é
  corrigido automaticamente; preço sem preço fica em branco, nunca zero.
  Só entram na publicação as linhas aprovadas. A conferência pode ser
  feita na **interface web** (upload, fila de exceções, aprovar/corrigir/
  rejeitar na página, botão Publicar) ou no terminal.
- **Publicação sem redigitar.** Depois de aprovada, a tabela atualiza o
  sistema: base local SQLite (o "ERP" de demonstração, versionado),
  exportação JSON/CSV e cliente HTTP para a API do ERP real. O **ERP de
  demonstração** é um servidor local de verdade: recebe o POST da
  publicação, guarda os preços na base própria **com vigência** e
  responde o preço vigente numa data (`GET /api/preco?codigo=X&variacao=Y&data=2027-02-01`
  — sem data, usa hoje). A ALE-65 Freijó aparece duas vezes: R$ 1.390,00
  até 31/01/2027 e R$ 1.650,00 a partir de 01/02/2027 — os 101 publicados
  são 101 vigentes.
- **Métricas.** Cada publicação registra tempo do recebimento à
  publicação, % de linhas automáticas, nº de exceções e nº de preços
  publicados — comando `metricas` e seção na interface web. O **painel
  de monitoramento** (`monitoramento` no CLI, aba "Monitoramento" na
  interface) amplia isso por fornecedor e por período, e sinaliza
  "investigar" quando a % de linhas automáticas de um fornecedor cai
  abaixo do limiar ou o tempo por tabela sobe acima dele — o sintoma
  típico de um formato que mudou.
- **Várias tabelas ao mesmo tempo.** Cada upload da interface web tem a
  sua sessão (`/tabela/<id>`), com o seu estado guardado em disco. A
  página inicial lista todas as tabelas com o seu status (processada, em
  conferência, publicada) — as decisões de uma não vazam para a outra.
- **Perfis de fornecedor.** O sistema lembra o formato de cada
  fornecedor: depois de processar uma tabela, guarda o perfil (tipo de
  arquivo, layouts, parser, mapeamento de colunas, correspondências de
  produtos) em `perfis/<fornecedor>.json`. Na próxima tabela do mesmo
  fornecedor, o perfil é usado (e registrado); se o formato mudar, o
  perfil é atualizado e a mudança vai para a auditoria do perfil.
  Comando `perfis` lista os perfis guardados.
- **Correção pós-OCR.** Depois do OCR, cada palavra lida é comparada
  com as palavras do catálogo e com um dicionário de termos do domínio
  (Freijó, Travertino, Bouclé, Chenille...). Leituras próximas de um
  único candidato claro são corrigidas — "Freij6" vira "Freijó" — e o
  que é ambíguo vai para a conferência humana como antes.
- **Auditoria e reversão.** Cada publicação é uma versão e registra quem
  aprovou, quando e qual versão da tabela. Reverter cria uma nova versão
  com o conteúdo da anterior — o histórico nunca é apagado.
- **Pronto para produção.** A interface web pede login (usuário e senha,
  configuráveis por ambiente, arquivo ou argumentos; padrão de
  demonstração `demo`/`demo`), as sessões de navegador expiram em 8h e
  as sessões de tabela sem atividade em 7 dias. O preço extraído é
  validado contra o último preço publicado (±30%, configurável) — um
  dígito trocado pelo OCR vira exceção, não preço publicado. A base tem
  backup e restauração pela CLI, e o pacote roda com `docker compose
  up` (web + ERP, volume para a base e as sessões).

## Resultado no PDF de exemplo

O fixture `tests/fixtures/Case_IA_Tabela_de_Precos_Exemplo.pdf`
("Oficina Modelo Móveis", tabela nº 27, 5 páginas) mistura três formatos
de propósito — e o pipeline reproduz os números do protótipo original:

- **105 linhas de preço, 24 produtos, 9 exceções** (96 sem ressalva).
- Exceções encontradas: preço suspeito JAT-02 Grade 2 (R$ 1.389,00, palpite
  R$ 13.890,00), correção CAM-01 Couro (R$ 7.490,00 → R$ 7.940,00),
  descontinuação QUA-45 Travertino (31/03/2027), promoção ALE-65 Freijó
  (R$ 1.390,00 até 31/01/2027, depois R$ 1.650,00) e a página 5 em imagem
  (Lançamentos 2027, extraída por OCR).

## Arquitetura

```
src/case_novo_ambiente/
  cli.py               # ponto de entrada (argparse)
  modelos.py           # LinhaPreco, Excecao, Tabela, Publicacao
  util.py              # moeda BR, medidas, normalização de texto
  ingestao/            # detecta o tipo e lê o arquivo
    leitor_pdf.py      # PyMuPDF (texto, palavras com posição, renderização)
    leitor_ocr.py      # RapidOCR (preferência) / tesseract (alternativa)
    leitor_planilha.py # openpyxl (XLSX)
    leitor_csv.py      # csv (stdlib, detecção de delimitador)
    leitor_docx.py     # python-docx (tabelas do documento)
    leitor_imagem.py   # OCR de imagem (PNG/JPG)
  classificacao.py     # formato/layout do arquivo e de cada página do PDF
  parsers/
    parser_grade.py    # tabelas em grade (por posição das colunas)
    parser_lista.py    # listas livres (variação pendente quando o preço cai)
    parser_ocr.py      # tokens OCR com coordenadas (genérico: linhas/colunas)
    parser_planilha.py # XLSX/CSV/DOCX -> linhas
  regras.py            # correções, monotonicidade, sem preço, normalização
  correcao_ocr.py      # correção pós-OCR contra o catálogo (Freij6 -> Freijó)
  perfis.py            # perfis de fornecedor (memória do formato, JSON)
  correspondencia.py   # similaridade de descrições (difflib + tokens)
  catalogo.py          # catálogo interno (JSON)
  planilha.py          # gera/lê o XLSX (Preços, Conferência, Resumo, Regras)
  revisao.py           # fila de conferência humana (decisões em JSON)
  publicacao.py        # publica: SQLite + JSON/CSV + cliente HTTP da API
  base_precos.py       # base SQLite versionada, reversão, preço vigente
  auditoria.py         # trilha de auditoria (quem, quando, qual versão)
  metricas.py          # métricas por tabela + painel de monitoramento
  erp.py               # ERP de demonstração (servidor HTTP local, base própria, vigência)
  web/                 # interface web de conferência (stdlib http.server)
    interface.py       # fluxo: upload -> processar -> decidir -> publicar
    sessoes.py         # sessões de tabela (uma por upload, guardadas em disco)
    paginas.py         # HTML (lista de sessões, conferência, histórico, monitoramento)
    servidor.py        # rotas HTTP + parser multipart próprio
  pipeline.py          # orquestra o fluxo completo
```

## Instalação

Python 3.10+ (testado no 3.12). Tudo gratuito/open-source e offline —
nenhuma API paga, nenhuma chave.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -e .
```

O OCR é opcional, mas recomendado: sem RapidOCR nem tesseract, páginas
em imagem (como a p. 5 do exemplo) são sinalizadas e não entram na
planilha. Com `requirements.txt`, o RapidOCR já vem incluído; na primeira
execução ele baixa os modelos (gratuitos, PaddleOCR) e guarda em cache.

## Demonstração (fluxo completo pela interface web)

A forma mais rápida de ver o software funcionando é a interface web,
com o ERP de demonstração recebendo a publicação. Dois terminais (ou
dois processos em segundo plano), na raiz do repositório, com o venv
ativo:

```bash
# Terminal 1 — ERP de demonstração (porta 9000, base própria erp.db)
python -m case_novo_ambiente erp --porta 9000 --base erp.db

# Terminal 2 — interface de conferência (porta 8000), apontando para o ERP
python -m case_novo_ambiente servir --porta 8000 --base precos.db \
    --erp http://127.0.0.1:9000/api/precos
```

Depois, no navegador, em http://127.0.0.1:8000/:

> A interface e o ERP usam **só a biblioteca padrão** (`http.server`) —
> nenhuma dependência nova. A interface **pede login**: o padrão de
> demonstração é usuário `demo`, senha `demo`. **Troque as
> credenciais em produção** (ver "Autenticação e expiração de sessão"
> abaixo) — `demo`/`demo` é só para demonstração local.

0. **Faça login** com usuário `demo` e senha `demo`. Sem login, a
   interface mostra só a página de login; as decisões e publicações
   registram quem as fez.
1. **Envie o PDF de exemplo** (`tests/fixtures/Case_IA_Tabela_de_Precos_Exemplo.pdf`).
   O app processa e mostra **105 linhas**, com as exceções em destaque.
2. **Fila de conferência (9 linhas):** cada uma mostra o que foi
   detectado, o valor suspeito e o palpite. Decida na página:
   - JAT-02 Grade 2 — **Corrigir** para `13.890,00` (o palpite);
   - as 4 linhas sem preço (CAM-01 Grade 4, IPE-01 Couro, ARD-160 Laca
     colorida, JUC-01 Grade 4) — **Rejeitar** (não há preço a publicar);
   - as demais (CAM-01 Couro, QUA-45 Travertino, ALE-65 Freijó) —
     **Aprovar** (preços válidos, só precisam de confirmação humana).
3. **Publicar:** o botão publica os aprovados — **versão 1, 101 preços**
   (100 automáticos + o JAT-02 corrigido) — e mostra a confirmação do
   POST ao ERP (`API http://127.0.0.1:9000/api/precos: HTTP 200`).
4. **Confira no ERP:** em http://127.0.0.1:9000/ a lista de preços
   vigentes (**101, um por código+variação+vigência**) e a consulta:
   código `JAT-02`, variação `Grade 2` → **R$ 13.890,00**. A vigência
   funciona por data: código `ALE-65`, variação `Freijó`, data
   `2027-01-15` → **R$ 1.390,00** (promoção); data `2027-02-10` →
   **R$ 1.650,00** (preço cheio).
5. **Histórico:** na aba "Histórico" da interface (ou
   `python -m case_novo_ambiente metricas --base precos.db`): 1 tabela,
   105 linhas, **91% automáticas**, 9 exceções, 101 publicados,
   4 rejeitados, tempo médio do recebimento à publicação.
6. **Segunda tabela ao mesmo tempo:** envie `exemplos/tabela_exemplo.xlsx`
   — ela abre a sua própria sessão (`/tabela/<id>`), sem tocar na
   primeira. Decida e publique do mesmo jeito (versão 2, 101 preços).
   A página inicial lista as duas, cada uma com o seu status.
7. **Monitoramento:** na aba "Monitoramento" da interface (ou
   `python -m case_novo_ambiente monitoramento --base precos.db`):
   2 tabelas, por fornecedor e por período, com o alerta "investigar"
   quando a % de linhas automáticas de um fornecedor cair abaixo de 80%
   ou o tempo por tabela subir acima de 30 minutos.

O mesmo fluxo pode ser repetido pelo script `demo_e2e.py` (sobe os dois
servidores, faz os dois uploads, as decisões e as publicações por HTTP,
confere a vigência no ERP e o painel, e imprime os números):
`.venv/bin/python demo_e2e.py`.

## Demonstração (fluxo completo pelo terminal)

Na raiz do repositório, com o venv ativo:

```bash
# 1. Processar o PDF de exemplo -> planilha (105 linhas, 24 produtos, 9 exceções)
python -m case_novo_ambiente processar tests/fixtures/Case_IA_Tabela_de_Precos_Exemplo.pdf --saida tabela.xlsx

# 2. Revisar: aprova tudo, exceto preço suspeito e sem preço (ficam pendentes)
python -m case_novo_ambiente revisar tabela.xlsx --aprovar-todas --saida revisao.json --por eric

# 2b. Ou revisar com decisões explícitas (exemplo incluído: corrige o JAT-02
#     para R$ 13.890,00, confirmado com o fornecedor, e rejeita os 4 sem preço)
python -m case_novo_ambiente revisar tabela.xlsx --decisoes exemplos/decisoes_exemplo.json --saida revisao.json --por eric

# 3. Publicar os aprovados na base SQLite (+ exportar JSON/CSV da versão)
python -m case_novo_ambiente publicar tabela.xlsx --revisao revisao.json --base precos.db --exportar exports --por eric

# 4. Ver o histórico, a auditoria e o preço vigente
python -m case_novo_ambiente historico --base precos.db --preco "JAT-02:Grade 2 — Bouclé e chenille"

# 5. Reverter para uma versão anterior (cria uma nova versão com o conteúdo dela)
python -m case_novo_ambiente reverter 1 --base precos.db --por eric
```

Com as decisões de exemplo, o fluxo publica **101 preços** (100 aprovados
+ o JAT-02 corrigido) e deixa os 4 sem preço fora da base, até o fornecedor
enviar os valores.

Outros formatos:

```bash
# A mesma tabela em XLSX e em CSV reproduz as 105 linhas
python -m case_novo_ambiente processar exemplos/tabela_exemplo.xlsx --saida de_xlsx.xlsx
python -m case_novo_ambiente processar exemplos/tabela_exemplo.csv --saida de_csv.xlsx

# Publicar também na API do ERP (POST JSON). Contra o ERP de demonstração:
python -m case_novo_ambiente erp --porta 9000 --base erp.db &
python -m case_novo_ambiente publicar tabela.xlsx --revisao revisao.json --base precos.db \
    --api http://127.0.0.1:9000/api/precos
# Contra o ERP real, troque a URL (e passe --api-token quando houver).
```

## Perfis de fornecedor

O sistema lembra o formato de cada fornecedor. Na primeira tabela, ele
aprende (tipo de arquivo, layouts, parser, colunas, correspondências de
produtos) e guarda em `perfis/<fornecedor>.json`; na próxima, usa o
perfil guardado — e registra que usou. Se o formato mudar, o perfil é
atualizado e a mudança vai para o histórico do perfil.

```bash
# processar guardando/usando o perfil do fornecedor
python -m case_novo_ambiente processar tabela.xlsx --saida saida.xlsx \
    --fornecedor "Oficina Modelo" --perfis-dir perfis

# listar os perfis guardados
python -m case_novo_ambiente perfis --diretorio perfis
```

A interface web usa perfis por padrão (em `perfis/` dentro do diretório
de trabalho; `--perfis-dir` muda o local). O ciclo é testado: processar
a mesma tabela duas vezes — a segunda usa o perfil, e uma
correspondência aprendida na primeira (ex.: uma linha sem código que o
catálogo resolveu) é aplicada na segunda sem precisar do catálogo.

## Correção pós-OCR

Depois do OCR, cada palavra lida é comparada com o vocabulário — as
palavras do catálogo de produtos mais um pequeno dicionário de termos do
domínio (Freijó, Travertino, Bouclé, Chenille, Calcário, Juçara...).
A regra, em `correcao_ocr.py`:

- **Grafia canônica:** a palavra lida sem acento volta à grafia do
  catálogo ("Jucara" → "Juçara", "Calcario" → "Calcário", "Freijo" →
  "Freijó"). É uma restauração, não um palpite.
- **Distância de edição pequena, com dígito:** só quando a palavra tem
  um dígito (o erro típico de OCR: "Freij6" por "Freijó", "M6veis" por
  "Móveis") e há um **único** candidato claro a 1 ou 2 edições.
- **Não corrige:** códigos (`ALE-65`), preços (`1.650,00`), medidas
  (`180x90cm`), palavras curtas (menos de 4 letras) e dígitos finais
  significativos ("Grade1" é a grade 1, não um erro).
- **Sem dígito, não há palpite por distância:** "valor" não vira "valer",
  "linha" não vira "Linho", "pregos" não vira "Preços" — palavras certas
  a 1 edição de outra. O que é ambíguo vai para a conferência humana.

As correções aplicadas ficam registradas no detalhe da exceção de OCR
("Correções pós-OCR aplicadas: Freij6 → Freijó, ..."). Validado com a
p. 4 renderizada como imagem: 23 linhas, "Freijó" correto; e com a
p. 5: 7 linhas, nomes de produto intactos.

## Métricas e monitoramento

Cada publicação registra uma linha na tabela `metricas` da base SQLite:
tempo do recebimento à publicação, nº de linhas, nº de linhas automáticas
(sem conferência), nº de exceções, nº de preços publicados e nº de
rejeitados. O tempo é medido do recebimento do arquivo (upload na
interface, ou data da planilha no fluxo de terminal) até a publicação.

```bash
python -m case_novo_ambiente metricas --base precos.db
```

Exemplo (a tabela de exemplo, com as decisões do fluxo web):

```
Tabelas publicadas: 1
Linhas de preço: 105 (91% automáticas, sem conferência)
Exceções: 9 (9.0 por tabela)
Preços publicados: 101 | rejeitados na revisão: 4
Tempo médio do recebimento à publicação: 0.2 min
```

A seção "Métricas" também aparece na aba "Histórico" da interface web.
É o que o item "Mês 3 · Escala" do roadmap pede: medir para decidir onde
investir — se o gargalo é a extração, a conferência ou a publicação.

O **painel de monitoramento** agrega as mesmas métricas por fornecedor e
por período, com um alerta simples: quando a % de linhas automáticas de
um fornecedor cai abaixo do limiar (padrão: 80%) ou o tempo médio por
tabela sobe acima do limiar (padrão: 30 min), o painel sinaliza
"investigar" — é o sintoma típico de um formato de fornecedor que mudou.

```bash
python -m case_novo_ambiente monitoramento --base precos.db
python -m case_novo_ambiente monitoramento --base precos.db \
    --limiar-automaticas 90 --limiar-tempo 20
```

O painel também está na aba "Monitoramento" da interface web.

## Validação de preço contra o histórico

A correção pós-OCR não toca em preços: se o OCR trocar um dígito de
preço, só a conferência humana pegava. Agora há uma regra a mais. Quando
a tabela é processada **com a base SQLite** (a interface web sempre
usa, o terminal usa com `--base`), cada preço extraído é comparado com
o último preço publicado do mesmo produto (mesmo código + variação):

- diverge além do limiar (**padrão ±30%**) → a linha vai para a fila de
  conferência como exceção **"Preço fora do padrão (histórico)"**, com o
  preço anterior e a variação percentual mostrados (ex.: R$ 13.890,00
  lido como R$ 1.389,00 é uma queda de −90% — sinalizado);
- dentro do limiar → a linha segue normal (um reajuste legítimo de +10%
  não é sinalizado);
- **sem histórico** para o produto → não há o que comparar, a linha
  segue normal;
- uma linha já sinalizada por outra regra (ex.: "Preço suspeito") não é
  sinalizada de novo.

O limiar é configurável:

```bash
python -m case_novo_ambiente processar tabela.xlsx --saida saida.xlsx \
    --base precos.db --limiar-historico 0.2
```

A comparação é pelo prefixo da variação ("Grade 2" casa com
"Grade 2 — Bouclé e chenille"), e a busca é feita na base por código +
variação, com fallback pelo código.

## Autenticação e expiração de sessão

A interface web pede login. As credenciais podem vir de (nesta ordem de
precedência): argumentos `--usuario`/`--senha` do `servir`, variáveis de
ambiente `CASE_WEB_USUARIO` / `CASE_WEB_SENHA`, ou arquivo JSON
`--credenciais` (`{"usuario": "...", "senha": "..."}`). Sem nenhuma
delas, vale o padrão de demonstração **usuário `demo`, senha `demo`** —
e o servidor imprime um aviso de que o padrão não é para produção.

```bash
# produção local: credenciais próprias
CASE_WEB_USUARIO=eric CASE_WEB_SENHA='senha-forte' \
    python -m case_novo_ambiente servir --porta 8000 --base precos.db

# ou por arquivo JSON
python -m case_novo_ambiente servir --credenciais credenciais.json

# sem autenticação (só para demonstração rápida em rede local fechada)
python -m case_novo_ambiente servir --sem-autenticacao
```

- **Sessão de navegador:** ao logar, o servidor emite um token
  aleatório (cookie `sessao_web`, `HttpOnly`, válido por **8 horas**).
  Sem cookie válido, qualquer página redireciona para `/login`; o botão
  "Sair" invalida o token. A senha é guardada como hash PBKDF2
  (SHA-256, 100 mil iterações, salt aleatório) — nunca em texto claro.
- **Sessão de tabela:** cada upload abre uma sessão em
  `/tabela/<id>`, com estado em disco. Sessões sem atividade por
  **7 dias** são removidas ao iniciar o servidor
  (`--expiracao-sessoes-dias` muda o prazo). As decisões e publicações
  registram quem as fez (o usuário logado, ou `web` sem autenticação).

## Docker

O `Dockerfile` e o `docker-compose.yml` sobem a interface web e o ERP
de demonstração com um único comando. A base SQLite, as sessões e os
perfis vivem no volume `dados` — parar e subir de novo não apaga nada.

```bash
docker compose up --build
```

- Interface web: http://localhost:8000/ (login `demo` / `demo` — troque
  `CASE_WEB_USUARIO` e `CASE_WEB_SENHA` no `docker-compose.yml` antes de
  expor a porta);
- ERP: http://localhost:9000/.

Sem Docker, o fluxo é o da seção "Demonstração" acima (dois processos
`python -m case_novo_ambiente ...` com o venv ativo). O build do Docker
**não foi testado** nesta máquina (o Docker não está instalado aqui);
o `Dockerfile` e o `docker-compose.yml` foram validados por sintaxe e
caminhos, mas rode `docker compose up --build` numa máquina com Docker
antes de confiar nele.

## Backup e restauração

Cópia consistente da base SQLite (usa o `backup` online do sqlite3 —
funciona mesmo com a base em uso) e restauração com a base atual
preservada como `.bak` antes de substituir:

```bash
# backup
python -m case_novo_ambiente backup --base precos.db --saida backup.db

# restaurar (pede confirmação; use --sim para pular o prompt)
python -m case_novo_ambiente restaurar --backup backup.db --base precos.db
python -m case_novo_ambiente restaurar --backup backup.db \
    --base precos.db --sim
```

A restauração valida o arquivo antes de tocar na base: um backup
corrompido ou que não seja SQLite é rejeitado e a base atual não muda.
Depois de restaurar um backup antigo, a reversão por versão continua
funcionando — a trilha de versões vem junto com o arquivo.

## Testes

```bash
.venv/bin/python -m unittest discover -s tests
```

154 testes, incluindo: pipeline do PDF (105/24/9), ingestão de XLSX/CSV/
DOCX, correspondência ("Sofá 3 lugares" ~= "Sofa 3 lug." ~= "Sofá de 3
lugares"), regras (outlier JAT-02, correção CAM-01, sem preço em branco),
publicação/reversão/auditoria, parser de OCR genérico (p. 5 → 7 linhas;
p. 4 renderizada como imagem → 23 linhas), métricas (registro por
publicação e agregados), ERP de demonstração (POST da publicação e
consulta de preço vigente por data, com servidor HTTP de verdade),
interface web (upload multipart, decisões, publicar, histórico — também
com servidor HTTP de verdade) e, da Fase 3: correção pós-OCR ("Freij6" →
"Freijó", sem corrigir palavras certas), ERP com vigência (ALE-65 duas
vezes, preço por data, migração de base antiga), perfis de fornecedor
(ciclo processar duas vezes, correspondência pelo perfil), sessões web
(2 uploads simultâneos, decisões sem vazar, persistência em disco) e
painel de monitoramento (por fornecedor, por período, alertas). Da
Fase 4: validação de preço contra o histórico (dígito trocado
sinalizado, reajuste legítimo não), autenticação (login certo/errado,
expiração do token, acesso negado sem login, expiração das sessões de
tabela), payload completo da API (versão, fornecedor, tabela, quem
publicou — guardado e exibido pelo ERP) e backup/restauração (ida e
volta com 2 versões, `.bak` preservado, reversão funcionando depois da
restauração, arquivo inválido rejeitado).

## Protótipo original vs. software completo

| | Protótipo (`prototipo.py`) | Este pacote |
|---|---|---|
| Entrada | só o PDF de exemplo | PDF, XLSX, CSV, DOCX, imagem |
| Extração | grade, lista livre, OCR p. 5 | igual + classificação por página/layout |
| Validação | correções, monotonicidade, sem preço | igual + correspondência de produtos |
| Saída | planilha XLSX (4 abas) | igual, e a planilha é lida de volta |
| Revisão | — (a planilha é o fim) | fila de conferência, decisões em JSON, interface web |
| Publicação | — | SQLite versionado + JSON/CSV + cliente API + ERP de demonstração |
| Auditoria/reversão | — | trilha completa, reversão por versão |
| Métricas | — | tempo, % automática, exceções, publicados (CLI + web) |
| Monitoramento | — | painel por fornecedor e por período, com alertas "investigar" |
| Sessões web | — | um upload por sessão (`/tabela/<id>`), estado em disco |
| Vigência no ERP | — | preço vigente por data; ALE-65 duas vezes (promo + cheio) |
| Correção pós-OCR | — | "Freij6" → "Freijó" contra o catálogo; ambíguo vai para a conferência |
| Perfis de fornecedor | — | formato lembrado em JSON; correspondências reaproveitadas |
| Validação contra o histórico | — | preço fora do padrão (±30% do último publicado) vira exceção |
| Autenticação na web | — | login (env/arquivo/args), token de 8h, sessões de tabela expiram em 7 dias |
| Payload da API | — | versão, fornecedor, tabela, data/hora, quem publicou; ERP guarda e exibe |
| Backup/restauração | — | cópia consistente, restauração com `.bak`, reversão continua valendo |
| Docker | — | `docker compose up` sobe web + ERP com volume para a base e as sessões |

A lógica de extração do protótipo foi reaproveitada (não reescrita): o
parser de grade por posição das colunas, o mecanismo de "variação
pendente" da lista livre, as "Correções desta edição", o preço sem
centavos e o OCR com coordenadas. Duas melhorias em relação a ele:

- o nome do produto atravessa páginas (no protótipo, IPE-03/IPE-04
  ficavam sem nome porque o grupo começa na p. 2 e continua na p. 3);
- `parse_brl` aceita valores sem separador de milhar ("2350,00"), comuns
  em CSVs de fornecedores.

## Limitações honestas

- **A mesma tabela em XLSX/CSV tem 5 exceções, não 9.** As "Correções
  desta edição", a confirmação do preço pós-promoção e o aviso de OCR são
  informações do PDF; numa planilha de fornecedor elas não existem — e o
  preço CAM-01 Couro vem como o impresso (R$ 7.490,00), sem a correção.
  As regras que dependem do conteúdo (monotonicidade, sem preço) funcionam
  em qualquer formato.
- **O parser de OCR é genérico, mas tem limites.** Ele agrupa os tokens
  por linha (Y) e coluna (X), detecta o cabeçalho de grades e lê as
  linhas sem conhecer os códigos de antemão — validado na p. 5 (7 linhas
  corretas) e na p. 4 renderizada como imagem (23 linhas, as mesmas da
  lista livre em texto). A correção pós-OCR resolve o erro de leitura
  conhecido ("Freij6" → "Freijó"), mas o OCR pode trocar um dígito de
  preço — e preço errado a conferência humana pega, não a correção (ela
  não toca em preços). Limites: (a) a detecção de colunas depende de
  haver um vão entre elas e de os códigos se agruparem por X — numa
  página com colunas muito juntas, ou com uma única coluna de códigos,
  ele lê tudo como uma coluna só; (b) o rodapé e a seção "Correções
  desta edição" são filtrados por conteúdo ("Página", "Documento",
  "correç") e por posição — num layout muito diferente, a filtragem pode
  não se aplicar e as correções virarem linhas.
- **O ERP de demonstração não entende promoção sem vigência na origem.**
  Ele guarda cada preço com a sua vigência e responde o preço de uma
  data, mas só sabe a vigência quando a linha publicada a traz — nas
  linhas de grade (p. 2–3) a vigência é a da tabela inteira.
- **A correção pós-OCR não toca em preços, mas a validação contra o
  histórico agora pega o dígito trocado.** Se o OCR ler R$ 13.890,00
  como R$ 1.389,00 e já houver um preço publicado para o mesmo produto,
  a linha vai para a conferência como "Preço fora do padrão
  (histórico)". Sem histórico (primeira tabela de um produto), não há o
  que comparar — e um reajuste real maior que ±30% também cai na
  conferência, por desenho (é só aprovar).
- **A interface web pede login, mas o padrão é `demo`/`demo`.** Troque
  as credenciais antes de expor a porta (`CASE_WEB_USUARIO` /
  `CASE_WEB_SENHA`, arquivo `--credenciais` ou `--usuario`/`--senha`).
  Não há papéis/permissões (todo usuário logado vê todas as sessões) e
  os tokens vivem só na memória do processo — reiniciar o servidor
  desloga todo mundo. É endurecimento para demonstração, não um sistema
  de contas multiusuário.
- **O build do Docker não foi testado** nesta máquina (o Docker não
  está instalado aqui). O `Dockerfile` e o `docker-compose.yml` foram
  validados por sintaxe e caminhos, mas precisam de um `docker compose
  up --build` de verdade antes de confiar neles.
- **A interface web atende uma tabela por sessão, e as sessões vivem no
  disco do servidor.** Sessões sem atividade por 7 dias são removidas ao
  iniciar o servidor.
- **O catálogo de exemplo tem 24 produtos** (os do PDF). Em produção, o
  catálogo vem do cadastro real da empresa (o formato JSON é o mesmo).
