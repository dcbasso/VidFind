# Redesenho do VidFind: plano das etapas

Status: **aprovado em 25/12/2026**. Branch da interface nova: `redesign-dec-2026`.
Protótipo de referência (privado, dados fictícios): https://claude.ai/artifact/Wourop49bVbSvE4fFvwj4B

**Aceito em 27/12/2026**: a interface nova vai para a `main` e a segunda interface (porta 8090) deixa de existir.
As seções abaixo ficam como registro.

## Regras para todas as etapas

- Vanilla JS/CSS, sem framework nem build. Nenhuma cor ou texto fixo; texto novo em pt, en e es.
- Uma branch (`redesign-dec-2026-01`, `-02`, …) e um PR por etapa, sempre para `redesign-dec-2026`, testada na VM (`llms-env`) antes do merge. A `main` só muda no aceite.
- Banco: só mudanças que acrescentam (tabelas e colunas novas). Cópia do `vidfind.db` antes do deploy.
- Cada etapa sai com explicação na tela, `docs/INSTALL.md`, `scripts/install.sh`, `FRONTEND.md` e OpenAPI atualizados quando afetados.
- Tela conferida em 1440 px e 390 px, nos quatro temas, e pelos critérios de "Acessibilidade".

## Duas interfaces até o aceite

| | Endereço | Código |
|---|---|---|
| Atual | http://192.168.3.147:8080 | `main` |
| Nova | http://192.168.3.147:8090 | branch `redesign-dec-2026` |

- A nova é um segundo container web (`web-next`, em `docker-compose.next.yml`), construído de uma segunda pasta do repositório na VM. Só o web é duplicado.
- Banco, vídeos, legendas, busca, fila e GPU são os mesmos. O que for enviado, editado ou **apagado na 8090 vale também na 8080**.
- Mesmo `SECRET_KEY`: um login serve para as duas. Tema e idioma ficam separados por porta.
- Tudo vai para a `redesign-dec-2026`, inclusive indexer e dados. Há um só indexer na VM, construído dessa branch; o que ele mudar precisa funcionar com a interface atual.
- A tarefa que preenche a ficha técnica também pega o que for enviado pela 8080 e limpa sobras de vídeos apagados.
- Se a `main` receber correções, elas são trazidas para a `redesign-dec-2026`.

### Aceite e troca

1. Lista de conferência com tudo o que a interface atual faz, marcado na nova.
2. Você usa a 8090 e diz que está aceita.
3. Tag da `main`, merge de `redesign-dec-2026` na `main`, a 8080 passa a ser a nova e o `web-next` é removido.
4. Se algo falhar, a 8080 volta pela tag; o banco só ganhou tabelas e colunas, então a versão antiga continua lendo.

**Pendente de teste por você (anotado em 26/12/2026):** as etapas 5 (assistente), 6 (comentários e revisão) e 7 (Início e busca única) ainda não passaram por um teste completo seu. Fazer antes do aceite.

## Idiomas

Nada do que existe hoje sai.

| O quê | Onde fica na interface nova | Etapa |
|---|---|---|
| Idioma da interface (pt, en, es), lembrado no navegador | seletor na barra superior e no login, em todas as páginas | 2 |
| Idioma de cada faixa de áudio e legenda embutida | ficha técnica (quando o arquivo informa) e filtro | 1 e 3 |
| Filtro por idioma do conteúdo | Acervo e busca | 3 e 7 |
| Trocar o idioma da legenda e das cenas do vídeo | página do vídeo | 4 |
| Idioma principal e traduções adicionais | Adicionar (upload, link e pasta de rede) | 8 |

O assistente responde no idioma em que a pergunta for feita.

## Acessibilidade

Meta: WCAG 2.1 AA, conferida em cada etapa (não no final).

### Como está (medido em 25/12/2026: axe-core, teclado parcial e código)

| Problema | Onde | Critério | Gravidade | Etapa |
|---|---|---|---|---|
| Vídeo sem legenda no player, embora o SRT exista | atual e protótipo | 1.2.2 | crítica | 4 |
| Linha da fala (salta no vídeo) só funciona com clique | atual, vídeo | 2.1.1 | crítica | 4 |
| Área de soltar arquivo só funciona com clique (conferir se há outro botão) | atual, envio | 2.1.1 | alta | 8 |
| Trilhas da linha do tempo só funcionam com clique | protótipo | 2.1.1 | alta | 4 |
| Campos sem rótulo: filtro de idioma, filtro da fila, e-mail do perfil | atual | 4.1.2 | alta | 2 |
| Campo de arquivo sem rótulo | protótipo, Adicionar | 4.1.2 | alta | 8 |
| Texto com contraste baixo: slogan (3,8:1); status no tema Claro (3,5:1); mínimo 4,5:1 | atual / protótipo | 1.4.3 | média | 2 |
| Link do rodapé diferenciado só pela cor | atual | 1.4.1 | média | 2 |
| Foco dos campos é só uma troca de cor da borda | atual | 2.4.7 | média | 2 |
| Páginas sem título `h1`; várias sem região `main` | atual | 1.3.1 | média | 2 |
| Nome falado do link do perfil não bate com o texto visível | protótipo | 2.5.3 | média | 2 |
| Animações não respeitam "reduzir movimento" | atual | boa prática | baixa | 2 |
| Muitos controles com menos de 24 px (91 de 111 no Admin) | atual | boa prática (WCAG 2.2) | baixa | 2 e 8 |
| Admin rola para o lado em tela de 320 px | atual | 1.4.10 | baixa | 8 |

### Regras para toda tela nova

- Tudo funciona só com teclado, com foco visível (contorno) e ordem lógica.
- Elemento que se clica é `button` ou `a`, não `div`.
- Painéis (IA, Tarefas) e diálogos: foco entra ao abrir, Esc fecha, foco volta ao botão.
- Atalhos de uma letra não disparam dentro de campos e podem ser desligados (2.1.4).
- Status e cores sempre acompanhados de texto ou ícone.
- Resposta do assistente e progresso são anunciados pelo leitor de tela.
- Player: legenda ligável, no idioma escolhido.

### Pronto quando (cada etapa)

1. axe-core sem falhas nas telas da etapa, nos quatro temas.
2. Percurso principal feito só com teclado.
3. Sem rolagem lateral em 320 px.

Antes do aceite: um percurso com leitor de tela (Orca ou NVDA). **Ainda não foi feito.**

## Etapas

### 1. Ficha técnica (sem mudança visual)

Base para filtros, tabela e assistente.

- `shared/media.py`: ler contêiner, vídeo, **todas** as faixas de áudio e legendas embutidas. Hoje `probe_video` devolve só o primeiro vídeo e o primeiro áudio. O formato atual continua sendo devolvido para quem já usa.
- Gravar no banco: campos filtráveis (resolução, codec, fps, taxa de bits, número de faixas), uma linha por faixa de áudio e o JSON bruto do ffprobe.
- Preencher no upload, inbox, download e ao promover um corte.
- Tarefa de fundo para ler o acervo que já existe, visível em Tarefas, retomável. Não altera arquivos.
- `GET /api/video/tech?video_path=`; apagar vídeo apaga a ficha.
- **Pronto quando:** um arquivo com 2 faixas de áudio aparece com as 2 na API, e todo o acervo da VM tem ficha ou um erro registrado.

### 2. Base visual

- Cria a branch `redesign-dec-2026` e sobe a nova interface na porta 8090.
- Menu lateral, barra superior e logo em texto, iguais em todas as páginas (hoje há três cabeçalhos).
- Temas Grafite (padrão), Lago, Ameixa e Claro. Quem usa um tema antigo passa para o mais próximo.
- Botões, campos, abas e tabelas padronizados em `theme.css`.
- As páginas atuais passam a usar a base sem mudar por dentro.

### 3. Acervo

- Grade com prévia ao passar o mouse e tabela técnica.
- Filtros por coleção, tag, resolução (4K, FHD, HD, vertical), áudio, codec e status.
- Filtragem no servidor, com paginação.

### 4. Página do vídeo

Feita na branch `redesign-dec-2026-05`.

- Player, linha do tempo (falas, cenas, cortes) e painel lateral.
- **Detalhes** com a ficha completa e a visão em tela larga.
- "Gerenciar" reúne baixar, mover, miniatura, tags e apagar.
- Manter o que já existe: progresso ao vivo, idiomas, resoluções, skills.

### 5. Assistente em qualquer tela

Feita antes da etapa 4, a pedido (branch `redesign-dec-2026-04`): balão que pode ser desligado no Perfil, conversa que
acompanha a navegação, agente sempre ligado com a ficha técnica e espera compacta com palavras do ofício.


- Painel lateral (botão **IA** e Ctrl+J) e página cheia, com o mesmo conteúdo.
- Conversas: criar, renomear, apagar, agrupadas por data. Aproveita `ai_conversations`.
- Ferramenta **só de leitura** no agente (`shared/agent.py`) para consultar a ficha técnica: contagens e listas vêm do banco, não do texto.
- Sabe qual vídeo está aberto.
- **Pronto quando:** "quais vídeos têm 2 áudios?" devolve o mesmo resultado que o filtro do Acervo.

### 6. Comentários e status de revisão

Feita na branch `redesign-dec-2026-06`: comentários com instante, respostas e resolver; marcadores na linha do tempo;
"criar corte daqui"; status no vídeo, filtro e selo no Acervo e no assistente.

- Comentário com o instante do vídeo, respostas e resolver; marcadores na linha do tempo; "criar corte daqui".
- Status: em revisão, ajustar, aprovado.
- Só usuários com login. Link para gente de fora fica para depois.

### 7. Início e busca única

Feita na branch `redesign-dec-2026-07`: Início, busca na barra do topo em todas as telas, resultados agrupados por vídeo;
Legendas e Cenas viraram o filtro "Onde buscar".

- Início: para revisar, comentários abertos, adicionados há pouco.
- Uma busca no topo para falas e cenas, com os resultados agrupados por vídeo.

### 8. Demais telas

Feita na branch `redesign-dec-2026-08`, junto com a 9: Adicionar (arquivo, link e pasta de rede), menu com Assistente
e Criar (Receitas dentro), Admin em Fila, Acervo, IA e Sistema, perfil em duas colunas.

- **Adicionar**: upload, link e pasta de rede juntos.
- Criar (vídeos, imagens, elementos, receitas), Admin em quatro grupos, perfil e login.
- Perguntar passa a ser o Assistente; os endereços antigos redirecionam.

### 9. Campos personalizados

Feita na branch `redesign-dec-2026-08`. Não há lista pronta: o admin cria os campos que quiser em Admin > Campos.

- Campos definidos pelo admin por coleção, pesquisáveis.
- Sugestão de preenchimento pela IA, sempre revisada por uma pessoa.

### 10. Revisão dos temas

Antes do aceite, com as telas já prontas e em uso.

Na branch `redesign-dec-2026-10`: os quatro atuais ficam; entram Estúdio, Alto contraste, Sépia, Papel e Automático.
Nomes na tela (MDM): Core, Data Hub, Linhagem, Staging, Baseline, Validação (alto contraste), Legado e Dicionário.
Falta a sua aprovação.

- Rever Grafite, Lago, Ameixa e Claro em todas as telas: cores, contraste, destaque, estados (foco, erro, seleção).
- Decidir o tema padrão, se algum sai, entra ou muda, e se vale seguir o claro/escuro do sistema.
- Levar ao mesmo padrão o que ainda tiver estilo próprio nas telas antigas (botões, rótulos em maiúsculas, tabelas).
- **Pronto quando:** você aprovar os temas na 8090 e o axe-core não apontar falhas em nenhum deles.

## Decisões em aberto

Se nada for dito, vale a coluna "Proposta".

| Pergunta | Proposta |
|---|---|
| Vídeo com várias faixas de áudio: qual transcrever? | manter como hoje (o ffmpeg escolhe uma); escolher a faixa fica para depois |
| Menu lateral ou no topo? | lateral |
| Quem muda o status de revisão? | admin e editor |
| Lista dos campos personalizados | definir antes da etapa 9 |

## Ajustes finos depois das etapas (branch redesign-dec-2026-11)

- [x] Menu: Fila separada do Admin; Admin só para administradores
- [x] Admin escolhe se editores veem a fila (padrão: veem)
- [x] Área criativa liberada ou bloqueada por usuário
- [ ] Teste do usuário
