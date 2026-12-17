"""Validation du dépôt (POST /api/diagnostics) : réponses du formulaire, chiffres saisis, avis ou attentes.

Tout est facultatif sauf l'identité du dossier (raison sociale, secteur, effectif, contact, type de client, jours de visite,
consentement). Un dépôt sans fichier ni chiffre saisi, ou dont des questions du formulaire sont restées vides
(ELEMENTS_FORMULAIRE), est enregistré « à compléter » : un conseiller le termine, aucun rapport ne part avant sa validation.
Le chiffre d'affaires exact (`ca_exact`) est facultatif et n'est PAS dans ELEMENTS_FORMULAIRE : il ne retient jamais un dossier.
Il en va de même de l'honoraire actuel du client (`honoraire_actuel`, {montant, periode}).
"""
from __future__ import annotations

from dataclasses import dataclass

from pydantic import ValidationError

from .schemas import Attentes, Avis, DepotForm, SaisieManuelle

ELEMENT_DONNEES = "Documents comptables ou chiffres"  # ce qui manque à un dépôt sans fichier ni montant saisi
# Réponses du formulaire dont l'absence retient le dossier pour un conseiller (« pas de rapport partiel » : le client ne reçoit
# rien avant qu'il soit complété, généré et validé). « Je ne sais pas » est une réponse ; seule une question laissée vide manque.
# Pas d'autre liste à tenir : pour retenir moins de dossiers, retirer une ligne ici.
ELEMENTS_FORMULAIRE = (
    ("forme_juridique", "Forme juridique"),
    ("tranche_ca", "Tranche de chiffre d'affaires"),
    ("factures_mois", "Factures émises par mois"),
    ("obligations", "Obligations (étape 3)"),
    ("financement", "Financement (étape 4)"),
    ("cap_2027", "Cap 2027 (étape 5)"),
)


def _repondu(valeur) -> bool:
    """Un bloc de réponses (dictionnaire) compte s'il contient au moins une réponse : `{}` ou des champs tous vides = sans réponse."""
    if isinstance(valeur, dict):
        return any(_repondu(v) for v in valeur.values())
    return valeur is not None and valeur != ""


def formulaire_incomplet(form: dict | DepotForm) -> list[str]:
    """Libellés des questions du formulaire restées sans réponse (dossier enregistré, au format du dépôt ou ancien)."""
    reponses = form if isinstance(form, dict) else form.model_dump(mode="json")
    return [libelle for cle, libelle in ELEMENTS_FORMULAIRE if not _repondu(reponses.get(cle))]


def mode_donnees(nb_fichiers: int, avec_saisie: bool) -> str:
    """fichiers, saisie ou mixte (sans fichier ni chiffre : « fichiers », le dossier reste à compléter)."""
    if nb_fichiers and avec_saisie:
        return "mixte"
    return "saisie" if avec_saisie else "fichiers"


class ErreursDepot(Exception):
    """Réponses invalides : `erreurs` au format du front, [{champ, msg}]."""

    def __init__(self, erreurs: list[dict]) -> None:
        super().__init__(f"{len(erreurs)} erreur(s) de validation")
        self.erreurs = erreurs


@dataclass
class DepotValide:
    form: DepotForm
    saisie: SaisieManuelle | None      # None si aucun montant saisi
    avis: Avis | None                  # clients actuels seulement
    attentes: Attentes | None          # prospects seulement

    def mode_donnees(self, nb_fichiers: int) -> str:
        return mode_donnees(nb_fichiers, bool(self.saisie))

    def elements_manquants(self, nb_fichiers: int) -> list[str]:
        """Ce qui retient le dossier : ni fichier ni chiffre, et les questions du formulaire laissées sans réponse."""
        donnees = [] if nb_fichiers or self.saisie else [ELEMENT_DONNEES]
        return [*donnees, *formulaire_incomplet(self.form)]


def _erreurs(e: ValidationError, prefixe: str = "") -> list[dict]:
    return [{"champ": ".".join(p for p in (prefixe, *map(str, x["loc"])) if p), "msg": x["msg"]} for x in e.errors()]


def valider_saisie(brut) -> SaisieManuelle | None:
    """Chiffres saisis (complétion par un conseiller) ; None si aucun montant. Lève ErreursDepot, champs préfixés « saisie_manuelle »."""
    try:
        saisie = SaisieManuelle.model_validate(brut or {})
    except ValidationError as e:
        raise ErreursDepot(_erreurs(e, "saisie_manuelle")) from e
    return None if saisie.vide else saisie


def valider(f: dict, email: str, jours: list[str]) -> DepotValide:
    """`f` : charge utile du front ; `email` : celui de la session (jamais celui du formulaire) ; `jours` : jours de visite
    déjà contrôlés. Lève ErreursDepot."""
    erreurs: list[dict] = []
    form = saisie = avis = attentes = None
    try:
        form = DepotForm(
            raison_sociale=f.get("raison_sociale"), ncc=f.get("ncc") or None, secteur=f.get("secteur"), effectif=f.get("effectif"),
            contact_nom=f.get("contact_nom"), contact_email=email, contact_telephone=f.get("contact_telephone"),
            type_client=f.get("type_client"), jour_evenement=jours[0], jours_visite=jours, regime_fiscal=f.get("regime_fiscal"),
            fne=f.get("fne"), dgi=f.get("statut_dgi"), cnps=f.get("statut_cnps"), its=f.get("statut_its"), cmu=f.get("statut_cmu"),
            disa=f.get("statut_disa"), tva_exoneree=str(f.get("tva_exoneree")).lower() == "true",
            consentement=str(f.get("consentement_artci")).lower() == "true", commune=f.get("commune"),
            forme_juridique=f.get("forme_juridique"), tranche_ca=f.get("tranche_ca"), factures_mois=f.get("factures_mois"),
            activite=f.get("activite") or {}, obligations=f.get("obligations"), financement=f.get("financement"),
            cap_2027=f.get("cap_2027"), ca_exact=f.get("ca_exact"), honoraire_actuel=f.get("honoraire_actuel"))
    except ValidationError as e:
        erreurs += _erreurs(e)
    if f.get("saisie_manuelle"):
        try:
            saisie = SaisieManuelle.model_validate(f["saisie_manuelle"])
        except ValidationError as e:
            erreurs += _erreurs(e, "saisie_manuelle")
    if form is not None:  # l'enquête ne concerne que les clients actuels, les attentes que les prospects : l'autre est ignoré
        cle, modele = ("attentes", Attentes) if form.type_client == "PROSPECT" else ("avis", Avis)
        if f.get(cle):
            try:
                repondu = modele.model_validate(f[cle])
                avis, attentes = (repondu, None) if cle == "avis" else (None, repondu)
            except ValidationError as e:
                erreurs += _erreurs(e, cle)
    if erreurs:
        raise ErreursDepot(erreurs)
    return DepotValide(form=form, saisie=None if saisie is None or saisie.vide else saisie, avis=avis, attentes=attentes)
