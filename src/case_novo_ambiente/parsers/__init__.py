"""Parsers de tabela de preços. Cada um lê um layout e devolve linhas.

Os parsers de PDF são reaproveitados do protótipo original, com a mesma
lógica — inclusive as sutilezas que o case testa. A diferença é a forma:
o estado que atravessa páginas (nome do produto) agora vive num objeto
``EstadoGrade`` explícito, em vez de variável local por página.
"""
