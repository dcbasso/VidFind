# Perfis de conversão

Um perfil diz como gerar uma versão do vídeo. No Downloader, no Upload e na importação Samba, o usuário marca quantos
quiser (até 10): **cada perfil vira um item na fila e gera um arquivo**. O original em `RAW/` nunca é alterado.

Cada usuário cria os seus em **Perfil > Perfis de conversão** e só enxerga os próprios. Os do sistema (Web 720p, Web 1080p,
Web 4K e H.265 1080p) valem para todos e podem ser copiados, mas não alterados.

| Ajuste | Valores |
|---|---|
| Formato | H.264, H.265 |
| Resolução | igual ao original, até 2160p, 1440p, 1080p, 720p ou 480p (altura; nunca aumenta) |
| Qualidade | alta, equilibrada, econômica, ou CRF de 16 a 34 |
| Velocidade | rápida, média, lenta |
| Quadros por segundo | igual ao original, até 30, até 60 |
| Áudio | AAC de 96 a 320 kbps |

## Regras

- Só é gerado o que foi marcado. Sem nenhum perfil, fica só o original.
- O job guarda uma cópia da configuração: editar ou excluir o perfil não muda o que já está na fila.
- Dois perfis que dariam o mesmo arquivo (ex.: 1080p e 4K de um vídeo em 720p) geram um só.
- Se uma conversão falhar, as outras e a indexação continuam. "Reprocessar" refaz só o que falhou.
- **Player:** usa a versão H.264 de até 1080p. Sem ela, usa o original. H.265 não abre em todos os navegadores, por isso
  nunca é escolhido para o player; a tela avisa quando não há versão H.264.
- O arquivo do player não muda depois da primeira indexação, porque o índice identifica o vídeo por ele.

## CPU ou GPU

Cada perfil tem um **Processador**: Automático (padrão), CPU ou GPU. O admin define em **Admin > Configurações Globais >
Conversão de vídeo** o que "Automático" faz:

| Política | Automático usa |
|---|---|
| Recomendado (padrão) | GPU no H.265, CPU no H.264 |
| Mais rápido | GPU sempre que possível |
| Arquivos menores | CPU |

Um perfil que pede CPU ou GPU vale mais que a política. A caixa **Não usar a GPU em nenhuma conversão** vale mais que tudo,
para deixar a placa livre para a IA. A GPU só é usada se o teste feito quando o `indexer` inicia tiver funcionado; sem ela,
ou se ela falhar em um vídeo, a conversão é feita na CPU. Instalações anteriores continuam em CPU até o admin mudar.

Cada conversão registra onde rodou, quanto levou e o tamanho (fila do Admin e menu de download do vídeo). Veja [GPU.md](GPU.md).

## Criar um perfil

Em **Perfil > Perfis de conversão**, "Para que é este vídeo?" preenche formato, resolução e qualidade: assistir no
navegador, celular, guardar ocupando pouco ou entregar em 4K. "Guardar ocupando pouco" pede a CPU, que gera o menor
arquivo. Qualquer ajuste manual vira "Personalizado".

## Arquivos

Os perfis H.264 do sistema usam as pastas de sempre (`720p/`, `1080p/`, `4k/`). Os demais vão para `CONVERTED/<pasta>/`.
Todas as versões aparecem no menu de download do vídeo.

## API

`GET/POST /api/conversion-profiles`, `PATCH/DELETE /api/conversion-profiles/<id>`, `POST /<id>/duplicate`.
`POST /api/jobs`, `/api/inbox/import` e `/api/downloads` aceitam `profile_ids: [1, 4]`. Sem esse campo, vale o
comportamento antigo de `resolutions`, que garante uma versão web.

## One-off settings

**Adjust output…** (upload, downloads, import and the Cuts tab) opens the same fields as a profile. Use them once or save
them as a profile. In the API, `profile_ids` accepts ids or `{name, spec}` objects; edit plans accept an `output` object.
