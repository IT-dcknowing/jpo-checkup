#!/usr/bin/env python3
"""
generer_rapport.py — Diagnostic JPO DC-KNOWING : JSON d'entrée -> rapport.md -> rapport.docx (6 pages, « Le Dossier sur mesure »)

Usage :
    python3 generer_rapport.py entree.json sortie.docx [--pdf]

Étapes :
  1. calculs et scores (moteur_rapport.py, dossier parent) et analyse des ratios (backend/app/analyse_ratios.py)
  2. rédaction du Markdown en langage simple (backend/app/redaction_360.py) -> sortie.md, à côté du .docx
  3. mise en page Word : node md_vers_word.js sortie.md sortie.docx
  4. contrôle : conversion PDF (LibreOffice) et vérification « exactement 6 pages ».
     Si le rapport dépasse, on régénère en mode compact (niveaux 1 puis 2).

Pages : 1 prise de mesures · 2 Performance · 3 Conformité (planning et budget minimum 2027) · 4 Bancabilité ·
        5 La retouche (cap 2027, proposition, décision) · 6 Annexe, le détail des mesures.

Pour corriger le texte à la main (ou par une IA) : modifier sortie.md, puis
    node md_vers_word.js sortie.md sortie.docx
La mise en page reste identique. Syntaxe : GUIDE_MARKDOWN.txt.
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent))
sys.path.insert(0, str(ICI.parent / "backend"))
from app import redaction_360  # noqa: E402

import moteur_rapport as M  # noqa: E402

PAGES = 6
MENTION_DONNEES = redaction_360.MENTION_DONNEES


def rediger(d, compact=0):
    """Markdown du rapport et résumé. L'analyse des ratios est calculée ici si l'appelant ne l'a pas fournie (ligne de commande)."""
    if "analyse_ratios" not in d:
        d = {**d, "analyse_ratios": _analyser(d)}
    return redaction_360.rediger(d, M, compact)


def _analyser(d):
    """Mêmes postes que backend/app/report.py, sans en dépendre (ce script marche seul, en ligne de commande)."""
    from app import report
    try:
        return report.analyser_ratios(M, d)
    except Exception as e:  # noqa: BLE001  (le rapport se fait sans elle : les pages le disent)
        print(f"Analyse des ratios impossible ({type(e).__name__}) : pages 2, 4 et 6 en mode dégradé", file=sys.stderr)
        return None


# ------------------------------------------------------------------ rendu et contrôle

def pages_pdf(docx):
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return None, None
    tmp = Path(tempfile.mkdtemp())
    subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", str(tmp), str(docx)], capture_output=True, timeout=180)
    pdf = tmp / (Path(docx).stem + ".pdf")
    if not pdf.exists():
        return None, None
    info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
    n = int([l for l in info.splitlines() if l.startswith("Pages:")][0].split()[1])
    return n, pdf


def main():
    if len(sys.argv) < 3:
        print(__doc__); sys.exit(1)
    src, dst = Path(sys.argv[1]), Path(sys.argv[2]).resolve()
    garder_pdf = "--pdf" in sys.argv
    d = json.loads(src.read_text(encoding="utf-8"))
    md_path = dst.with_suffix(".md")
    for compact in (0, 1, 2):
        md, resume = rediger(d, compact)
        md_path.write_text(md, encoding="utf-8")
        subprocess.run(["node", str(ICI / "md_vers_word.js"), str(md_path), str(dst)], check=True, cwd=str(ICI))
        subprocess.run(["zip", "-d", str(dst), "*/"], capture_output=True)
        n, pdf = pages_pdf(dst)
        resume["pages"] = n
        if n is None or n <= PAGES:
            break
    if n is not None and n > PAGES:
        print(f"ATTENTION : le rapport fait {n} pages même en mode compact — raccourcir {md_path.name} puis relancer md_vers_word.js", file=sys.stderr)
    if garder_pdf and pdf:
        shutil.copy(pdf, dst.with_suffix(".pdf"))
    print(json.dumps(resume, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
