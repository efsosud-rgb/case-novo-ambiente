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
  Só entram na publicação as linhas aprovadas.
- **Publicação sem redigitar.** Depois de aprovada, a tabela atualiza o
  sistema: base local SQLite (o "ERP" de demonstração, versionado),
  exportação JSON/CSV e cliente HTTP para a API do ERP real.
- **Auditoria e reversão.** Cada publicação é uma versão e registra quem
  aprovou, quando e qual versão da tabela. Reverter cria uma nova versão
  com o conteúdo da anterior — o histórico nunca é apagado.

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
    parser_ocr.py      # tokens OCR com coordenadas
    parser_planilha.py # XLSX/CSV/DOCX -> linhas
  regras.py            # correções, monotonicidade, sem preço, normalização
  correspondencia.py   # similaridade de descrições (difflib + tokens)
  catalogo.py          # catálogo interno (JSON)
  planilha.py          # gera/lê o XLSX (Preços, Conferência, Resumo, Regras)
  revisao.py           # fila de conferência humana (decisões em JSON)
  publicacao.py        # publica: SQLite + JSON/CSV + cliente HTTP da API
  base_precos.py       # base SQLite versionada, reversão, preço vigente
  auditoria.py         # trilha de auditoria (quem, quando, qual versão)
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

## Demonstração (fluxo completo)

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

# Publicar também na API do ERP (POST JSON; sem servidor real aqui, só o cliente)
python -m case_novo_ambiente publicar tabela.xlsx --revisao revisao.json --base precos.db \
    --api https://erp.exemplo.com.br/api/precos --api-token $ERP_TOKEN
```

## Testes

```bash
.venv/bin/python -m unittest discover -s tests
```

44 testes, incluindo: pipeline do PDF (105/24/9), ingestão de XLSX/CSV/
DOCX, correspondência ("Sofá 3 lugares" ~= "Sofa 3 lug." ~= "Sofá de 3
lugares"), regras (outlier JAT-02, correção CAM-01, sem preço em branco)
e publicação/reversão/auditoria.

## Protótipo original vs. software completo

| | Protótipo (`prototipo.py`) | Este pacote |
|---|---|---|
| Entrada | só o PDF de exemplo | PDF, XLSX, CSV, DOCX, imagem |
| Extração | grade, lista livre, OCR p. 5 | igual + classificação por página/layout |
| Validação | correções, monotonicidade, sem preço | igual + correspondência de produtos |
| Saída | planilha XLSX (4 abas) | igual, e a planilha é lida de volta |
| Revisão | — (a planilha é o fim) | fila de conferência, decisões em JSON |
| Publicação | — | SQLite versionado + JSON/CSV + cliente API |
| Auditoria/reversão | — | trilha completa, reversão por versão |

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
- **O parser de OCR é específico para o layout da p. 5** (duas tabelas
  conhecidas, JUC-01 e CAL-01). Uma imagem com outro layout precisa de um
  parser genérico — a ingestão de OCR e os tokens com coordenadas já estão
  prontos; falta o parser.
- **A API do ERP é só o cliente.** Não há servidor real aqui: o
  `publicar --api` faz o POST e registra o resultado na auditoria; se a
  API falhar, a base local continua valendo e o erro fica registrado.
- **O catálogo de exemplo tem 24 produtos** (os do PDF). Em produção, o
  catálogo vem do cadastro real da empresa (o formato JSON é o mesmo).
