"""Interface web de conferência (stdlib http.server)."""
from .autenticacao import Autenticador
from .interface import Interface
from .servidor import criar_handler, extrair_arquivo_multipart, servir
from .paginas import (pagina_historico, pagina_inicial, pagina_lista_sessoes,
                      pagina_login, pagina_monitoramento, pagina_tabela)

__all__ = ['Autenticador', 'Interface', 'criar_handler',
           'extrair_arquivo_multipart', 'servir', 'pagina_historico',
           'pagina_inicial', 'pagina_lista_sessoes', 'pagina_login',
           'pagina_monitoramento', 'pagina_tabela']
