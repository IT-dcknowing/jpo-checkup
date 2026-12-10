"""Étapes E–G : calcul (moteur_rapport), rédaction Markdown (generer_rapport, redaction_360), rendu Word, contrôle 6 pages."""
from __future__ import annotations

import dataclasses
import json
import logging
import math
import queue
import shutil
import subprocess
import sys
import threading
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import analyse_ratios, conformite_360
from .config import Settings
from .textes import VERDICT

log = logging.getLogger("jpo.report")


PAGES = 6  # « Le Dossier sur mesure » : prise de mesures, trois mesures, la retouche, l'annexe


class RenderError(Exception):
    pass


@dataclass
class ReportResult:
    docx: Path
    md: Path
    pdf: Path | None
    pages: int | None
    mode_compact: int
    resume: dict


def _load_engine(settings: Settings):
    for p in (str(settings.word_dir), str(settings.project_dir)):
        if p not in sys.path:
            sys.path.insert(0, p)
    import generer_rapport  # noqa: WPS433  (rédaction du Markdown, dossier word/)

    import moteur_rapport  # noqa: WPS433  (calculs et barèmes)
    return generer_rapport, moteur_rapport


# Champs de l'extraction IA -> postes du moteur de ratios (analyse_ratios.POSTES). Les postes que l'extraction ne fournit pas
# (ventes de marchandises, impôts et taxes, reprises, résultat HAO, stock initial, intérêts, capital) restent absents : le
# moteur les compte à 0 ou les ignore. « achats » additionne marchandises et matières, comme moteur_rapport.calc.
_POSTES_IA = {
    "ca": ("compte_resultat", "chiffre_affaires_ht"), "ca_n1": ("compte_resultat", "chiffre_affaires_n1"),
    "personnel": ("compte_resultat", "charges_personnel"), "autres_charges": ("compte_resultat", "charges_exploitation_autres"),
    "dotations": ("compte_resultat", "dotations_amortissements"), "charges_financieres": ("compte_resultat", "charges_financieres"),
    "produits_financiers": ("compte_resultat", "produits_financiers"), "impot_resultat": ("compte_resultat", "impot_benefices"),
    "immobilisations": ("bilan", "actif", "immobilisations_nettes"), "stocks": ("bilan", "actif", "stocks"),
    "creances_clients": ("bilan", "actif", "creances_clients"), "autres_creances": ("bilan", "actif", "autres_creances"),
    "tresorerie_actif": ("bilan", "actif", "tresorerie_actif"), "capitaux_propres": ("bilan", "passif", "capitaux_propres"),
    "dettes_financieres": ("bilan", "passif", "dettes_financieres"), "dettes_fournisseurs": ("bilan", "passif", "dettes_fournisseurs"),
    "dettes_fiscales_sociales": ("bilan", "passif", "dettes_fiscales_sociales"), "tresorerie_passif": ("bilan", "passif", "tresorerie_passif"),
    # détail des dettes d'exploitation (BFR détaillé) : balance ou saisie ; absent d'un document lu par l'IA
    "dettes_fiscales": ("bilan", "detail", "dettes_fiscales"), "dettes_sociales": ("bilan", "detail", "dettes_sociales"),
    "dettes_associes": ("bilan", "detail", "dettes_associes"), "autres_dettes": ("bilan", "detail", "autres_dettes"),
}


def postes_depuis_ia(M, ia: dict) -> dict:
    """Postes du moteur de ratios tirés de la sortie IA. `M.v` écarte les valeurs non disponibles ou de confiance < 0,60."""
    postes = {}
    for poste, chemin in _POSTES_IA.items():
        noeud = ia
        for cle in chemin:
            noeud = noeud.get(cle) if isinstance(noeud, dict) else None
        postes[poste] = M.v(noeud)
    achats = [M.v(ia["compte_resultat"].get(c)) for c in ("cout_achats_marchandises", "cout_achats_matieres")]
    postes["achats"] = None if all(a is None for a in achats) else sum(a or 0 for a in achats)
    return postes


def analyser_ratios(M, data: dict) -> dict:
    """Analyse du référentiel du cabinet (20 ratios, zones, verdict de bancabilité), prête à ranger en JSON.
    Le délai clients et fournisseurs se calcule hors taxe pour une entreprise exonérée de TVA."""
    exoneree = bool((data.get("formulaire") or {}).get("tva_exoneree"))
    a = analyse_ratios.analyser(postes_depuis_ia(M, data["ia"]), coef_tva=1.0 if exoneree else None)
    out = dataclasses.asdict(a)
    for r in out["ratios"]:
        if r["valeur"] is not None and not math.isfinite(r["valeur"]):  # capacité de remboursement sans CAFG : infini, non sérialisable
            r["valeur"], r["infini"] = None, True
    out["referentiel"] = json.loads(analyse_ratios.REFERENTIEL.read_text(encoding="utf-8"))["version"]
    return out


def compute(settings: Settings, data: dict) -> dict:
    """Scores, grades, alertes et couverture (mêmes calculs que le rapport)."""
    _, M = _load_engine(settings)
    try:  # moteur de ratios du référentiel (pages 2, 4 et 6 du rapport) : il ne doit pas bloquer un dépôt
        ratios = analyser_ratios(M, data)
    except Exception:  # noqa: BLE001
        log.exception("analyse des ratios impossible : le rapport est produit sans elle")
        ratios = None
    k = M.calc(data)
    perf = M.score_performance(k)
    conf = conformite_360.evaluer(data, M.score_conformite(data, k))  # socle + obligations élargies de l'étape 3
    bilan = data["ia"]["bilan"]
    champs = [n for sect in (data["ia"]["compte_resultat"], bilan["actif"], bilan["passif"]) for n in sect.values()]  # hors détail des dettes
    ok = sum(1 for n in champs if M.v(n) is not None)

    # Alertes pour les conseillers : [{niveau, texte}], de la plus grave à la moins grave
    alertes = [{"niveau": "critique" if kind == "bad" else "moyenne", "texte": txt} for kind, txt in conf["alertes"]]
    if (k["tn"] or 0) < 0:
        alertes.append({"niveau": "elevee", "texte": f"Trésorerie nette négative ({M.m(k['tn'])})"})
    alertes += [{"niveau": "critique" if "critique" in a else "info", "texte": a} for a in perf["alertes"]]
    ordre = {"critique": 0, "elevee": 1, "moyenne": 2, "info": 3}
    alertes.sort(key=lambda a: ordre[a["niveau"]])

    # Résumé pour le visiteur : points forts, points à traiter, alerte principale
    forts = [f"{b['nom']} : {b['detail']}" if b["detail"] else b["nom"]
             for b in perf["blocs"] if b["dispo"] and b["pts"] / b["max"] >= 0.6]
    forts += [f"{l['nom']} : {l['commentaire'].rstrip('.')}" for l in conf["lignes"] if l["pts"] == l["max"]]
    a_traiter = [a["texte"] for a in alertes if a["niveau"] != "info"]
    a_traiter += [f"{b['nom']} : {b['detail']}" if b["detail"] else b["nom"]
                  for b in perf["blocs"] if b["dispo"] and b["pts"] / b["max"] < 0.5]
    a_traiter += [f"{b['nom']} : non évalué (donnée manquante)" for b in perf["blocs"] if not b["dispo"]]
    principale = next((t for kind, t in conf["alertes"] if kind == "bad"), "")  # alerte de conformité la plus grave
    return dict(
        score_performance=perf["score"], grade_performance=perf["grade"], score_conformite=conf["score"],
        grade_conformite=conf["grade"], couverture_pct=round(ok / len(champs) * 100),
        points_evaluables=perf["couverture"], score_indicatif=perf["indicatif"],
        alertes=alertes, risque_redressement=conf["risque_redressement"], analyse_ratios=ratios,
        resume=dict(verdict=("Note indicative (documents partiels) : " if perf["indicatif"] else "") + VERDICT[perf["grade"]], points_forts=list(dict.fromkeys(forts))[:4],
                    points_a_traiter=list(dict.fromkeys(a_traiter))[:5], alerte_principale=principale.split(" : ")[0].rstrip("."),
                    indicatif=perf["indicatif"]),
    )


def _strip_dir_entries(docx: Path) -> None:
    """Retire les entrées de dossiers du zip : certains Word les refusent (équivalent de `zip -d`)."""
    tmp = docx.with_suffix(".tmp")
    with zipfile.ZipFile(docx) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            if not item.filename.endswith("/"):
                zout.writestr(item, zin.read(item.filename))
    tmp.replace(docx)


def _render_docx_http(settings: Settings, md: Path, docx: Path) -> None:
    """Rendu par la fonction Node déployée à côté (Vercel : /api/docx), protégée par un secret partagé."""
    import httpx

    try:
        r = httpx.post(settings.docx_render_url, content=md.read_bytes(), timeout=settings.render_timeout,
                       headers={"Content-Type": "text/markdown; charset=utf-8", "X-Render-Secret": settings.secret_key,
                                **({"x-vercel-protection-bypass": settings.vercel_bypass} if settings.vercel_bypass else {})})
    except httpx.HTTPError as e:
        raise RenderError(f"service de rendu Word injoignable ({type(e).__name__})") from e
    if r.status_code != 200 or not r.content.startswith(b"PK"):
        raise RenderError(f"rendu Word en échec (HTTP {r.status_code}) : {r.text[:300]}")
    docx.write_bytes(r.content)
    _strip_dir_entries(docx)


def _render_docx(settings: Settings, md: Path, docx: Path) -> None:
    if settings.docx_render_url:
        return _render_docx_http(settings, md, docx)
    if not settings.node_path:
        raise RenderError("Node.js introuvable (installer Node 20 ou plus)")
    if not any((d / "node_modules" / "docx").exists() for d in (settings.word_dir, settings.project_dir)):
        raise RenderError("dépendances Node absentes : lancer « npm install » à la racine du projet")
    r = subprocess.run([settings.node_path, str(settings.word_dir / "md_vers_word.js"), str(md), str(docx)],
                       capture_output=True, text=True, timeout=settings.render_timeout, cwd=str(settings.word_dir))
    if r.returncode != 0 or not docx.exists():
        raise RenderError(f"rendu Word en échec : {(r.stderr or r.stdout)[-400:]}")
    _strip_dir_entries(docx)


_pools: dict[str, queue.Queue] = {}
_pools_lock = threading.Lock()


def _profile_pool(settings: Settings) -> queue.Queue:
    """LibreOffice n'accepte qu'une instance par profil : un profil par worker, prêté le temps d'une conversion."""
    key = str(settings.lo_profile_dir)
    with _pools_lock:
        if key not in _pools:
            q: queue.Queue = queue.Queue()
            for i in range(max(settings.workers, 1)):
                d = settings.lo_profile_dir / f"p{i}"
                d.mkdir(parents=True, exist_ok=True)
                q.put(d)
            _pools[key] = q
        return _pools[key]


def _soffice(settings: Settings, profile: Path, *args: str, timeout: float) -> None:
    r = subprocess.run([settings.soffice_path, f"-env:UserInstallation={profile.as_uri()}", "--headless", *args],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        log.warning("LibreOffice a échoué (code %s) : %s", r.returncode, (r.stderr or r.stdout)[-300:])


def warm_up(settings: Settings) -> None:
    """Initialise les profils au démarrage pour que les premiers visiteurs n'attendent pas ~45 s de plus."""
    if not settings.soffice_path:
        return
    pool = _profile_pool(settings)
    profiles = [pool.get() for _ in range(pool.qsize())]

    def init(p: Path) -> None:
        try:
            _soffice(settings, p, "--terminate_after_init", timeout=settings.render_timeout)
        except (subprocess.TimeoutExpired, OSError):
            pass
        finally:
            pool.put(p)

    threads = [threading.Thread(target=init, args=(p,), daemon=True) for p in profiles]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


def _to_pdf(settings: Settings, docx: Path, outdir: Path) -> Path | None:
    if not settings.soffice_path:
        return None
    pool = _profile_pool(settings)
    profile = pool.get(timeout=settings.render_timeout)
    broken = False
    try:
        _soffice(settings, profile, "--convert-to", "pdf", "--outdir", str(outdir), str(docx), timeout=settings.render_timeout)
    except (subprocess.TimeoutExpired, OSError):
        broken = True  # un soffice.bin zombie peut verrouiller ce profil : on le remplace
    finally:
        if broken:
            shutil.rmtree(profile, ignore_errors=True)
            profile = profile.with_name(f"p_{uuid.uuid4().hex[:6]}")
            profile.mkdir(parents=True, exist_ok=True)
        pool.put(profile)
    pdf = outdir / (docx.stem + ".pdf")
    return pdf if pdf.exists() else None


def _count_pages(pdf: Path) -> int | None:
    try:
        import pdfplumber
        with pdfplumber.open(pdf) as p:
            return len(p.pages)
    except Exception:
        return None


@dataclass
class PlanningResult:
    docx: Path
    md: Path
    ics: bytes
    pages: int | None
    nb_echeances: int


def build_planning(settings: Settings, data: dict, out_dir: Path, base_name: str) -> PlanningResult:
    """Planning des obligations 2027 complet : .md, .docx (même moteur que le rapport) et agenda .ics. Les pages ne sont comptées que si
    LibreOffice est présent (pas sur Vercel) ; le planning n'a pas de nombre de pages imposé."""
    from . import ics, planning_document  # noqa: WPS433  (importés ici : le rapport seul n'en a pas besoin)

    _, M = _load_engine(settings)
    plan = planning_document.construire(data, M)
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path, docx_path = out_dir / f"{base_name}.md", out_dir / f"{base_name}.docx"
    md_path.write_text(plan.md, encoding="utf-8")
    _render_docx(settings, md_path, docx_path)
    pdf = _to_pdf(settings, docx_path, out_dir)
    return PlanningResult(docx=docx_path, md=md_path, ics=ics.build_planning_ics(plan.evenements), pages=_count_pages(pdf) if pdf else None,
                          nb_echeances=plan.nb_echeances)


def build_report(settings: Settings, data: dict, out_dir: Path, base_name: str) -> ReportResult:
    """Produit .md, .docx et (si LibreOffice est présent) .pdf ; bascule en mode compact si > 6 pages."""
    G, M = _load_engine(settings)
    if "analyse_ratios" not in data:  # calculée une fois pour le rapport (pages 2, 4 et 6) ; absente, ces pages le disent
        try:
            data = {**data, "analyse_ratios": analyser_ratios(M, data)}
        except Exception:  # noqa: BLE001
            log.exception("analyse des ratios impossible : rapport sans mesures détaillées")
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path, docx_path = out_dir / f"{base_name}.md", out_dir / f"{base_name}.docx"
    pdf, pages, resume, compact = None, None, {}, 0
    for compact in (0, 1, 2):
        md, resume = G.rediger(data, compact)
        md_path.write_text(md, encoding="utf-8")
        _render_docx(settings, md_path, docx_path)
        pdf = _to_pdf(settings, docx_path, out_dir)
        pages = _count_pages(pdf) if pdf else None
        if pages is None:
            # Sans LibreOffice (cas de Vercel), les pages ne sont pas comptées : le contrôle « 6 pages » ne s'applique pas.
            # Le gabarit normal tient en 6 pages sur les cas types (exemples/) ; écart assumé et documenté (SPEC §8).
            log.info("contrôle 6 pages non effectué (LibreOffice absent)")
            break
        if pages <= PAGES:
            break
    resume["pages"] = pages
    return ReportResult(docx=docx_path, md=md_path, pdf=pdf, pages=pages, mode_compact=compact, resume=resume)
