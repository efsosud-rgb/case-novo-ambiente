"""Correspondência de produtos: descrições parecidas = mesmo produto.

O mesmo produto vem descrito de jeitos diferentes em cada fornecedor
("Sofá 3 lugares", "Sofa 3 lug.", "Sofá de 3 lugares"). A correspondência
usa similaridade de texto (stdlib ``difflib``) sobre descrições
normalizadas (minúsculas, sem acento, sem pontuação) e aponta para o
mesmo item do cadastro interno — sem duplicar e sem publicar o preço no
produto errado.

Limiares:
  score >= 0.80  -> correspondência automática (com o score registrado);
  0.60 <= score < 0.80 -> sugestão para a conferência humana;
  score < 0.60   -> sem correspondência (vai para a conferência).
"""
import difflib

from .util import normaliza_texto

LIMIAR_AUTO = 0.80
LIMIAR_SUGESTAO = 0.60


def similaridade(a, b):
    """Score 0..1 entre duas descrições (normalizadas, difflib + tokens)."""
    na, nb = normaliza_texto(a), normaliza_texto(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    razao = difflib.SequenceMatcher(None, na, nb).ratio()
    # reforço por tokens em comum (abreviações: "lug." vs "lugares" não
    # casam por texto, mas "sofa" e "3" casam por token)
    ta, tb = set(na.split()), set(nb.split())
    jaccard = len(ta & tb) / len(ta | tb) if ta | tb else 0.0
    return max(razao, 0.6 * razao + 0.4 * jaccard)


def corresponder(descricao, catalogo, limiar_auto=LIMIAR_AUTO,
                 limiar_sugestao=LIMIAR_SUGESTAO):
    """Busca a melhor correspondência no catálogo.

    ``catalogo`` é um iterável de dicts com 'codigo', 'nome' e, opcional,
    'descricoes_conhecidas' (apelidos já vistos de fornecedores).
    Retorna (produto, score, decisao), onde decisao é 'automatica',
    'sugerir' ou 'sem_correspondencia'. ``produto`` é None quando não há
    correspondência.
    """
    melhor, melhor_score = None, 0.0
    for produto in catalogo:
        candidatos = [produto.get('nome', '')]
        candidatos += list(produto.get('descricoes_conhecidas', []))
        for cand in candidatos:
            s = similaridade(descricao, cand)
            if s > melhor_score:
                melhor, melhor_score = produto, s
    if melhor is not None and melhor_score >= limiar_auto:
        return melhor, melhor_score, 'automatica'
    if melhor is not None and melhor_score >= limiar_sugestao:
        return melhor, melhor_score, 'sugerir'
    return None, melhor_score, 'sem_correspondencia'
