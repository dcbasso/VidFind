FROM python:3.11-slim

# Stdlib only: a skill script has no extra packages and no network.
WORKDIR /app
COPY shared/sandbox.py sandbox.py
COPY sandbox/runner.py runner.py

# Runs as root only to be able to drop privilege per script (uid 65534); compose removes
# every capability except the supervisor's, blocks the network and makes the fs read-only.
CMD ["python", "-u", "runner.py"]
