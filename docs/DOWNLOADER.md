# Downloader

Baixa vídeos do YouTube, Instagram, TikTok, X, Facebook e dos demais
[sites suportados pelo yt-dlp](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md)
direto para o acervo. Fica na aba **Downloader** do menu esquerdo (tecla `7`).

```bash
docker compose up -d --build downloader web
```

## Como funciona

1. O `web` valida os links e grava na tabela `downloads`.
2. O serviço `downloader` baixa um por vez com o yt-dlp em `VIDEOS_PATH/.downloads/<id>/`.
3. O arquivo pronto vai para `RAW/<pasta>` (padrão `Downloads`), entra no catálogo e ganha um job normal:
   conversões, legendas e cenas. O download não espera a fila de indexação.

Na tela, o usuário escolhe a qualidade do original (RAW), os [perfis de conversão](CONVERSION.md) e a indexação (idioma,
traduções, legendas, cenas). A lista acompanha cada link até **Pronto para busca**.

Um link baixa um vídeo. Marque "Playlist ou carrossel" para baixar todos (até 25).

## Sites que pedem login

O Vimeo exige login, e Instagram e YouTube pedem em parte dos vídeos. Um administrador pode enviar um `cookies.txt`
(formato Netscape, exportado do navegador) em **Admin > Configurações Globais**.

- Os cookies dão acesso à conta: use uma conta secundária.
- Eles valem para os downloads de **todos** os usuários, que podem baixar o que essa conta enxerga.
- Ficam em `/data/downloader-cookies.txt` (permissão 0600), e a API só mostra os domínios.
- Se voltar o erro de login, os cookies expiraram: exporte de novo.

## Configuração (`.env`)

| Variável | Padrão | Função |
|---|---|---|
| `YTDLP_AUTO_UPDATE` | `true` | Atualiza o yt-dlp pelo PyPI na partida e a cada 24 h. Com `false`, vale a versão da imagem |
| `DOWNLOAD_MAX_FILESIZE` | `10G` | Tamanho máximo por arquivo |

## Segurança e limites

- O serviço tem rede própria: não alcança Meilisearch, Ollama nem Whisper pela rede do Docker. Domínios que apontam para
  a rede local são recusados. Isso não cobre um redirecionamento feito pelo próprio site: as portas que o servidor publica
  na rede (7700, 9000, 11434) continuam alcançáveis pelo IP. Se elas não são usadas de fora, bloqueie-as no firewall.
- Só aceita `http(s)` para domínios públicos e só sites conhecidos pelo yt-dlp (extrator genérico desligado).
- Transmissões ao vivo e conteúdo com DRM não são baixados. Cada download tem limite de 3 h.
- Exige 2 GB livres em disco para começar.
- Baixe só conteúdo seu ou que você tenha permissão de usar, e respeite os termos de cada site.

## Problemas comuns

| Sintoma | O que fazer |
|---|---|
| Fica "Na fila" | O serviço não está no ar: `docker compose logs downloader` |
| "O site exige login" | Enviar ou renovar o `cookies.txt` |
| Um site parou de funcionar | `docker compose restart downloader` atualiza o yt-dlp |
