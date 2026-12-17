"""Case Novo Ambiente — tabelas de preço lidas por máquina, conferidas por gente.

Pacote principal. O fluxo completo é:

    PDF / XLSX / CSV / DOCX / imagem
        -> ingestão (detecta o tipo e lê)
        -> classificação (que formato/layout é este?)
        -> parsers (grade, lista livre, OCR, planilha)
        -> regras (correções, monotonicidade, sem preço, normalização)
        -> correspondência (descrições parecidas = mesmo produto)
        -> planilha (Preços, Conferência, Resumo, Regras aplicadas)
        -> revisão humana (só as exceções)
        -> publicação (base SQLite versionada + auditoria + exportação)

Tudo gratuito/open-source e offline: PyMuPDF, openpyxl, python-docx,
RapidOCR (opcional) e o resto é stdlib.
"""

__version__ = '1.0.0'
__all__ = ['__version__']
