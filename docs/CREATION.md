# Criação de vídeos e ebooks

Tela **Criar** (menu lateral, `/create`). O planejamento completo está em `.todo/FEATURES.md` (seções 6 e 7).

## O que já funciona (fase 1)

1. **Elementos**: pessoa, animal, veículo, objeto, ambiente ou outro. Só o nome é obrigatório; quanto
   mais detalhes na ficha, menos o resultado varia.
2. **Projetos**: enredo, saída (vídeo, ebook ou os dois), formato, idioma, estilo e elementos.
3. **Roteiro**: a IA divide o enredo em cenas usando as fichas. Cada cena pode ser editada, reordenada,
   refeita sozinha e aprovada.

4. **Imagens** (opcional, placa NVIDIA): opções do elemento a partir da ficha (ou de uma foto sua), ajuste
   em texto até acertar, aprovação, folha de referência com vários ângulos e um quadro por cena usando as
   imagens aprovadas (até 3 por cena).

Ebook e vídeo ainda **não** são gerados.

## Geração de imagens

Precisa de NVIDIA com 12 GB (medido numa RTX 3060), 12 GB de RAM ou mais e cerca de 45 GB de disco
(imagem do serviço ~14 GB, modelos ~35 GB). Ligar:

```bash
./scripts/install.sh --preset nvidia-12gb --imagegen
```

Ou à mão: acrescente `imagegen` a `COMPOSE_PROFILES` no `.env` e rode:

```bash
docker compose up -d --build
docker compose run --rm imagegen python -u /opt/download.py flux2_klein_4b qwen_edit_2511
```

Quem não quiser o segundo modelo baixa só `flux2_klein_4b` (~12 GB). O serviço é o ComfyUI, usado apenas
como motor: não publica porta e o app monta os fluxos.

| Modelo | Licença | Tempo por imagem (1024 px, RTX 3060) | Observação |
|---|---|---|---|
| FLUX.2 Klein 4B (padrão) | Apache 2.0 | 9–38 s | cria e edita |
| Qwen-Image-Edit 2511 (GGUF Q4) | Apache 2.0 | 80–130 s | só edita; usa muita RAM (com 12 GB, encheu o swap) |

Como funciona:

- O pedido é traduzido para inglês pelo `OLLAMA_TRANSLATE_MODEL` antes de gerar (em português, "Fusca"
  virava outro carro). Se o Ollama não responder, vai o texto original.
- Uma imagem por vez, no mesmo worker dos vídeos: enquanto um vídeo é processado, as imagens esperam.
- Os arquivos ficam no volume do banco (`/data/create/<item>/`); apagar o item apaga as imagens.

Limites observados na prova: ajustes podem mudar também algo que não foi pedido (cor da barba); numa cena
com vários elementos um detalhe pode se perder (estampa da roupa); com três pessoas/objetos já
referenciados, o ambiente entra só pela descrição.

## Instalação

O roteiro não precisa de nada novo (as imagens, sim: ver abaixo). Atualize e reconstrua:

```bash
git pull && docker compose up -d --build web indexer
```

O roteiro usa os mesmos modelos de chat do assistente (**Admin > Modelos de IA**). Sem modelo
cadastrado dá para criar elementos, projetos e cenas à mão.

## Quem pode usar

Só administradores, até um deles ligar **Permitir que editores criem vídeos e ebooks** no topo da tela.
Cada pessoa vê apenas o que criou ou o que foi compartilhado com ela (**pode usar**: ver e duplicar;
**pode editar**: também alterar). Quem recebe um projeto vê os elementos anexados a ele.

## Versões

Toda gravação que muda algo gera uma versão, inclusive o roteiro da IA. Restaurar cria uma versão nova.

## API

`/api/create/elements` e `/api/create/projects` (CRUD, `duplicate`, `versions`, `restore/<v>`, `shares`),
`POST /api/create/projects/<id>/script` `{count?, instruction?, model_id?, replace_approved?}` e
`POST /api/create/projects/<id>/scenes/<sid>/rewrite` `{instruction?, model_id?}`.
