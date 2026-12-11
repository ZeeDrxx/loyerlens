# Affiche d'architecture

[`LoyerLens_Architecture.pdf`](LoyerLens_Architecture.pdf) (A4 paysage) et [`LoyerLens_Architecture.png`](LoyerLens_Architecture.png) (2×) sont rendus depuis [`architecture.html`](architecture.html) : HTML et CSS simples, boîtes et flèches SVG sur une même grille de 1123 × 794 px. Les logos sont dans [`../assets/icons/`](../assets/icons/) (sources et licences dans `SOURCES.md`).

Rendu avec Edge ou Chrome (PowerShell, depuis ce dossier) :

```powershell
$edge = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
$page = (Resolve-Path architecture.html).Path
& $edge --headless=new --no-pdf-header-footer --print-to-pdf="$PWD\LoyerLens_Architecture.pdf" $page
& $edge --headless=new --hide-scrollbars --window-size=1123,794 --force-device-scale-factor=2 --screenshot="$PWD\LoyerLens_Architecture.png" $page
```
