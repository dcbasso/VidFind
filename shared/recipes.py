# VidFind — https://github.com/dcbasso/VidFind
# Copyright (c) 2025 Dante Basso. MIT License.
"""Recipes: reusable edit requests (goal, rules, start/end, format, structure, examples).

There is only text and validation here. Executing a recipe (plan → approval → queue) is step 7.
"""

from __future__ import annotations

# Display and Markdown order.
FIELD_KEYS = ("goal", "rules", "start", "end", "format", "structure", "examples")
# Headings of the Markdown export, in the reader's language.
TITLES = {
    "en": ("Goal", "Rules", "Start", "End", "Output format", "Structure", "Examples"),
    "pt": ("Objetivo", "Regras", "Início", "Fim", "Formato de saída", "Estrutura", "Exemplos"),
    "es": ("Objetivo", "Reglas", "Inicio", "Fin", "Formato de salida", "Estructura", "Ejemplos"),
}
MAX_FIELD = 4000
MAX_NAME = 120
MAX_DESC = 500


class RecipeError(ValueError):
    pass


def clean_content(raw) -> dict:
    """Keeps only the known fields, as trimmed text; discards empty ones and refuses absurd sizes."""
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


def to_markdown(recipe: dict, lang: str = "en") -> str:
    """Exchange format for agents/MCP and for copy and paste."""
    lines = [f"# {recipe['name']}", ""]
    if recipe.get("description"):
        lines += [recipe["description"], ""]
    c = recipe.get("content") or {}
    for key, title in zip(FIELD_KEYS, TITLES.get(lang) or TITLES["en"]):
        if c.get(key):
            lines += [f"## {title}", "", c[key], ""]
    return "\n".join(lines).rstrip() + "\n"


def to_prompt(recipe: dict) -> str:
    """Text that step 7 injects into the planner. Same content as the Markdown, without the file title."""
    return to_markdown(recipe, "pt").split("\n", 2)[-1].strip()
