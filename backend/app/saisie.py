"""Saisie manuelle des chiffres (sans document) : les montants tapés par le visiteur prennent la place de l'extraction IA.

Ils alimentent le moteur par les mêmes champs que l'extraction (compte_resultat, bilan.actif, bilan.passif), avec une
confiance de 1 et la source « déclaration du visiteur ». Aucun montant saisi ne part vers l'IA.
"""
from __future__ import annotations

from .extraction import CONF_MIN, SIGNED, LectureImpossible, _iter_champs, finalize
from .schemas import ND, DepotForm, IAOutput

SOURCE = "déclaration du visiteur"
MODELE = "declaration_visiteur"
MENTION_SAISIE = "Établi sur vos déclarations, sans examen de documents"
MENTION_MIXTE = "Établi sur vos documents, complétés par des chiffres que vous avez déclarés"
ECART_BILAN_MAX = 0.10  # actif et passif saisis : les « autres créances » ne sont pas demandées, d'où 10 %

# poste de la saisie -> (zone de la sortie IA, champ). Zones : compte_resultat, actif, passif (comme extraction._iter_champs).
POSTES = {
    "CA": ("compte_resultat", "chiffre_affaires_ht"), "ACH": ("compte_resultat", "cout_achats_marchandises"),
    "PER": ("compte_resultat", "charges_personnel"), "AUT": ("compte_resultat", "charges_exploitation_autres"),
    "DOT": ("compte_resultat", "dotations_amortissements"), "FIN": ("compte_resultat", "charges_financieres"),
    "IMP": ("compte_resultat", "impot_benefices"),
    "IMM": ("actif", "immobilisations_nettes"), "STK": ("actif", "stocks"), "CLI": ("actif", "creances_clients"),
    "TRA": ("actif", "tresorerie_actif"),
    "CAP": ("passif", "capitaux_propres"), "EMP": ("passif", "dettes_financieres"), "FOU": ("passif", "dettes_fournisseurs"),
    "DEC": ("passif", "tresorerie_passif"),
    # détail des dettes d'exploitation, pour le BFR détaillé : le poste « dettes fiscales et sociales » est scindé en deux (FIS, SOC)
    "FIS": ("detail", "dettes_fiscales"), "SOC": ("detail", "dettes_sociales"), "ASS": ("detail", "dettes_associes"), "AUD": ("detail", "autres_dettes"),
}
CA_N1 = ("compte_resultat", "chiffre_affaires_n1")  # seul poste repris de la colonne « année N-1 »
BILAN = ("IMM", "STK", "CLI", "TRA", "CAP", "EMP", "FOU", "FIS", "DEC")


class SaisieInexploitable(LectureImpossible):
    """Les montants saisis ne permettent aucun calcul (aucun, ou seulement des montants négatifs)."""


def _zone(ia: dict, zone: str) -> dict:
    return ia["compte_resultat"] if zone == "compte_resultat" else ia["bilan"].setdefault(zone, {})  # résultat enregistré avant le détail des dettes


def _poser(ia: dict, cible: tuple[str, str], valeur: float) -> None:
    _zone(ia, cible[0])[cible[1]] = {"valeur": float(valeur), "confiance": 1.0, "sources": SOURCE}


def appliquer(ia: dict, saisie: dict) -> tuple[list[str], list[str]]:
    """Écrit les montants saisis (année N, et le chiffre d'affaires de N-1) dans la sortie IA `ia`.
    Retourne (champs posés, avertissements). Un montant négatif est ignoré, sauf pour les capitaux propres."""
    poses, avertissements = [], []
    annee, precedente = saisie.get("N") or {}, saisie.get("N1") or {}
    cibles = [(code, POSTES[code], annee.get(code)) for code in POSTES] + [("CA", CA_N1, precedente.get("CA"))]
    for _code, cible, valeur in cibles:
        if valeur is None:
            continue
        if valeur < 0 and cible[1] not in SIGNED:
            avertissements.append(f"{cible[1]} : montant saisi négatif, ignoré")
            continue
        _poser(ia, cible, valeur)
        poses.append(cible[1])
    # « dettes fiscales et sociales » : somme des deux postes saisis, que le moteur et la couverture des données continuent d'utiliser
    parts = [annee[c] for c in ("FIS", "SOC") if annee.get(c) is not None and annee[c] >= 0]
    if parts:
        _poser(ia, ("passif", "dettes_fiscales_sociales"), sum(parts))
        poses.append("dettes_fiscales_sociales")
    return poses, avertissements


def controle_bilan(saisie: dict) -> str | None:
    """Avertissement si les montants d'actif et de passif saisis (tous fournis) s'écartent de plus de 10 %."""
    n = saisie.get("N") or {}
    if any(n.get(c) is None for c in BILAN) or any(n[c] < 0 for c in BILAN if c != "CAP"):
        return None
    actif = sum(n[c] for c in ("IMM", "STK", "CLI", "TRA"))
    passif = sum(n[c] for c in ("CAP", "EMP", "FOU", "FIS", "DEC")) + sum(n.get(c) or 0 for c in ("SOC", "ASS", "AUD"))
    if actif > 0 and abs(actif - passif) / actif > ECART_BILAN_MAX:
        return f"bilan déséquilibré : écart actif/passif supérieur à 10 % (actif {round(actif)}, passif {round(passif)} FCFA)"
    return None


def couverture_pct(ia: dict) -> int:
    """Part des champs de l'extraction réellement renseignés (même règle que extraction.finalize)."""
    champs = [n for _, _, n in _iter_champs(ia)]
    return round(sum(1 for n in champs if n["valeur"] != ND and n["confiance"] >= CONF_MIN) / len(champs) * 100)


def _ia_vide(form: DepotForm) -> dict:
    annee = int(form.jour_evenement[:4]) - 1  # « dernière année (N) » : l'exercice qui précède la journée
    return {"meta": {"document_type": "SAISIE_VISITEUR", "period_start": f"{annee}-01-01", "period_end": f"{annee}-12-31",
                     "currency": "XOF", "accounting_standard": "SYSCOHADA_REVISE", "confidence_global": 1.0, "warnings": []},
            "compte_resultat": {}, "bilan": {"actif": {}, "passif": {}, "detail": {}}}


def resultat_saisie(form: DepotForm, saisie: dict) -> dict:
    """Résultat enregistré (même forme que celui de l'IA) construit sans lecture de fichier ni appel IA.
    Lève SaisieInexploitable si aucun montant n'est utilisable."""
    ia = _ia_vide(form)
    _, avertissements = appliquer(ia, saisie)
    extra = [MENTION_SAISIE, *avertissements]
    if (ecart := controle_bilan(saisie)):
        extra.append(ecart)
    try:
        ext = finalize(IAOutput.model_validate(ia), form, MODELE, extra_warnings=extra)
    except LectureImpossible as e:
        raise SaisieInexploitable(str(e)) from e
    return {"ia": ext.ia, "couverture_pct": ext.couverture_pct, "confiance": ext.confiance_globale,
            "partielle": ext.couverture_pct < 60, "modele": MODELE}


def completer_avec_saisie(saved: dict, saisie: dict) -> None:
    """Mode mixte : les montants saisis remplacent les postes correspondants de l'extraction faite sur les fichiers."""
    ia = saved["ia"]
    poses, avertissements = appliquer(ia, saisie)
    if poses:
        ia["meta"]["warnings"].append(f"complété par les chiffres déclarés par le visiteur : {', '.join(poses)}")
    ia["meta"]["warnings"] += avertissements
    if (ecart := controle_bilan(saisie)):
        ia["meta"]["warnings"].append(ecart)
    saved["couverture_pct"] = couverture_pct(ia)
