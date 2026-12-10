"""Check-up 360 — planning des obligations 2027 : les échéances qui concernent le profil du visiteur.

Table de référence : `planning_2027.json` (même contenu que le classeur Planning_obligations_2027_DC-Knowing, feuille
« Planning 2027 » ; une échéance par ligne, modifiable sans développement). Le planning du Check-up est une simulation : il
filtre la table sur le profil déclaré et calcule, pour chaque échéance, la date DC-Knowing :
  - un mois avant la date légale (cinq jours avant pour une obligation mensuelle) ;
  - la date légale elle-même pour les échéances de janvier 2027 (le planning démarre le 1er janvier) ;
  - aucun décalage pour les pièces à transmettre avant le 5.
Les dates marquées « à confirmer » restent signalées comme telles. Module autonome (bibliothèque standard seulement).
"""
from __future__ import annotations

import calendar
import json
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

PLANNING = Path(__file__).with_name("planning_2027.json")
MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]

# « Concerne » de la table -> le profil est-il visé ? L'information « commissaire aux comptes » n'est pas demandée au visiteur :
# les lignes qui la supposent ne sont pas affichées ; les ministères spécialisés dépendent d'une activité que le profil ne donne pas.
PREDICATS = {
    "toutes": lambda p: True,
    "centre_ou_client": lambda p: p.get("type_client") in ("ACTUEL", "REACTIVER"),
    "adherent_cga": lambda p: p.get("type_client") == "ACTUEL",
    "adherent_cga_tee": lambda p: p.get("type_client") == "ACTUEL" and p.get("regime") == "TEE",
    "regime_tee_rme": lambda p: p.get("regime") in ("TEE", "RME"),
    "regime_reel": lambda p: p.get("regime") in ("REEL_SIMPLIFIE", "REEL_NORMAL"),
    "employeur": lambda p: (p.get("effectif") or 0) > 0,
    "societe": lambda p: p.get("forme_juridique") in ("SARL", "SA_SAS"),
    "industrielle": lambda p: (p.get("obligations") or {}).get("industrie_autorisation") in ("FAIT", "PAS_FAIT", "NE_SAIT_PAS"),
    "commissaire_aux_comptes": lambda p: False,
    "selon_activite": lambda p: False,
}

# Intitulés plus parlants dans le rapport, et poste du budget qui chiffre l'échéance (code, « mensuel » ou date MM-JJ)
LIBELLES = {
    "Versement des retenues sur salaires du mois précédent": "Retenues sur salaires et contributions employeur du mois précédent",
    "Déclaration et paiement des cotisations CNPS et CMU": "Cotisations CNPS et CMU du mois précédent",
    "Paiement d'une fraction de l'impôt sur les bénéfices ou de l'IMF": "Fraction de l'impôt minimum forfaitaire",
    "Paiement d'une fraction de la TEE ou de l'impôt des microentreprises": "Fraction de la TEE ou de l'impôt des microentreprises",
}
POSTES = {
    "Versement des retenues sur salaires du mois précédent": "retenues",
    "Déclaration et paiement des cotisations CNPS et CMU": "cmu",
    "Paiement d'une fraction de l'impôt sur les bénéfices ou de l'IMF": "imf",
    "Paiement d'une fraction de la TEE ou de l'impôt des microentreprises": "tee_rme",
}


@lru_cache(maxsize=4)
def charger(chemin: Path = PLANNING) -> dict:
    return json.loads(Path(chemin).read_text(encoding="utf-8"))


def _moins_mois(d: date, n: int) -> date:
    mois = d.month - n
    annee = d.year + (mois - 1) // 12
    mois = (mois - 1) % 12 + 1
    return date(annee, mois, min(d.day, calendar.monthrange(annee, mois)[1]))


def date_cabinet(legale: date, periodicite: str, prm: dict, decalage: str | None = None) -> date:
    """Date DC-Knowing d'une échéance légale (règles du docstring)."""
    debut = date.fromisoformat(prm["demarrage"])
    if decalage == "aucun":
        return legale
    if prm.get("janvier_a_la_date_legale") and (legale.year, legale.month) == (debut.year, debut.month):
        return legale
    candidate = legale - timedelta(days=prm["avance_jours_mensuel"]) if periodicite == "Mensuelle" else _moins_mois(legale, prm["avance_mois"])
    return legale if candidate < debut else candidate


def libelle_date(d: date) -> str:
    return f"{'1er' if d.day == 1 else d.day} {MOIS[d.month - 1]}"


def echeances(profil: dict, table: dict | None = None) -> list[dict]:
    """Toutes les échéances datées de 2027 qui concernent le profil, dans l'ordre de la date légale."""
    table = table or charger()
    prm = table["parametres"]
    out = []
    for r in table["echeances"]:
        if not r["date_legale"] or not PREDICATS[r["concerne"]](profil):
            continue
        legale = date.fromisoformat(r["date_legale"])
        out.append({**r, "legale": legale, "cabinet": date_cabinet(legale, r["periodicite"], prm, r.get("decalage"))})
    return sorted(out, key=lambda e: (e["legale"], e["administration"]))


def sans_date(profil: dict, table: dict | None = None) -> list[dict]:
    """Formalités du profil qui n'ont pas de date fixe (à chaque embauche, à chaque changement, selon l'activité) : le planning complet
    les liste à part, sans les dater."""
    table = table or charger()
    return [r for r in table["echeances"] if not r["date_legale"] and PREDICATS[r["concerne"]](profil)]


def montant(e: dict, budget: dict | None) -> tuple[int | None, str]:
    """(montant minimum de l'échéance, texte affiché) d'après l'estimation du budget."""
    poste = POSTES.get(e["obligation"])
    ech = (budget or {}).get("echeances", {}).get(poste) if poste else None
    if not ech:
        return None, "—"
    m = ech["mensuel"] if "mensuel" in ech else ech["dates"].get(e["legale"].strftime("%m-%d"))
    if m is None:
        return None, "—"
    txt = f"{m:,} F".replace(",", " ")
    return m, txt + (" + CNPS" if poste == "cmu" else "")


def prochaines(profil: dict, budget: dict | None = None, n: int = 8) -> list[dict]:
    """Les `n` prochaines échéances à montrer dans le rapport : une ligne par obligation mensuelle (la prochaine), les autres
    échéances une à une, dans l'ordre des dates. Les lignes qui portent un montant passent avant les formalités sans montant
    quand il faut en retirer."""
    vues, lignes = set(), []
    for e in echeances(profil):
        if e["periodicite"] == "Mensuelle":
            if (e["administration"], e["obligation"]) in vues:
                continue
            vues.add((e["administration"], e["obligation"]))
        m, txt = montant(e, budget)
        lignes.append({"legale": e["legale"], "cabinet": e["cabinet"], "obligation": LIBELLES.get(e["obligation"], e["obligation"]),
                       "administration": e["administration"], "montant": m, "montant_texte": txt,
                       "a_confirmer": e["a_confirmer"], "mensuelle": e["periodicite"] == "Mensuelle", "application": e["application"]})
    if len(lignes) > n:
        gardees = sorted(range(len(lignes)), key=lambda i: (lignes[i]["montant"] is None, i))[:n]
        lignes = [lignes[i] for i in sorted(gardees)]
    return lignes
