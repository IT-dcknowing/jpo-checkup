"""Enquête de satisfaction (clients actuels), attentes (prospects) et cap 2027 : ligne de la table `satisfaction`.

La table ne se lit que par le serveur (service_role) ; l'onglet « Satisfaction » de l'espace conseillers passe par l'API admin.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta

from .schemas import Attentes, Avis, DepotForm

# type de client du formulaire -> offre actuelle enregistrée (les prospects n'en ont pas)
OFFRE = {"ACTUEL": "CGA", "REACTIVER": "CABINET", "PROSPECT": None}


def ligne(form: DepotForm, rapport_id: str, user_id: str, avis: Avis | None, attentes: Attentes | None) -> dict | None:
    """Ligne à insérer, ou None si le visiteur n'a rien répondu. `avis` ne concerne que les clients actuels et `attentes`
    que les prospects : l'autre est ignoré."""
    client = form.type_client != "PROSPECT"
    avis = avis if client and avis and avis.repondu else None
    attentes = attentes if not client and attentes and attentes.repondu else None
    cap = form.cap_2027 if form.cap_2027 and (form.cap_2027.categorie or form.cap_2027.phrase) else None
    if not (avis or attentes or cap):
        return None
    row = {"rapport_id": rapport_id, "user_id": user_id, "jour_evenement": form.jour_evenement, "type_client": form.type_client,
           "offre_actuelle": OFFRE[form.type_client]}
    if avis:
        row |= avis.model_dump()
    if attentes:
        row |= attentes.model_dump()
    if cap:
        row |= {"cap_2027_categorie": cap.categorie, "cap_2027_phrase": cap.phrase}
    return row


# ------------------------------------------------------------------ lecture : onglet « Satisfaction » de l'espace conseillers
ROUGE_NOTE_GLOBALE = 2       # note globale de 1 ou 2 : alerte
ROUGE_RECOMMANDATION = 6     # recommandation de 0 à 6 (critique) avec accord de recontact : alerte
ECHEANCE_RAPPEL = timedelta(hours=48)
CHAMPS_AVIS = ("note_globale", "note_recommandation", "points_forts", "points_forts_libre", "a_ameliorer", "a_ameliorer_libre",
               "attentes_2027")
CHAMPS_ATTENTES = ("attentes_cabinet", "comptable_actuel", "manque_actuel", "souhaite_rdv")


def _renseigne(v) -> bool:
    return v is not None and v != [] and v != ""


def est_reponse(row: dict) -> bool:
    """Vrai si la ligne porte une enquête (client) ou des attentes (prospect), pas seulement le cap 2027."""
    champs = CHAMPS_ATTENTES if row.get("type_client") == "PROSPECT" else CHAMPS_AVIS
    return any(_renseigne(row.get(c)) for c in champs)


def alerte(row: dict) -> bool:
    """À rappeler sous 48 h : note globale basse, ou recommandation critique chez un client qui accepte d'être recontacté.
    (La colonne SQL alerte_dirigeant est plus stricte : l'accord de recontact y est exigé dans les deux cas.)"""
    globale, reco = row.get("note_globale"), row.get("note_recommandation")
    return (globale is not None and globale <= ROUGE_NOTE_GLOBALE) or \
        (reco is not None and reco <= ROUGE_RECOMMANDATION and bool(row.get("accord_recontact")))


def reponse(row: dict, rapport: dict | None) -> dict:
    """Réponse mise en forme pour l'API ; `rapport` (référence, e-mail, formulaire) peut manquer : dossier purgé après 30 jours."""
    rapport = rapport or {}
    form = rapport.get("formulaire") or {}
    return {
        "ref": rapport.get("reference"), "entreprise": form.get("raison_sociale"), "type_client": row.get("type_client"),
        "offre": row.get("offre_actuelle"), "collaborateur": row.get("collaborateur"),
        "note_globale": row.get("note_globale"), "note_recommandation": row.get("note_recommandation"),
        "points_forts": row.get("points_forts") or [], "points_forts_libre": row.get("points_forts_libre"),
        "a_ameliorer": row.get("a_ameliorer") or [], "a_ameliorer_libre": row.get("a_ameliorer_libre"),
        "attentes_2027": row.get("attentes_2027"), "accord_recontact": bool(row.get("accord_recontact")),
        "attentes_cabinet": row.get("attentes_cabinet") or [], "comptable_actuel": row.get("comptable_actuel"),
        "manque_actuel": row.get("manque_actuel"), "souhaite_rdv": row.get("souhaite_rdv"),
        "cap_2027_categorie": row.get("cap_2027_categorie"), "cap_2027_phrase": row.get("cap_2027_phrase"),
        "jour": str(row["jour_evenement"]) if row.get("jour_evenement") else None, "cree_le": row.get("created_at"),
        "alerte": alerte(row),
    }


def a_rappeler(rep: dict, rapport: dict | None) -> dict:
    """Alerte à traiter : la réponse, l'échéance du rappel et, si le client a accepté d'être recontacté, ses coordonnées."""
    form = (rapport or {}).get("formulaire") or {}
    out = dict(rep)
    try:
        out["rappel_avant"] = (datetime.fromisoformat(str(rep["cree_le"])) + ECHEANCE_RAPPEL).isoformat()
    except (TypeError, ValueError):
        out["rappel_avant"] = None
    out["contact"] = ({"nom": form.get("contact_nom"), "telephone": form.get("contact_telephone"), "email": (rapport or {}).get("email")}
                      if rep["accord_recontact"] else None)
    return out


def _compter(listes) -> list[dict]:
    n = Counter(code for liste in listes for code in liste)
    return [{"code": code, "n": nb} for code, nb in sorted(n.items(), key=lambda x: (-x[1], x[0]))]


def synthese(reps: list[dict]) -> dict:
    """Chiffres de l'onglet. Parts de recommandation calculées sur les réponses qui donnent une note de 0 à 10 (comme la vue
    SQL satisfaction_synthese) : recommandent = 9 ou 10, critiques = 0 à 6."""
    notes = [r["note_globale"] for r in reps if r["note_globale"] is not None]
    recos = [r["note_recommandation"] for r in reps if r["note_recommandation"] is not None]
    part = lambda n: round(100 * n / len(recos), 1) if recos else None
    return {
        "nb": len(reps), "note_moyenne": round(sum(notes) / len(notes), 2) if notes else None,
        "part_recommande": part(sum(1 for n in recos if n >= 9)), "part_critique": part(sum(1 for n in recos if n <= 6)),
        "points_forts": _compter(r["points_forts"] for r in reps), "a_ameliorer": _compter(r["a_ameliorer"] for r in reps),
        "attentes_2027": [r["attentes_2027"] for r in reps if r["attentes_2027"]],
        "attentes_prospects": _compter(r["attentes_cabinet"] for r in reps),
        "rdv_demandes": sum(1 for r in reps if r["souhaite_rdv"]),
    }


def vue_dossier(row: dict | None) -> dict | None:
    """Réponses du visiteur d'un dossier pour la fiche conseiller : {type: "avis" | "attentes", ...réponses}, ou None s'il n'a
    rien répondu (le cap 2027 se lit dans le formulaire)."""
    if not row or not est_reponse(row):
        return None
    prospect = row.get("type_client") == "PROSPECT"
    champs = CHAMPS_ATTENTES if prospect else (*CHAMPS_AVIS, "accord_recontact")
    return {"type": "attentes" if prospect else "avis", **{c: row.get(c) for c in champs}}
