FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir flask requests litellm reportlab pillow

COPY shared/ shared/
COPY web/app.py .
COPY web/audio_routes.py .
COPY web/image_routes.py .
COPY web/auth.py .
COPY web/ai_routes.py .
COPY web/ask_routes.py .
COPY web/skill_routes.py .
COPY web/recipe_routes.py .
COPY web/create_routes.py .
COPY web/create_image_routes.py .
COPY web/create_book_routes.py .
COPY web/edit_routes.py .
COPY web/download_routes.py .
COPY web/delete_routes.py .
COPY web/tag_routes.py .
COPY web/comment_routes.py .
COPY web/field_routes.py .
COPY web/video_routes.py .
COPY web/upscale_routes.py .
COPY web/conversion_routes.py .
COPY web/convert_routes.py .
COPY web/collection_routes.py .
COPY web/profile_routes.py .
COPY web/openapi.py .
COPY web/config.json .
COPY web/templates/ templates/
COPY web/static/ static/
COPY web/assets/ assets/

EXPOSE 8080
CMD ["python", "app.py"]
