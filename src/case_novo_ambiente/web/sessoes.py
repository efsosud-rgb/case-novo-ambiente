"""Sessões de tabela: cada upload tem a sua sessão, guardada em disco.

Um upload cria uma sessão com um id na URL (``/tabela/<id>``). A sessão
guarda o arquivo enviado, a planilha gerada, as decisões de conferência
e a publicação — tudo em ``sessoes/<id>/`` dentro do diretório de
trabalho da interface. A página inicial lista todas as sessões com o
seu status (processada, em conferência, publicada) e o link de cada
uma. As decisões de uma sessão nunca vazam para outra: cada uma tem
os seus próprios arquivos.

O id é um hexadecimal de 12 caracteres (``secrets.token_hex(6)``),
validado por regex antes de qualquer acesso ao disco.
"""
import json
import re
import secrets
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

ID_RE = re.compile(r'^[0-9a-f]{12}$')

STATUS_PROCESSADA = 'processada'
STATUS_EM_CONFERENCIA = 'em conferência'
STATUS_PUBLICADA = 'publicada'


def _agora():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def novo_id():
    return secrets.token_hex(6)


@dataclass
class Sessao:
    """A meta de uma sessão: o que fica em ``sessoes/<id>/sessao.json``."""
    id: str
    arquivo: str = ''
    recebido_em: str = ''
    fornecedor: str = ''
    numero: str = ''
    status: str = STATUS_PROCESSADA
    ultima_publicacao: dict = field(default=None)
    erro: str = ''

    def para_dict(self):
        return asdict(self)

    @classmethod
    def de_dict(cls, d):
        return cls(
            id=d.get('id', ''),
            arquivo=d.get('arquivo', ''),
            recebido_em=d.get('recebido_em', ''),
            fornecedor=d.get('fornecedor', ''),
            numero=d.get('numero', ''),
            status=d.get('status', STATUS_PROCESSADA),
            ultima_publicacao=d.get('ultima_publicacao'),
            erro=d.get('erro', ''))


class GerenciadorSessoes:
    """Cria, lista e carrega sessões em ``<diretorio>/sessoes/``."""

    def __init__(self, diretorio):
        self.diretorio = Path(diretorio) / 'sessoes'
        self.diretorio.mkdir(parents=True, exist_ok=True)

    def diretorio_da(self, sessao_id):
        """Diretório da sessão. Levanta ValueError para id inválido."""
        if not ID_RE.match(sessao_id or ''):
            raise ValueError(f'Id de sessão inválido: {sessao_id!r}')
        return self.diretorio / sessao_id

    def criar(self, nome_arquivo):
        sessao = Sessao(id=novo_id(), arquivo=nome_arquivo,
                        recebido_em=_agora())
        self.diretorio_da(sessao.id).mkdir(parents=True, exist_ok=True)
        self.salvar(sessao)
        return sessao

    def salvar(self, sessao):
        caminho = self.diretorio_da(sessao.id) / 'sessao.json'
        caminho.write_text(
            json.dumps(sessao.para_dict(), ensure_ascii=False, indent=2),
            encoding='utf-8')
        return caminho

    def carregar(self, sessao_id):
        """Devolve a Sessao, ou None se o id não existe."""
        try:
            diretorio = self.diretorio_da(sessao_id)
        except ValueError:
            return None
        caminho = diretorio / 'sessao.json'
        if not caminho.exists():
            return None
        try:
            return Sessao.de_dict(
                json.loads(caminho.read_text(encoding='utf-8')))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None

    def listar(self):
        """Todas as sessões, da mais recente para a mais antiga."""
        sessoes = []
        for caminho in self.diretorio.glob('*/sessao.json'):
            sessao = self.carregar(caminho.parent.name)
            if sessao is not None:
                sessoes.append(sessao)
        sessoes.sort(key=lambda s: (s.recebido_em, s.id), reverse=True)
        return sessoes

    def mais_recente(self):
        """A sessão mais recente, ou None se não há nenhuma."""
        sessoes = self.listar()
        return sessoes[0] if sessoes else None
