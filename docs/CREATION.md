# Criação de vídeos e ebooks

**Área criativa** (item do menu lateral; abre dentro da tela principal, e `/create` leva até lá; **Vídeos**, **Imagens** e **Elementos** são submenus dele). Um projeto de vídeo nasce com o nome (obrigatório) e, se quiser, a ideia, e segue um fluxo livre: Ideia, Elementos, Cenas, Vídeo e Livro; nada é obrigatório de começo e tudo pode ser ajustado depois. O planejamento completo está em `.todo/FEATURES.md` (seções 6 e 7).

## O que já funciona

1. **Elementos**: pessoa, animal, veículo, objeto, ambiente ou outro. Só o nome é obrigatório; quanto
   mais detalhes na ficha, menos o resultado varia.
   A tela do elemento mostra em **Usado em** os projetos de vídeo e de imagens que o usam (os de outras
   pessoas não compartilhados com você aparecem só como quantidade).
2. **Projetos**: enredo, saída (vídeo, ebook ou os dois), formato, idioma, estilo e elementos.
3. **Roteiro**: a IA divide o enredo em cenas usando as fichas. Cada cena pode ser editada, reordenada,
   refeita sozinha e aprovada.

4. **Imagens** (opcional, placa NVIDIA): opções do elemento a partir da ficha (ou de uma foto sua), ajuste
   em texto até acertar, aprovação, folha de referência com vários ângulos e um quadro por cena usando as
   imagens aprovadas (até 3 por cena).

5. **Ebook** (saída "ebook" ou "vídeo e ebook"): a IA monta o sumário e escreve um capítulo por vez,
   levando o resumo dos anteriores; você edita e aprova. Capa e uma ilustração por capítulo usam as imagens
   aprovadas dos elementos. Exporta em **PDF** (A5), **EPUB** e **HTML** (arquivo único).

6. **Vídeo** (saída "vídeo"): cada quadro aprovado pode ser **animado** (opcional), e o botão **Montar vídeo**
   junta as cenas em um MP4, com narração e legendas.

7. **Audiolivro** (saída "ebook"): os capítulos com texto viram um M4B ou MP3 narrado, com marcas de capítulo.

## Projetos de imagens

Na Área criativa, **Imagens** abre projetos só de imagens, sem precisar de vídeo nem de elemento.

1. Dê um nome e salve. Descreva a imagem, escolha a **proporção** (1:1, 16:9, 9:16, 4:5, 3:2, 2:3), o
   **tamanho** (pequeno, médio, grande) e quantas opções (até 4). Também dá para enviar uma foto ou usar um
   quadro de um vídeo do acervo.
2. **Ajustar** pede uma mudança em texto sobre uma imagem. Nada é sobrescrito: o histórico guarda todas,
   dizendo de qual cada uma saiu, e dá para marcar várias como favoritas.
3. **Ampliar** (2×, 3× ou 4×, até 7680 px no lado maior): escolha foto ou desenho e o método. Refazer parte
   sempre da imagem original. Lanczos funciona em qualquer servidor; os métodos com IA precisam do serviço
   `upscaler` (`./scripts/install.sh --upscaling`, ver `docs/UPSCALING.md`). Quem já tinha o serviço precisa
   reconstruí-lo (`docker compose up -d --build upscaler`), senão a tela mostra "atualize o serviço".
4. **Usar em elemento** copia a imagem para um elemento (novo ou existente) como referência aprovada.
5. **Baixar** em PNG, JPG ou WebP. Em PNG e JPG, o que foi feito com IA leva essa informação nos metadados
   (o WebP não leva).

**Elementos na imagem:** no projeto, marque até 3 elementos com referência aprovada; as imagens novas saem
com eles iguais. **Ajustar** continua partindo só da imagem escolhida.

Gerar e ajustar exigem o serviço `imagegen` (abaixo); enviar, ampliar, baixar e usar em elemento não.
Os tamanhos grandes não foram medidos numa RTX 3060: se faltar memória, gere no médio e amplie.

API: `POST /api/create/projects` `{name, kind:"images"}`, `GET /api/create/projects?kind=images`,
`POST .../projects/<id>/images` `{target:"image", instruction, ratio?, size?, count?, source_id?}`,
`GET /api/create/images/upscalers`, `POST /api/create/images/<id>/upscale` `{factor, content?, engine?}`,
`POST /api/create/images/<id>/use` `{element_id}` ou `{name, kind}`.

## Vídeo

Passos na tela: aprove um quadro em cada cena → (opcional) **Animar cena** e aprove o trecho → **Montar vídeo**.

- **Aparar**: em cada cena, "Animação: do segundo X até Y" escolhe o pedaço do trecho animado que entra; se sobrar
  tempo na cena, o último quadro fica parado. Útil para tirar um defeito do começo ou do fim.
- **Referências**: numa cena com mais de 3 elementos, marque quais (até 3) vão como imagem; os outros entram só
  pela descrição.
- Cena sem trecho animado entra como o quadro aprovado, com zoom lento. Dá para montar o vídeo inteiro sem
  animar nada, e até sem placa de vídeo nessa etapa (só ffmpeg).
- A **narração** lê as falas de cada cena. A cena dura o que foi definido no roteiro ou o tempo da fala, o
  que for maior. Uma voz por vídeo (não há voz por personagem nem sincronia labial).
- **Legendas** (opcionais) são gravadas na imagem com o texto das falas.
- **Transição**: corte seco ou esmaecer (escurece 0,4 s entre as cenas).
- **Trilha** (opcional): envie um MP3, M4A, OGG, WAV ou FLAC de até 20 MB. Ela se repete até o fim, toca baixa,
  abaixa mais durante a fala e some nos últimos 2 s. O app não gera música: use só o que você tem direito de usar.
- Saída: 1280×720 (16:9), 720×1280 (9:16) ou 960×960 (1:1), 24 fps, H.264 + AAC. O trecho animado é gerado
  menor (832×480 em 16:9) e ampliado na montagem.
- Vozes: português `pf_dora`, `pm_alex`, `pm_santa`; inglês `af_heart`, `am_adam`; espanhol `ef_dora`,
  `em_alex`, `em_santa`.

Animação (Wan 2.2 5B, Apache 2.0), medida numa RTX 3060 12 GB em 832×480 a 24 fps:

| Trecho | Tempo | Observação |
|---|---|---|
| 2 s | ~2,5 min | |
| 3 s | ~3,5 min | |
| 5 s (máximo) | ~6,5 min | primeira geração, contando a carga do modelo |

Durante a geração a placa fica praticamente cheia (11,8 GB de VRAM) e a máquina de 12 GB de RAM usou 10 GB mais
3 GB de swap. O movimento nem sempre segue o pedido (pedimos o cachorro olhando para o dono e quem se mexeu
foi o homem): gere de novo se precisar. Na prova, homem, cachorro e carro se mantiveram como no quadro. Um detalhe que não existia
apareceu num canto em um dos trechos: assista antes de aprovar.

Ligar a narração (roda na CPU; imagem de cerca de 1 GB):

```bash
./scripts/install.sh --tts
```

Ou à mão: acrescente `tts` a `COMPOSE_PROFILES` no `.env` e rode `docker compose up -d --build`. Sem o
serviço, ainda dá para montar o vídeo desmarcando a narração.

Licenças: o modelo de voz (Kokoro-82M) é Apache 2.0 e o `kokoro-onnx` é MIT. A pronúncia usa o `espeak-ng`
(GPL-3), instalado dentro da imagem do `tts`: vale para quem redistribuir essa imagem, não para os áudios
gerados.

## Ebook

- **Audiolivro**: precisa do serviço `tts` (`./scripts/install.sh --tts`) e o admin libera o formato `audiobook`
  junto dos outros. Uma voz para o livro todo; fala o título, o autor e o título de cada capítulo. A capa aprovada
  vai dentro do arquivo. Roda na fila, na CPU: enquanto narra um livro longo, vídeos e imagens esperam.
  API: `POST .../book/audiobook` `{format?: "m4b"|"mp3", voice?}`.
- O admin libera, em **Admin > Configurações Globais**, se editores geram ebooks e quais formatos existem.
- Entram no arquivo os capítulos que têm texto e só as ilustrações **aprovadas**. A última página avisa que
  o conteúdo foi criado com IA e quais modelos de imagem foram usados.
- A escrita usa o modelo de chat escolhido. Testado com `qwen2.5:7b`: serve como rascunho, mas revise
  (erros de concordância e detalhes inventados aparecem).
- As fontes do PDF cobrem português, inglês e espanhol; outros alfabetos não saem no PDF (use EPUB/HTML).
- API: `POST /api/create/projects/<id>/book/outline` `{count?, instruction?, model_id?, replace?}`,
  `.../book/chapters/<cid>/write` `{words?, instruction?, model_id?}`,
  `GET .../book/export/{pdf,epub,html}`; liberação em `GET/PATCH /api/create/ebook`.

## Geração de imagens

Precisa de NVIDIA com 12 GB (medido numa RTX 3060), 12 GB de RAM ou mais e cerca de 65 GB de disco
(imagem do serviço ~14 GB, modelos ~35 GB para imagem e ~18 GB para animação). Ligar:

```bash
./scripts/install.sh --preset nvidia-12gb --imagegen
```

Ou à mão: acrescente `imagegen` a `COMPOSE_PROFILES` no `.env` e rode:

```bash
docker compose up -d --build
docker compose run --rm imagegen python -u /opt/download.py flux2_klein_4b qwen_edit_2511 wan22_5b
```

Cada modelo é opcional depois do primeiro: só `flux2_klein_4b` (~12 GB) já cria e edita imagens; `wan22_5b`
só é preciso para animar cenas. O serviço é o ComfyUI, usado apenas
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

Só administradores, até um deles ligar **Permitir que editores criem vídeos e ebooks** em **Admin > Configurações Globais**.
Cada pessoa vê apenas o que criou ou o que foi compartilhado com ela (**pode usar**: ver e duplicar;
**pode editar**: também alterar). Quem recebe um projeto vê os elementos anexados a ele.

## Versões

Toda gravação que muda algo gera uma versão, inclusive o roteiro da IA. Restaurar cria uma versão nova.

## API

`GET /api/create/video/options`, `POST /api/create/projects/<id>/video` `{voice?, narration?, subtitles?, transition?, music?}`, a trilha em
`GET/POST/DELETE /api/create/projects/<id>/music` e, para
animar uma cena, `POST /api/create/projects/<id>/images` com `{target: "clip", scene_id, instruction?}`.
O resultado aparece em `GET .../images`; baixe com `/api/create/images/<id>/file?download=1`.


`/api/create/elements` e `/api/create/projects` (CRUD, `duplicate`, `versions`, `restore/<v>`, `shares`),
`POST /api/create/projects/<id>/script` `{count?, instruction?, model_id?, replace_approved?}` e
`POST /api/create/projects/<id>/scenes/<sid>/rewrite` `{instruction?, model_id?}`.

## Usar vídeos do acervo

Não precisa de placa nem de serviço extra: usa o ffmpeg do `web` e do `indexer`.

- **Quadro do acervo** (elemento, cena ou capítulo): busque pelo nome do vídeo ou pelo que aparece na
  cena, pare o player no momento e use o quadro. Ele entra como uma imagem a aprovar, igual a uma foto
  enviada (até Full HD).
- **Trecho do acervo** (cena): marque início e fim (0,5 a 60 s). O corte entra na fila; depois de
  aprovado, entra inteiro na montagem, com o som original (mais baixo quando há narração). As bordas são
  recortadas ao formato do projeto.
- **Origem**: cada quadro e trecho guarda o vídeo e o instante, mostrados no cartão com link. O que for
  gerado a partir deles e o vídeo montado levam a mesma referência. Se o vídeo for apagado, o nome fica.
  O original nunca é alterado.

## Fila, tempos e tokens

As gerações aparecem no painel **Jobs** e em Admin > Fila de processamento, junto com os jobs do acervo.
Jobs, etapas, gerações e downloads mostram início, término, tempo total e tokens. Só há tokens onde um
modelo de texto é chamado (tradução, descrição de cenas, tradução do pedido de imagem); transcrição,
ffmpeg e geração de imagem não usam tokens (`—`). Roteiro, livro e edição por IA ficam em Admin >
Medições de IA. O que rodou antes desta versão não tem tokens registrados.


## Continuar uma cena

Em uma animação pronta, **Continuar desta cena** cria a cena seguinte com o último quadro dela já aprovado como ponto de partida (`POST /api/create/images/<id>/continue`). A animação fica aprovada, câmera e elementos são copiados e a duração da cena anterior é reduzida à da animação, para o vídeo não congelar na emenda. Escreva o que acontece, toque em **Animar cena**, repita e, no passo Vídeo, **monte** tudo. Cada emenda parte de um quadro já gerado, então em sequências longas a aparência pode se desviar; quando isso acontecer, gere um quadro novo para a cena.
