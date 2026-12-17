# Case Novo Ambiente — Protótipo

Protótipo do case prático para a vaga de **Analista de IA e Automação de
Processos** da Novo Ambiente. O problema: todo mês chegam tabelas de preço de
fornecedores em PDF, cada uma num formato, e hoje alguém confere e digita os
preços. O protótipo lê o PDF de exemplo e gera uma planilha com produto,
variação e preço — com trilha de auditoria e uma fila de conferência humana.

## O que ele faz

O PDF de exemplo ("Oficina Modelo Móveis", tabela nº 27, 5 páginas) mistura
três formatos, de propósito:

| Páginas | Formato | Como lê |
|---|---|---|
| 2–3 | Tabelas em grade (estofados) | Extração por posição das colunas; o nome do produto é carregado para as linhas seguintes do grupo |
| 4 | Listas livres com líderes pontilhados (mesas, cadeiras, aparadores) | Leitura por padrão (código, variação, preço), inclusive quando o preço "cai" para a linha seguinte |
| 5 | Página em imagem, sem camada de texto (Lançamentos 2027) | OCR com coordenadas, para atribuir cada preço à coluna certa |

A página 4 ainda traz **"Correções desta edição"**, que sobrescrevem valores
impressos nas páginas anteriores — o protótipo aplica a correção e registra.

## Resultado no PDF de exemplo

- **105 linhas de preço, 24 produtos.**
- **96 sem ressalva (91%)** e **9 para conferência humana** (aba `Conferência`).
- Exceções encontradas:
  - `JAT-02`, Grade 2: **R$ 1.389,00** — quebra a ordem crescente das grades
    (Grade 1: R$ 12.950,00). Sinalizado como suspeito, com palpite de
    R$ 13.890,00. **Não é corrigido automaticamente** — a decisão é humana,
    confirmada com o fornecedor.
  - `CAM-01`, couro: impresso R$ 7.490,00, corrigido para **R$ 7.940,00**
    ("Correções desta edição"). Vale a correção.
  - `QUA-45`, Travertino: sai de linha em **31/03/2027**; preço veio sem
    centavos ("R$ 2.350") e foi normalizado para R$ 2.350,00.
  - `ALE-65`, Freijó: promoção **R$ 1.390,00 até 31/01/2027**, depois volta
    R$ 1.650,00 — duas linhas na planilha, com as duas vigências.
  - 4 linhas sem preço ("sob consulta" / "—"): `CAM-01` Grade 4, `IPE-01`
    couro, `ARD-160` laca colorida, `JUC-01` Grade 4. Preço em branco,
    nunca zero.

## A planilha gerada

`Tabela_Precos_Oficina_Modelo_n27.xlsx`, com 4 abas:

- **Preços** — código, produto, configuração, medidas, variação, preço (R$),
  preço no original, vigência de/até, status, observações e fonte (página e
  método de extração).
- **Conferência** — as 9 exceções, com tipo, onde, detalhe e ação necessária.
- **Resumo** — contagens e cobertura por fonte.
- **Regras aplicadas** — as regras de negócio usadas (IPI, frete, COM +8%,
  desconto à vista, correções, normalizações).

## O desenho (onde entra a IA, onde entra o humano)

```
PDF → classificar o formato → extrair (IA / OCR) → validar (regras)
→ conferir (humano, só as exceções) → base de preços aprovada
→ publicar no sistema (ERP) — sem redigitar
```

- **IA:** classificação do layout, extração (texto e OCR), normalização e
  detecção de anomalias.
- **Humano:** decide as exceções, valida correções e descontinuações, e o
  feedback treina o sistema para a próxima tabela.
- **Publicação:** depois de aprovada, a base entra no sistema sozinha — API /
  integração direta (preferência), importação de arquivo, RPA como último
  recurso. Só entra o que foi aprovado, com trilha de auditoria (quem,
  quando, qual versão da tabela) e reversão por versão. O protótipo cobre até
  a base aprovada (planilha); a publicação no ERP é o passo seguinte da
  integração, usando a mesma base, sem redigitação.
- **Regra de ouro:** nenhum preço entra na base sem saber de onde veio — cada
  linha guarda a página e a fonte.

## Para além do PDF de exemplo

O protótipo acima resolve o PDF de exemplo. O desenho prevê dois pontos a
mais, que valem para qualquer fornecedor:

- **Lê qualquer arquivo.** PDF, planilha, CSV, imagem ou Word: a IA
  identifica o tipo e o formato, e extrai do mesmo jeito. Não precisa pedir
  ao fornecedor para mandar num formato específico.
- **Correspondência de produtos.** O mesmo produto vem descrito de jeitos
  diferentes em cada fornecedor ("Sofá 3 lugares", "Sofa 3 lug.", "Sofá de 3
  lugares"). A IA reconhece a similaridade e aponta para o mesmo produto do
  cadastro — sem duplicar e sem publicar o preço no produto errado. Descrições
  com similaridade baixa vão para a conferência humana, como as outras
  exceções.

## Como rodar

```bash
pip install pymupdf openpyxl
python3 prototipo.py [caminho-do-pdf] [caminho-da-planilha.xlsx]
```

Sem argumentos, usa o PDF de exemplo (`Case_IA_Tabela_de_Precos_Exemplo.pdf`)
e gera `Tabela_Precos_Oficina_Modelo_n27.xlsx` no diretório atual.

**OCR da página 5:** o protótipo tenta, nesta ordem, o RapidOCR (PaddleOCR)
e o tesseract. Para o RapidOCR:

```bash
python3 -m venv .venv-ocr
.venv-ocr/bin/pip install rapidocr-onnxruntime
```

Sem nenhum mecanismo de OCR, a página 5 é sinalizada como "OCR necessário" e
não some da lista — as linhas dela ficam fora da planilha e a exceção é
registrada na aba `Conferência`.

## Ferramentas

Python 3 · PyMuPDF (leitura do PDF e extração por posição) · RapidOCR /
PaddleOCR (OCR com coordenadas) · tesseract (alternativa de OCR) · openpyxl
(geração da planilha) · expressões regulares (normalização de moeda, medidas e
códigos). Tudo gratuito e open-source.
