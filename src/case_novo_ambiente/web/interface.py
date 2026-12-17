"""Interface web de conferência: o fluxo completo sem tocar no terminal.

Uma tabela por vez (o uso de demonstração): o humano envia o arquivo,
o app processa e gera a planilha, a fila de conferência mostra as
exceções, o humano aprova / corrige / rejeita direto na página, e o
botão Publicar grava os aprovados na base SQLite (e, se configurado,
envia ao ERP de demonstração). Tudo o que a página mostra vem dos
módulos existentes — pipeline, planilha, revisão, publicação, base de
preços, auditoria e métricas. Nada aqui reinventa a extração.
"""
import re
import tempfile
from datetime import datetime
from pathlib import Path

from .. import metricas as mod_metricas
from .. import revisao as mod_revisao
from ..base_precos import conectar, listar_versoes, preco_vigente
from .. import auditoria as mod_auditoria
from ..modelos import Decisao
from ..pipeline import processar_arquivo
from ..planilha import escreve_xlsx, ler_planilha_saida
from ..publicacao import publicar as publicar_linhas
from ..util import parse_brl


def _agora():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _nome_seguro(nome):
    """Nome de arquivo sem diretórios nem caracteres problemáticos."""
    nome = Path(nome).name
    nome = re.sub(r'[^A-Za-z0-9._-]+', '_', nome)
    return nome or 'arquivo'


class Interface:
    """O estado da interface: uma tabela por vez, guardada em disco."""

    def __init__(self, base='precos.db', diretorio=None, erp_endpoint=None,
                 erp_token=None):
        self.base = base
        self.diretorio = Path(diretorio or tempfile.mkdtemp(prefix='case-web-'))
        self.diretorio.mkdir(parents=True, exist_ok=True)
        self.erp_endpoint = erp_endpoint
        self.erp_token = erp_token
        self.arquivo = None
        self.planilha = None
        self.revisao = None
        self.recebido_em = None
        self.erro = None
        self.ultima_publicacao = None

    # -- upload e processamento -------------------------------------

    def receber_upload(self, nome_arquivo, dados):
        """Salva o arquivo enviado, processa e gera a planilha de saída.

        Devolve a Tabela processada. Em caso de erro, guarda em
        ``self.erro`` e relança.
        """
        self.erro = None
        self.ultima_publicacao = None
        nome = _nome_seguro(nome_arquivo)
        caminho = self.diretorio / nome
        caminho.write_bytes(dados)
        self.recebido_em = _agora()
        try:
            tabela = processar_arquivo(caminho)
        except Exception as exc:  # erro de leitura/extração
            self.erro = f'Não consegui processar {nome}: {exc}'
            self.arquivo = caminho
            self.planilha = None
            raise
        self.arquivo = caminho
        self.planilha = self.diretorio / 'saida.xlsx'
        escreve_xlsx(tabela, self.planilha)
        self.revisao = self.diretorio / 'revisao.json'
        if self.revisao.exists():
            self.revisao.unlink()
        return tabela

    # -- estado atual ------------------------------------------------

    def estado(self):
        """Devolve o estado da tabela atual para a página.

        Sem tabela: {'tem_tabela': False}. Com tabela: linhas, exceções,
        linhas para revisão, decisões já tomadas, aprovadas/rejeitadas/
        pendentes (após aplicar a revisão) e o resumo.
        """
        if not self.planilha or not self.planilha.exists():
            return {'tem_tabela': False, 'erro': self.erro}
        linhas, excecoes = ler_planilha_saida(self.planilha)
        decisoes = self._decisoes()
        para_revisao = mod_revisao.linhas_para_revisao(linhas, excecoes)
        aprovadas, rejeitadas, pendentes = mod_revisao.aplicar_revisao(
            linhas, excecoes, decisoes)
        return {
            'tem_tabela': True,
            'arquivo': self.arquivo.name if self.arquivo else '',
            'recebido_em': self.recebido_em,
            'linhas': linhas,
            'excecoes': excecoes,
            'para_revisao': para_revisao,
            'decisoes': decisoes,
            'aprovadas': aprovadas,
            'rejeitadas': rejeitadas,
            'pendentes': pendentes,
            'n_linhas': len(linhas),
            'n_automaticas': sum(1 for ln in linhas if not ln.flags),
            'erro': self.erro,
            'ultima_publicacao': self.ultima_publicacao,
        }

    def _decisoes(self):
        if self.revisao and self.revisao.exists():
            return mod_revisao.carregar_decisoes(self.revisao)
        return {}

    # -- decisões ----------------------------------------------------

    def decidir(self, chave, decisao, preco_texto='', observacao='',
               por='web'):
        """Registra a decisão sobre uma linha (chave codigo|variação|vigência).

        ``decisao``: aprovar | corrigir | rejeitar. Corrigir exige o valor
        (aceita 'R$ 13.890,00' ou '13890,00'). Devolve a Decisao.
        """
        if decisao not in ('aprovar', 'corrigir', 'rejeitar'):
            raise ValueError(f'Decisão inválida: {decisao}')
        preco = None
        if decisao == 'corrigir':
            preco, _motivo = parse_brl(preco_texto)
            if preco is None:
                raise ValueError(
                    f'Valor corrigido inválido: {preco_texto!r} — '
                    'use o formato 13.890,00')
        decisoes = self._decisoes()
        decisoes[chave] = Decisao(chave=chave, decisao=decisao,
                                  preco_corrigido=preco,
                                  observacao=observacao, por=por,
                                  quando=_agora())
        mod_revisao.salvar_decisoes(decisoes, self.revisao)
        return decisoes[chave]

    # -- publicação --------------------------------------------------

    def publicar(self, criado_por='web'):
        """Publica os aprovados (bloqueia se há pendentes). Devolve Publicacao."""
        est = self.estado()
        if not est['tem_tabela']:
            raise ValueError('Nenhuma tabela para publicar — envie um arquivo.')
        if est['pendentes']:
            raise ValueError(
                f"{len(est['pendentes'])} linha(s) ainda sem decisão — "
                'revise antes de publicar.')
        if not est['aprovadas']:
            raise ValueError('Nada aprovado para publicar.')
        metrica = {
            'tempo_seg': mod_metricas.tempo_desde(est['recebido_em']),
            'n_linhas': est['n_linhas'],
            'n_automaticas': est['n_automaticas'],
            'n_excecoes': len(est['excecoes']),
            'n_rejeitadas': len(est['rejeitadas']),
        }
        conn = conectar(self.base)
        try:
            pub = publicar_linhas(
                est['aprovadas'], conn, arquivo_origem=str(self.arquivo),
                criado_por=criado_por, api_endpoint=self.erp_endpoint,
                api_token=self.erp_token, metrica=metrica)
        finally:
            conn.close()
        self.ultima_publicacao = pub
        return pub

    # -- histórico e consulta ----------------------------------------

    def historico(self):
        """Versões, auditoria, métricas e a última publicação."""
        conn = conectar(self.base)
        try:
            return {
                'versoes': listar_versoes(conn),
                'auditoria': mod_auditoria.listar(conn),
                'metricas': mod_metricas.resumo(conn),
                'metricas_lista': mod_metricas.listar(conn),
                'ultima_publicacao': self.ultima_publicacao,
            }
        finally:
            conn.close()

    def consultar_preco(self, codigo, variacao=None):
        conn = conectar(self.base)
        try:
            p = preco_vigente(conn, codigo, variacao or None)
            if p is None and variacao:
                # a variação guardada inclui o nome do tecido
                # ('Grade 2 — Bouclé e chenille'); tenta por prefixo
                row = conn.execute(
                    'SELECT * FROM precos WHERE codigo = ? AND variacao LIKE ? '
                    'AND versao = (SELECT MAX(versao) FROM precos '
                    'WHERE codigo = ?) ORDER BY variacao LIMIT 1',
                    (codigo, variacao + '%', codigo)).fetchone()
                p = dict(row) if row else None
            return p
        finally:
            conn.close()
