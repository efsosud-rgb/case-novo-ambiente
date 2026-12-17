"""Perfis de fornecedor: memória do formato de cada fornecedor.

Depois de processar uma tabela, o pipeline guarda o perfil
(tipo de arquivo, layouts detectados, parser usado, mapeamento de
colunas, decisões de correspondência de produtos) num JSON por
fornecedor, em ``perfis/<fornecedor>.json``. Na próxima tabela do
mesmo fornecedor, o pipeline usa o perfil guardado (e registra que
usou); se o layout mudar, o perfil é atualizado e a mudança vai para
o histórico do próprio perfil — que é a trilha de auditoria dele.
"""
from dataclasses import asdict, dataclass, field
import json
from datetime import datetime
from pathlib import Path


def _agora():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _nome_arquivo(fornecedor):
    """Nome seguro do JSON: minúsculas, sem acento, sem caracteres de caminho."""
    nome = (fornecedor or 'sem-fornecedor').strip().lower()
    troca = {'á': 'a', 'à': 'a', 'â': 'a', 'ã': 'a', 'é': 'e', 'ê': 'e',
             'í': 'i', 'ó': 'o', 'ô': 'o', 'õ': 'o', 'ú': 'u', 'ç': 'c'}
    nome = ''.join(troca.get(c, c) for c in nome)
    nome = ''.join(c if c.isalnum() or c in '-_' else '-' for c in nome)
    return nome.strip('-') or 'sem-fornecedor'


@dataclass
class PerfilFornecedor:
    """O que o sistema lembra do formato de um fornecedor."""
    fornecedor: str
    tipo_arquivo: str = ''
    layouts: list = field(default_factory=list)
    parser: str = ''
    mapeamento_colunas: dict = field(default_factory=dict)
    correspondencias: dict = field(default_factory=dict)
    n_tabelas: int = 0
    criado_em: str = ''
    atualizado_em: str = ''
    historico: list = field(default_factory=list)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        return cls(
            fornecedor=d.get('fornecedor', ''),
            tipo_arquivo=d.get('tipo_arquivo', ''),
            layouts=list(d.get('layouts', [])),
            parser=d.get('parser', ''),
            mapeamento_colunas=dict(d.get('mapeamento_colunas', {})),
            correspondencias=dict(d.get('correspondencias', {})),
            n_tabelas=d.get('n_tabelas', 0),
            criado_em=d.get('criado_em', ''),
            atualizado_em=d.get('atualizado_em', ''),
            historico=list(d.get('historico', [])))

    def registrar(self, evento):
        self.historico.append(f'{_agora()} — {evento}')


class ArmazenamentoPerfis:
    """Guarda e lê os perfis em ``<diretorio>/<fornecedor>.json``."""

    def __init__(self, diretorio='perfis'):
        self.diretorio = Path(diretorio)
        self.diretorio.mkdir(parents=True, exist_ok=True)

    def caminho(self, fornecedor):
        return self.diretorio / (_nome_arquivo(fornecedor) + '.json')

    def carregar(self, fornecedor):
        """Devolve o perfil do fornecedor, ou None se não existir."""
        caminho = self.caminho(fornecedor)
        if not caminho.exists():
            return None
        return PerfilFornecedor.from_dict(
            json.loads(caminho.read_text(encoding='utf-8')))

    def salvar(self, perfil):
        perfil.atualizado_em = _agora()
        if not perfil.criado_em:
            perfil.criado_em = perfil.atualizado_em
        caminho = self.caminho(perfil.fornecedor)
        caminho.write_text(
            json.dumps(perfil.to_dict(), ensure_ascii=False, indent=2),
            encoding='utf-8')
        return caminho

    def listar(self):
        """Todos os perfis guardados, por ordem de fornecedor."""
        perfis = []
        for caminho in sorted(self.diretorio.glob('*.json')):
            try:
                perfis.append(PerfilFornecedor.from_dict(
                    json.loads(caminho.read_text(encoding='utf-8'))))
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
        return perfis

    def atualizar(self, fornecedor, *, tipo_arquivo='', layouts=None,
                  parser='', mapeamento_colunas=None, correspondencias=None):
        """Atualiza o perfil com o que a tabela processada ensinou.

        Devolve (perfil, mudou): ``mudou`` é True quando o formato
        detectado é diferente do que estava guardado — nesse caso a
        mudança fica registrada no histórico do perfil.
        """
        perfil = self.carregar(fornecedor)
        novo_perfil = perfil is None
        if novo_perfil:
            perfil = PerfilFornecedor(fornecedor=fornecedor)
            perfil.registrar('Perfil criado.')
        mudou = False
        if tipo_arquivo and perfil.tipo_arquivo != tipo_arquivo:
            if perfil.tipo_arquivo and not novo_perfil:
                perfil.registrar(
                    f'Tipo de arquivo mudou: {perfil.tipo_arquivo} -> '
                    f'{tipo_arquivo}.')
                mudou = True
            perfil.tipo_arquivo = tipo_arquivo
        if layouts:
            # layouts é acumulativo: um layout novo é novidade, não erro
            for layout in layouts:
                if layout not in perfil.layouts:
                    perfil.layouts.append(layout)
        if parser and perfil.parser != parser:
            if perfil.parser and not novo_perfil:
                perfil.registrar(f'Parser mudou: {perfil.parser} -> {parser}.')
                mudou = True
            perfil.parser = parser
        if mapeamento_colunas:
            novo = dict(perfil.mapeamento_colunas)
            novo.update(mapeamento_colunas)
            if novo != perfil.mapeamento_colunas and not novo_perfil:
                perfil.registrar(
                    f'Mapeamento de colunas atualizado: {mapeamento_colunas}.')
                mudou = True
            perfil.mapeamento_colunas = novo
        if correspondencias:
            novas = {k: v for k, v in correspondencias.items()
                     if perfil.correspondencias.get(k) != v}
            if novas:
                perfil.registrar(
                    f'{len(novas)} correspondência(s) nova(s) de produto.')
                perfil.correspondencias.update(novas)
        perfil.n_tabelas += 1
        self.salvar(perfil)
        return perfil, mudou
