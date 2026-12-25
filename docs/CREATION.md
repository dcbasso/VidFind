# Criação de vídeos e ebooks

Tela **Criar** (menu lateral, `/create`). O planejamento completo está em `.todo/FEATURES.md` (seções 6 e 7).

## O que já funciona (fase 1)

1. **Elementos**: pessoa, animal, veículo, objeto, ambiente ou outro. Só o nome é obrigatório; quanto
   mais detalhes na ficha, menos o resultado varia.
2. **Projetos**: enredo, saída (vídeo, ebook ou os dois), formato, idioma, estilo e elementos.
3. **Roteiro**: a IA divide o enredo em cenas usando as fichas. Cada cena pode ser editada, reordenada,
   refeita sozinha e aprovada.

Imagens, ebook e vídeo ainda **não** são gerados.

## Instalação

Nada novo para instalar: não há serviço, volume nem variável de ambiente adicional. Atualize e
reconstrua o `web`:

```bash
git pull && docker compose up -d --build web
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
