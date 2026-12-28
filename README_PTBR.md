<p align="center">
  <img src="web/assets/logo.png" alt="VidFind" height="56">
</p>

# VidFind — acervo de vídeos, áudios e imagens com IA local

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Encontre qualquer momento do seu acervo pelo que foi dito ou pelo que aparece na tela. O VidFind transcreve a fala
(Whisper), descreve as cenas (modelo de visão no Ollama), indexa tudo (Meilisearch) e entrega uma aplicação web para
buscar, perguntar, editar, converter e criar. Os modelos rodam na sua máquina.

[Read in English](README.md)

## O que dá para fazer

| Área | Recursos |
|---|---|
| Buscar | Fala e cenas, por palavra e por significado, com o momento exato e filtros |
| Perguntar | Chat sobre o acervo que cita as fontes, em português, inglês e espanhol |
| Editar | Cortes manuais ou sugeridos pela IA (com aprovação), vertical, sem silêncios, com legenda; upscaling opcional |
| Converter | Vídeo, áudio e imagem, um a um ou em lote |
| Áudio | Medição de qualidade, normalização, faixas, metadados, direitos e quem está falando |
| Criar | Roteiro, imagens, vídeo narrado, ebook (PDF, EPUB, HTML) e audiobook |
| Trabalhar em equipe | Perfis de acesso, comentários no instante do vídeo, revisão e aprovação, coleções, tags e campos |
| Trazer arquivos | Upload pelo navegador, pasta de rede (Samba) ou link (YouTube, Instagram, TikTok…) |
| Integrar | API com chaves e OpenAPI |

A interface está em inglês, português e espanhol.

## Instalação

Requisitos: Docker com Compose. A GPU NVIDIA é opcional, mas faz muita diferença; geração de imagem, vídeo e
upscaling precisam dela.

Jeito rápido: `scripts/install.sh` cria o `.env`, escolhe o perfil de hardware, sobe os serviços e baixa os modelos.
O guia completo, com o passo a passo e os módulos opcionais, está em [docs/INSTALL.md](docs/INSTALL.md) (em inglês).

```bash
git clone https://github.com/dcbasso/VidFind.git
cd VidFind
./scripts/install.sh
```

Depois, abra `http://localhost:8080` e crie o primeiro administrador.

## Perfis de hardware

| Perfil | Preset | Observação |
|---|---|---|
| Só CPU | `presets/cpu.env` | Roda sem placa de vídeo; é lento |
| NVIDIA 8 GB | `presets/nvidia-8gb.env` | estimado |
| NVIDIA 12 GB | `presets/nvidia-12gb.env` | validado numa RTX 3060 12GB |
| NVIDIA 16 GB | `presets/nvidia-16gb.env` | estimado |
| NVIDIA 24 GB | `presets/nvidia-24gb.env` | estimado |

Os presets NVIDIA exigem o driver e o NVIDIA Container Toolkit no host: [docs/GPU.md](docs/GPU.md).

## Atualizar

```bash
git pull
docker compose up -d --build web indexer
```

## Documentação

| Assunto | Documento |
|---|---|
| Instalação | [docs/INSTALL.md](docs/INSTALL.md) |
| GPU e modelos | [docs/GPU.md](docs/GPU.md) |
| Busca semântica | [docs/SEMANTIC-SEARCH.md](docs/SEMANTIC-SEARCH.md) |
| Conversão | [docs/CONVERSION.md](docs/CONVERSION.md) |
| Downloader | [docs/DOWNLOADER.md](docs/DOWNLOADER.md) |
| Área criativa | [docs/CREATION.md](docs/CREATION.md) |
| Upscaling | [docs/UPSCALING.md](docs/UPSCALING.md) |
| Scripts de skills | [docs/SKILLS-SANDBOX.md](docs/SKILLS-SANDBOX.md) |

## Licença

MIT. Se usar ou fizer um fork, mantenha o aviso de copyright.

© 2025 [Dante Basso](https://github.com/dcbasso) — veja [LICENSE](LICENSE).
