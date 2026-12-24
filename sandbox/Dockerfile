FROM python:3.11-slim

# Só stdlib: o script de uma skill não tem pacotes extras nem rede.
WORKDIR /app
COPY shared/sandbox.py sandbox.py
COPY sandbox/runner.py runner.py

# Roda como root só para poder largar privilégio por script (uid 65534); o compose tira
# todas as capabilities exceto as do supervisor, bloqueia a rede e deixa o fs somente leitura.
CMD ["python", "-u", "runner.py"]
