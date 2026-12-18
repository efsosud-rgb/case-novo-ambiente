"""Autenticação simples da interface web (stdlib).

Login com usuário e senha. A senha é guardada como hash PBKDF2-HMAC-SHA256
com salt aleatório — nunca em texto claro, nem na memória além do instante
da verificação. Credenciais configuráveis por:

  1. argumentos do comando ``servir`` (--usuario / --senha);
  2. variáveis de ambiente CASE_WEB_USUARIO e CASE_WEB_SENHA;
  3. arquivo JSON --credenciais ({"usuario": "...", "senha": "..."}) —
     leia uma vez, guarde com permissão restrita (chmod 600).

Sem nenhuma configuração, vale o par de demonstração demo / demo — e o
servidor avisa na inicialização e na página de login que esse padrão NÃO
é para produção.

As sessões de navegador são tokens aleatórios (``secrets``) guardados em
memória, com expiração (padrão 8 horas), enviados num cookie HttpOnly.
Não há persistência: reiniciar o servidor desloga todo mundo.
"""
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

USUARIO_DEMO = 'demo'
SENHA_DEMO = 'demo'
TTL_SESSAO_SEG = 8 * 3600
COOKIE_NOME = 'sessao_web'


def _hash_senha(senha, salt):
    return hashlib.pbkdf2_hmac('sha256', senha.encode('utf-8'), salt, 200_000)


class Autenticador:
    """Verifica usuário/senha e emite/valida tokens de sessão."""

    def __init__(self, usuario=None, senha=None, arquivo=None,
                 ttl_seg=TTL_SESSAO_SEG):
        usuario, senha, configurado = self._resolver(
            usuario, senha, arquivo)
        self.usuario = usuario
        self.demo = not configurado and usuario == USUARIO_DEMO
        self.ttl = ttl_seg
        self._salt = secrets.token_bytes(16)
        self._hash = _hash_senha(senha, self._salt)
        self._sessoes = {}  # token -> (usuario, expira_em)

    @staticmethod
    def _resolver(usuario, senha, arquivo):
        """Devolve (usuario, senha, configurado_pelo_uso).

        Precedência: argumentos > variáveis de ambiente > arquivo JSON >
        padrão de demonstração.
        """
        if usuario is not None or senha is not None:
            return (usuario or USUARIO_DEMO, senha or SENHA_DEMO, True)
        env_usuario = os.environ.get('CASE_WEB_USUARIO')
        env_senha = os.environ.get('CASE_WEB_SENHA')
        if env_usuario is not None or env_senha is not None:
            return (env_usuario or USUARIO_DEMO, env_senha or SENHA_DEMO, True)
        if arquivo:
            caminho = Path(arquivo)
            if not caminho.exists():
                raise FileNotFoundError(
                    f'Arquivo de credenciais não encontrado: {arquivo}')
            dados = json.loads(caminho.read_text(encoding='utf-8'))
            return (dados.get('usuario') or USUARIO_DEMO,
                    dados.get('senha') or SENHA_DEMO, True)
        return USUARIO_DEMO, SENHA_DEMO, False

    def verificar(self, usuario, senha):
        """Usuário/senha certos -> token de sessão; errados -> None."""
        if not usuario or not senha:
            return None
        if usuario != self.usuario:
            return None
        if not hmac.compare_digest(_hash_senha(senha, self._salt), self._hash):
            return None
        token = secrets.token_urlsafe(32)
        self._sessoes[token] = (usuario, time.time() + self.ttl)
        return token

    def validar(self, token):
        """Token válido e dentro do prazo -> usuário; senão, None."""
        if not token:
            return None
        self._limpar_expiradas()
        dado = self._sessoes.get(token)
        if dado is None:
            return None
        usuario, expira_em = dado
        if time.time() > expira_em:
            del self._sessoes[token]
            return None
        return usuario

    def sair(self, token):
        """Invalida o token (logout)."""
        if token:
            self._sessoes.pop(token, None)

    def _limpar_expiradas(self):
        agora = time.time()
        for token in [t for t, (_, exp) in self._sessoes.items()
                      if exp <= agora]:
            del self._sessoes[token]
