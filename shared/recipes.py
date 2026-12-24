# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Receitas: pedidos de edição reutilizáveis (objetivo, regras, início/fim, formato, estrutura, exemplos).

Aqui só há texto e validação. Executar uma receita (plano → aprovação → fila) é o passo 7.
"""

from __future__ import annotations

# Ordem = ordem de exibição e do Markdown. (chave, título no Markdown)
FIELDS = (
    ("goal", "Objetivo"),
    ("rules", "Regras"),
    ("start", "Início"),
    ("end", "Fim"),
    ("format", "Formato de saída"),
    ("structure", "Estrutura"),
    ("examples", "Exemplos"),
)
FIELD_KEYS = tuple(k for k, _ in FIELDS)
MAX_FIELD = 4000
MAX_NAME = 120
MAX_DESC = 500


class RecipeError(ValueError):
    pass


def clean_content(raw) -> dict:
    """Mantém só os campos conhecidos, como texto aparado; descarta vazios e recusa tamanhos absurdos."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise RecipeError("content_invalid")
    out = {}
    for k in FIELD_KEYS:
        v = raw.get(k)
        if v is None:
            continue
        if not isinstance(v, str):
            raise RecipeError(f"{k}_invalid")
        v = v.strip()
        if len(v) > MAX_FIELD:
            raise RecipeError(f"{k}_too_long")
        if v:
            out[k] = v
    return out


def clean_name(name) -> str:
    name = (name or "").strip() if isinstance(name, str) else ""
    if not name:
        raise RecipeError("name_required")
    if len(name) > MAX_NAME:
        raise RecipeError("name_too_long")
    return name


def clean_description(desc) -> str:
    desc = (desc or "").strip() if isinstance(desc, str) else ""
    if len(desc) > MAX_DESC:
        raise RecipeError("description_too_long")
    return desc


def to_markdown(recipe: dict) -> str:
    """Formato de troca para agentes/MCP e para copiar e colar."""
    lines = [f"# {recipe['name']}", ""]
    if recipe.get("description"):
        lines += [recipe["description"], ""]
    c = recipe.get("content") or {}
    for key, title in FIELDS:
        if c.get(key):
            lines += [f"## {title}", "", c[key], ""]
    return "\n".join(lines).rstrip() + "\n"


def to_prompt(recipe: dict) -> str:
    """Texto que o passo 7 injeta no planejador. Mesmo conteúdo do Markdown, sem o título do arquivo."""
    return to_markdown(recipe).split("\n", 2)[-1].strip()
