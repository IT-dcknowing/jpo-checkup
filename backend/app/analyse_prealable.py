"""Analyse préalable d'un client du portefeuille, faite par le cabinet AVANT sa venue à la JPO.

Le conseiller charge la balance (2, 4 ou 6 colonnes), le grand livre ou les états financiers SYSCOHADA (PDF avec les références
TA, XB, XI…). Le module en sort, sans IA et de façon traçable (comptes utilisés pour chaque montant) :
  - les chiffres clés de l'exercice (chiffre d'affaires, charges par nature, résultat, trésorerie, créances, dettes) ;
  - pour chaque impôt ou cotisation : ce que la loi laisse attendre (estimation), ce qui est comptabilisé, payé, et reste dû à
    la clôture ; le montant déclaré, que seuls le portail e-impôts et e-CNPS connaissent, est saisi par le conseiller ;
  - la FNE (facture normalisée électronique) : ventes à couvrir, charges et TVA déductible exposées si les fournisseurs n'en émettent pas ;
  - les risques, classés (élevé, moyen, faible), et un plan pas à pas quand le client ne peut pas tout payer, avec le suivi de chaque étape.

Règles de prudence :
  - aucun taux n'est écrit ici : ils viennent de `parametres_budget.json` (TVA, IMF, patente, contributions employeur) ;
    l'impôt sur les bénéfices et la CNPS n'y ont pas de taux validé, ils ne sont donc pas estimés ;
  - tout chiffre déduit (et non lu) porte « estime » ; une lecture douteuse (PDF, colonnes non qualifiées) produit un avertissement ;
  - les fichiers bruts ne sont jamais conservés : seul le résultat de l'analyse l'est.

Deux étapes : `analyser(fichiers, contexte)` lit les fichiers et produit une base figée (enregistrée), puis `vue(base, saisies)`
y applique ce que le conseiller a saisi (montants déclarés, CA facturé en FNE, suivi des étapes) pour produire écarts, risques et plan.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

from . import budget_obligations, portefeuille
from .comprehension import _col, _col_compte, _date, _entete, _est_total, _norm, _num, read_tables

VERSION = 1
TOLERANCE_PCT, TOLERANCE_ABS = 0.02, 10_000      # écart toléré entre comptabilisé et déclaré
STATUTS_ETAPE = ("a_faire", "fait", "a_verifier", "sans_objet")
MAX_MONTANT = 10**15


class AnalyseImpossible(ValueError):
    """Aucun compte ni état financier exploitable dans les fichiers."""


# --------------------------------------------------------------------------------------------- lecture
@dataclass
class Compte:
    libelle: str = ""
    ouv: float = 0.0      # solde d'ouverture (débit - crédit)
    mvt_d: float = 0.0    # mouvements débit de l'exercice
    mvt_c: float = 0.0    # mouvements crédit de l'exercice
    clo: float = 0.0      # solde de clôture (débit - crédit)


@dataclass
class Lecture:
    comptes: dict[str, Compte] = field(default_factory=dict)
    mouvements: bool = False                     # les mouvements de l'exercice sont connus (balance 4/6 colonnes ou grand livre)
    mensuel: dict[str, dict[str, list[float]]] = field(default_factory=lambda: defaultdict(dict))  # compte -> mois -> [débit, crédit]
    etats: dict[str, float] = field(default_factory=dict)   # références SYSCOHADA lues dans les états financiers (exercice N)
    sources: list[dict] = field(default_factory=list)
    avertissements: list[str] = field(default_factory=list)
    debut: date | None = None
    fin: date | None = None
    journal_fne: float | None = None             # total HT d'un export de factures FNE (journal des ventes)
    annees: list[int] = field(default_factory=list)  # années lues dans les titres (« Balance au 31/12/2025 ») et les noms de fichiers
    pieces: dict[str, dict] = field(default_factory=dict)  # fichiers de ventes, d'achats, de charges, de salaires (sans comptes)
    detail: dict[str, dict[str, list]] = field(default_factory=dict)  # bloc -> clé -> [libellé affiché, montant] (clients, produits…)
    perso: dict[str, list] = field(default_factory=dict)   # clé -> [libellé, montant, source] : dépenses qui semblent personnelles

    def ajoute(self, bloc: str, libelle, montant: float) -> None:
        lib = " ".join(str(libelle or "").split())[:60]
        if not lib or not montant:
            return
        g = self.detail.setdefault(bloc, {}).setdefault(_norm(lib), [lib, 0.0])
        g[1] += montant

    def personnel(self, libelle, montant: float, source: str) -> None:
        lib = " ".join(str(libelle or "").split())[:80]
        if lib and montant > 0:
            g = self.perso.setdefault(_norm(lib), [lib, 0.0, source])
            g[1] += montant


def _annees(textes) -> list[int]:
    out = []
    for t in textes:
        for y in re.findall(r"(?<!\d)(20[0-4]\d)(?!\d)", str(t or "")):
            if 2000 <= int(y) <= date.today().year:
                out.append(int(y))
    return out


def _compte_de(v) -> str | None:
    s = str(v if v is not None else "").strip().split(".")[0].replace(" ", "")
    return s if re.fullmatch(r"[1-9]\d{1,11}", s) else None


def _entetes(rows: list[list]) -> tuple[int, list[str]] | None:
    """En-tête d'un tableau, fusionné avec la ligne de groupes au-dessus (« Solde initial | | Mouvements | | Solde final »)."""
    h = _entete(rows)
    if not h:
        return None
    i, ent = h
    if i > 0:
        prev = rows[i - 1]
        if sum(1 for c in prev if isinstance(c, str) and c.strip() and _num(c) is None) >= 2:
            grp, out = "", []
            for j, e in enumerate(ent):
                c = prev[j] if j < len(prev) else None
                if isinstance(c, str) and c.strip():
                    grp = _norm(c)
                out.append(f"{grp} {e}".strip() if grp else e)
            ent = out
    return i, ent


OUV = r"initial|ouverture|anterieur|a nouveau|debut|report|precedent"
CLO_FORT = r"final|fin\b|cloture"
MVT = r"mouvement|periode|exercice|cumul"
CLO = r"solde"


def _roles(ent: list[str]) -> dict[str, dict[str, int]]:
    """{"ouv"|"mvt"|"clo": {"d": j, "c": j, "s": j}} à partir des intitulés de colonnes."""
    deb = [j for j, h in enumerate(ent) if re.search(r"debit", h)]
    cre = [j for j, h in enumerate(ent) if re.search(r"credit", h)]
    roles: dict[str, dict[str, int]] = {}

    def periode(h: str) -> str | None:
        for nom, motif in (("ouv", OUV), ("clo", CLO_FORT), ("mvt", MVT), ("clo", CLO)):
            if re.search(motif, h):
                return nom
        return None

    for cols, cote in ((deb, "d"), (cre, "c")):
        qualif = [periode(ent[j]) for j in cols]
        if all(q is None for q in qualif):  # aucun qualificatif : ordre habituel des balances
            qualif = {1: ["clo"], 2: ["mvt", "clo"], 3: ["ouv", "mvt", "clo"]}.get(len(cols), [None] * len(cols))
        for j, q in zip(cols, qualif):
            if q and cote not in roles.setdefault(q, {}):
                roles[q][cote] = j
    js = _col(ent, r"^solde$", r"solde final$", r"solde de cloture$", r"^solde\b", sauf=(r"debit", r"credit"))
    if js is not None:
        roles.setdefault("clo", {}).setdefault("s", js)
    return roles


def _val(r: list, j: int | None) -> float:
    return (_num(r[j]) or 0.0) if j is not None and j < len(r) else 0.0


def _lire_balance(lec: Lecture, nom: str, rows: list[list], ent: list[str]) -> int:
    jc = _col_compte_lignes(ent, rows)
    if jc is None:
        return 0
    jl = _col(ent, r"intitule", r"libelle", r"designation")
    roles = _roles(ent)
    clo, mvt, ouv = roles.get("clo", {}), roles.get("mvt", {}), roles.get("ouv", {})
    une_paire = not mvt and not ouv and ("d" in clo or "c" in clo)
    vus = 0
    lignes: dict[str, Compte] = {}
    soldes_seuls = True
    for r in rows:
        if _est_total(r):
            continue
        cpt = _compte_de(r[jc]) if jc < len(r) else None
        if not cpt:
            continue
        c = lignes.setdefault(cpt, Compte(libelle=str(r[jl]).strip()[:80] if jl is not None and jl < len(r) and r[jl] else ""))
        o = _val(r, ouv.get("d")) - _val(r, ouv.get("c"))
        md, mc = _val(r, mvt.get("d")), _val(r, mvt.get("c"))
        if "d" in clo or "c" in clo:
            s = _val(r, clo.get("d")) - _val(r, clo.get("c"))
        elif "s" in clo:
            s = _val(r, clo["s"])
        else:
            s = o + md - mc
        if une_paire:  # balance à deux colonnes : débit et crédit lus comme cumuls de l'exercice
            md, mc = _val(r, clo.get("d")), _val(r, clo.get("c"))
            if md and mc:
                soldes_seuls = False
        c.ouv += o
        c.mvt_d += md
        c.mvt_c += mc
        c.clo += s
        vus += 1
    if not vus:
        return 0
    for cpt, c in _feuilles(lignes).items():
        x = lec.comptes.setdefault(cpt, Compte(libelle=c.libelle))
        x.ouv, x.mvt_d, x.mvt_c, x.clo = x.ouv + c.ouv, x.mvt_d + c.mvt_d, x.mvt_c + c.mvt_c, x.clo + c.clo
    if mvt or (une_paire and not soldes_seuls):
        lec.mouvements = True
    if une_paire and soldes_seuls:
        lec.avertissements.append(f"{nom} : balance en soldes seuls, sans les mouvements de l'exercice : les montants payés ne se lisent pas, "
                                  "seul le reste dû à la clôture est connu")
    lec.sources.append({"fichier": nom, "type": "balance", "lignes": vus, "comptes": len(lignes),
                        "colonnes": sorted(k for k in ("ouv", "mvt", "clo") if roles.get(k))})
    return vus


def _col_compte_lignes(ent: list[str], rows: list[list]) -> int | None:
    from .comprehension import Table
    return _col_compte(Table("", ent, rows))


def _feuilles(lignes: dict[str, Compte]) -> dict[str, Compte]:
    """Retire les lignes de regroupement (compte « 40 » égal à la somme de ses sous-comptes) pour ne pas compter deux fois."""
    out = {}
    for cpt, c in lignes.items():
        enfants = [x for k, x in lignes.items() if k != cpt and k.startswith(cpt)]
        if enfants and abs(sum(x.clo for x in enfants) - c.clo) <= max(1.0, abs(c.clo) * 1e-6):
            continue
        out[cpt] = c
    return out


A_NOUVEAU = re.compile(r"a nouveau|\breport\b|solde (anterieur|precedent|initial|d.ouverture)|^an\b")


def _lire_grand_livre(lec: Lecture, nom: str, rows: list[list], ent: list[str]) -> int:
    jd, jdeb, jcre = _col(ent, r"^date", r"date"), _col(ent, r"debit"), _col(ent, r"credit")
    if jdeb is None or jcre is None:
        return 0
    jc = _col_compte_lignes(ent, rows)
    jl = _col(ent, r"libelle", r"intitule", r"designation")
    courant, vus, libelles = None, 0, {}
    for r in rows:
        if jc is not None:
            cpt = _compte_de(r[jc]) if jc < len(r) else None
        else:  # grand livre « par compte » : une ligne d'en-tête « 401100 Fournisseurs » puis les écritures
            texte = [str(x).strip() for x in r if x not in (None, "")]
            m = re.match(r"^(?:compte\s*:?\s*)?([1-9]\d{3,11})\b\s*[-:]?\s*(.*)$", _norm(texte[0])) if texte else None
            if m and not _val(r, jdeb) and not _val(r, jcre):
                courant = m.group(1)
                libelles[courant] = m.group(2)[:80]
                continue
            cpt = courant
        if not cpt or _est_total(r):
            continue
        d, c = _val(r, jdeb), _val(r, jcre)
        if not (d or c):
            continue
        x = lec.comptes.setdefault(cpt, Compte(libelle=libelles.get(cpt, "")))
        lib = _norm(r[jl]) if jl is not None and jl < len(r) else ""
        if d > c and _depense_personnelle(cpt, lib):
            lec.personnel(r[jl], d - c, "grand livre")
        dt = _date(r[jd]) if jd is not None and jd < len(r) else None
        if dt:
            lec.debut = min(lec.debut or dt, dt)
            lec.fin = max(lec.fin or dt, dt)
        if A_NOUVEAU.search(lib):
            x.ouv += d - c
        else:
            x.mvt_d += d
            x.mvt_c += c
            if dt:
                m = lec.mensuel[cpt].setdefault(dt.strftime("%Y-%m"), [0.0, 0.0])
                m[0] += d
                m[1] += c
        x.clo += d - c
        vus += 1
    if vus:
        lec.mouvements = True
        lec.sources.append({"fichier": nom, "type": "grand_livre", "lignes": vus, "comptes": len({k for k in lec.comptes})})
    return vus


# États financiers SYSCOHADA révisé : références des lignes utiles (compte de résultat, bilan)
REFS = {
    "TA": "Ventes de marchandises", "TB": "Ventes de produits fabriqués", "TC": "Travaux, services vendus", "TD": "Produits accessoires",
    "XB": "Chiffre d'affaires", "RA": "Achats de marchandises", "RB": "Variation de stocks de marchandises", "RC": "Achats de matières premières",
    "RD": "Variation de stocks de matières", "RE": "Autres achats", "RG": "Transports", "RH": "Services extérieurs", "RI": "Impôts et taxes",
    "RJ": "Autres charges", "XC": "Valeur ajoutée", "RK": "Charges de personnel", "XD": "Excédent brut d'exploitation",
    "RL": "Dotations aux amortissements", "XE": "Résultat d'exploitation", "RM": "Frais financiers", "XF": "Résultat financier",
    "RS": "Impôts sur le résultat", "XI": "Résultat net",
    "BB": "Stocks", "BI": "Clients", "BT": "Trésorerie actif", "CA": "Capital", "CP": "Capitaux propres", "DJ": "Fournisseurs d'exploitation",
    "DK": "Dettes fiscales et sociales", "DT": "Trésorerie passif", "BZ": "Total actif",
}
LIGNE_REF = re.compile(r"^\s*([A-Z]{2})\s+(.+?)\s+((?:[-+(]?\s*\d{1,3}(?:[ .\u00a0\u202f]\d{3})*\)?\s*)+)$")


def _nombres(s: str) -> list[float]:
    """« 1 420 000 000 1 300 000 000 » → [1420000000, 1300000000] : un nouveau nombre commence à un groupe de moins de 3 chiffres."""
    out, cur, neg = [], "", False
    for tok in re.findall(r"[-(]?\d+\)?", s.replace("\u00a0", " ").replace("\u202f", " ").replace(".", " ")):
        n = tok.strip("-()")
        if cur and len(n) == 3:
            cur += n
            continue
        if cur:
            out.append(-float(cur) if neg else float(cur))
        cur, neg = n, tok.startswith(("-", "("))
    if cur:
        out.append(-float(cur) if neg else float(cur))
    return out


def _lire_etats(lec: Lecture, nom: str, lignes: list[str]) -> int:
    vus = 0
    for ligne in lignes:
        m = LIGNE_REF.match(ligne)
        if not m or m.group(1) not in REFS or m.group(1) in lec.etats:
            continue
        nombres = _nombres(m.group(3))
        if nombres:
            lec.etats[m.group(1)] = nombres[0]
            vus += 1
    if vus:
        lec.sources.append({"fichier": nom, "type": "etats_financiers", "lignes": vus})
        lec.avertissements.append(f"{nom} : états financiers lus dans le PDF par leurs références (TA, XB, XI…) : chiffres à vérifier sur le document")
    return vus


def _feuilles_pdf(path: Path) -> tuple[list[tuple[str, list[list]]], list[str]]:
    import pdfplumber
    tableaux, texte = [], []
    with pdfplumber.open(path) as pdf:
        lignes: list[list] = []
        for page in pdf.pages[:80]:
            for t in page.extract_tables() or []:
                lignes += [list(r) for r in t if r and any(c not in (None, "") for c in r)]
            texte += (page.extract_text() or "").splitlines()
        if lignes:
            tableaux.append(("PDF", lignes))
    return tableaux, texte


# Libellés qui font penser à une dépense personnelle payée par l'entreprise (à vérifier avec le dirigeant, jamais affirmé).
PERSO = re.compile(r"\bperso\b|personnel(le)? du (gerant|dirigeant|patron)|depenses? personnelles?|(du|au) (gerant|dirigeant|patron)\b|"
                   r"domicile|villa|ecole|scolarit|famill|epouse|\benfants?\b|mariage|funerailles|obseques|deces|bapteme|anniversaire|"
                   r"\bdot\b|vacances|loisir")


def _depense_personnelle(compte: str | None, texte: str) -> bool:
    """Charge (classe 6 hors personnel) dont le libellé évoque une dépense du dirigeant ou de sa famille."""
    if compte is not None and (not compte.startswith("6") or compte.startswith("66")):
        return False
    return bool(PERSO.search(texte)) and not re.search(r"salaire|remuneration|prime|cnps|cotisation", texte)


# Fichiers de pièces (journaux de ventes, d'achats, de charges, livre de paie) : des montants sans numéros de comptes.
NATURES_PIECES = (
    ("salaires", r"salaire|livre de paie|\bpaie\b|masse salariale|bulletin"),
    ("achats", r"achat|fournisseur|approvisionnement"),
    ("charges", r"charge|depense|frais|decaissement"),
    ("ventes", r"vente|recette|client|chiffre d.?affaire|encaissement|factur"),
)
LIBELLES_PIECES = {"ventes": "fichier des ventes", "achats": "fichier des achats", "charges": "fichier des charges",
                   "salaires": "livre de paie"}
# Catégorie d'une ligne de charges (colonne « nature », « catégorie »…) -> poste du compte de résultat.
POSTES_CHARGES = (
    ("transports", r"transport|carburant|deplacement|voyage"), ("autres_achats", r"eau|electricit|fourniture|petit materiel|energie"),
    ("impots_taxes", r"impot|taxe|patente|vignette|droit"), ("personnel", r"salaire|personnel|prime"),
    ("financier", r"banque|agio|interet|frais bancaire"),
)


def _nature_pieces(titre: str, ent: list[str]) -> str | None:
    """Nature d'un fichier de pièces d'après son nom ou sa feuille, s'il a des montants et pas de colonnes débit / crédit."""
    if any(re.search(r"debit|credit", h) for h in ent):
        return None
    if _col(ent, r"\bht\b", r"ttc", r"montant", r"total", r"brut", r"salaire") is None:
        return None
    t = _norm(titre)
    return next((nat for nat, motif in NATURES_PIECES if re.search(motif, t)), None)


def _lire_pieces(lec: Lecture, nom: str, nature: str, rows: list[list], ent: list[str]) -> int:
    corps = [r for r in rows if not _est_total(r) and any(isinstance(c, (int, float)) or _num(c) is not None for c in r)]
    if not corps:
        return 0
    p = lec.pieces.setdefault(nature, {"ht": 0.0, "tva": None, "lignes": 0, "fichiers": [], "postes": {}})
    if nature == "salaires":
        jb = _col(ent, r"brut", r"salaire", r"montant", sauf=(r"net",))
        if jb is None:
            return 0
        p["ht"] += sum(_val(r, jb) for r in corps)
        for cle, motif in (("its", r"\bits\b|impot|retenue"), ("cnps", r"cnps|cotisation|social")):
            j = _col(ent, motif)
            if j is not None:
                p[cle] = (p.get(cle) or 0) + sum(_val(r, j) for r in corps)
    else:
        jh = _col(ent, r"\bht\b", r"hors tax", sauf=(r"tva", r"ttc"))
        jt = _col(ent, r"\btva\b", sauf=(r"ttc", r"taux", r"\bht\b", r"hors"))
        jttc = _col(ent, r"\bttc\b")
        jm = _col(ent, r"montant", r"total", sauf=(r"tva",)) if jh is None and jttc is None else None
        sans_num = (r"^n\b", r"^no\b", r"numero", r"^code", r"\bid\b", r"ncc", r"contact", r"telephone", r"adresse")
        jtiers = _col(ent, *{"ventes": (r"client", r"acheteur"), "achats": (r"fournisseur", r"prestataire")}.get(nature, (r"fournisseur", r"beneficiaire", r"prestataire")),
                      r"tiers", sauf=sans_num)
        jart = _col(ent, r"produit", r"article", r"designation", r"prestation", r"description", r"libelle", r"objet", r"nature",
                    r"categorie", r"rubrique", sauf=sans_num + (r"client", r"fournisseur"))
        for r in corps:
            tva = _val(r, jt) if jt is not None else None
            if jh is not None:
                ht = _val(r, jh)
            elif jttc is not None:
                ht = _val(r, jttc) - tva if tva is not None else _val(r, jttc) / 1.18
            else:
                ht = _val(r, jm)
            p["ht"] += ht
            cell = lambda j, r=r: r[j] if j is not None and j < len(r) and r[j] not in (None, "") else None  # noqa: E731
            bloc_t, bloc_a = {"ventes": ("ventes_clients", "ventes_produits"), "achats": ("achats_fournisseurs", "achats_articles")}.get(
                nature, (None, "charges_natures"))
            if bloc_t and cell(jtiers) is not None:
                lec.ajoute(bloc_t, cell(jtiers), ht)
            if cell(jart) is not None:
                lec.ajoute(bloc_a, cell(jart), ht)
            if nature == "charges":
                texte = _norm(" ".join(str(c) for c in r if isinstance(c, str)))
                if _depense_personnelle(None, texte):
                    lec.personnel(cell(jart) or cell(jtiers) or texte, ht, LIBELLES_PIECES[nature])
            if tva is not None:
                p["tva"] = (p["tva"] or 0) + tva
            if nature == "charges":
                jn = _col(ent, r"nature", r"categorie", r"rubrique", r"libelle", r"designation", r"objet")
                txt = _norm(str(r[jn])) if jn is not None and jn < len(r) and r[jn] is not None else ""
                poste = next((po for po, motif in POSTES_CHARGES if re.search(motif, txt)), "services")
                p["postes"][poste] = p["postes"].get(poste, 0.0) + ht
        if jh is None and jttc is not None and jt is None:
            lec.avertissements.append(f"{nom} : montants hors taxes déduits du TTC (TVA à 18 % supposée)")
    p["lignes"] += len(corps)
    p["fichiers"].append(nom)
    jd = _col(ent, r"^date")
    for r in corps:
        d = _date(r[jd]) if jd is not None and jd < len(r) else None
        if d:
            lec.debut = min(lec.debut or d, d)
            lec.fin = max(lec.fin or d, d)
    lec.sources.append({"fichier": nom, "type": "pieces_" + nature, "lignes": len(corps)})
    return 1


def lire(fichiers: list[tuple[str, Path]]) -> Lecture:
    """fichiers : [(nom d'origine, chemin local)] en CSV, XLSX ou PDF."""
    lec = Lecture()
    for nom, path in fichiers:
        try:
            if path.suffix.lower() == ".pdf":
                feuilles, texte = _feuilles_pdf(path)
            else:
                feuilles, texte = read_tables(path), []
        except Exception as e:  # noqa: BLE001 — un fichier illisible n'empêche pas de lire les autres
            lec.avertissements.append(f"{nom} : fichier illisible ({type(e).__name__})")
            continue
        lu = 0
        for feuille, rows in feuilles:
            rows = [r for r in rows if any(c not in (None, "") for c in r)]
            h = _entetes(rows)
            if not h:
                continue
            i, ent = h
            corps = rows[i + 1:]
            lec.annees += _annees([nom, feuille] + [c for r in rows[:i] for c in r if isinstance(c, str)])
            etiquette = nom if len(feuilles) == 1 else f"{nom} › {feuille}"
            if re.search(r"\bfne\b|facture.*normalis", _norm(nom) + " " + _norm(feuille)) and _col(ent, r"\bht\b", r"montant", r"ttc"):
                j = _col(ent, r"\bht\b", r"hors tax", sauf=(r"tva", r"ttc"))
                total = sum(_val(r, j) for r in corps if not _est_total(r)) if j is not None else None
                if total is None and (j := _col(ent, r"\bttc\b")) is not None:
                    total = sum(_val(r, j) for r in corps if not _est_total(r)) / 1.18
                if total:
                    lec.journal_fne = (lec.journal_fne or 0) + total
                    lec.sources.append({"fichier": etiquette, "type": "export_fne", "lignes": len(corps)})
                    lu += 1
                continue
            nature = _nature_pieces(nom + " " + feuille, ent)
            if nature and _col(ent, r"compte") is None:
                lu += _lire_pieces(lec, etiquette, nature, corps, ent)
                continue
            date_col = _col(ent, r"^date")
            jc = _col_compte_lignes(ent, corps)
            comptes_uniques = len({str(r[jc]) for r in corps if jc is not None and jc < len(r)})
            if date_col is not None and (jc is None or comptes_uniques < len(corps) * 0.6):
                lu += _lire_grand_livre(lec, etiquette, corps, ent)
            else:
                lu += _lire_balance(lec, etiquette, corps, ent)
        if texte and not lu:
            lu += _lire_etats(lec, nom, texte)
            lec.annees += _annees(texte[:15])
        if not lu:
            lec.avertissements.append(f"{nom} : ni balance, ni grand livre, ni états financiers, ni fichier de ventes, d'achats ou de charges reconnus "
                                    "(le nom du fichier doit dire ce qu'il contient : ventes, achats, charges, salaires)")
    if not lec.comptes and not lec.etats and not lec.pieces:
        raise AnalyseImpossible("Aucun élément reconnu. Déposez la balance, le grand livre, les états financiers SYSCOHADA, "
                                "ou les fichiers de ventes, d'achats, de charges ou de salaires (Excel ou CSV de préférence), "
                                "ou saisissez les montants à la main.")
    return lec


# --------------------------------------------------------------------------------------------- calculs
class Soldes:
    def __init__(self, comptes: dict[str, Compte]):
        self.c = comptes

    def _sel(self, ps, sauf=()):
        return [x for k, x in self.c.items() if k.startswith(tuple(ps)) and not k.startswith(tuple(sauf))]

    def clo(self, *ps, sauf=()):
        return sum(x.clo for x in self._sel(ps, sauf))

    def deb(self, *ps, sauf=()):
        return sum(x.clo for x in self._sel(ps, sauf) if x.clo > 0)

    def cre(self, *ps, sauf=()):
        return -sum(x.clo for x in self._sel(ps, sauf) if x.clo < 0)

    def md(self, *ps, sauf=()):
        return sum(x.mvt_d for x in self._sel(ps, sauf))

    def mc(self, *ps, sauf=()):
        return sum(x.mvt_c for x in self._sel(ps, sauf))

    def existe(self, *ps, sauf=()) -> bool:
        return any(abs(x.clo) + x.mvt_d + x.mvt_c > 0.5 for x in self._sel(ps, sauf))


def _r(x: float | None) -> int | None:
    return None if x is None else int(round(x))


def _ligne(code, libelle, montant, comptes, note="", estime=False) -> dict:
    return {"code": code, "libelle": libelle, "montant": _r(montant), "comptes": comptes, "note": note, "estime": estime}


def _chiffres_comptes(s: Soldes, lec: Lecture) -> tuple[list[dict], dict]:
    a_resultat = s.existe("6", "7")
    ca = -s.clo("70")
    charges = {
        "achats": s.clo("601", "602", "603"), "autres_achats": s.clo("604", "605", "608"), "transports": s.clo("61"),
        "services": s.clo("62", "63"), "impots_taxes": s.clo("64"), "autres_charges": s.clo("65"), "personnel": s.clo("66"),
        "financier": s.clo("67"), "dotations": s.clo("68", "69"), "hao": s.clo("81", "83", "85", "87"), "impot_resultat": s.clo("89"),
    }
    resultat_calcule = -s.clo("6", "7", "8") if a_resultat else None
    resultat_13 = -s.clo("13") if s.existe("13") else None
    resultat = resultat_calcule if resultat_calcule is not None else resultat_13
    capitaux = -s.clo("10", "11", "12", "13", "14") + (resultat_calcule or 0)
    v = {
        "ca": ca if s.existe("70") else None, "total_charges": sum(charges.values()) if a_resultat else None,
        "resultat": resultat, "tresorerie": s.clo("5"), "creances_clients": s.deb("41"), "dettes_fournisseurs": s.cre("40"),
        "capitaux_propres": capitaux, "capital": -s.clo("101") if s.existe("101") else -s.clo("10"),
        "dettes_fiscales": s.cre("44"), "dettes_sociales": s.cre("43"), **charges,
        "salaires": s.clo("661", "662", "663"), "charges_sociales": s.clo("664"), "penalites": s.clo("647"),
    }
    lignes = [
        _ligne("ca", "Chiffre d'affaires", v["ca"], "70"),
        _ligne("achats", "Achats de marchandises et matières (variation de stock comprise)", charges["achats"], "601, 602, 603"),
        _ligne("autres_achats", "Autres achats (fournitures, eau, électricité…)", charges["autres_achats"], "604, 605, 608"),
        _ligne("transports", "Transports", charges["transports"], "61"),
        _ligne("services", "Services extérieurs (loyer, honoraires, entretien…)", charges["services"], "62, 63"),
        _ligne("impots_taxes", "Impôts et taxes", charges["impots_taxes"], "64"),
        _ligne("autres_charges", "Autres charges", charges["autres_charges"], "65"),
        _ligne("personnel", "Charges de personnel", charges["personnel"], "66"),
        _ligne("financier", "Frais financiers", charges["financier"], "67"),
        _ligne("dotations", "Dotations aux amortissements et provisions", charges["dotations"], "68, 69"),
        _ligne("penalites", "dont pénalités et amendes fiscales", v["penalites"], "647"),
        _ligne("impot_resultat", "Impôt sur le résultat", charges["impot_resultat"], "89"),
        _ligne("total_charges", "Total des charges", v["total_charges"], "6, 81, 83, 85, 87, 89"),
        _ligne("resultat", "Résultat de l'exercice", resultat, "classes 6, 7, 8 et 13",
               "calculé : produits moins charges" if resultat_calcule is not None else "lu au compte 13", estime=resultat_calcule is not None),
        _ligne("tresorerie", "Trésorerie nette (banques et caisse, découverts déduits)", v["tresorerie"], "5"),
        _ligne("creances_clients", "Créances clients", v["creances_clients"], "41 débiteurs"),
        _ligne("dettes_fournisseurs", "Dettes fournisseurs", v["dettes_fournisseurs"], "40 créditeurs"),
        _ligne("dettes_fiscales", "Dettes envers l'État (impôts et taxes)", v["dettes_fiscales"], "44 créditeurs"),
        _ligne("dettes_sociales", "Dettes envers la CNPS et les organismes sociaux", v["dettes_sociales"], "43 créditeurs"),
        _ligne("capitaux_propres", "Capitaux propres", capitaux, "10 à 14 (+ résultat)", estime=True),
    ]
    return [x for x in lignes if x["montant"] not in (None, 0) or x["code"] in ("ca", "resultat")], v


def _chiffres_etats(e: dict) -> tuple[list[dict], dict]:
    g = lambda *refs: sum(e.get(r, 0.0) for r in refs) if any(r in e for r in refs) else None
    ca = e.get("XB") if "XB" in e else g("TA", "TB", "TC", "TD")
    v = {"ca": ca, "achats": g("RA", "RB", "RC", "RD"), "autres_achats": g("RE"), "transports": g("RG"), "services": g("RH"),
         "impots_taxes": g("RI"), "autres_charges": g("RJ"), "personnel": g("RK"), "financier": g("RM"), "dotations": g("RL"),
         "impot_resultat": g("RS"), "resultat": e.get("XI"), "tresorerie": (e["BT"] - e.get("DT", 0)) if "BT" in e else None,
         "creances_clients": e.get("BI"), "dettes_fournisseurs": e.get("DJ"), "capitaux_propres": e.get("CP"), "capital": e.get("CA"),
         "dettes_fiscales": None, "dettes_sociales": None, "dettes_fiscales_sociales": e.get("DK"), "hao": None, "total_charges": None}
    noms = [("ca", "Chiffre d'affaires", "XB"), ("achats", "Achats de marchandises et matières", "RA à RD"), ("autres_achats", "Autres achats", "RE"),
            ("transports", "Transports", "RG"), ("services", "Services extérieurs", "RH"), ("impots_taxes", "Impôts et taxes", "RI"),
            ("autres_charges", "Autres charges", "RJ"), ("personnel", "Charges de personnel", "RK"), ("financier", "Frais financiers", "RM"),
            ("dotations", "Dotations aux amortissements", "RL"), ("impot_resultat", "Impôt sur le résultat", "RS"), ("resultat", "Résultat net", "XI"),
            ("tresorerie", "Trésorerie nette", "BT − DT"), ("creances_clients", "Créances clients", "BI"), ("dettes_fournisseurs", "Fournisseurs", "DJ"),
            ("dettes_fiscales_sociales", "Dettes fiscales et sociales", "DK"), ("capitaux_propres", "Capitaux propres", "CP")]
    return [_ligne(c, lib, v[c], "état financier, ligne " + ref) for c, lib, ref in noms if v.get(c) is not None], v


def _fiscal(s: Soldes, v: dict, mouvements: bool, ctx: dict) -> tuple[list[dict], dict]:
    """Une ligne par impôt ou cotisation : estimation, comptabilisé, payé, reste dû. Les montants inconnus valent None."""
    p = budget_obligations.parametres()
    ca = v.get("ca") or 0
    salaires = s.clo("661", "662", "663")
    tva_taux = round(p["tva"]["coef"] - 1, 4)
    lignes = []
    regime = ctx.get("regime") or budget_obligations.regime_attendu(ca or None)
    estim = budget_obligations.estimer({"ca": ca or None, "regime": regime, "effectif": ctx.get("effectif") or 0,
                                        "masse_salariale": salaires or None, "resultat": v.get("resultat")}, p)
    par_code = {x["code"]: x for x in estim["lignes"]}

    def ligne(code, impot, theorique, comptabilise, paye, reste, comptes, note="", base=None, credit=None):
        lignes.append({"code": code, "impot": impot, "base": _r(base), "theorique": _r(theorique), "comptabilise": _r(comptabilise),
                       "paye": _r(paye) if mouvements else None, "reste_du": _r(reste), "credit": _r(credit) if credit else None,
                       "comptes": comptes, "note": note})

    if ca or s.existe("443", "445", "444"):
        collectee = s.mc("443") if mouvements else s.cre("443")
        deductible = s.md("445") if mouvements else s.deb("445")
        paye = s.md("4441") if s.existe("4441") else s.md("444", sauf=("4449",))
        reste = s.cre("444", sauf=("4449",)) + max(0.0, s.cre("443") - s.deb("445"))
        ligne("tva", "TVA nette (collectée moins déductible)", ca * tva_taux - deductible if ca and mouvements else None,
              collectee - deductible if mouvements else None, paye, reste, "443 collectée, 445 déductible, 444 due",
              f"Estimation : {round(tva_taux * 100)} % du chiffre d'affaires moins la TVA déductible lue ; ventes exonérées ou à l'export "
              "non déduites.", base=ca, credit=s.deb("4449"))
        lignes[-1].update(collectee=_r(collectee), deductible=_r(deductible), collectee_attendue=_r(ca * tva_taux) if ca else None)
    if salaires or s.existe("447"):
        ligne("its", "Impôts retenus sur les salaires (ITS) et autres retenues à la source", None, s.mc("447") if mouvements else None,
              s.md("447"), s.cre("447"), "447", "L'ITS se calcule salarié par salarié : seul le comptabilisé est comparé au déclaré.", base=salaires)
        if salaires:
            ligne("contributions", "Contributions employeur (contribution nationale, apprentissage, formation continue)",
                  salaires * p["contributions_employeur"]["taux"] if salaires else None, s.clo("6413", "6414", "6415"), None, None,
                  "6413, 6414, 6415", "Estimation : 2,8 % de la masse salariale brute (" + p["contributions_employeur"]["source"] + ").", base=salaires)
    if salaires or s.existe("43"):
        ligne("cnps", "CNPS et organismes sociaux (parts patronale et salariale)", None, s.mc("43") if mouvements else None,
              s.md("43"), s.cre("43"), "43, charges patronales 664",
              f"Charges patronales comptabilisées : {_r(s.clo('664')) or 0:,} F".replace(",", " ")
              + (f", soit {round(100 * s.clo('664') / salaires, 1)} % des salaires".replace(".", ",") if salaires else "")
              + ". Taux CNPS à confirmer par l'équipe sociale : pas d'estimation.", base=salaires)
    imf = par_code.get("imf") or par_code.get("tee") or par_code.get("rme")
    if s.existe("89", "441") or imf:
        ligne("benefices", "Impôt sur le résultat (BIC ou IS, minimum IMF) " + ({"TEE": "· TEE", "RME": "· RME"}.get(estim["regime"], "")),
              imf["montant"] if imf else None, s.clo("89"), s.md("441"), s.cre("441"), "89, acomptes et solde au 441",
              ("Estimation : " + imf["libelle"].lower() + ", minimum à payer, l'impôt réel peut être plus élevé (taux de l'impôt sur les bénéfices à confirmer)."
               if imf else "Taux de l'impôt sur les bénéfices à confirmer par le cabinet : pas d'estimation."), base=v.get("resultat"), credit=s.deb("441"))
    if "patente" in par_code or s.existe("6412"):
        pt = par_code.get("patente")
        ligne("patente", "Patente (chiffre d'affaires et valeur locative)", pt["montant"] if pt else None, s.clo("6412"), None, None, "6412",
              "Estimation : droit sur le chiffre d'affaires plus un tiers pour la valeur locative (loyer non connu)." if pt else "")
    if s.existe("6411"):
        ligne("foncier", "Impôt foncier", None, s.clo("6411"), None, None, "6411")
    autres = s.cre("442", "446", "448", "449")
    if autres:
        ligne("autres", "Autres impôts et taxes dus à l'État", None, None, None, autres, "442, 446, 448, 449 créditeurs")
    return lignes, {"regime": estim["regime"], "regime_lu": bool(ctx.get("regime"))}


def _mois_payes(lec: Lecture) -> list[dict]:
    """Grand livre : mois de l'exercice où un paiement a été vu (débit) sur la TVA due, les retenues sur salaires et la CNPS."""
    if not lec.mensuel or not (lec.debut and lec.fin):
        return []
    mois, d = [], date(lec.debut.year, lec.debut.month, 1)
    while d <= lec.fin and len(mois) < 24:
        mois.append(d.strftime("%Y-%m"))
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    out = []
    for code, nom, ps in (("tva", "TVA", ("4441",)), ("its", "Retenues sur salaires (ITS)", ("447",)), ("cnps", "CNPS", ("431", "432", "433"))):
        comptes = [k for k in lec.mensuel if k.startswith(ps)]
        if not comptes:
            continue
        grille = []
        for m in mois:
            paye = sum(lec.mensuel[k].get(m, [0, 0])[0] for k in comptes)
            grille.append({"mois": m, "paye": _r(paye)})
        out.append({"code": code, "impot": nom, "mois": grille, "sans_paiement": sum(1 for g in grille if not g["paye"])})
    return out


def _anomalies(s: Soldes) -> list[dict]:
    out = []
    if s.cre("57") > 0:
        out.append({"code": "caisse_crediteur", "montant": _r(s.cre("57")),
                    "titre": "Caisse créditrice", "detail": "La caisse ne peut pas être négative : dépenses sans pièce ou recettes non enregistrées."})
    if abs(s.clo("471")) > 1:
        out.append({"code": "compte_attente", "montant": _r(abs(s.clo("471"))),
                    "titre": "Compte d'attente non soldé", "detail": "Des opérations ne sont pas affectées (compte 471) : à régulariser avant la DSF."})
    return out


# --------------------------------------------------------------------------------------------- pièces et saisie à la main
# Sans balance ni grand livre, les montants lus dans les pièces (ventes, achats, charges, paie) ou saisis par le conseiller sont posés
# sur des comptes SYSCOHADA de travail : les mêmes calculs (chiffres, impôts, risques, plan) s'appliquent, et chaque montant garde
# son origine (« fichier des ventes », « saisi »). L'équilibre débit / crédit n'a pas de sens ici et n'est pas contrôlé.
CHAMPS_MONTANTS = {  # champ -> (libellé, compte de travail, sens : "d" charge ou actif, "c" produit ou dette)
    "ca": ("Chiffre d'affaires hors taxes", "701", "c"),
    "achats": ("Achats de marchandises et matières", "601", "d"),
    "autres_achats": ("Autres achats (eau, électricité, fournitures)", "605", "d"),
    "transports": ("Transports", "611", "d"),
    "services": ("Services extérieurs (loyer, honoraires, entretien…)", "622", "d"),
    "impots_taxes": ("Impôts et taxes (patente, foncier…)", "641", "d"),
    "autres_charges": ("Autres charges", "658", "d"),
    "salaires": ("Salaires bruts", "661", "d"),
    "charges_sociales": ("Charges sociales patronales", "664", "d"),
    "financier": ("Frais financiers", "671", "d"),
    "dotations": ("Dotations aux amortissements", "681", "d"),
    "tresorerie": ("Trésorerie à la clôture (banques et caisse)", "521", "d"),
    "creances_clients": ("Créances clients à la clôture", "411", "d"),
    "dettes_fournisseurs": ("Dettes fournisseurs à la clôture", "401", "c"),
    "tva_collectee": ("TVA collectée sur les ventes", None, None),
    "tva_deductible": ("TVA déductible sur les achats et charges", None, None),
}
# Impôt -> (libellé, compte de la dette, compte de la charge éventuelle). Pour chacun : {code}_du (montant de l'année), _paye, _reste.
IMPOTS_MONTANTS = {"tva": ("TVA nette de l'année", "4441", None), "its": ("ITS et retenues sur salaires", "4471", None),
                   "cnps": ("Cotisations CNPS", "4311", None), "benefices": ("Impôt sur le résultat (BIC, IS, IMF)", "4411", "891")}
CHAMPS_IMPOTS = tuple(f"{c}_{x}" for c in IMPOTS_MONTANTS for x in ("du", "paye", "reste"))
SAISIE = "saisi à la main"


def valider_montants(body) -> dict:
    """{exercice: "2025", ca: 100000000, achats: ..., tva_du: ..., tva_paye: ..., tva_reste: ...} -> montants en F (entiers)."""
    if not isinstance(body, dict):
        raise ValueError("objet attendu")
    err, out = [], {}
    an = str(body.get("exercice") or "").strip()
    if not re.fullmatch(r"20[0-9]{2}", an) or int(an) > date.today().year:
        err.append("exercice : année attendue (ex. 2025)")
    out["exercice"] = an
    for champ in (*CHAMPS_MONTANTS, *CHAMPS_IMPOTS):
        v = body.get(champ)
        if v in (None, ""):
            continue
        try:
            n = int(round(float(str(v).replace(" ", "").replace("\u202f", "").replace("\xa0", "").replace(",", "."))))
        except ValueError:
            err.append(f"{champ} : nombre attendu")
            continue
        borne = -MAX_MONTANT if champ == "tresorerie" else 0
        if not borne <= n <= MAX_MONTANT:
            err.append(f"{champ} : montant hors limites")
            continue
        out[champ] = n
    inconnus = set(body) - {"exercice", *CHAMPS_MONTANTS, *CHAMPS_IMPOTS}
    if inconnus:
        err.append("champs inconnus : " + ", ".join(sorted(inconnus))[:120])
    if len(out) < 2:
        err.append("saisissez au moins un montant, par exemple le chiffre d'affaires")
    if err:
        raise ValueError(" ; ".join(err))
    return out


def _montants_de_pieces(pieces: dict) -> tuple[dict, dict]:
    """Montants et origine de chaque montant, à partir des fichiers de pièces lus."""
    m, origine = {}, {}

    def ajoute(champ, montant, nature):
        if montant:
            m[champ] = m.get(champ, 0) + montant
            origine.setdefault(champ, LIBELLES_PIECES[nature])

    if v := pieces.get("ventes"):
        ajoute("ca", v["ht"], "ventes")
        if v.get("tva") is not None:
            ajoute("tva_collectee", v["tva"], "ventes")
    if a := pieces.get("achats"):
        ajoute("achats", a["ht"], "achats")
    if c := pieces.get("charges"):
        for poste, montant in c["postes"].items():
            ajoute("salaires" if poste == "personnel" else poste, montant, "charges")
    deductibles = [x for x in (pieces.get("achats"), pieces.get("charges")) if x and x.get("tva") is not None]
    if deductibles:
        m["tva_deductible"] = sum(x["tva"] for x in deductibles)
        origine["tva_deductible"] = ", ".join(LIBELLES_PIECES[n] for n in ("achats", "charges")
                                                 if pieces.get(n) and pieces[n].get("tva") is not None)
    if p := pieces.get("salaires"):
        ajoute("salaires", p["ht"], "salaires")
        if p.get("its"):
            ajoute("its_du", p["its"], "salaires")
        if p.get("cnps"):
            ajoute("cnps_du", p["cnps"], "salaires")
    return m, origine


def _comptes_de_montants(m: dict) -> dict[str, Compte]:
    comptes: dict[str, Compte] = {}

    def pose(compte, libelle, mvt_d=0.0, mvt_c=0.0, clo=None):
        c = comptes.setdefault(compte, Compte(libelle))
        c.mvt_d += mvt_d
        c.mvt_c += mvt_c
        c.clo += (mvt_d - mvt_c) if clo is None else clo

    for champ, (libelle, compte, sens) in CHAMPS_MONTANTS.items():
        if compte and m.get(champ) is not None:
            n = m[champ]
            pose(compte, libelle, mvt_d=n if sens == "d" else 0, mvt_c=n if sens == "c" else 0)
    if m.get("tva_collectee") is not None or m.get("tva_deductible") is not None:
        pose("4431", "TVA collectée", mvt_c=m.get("tva_collectee") or 0, clo=0)
        pose("4451", "TVA déductible", mvt_d=m.get("tva_deductible") or 0, clo=0)
    for code, (libelle, dette, charge) in IMPOTS_MONTANTS.items():
        du, paye, reste = (m.get(f"{code}_{x}") for x in ("du", "paye", "reste"))
        if du is None and paye is None and reste is None:
            continue
        if code == "tva" and du is not None and m.get("tva_collectee") is None:
            pose("4431", "TVA collectée (nette saisie)", mvt_c=du, clo=0)
        if charge and du is not None:
            pose(charge, libelle, mvt_d=du)
        mvt_c = du if du is not None and code != "tva" else (paye or 0) + (reste or 0)
        pose(dette, libelle, mvt_d=paye or 0, mvt_c=mvt_c, clo=-(reste or 0))
    return comptes


def _base_montants(m: dict, origine: dict, ctx: dict, niveau: str, lec: Lecture | None = None, annee=None) -> dict:
    """Base d'analyse à partir de montants (pièces ou saisie). origine : champ -> d'où vient le montant."""
    s = Soldes(_comptes_de_montants(m))
    chiffres, v = _chiffres_comptes(s, lec or Lecture())
    v.pop("capital", None)
    v["capitaux_propres"] = None
    for champ in ("tresorerie", "creances_clients", "dettes_fournisseurs"):  # inconnus tant qu'ils ne sont pas saisis
        if m.get(champ) is None:
            v[champ] = None
    restes = [m.get(f"{c}_reste") for c in ("tva", "its", "benefices")]
    v["dettes_fiscales"] = sum(x for x in restes if x is not None) if any(x is not None for x in restes) else None
    v["dettes_sociales"] = m.get("cnps_reste")
    fiscal, regime = _fiscal(s, v, True, ctx)
    defaut = SAISIE if niveau == "saisie" else "pièces"
    o_ch = {"personnel": origine.get("salaires") or origine.get("charges_sociales"), "total_charges": "somme des charges",
            "resultat": "chiffre d'affaires moins charges", "dettes_fiscales": "impôts restant dus", "dettes_sociales": "CNPS restant due"}
    garde = []
    for x in chiffres:
        if x["code"] == "capitaux_propres":
            continue
        if x["code"] in v and v[x["code"]] is None and x["code"] not in ("ca", "resultat"):
            continue  # montant non fourni : ni lu dans les pièces, ni saisi
        x["comptes"] = o_ch.get(x["code"]) or origine.get(x["code"]) or defaut
        garde.append(x)
    connu_tva = any(m.get(k) is not None for k in ("tva_collectee", "tva_deductible", "tva_du"))
    for x in fiscal:
        code = x["code"]
        du, paye, reste = (m.get(f"{code}_{k}") for k in ("du", "paye", "reste"))
        if code == "tva":
            if not connu_tva:
                x["comptabilise"] = None
            if m.get("tva_collectee") is None:
                x["collectee"] = x["deductible"] = None
            x["comptes"] = ", ".join(dict.fromkeys(origine.get(k) for k in ("tva_collectee", "tva_deductible", "tva_du") if origine.get(k))) or defaut
        elif code in IMPOTS_MONTANTS:
            if du is None and paye is None and reste is None:
                x["comptabilise"] = None
            x["comptes"] = origine.get(f"{code}_du") or defaut
        else:
            x["comptabilise"] = None  # le détail par impôt (patente, contributions…) n'est pas connu sans comptes
            x["comptes"] = origine.get("impots_taxes") or defaut
        if paye is None:
            x["paye"] = None
        if reste is None and code in IMPOTS_MONTANTS:
            x["reste_du"] = None
        if code in IMPOTS_MONTANTS and du is not None and code != "tva":
            x["note"] = (x.get("note") or "") + " Montant de l'année : " + ("saisi." if niveau == "saisie" else "lu dans le livre de paie.")
    ca = v.get("ca")
    fne = {"ca_ht": _r(ca), "ca_ttc": _r(ca * budget_obligations.parametres()["tva"]["coef"]) if ca else None,
           "charges_concernees": _r(sum(v.get(k) or 0 for k in ("achats", "autres_achats", "transports", "services"))) or None,
           "tva_deductible": next((x.get("deductible") for x in fiscal if x["code"] == "tva"), None),
           "journal_fne_ht": _r(lec.journal_fne) if lec else None}
    lec = lec or Lecture()
    annee = annee or ((lec.fin or lec.debut).year if (lec.fin or lec.debut) else max(lec.annees) if lec.annees else None)
    av = list(lec.avertissements)
    av.append("analyse sans balance ni grand livre : montants " + ("saisis à la main" if niveau == "saisie" else "lus dans les pièces déposées")
              + ", à confirmer par la comptabilité")
    return {
        "version": VERSION, "niveau": niveau, "mouvements": True,
        "exercice": {"debut": lec.debut.isoformat() if lec.debut else None, "fin": lec.fin.isoformat() if lec.fin else None, "annee": annee},
        "sources": lec.sources or [{"fichier": "Montants saisis par le conseiller", "type": "saisie"}],
        "avertissements": av[:30], "equilibre": None,
        "chiffres": garde, "valeurs": {k: _r(x) for k, x in v.items() if isinstance(x, (int, float))},
        "fiscal": fiscal, "regime": regime, "mois_payes": [], "fne": fne, "anomalies": [], "nb_comptes": 0,
        "montants": m if niveau == "saisie" else None, "pieces": _resume_pieces(lec.pieces),
        **dict(zip(("detail", "perso"), _detail(lec), strict=True)),
    }


def _resume_pieces(pieces: dict) -> dict | None:
    if not pieces:
        return None
    return {n: {"ht": _r(p["ht"]), "tva": _r(p["tva"]) if p.get("tva") is not None else None, "lignes": p["lignes"],
                "fichiers": p["fichiers"][:10], "libelle": LIBELLES_PIECES[n]} for n, p in pieces.items()}


# --------------------------------------------------------------------------------------------- détail : d'où vient l'argent, où il va
DETAIL = (  # code, titre, ce que mesure la part
    ("ventes_produits", "Ce qui rapporte le plus", "des ventes"),
    ("ventes_clients", "Les clients qui achètent le plus", "des ventes"),
    ("depenses", "Où part l'argent : les plus grosses dépenses", "des dépenses"),
    ("achats_articles", "Ce que l'entreprise achète le plus", "des achats"),
    ("achats_fournisseurs", "Les fournisseurs principaux", "des achats"),
)
LIBELLES_POSTES = {"services": "Services extérieurs (loyer, honoraires, entretien…)", "transports": "Transports et carburant",
                   "autres_achats": "Eau, électricité, fournitures", "impots_taxes": "Impôts et taxes", "personnel": "Personnel",
                   "financier": "Frais bancaires et financiers"}


def _top(groupes: list[tuple[str, float]], n: int = 5) -> dict | None:
    items = sorted(((lib, m) for lib, m in groupes if m > 0.5), key=lambda t: -t[1])
    total = sum(m for _, m in items)
    if not items or total <= 0:
        return None
    part = lambda m: round(100 * m / total, 1)  # noqa: E731
    lignes = [{"libelle": lib, "montant": _r(m), "part": part(m)} for lib, m in items[:n]]
    if len(items) > n:
        reste = sum(m for _, m in items[n:])
        lignes.append({"libelle": f"Autres ({len(items) - n})", "montant": _r(reste), "part": part(reste), "autres": True})
    return {"total": _r(total), "nb": len(items), "lignes": lignes}


def _detail(lec: Lecture) -> tuple[list[dict], dict | None]:
    """Répartition des ventes, des dépenses et des achats (clients, produits, fournisseurs, postes), et dépenses qui semblent personnelles.
    Pour chaque bloc, la source la plus détaillée l'emporte : comptes de la balance ou du grand livre, ou fichiers de pièces."""
    cands: dict[str, list[tuple[dict, str]]] = defaultdict(list)

    def ajoute(code, groupes, source):
        if (t := _top(groupes)) is not None:
            cands[code].append((t, source))

    feuilles = _feuilles(lec.comptes) if lec.comptes else {}
    net = (lambda c: c.mvt_d - c.mvt_c) if lec.mouvements else (lambda c: c.clo)
    lib = lambda k, c: c.libelle or f"Compte {k}"  # noqa: E731
    if feuilles:
        ajoute("ventes_produits", [(lib(k, c), -net(c)) for k, c in feuilles.items() if k.startswith("70")], "comptes de ventes (70)")
        ajoute("depenses", [(lib(k, c), net(c)) for k, c in feuilles.items() if k.startswith("6") and not k.startswith("603")],
               "comptes de charges (classe 6)")
        if lec.mouvements:
            for code, pref, sens, source in (("ventes_clients", "411", "d", "comptes clients (411), TTC"),
                                             ("achats_fournisseurs", "401", "c", "comptes fournisseurs (401), TTC")):
                g = [(lib(k, c), c.mvt_d if sens == "d" else c.mvt_c) for k, c in feuilles.items() if k.startswith(pref) and c.libelle]
                if len(g) >= 2:
                    ajoute(code, g, source)
        for k, c in feuilles.items():
            if _depense_personnelle(k, _norm(c.libelle)) and net(c) > 0:
                lec.personnel(c.libelle, net(c), "balance")
    for code in ("ventes_clients", "ventes_produits", "achats_fournisseurs", "achats_articles"):
        if code in lec.detail:
            nature = "ventes" if code.startswith("ventes") else "achats"
            ajoute(code, [tuple(x) for x in lec.detail[code].values()], LIBELLES_PIECES[nature])
    p = lec.pieces
    if p:
        g = [tuple(x) for x in lec.detail.get("charges_natures", {}).values()]
        if not g and p.get("charges"):
            g = [(LIBELLES_POSTES.get(k, k), m) for k, m in p["charges"]["postes"].items()]
        if p.get("achats"):
            g.append(("Achats de marchandises", p["achats"]["ht"]))
        if p.get("salaires"):
            g.append(("Salaires bruts", p["salaires"]["ht"]))
        if len(g) >= 2:
            ajoute("depenses", g, "fichiers d'achats, de charges et de paie")
    blocs = []
    for code, titre, mesure in DETAIL:
        if cands.get(code):
            t, source = max(cands[code], key=lambda x: x[0]["nb"])
            blocs.append({"code": code, "titre": titre, "mesure": mesure, "source": source, **t})
    perso = None
    if lec.perso:
        items = sorted(lec.perso.values(), key=lambda x: -x[1])
        perso = {"total": _r(sum(x[1] for x in items)), "nb": len(items),
                 "lignes": [{"libelle": x[0], "montant": _r(x[1]), "source": x[2]} for x in items[:5]]}
    return blocs, perso


def analyser_montants(montants: dict, contexte: dict | None = None) -> dict:
    """Base d'analyse à partir des montants saisis à la main (valider_montants)."""
    m = {k: x for k, x in montants.items() if k != "exercice"}
    return _base_montants(m, {k: SAISIE for k in m}, contexte or {}, "saisie", annee=int(montants["exercice"]))


def analyser(fichiers: list[tuple[str, Path]], contexte: dict | None = None) -> dict:
    """Base figée de l'analyse (enregistrée telle quelle). contexte : {regime, effectif} de la fiche portefeuille."""
    ctx = contexte or {}
    lec = lire(fichiers)
    if not lec.comptes and not lec.etats:
        m, origine = _montants_de_pieces(lec.pieces)
        return _base_montants(m, origine, ctx, "pieces", lec)
    s = Soldes(lec.comptes)
    if lec.comptes:
        chiffres, v = _chiffres_comptes(s, lec)
        v.update(caisse=s.clo("57"), banque=s.clo("52"), stocks=s.clo("3"), fonds_commercial=s.clo("215", "216"),
                 associes_debiteurs=s.deb("46"))
        fiscal, regime = _fiscal(s, v, lec.mouvements, ctx)
        ecart = s.clo("1", "2", "3", "4", "5", "6", "7", "8")
        equilibre = {"ecart": _r(ecart), "ok": abs(ecart) <= max(1000.0, sum(abs(x.clo) for x in lec.comptes.values()) * 1e-4)}
        niveau = "grand_livre" if any(x["type"] == "grand_livre" for x in lec.sources) else "balance"
        anomalies = _anomalies(s)
        if not s.existe("6", "7"):
            lec.avertissements.append("aucun compte de charges ni de produits (classes 6 et 7) : balance après clôture ? Le résultat est lu au compte 13")
    else:
        chiffres, v = _chiffres_etats(lec.etats)
        fiscal, regime = [], {"regime": budget_obligations.regime_attendu(v.get("ca")), "regime_lu": False}
        equilibre, niveau, anomalies = None, "etats_financiers", []
        lec.avertissements.append("états financiers seuls : le détail des impôts (TVA, ITS, CNPS, payé et reste dû) demande la balance ou le grand livre")
    ca = v.get("ca")
    fne = {"ca_ht": _r(ca), "ca_ttc": _r(ca * budget_obligations.parametres()["tva"]["coef"]) if ca else None,
           "charges_concernees": _r(v.get("achats", 0) + v.get("autres_achats", 0) + v.get("transports", 0) + v.get("services", 0))
           if lec.comptes else None,
           "tva_deductible": next((x.get("deductible") for x in fiscal if x["code"] == "tva"), None),
           "journal_fne_ht": _r(lec.journal_fne)}
    annee = (lec.fin or lec.debut).year if (lec.fin or lec.debut) else max(lec.annees) if lec.annees else None
    return {
        "version": VERSION, "niveau": niveau, "mouvements": lec.mouvements,
        "exercice": {"debut": lec.debut.isoformat() if lec.debut else None, "fin": lec.fin.isoformat() if lec.fin else None,
                     "annee": annee},
        "sources": lec.sources, "avertissements": lec.avertissements[:30], "equilibre": equilibre,
        "chiffres": chiffres, "valeurs": {k: _r(x) for k, x in v.items() if isinstance(x, (int, float))},
        "fiscal": fiscal, "regime": regime, "mois_payes": _mois_payes(lec), "fne": fne, "anomalies": anomalies,
        "nb_comptes": len(lec.comptes), "pieces": _resume_pieces(lec.pieces),
        **dict(zip(("detail", "perso"), _detail(lec), strict=True)),
    }


# --------------------------------------------------------------------------------------------- saisies du conseiller
CODES_DECLARES = ("tva", "its", "contributions", "cnps", "benefices", "patente", "foncier", "autres")


def valider_saisies(body) -> dict:
    """{declare: {code: montant|null}, suivi: {etape: statut}, fne_ca: montant|null, ventes_exonerees: bool, exercice: "2025"}"""
    if not isinstance(body, dict):
        raise ValueError("objet attendu")
    err, out = [], {}

    def montant(v, champ):
        if v in (None, ""):
            return None
        try:
            n = int(round(float(str(v).replace(" ", "").replace("\u202f", "").replace(",", "."))))
        except ValueError:
            err.append(f"{champ} : nombre attendu")
            return None
        if not 0 <= n <= MAX_MONTANT:
            err.append(f"{champ} : montant hors limites")
            return None
        return n

    for k, v in body.items():
        if k == "declare":
            if not isinstance(v, dict):
                err.append("declare : objet attendu")
                continue
            out["declare"] = {}
            for code, m in v.items():
                if code not in CODES_DECLARES:
                    err.append(f"declare.{code} : impôt inconnu")
                else:
                    out["declare"][code] = montant(m, f"declare.{code}")
        elif k == "suivi":
            if not isinstance(v, dict):
                err.append("suivi : objet attendu")
                continue
            out["suivi"] = {}
            for etape, st in v.items():
                if not isinstance(etape, str) or not re.fullmatch(r"[a-z_]{2,40}", etape) or st not in STATUTS_ETAPE:
                    err.append(f"suivi.{str(etape)[:40]} : statut parmi {', '.join(STATUTS_ETAPE)}")
                else:
                    out["suivi"][etape] = st
        elif k == "fne_ca":
            out["fne_ca"] = montant(v, "fne_ca")
        elif k == "ventes_exonerees":
            if not isinstance(v, bool):
                err.append("ventes_exonerees : true ou false")
            else:
                out["ventes_exonerees"] = v
        elif k == "note":
            if v is not None and (not isinstance(v, str) or len(v) > 2000):
                err.append("note : texte de 2000 caractères au plus")
            else:
                out["note"] = (v or "").strip() or None
        else:
            err.append(f"{str(k)[:40]} : champ inconnu")
    if err:
        raise ValueError("; ".join(err))
    return out


def fusion_saisies(anciennes: dict, nouvelles: dict) -> dict:
    out = {**(anciennes or {})}
    for k, v in nouvelles.items():
        out[k] = {**(out.get(k) or {}), **v} if k in ("declare", "suivi") else v
    return out


# --------------------------------------------------------------------------------------------- vue : écarts, risques, plan
def _f(n) -> str:
    return f"{int(round(n)):,}".replace(",", " ") + " F"


def _statut_declaration(compta, declare) -> tuple[str, int | None]:
    if declare is None or compta is None:
        return "a_verifier", None
    ecart = compta - declare
    if abs(ecart) <= max(TOLERANCE_ABS, abs(compta) * TOLERANCE_PCT):
        return "conforme", ecart
    return ("sous_declare" if ecart > 0 else "sur_declare"), ecart


def vue(base: dict, saisies: dict | None = None) -> dict:
    sa = saisies or {}
    declare = sa.get("declare") or {}
    v = base.get("valeurs") or {}
    ca = v.get("ca") or 0
    exonere = bool(sa.get("ventes_exonerees"))
    fiscal, risques = [], []

    def risque(niveau, code, titre, detail, montant=None):
        risques.append({"niveau": niveau, "code": code, "titre": titre, "detail": detail, "montant": _r(montant)})

    for x in base.get("fiscal") or []:
        x = dict(x)
        compta = x["comptabilise"]
        statut, ecart = _statut_declaration(compta, declare.get(x["code"]))
        x.update(declare=declare.get(x["code"]), ecart_declare=ecart, statut=statut,
                 non_declare=ecart if statut == "sous_declare" else 0 if statut in ("conforme", "sur_declare") else None)
        if x["theorique"] and compta is not None and x["code"] in ("contributions", "benefices", "patente") and compta < 0.9 * x["theorique"]:
            x["sous_estime"] = x["theorique"] - compta
        fiscal.append(x)
        nom = x["impot"].split(" (")[0]
        if statut == "sous_declare":
            risque("eleve", f"non_declare_{x['code']}", f"{nom} : montant non déclaré",
                   f"Comptabilisé {_f(compta)}, déclaré {_f(x['declare'])} : {_f(ecart)} à régulariser par une déclaration rectificative.", ecart)
        if x["reste_du"] and compta:
            mois = 12 * x["reste_du"] / compta if compta > 0 else 0
            if mois > 2:
                risque("eleve" if mois > 4 else "moyen", f"reste_{x['code']}", f"{nom} : impayé à la clôture",
                       f"{_f(x['reste_du'])} restaient dus, soit environ {round(mois)} mois d'échéances : retard de paiement probable, "
                       "pénalités et majorations à prévoir.", x["reste_du"])
        elif x["reste_du"] and not compta:
            risque("moyen", f"reste_{x['code']}", f"{nom} : dette à la clôture", f"{_f(x['reste_du'])} restaient dus à la clôture.", x["reste_du"])
        if x.get("sous_estime"):
            risque("moyen", f"estime_{x['code']}", f"{nom} : comptabilisé inférieur à l'estimation",
                   f"Comptabilisé {_f(compta)} pour une estimation de {_f(x['theorique'])} : charge oubliée ou minimum légal non payé, à vérifier.",
                   x["sous_estime"])
        att = x.get("collectee_attendue")
        if x["code"] == "tva" and att and base.get("mouvements") and x.get("collectee") is not None and not exonere and x["collectee"] < 0.9 * att:
            risque("moyen", "tva_collectee", "TVA collectée inférieure à 18 % du chiffre d'affaires",
                   f"{_f(x['collectee'])} collectés pour {_f(att)} attendus : ventes exonérées ou à l'export à justifier, "
                   "sinon TVA non facturée ou non comptabilisée.", att - x["collectee"])
        if x.get("credit"):
            risque("faible", f"credit_{x['code']}", f"{nom} : crédit en faveur de l'entreprise",
                   f"{_f(x['credit'])} à récupérer (remboursement ou imputation sur les prochaines échéances).", x["credit"])

    cnps = next((x for x in fiscal if x["code"] == "cnps"), None)
    cnps_vue = (v.get("charges_sociales") or 0) > 0 or bool(cnps and (cnps["comptabilise"] or cnps["paye"] or cnps["reste_du"]))
    if (v.get("salaires") or 0) > 0 and not cnps_vue:
        if base.get("niveau") in ("pieces", "saisie"):
            risque("moyen", "cnps_a_verifier", "Salaires sans montant CNPS", "Des salaires figurent dans les éléments analysés, mais aucune "
                   "cotisation CNPS : à vérifier sur e-CNPS.", v["salaires"])
        else:
            risque("eleve", "cnps_absente", "Salaires sans cotisations CNPS", "Des salaires sont comptabilisés sans aucune charge sociale : "
                   "salariés non déclarés ou cotisations non enregistrées.", v["salaires"])
    if (v.get("penalites") or 0) > 0:
        risque("eleve", "penalites", "Pénalités fiscales déjà payées",
               f"{_f(v['penalites'])} de pénalités et amendes comptabilisées (647) : l'administration a déjà sanctionné des retards.", v["penalites"])

    pv = ((base.get("pieces") or {}).get("ventes") or {}).get("ht")
    if pv is not None and ca and base.get("niveau") not in ("pieces", "saisie") and abs(ca - pv) > max(TOLERANCE_ABS, TOLERANCE_PCT * ca):
        risque("eleve" if pv > ca else "moyen", "ventes_pieces", "Ventes du fichier différentes du chiffre d'affaires comptabilisé",
               f"Le fichier des ventes totalise {_f(pv)} hors taxes, la comptabilité {_f(ca)} : "
               + ("des ventes ne sont pas comptabilisées." if pv > ca else "pièces manquantes ou ventes comptabilisées sans facture."),
               abs(ca - pv))
    for a in base.get("anomalies") or []:
        risque("eleve" if a["code"] == "caisse_crediteur" else "moyen", a["code"], a["titre"], a["detail"], a["montant"])
    eq = base.get("equilibre")
    if eq and not eq["ok"]:
        risque("eleve", "balance_desequilibree", "Balance déséquilibrée",
               f"Écart de {_f(abs(eq['ecart']))} entre débits et crédits : balance incomplète ou mal exportée, analyse à confirmer.", abs(eq["ecart"]))
    if v.get("resultat") is not None and v["resultat"] < 0:
        risque("moyen", "deficit", "Exercice déficitaire", f"Perte de {_f(-v['resultat'])}.", -v["resultat"])
    cp, capital = v.get("capitaux_propres"), v.get("capital")
    if cp is not None and capital and capital > 0 and cp < capital / 2:
        risque("eleve", "capitaux_propres", "Capitaux propres inférieurs à la moitié du capital",
               "Les associés doivent décider de la poursuite de l'activité et la régularisation suivre dans les délais (OHADA) : à vérifier.", capital / 2 - cp)
    if ca and v.get("creances_clients"):
        jours = round(360 * v["creances_clients"] / (ca * (1 if exonere else 1.18)))
        if jours > 90:
            risque("moyen", "clients", "Clients qui paient tard", f"Environ {jours} jours de ventes restent à encaisser.", v["creances_clients"])
    if v.get("tresorerie") is not None and v["tresorerie"] < 0:
        risque("moyen", "tresorerie", "Trésorerie négative", f"Découvert net de {_f(-v['tresorerie'])} à la clôture.", -v["tresorerie"])
    for g in base.get("mois_payes") or []:
        if g["sans_paiement"] >= 2:
            sans = [m["mois"] for m in g["mois"] if not m["paye"]]
            risque("moyen", f"mois_{g['code']}", f"{g['impot']} : {g['sans_paiement']} mois sans paiement",
                   "Aucun paiement vu dans le grand livre pour " + ", ".join(sans[:6]) + ("…" if len(sans) > 6 else "") + ".")

    fne = dict(base.get("fne") or {})
    fne_ca = sa.get("fne_ca") if sa.get("fne_ca") is not None else fne.get("journal_fne_ht")
    fne["ca_fne"] = fne_ca
    if ca and fne_ca is not None:
        fne["ecart"] = _r(ca - fne_ca)
        fne["couverture_pct"] = round(100 * fne_ca / ca, 1)
        fne["statut"] = "conforme" if fne["couverture_pct"] >= 98 else "ecart"
        if fne["statut"] == "ecart":
            risque("eleve", "fne_ventes", "Ventes non couvertes par des FNE",
                   f"{_f(ca - fne_ca)} de chiffre d'affaires sans facture normalisée ({str(fne['couverture_pct']).replace('.', ',')} % couverts).", ca - fne_ca)
    elif ca:
        fne["statut"] = "a_verifier"
        risque("moyen", "fne_a_verifier", "FNE à vérifier", "Comparer le chiffre d'affaires aux factures émises sur la plateforme FNE "
               "(export de la plateforme, ou montant saisi ici) et demander des FNE aux fournisseurs : sans elles, charges et TVA déductible "
               "peuvent être rejetées en cas de contrôle.", fne.get("charges_concernees"))

    perso = base.get("perso") or {}
    if perso.get("total"):
        risque("moyen", "depenses_personnelles", "Dépenses qui semblent personnelles",
               f"{_f(perso['total'])} de dépenses dont le libellé évoque le dirigeant ou sa famille (" +
               ", ".join(f"« {x['libelle']} »" for x in perso["lignes"][:2]) + ") : à justifier, sinon non déductibles.", perso["total"])
    if (v.get("associes_debiteurs") or 0) > 0:
        risque("moyen", "associes_debiteurs", "Associés débiteurs envers l'entreprise",
               f"{_f(v['associes_debiteurs'])} sortis de l'entreprise au profit des associés (compte 46 débiteur).", v["associes_debiteurs"])

    ordre = {"eleve": 0, "moyen": 1, "faible": 2}
    risques.sort(key=lambda r: (ordre[r["niveau"]], -(r["montant"] or 0)))
    reste_total = sum(x["reste_du"] or 0 for x in fiscal)
    plan = _plan(base, fiscal, risques, fne, sa.get("suivi") or {}, declare, reste_total, v)
    conseils = _conseils(base, v, ca, exonere)
    nb = {n: sum(1 for r in risques if r["niveau"] == n) for n in ordre}
    return {**base, "fiscal": fiscal, "fne": fne, "risques": risques, "plan": plan, "conseils": conseils, "saisies": sa,
            "kpi": {"ca": _r(ca) if ca else None, "charges": v.get("total_charges"), "resultat": v.get("resultat"),
                    "reste_du_etat": _r(reste_total) if any(x["reste_du"] is not None for x in fiscal) else None, "non_declare": _r(sum(x["non_declare"] or 0 for x in fiscal)),
                    "risques_eleves": nb["eleve"], "risques_moyens": nb["moyen"],
                    "declarations_a_verifier": sum(1 for x in fiscal if x["statut"] == "a_verifier")},
            "chiffres_fiche": chiffres_fiche(base, fne_ca)}


def _pc(x: float) -> str:
    return str(round(x, 1)).replace(".", ",").removesuffix(",0") + " %"


def _conseils(base: dict, v: dict, ca: float, exonere: bool) -> list[dict]:
    """Conseils pour faire avancer l'entreprise, tirés des chiffres analysés (du plus important au moins important).
    Chaque conseil cite le chiffre qui le justifie ; les deux conseils de fond (argent personnel, fonds de commerce) sont toujours donnés."""
    out: list[tuple[int, dict]] = []

    def conseil(rang, code, titre, detail):
        out.append((rang, {"code": code, "titre": titre, "detail": detail}))

    blocs = {b["code"]: b for b in base.get("detail") or []}

    def tete(code, sauf=None):
        """Première ligne d'un bloc de détail (hors « Autres » et hors libellés génériques)."""
        return next((x for x in (blocs.get(code) or {}).get("lignes", []) if not x.get("autres")
                     and not (sauf and re.search(sauf, _norm(x["libelle"])))), None)
    generique = r"comptant|divers|passage|ordinaire|^clients?$|^fournisseurs?$"
    perso, ad = base.get("perso") or {}, v.get("associes_debiteurs") or 0
    separer = ("Ouvrir un compte bancaire personnel distinct de celui de l'entreprise, se verser chaque mois une rémunération fixe "
               "décidée à l'avance, et payer toute dépense personnelle depuis le compte personnel.")
    if perso.get("total") or ad > 0:
        faits = []
        if perso.get("total"):
            faits.append(f"{_f(perso['total'])} de dépenses semblent personnelles (" + ", ".join(f"« {x['libelle']} »" for x in perso["lignes"][:2]) + ")")
        if ad > 0:
            faits.append(f"les associés doivent {_f(ad)} à l'entreprise")
        conseil(0, "separer_tresorerie", "Séparer l'argent de l'entreprise et l'argent personnel",
                "Dans les comptes, " + " et ".join(faits) + ". " + separer + " Ces dépenses ne sont pas déductibles et vident la trésorerie.")
    else:
        conseil(8, "separer_tresorerie", "Garder séparés l'argent de l'entreprise et l'argent personnel",
                ("Aucune dépense personnelle n'apparaît dans les éléments analysés. Pour que cela dure : " + separer[0].lower() + separer[1:])
                if base else separer)
    res = v.get("resultat")
    if res is not None and res < 0:
        d = tete("depenses", r"achat|marchandise")
        conseil(1, "equilibre", "Revenir à l'équilibre",
                f"L'exercice se termine sur une perte de {_f(-res)} : il faut autant de marge en plus ou de dépenses en moins"
                + (f", en commençant par les {_f(perso['total'])} de dépenses qui semblent personnelles." if perso.get("total")
                   else f", en commençant par « {d['libelle']} », le premier poste de dépenses." if d else "."))
    charges_hors_achats = (v.get("total_charges") or 0) - (v.get("achats") or 0)
    treso = v.get("tresorerie")
    if treso is not None and charges_hors_achats > 0:
        mois = treso / (charges_hors_achats / 12)
        if mois < 1:
            m = charges_hors_achats / 12
            conseil(2, "reserve", "Constituer une réserve de trésorerie",
                    ("La trésorerie est négative à la clôture" if treso < 0 else f"La trésorerie couvre moins d'un mois de charges hors achats ({_f(treso)})")
                    + f". Mettre de côté chaque mois une part des encaissements jusqu'à couvrir 2 à 3 mois de charges ({_f(2 * m)} à {_f(3 * m)}), "
                    "pour payer salaires et impôts à l'heure.")
    caisse, banque = v.get("caisse") or 0, v.get("banque") or 0
    if caisse > 1_000_000 and caisse > banque:
        conseil(3, "banque", "Déposer les recettes en banque",
                f"{_f(caisse)} sont gardés en caisse contre {_f(max(banque, 0))} en banque. Déposer les encaissements chaque semaine : "
                "l'argent est en sécurité, chaque paiement laisse une trace, et la banque connaît l'entreprise pour un futur crédit.")
    achats = v.get("achats") or 0
    if ca and achats > 0:
        taux = 100 * (ca - achats) / ca
        if taux < 25:
            conseil(3, "marge", "Revoir les prix de vente et d'achat",
                    f"Après les achats de marchandises, il reste {_pc(taux)} du chiffre d'affaires pour payer toutes les autres charges. "
                    "Calculer la marge de chaque produit, relever les prix trop bas et renégocier les achats.")
    c = tete("ventes_clients", generique)
    if c and c["part"] >= 30:
        conseil(4, "clients", f"Moins dépendre de {c['libelle']}",
                f"{c['libelle']} représente {_pc(c['part'])} des ventes : si ce client s'en va ou paie en retard, toute l'activité en souffre. "
                "Chercher de nouveaux clients et fixer avec celui-ci des conditions de paiement écrites.")
    f = tete("achats_fournisseurs", generique)
    if f and f["part"] >= 40:
        conseil(5, "fournisseurs", "Avoir un deuxième fournisseur",
                f"{f['libelle']} fournit {_pc(f['part'])} des achats : demander des devis à un autre fournisseur et négocier prix et délais de paiement.")
    pr = tete("ventes_produits")
    if pr and blocs["ventes_produits"]["nb"] >= 2:
        conseil(5, "produit_phare", "Miser sur ce qui rapporte le plus",
                f"« {pr['libelle']} » apporte {_pc(pr['part'])} des ventes : le mettre en avant, ne jamais le laisser en rupture "
                "et vérifier qu'il dégage une bonne marge.")
    d = tete("depenses", r"achat|marchandise|salaire|remuneration|personnel|social|cnps|impot|taxe|patente|dotation|amortissement")
    if d:
        conseil(6, "depense_principale", f"Maîtriser le premier poste de dépenses : {d['libelle']}",
                f"{_f(d['montant'])}, soit {_pc(d['part'])} des dépenses. Vérifier chaque facture, renégocier le contrat "
                "ou comparer avec d'autres offres, et fixer un budget mensuel pour ce poste.")
    if ca and v.get("creances_clients"):
        jours = round(360 * v["creances_clients"] / (ca * (1 if exonere else 1.18)))
        if jours > 60:
            conseil(6, "encaisser", "Encaisser plus vite", f"Les clients mettent environ {jours} jours à payer : facturer dès la livraison, "
                    "demander un acompte sur les grosses commandes et relancer chaque semaine.")
    fonds = "Le stock, la clientèle, le matériel et le local font tourner l'entreprise : ne pas les vendre, les mettre en gage ou les prélever " \
            "pour couvrir une dépense personnelle ou une dette sans en parler au cabinet."
    extra = "".join(t for t in (f" Stock à la clôture : {_f(v['stocks'])}." if (v.get("stocks") or 0) > 0 else "",
                                f" Fonds commercial au bilan : {_f(v['fonds_commercial'])}." if (v.get("fonds_commercial") or 0) > 0 else ""))
    conseil(7, "fonds_de_commerce", "Ne pas toucher au fonds de commerce", fonds + extra)
    out.sort(key=lambda t: t[0])
    return [c for _, c in out[:8]]


def _plan(base, fiscal, risques, fne, suivi, declare, reste_total, v) -> list[dict]:
    codes = {r["code"] for r in risques}
    tresorerie = v.get("tresorerie")
    etapes = []

    def etape(code, titre, detail, auto, appli=None):
        etapes.append({"code": code, "titre": titre, "detail": detail, "appli": appli, "auto": auto, "statut": suivi.get(code, auto)})

    tous = fiscal and all(declare.get(x["code"]) is not None for x in fiscal if x["comptabilise"] is not None)
    etape("portail", "Relever ce qui a été déclaré et payé",
          "Sur le portail e-impôts et sur e-CNPS, noter pour l'exercice les montants déclarés et payés de chaque impôt, puis les saisir ici.",
          "fait" if tous else "a_faire", "ComptaFlow")
    if any(x["statut"] in ("sous_declare", "a_verifier") for x in fiscal):
        etape("declarations", "Déposer les déclarations manquantes ou rectificatives",
              "Déposer à temps même sans pouvoir payer tout de suite : l'absence de déclaration est sanctionnée en plus du retard de paiement "
              "(règles et taux à confirmer par le cabinet pour chaque impôt).",
              "a_faire" if any(x["statut"] == "sous_declare" for x in fiscal) else "a_verifier", "ComptaFlow")
    retenues = sum(x["reste_du"] or 0 for x in fiscal if x["code"] in ("tva", "its", "cnps"))
    if retenues:
        etape("retenues", "Payer d'abord la TVA encaissée et les retenues sur salaires",
              f"{_f(retenues)} dus : TVA facturée aux clients, ITS et part salariale CNPS sont des sommes encaissées pour le compte de l'État "
              "et de la CNPS, à régler en priorité.", "a_faire", "RH Flow")
    if reste_total and (tresorerie is None or tresorerie < reste_total or any(r["niveau"] == "eleve" for r in risques)):
        etape("echeancier", "Demander un échéancier de paiement",
              f"{_f(reste_total)} restent dus" + (f" pour {_f(max(tresorerie, 0))} de trésorerie" if tresorerie is not None else "")
              + " : écrire au centre des impôts et à la CNPS avec un plan de trésorerie, avant toute relance ou mise en demeure.", "a_faire", "TaskFlow")
    if v.get("penalites") or any(c.startswith(("non_declare", "reste_")) for c in codes):
        etape("penalites", "Demander la remise des pénalités", "Une fois le principal réglé, demander par écrit la remise gracieuse "
              "des pénalités et majorations.", "a_faire", "TaskFlow")
    if any(c.startswith("credit_") for c in codes):
        etape("credit", "Récupérer les crédits d'impôt", "Demander le remboursement du crédit de TVA ou l'imputer sur les échéances suivantes, "
              "et imputer l'excédent d'acomptes.", "a_faire", "ComptaFlow")
    if "clients" in codes:
        etape("clients", "Relancer les clients en retard", "Encaisser les créances anciennes pour financer les échéances fiscales.", "a_faire", "SellFlow")
    if v.get("ca"):
        etape("fne", "Mettre toutes les ventes et les achats en FNE",
              "Facturer chaque vente par la FNE et exiger une FNE de chaque fournisseur.",
              "fait" if fne.get("statut") == "conforme" else "a_faire" if fne.get("statut") == "ecart" else "a_verifier", "SellFlow")
    if codes & {"caisse_crediteur", "compte_attente", "balance_desequilibree"}:
        etape("ecritures", "Corriger les anomalies comptables", "Caisse, compte d'attente, équilibre de la balance : corriger avant la DSF.",
              "a_faire", "ComptaFlow")
    etape("dsf", "Vérifier la DSF et le dépôt au greffe", "États financiers de l'exercice déposés à la DGI (DSF) et au greffe, "
          "DISA déposée à la CNPS.", "a_verifier", "LegalFlow")
    etape("suivi", "Suivre les échéances chaque mois", "Calendrier des déclarations et des paiements partagé avec le cabinet.", "a_faire", "TaskFlow")
    for i, e in enumerate(etapes, 1):
        e["ordre"] = i
    return etapes


def chiffres_fiche(base: dict, fne_ca=None) -> dict:
    """Chiffres au format de la fiche portefeuille (portefeuille.MONTANTS), prêts à y être reportés."""
    v = base.get("valeurs") or {}
    g = lambda *ks: sum(v.get(k) or 0 for k in ks)
    out = {"ca": v.get("ca"), "achats": v.get("achats"), "charges_externes": g("autres_achats", "transports", "services") or None,
           "charges_personnel": v.get("personnel"), "impots_taxes": v.get("impots_taxes"),
           "autres_charges": g("autres_charges", "financier", "dotations", "hao", "impot_resultat") or None,
           "resultat_net": v.get("resultat"), "tresorerie": v.get("tresorerie"), "creances_clients": v.get("creances_clients"),
           "dettes_fournisseurs": v.get("dettes_fournisseurs"), "ca_fne": fne_ca}
    tva = next((x for x in base.get("fiscal") or [] if x["code"] == "tva"), None)
    if tva and base.get("mouvements"):
        out["tva_collectee"], out["tva_deductible"] = tva.get("collectee"), tva.get("deductible")
    out = {k: int(x) for k, x in out.items() if x is not None and (x >= 0 or k in ("resultat_net", "tresorerie"))}
    if (base.get("exercice") or {}).get("annee"):
        out["exercice"] = str(base["exercice"]["annee"])
    return out


# --------------------------------------------------------------------------------------------- fiche de description du check-up
def _situation(k: dict, v: dict, fiscal: list[dict], niveau: str | None = None) -> list[str]:
    """Phrases de la situation générale, tirées des chiffres (aucun jugement au-delà de ce que montrent les comptes)."""
    out = []
    ca, res = k.get("ca"), k.get("resultat")
    if ca and res is not None:
        marge = round(100 * res / ca, 1)
        etat = "bénéficiaire" if res > 0 else "déficitaire" if res < 0 else "à l'équilibre"
        out.append(f"Activité {etat} : {_f(res)} de résultat pour {_f(ca)} de chiffre d'affaires ({str(marge).replace('.', ',')} %).")
    if v.get("tresorerie") is not None:
        out.append(f"Trésorerie à la clôture : {_f(v['tresorerie'])}.")
    if k.get("reste_du_etat"):
        out.append(f"{_f(k['reste_du_etat'])} restaient dus à l'État et à la CNPS à la clôture.")
    elif k.get("reste_du_etat") == 0 and fiscal:
        out.append("Aucun impôt ni cotisation ne restait dû à la clôture d'après " + ("les montants saisis." if niveau == "saisie" else "les comptes."))
    if k.get("non_declare"):
        quoi = {"pieces": "lus dans les pièces", "saisie": "dus d'après les montants saisis"}.get(niveau or "", "comptabilisés")
        out.append(f"{_f(k['non_declare'])} {quoi} n'apparaissent pas dans les déclarations saisies.")
    a_verifier = k.get("declarations_a_verifier") or 0
    if a_verifier:
        out.append(f"{a_verifier} impôt{'s' if a_verifier > 1 else ''} à comparer avec les déclarations du portail.")
    if k.get("risques_eleves"):
        out.append(f"{k['risques_eleves']} point{'s' if k['risques_eleves'] > 1 else ''} à traiter en priorité.")
    return out


def fiche_description(client: dict, lignes: list[dict], tarifs: dict[str, dict]) -> dict:
    """Fiche de description qui accompagne la fiche honoraires. lignes : dernière analyse de chaque exercice (analyses_prealables)."""

    vues = []
    for x in lignes:
        try:
            vues.append((x, vue(x["resultat"], x.get("saisies") or {})))
        except (KeyError, TypeError, ValueError):
            continue
    vues.sort(key=lambda t: ((t[1].get("exercice") or {}).get("annee") or 0, t[0].get("cree_le") or ""), reverse=True)
    annees = []
    for x, a in vues:
        k, v = a["kpi"], a.get("valeurs") or {}
        payes = [f["paye"] for f in a["fiscal"] if f.get("paye") is not None]
        annees.append({"exercice": (a.get("exercice") or {}).get("annee") or x.get("exercice"), "niveau": a.get("niveau"),
                       "ca": k.get("ca"), "charges": k.get("charges"), "resultat": k.get("resultat"), "tresorerie": v.get("tresorerie"),
                       "impots_payes": _r(sum(payes)) if payes else None, "reste_du": k.get("reste_du_etat"), "non_declare": k.get("non_declare"),
                       "risques_eleves": k.get("risques_eleves"), "analyse_le": x.get("cree_le")})
    for i, an in enumerate(annees[:-1]):
        prec = annees[i + 1]
        if an["ca"] and prec["ca"]:
            an["evolution_ca_pct"] = round(100 * (an["ca"] - prec["ca"]) / prec["ca"], 1)
    detail = vues[0][1] if vues else None
    noms = {n: c for c, n in portefeuille.NOMS_APPS.items()}
    besoins: dict[str, list[str]] = {c: [] for c in portefeuille.APPS}
    for e in (detail or {}).get("plan") or []:
        code = noms.get(e.get("appli"))
        if code and e["statut"] not in ("fait", "sans_objet"):
            besoins[code].append(e["titre"])
    applications = [{"code": c, "nom": portefeuille.NOMS_APPS[c], "description": portefeuille.DESC_APPS.get(c, ""),
                     "prix_mensuel": (tarifs.get(c) or {}).get("prix_mensuel"), "utile_pour": besoins[c]} for c in portefeuille.APPS]
    applications.sort(key=lambda a: -len(a["utile_pour"]))
    champs = ("raison_sociale", "numero", "ncc", "secteur", "forme_juridique", "regime_fiscal", "effectif", "collaborateur", "telephone",
              "email_contact", "jour_prevu", "venu")
    return {"client": {k: client.get(k) for k in champs}, "annees": annees, "analyse": detail,
            "situation": _situation(detail["kpi"], detail.get("valeurs") or {}, detail["fiscal"], detail.get("niveau")) if detail else [],
            "ca_reference": {"montant": annees[0]["ca"], "exercice": annees[0]["exercice"]} if annees and annees[0]["ca"] else None,
            "applications": applications, "genere_le": datetime.now(UTC).isoformat()}


def fiche_vierge(tarifs: dict[str, dict]) -> dict:
    """Fiche de description vierge, à remplir à la main pendant l'entretien (même mise en page que la fiche d'un client)."""
    postes = [("ca", "Chiffre d'affaires"), ("achats", "Achats de marchandises et matières"), ("autres_achats", "Autres achats (eau, électricité, fournitures)"),
              ("transports", "Transports"), ("services", "Services extérieurs (loyer, honoraires, entretien…)"), ("impots_taxes", "Impôts et taxes"),
              ("personnel", "Charges de personnel"), ("autres_charges", "Autres charges et frais financiers"), ("total_charges", "Total des charges"),
              ("resultat", "Résultat de l'exercice"), ("tresorerie", "Trésorerie à la clôture"), ("creances_clients", "Créances clients"),
              ("dettes_fournisseurs", "Dettes fournisseurs")]
    impots = [("tva", "TVA nette (collectée moins déductible)"), ("its", "ITS et retenues sur salaires"),
              ("contributions", "Contributions employeur"), ("cnps", "CNPS"), ("benefices", "Impôt sur le résultat (BIC, IS, IMF)"),
              ("patente", "Patente"), ("foncier", "Impôt foncier")]
    vide = {"theorique": None, "comptabilise": None, "paye": None, "reste_du": None, "declare": None, "statut": None}
    plan = [("portail", "Relever ce qui a été déclaré et payé", "Montants déclarés et payés de chaque impôt, sur e-impôts et e-CNPS.", "ComptaFlow"),
            ("declarations", "Déposer les déclarations manquantes ou rectificatives", "Déposer à temps, même sans pouvoir payer tout de suite.", "ComptaFlow"),
            ("retenues", "Payer d'abord la TVA encaissée et les retenues sur salaires", "Sommes encaissées pour le compte de l'État et de la CNPS.", "RH Flow"),
            ("echeancier", "Demander un échéancier de paiement", "Au centre des impôts et à la CNPS, avec un plan de trésorerie.", "TaskFlow"),
            ("fne", "Mettre toutes les ventes et les achats en FNE", "Chaque vente facturée par la FNE, une FNE exigée de chaque fournisseur.", "SellFlow"),
            ("dsf", "Vérifier la DSF et le dépôt au greffe", "États financiers déposés à la DGI et au greffe, DISA déposée à la CNPS.", "LegalFlow"),
            ("suivi", "Suivre les échéances chaque mois", "Calendrier des déclarations et des paiements partagé avec le cabinet.", "TaskFlow")]
    analyse = {"exercice": {"annee": None}, "niveau": None, "kpi": {}, "valeurs": {}, "fichiers": [], "risques": [],
               "chiffres": [{"code": c, "libelle": lib, "comptes": "", "montant": None} for c, lib in postes],
               "fiscal": [{"code": c, "impot": lib, **vide} for c, lib in impots], "fne": {"ca_ht": None},
               "detail": [{"code": c, "titre": t, "mesure": m, "source": "", "total": None, "lignes": []} for c, t, m in DETAIL[:3]] +
                         [{"code": "achats_fournisseurs", "titre": "Les fournisseurs principaux", "mesure": "des achats", "source": "", "total": None,
                           "lignes": []}],
               "conseils": [c for c in _conseils({}, {}, 0, False) if c["code"] in ("separer_tresorerie", "fonds_de_commerce")],
               "plan": [{"code": c, "ordre": i, "titre": t, "detail": d, "appli": ap, "statut": None} for i, (c, t, d, ap) in enumerate(plan, 1)]}
    applications = [{"code": c, "nom": portefeuille.NOMS_APPS[c], "description": portefeuille.DESC_APPS.get(c, ""),
                     "prix_mensuel": (tarifs.get(c) or {}).get("prix_mensuel"), "utile_pour": []} for c in portefeuille.APPS]
    return {"vierge": True, "client": {}, "annees": [{"exercice": None} for _ in range(3)], "analyse": analyse, "situation": [],
            "ca_reference": {"montant": None, "exercice": None}, "applications": applications, "genere_le": None}
