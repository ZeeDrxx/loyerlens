"""Assemble la soutenance autonome : polices, images et logo intégrés en base64."""
import base64, mimetypes, re, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOGO = ('<span class="logo" style="font-size:{fs}px"><svg width="{w}" height="{w}" viewBox="0 0 40 40" aria-hidden="true">'
        '<circle cx="17" cy="17" r="12" fill="{bg}" stroke="{ink}" stroke-width="3"/>'
        '<path d="M10.5 18.5 L17 12.2 L23.5 18.5 V24 H10.5 Z" fill="#C2502A"/>'
        '<rect x="15.2" y="19.6" width="3.6" height="4.4" fill="{bg}"/>'
        '<path d="M26 26 L34.5 34.5" stroke="{ink}" stroke-width="4.2" stroke-linecap="round"/></svg>'
        '<span>Loyer<span class="l">Lens</span></span></span>')


def data_uri(path: Path) -> str:
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()


def main(out: Path) -> None:
    html = (HERE / "src.html").read_text(encoding="utf-8")
    fonts = (HERE / "../assets/fonts.css").resolve().read_text(encoding="utf-8")
    html = html.replace('<link rel="stylesheet" href="../assets/fonts.css">', f"<style>{fonts}</style>")
    html = html.replace("%%LOGO_BIG%%", LOGO.format(fs=72, w=96, bg="#0E0E0E", ink="#F2F0EA"))
    slides = html.split('<section class="slide')
    total = len(slides) - 1
    for n in range(1, total + 1):
        dark = slides[n].lstrip().startswith("dark")
        logo = LOGO.format(fs=15, w=22, bg="#0E0E0E" if dark else "#F2F0EA", ink="#F2F0EA" if dark else "#0E0E0E")
        foot = f'<div class="foot"><span>{logo}</span><span class="mono">{n:02d} / {total}</span></div>'
        slides[n] = slides[n].replace("%%FOOT%%", foot)
    html = '<section class="slide'.join(slides)
    html = re.sub(r'src="(\.\./[^"]+)"', lambda m: f'src="{data_uri((HERE / m.group(1)).resolve())}"', html)
    out.write_text(html, encoding="utf-8")
    print(out, total, "slides", round(out.stat().st_size / 1e6, 2), "Mo")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "LoyerLens_Soutenance.html")
