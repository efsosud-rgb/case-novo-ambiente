"""Interface web de conferência (stdlib http.server)."""
from .interface import Interface
from .servidor import criar_handler, extrair_arquivo_multipart, servir
from .paginas import (pagina_historico, pagina_inicial, pagina_lista_sessoes,
                      pagina_monitoramento, pagina_tabela)

__all__ = ['Interface', 'criar_handler', 'extrair_arquivo_multipart',
           'servir', 'pagina_historico', 'pagina_inicial',
           'pagina_lista_sessoes', 'pagina_monitoramento', 'pagina_tabela']
