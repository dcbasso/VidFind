# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""OpenAPI 3.1 specification for VidFind API (designed for AI agents & integrations)."""


def build_openapi_spec(server_url: str = "") -> dict:
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "VidFind API",
            "version": "3.0.0",
            "description": (
                "VidFind REST API to search speech and scenes in local videos, "
                "resumable upload, import over Samba and tracking of the indexing pipeline. "
                "Authenticate with the session cookie or the `Authorization: Bearer vf_<token>` header."
            ),
        },
        "servers": [{"url": server_url or "/"}],
        "components": {
            "securitySchemes": {
                "BearerAuth": {
                    "type": "http",
                    "scheme": "bearer",
                    "bearerFormat": "VidFind API Key (vf_...)",
                }
            }
        },
        "security": [{"BearerAuth": []}],
        "paths": {
            "/api/auth/me": {
                "get": {
                    "summary": "Returns the authenticated user and their permissions",
                    "responses": {"200": {"description": "Current user data"}},
                }
            },
            "/api/search": {
                "get": {
                    "summary": "Full-text search in the videos' speech (subtitles)",
                    "parameters": [
                        {"name": "q", "in": "query", "required": True, "schema": {"type": "string"}},
                        {"name": "folder", "in": "query", "schema": {"type": "string"}},
                        {"name": "lang", "in": "query", "schema": {"type": "string", "enum": ["pt-BR", "en", "es"]}},
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 50}},
                        {"name": "mode", "in": "query", "schema": {"type": "string", "enum": ["hybrid", "keyword", "semantic"], "default": "hybrid"}, "description": "hybrid = keyword + semantic; semantic = meaning only; keyword = exact terms only"},
                    ],
                    "responses": {"200": {"description": "List of segments with timestamp and highlighted excerpt"}},
                }
            },
            "/api/search/scenes": {
                "get": {
                    "summary": "Full-text search in the visual scene descriptions",
                    "parameters": [
                        {"name": "q", "in": "query", "required": True, "schema": {"type": "string"}},
                        {"name": "folder", "in": "query", "schema": {"type": "string"}},
                        {"name": "lang", "in": "query", "schema": {"type": "string", "enum": ["pt-BR", "en", "es"]}},
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 50}},
                        {"name": "mode", "in": "query", "schema": {"type": "string", "enum": ["hybrid", "keyword", "semantic"], "default": "hybrid"}, "description": "hybrid = keyword + semantic; semantic = meaning only; keyword = exact terms only"},
                    ],
                    "responses": {"200": {"description": "List of scenes with timestamp and description"}},
                }
            },
            "/api/search/all": {
                "get": {
                    "summary": "Search all (speech + scenes) in a single ranking, hybrid by default",
                    "parameters": [
                        {"name": "q", "in": "query", "required": True, "schema": {"type": "string"}},
                        {"name": "folder", "in": "query", "schema": {"type": "string"}},
                        {"name": "lang", "in": "query", "schema": {"type": "string", "enum": ["pt-BR", "en", "es"]}},
                        {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 50}},
                        {"name": "mode", "in": "query", "schema": {"type": "string", "enum": ["hybrid", "keyword", "semantic"], "default": "hybrid"}, "description": "hybrid = keyword + semantic; semantic = meaning only; keyword = exact terms only"},
                    ],
                    "responses": {"200": {"description": "Hits with type (caption|scene), highlighted text, timestamp, score and the mode actually used"}},
                }
            },
            "/api/languages": {
                "get": {
                    "summary": "Content languages present in the archive (subtitles + scenes), with counts",
                    "responses": {"200": {"description": "List [{code, label, count}] for the language filter"}},
                }
            },
            "/api/videos": {
                "get": {
                    "summary": "Lists all videos in the archive (including those being processed)",
                    "responses": {"200": {"description": "List of videos with the status of the latest job"}},
                }
            },
            "/api/audio/item": {"get": {"summary": "Page of an audio item: source and files in each format (video_path)", "responses": {"200": {"description": "Audio data"}}}},
            "/api/video/frame": {"post": {"summary": "Saves the frame at an instant as an image in the archive {video_path, time, format: png|jpg}", "responses": {"201": {"description": "Image created"}}}},
            "/api/video/web-copy": {"post": {"summary": "Requests the web copy (H.264 MP4) of a video the browser cannot open {video_path}", "responses": {"201": {"description": "id and job_id"}, "200": {"description": "Already existed"}}}},
            "/api/video/frames": {"get": {"summary": "Frames already captured from a video (video_path)", "responses": {"200": {"description": "Frames"}}}},
            "/api/image/info": {
                "get": {
                    "summary": "Card of an image: dimensions, format, camera data and rights (video_path)",
                    "responses": {"200": {"description": "Image data"}},
                }
            },
            "/api/library": {
                "get": {
                    "summary": "Archive with technical data: filters, sorts and paginates on the server",
                    "parameters": [
                        {"name": "q", "in": "query", "schema": {"type": "string"}, "description": "Part of the name"},
                        {"name": "folder", "in": "query", "schema": {"type": "string"}, "description": "Collection folder; . = no collection"},
                        {"name": "tag", "in": "query", "schema": {"type": "string"}, "description": "Tag name"},
                        {"name": "resolution", "in": "query", "schema": {"type": "string"}, "description": "4k | fhd | hd | sd | vertical"},
                        {"name": "audio", "in": "query", "schema": {"type": "string"}, "description": "Audio tracks: 0, 1 or 2 (2 or more)"},
                        {"name": "fpsmode", "in": "query", "schema": {"type": "string"}, "description": "Frame rate: cfr (constant) | vfr (variable)"},
                        {"name": "vcodec", "in": "query", "schema": {"type": "string"}, "description": "Video codec (h264, hevc…)"},
                        {"name": "acodec", "in": "query", "schema": {"type": "string"}, "description": "Audio codec"},
                        {"name": "alang", "in": "query", "schema": {"type": "string"}, "description": "Audio track language; und = not informed"},
                        {"name": "slang", "in": "query", "schema": {"type": "string"}, "description": "Embedded subtitle language"},
                        {"name": "lang", "in": "query", "schema": {"type": "string"}, "description": "Content language (subtitles and scenes)"},
                        {"name": "status", "in": "query", "schema": {"type": "string"}, "description": "ready | processing | failed"},
                        {"name": "sort", "in": "query", "schema": {"type": "string"}, "description": "name | created | duration | size | resolution; prefix with - to reverse"},
                        {"name": "page", "in": "query", "schema": {"type": "string"}, "description": "Page (1…)"},
                        {"name": "per_page", "in": "query", "schema": {"type": "string"}, "description": "Up to 200; default 48"},
                    ],
                    "responses": {"200": {"description": "{items, total, page, pages, per_page, facets, without_tech}"}},
                }
            },
            "/api/transcript": {
                "get": {
                    "summary": "Returns all subtitle segments of a video",
                    "parameters": [
                        {"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}},
                        {"name": "lang", "in": "query", "schema": {"type": "string"}},
                    ],
                    "responses": {"200": {"description": "Segments ordered by time"}},
                }
            },
            "/api/scenes": {
                "get": {
                    "summary": "Returns all scene descriptions of a video",
                    "parameters": [
                        {"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}},
                        {"name": "lang", "in": "query", "schema": {"type": "string"}},
                    ],
                    "responses": {"200": {"description": "Scenes ordered by time"}},
                }
            },
            "/api/metadata": {
                "get": {
                    "summary": "Returns technical metadata (ffprobe) of the video",
                    "parameters": [
                        {"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}},
                    ],
                    "responses": {"200": {"description": "Resolution, codec, duration, fps, audio"}},
                }
            },
            "/api/video/tech": {
                "get": {
                    "summary": "Saved technical data: container, video, all audio tracks and embedded subtitles",
                    "parameters": [
                        {"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}},
                    ],
                    "responses": {"200": {"description": "status ok | pending | error"}, "404": {"description": "Video not in the catalog"}},
                }
            },
            "/api/jobs": {
                "get": {
                    "summary": "Lists the job queue of the indexing pipeline",
                    "parameters": [
                        {"name": "status", "in": "query", "schema": {"type": "string"}},
                    ],
                    "responses": {"200": {"description": "List of jobs with steps and progress"}},
                },
                "post": {
                    "summary": "Creates a new processing job for a video",
                    "responses": {"201": {"description": "Job created"}},
                },
            },
            "/api/jobs/{job_id}": {
                "get": {
                    "summary": "Returns the detailed status and steps of a job",
                    "parameters": [
                        {"name": "job_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                    ],
                    "responses": {"200": {"description": "Job details"}},
                }
            },
            "/api/jobs/{job_id}/pause": {
                "post": {
                    "summary": "Pauses a running or queued job, preserving checkpoints",
                    "parameters": [
                        {"name": "job_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                    ],
                    "responses": {"200": {"description": "Job paused"}},
                }
            },
            "/api/jobs/{job_id}/resume": {
                "post": {
                    "summary": "Resumes a paused job exactly where it stopped",
                    "parameters": [
                        {"name": "job_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                    ],
                    "responses": {"200": {"description": "Job resumed"}},
                }
            },
            "/api/jobs/{job_id}/cancel": {
                "post": {
                    "summary": "Cancels a job, keeping the video in the archive",
                    "parameters": [
                        {"name": "job_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                    ],
                    "responses": {"200": {"description": "Job cancelled"}},
                }
            },
            "/api/jobs/{job_id}/retry": {
                "post": {
                    "summary": "Re-queues the failed or cancelled steps of a job",
                    "parameters": [
                        {"name": "job_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                    ],
                    "responses": {"200": {"description": "Job re-queued"}},
                }
            },
            "/api/inbox": {
                "get": {
                    "summary": "Lists the files available in the Samba inbox folder (_inbox)",
                    "responses": {"200": {"description": "Detected files with stability status"}},
                }
            },
            "/api/inbox/import": {
                "post": {
                    "summary": "Moves the selected files from _inbox to RAW/ and creates jobs in the queue",
                    "responses": {"201": {"description": "Jobs created for the imported files"}},
                }
            },
            "/api/downloads": {
                "get": {
                    "summary": "Lists the user's downloads (Downloader) with progress and generated videos",
                    "responses": {"200": {"description": "List of downloads"}},
                },
                "post": {
                    "summary": "Downloads videos from links (YouTube, Instagram, TikTok…) into the archive and queues the indexing",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": {
                        "type": "object",
                        "required": ["urls"],
                        "properties": {
                            "urls": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
                            "quality": {"type": "string", "enum": ["best", "2160", "1440", "1080", "720", "480"], "default": "1080", "description": "Quality of the original file (RAW)"},
                            "folder": {"type": "string", "default": "Downloads"},
                            "all_items": {"type": "boolean", "default": False, "description": "Whole playlist/carousel (up to 25 videos)"},
                            "profile_ids": {"type": "array", "items": {"oneOf": [{"type": "integer"}, {"type": "object", "required": ["name", "spec"]}]}, "maxItems": 10, "description": "Ids or one-off settings {name, spec}. Conversion profiles (GET /api/conversion-profiles); each one generates a file. Replaces resolutions. spec.device of each profile: auto (default), cpu or gpu"},
                            "resolutions": {"type": "array", "items": {"type": "string", "enum": ["4k", "1080p", "720p"]}, "description": "Conversions to generate (never upscales)"},
                            "primary_lang": {"type": "string", "enum": ["pt-BR", "en", "es"]},
                            "extra_langs": {"type": "array", "items": {"type": "string", "enum": ["pt-BR", "en", "es"]}},
                            "generate_subtitles": {"type": "boolean", "default": True},
                            "generate_scenes": {"type": "boolean", "default": True},
                            "timebox_interval": {"type": "integer", "minimum": 2, "maximum": 10},
                        },
                    }}}},
                    "responses": {"201": {"description": "Downloads queued"}, "400": {"description": "Invalid link or option"}},
                },
            },
            "/api/downloads/{download_id}": {
                "get": {
                    "summary": "Status of a download",
                    "parameters": [
                        {"name": "download_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                    ],
                    "responses": {"200": {"description": "Download details"}},
                }
            },
            "/api/collections": {
                "get": {"summary": "Collections of the archive (name, description, folder on disk, number of videos)",
                        "responses": {"200": {"description": "List of collections"}}},
                "post": {
                    "summary": "Creates a collection; the folder on disk is derived from the name",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": {
                        "type": "object", "required": ["name"],
                        "properties": {"name": {"type": "string", "maxLength": 200},
                                       "description": {"type": "string", "maxLength": 500}}}}}},
                    "responses": {"201": {"description": "Created"}, "400": {"description": "Invalid name"},
                                  "409": {"description": "Already exists"}},
                },
            },
            "/api/collections/{collection_id}": {
                "patch": {"summary": "Renames or describes (admin or creator); the folder does not change",
                          "parameters": [{"name": "collection_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                          "responses": {"200": {"description": "Updated"}, "403": {"description": "No permission"}}},
                "delete": {"summary": "Deletes a collection with no videos (admin or creator)",
                           "parameters": [{"name": "collection_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                           "responses": {"200": {"description": "Deleted"}, "409": {"description": "Has videos"}}},
            },
            "/api/edits": {
                "get": {"summary": "The user's cuts and edits",
                        "parameters": [{"name": "video_path", "in": "query", "schema": {"type": "string"}}],
                        "responses": {"200": {"description": "List of edits"}}},
            },
            "/api/edits/{edit_id}": {
                "get": {"summary": "Edit details, with the prompt sent to the model (if AI was used)",
                        "parameters": [{"name": "edit_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                        "responses": {"200": {"description": "Edit"}, "404": {"description": "Not found"}}},
            },
            "/api/create/elements": {
                "get": {"summary": "Reusable elements (person, animal, vehicle, object, environment, other)", "responses": {"200": {"description": "OK"}, "403": {"description": "Creation not allowed for this role"}}},
                "post": {"summary": "Creates an element: name, kind, data", "responses": {"200": {"description": "OK"}, "403": {"description": "Creation not allowed for this role"}}},
            },
            "/api/create/projects": {
                "get": {"summary": "Creation projects (plot, elements, scenes)", "responses": {"200": {"description": "OK"}, "403": {"description": "Creation not allowed for this role"}}},
                "post": {"summary": "Creates a project: name, data", "responses": {"200": {"description": "OK"}, "403": {"description": "Creation not allowed for this role"}}},
            },
            "/api/create/projects/{project_id}/script": {
                "post": {"summary": "The AI writes the script in scenes (count, instruction, model_id, replace_approved)",
                         "parameters": [{"name": "project_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                         "responses": {"200": {"description": "OK"}, "403": {"description": "Creation not allowed for this role"}}},
            },
            "/api/create/projects/{project_id}/images": {
                "post": {"summary": "Queues frames (target=scene) or the animation (target=clip) of a scene: scene_id, engine, count, source_id, instruction",
                         "parameters": [{"name": "project_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                         "responses": {"202": {"description": "Queued"}, "409": {"description": "Image service unavailable"}}},
            },
            "/api/create/elements/{element_id}/images": {
                "post": {"summary": "Queues options (target=candidate) or the reference sheet (target=sheet)",
                         "parameters": [{"name": "element_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                         "responses": {"202": {"description": "Queued"}, "409": {"description": "Image service unavailable"}}},
            },
            "/api/create/video/options": {
                "get": {"summary": "Voices per language and whether narration is available", "responses": {"200": {"description": "voices, narration"}}},
            },
            "/api/create/projects/{project_id}/music": {
                "get": {"summary": "Project music track (?file=1 downloads it)", "responses": {"200": {"description": "music: extension or null"}}},
                "post": {"summary": "Uploads the music track (multipart file; mp3, m4a, ogg, wav, flac; up to 20 MB)", "responses": {"201": {"description": "OK"}}},
                "delete": {"summary": "Removes the music track", "responses": {"200": {"description": "OK"}}},
            },
            "/api/create/projects/{project_id}/video": {
                "post": {"summary": "Assembles the video from the approved scenes: {voice?, narration?, subtitles?, transition?: none|fade, music?}",
                         "parameters": [{"name": "project_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                         "responses": {"202": {"description": "Queued"}, "400": {"description": "Scenes without an approved frame"},
                                       "409": {"description": "Narration requested without the tts service"}}},
            },
            "/api/create/projects/{project_id}/book/audiobook": {
                "post": {"summary": "Narrates the book into a file with chapters: {format?: m4b|mp3, voice?}",
                         "parameters": [{"name": "project_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                         "responses": {"202": {"description": "Queued"}, "400": {"description": "Book has no chapters with text"},
                                       "403": {"description": "Format not allowed"}, "409": {"description": "The tts service is not available"}}},
            },
            "/api/create/projects/{project_id}/book/export/{fmt}": {
                "get": {"summary": "Downloads the project's ebook (pdf, epub or html)",
                        "parameters": [{"name": "project_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                                       {"name": "fmt", "in": "path", "required": True, "schema": {"type": "string"}}],
                        "responses": {"200": {"description": "File"}, "403": {"description": "Format or role not allowed"}}},
            },
            "/api/upscaling": {
                "get": {"summary": "Upscaling engines and the state of each on this server (ready, disabled_admin, needs_gpu, low_vram, coming_soon)",
                        "responses": {"200": {"description": "engines, default, auto, heights, hardware"}}},
                "patch": {"summary": "Admin: default engine and disabled engines: {default?, disabled?: [id]}",
                          "responses": {"200": {"description": "Current configuration"}, "409": {"description": "Engine unavailable"}}},
            },
            "/api/edits/manual": {
                "post": {
                    "summary": "Manual cut, queued right away (browser session only)",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": {
                        "type": "object", "required": ["video_path", "start", "end"],
                        "properties": {"video_path": {"type": "string"}, "start": {"type": "number"},
                                       "end": {"type": "number"}, "title": {"type": "string", "maxLength": 120},
                                       "vertical": {"type": "string", "enum": ["crop", "pad"]},
                                       "burn_subtitles": {"type": "boolean"},
                                       "remove_silence": {"type": "boolean"}}}}}},
                    "responses": {"201": {"description": "Created"}, "403": {"description": "An API key cannot approve"},
                                  "422": {"description": "Invalid excerpt"}},
                },
            },
            "/api/edits/{edit_id}/promote": {
                "post": {"summary": "Saves the finished cut as an original video (RAW) and queues the indexing",
                         "parameters": [{"name": "edit_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                         "requestBody": {"content": {"application/json": {"schema": {
                             "type": "object", "properties": {"name": {"type": "string", "maxLength": 120}}}}}},
                         "responses": {"201": {"description": "Video created"}, "409": {"description": "Not ready or already saved"}}},
            },
            "/api/video/lineage": {
                "get": {"summary": "Source video and derived videos",
                        "parameters": [{"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}}],
                        "responses": {"200": {"description": "Relationship between videos"}}},
            },
            "/api/video/delete-preview": {
                "get": {"summary": "What would be deleted along with the video (admin or uploader; session only)",
                        "parameters": [{"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}}],
                        "responses": {"200": {"description": "Counts and derivatives"}, "403": {"description": "No permission or API key"}}},
            },
            "/api/video": {
                "delete": {"summary": "Deletes the video and everything that belongs only to it (admin or uploader; session only)",
                           "parameters": [{"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}}],
                           "responses": {"200": {"description": "Deleted"}, "409": {"description": "Job running"},
                                         "503": {"description": "Search is down; nothing was deleted"}}},
            },
            "/api/home": {"get": {"summary": "Home screen: videos to review, open comments and recently added",
                                  "responses": {"200": {"description": "to_review, comments, recent and totals"}}}},
            "/api/video/comments": {
                "get": {"summary": "Comments (with replies), open count and review status of a video",
                        "parameters": [{"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}}],
                        "responses": {"200": {"description": "comments, open, review"}}},
                "post": {"summary": "Comment: {video_path, body, time? (seconds), parent_id? (reply)}",
                         "responses": {"201": {"description": "Updated list"}, "400": {"description": "Invalid text or instant"}}},
            },
            "/api/video/comments/{id}": {
                "patch": {"summary": "Resolve or reopen: {resolved}", "responses": {"200": {"description": "Updated list"}}},
                "delete": {"summary": "Delete a comment and its replies (author or admin)", "responses": {"200": {"description": "Updated list"}, "403": {"description": "Not the author"}}},
            },
            "/api/video/review": {"put": {"summary": "Review status: {video_path, status: review|changes|approved|''}",
                                          "responses": {"200": {"description": "Updated list"}}}},
            "/api/fields": {
                "get": {"summary": "Defined custom fields", "responses": {"200": {"description": "List"}}},
                "post": {"summary": "Create a field (admin): {name, type: text|number|date|choice|boolean, options?, collection_id?}",
                         "responses": {"201": {"description": "Created"}, "409": {"description": "Duplicate name or limit reached"}}},
            },
            "/api/fields/{id}": {
                "patch": {"summary": "Rename or change options (admin): {name?, options?}", "responses": {"200": {"description": "Field"}}},
                "delete": {"summary": "Delete the field and its values (admin)", "responses": {"200": {"description": "Deleted"}}},
            },
            "/api/fields/search": {"get": {"summary": "Videos with the text (q, min. 2 letters; folder?) in some field", "responses": {"200": {"description": "List"}}}},
            "/api/video/fields": {
                "get": {"summary": "Fields of the video, with values (video_path)", "responses": {"200": {"description": "List"}}},
                "put": {"summary": "Save values: {video_path, values: {id: value}, from_ai?: [id]}; empty deletes",
                        "responses": {"200": {"description": "List"}, "400": {"description": "Value does not fit the type"}}},
            },
            "/api/video/fields/suggest": {"post": {"summary": "The AI suggests values from the transcript and scenes; does not save: {video_path, model_id?}",
                                                   "responses": {"200": {"description": "Suggestions"}, "422": {"description": "No content or unreadable answer"}}}},
            "/api/tags": {"get": {"summary": "Tags of the archive, with counts", "responses": {"200": {"description": "List"}}}},
            "/api/tags/{id}": {"delete": {"summary": "Delete a tag from all videos (admin)", "responses": {"200": {"description": "Deleted"}}}},
            "/api/video/tags": {
                "get": {"summary": "Tags of a video", "parameters": [{"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}}],
                        "responses": {"200": {"description": "List"}}},
                "post": {"summary": "Tag the video (creates the tag if needed): {video_path, name}", "responses": {"200": {"description": "Tags of the video"}}},
                "delete": {"summary": "Untag (video_path, tag_id)", "responses": {"200": {"description": "Tags of the video"}}},
            },
            "/api/edits/suggest": {"post": {"summary": "The AI proposes several cuts (status proposed): {video_path, instruction, count?, max_seconds?, model_id?}",
                                             "responses": {"201": {"description": "Candidates"}, "422": {"description": "No transcript or no valid excerpt"}}}},
            "/api/convert/source": {"get": {"summary": "Converter (video, audio or image): the original (video_path), possible outputs, ready profiles and, for video, what each container accepts", "parameters": [{"name": "video_path", "in": "query", "required": True, "schema": {"type": "string"}}], "responses": {"200": {"description": "Data to build the request"}}}},
            "/api/convert/check": {"post": {"summary": "Validates a setting {video_path, preset | spec, tracks?} without creating anything", "responses": {"200": {"description": "spec, estimated size and warnings"}, "400": {"description": "Reason code"}}}},
            "/api/convert": {"get": {"summary": "Conversions: of the item (video_path) or the person's own", "responses": {"200": {"description": "List with state and progress"}}}, "post": {"summary": "Converts {video_path, items:[{preset} | {spec, tracks?, name?}]}, in order; spec.kind = video|audio|image; for video, spec.subs = none|embed|burn and sub_src; `batch` groups requests into a batch (GET ?batch=)", "responses": {"201": {"description": "job_id and ids (an image is produced right away, job_id null)"}, "422": {"description": "Unreadable image"}}}},
            "/api/convert/plan": {"post": {"summary": "Batch: {video_paths (up to 50), items} tells what each output generates for each file and what is skipped, without creating anything", "responses": {"200": {"description": "Files (with the reason for each skip) and totals per output"}, "400": {"description": "Invalid request"}}}},
            "/api/convert/extracted": {"get": {"summary": "Audio taken from videos, one item per video, track and excerpt, with the formats inside (video_path, q, sort)", "responses": {"200": {"description": "Items"}}}},
            "/api/convert/{id}/file": {"get": {"summary": "Converted file (download=1 to download)", "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "integer"}}], "responses": {"200": {"description": "File, with byte-range"}}}},
            "/api/conversion-profiles": {
                "get": {
                    "summary": "System and user conversion profiles, with the accepted values for each setting",
                    "responses": {"200": {"description": "List of profiles"}},
                },
                "post": {
                    "summary": "Creates a personal conversion profile",
                    "requestBody": {"required": True, "content": {"application/json": {"schema": {
                        "type": "object",
                        "required": ["name", "spec"],
                        "properties": {
                            "name": {"type": "string", "maxLength": 60},
                            "spec": {"type": "object", "properties": {
                                "codec": {"type": "string", "enum": ["h264", "h265"]},
                                "height": {"type": "integer", "enum": [0, 2160, 1440, 1080, 720, 480], "description": "0 = original"},
                                "quality": {"type": "string", "enum": ["high", "balanced", "economy"]},
                                "crf": {"type": ["integer", "null"], "minimum": 16, "maximum": 34},
                                "speed": {"type": "string", "enum": ["fast", "medium", "slow"]},
                                "fps": {"type": "integer", "enum": [0, 30, 60], "description": "0 = original"},
                                "audio_kbps": {"type": "integer", "enum": [96, 128, 192, 256, 320]},
                            }},
                        },
                    }}}},
                    "responses": {"201": {"description": "Profile created"}, "400": {"description": "Invalid value"}},
                },
            },
            "/api/system": {
                "get": {
                    "summary": "System-wide statistics (folders, videos, subtitles, scenes, disk)",
                    "responses": {"200": {"description": "System metrics"}},
                }
            },
        },
    }
