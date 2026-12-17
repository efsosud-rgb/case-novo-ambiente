"""Catálogo interno de produtos: o cadastro contra o qual se compara.

Carrega de JSON (``exemplos/catalogo_exemplo.json`` por padrão). Cada
produto tem código, nome, variações conhecidas e, opcionalmente,
``descricoes_conhecidas`` — os jeitos que os fornecedores já usaram para
descrever o mesmo produto (é isso que alimenta a correspondência).
"""
import json
from pathlib import Path

from .correspondencia import corresponder


class Catalogo:
    def __init__(self, produtos):
        self.produtos = list(produtos)

    @classmethod
    def de_json(cls, caminho):
        dados = json.loads(Path(caminho).read_text(encoding='utf-8'))
        if isinstance(dados, dict):
            produtos = []
            for codigo, info in dados.items():
                p = dict(info)
                p['codigo'] = codigo
                produtos.append(p)
            return cls(produtos)
        return cls(dados)

    def __len__(self):
        return len(self.produtos)

    def buscar_por_codigo(self, codigo):
        for p in self.produtos:
            if p.get('codigo') == codigo:
                return p
        return None

    def buscar_por_descricao(self, descricao, **kwargs):
        """Correspondência por similaridade. Retorna (produto, score, decisao)."""
        return corresponder(descricao, self.produtos, **kwargs)

    def nomes(self):
        return [p.get('nome', '') for p in self.produtos]
