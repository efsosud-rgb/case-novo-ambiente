FROM python:3.12-slim

# Imagem do case Novo Ambiente: interface web de conferência (8000) e
# ERP de demonstração (9000). Só dependências gratuitas/open-source.
WORKDIR /app

COPY requirements.txt pyproject.toml README.md ./
COPY src ./src
COPY exemplos ./exemplos

RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir -e .

# A interface e o ERP escutam em 0.0.0.0 dentro do contêiner; o
# docker-compose.yml mapeia as portas para o host.
EXPOSE 8000 9000

# O compose sobrescreve o comando por serviço (web e erp). Sem compose,
# este comando sobe só a interface de conferência.
CMD ["python", "-m", "case_novo_ambiente", "servir", "--porta", "8000", \
     "--host", "0.0.0.0", "--base", "/dados/precos.db", \
     "--diretorio", "/dados/web"]
