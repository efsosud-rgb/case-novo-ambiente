"""Modelos de dados do case: linhas de preço, exceções, tabela e publicação.

Uma LinhaPreco é uma linha da planilha final (produto + variação + preço).
Uma Excecao é um item da fila de conferência humana. Uma Tabela é o
resultado de processar um arquivo. Uma Publicacao é uma versão gravada na
base de preços.
"""
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class LinhaPreco:
    codigo: str
    produto: str
    config: str = ''
    medidas: str = ''
    variacao: str = ''
    preco: Optional[float] = None
    preco_original: str = ''
    vigencia_de: str = ''
    vigencia_ate: str = ''
    pagina: int = 0
    fonte: str = ''
    flags: list = field(default_factory=list)

    @property
    def chave(self):
        """Identificador estável da linha (código + variação + vigência).

        Precisa da vigência porque ALE-65 Freijó aparece duas vezes: a linha
        promocional (vigência até 31/01/2027) e a linha do preço cheio
        (vigência a partir de 01/02/2027).
        """
        return f'{self.codigo}|{self.variacao}|{self.vigencia_de}'

    @property
    def status(self):
        if not self.flags:
            return 'OK'
        if any('SUSPEITO' in f or 'SEM PREÇO' in f or 'FORA DO PADRÃO' in f
               for f in self.flags):
            return 'ATENÇÃO'
        return 'OK (com nota)'

    @property
    def observacoes(self):
        return '; '.join(self.flags)

    def para_dict(self):
        return {
            'codigo': self.codigo, 'produto': self.produto, 'config': self.config,
            'medidas': self.medidas, 'variacao': self.variacao, 'preco': self.preco,
            'preco_original': self.preco_original, 'vigencia_de': self.vigencia_de,
            'vigencia_ate': self.vigencia_ate, 'pagina': self.pagina,
            'fonte': self.fonte, 'flags': list(self.flags),
        }

    @classmethod
    def de_dict(cls, d):
        return cls(
            codigo=d.get('codigo', ''), produto=d.get('produto', ''),
            config=d.get('config', ''), medidas=d.get('medidas', ''),
            variacao=d.get('variacao', ''), preco=d.get('preco'),
            preco_original=d.get('preco_original', ''),
            vigencia_de=d.get('vigencia_de', ''), vigencia_ate=d.get('vigencia_ate', ''),
            pagina=d.get('pagina', 0), fonte=d.get('fonte', ''),
            flags=list(d.get('flags', [])),
        )


@dataclass
class Excecao:
    tipo: str
    onde: str
    detalhe: str
    acao: str

    def para_dict(self):
        return {'tipo': self.tipo, 'onde': self.onde, 'detalhe': self.detalhe,
                'acao': self.acao}

    @classmethod
    def de_dict(cls, d):
        return cls(tipo=d.get('tipo', ''), onde=d.get('onde', ''),
                   detalhe=d.get('detalhe', ''), acao=d.get('acao', ''))


@dataclass
class Tabela:
    fornecedor: str = ''
    numero: str = ''
    vigencia: str = ''
    arquivo_origem: str = ''
    tipo_arquivo: str = ''
    linhas: list = field(default_factory=list)
    excecoes: list = field(default_factory=list)
    resumo: dict = field(default_factory=dict)
    perfil_usado: bool = False
    perfil_mudou: bool = False

    @property
    def n_linhas(self):
        return len(self.linhas)

    @property
    def n_produtos(self):
        return len({ln.codigo for ln in self.linhas if ln.codigo})

    @property
    def n_sem_ressalva(self):
        return sum(1 for ln in self.linhas if not ln.flags)

    @property
    def n_sem_preco(self):
        return sum(1 for ln in self.linhas if ln.preco is None)

    def montar_resumo(self):
        self.resumo = {
            'Fornecedor': self.fornecedor,
            'Tabela': f'nº {self.numero} · vigência a partir de {self.vigencia}'
                      if self.numero else self.fornecedor,
            'Linhas de preço geradas': len(self.linhas),
            'Linhas sem ressalva': self.n_sem_ressalva,
            'Linhas com ressalva (para conferência)': len(self.linhas) - self.n_sem_ressalva,
            'Linhas sem preço (sob consulta / —)': self.n_sem_preco,
            'Produtos distintos (códigos)': self.n_produtos,
            'Exceções na aba Conferência': len(self.excecoes),
        }
        return self.resumo


@dataclass
class Decisao:
    """Decisão humana sobre uma exceção (ou sobre uma linha)."""
    chave: str                      # chave da linha, ou índice da exceção ("exc:3")
    decisao: str                    # aprovar | corrigir | rejeitar
    preco_corrigido: Optional[float] = None
    observacao: str = ''
    por: str = ''
    quando: str = ''


@dataclass
class Publicacao:
    versao: int
    criado_em: str
    arquivo_origem: str
    tabela_n: str
    fornecedor: str
    criado_por: str = ''
    n_linhas: int = 0
    reversao_de: Optional[int] = None
    exportacoes: list = field(default_factory=list)
