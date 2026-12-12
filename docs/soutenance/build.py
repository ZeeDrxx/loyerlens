"""Assemble la soutenance en un seul fichier HTML autonome (polices, logos et images intégrés).

Usage : python build.py  ->  LoyerLens_Soutenance.html
"""
import base64
import mimetypes
import re
from pathlib import Path

ICI = Path(__file__).resolve().parent
ASSETS = ICI.parent / "assets"
SORTIE = ICI / "LoyerLens_Soutenance.html"
MARK = ('<svg width="{w}" height="{w}" viewBox="0 0 40 40" aria-hidden="true">'
        '<circle cx="17" cy="17" r="12" fill="#fff" stroke="#1A1D1F" stroke-width="3"/>'
        '<path d="M10.5 18.5 L17 12.2 L23.5 18.5 V24 H10.5 Z" fill="#B4472A"/>'
        '<rect x="15.2" y="19.6" width="3.6" height="4.4" fill="#fff"/>'
        '<path d="M26 26 L34.5 34.5" stroke="#1A1D1F" stroke-width="4.2" stroke-linecap="round"/></svg>')
ACTOR = ('<svg width="40" height="40" viewBox="0 0 40 40" fill="none" stroke="{c}" stroke-width="2.2" stroke-linecap="round">'
         '<circle cx="20" cy="11" r="6"/><path d="M8 36c0-7 5-12 12-12s12 5 12 12"/></svg>')


def data_uri(chemin: Path) -> str:
    mime = mimetypes.guess_type(chemin.name)[0] or "application/octet-stream"
    return f"data:{mime};base64," + base64.b64encode(chemin.read_bytes()).decode()


def image(ref: str) -> str:
    chemin = (ASSETS / ref) if ref.startswith("icons/") else (ICI / ref)
    return data_uri(chemin.resolve())


def fusionner_styles(html: str) -> str:
    """Réunit deux attributs style="" d'une même balise (sinon le second est ignoré)."""
    motif = re.compile(r'(<[^>]*?)style="([^"]*)"([^>]*?)style="([^"]*)"')
    while motif.search(html):
        html = motif.sub(lambda m: f'{m.group(1)}style="{m.group(2)};{m.group(4)}"{m.group(3)}', html)
    return html


html = (ICI / "src.html").read_text(encoding="utf-8")
html = html.replace("/*{{FONTS}}*/", (ICI / "fonts.css").read_text(encoding="utf-8"))
html = re.sub(r"\{\{MARK:(\d+)\}\}", lambda m: MARK.format(w=m.group(1)), html)
html = re.sub(r"\{\{ACTOR:(#[0-9A-Fa-f]{6})\}\}", lambda m: ACTOR.format(c=m.group(1)), html)
html = re.sub(r"\{\{IMG:([^}]+)\}\}", lambda m: image(m.group(1)), html)
html = fusionner_styles(html)
SORTIE.write_text(html, encoding="utf-8")
print(f"{SORTIE.name} : {len(html) // 1024} Ko")
