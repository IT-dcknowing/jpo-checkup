"""Complétion d'un dossier par un conseiller (espace admin) : fusion des réponses corrigées, trace des champs modifiés,
éléments manquants. Fonctions pures : l'API (main.py) y ajoute l'accès aux données, les droits et l'audit."""
from __future__ import annotations

from typing import Any

from .depot import ELEMENT_DONNEES, ErreursDepot, formulaire_incomplet

# Clés acceptées par PATCH /api/admin/diagnostics/{id}/reponses : celles de la charge utile du dépôt (noms du front).
# Ni le type de client, ni les jours de visite, ni l'e-mail, ni le consentement : ils restent ceux du dépôt.
CLES_REPONSES = (
    "raison_sociale", "ncc", "secteur", "effectif", "commune", "contact_nom", "contact_telephone", "forme_juridique", "tranche_ca",
    "regime_fiscal", "factures_mois", "activite", "tva_exoneree", "fne", "statut_dgi", "statut_cnps", "statut_its", "statut_cmu",
    "statut_disa", "obligations", "financement", "cap_2027", "ca_exact", "honoraire_actuel",
)
BLOCS = ("activite", "obligations", "financement", "cap_2027")  # corrections fusionnées clé par clé avec le bloc enregistré
STATUTS_FORM = {"statut_dgi": "dgi", "statut_cnps": "cnps", "statut_its": "its", "statut_cmu": "cmu", "statut_disa": "disa"}
ANNEES = ("N", "N1")
REGENERER = "Rapport à régénérer"  # élément manquant d'un rapport déjà généré dont les réponses ont changé
ETATS_MODIFIABLES = ("A_COMPLETER", "ERREUR", "A_VALIDER")  # A_VALIDER : statut calculé (db.a_valider), pas une étape en base


def _vrai(v: Any) -> bool:
    return str(v).lower() == "true"  # même lecture que depot.valider


def cles_reponses(reponses: Any) -> dict:
    """Corrections reçues : un objet dont toutes les clés sont modifiables. Lève ErreursDepot."""
    if reponses is None:
        return {}
    if not isinstance(reponses, dict):
        raise ErreursDepot([{"champ": "reponses", "msg": "un objet {champ: valeur} est attendu"}])
    if inconnus := sorted(str(k) for k in reponses if k not in CLES_REPONSES):
        raise ErreursDepot([{"champ": k, "msg": "champ inconnu ou non modifiable"} for k in inconnus])
    return reponses


def form_vers_charge(form: dict) -> dict:
    """Formulaire enregistré (noms internes) -> charge utile du dépôt (noms du front), prête à recevoir des corrections."""
    charge = {k: form.get(k) for k in CLES_REPONSES if k not in STATUTS_FORM}
    charge |= {cle: form.get(interne) for cle, interne in STATUTS_FORM.items()}
    return charge | {"type_client": form.get("type_client"), "consentement_artci": True}  # obligatoire au dépôt, jamais retiré


def fusionner(charge: dict, reponses: dict) -> dict:
    """Charge utile corrigée. Les blocs (activité, obligations, financement, cap 2027) se fusionnent clé par clé : corriger
    une obligation ne remet pas les autres en question. Une valeur vide efface la réponse."""
    out = dict(charge)
    for cle, val in reponses.items():
        actuel = charge.get(cle)
        out[cle] = {**actuel, **val} if cle in BLOCS and isinstance(val, dict) and isinstance(actuel, dict) else val
    activite = reponses.get("activite")
    if "tva_exoneree" in reponses and isinstance(out.get("activite"), dict):  # TVA : à la racine ET dans « activite »
        out["activite"] = {**out["activite"], "tva_exoneree": _vrai(reponses["tva_exoneree"])}
    elif isinstance(activite, dict) and "tva_exoneree" in activite:
        out["tva_exoneree"] = _vrai(activite["tva_exoneree"])
    return out


def fusionner_saisie(actuelle: dict | None, ajout: Any) -> Any:
    """Chiffres saisis corrigés, poste par poste et année par année ; une année à null l'efface. Lève ErreursDepot pour
    une année inconnue ; le reste est contrôlé par depot.valider_saisie."""
    if not isinstance(ajout, dict):
        return ajout
    if inconnues := sorted(str(k) for k in ajout if k not in ANNEES):
        raise ErreursDepot([{"champ": f"saisie_manuelle.{k}", "msg": "année inconnue (N ou N1)"} for k in inconnues])
    out = {}
    for annee in ANNEES:
        actuel = (actuelle or {}).get(annee) or {}
        nouveau = ajout.get(annee, actuel)
        out[annee] = {**actuel, **nouveau} if isinstance(nouveau, dict) and annee in ajout else nouveau
    return out


def aplatir(charge: dict, saisie: dict | None) -> dict[str, Any]:
    """Réponses modifiables et chiffres saisis à plat, au format des champs tracés : `obligations.it_contrats`,
    `saisie_manuelle.N.CA`. La TVA n'est comptée qu'une fois (à la racine)."""
    plat: dict[str, Any] = {}
    for cle in CLES_REPONSES:
        val = charge.get(cle)
        if cle not in BLOCS:
            plat[cle] = val
            continue
        for sous, v in (val if isinstance(val, dict) else {}).items():
            if not (cle == "activite" and sous == "tva_exoneree"):
                plat[f"{cle}.{sous}"] = v
    for annee in ANNEES:
        for poste, montant in ((saisie or {}).get(annee) or {}).items():
            plat[f"saisie_manuelle.{annee}.{poste}"] = montant
    return plat


def champs_modifies(avant: dict[str, Any], apres: dict[str, Any], par: str, le: str) -> list[dict]:
    """Un élément {champ, ancienne, nouvelle, par, le} par champ réellement modifié (valeur absente = None)."""
    return [{"champ": cle, "ancienne": avant.get(cle), "nouvelle": apres.get(cle), "par": par, "le": le}
            for cle in dict.fromkeys([*apres, *avant]) if avant.get(cle) != apres.get(cle)]


def elements_manquants(nb_documents: int, avec_saisie: bool, extraction_conservee: bool, a_regenerer: bool,
                       form: dict | None = None) -> list[str]:
    """Ce qui reste à compléter : aucune donnée (ni document, ni chiffre, ni lecture déjà faite), les questions du formulaire
    `form` laissées sans réponse (si le formulaire est donné), et la mention « Rapport à régénérer » quand un rapport déjà
    généré ne correspond plus aux réponses. Seule l'absence de données empêche la génération : le conseiller décide du reste."""
    manquants = [] if nb_documents or avec_saisie or extraction_conservee else [ELEMENT_DONNEES]
    if form is not None:
        manquants += formulaire_incomplet(form)
    return [*manquants, REGENERER] if a_regenerer else manquants
