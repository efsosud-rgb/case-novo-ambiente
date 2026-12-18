"""Interface web de conferência: o fluxo completo sem tocar no terminal.

Cada upload tem a sua sessão (id na URL, ex.: ``/tabela/<id>``), com o
seu estado guardado em disco: o humano envia o arquivo, o app
processa e gera a planilha, a fila de conferência mostra as exceções,
o humano aprova / corrige / rejeita direto na página, e o botão
Publicar grava os aprovados na base SQLite (e, se configurado, envia
ao ERP de demonstração). A página inicial lista todas as sessões com
o seu status (processada, em conferência, publicada).

Os métodos sem ``sessao_id`` operam na sessão atual (a mais recente),
para compatibilidade com o fluxo de uma tabela por vez. Tudo o que a
página mostra vem dos módulos existentes — pipeline, planilha, revisão,
publicação, base de preços, auditoria e métricas. Nada aqui reinventa
a extração.
"""
import re
import tempfile
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .. import metricas as mod_metricas
from .. import revisao as mod_revisao
from ..base_precos import conectar, listar_versoes, preco_vigente
from .. import auditoria as mod_auditoria
from ..modelos import Decisao, Publicacao
from ..pipeline import processar_arquivo
from ..planilha import escreve_xlsx, ler_planilha_saida
from ..publicacao import publicar as publicar_linhas
from ..util import parse_brl
from .sessoes import (GerenciadorSessoes, STATUS_EM_CONFERENCIA,
                      STATUS_PUBLICADA)


def _agora():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _nome_seguro(nome):
    """Nome de arquivo sem diretórios nem caracteres problemáticos."""
    nome = Path(nome).name
    nome = re.sub(r'[^A-Za-z0-9._-]+', '_', nome)
    return nome or 'arquivo'


class Interface:
    """O estado da interface: várias sessões de tabela, guardadas em disco."""

    def __init__(self, base='precos.db', diretorio=None, erp_endpoint=None,
                 erp_token=None, perfis_dir=None, expiracao_sessoes_dias=7):
        self.base = base
        self.diretorio = Path(diretorio or tempfile.mkdtemp(prefix='case-web-'))
        self.diretorio.mkdir(parents=True, exist_ok=True)
        self.erp_endpoint = erp_endpoint
        self.erp_token = erp_token
        self.perfis_dir = perfis_dir or str(self.diretorio / 'perfis')
        self.sessoes = GerenciadorSessoes(self.diretorio)
        # sessões de tabela sem atividade há mais de N dias são removidas
        self.sessoes.limpar_expiradas(dias=expiracao_sessoes_dias)
        self.sessao_atual = self.sessoes.mais_recente()
        self.erro = None

    # -- atalhos para a sessão atual (compatibilidade) ---------------

    def _dir(self, sessao):
        return self.sessoes.diretorio_da(sessao.id)

    @property
    def arquivo(self):
        s = self.sessao_atual
        return self._dir(s) / s.arquivo if s and s.arquivo else None

    @property
    def planilha(self):
        s = self.sessao_atual
        return self._dir(s) / 'saida.xlsx' if s else None

    @property
    def revisao(self):
        s = self.sessao_atual
        return self._dir(s) / 'revisao.json' if s else None

    @property
    def recebido_em(self):
        return self.sessao_atual.recebido_em if self.sessao_atual else None

    @property
    def ultima_publicacao(self):
        s = self.sessao_atual
        if s is None or not s.ultima_publicacao:
            return None
        return Publicacao(**s.ultima_publicacao)

    @ultima_publicacao.setter
    def ultima_publicacao(self, pub):
        s = self.sessao_atual
        if s is None:
            return
        s.ultima_publicacao = asdict(pub) if pub is not None else None
        if pub is not None:
            s.status = STATUS_PUBLICADA
        self.sessoes.salvar(s)

    # -- sessões ------------------------------------------------------

    def listar_sessoes(self):
        """Todas as sessões, da mais recente para a mais antiga."""
        return self.sessoes.listar()

    def _resolver(self, sessao_id):
        """A sessão pedida, ou a atual quando não há id. None se não existe."""
        if sessao_id:
            return self.sessoes.carregar(sessao_id)
        return self.sessao_atual

    # -- upload e processamento -------------------------------------

    def receber_upload(self, nome_arquivo, dados):
        """Salva o arquivo enviado, processa e gera a planilha de saída.

        Cria uma sessão nova e devolve a Tabela processada. Em caso de
        erro, guarda em ``self.erro`` e na sessão, e relança.
        """
        self.erro = None
        nome = _nome_seguro(nome_arquivo)
        sessao = self.sessoes.criar(nome)
        self.sessao_atual = sessao
        caminho = self._dir(sessao) / nome
        caminho.write_bytes(dados)
        try:
            tabela = processar_arquivo(caminho, perfis_dir=self.perfis_dir,
                                       base=self.base)
        except Exception as exc:  # erro de leitura/extração
            self.erro = f'Não consegui processar {nome}: {exc}'
            sessao.erro = self.erro
            self.sessoes.salvar(sessao)
            raise
        sessao.fornecedor = tabela.fornecedor
        sessao.numero = tabela.numero
        self.sessoes.salvar(sessao)
        escreve_xlsx(tabela, self._dir(sessao) / 'saida.xlsx')
        revisao = self._dir(sessao) / 'revisao.json'
        if revisao.exists():
            revisao.unlink()
        return tabela

    # -- estado atual ------------------------------------------------

    def estado(self, sessao_id=None):
        """Devolve o estado de uma sessão para a página.

        Sem sessão: {'tem_tabela': False}. Com sessão: id, status, linhas,
        exceções, linhas para revisão, decisões já tomadas, aprovadas/
        rejeitadas/pendentes (após aplicar a revisão) e o resumo.
        """
        sessao = self._resolver(sessao_id)
        if sessao is None:
            return {'tem_tabela': False, 'erro': self.erro}
        planilha = self._dir(sessao) / 'saida.xlsx'
        if not planilha.exists():
            return {'tem_tabela': False, 'erro': sessao.erro or self.erro,
                    'sessao_id': sessao.id, 'status': sessao.status}
        linhas, excecoes = ler_planilha_saida(planilha)
        decisoes = self._decisoes(sessao)
        para_revisao = mod_revisao.linhas_para_revisao(linhas, excecoes)
        aprovadas, rejeitadas, pendentes = mod_revisao.aplicar_revisao(
            linhas, excecoes, decisoes)
        return {
            'tem_tabela': True,
            'sessao_id': sessao.id,
            'status': sessao.status,
            'arquivo': sessao.arquivo,
            'recebido_em': sessao.recebido_em,
            'fornecedor': sessao.fornecedor,
            'numero': sessao.numero,
            'linhas': linhas,
            'excecoes': excecoes,
            'para_revisao': para_revisao,
            'decisoes': decisoes,
            'aprovadas': aprovadas,
            'rejeitadas': rejeitadas,
            'pendentes': pendentes,
            'n_linhas': len(linhas),
            'n_automaticas': sum(1 for ln in linhas if not ln.flags),
            'erro': sessao.erro or self.erro,
            'ultima_publicacao': self._publicacao_de(sessao),
        }

    def _publicacao_de(self, sessao):
        if not sessao.ultima_publicacao:
            return None
        return Publicacao(**sessao.ultima_publicacao)

    def _decisoes(self, sessao):
        revisao = self._dir(sessao) / 'revisao.json'
        if revisao.exists():
            return mod_revisao.carregar_decisoes(revisao)
        return {}

    # -- decisões ----------------------------------------------------

    def decidir(self, chave, decisao, preco_texto='', observacao='',
               por='web', sessao_id=None):
        """Registra a decisão sobre uma linha (chave codigo|variação|vigência).

        ``decisao``: aprovar | corrigir | rejeitar. Corrigir exige o valor
        (aceita 'R$ 13.890,00' ou '13890,00'). Devolve a Decisao.
        """
        sessao = self._resolver(sessao_id)
        if sessao is None:
            raise ValueError('Nenhuma tabela para decidir — envie um arquivo.')
        if decisao not in ('aprovar', 'corrigir', 'rejeitar'):
            raise ValueError(f'Decisão inválida: {decisao}')
        preco = None
        if decisao == 'corrigir':
            preco, _motivo = parse_brl(preco_texto)
            if preco is None:
                raise ValueError(
                    f'Valor corrigido inválido: {preco_texto!r} — '
                    'use o formato 13.890,00')
        revisao = self._dir(sessao) / 'revisao.json'
        decisoes = self._decisoes(sessao)
        decisoes[chave] = Decisao(chave=chave, decisao=decisao,
                                  preco_corrigido=preco,
                                  observacao=observacao, por=por,
                                  quando=_agora())
        mod_revisao.salvar_decisoes(decisoes, revisao)
        if sessao.status != STATUS_PUBLICADA:
            sessao.status = STATUS_EM_CONFERENCIA
        self.sessoes.tocar(sessao)
        return decisoes[chave]

    # -- publicação --------------------------------------------------

    def publicar(self, criado_por='web', sessao_id=None):
        """Publica os aprovados (bloqueia se há pendentes). Devolve Publicacao."""
        sessao = self._resolver(sessao_id)
        if sessao is None:
            raise ValueError('Nenhuma tabela para publicar — envie um arquivo.')
        est = self.estado(sessao.id)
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
                est['aprovadas'], conn,
                arquivo_origem=str(self._dir(sessao) / sessao.arquivo),
                tabela_n=sessao.numero, fornecedor=sessao.fornecedor,
                criado_por=criado_por, api_endpoint=self.erp_endpoint,
                api_token=self.erp_token, metrica=metrica)
        finally:
            conn.close()
        sessao.ultima_publicacao = asdict(pub)
        sessao.status = STATUS_PUBLICADA
        self.sessoes.tocar(sessao)
        return pub

    # -- histórico, monitoramento e consulta -------------------------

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

    def monitoramento(self, limiar_automaticas=80, limiar_tempo=30):
        """O painel de monitoramento: geral, por fornecedor, por período e alertas."""
        conn = conectar(self.base)
        try:
            return mod_metricas.painel(conn, limiar_automaticas, limiar_tempo)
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
