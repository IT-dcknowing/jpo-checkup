"""Check-up 360 — le planning des obligations 2027 complet, remis au client avec son rapport (SPEC « Planning 2027 », §4, partie 3).

La page 3 du rapport n'en montre qu'un extrait (les prochaines échéances). Ce module produit le planning en entier, d'après la même
table de référence (planning_obligations) et le même budget minimum, sous deux formes :
  - un document Word (Markdown balisé -> word/md_vers_word.js, mise en page « Le Dossier sur mesure ») : les obligations de chaque
    mois, puis les échéances de l'année dans l'ordre des dates, les formalités sans date fixe et le budget minimum ;
  - les événements d'un agenda (.ics, voir ics.build_planning_ics) : une date par échéance, à la date du cabinet, avec rappels.
Le planning est une simulation établie sur les réponses du visiteur ; les dates « à confirmer » restent signalées comme telles.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import planning_obligations as PO
from .redaction_360 import REGIMES, bloc_proforma, carte_budget, contexte, date_fr, nette

# Hauteur d'une page A4 en « unités » : une ligne de tableau = 1. Valeurs réglées sur le rendu réel (voir tests/test_planning_document.py,
# qui compte les pages de Word converties par LibreOffice) ; les tableaux se coupent entre deux pages, jamais au milieu d'une ligne.
CAPACITE = 34          # ≈ 830 px de page à 23 px l'unité, moins une unité de marge (Word ne rend pas exactement comme LibreOffice)
U_ENTETE = 15         # titre, fiche « Établi pour », phrase d'introduction, mention
U_ENTETE_SUITE = 4.5   # titre des pages suivantes
U_SECTION = 3.2        # titre de section + ligne d'en-tête du tableau
U_BUDGET = 10.5        # cartes du budget minimum
U_PROFORMA = 4.2       # proforma des déclarations : titre, en-tête, note, plus une unité par ligne
U_SUITE = 8.5          # « Ce que nous attendons de vous » (trois puces) et la mention de fin
MIN_LIGNES = 3         # on ne démarre pas un tableau en bas de page s'il n'y tient pas au moins ces lignes
CARACTERES = 88        # caractères d'une ligne de tableau « petit » sur toute la largeur : sert à estimer les cellules qui passent à la ligne

QUI_MAX = 30
LARGEURS_MENSUEL = (38, 20, 14, 14, 14)
LARGEURS_ANNEE = (10, 10, 29, 19, 17, 15)
LARGEURS_SANS_DATE = (38, 20, 22, 20)
OPT_MENSUEL = f"<!-- table: petit ; largeurs: {','.join(map(str, LARGEURS_MENSUEL))} ; gras: 4 ; droite: 5 -->"
OPT_ANNEE = f"<!-- table: petit ; largeurs: {','.join(map(str, LARGEURS_ANNEE))} ; mono: 1,2,6 ; gras: 2 ; droite: 6 -->"
OPT_SANS_DATE = f"<!-- table: petit ; largeurs: {','.join(map(str, LARGEURS_SANS_DATE))} ; gras: 1 -->"
SURTITRE = "<!-- surtitre: Check-up 360 · Planning 2027 -->"
A_CONFIRMER = "* Date à confirmer : validation en cours par notre équipe sociale et juridique."


@dataclass
class Planning:
    md: str
    evenements: list[dict] = field(default_factory=list)   # un par échéance datée, pour l'agenda
    nb_echeances: int = 0


def _jour(d) -> str:
    return "1er" if d.day == 1 else str(d.day)


def qui_court(qui: str) -> str:
    """« Cabinet ; visa ou certification par l'expert-comptable » -> « Cabinet » : le tableau est étroit."""
    t = nette(qui)
    for sep in (" ; ", " ("):
        if len(t) > QUI_MAX and sep in t:
            t = t.split(sep, 1)[0]
    return t


def _libelle(e: dict) -> str:
    return PO.LIBELLES.get(e["obligation"], e["obligation"])


def _groupes_mensuels(echeances: list[dict], budget: dict) -> list[dict]:
    """Une ligne par obligation mensuelle : le jour légal, notre jour (celui de février, puisque janvier reste à la date légale)."""
    groupes: dict[tuple[str, str], list[dict]] = {}
    for e in echeances:
        if e["periodicite"] == "Mensuelle":
            groupes.setdefault((e["administration"], e["obligation"]), []).append(e)
    lignes = []
    for occurrences in groupes.values():
        premiere = occurrences[0]
        typique = occurrences[1] if len(occurrences) > 1 else premiere
        _, texte = PO.montant(premiere, budget)
        lignes.append({"e": premiere, "legale": f"le {_jour(premiere['legale'])}", "cabinet": f"le {_jour(typique['cabinet'])}",
                       "montant": f"{texte} par mois" if texte != "—" else "—", "date": premiere["legale"]})
    return sorted(lignes, key=lambda x: (x["date"], x["e"]["administration"]))


def _lignes_mensuelles(groupes: list[dict]) -> list[str]:
    return [f"| {nette(_libelle(g['e']))}{' *' if g['e']['a_confirmer'] else ''} | {nette(g['e']['administration'])} | {g['legale']} de chaque mois "
            f"| {g['cabinet']} de chaque mois | {g['montant']} |" for g in groupes]


def _lignes_annee(echeances: list[dict], budget: dict) -> list[str]:
    return [f"| {PO.libelle_date(e['legale'])} | {PO.libelle_date(e['cabinet'])} | {nette(_libelle(e))}{' *' if e['a_confirmer'] else ''} "
            f"| {nette(e['administration'])} | {qui_court(e['qui'])} | {PO.montant(e, budget)[1]} |"
            for e in echeances if e["periodicite"] != "Mensuelle"]


def _lignes_sans_date(formalites: list[dict]) -> list[str]:
    return [f"| {nette(_libelle(e))}{' *' if e['a_confirmer'] else ''} | {nette(e['administration'])} | {nette(e['periodicite'])} "
            f"| {qui_court(e['qui'])} |" for e in formalites]


def _evenements(ref: str, echeances: list[dict], budget: dict) -> list[dict]:
    """Un événement d'agenda par échéance datée, à la date du cabinet (la date légale figure dans la description)."""
    out = []
    for i, e in enumerate(echeances, 1):
        _, minimum = PO.montant(e, budget)
        parties = [f"Administration : {nette(e['administration'])}", f"Date légale : {date_fr(e['legale'].isoformat())}",
                   f"Notre date : {date_fr(e['cabinet'].isoformat())}", f"Qui : {nette(e['qui'])}"]
        if minimum != "—":
            parties.append(f"Minimum estimé : {minimum}")
        if e["a_confirmer"]:
            parties.append("Date à confirmer par DC-KNOWING")
        out.append({"uid": f"{ref}-planning-{i:03d}", "date": e["cabinet"], "titre": f"{_libelle(e)} ({nette(e['administration'])})",
                    "description": ". ".join(parties) + "."})
    return out


def _poids(ligne: str, largeurs: tuple[float, ...]) -> float:
    """Hauteur estimée d'une ligne de tableau, en unités : 1 pour une ligne de texte, 1,3 pour deux, 1,6 pour trois (la cellule la plus
    longue pour sa colonne décide)."""
    cellules = [c.strip() for c in ligne.strip().strip("|").split("|")]
    total = sum(largeurs)
    lignes = max(-(-len(c) // max(4, int(CARACTERES * w / total))) for c, w in zip(cellules, largeurs, strict=False))
    return 0.7 + 0.3 * max(1, lignes)


def _suite() -> list[str]:
    return ["===PAGE===", "", SURTITRE, "# Planning 2027, la suite", ""]


def _paginer(blocs: list[dict]) -> list[str]:
    """Remplit les pages dans l'ordre : un bloc fixe passe à la page suivante s'il n'y tient pas ; un tableau se coupe entre deux lignes
    (l'en-tête est répété sur la page suivante)."""
    pages: list[list[str]] = [[]]
    reste, contenu = CAPACITE, False

    def tourner() -> None:
        nonlocal reste, contenu
        pages.append(_suite())
        reste, contenu = CAPACITE - U_ENTETE_SUITE, False

    for b in blocs:
        if b["type"] == "fixe":
            if b["u"] > reste and contenu:
                tourner()
            pages[-1] += b["md"]
            reste -= b["u"]
            contenu = True
            continue
        lignes, premiere = list(b["lignes"]), True
        while lignes:
            place, n, haut = reste - U_SECTION, 0, 0.0
            while n < len(lignes) and haut + _poids(lignes[n], b["largeurs"]) <= place:  # autant de lignes que la page peut en porter
                haut += _poids(lignes[n], b["largeurs"])
                n += 1
            if contenu and n < min(MIN_LIGNES, len(lignes)):
                tourner()
                continue
            n = max(1, n)
            titre = b["titre"] if premiere else b["titre_suite"]
            pages[-1] += [titre, "", b["options"], *b["entete"], "|" + "---|" * len(b["largeurs"]), *lignes[:n], ""]
            reste -= U_SECTION + max(haut, 1)
            contenu, premiere, lignes = True, False, lignes[n:]
            if lignes:
                tourner()
    return [ligne for page in pages for ligne in page]


def construire(d: dict, M) -> Planning:
    """Planning 2027 complet du dossier `d` (même entrée que redaction_360.rediger) : Markdown et événements d'agenda."""
    c = contexte(d, M, 0)
    e, profil, budget, k = c["e"], c["profil"], c["budget"], c["k"]
    echeances = PO.echeances(profil)
    formalites = PO.sans_date(profil)
    mensuelles = _groupes_mensuels(echeances, budget)
    annee = _lignes_annee(echeances, budget)
    jj = lambda iso: f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}"  # noqa: E731
    salaries = f"{c['effectif']} salarié{'s' if c['effectif'] > 1 else ''}"
    a_confirmer = any(x["a_confirmer"] for x in echeances) or any(x["a_confirmer"] for x in formalites)
    version = date_fr(PO.charger()["version"])

    front = ["---", f"entreprise: {nette(e['nom_affiche'])}", "periode: Planning des obligations 2027", f"date: {jj(e['jour_evenement'])}",
             f"reference: {e['reference_job']}", "---", ""]
    entete = [SURTITRE, "# Planning 2027, vos échéances une à une", "", "<!-- table: fiche -->",
              "| Établi pour | Activité | Effectif · régime | Année couverte | Dates suivies | Remis le |", "|---|---|---|---|---|---|",
              f"| {nette(e['nom_affiche']).split(' — ')[0]} | {nette(e.get('secteur', ''))} | {salaries} · {REGIMES.get(profil['regime'], 'régime non précisé')} "
              f"| 2027 | {len(echeances)} | {date_fr(e['jour_evenement'])} |", "",
              "Voici, pour 2027, les obligations qui concernent votre entreprise d'après vos réponses : la date fixée par les textes, et notre date, "
              "qui tombe un mois avant (cinq jours avant pour une obligation mensuelle). On ne court jamais après une échéance.", "",
              "<!-- mention -->", "Les échéances de janvier 2027 restent à la date légale : le planning démarre le 1er janvier. "
              "L'agenda qui accompagne ce planning reprend chaque date, avec un rappel sept jours puis un jour avant.", ""]
    blocs: list[dict] = [{"type": "fixe", "u": U_ENTETE, "md": entete}]

    if mensuelles:
        blocs.append({"type": "table", "titre": "## Chaque mois", "titre_suite": "## Chaque mois (suite)", "options": OPT_MENSUEL, "largeurs": LARGEURS_MENSUEL,
                      "entete": ["| Obligation | Administration | Date légale | Notre date | Minimum estimé |"], "lignes": _lignes_mensuelles(mensuelles)})
    if annee:
        blocs.append({"type": "table", "titre": "## Les échéances de l'année", "titre_suite": "## Les échéances de l'année (suite)", "options": OPT_ANNEE,
                      "largeurs": LARGEURS_ANNEE, "entete": ["| Date légale | Notre date | Obligation | Administration | Qui | Minimum estimé |"], "lignes": annee})
    if formalites:
        blocs.append({"type": "table", "titre": "## Selon votre situation", "titre_suite": "## Selon votre situation (suite)", "options": OPT_SANS_DATE,
                      "largeurs": LARGEURS_SANS_DATE, "entete": ["| Formalité | Administration | Quand | Qui |"], "lignes": _lignes_sans_date(formalites)})
    if budget.get("proforma"):
        blocs.append({"type": "fixe", "u": U_PROFORMA + len(budget["proforma"]), "md": bloc_proforma(budget)})
    blocs.append({"type": "fixe", "u": U_BUDGET if budget["lignes"] else U_SECTION, "md": carte_budget(budget)})

    suite = ["## Ce que nous attendons de vous", "",
             "- **Vos pièces du mois** : à nous transmettre avant le 5 du mois suivant, pour que nous déclarions à notre date.",
             "- **Une embauche, un changement dans votre société** : ils déclenchent des formalités sans date fixe : "
             "prévenez-nous.",
             "- **Après l'entretien** : si vous nous confiez votre dossier, chaque échéance est suivie par notre équipe, avec des rappels avant la date.", ""]
    mention = ["<!-- mention -->", "Simulation établie sur vos réponses : elle ne remplace ni le calcul définitif ni le conseil de votre collaborateur."
               + (f" {A_CONFIRMER}" if a_confirmer else ""), "",
               f"<!-- pied: Planning établi selon les décisions du cabinet du {version} · exercice {k['_annee']}. -->", ""]
    blocs.append({"type": "fixe", "u": U_SUITE, "md": suite + mention})

    md = "\n".join(front + _paginer(blocs))
    return Planning(md=md, evenements=_evenements(e["reference_job"], echeances, budget), nb_echeances=len(echeances))
