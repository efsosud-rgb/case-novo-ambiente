"""Correção pós-OCR: palavras lidas com erro de um caractere são corrigidas
contra o vocabulário do catálogo + termos do domínio.

O OCR troca letras com frequência ("Freijó" sai "Freij6", "Móveis" sai
"M6veis", "Juçara" sai "Jucara"): o preço vem certo, mas a variação ou o
produto ficam com erro de leitura. A correção compara cada palavra lida
com o vocabulário e corrige quando há UM único candidato claro, a uma
distância de edição pequena:

  - palavra já no vocabulário (ignorando acento/maiúscula) -> fica como
    está, ou volta à grafia canônica (ex.: "Jucara" -> "Juçara");
  - distância de edição 1 (palavras curtas) ou 2 (palavras com 8+ letras)
    para um único candidato -> corrige;
  - dois ou mais candidatos empatados, ou distância maior -> NÃO corrige:
    a palavra vai para a conferência humana como antes.

Nunca mexe em códigos (ALE-65), preços (R$ 1.650,00) nem medidas
(180 x 90 cm): esses padrões são ignorados antes de qualquer comparação.
Só stdlib.
"""
import re
import unicodedata
from pathlib import Path

from .util import normaliza_texto

# Termos do domínio que podem aparecer nas tabelas e não estão no catálogo
# (nomes de seção, materiais, acabamentos, partes do móvel).
TERMOS_DOMINIO = [
    'Móveis', 'Oficina', 'Modelo', 'Tabela', 'Preços', 'vigência',
    'Correções', 'edição', 'Promoção', 'válida', 'pedidos', 'depois',
    'volta', 'valer', 'Lançamentos', 'Assento', 'apoio', 'pés', 'aço',
    'madeira', 'maciça', 'Tampo', 'pedra', 'natural', 'portas', 'correr',
    'puxador', 'cavado', 'estrutura', 'estofado', 'braços', 'chaise',
    'cantos', 'central', 'módulo', 'pufe', 'redondo', 'cliente',
    'condições', 'jantar', 'lateral', 'centro', 'algodão', 'puro',
    'misto', 'semianilina', 'epóxi', 'preta', 'fosco', 'colorida',
    'branco', 'Laca', 'Grade', 'Sofá', 'Poltrona', 'Mesa', 'Cadeira',
    'Banqueta', 'Aparador', 'Chaise', 'Freijó', 'Travertino', 'Bouclé',
    'Chenille', 'Veludo', 'Linho', 'Couro', 'Nogueira', 'Mármore',
    'Calcário', 'Marquina', 'Jatobá', 'Cambará', 'Ingá', 'Aroeira',
    'Ipê', 'Peroba', 'Seixo', 'Basalto', 'Sálvia', 'Quartzo', 'Alecrim',
    'Ardósia', 'Juçara', 'Documento', 'Página',
]

# Palavras que são ignoradas (código, preço, medida, número).
_CODIGO_RE = re.compile(r'^[A-Z]{3}-\d{2,3}$')
_PRECO_RE = re.compile(r'^\d{1,3}(?:\.\d{3})*(?:,\d{2})?$')
_MEDIDA_RE = re.compile(r'^\d+\s*[×x]\s*\d+')
_PALAVRA_RE = re.compile(r"[A-Za-zÀ-ú][A-Za-zÀ-ú0-9]*")

_VOCABULARIO_PADRAO = None


def _palavras_de_texto(texto):
    """Extrai as palavras de um texto (nome, variação, descrição)."""
    palavras = []
    for parte in re.split(r'[^A-Za-zÀ-ú0-9]+', texto or ''):
        if len(parte) >= 3 and any(c.isalpha() for c in parte):
            palavras.append(parte)
    return palavras


def vocabulario_de_catalogo(catalogo):
    """Monta o vocabulário a partir de um Catalogo (nomes, variações,
    configurações e descrições conhecidas) + termos do domínio.

    Devolve um dict {normalizado: grafia canônica} e a lista de termos.
    """
    palavras = list(TERMOS_DOMINIO)
    if catalogo is not None:
        for p in catalogo.produtos:
            for campo in ('nome', 'variacoes', 'configuracoes',
                          'descricoes_conhecidas'):
                valor = p.get(campo)
                if isinstance(valor, str):
                    palavras += _palavras_de_texto(valor)
                elif isinstance(valor, list):
                    for item in valor:
                        palavras += _palavras_de_texto(str(item))
    vocab = {}
    for palavra in palavras:
        norm = normaliza_texto(palavra)
        if norm and norm not in vocab:
            vocab[norm] = palavra
    return vocab


def vocabulario_padrao():
    """Vocabulário do catálogo de exemplo + termos do domínio (com cache)."""
    global _VOCABULARIO_PADRAO
    if _VOCABULARIO_PADRAO is None:
        catalogo = None
        caminho = (Path(__file__).resolve().parent.parent.parent
                   / 'exemplos' / 'catalogo_exemplo.json')
        if caminho.exists():
            from .catalogo import Catalogo
            catalogo = Catalogo.de_json(caminho)
        _VOCABULARIO_PADRAO = vocabulario_de_catalogo(catalogo)
    return _VOCABULARIO_PADRAO


def _levenshtein(a, b, limite):
    """Distância de edição, com corte: devolve > limite quando passa dele."""
    if abs(len(a) - len(b)) > limite:
        return limite + 1
    anterior = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        atual = [i]
        menor = i
        for j, cb in enumerate(b, 1):
            custo = 0 if ca == cb else 1
            v = min(anterior[j] + 1, atual[j - 1] + 1,
                    anterior[j - 1] + custo)
            atual.append(v)
            menor = min(menor, v)
        if menor > limite:
            return limite + 1
        anterior = atual
    return anterior[-1]


def corrigir_palavra(palavra, vocab):
    """Corrige uma palavra contra o vocabulário.

    Devolve (palavra_corrigida, corrigiu?). A grafia canônica do
    vocabulário é usada (com acento); a capitalização da palavra lida é
    preservada.
    """
    norm = normaliza_texto(palavra)
    if len(norm) < 4:
        return palavra, False
    if _CODIGO_RE.match(palavra) or _PRECO_RE.match(palavra):
        return palavra, False
    if _MEDIDA_RE.match(palavra):
        return palavra, False
    if norm in vocab:
        canonica = vocab[norm]
        if canonica == palavra:
            return palavra, False
        if palavra[:1].isupper():
            canonica = canonica[:1].upper() + canonica[1:]
        return canonica, canonica != palavra
    # Dígito final significativo: 'Grade1' não é erro de leitura — 'Grade'
    # está no vocabulário e o dígito é o número da grade. Já 'Freij6' tem
    # a base 'Freij' fora do vocabulário: o dígito é o erro (6 por ó).
    if re.search(r'\d$', palavra):
        base = re.sub(r'\d+$', '', norm)
        if base in vocab:
            return palavra, False
    # Correção por distância de edição só vale para palavra com dígito
    # (o erro típico de OCR: 'Freij6' por 'Freijó', 'M6veis' por 'Móveis').
    # Sem dígito, qualquer palavra a 1 edição de outra seria "corrigida":
    # 'valor' viraria 'valer', 'linha' viraria 'Linho', 'pregos' viraria
    # 'Preços' — palavras certas, que o humano nem veria depois. Sem
    # dígito, só vale a volta à grafia canônica (o ramo acima).
    if not re.search(r'\d', palavra):
        return palavra, False
    limite = 2 if len(norm) >= 8 else 1
    d_min, candidatos = limite + 1, []
    for cand in vocab:
        d = _levenshtein(norm, cand, limite)
        if d < d_min:
            d_min, candidatos = d, [cand]
        elif d == d_min:
            candidatos.append(cand)
    if d_min <= limite and len(candidatos) == 1:
        canonica = vocab[candidatos[0]]
        if palavra[:1].isupper():
            canonica = canonica[:1].upper() + canonica[1:]
        return canonica, True
    return palavra, False


def _corrigir_texto(texto, vocab):
    """Corrige as palavras de um texto. Devolve (texto, [(orig, novo)])."""
    correcoes = []

    def _trocar(m):
        palavra = m.group(0)
        nova, corrigiu = corrigir_palavra(palavra, vocab)
        if corrigiu:
            correcoes.append((palavra, nova))
        return nova

    return _PALAVRA_RE.sub(_trocar, texto), correcoes


def corrigir_tokens(tokens, vocab=None):
    """Corrige as palavras dos tokens do OCR.

    ``vocab`` é o dict de ``vocabulario_de_catalogo`` (None usa o padrão).
    Devolve (tokens_corrigidos, correcoes), onde correcoes é a lista de
    (palavra lida, palavra corrigida). Os tokens originais não são
    alterados.
    """
    if vocab is None:
        vocab = vocabulario_padrao()
    novos, todas = [], []
    for tok in tokens:
        texto, correcoes = _corrigir_texto(tok.get('text', ''), vocab)
        if correcoes:
            todas += correcoes
            novo = dict(tok)
            novo['text'] = texto
            novos.append(novo)
        else:
            novos.append(tok)
    return novos, todas
