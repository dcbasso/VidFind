/* VidFind — UI internationalization (interface only, not content).
   Shared by index.html and video.html. No build step, no dependencies.

   Usage:
     VFI18N.init(configLang);          // once, early (reads localStorage → config → 'pt')
     VFI18N.t("key", { var: value });  // translate (with {var} interpolation)
     VFI18N.applyStatic(root);         // fill [data-i18n]/[data-i18n-ph]/[data-i18n-title]
     VFI18N.setLang("en");             // switch language (persists + fires onChange)
     VFI18N.onChange(fn);              // re-render callback on language switch
     VFI18N.langs                      // [{id,label}] available languages
     VFI18N.lang                       // current language id

   To add a language: add an entry to TRANSLATIONS and to LANGS. */
(function () {
  const LANGS = [
    { id: "pt", label: "Português" },
    { id: "en", label: "English" },
  ];

  const TRANSLATIONS = {
    pt: {
      "brand.sub": "ÍNDICE DE MÍDIA",
      "app.tagline": "busca por conteúdo local",

      "nav.all": "Busca geral",
      "nav.captions": "Legendas",
      "nav.scenes": "Cenas",
      "nav.videos": "Vídeos",
      "nav.ask": "Perguntar",
      "ask.skill": "Skill",
      "ask.freeQuestion": "Pergunta livre",
      "ask.video": "Vídeo",
      "ask.pickVideo": "Escolha o vídeo…",
      "ask.generate": "Gerar",
      "ask.instructionPh": "Instrução extra (opcional): ex. 'em 5 tópicos', 'tom informal'…",
      "ask.truncated": "O vídeo é longo: só o início da transcrição foi usado.",
      "ask.noTranscript": "Esse vídeo ainda não tem transcrição indexada.",
      "ask.agent": "Modo agente",
      "ask.agentHint": "O modelo decide sozinho o que consultar no acervo (só leitura). Mais lento, mais completo.",
      "ask.tool.search_archive": "Buscando no acervo",
      "ask.tool.list_videos": "Listando vídeos",
      "ask.tool.get_transcript": "Lendo transcrição",
      "ask.model": "Modelo de IA",
      "ask.local": "Local",
      "ask.remote": "Remoto",
      "ask.history": "Conversas",
      "ask.new": "+ Nova conversa",
      "ask.delete": "Apagar",
      "ask.confirmDelete": "Apagar esta conversa?",
      "ask.placeholder": "Pergunte algo sobre o acervo…",
      "ask.send": "Perguntar",
      "ask.sources": "Fontes",
      "ask.hint": "Pergunte em linguagem natural. A resposta usa só o que foi falado e mostrado nos vídeos, com links para cada trecho.",
      "ask.noModels": "Nenhum modelo de IA liberado para você. Peça ao administrador para configurar em Admin → Modelos de IA.",
      "ask.queueBusy": "A fila de indexação está rodando; modelos locais podem responder mais devagar agora.",
      "ask.remoteWarn": "Modelo remoto: os trechos do acervo encontrados serão enviados ao provedor externo.",
      "ask.errSearch": "Não consegui buscar no acervo agora.",
      "ask.errModel": "O modelo não respondeu. Tente de novo ou escolha outro modelo.",
      "nav.upload": "+ Enviar Vídeo",
      "nav.admin": "Fila & Admin",
      "nav.logout": "Sair",

      "shortcuts.title": "ATALHOS",
      "shortcuts.search": "Buscar",
      "shortcuts.switchTab": "Trocar aba",
      "shortcuts.closePlayer": "Fechar player",

      "filter.searchAll": "BUSCAR EM TUDO",
      "filter.searchAllPh": "ex: alguém falando de preço, praia ao pôr do sol…",
      "filter.lang": "IDIOMA",
      "filter.allLangs": "Todos os idiomas",
      "filter.mode": "MODO DE BUSCA",
      "mode.hybrid": "Inteligente (híbrida)",
      "mode.keyword": "Palavra exata",
      "mode.semantic": "Por significado",
      "mode.fallback": "Busca semântica indisponível no momento — mostrando resultados por palavra exata.",
      "filter.searchSpeech": "BUSCAR FALA",
      "filter.searchScene": "BUSCAR CENA",
      "filter.searchSpeechPh": "ex: produto, slogan, marca…",
      "filter.searchScenePh": "ex: parede verde, palco…",
      "filter.folder": "FILTRAR PASTA",
      "filter.allFolders": "Todas as pastas",
      "folder.root": "(raiz)",

      "stats.captions": "legendas",
      "stats.scenes": "cenas",
      "stats.videos": "vídeos",
      "stats.title": "Dados do sistema",

      "empty.captionsIndexed": "legendas indexadas",
      "empty.scenesDescribed": "cenas descritas",
      "empty.videos": "vídeos",
      "empty.folders": "pastas",
      "empty.recent": "BUSCAS RECENTES",
      "empty.hintAll": "Digite para buscar em falas e cenas — por palavra ou por significado",
      "empty.hintSpeech": "Digite para buscar nas falas",
      "empty.hintScene": "Digite para buscar nas cenas",

      "results.one": "resultado",
      "results.many": "resultados",
      "results.none": 'Nada encontrado para "{q}"',
      "tag.caption": "LEGENDA",
      "tag.scene": "CENA",

      "btn.play": "VER VÍDEO",
      "btn.video": "VÍDEO",
      "btn.copy": "COPIAR",
      "btn.copied": "COPIADO",
      "btn.goto": "IR PARA VÍDEO",

      "videos.one": "vídeo",
      "videos.many": "vídeos",
      "videos.segmentsOne": "segmento",
      "videos.segmentsMany": "segmentos",
      "videos.none": "Nenhum vídeo encontrado",

      "error.server": "Erro ao conectar com o servidor",
      "error.videos": "Erro ao carregar vídeos",

      "modal.jumpedTo": "saltou para",
      "modal.openFull": "Abrir página completa",

      "about.madeBy": "Feito por Dante Basso",
      "about.desc": "Indexador e buscador de vídeos self-hosted. Gera legendas (SRT), descrições de cenas a cada 10s e deixa tudo pesquisável por conteúdo — falas, cenas e arquivos — em uma única interface.",
      "about.linkSite": "Site pessoal",
      "about.linkProject": "Página do projeto",
      "about.linkSource": "Código-fonte",
      "about.linkGithub": "GitHub",
      "about.openSource": "Projeto open-source",
      "about.viewRepo": "Ver repositório",

      "system.folders": "Pastas indexadas",
      "system.videos": "Vídeos indexados",
      "system.captions": "Legendas geradas (SRT)",
      "system.scenes": "Cenas descritas (10s)",
      "system.lastIndexed": "Última indexação",
      "system.diskUsed": "Espaço indexado",
      "system.close": "FECHAR",

      "video.back": "Voltar",
      "video.theme": "Tema",
      "video.tabSubtitle": "Legenda",
      "video.tabScenes": "Cenas",
      "video.tabMetadata": "Metadados",
      "video.dlSrt": "SRT",
      "video.dlTxt": "TXT",
      "video.dlScenes": "Cenas",
      "video.dlVideo": "Vídeo",
      "video.loading": "Carregando…",
      "video.missingPath": "Parâmetro path ausente",
      "video.noSubtitle": "Sem legenda disponível",
      "video.noAudio": "Este vídeo não tem áudio — use a aba de cenas para buscar pelo conteúdo visual",
      "job.stepNoAudio": "pulada: vídeo sem áudio",
      "job.stepNoSpeech": "pulada: sem fala reconhecível",
      "upload.noAudio": "Vídeo sem faixa de áudio: a legenda foi desmarcada (as cenas continuam disponíveis).",
      "video.errSubtitle": "Erro ao carregar legenda",
      "video.noScenes": "Sem descrições de cena disponíveis",
      "video.errScenes": "Erro ao carregar cenas",
      "video.errMetadata": "Erro ao carregar metadados",
      "video.metaGeneral": "Geral",
      "video.metaVideo": "Vídeo",
      "video.metaAudio": "Áudio",
      "video.metaFile": "Arquivo",
      "video.metaSize": "Tamanho",
      "video.metaDuration": "Duração",
      "video.metaFormat": "Formato",
      "video.metaCodec": "Codec",
      "video.metaResolution": "Resolução",
      "video.metaFps": "Quadros/s",
      "video.metaBitrate": "Bitrate",
      "video.metaPixFmt": "Formato de pixel",
      "video.metaSampleRate": "Taxa de amostragem",
      "video.metaChannels": "Canais",
      "video.footer": "Detalhe do Vídeo",
      "video.contentLang": "Idioma",
    },
    en: {
      "brand.sub": "MEDIA INDEX",
      "app.tagline": "local content search",

      "nav.all": "Search all",
      "nav.captions": "Subtitles",
      "nav.scenes": "Scenes",
      "nav.videos": "Videos",
      "nav.ask": "Ask",
      "ask.skill": "Skill",
      "ask.freeQuestion": "Free question",
      "ask.video": "Video",
      "ask.pickVideo": "Pick a video…",
      "ask.generate": "Generate",
      "ask.instructionPh": "Extra instruction (optional): e.g. 'in 5 bullets', 'casual tone'…",
      "ask.truncated": "This video is long: only the start of the transcript was used.",
      "ask.noTranscript": "This video has no indexed transcript yet.",
      "ask.agent": "Agent mode",
      "ask.agentHint": "The model decides what to look up in the collection (read-only). Slower, more thorough.",
      "ask.tool.search_archive": "Searching the collection",
      "ask.tool.list_videos": "Listing videos",
      "ask.tool.get_transcript": "Reading transcript",
      "ask.model": "AI model",
      "ask.local": "Local",
      "ask.remote": "Remote",
      "ask.history": "Conversations",
      "ask.new": "+ New conversation",
      "ask.delete": "Delete",
      "ask.confirmDelete": "Delete this conversation?",
      "ask.placeholder": "Ask something about the collection…",
      "ask.send": "Ask",
      "ask.sources": "Sources",
      "ask.hint": "Ask in natural language. The answer uses only what was said and shown in the videos, with links to each excerpt.",
      "ask.noModels": "No AI model is available to you. Ask an admin to set one up in Admin → AI models.",
      "ask.queueBusy": "The indexing queue is running; local models may answer more slowly right now.",
      "ask.remoteWarn": "Remote model: the retrieved excerpts will be sent to the external provider.",
      "ask.errSearch": "Could not search the collection right now.",
      "ask.errModel": "The model did not answer. Try again or pick another model.",
      "nav.upload": "+ Upload Video",
      "nav.admin": "Queue & Admin",
      "nav.logout": "Sign out",

      "shortcuts.title": "SHORTCUTS",
      "shortcuts.search": "Search",
      "shortcuts.switchTab": "Switch tab",
      "shortcuts.closePlayer": "Close player",

      "filter.searchAll": "SEARCH EVERYTHING",
      "filter.searchAllPh": "e.g. someone talking about price, beach at sunset…",
      "filter.lang": "LANGUAGE",
      "filter.allLangs": "All languages",
      "filter.mode": "SEARCH MODE",
      "mode.hybrid": "Smart (hybrid)",
      "mode.keyword": "Exact words",
      "mode.semantic": "By meaning",
      "mode.fallback": "Semantic search is unavailable right now — showing exact-word results.",
      "filter.searchSpeech": "SEARCH SPEECH",
      "filter.searchScene": "SEARCH SCENE",
      "filter.searchSpeechPh": "e.g. product, slogan, brand…",
      "filter.searchScenePh": "e.g. green wall, stage…",
      "filter.folder": "FILTER FOLDER",
      "filter.allFolders": "All folders",
      "folder.root": "(root)",

      "stats.captions": "subtitles",
      "stats.scenes": "scenes",
      "stats.videos": "videos",
      "stats.title": "System data",

      "empty.captionsIndexed": "subtitles indexed",
      "empty.scenesDescribed": "scenes described",
      "empty.videos": "videos",
      "empty.folders": "folders",
      "empty.recent": "RECENT SEARCHES",
      "empty.hintAll": "Type to search speech and scenes — by words or by meaning",
      "empty.hintSpeech": "Type to search speech",
      "empty.hintScene": "Type to search scenes",

      "results.one": "result",
      "results.many": "results",
      "results.none": 'Nothing found for "{q}"',
      "tag.caption": "SUBTITLE",
      "tag.scene": "SCENE",

      "btn.play": "PLAY",
      "btn.video": "VIDEO",
      "btn.copy": "COPY",
      "btn.copied": "COPIED",
      "btn.goto": "GO TO VIDEO",

      "videos.one": "video",
      "videos.many": "videos",
      "videos.segmentsOne": "segment",
      "videos.segmentsMany": "segments",
      "videos.none": "No videos found",

      "error.server": "Error connecting to the server",
      "error.videos": "Error loading videos",

      "modal.jumpedTo": "jumped to",
      "modal.openFull": "Open full page",

      "about.madeBy": "Made by Dante Basso",
      "about.desc": "Self-hosted video indexer and search. Generates subtitles (SRT), scene descriptions every 10s and makes everything searchable by content — speech, scenes and files — in a single interface.",
      "about.linkSite": "Personal site",
      "about.linkProject": "Project page",
      "about.linkSource": "Source code",
      "about.linkGithub": "GitHub",
      "about.openSource": "Open-source project",
      "about.viewRepo": "View repository",

      "system.folders": "Indexed folders",
      "system.videos": "Indexed videos",
      "system.captions": "Generated subtitles (SRT)",
      "system.scenes": "Described scenes (10s)",
      "system.lastIndexed": "Last indexed",
      "system.diskUsed": "Indexed space",
      "system.close": "CLOSE",

      "video.back": "Back",
      "video.theme": "Theme",
      "video.tabSubtitle": "Subtitle",
      "video.tabScenes": "Scenes",
      "video.tabMetadata": "Metadata",
      "video.dlSrt": "SRT",
      "video.dlTxt": "TXT",
      "video.dlScenes": "Scenes",
      "video.dlVideo": "Video",
      "video.loading": "Loading…",
      "video.missingPath": "Missing path parameter",
      "video.noSubtitle": "No subtitle available",
      "video.noAudio": "This video has no audio — use the scenes tab to search its visual content",
      "job.stepNoAudio": "skipped: video has no audio",
      "job.stepNoSpeech": "skipped: no recognizable speech",
      "upload.noAudio": "Video has no audio track: subtitles were unchecked (scenes are still available).",
      "video.errSubtitle": "Error loading subtitle",
      "video.noScenes": "No scene descriptions available",
      "video.errScenes": "Error loading scenes",
      "video.errMetadata": "Error loading metadata",
      "video.metaGeneral": "General",
      "video.metaVideo": "Video",
      "video.metaAudio": "Audio",
      "video.metaFile": "File",
      "video.metaSize": "Size",
      "video.metaDuration": "Duration",
      "video.metaFormat": "Format",
      "video.metaCodec": "Codec",
      "video.metaResolution": "Resolution",
      "video.metaFps": "Frame rate",
      "video.metaBitrate": "Bitrate",
      "video.metaPixFmt": "Pixel format",
      "video.metaSampleRate": "Sample rate",
      "video.metaChannels": "Channels",
      "video.footer": "Video detail",
      "video.contentLang": "Language",
    },
  };

  let lang = "pt";
  const listeners = [];

  function t(key, vars) {
    let s = (TRANSLATIONS[lang] && TRANSLATIONS[lang][key]);
    if (s == null) s = TRANSLATIONS.pt[key];
    if (s == null) return key;
    if (vars) for (const k in vars) s = s.replace(new RegExp("\\{" + k + "\\}", "g"), vars[k]);
    return s;
  }

  function applyStatic(root) {
    const scope = root || document;
    scope.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = t(el.getAttribute("data-i18n")); });
    scope.querySelectorAll("[data-i18n-ph]").forEach((el) => { el.setAttribute("placeholder", t(el.getAttribute("data-i18n-ph"))); });
    scope.querySelectorAll("[data-i18n-title]").forEach((el) => { el.setAttribute("title", t(el.getAttribute("data-i18n-title"))); });
  }

  function setLang(l) {
    if (!TRANSLATIONS[l]) l = "pt";
    lang = l;
    try { localStorage.setItem("vf-lang", l); } catch (e) {}
    document.documentElement.setAttribute("lang", l);
    applyStatic();
    listeners.forEach((fn) => { try { fn(l); } catch (e) {} });
  }

  function init(configLang) {
    let saved = null;
    try { saved = localStorage.getItem("vf-lang"); } catch (e) {}
    lang = (saved && TRANSLATIONS[saved]) ? saved : (TRANSLATIONS[configLang] ? configLang : "pt");
    document.documentElement.setAttribute("lang", lang);
    return lang;
  }

  window.VFI18N = {
    t: t,
    setLang: setLang,
    init: init,
    applyStatic: applyStatic,
    onChange: (fn) => listeners.push(fn),
    langs: LANGS,
    get lang() { return lang; },
    hasSaved: () => { try { return !!localStorage.getItem("vf-lang"); } catch (e) { return false; } },
  };
  window.t = t;
})();
