"""Honoraire 2027 calculé pour un client qui n'a pas de courrier d'honoraires établi (décision du dirigeant du 17 décembre 2026).

Barème : 1 % du chiffre d'affaires, minimum 60 000 F CFA par an, jusqu'à 200 M F CFA de chiffre d'affaires ; au-delà, sur devis.
Le socle des applications (10 000 F CFA HT par mois, montant des courriers d'honoraires du cabinet et du portail DC-Knowing) s'ajoute
à l'honoraire calculé : `total_mensuel` = honoraire mensuel + socle, `total_annuel` = honoraire annuel + 12 x socle (demande du 17 décembre
2026). Rien d'autre n'est calculé ici : ni frais d'entrée, ni frais hors honoraires (montants non fournis).

Le chiffre d'affaires vient de deux sources : celui que le client a écrit (`ca_exact`, facultatif) et celui de l'analyse (lu par l'IA dans
ses documents, ou tiré de ses chiffres saisis). Quand les deux existent et se contredisent de plus de 10 %, rien n'est chiffré : le
collaborateur recalcule avec le client (un chiffre tapé de travers ne doit pas arriver dans un rapport que personne n'a relu).

L'honoraire que l'ancien client paie déjà (`honoraire_actuel`, facultatif) sert de garde-fou : si le barème donne moins, rien n'est
chiffré dans le rapport (motif INFERIEUR_ACTUEL) et le collaborateur tranche avec le client. Le code ne décide ni plancher ni hausse.

Fonction pure : aucun accès aux données, aucune exception ; un montant invalide est ignoré comme s'il était absent. Décimaux exacts et
arrondi au franc « moitié vers le haut » (la fonction `round` de Python arrondit les moitiés au pair : 60 000,5 donnerait 60 000).
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from .schemas import HONORAIRE_ACTUEL_MAX, MONTANT_MAX, PERIODES_HONORAIRE

TAUX = Decimal("0.01")              # 1 % du chiffre d'affaires
MINIMUM_ANNUEL = 60_000             # F CFA par an
PLAFOND_CA = 200_000_000            # au-delà : sur devis (la mise à jour de charte limite le barème à 1 % à 200 M F)
TOLERANCE_ECART = Decimal("0.10")   # écart toléré entre le chiffre écrit par le client et celui de ses documents, en part de ce dernier
MOIS_PAR_AN = 12
SOCLE_APPLICATIONS_MENSUEL = 10_000   # F CFA HT par mois (même montant que chartes_etablies.SOCLE_FRANCS)
ANCIENS_CLIENTS = ("ACTUEL", "REACTIVER")   # mêmes valeurs que chartes_etablies.ANCIENS_CLIENTS (ce module reste sans dépendance)
TITRE_ANCIEN_CLIENT = "Votre charte d'honoraires 2027"
TITRE_PROSPECT = "Votre offre DC-KNOWING"
UN_FRANC = Decimal(1)


def _franc(x: Decimal) -> int:
    """Au franc le plus proche, la moitié vers le haut."""
    return int(x.quantize(UN_FRANC, rounding=ROUND_HALF_UP))


def chiffre_d_affaires(valeur) -> int | None:
    """Chiffre d'affaires utilisable, en francs entiers ; None s'il est absent, non numérique (texte, booléen, NaN), nul, négatif ou
    au-delà de la borne du formulaire (une faute de lecture ou de frappe, pas un chiffre d'affaires). Un décimal vient d'une lecture
    de l'IA : il est arrondi au franc."""
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float, Decimal)):
        return None
    try:
        d = Decimal(repr(valeur)) if isinstance(valeur, float) else Decimal(valeur)
        if not d.is_finite() or d > MONTANT_MAX:
            return None
        n = _franc(d)
    except ArithmeticError:
        return None
    return n if 1 <= n <= MONTANT_MAX else None


def honoraire_actuel_annuel(valeur) -> int | None:
    """Honoraire actuel du client ramené à l'année, en francs entiers : `valeur` est {"montant": F CFA HT, "periode": "M" | "A"} (période
    absente : par mois, convention du portefeuille du cabinet). None si l'objet est absent ou invalide (jamais d'exception)."""
    if not isinstance(valeur, dict):
        return None
    periode = str(valeur.get("periode") or "M").strip().upper()
    montant = valeur.get("montant")
    if periode not in PERIODES_HONORAIRE or isinstance(montant, bool) or not isinstance(montant, (int, Decimal)):
        return None
    if not 1 <= montant <= HONORAIRE_ACTUEL_MAX:
        return None
    return int(montant) * (MOIS_PAR_AN if periode == "M" else 1)


def mensualiser(annuel: int | None) -> int | None:
    """Montant annuel ramené au mois, au franc, moitié vers le haut."""
    return None if annuel is None else _franc(Decimal(annuel) / MOIS_PAR_AN)


def _ecart(declare: int, analyse: int) -> tuple[Decimal, bool]:
    """(écart en % du chiffre d'affaires de l'analyse, dépasse la tolérance ?). Comparaison exacte : 10 % pile est toléré."""
    diff = Decimal(abs(declare - analyse))
    return diff * 100 / analyse, diff > TOLERANCE_ECART * analyse


def _montants(ca: int) -> tuple[int, int, bool]:
    """(honoraire annuel, honoraire mensuel, minimum appliqué) pour un chiffre d'affaires jusqu'au plafond."""
    un_pour_cent = Decimal(ca) * TAUX
    annuel = _franc(max(un_pour_cent, Decimal(MINIMUM_ANNUEL)))
    return annuel, mensualiser(annuel), un_pour_cent < MINIMUM_ANNUEL


def calculer(ca_declare, ca_analyse, mode_donnees: str | None = None, type_client: str | None = None, actuel=None) -> dict:
    """Honoraire 2027 à proposer. `ca_declare` : chiffre d'affaires écrit par le client (`ca_exact`) ; `ca_analyse` : celui de l'analyse
    (`k["ca"]` du rapport) ; `mode_donnees` : fichiers, saisie ou mixte (d'où vient `ca_analyse`) ; `type_client` : ACTUEL, REACTIVER ou
    PROSPECT (titre de la carte) ; `actuel` : honoraire que le client paie aujourd'hui, {"montant", "periode"} (`honoraire_actuel`).
    Renvoie l'objet `honoraire_calcule` (clés fixes, JSON-safe) : CALCULE (montants renseignés, et totaux socle des applications compris),
    SUR_DEVIS (au-delà du plafond) ou
    A_CALCULER (motif ABSENT, ECART, ou INFERIEUR_ACTUEL : le barème donne moins que l'honoraire actuel, `calcule_annuel` le garde pour
    le conseiller mais le rapport n'en dit rien)."""
    declare, analyse = chiffre_d_affaires(ca_declare), chiffre_d_affaires(ca_analyse)
    ecart, trop_grand = _ecart(declare, analyse) if declare and analyse else (None, False)
    actuel_annuel = honoraire_actuel_annuel(actuel)
    out = {"statut": "A_CALCULER", "motif": None, "source": None, "ca": None, "ca_documents": analyse,
           "ecart_pct": float(ecart.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) if ecart is not None else None,
           "annuel": None, "mensuel": None, "minimum_applique": False, "taux": float(TAUX), "minimum": MINIMUM_ANNUEL, "plafond": PLAFOND_CA,
           "titre": TITRE_ANCIEN_CLIENT if type_client in ANCIENS_CLIENTS else TITRE_PROSPECT,
           "actuel_annuel": actuel_annuel, "actuel_mensuel": mensualiser(actuel_annuel), "calcule_annuel": None,
           "socle_mensuel": SOCLE_APPLICATIONS_MENSUEL, "total_mensuel": None, "total_annuel": None}
    if trop_grand:
        return {**out, "motif": "ECART"}
    if declare:  # écrit par le client, ou confirmé par ses documents à 10 % près
        ca, source = declare, "DECLARE"
    elif analyse:
        ca, source = analyse, "SAISIE" if mode_donnees == "saisie" else "DOCUMENTS"
    else:
        return {**out, "motif": "ABSENT"}
    out |= {"source": source, "ca": ca}
    if ca > PLAFOND_CA:
        return {**out, "statut": "SUR_DEVIS"}
    annuel, mensuel, minimum = _montants(ca)
    out |= {"calcule_annuel": annuel, "minimum_applique": minimum}
    if actuel_annuel and annuel < actuel_annuel:  # rien n'est chiffré au client : le collaborateur voit les deux montants
        return {**out, "motif": "INFERIEUR_ACTUEL"}
    return {**out, "statut": "CALCULE", "annuel": annuel, "mensuel": mensuel, "total_mensuel": mensuel + SOCLE_APPLICATIONS_MENSUEL,
            "total_annuel": annuel + MOIS_PAR_AN * SOCLE_APPLICATIONS_MENSUEL}
