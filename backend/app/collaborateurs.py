"""Parcours JPO (nouvelle logique) : collaborateurs du cabinet qui font les check-ups.

Le super admin (compte conseiller complet, éventuellement restreint par JPO_SUPER_ADMINS) crée les collaborateurs et leur
attribue des entreprises du portefeuille. Un collaborateur se connecte avec son identifiant et son mot de passe ; il ne voit
que ses entreprises et n'a accès, côté API, qu'aux routes de la page client du Parcours JPO pour ces entreprises.
La route standard (Diagnostics, Satisfaction, Chartes d'honoraires) ne leur est jamais ouverte.

Mots de passe : empreinte scrypt (security.hash_password), jamais gardée ni journalisée en clair.
"""
from __future__ import annotations

import re
import secrets
import unicodedata

from .security import hash_password

COOKIE = "ck_collab"
JETON = "jpo-collab"            # type de jeton signé (différent de celui des conseillers)
PREFIXE = "collab:"             # acteur dans le journal et dans maj_par : « collab:identifiant »
STATUTS = ("a_faire", "en_cours", "termine")
MOT_DE_PASSE_MIN = 12
IDENTIFIANT = re.compile(r"^[a-z0-9][a-z0-9._@+-]{2,119}$")
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
# Routes de la page client du Parcours JPO ouvertes à un collaborateur pour une entreprise qui lui est attribuée
# (gabarit de la route FastAPI : toute route future sous /api/admin/portefeuille/{pid} en profite, fiche ou analyse)
GABARIT_CLIENT = "/api/admin/portefeuille/{pid}"
# Routes sans entreprise, sans donnée client enregistrée : liste filtrée, recalcul d'analyse, fiche vierge
LIBRES = {("GET", "/api/admin/portefeuille"), ("POST", "/api/admin/analyse/vue"), ("POST", "/api/admin/analyse"),
          ("GET", "/api/admin/fiche-description/vierge"), ("GET", "/api/admin/tarifs")}
COLONNES = "id,identifiant,nom,noms_portefeuille,actif,derniere_connexion,cree_le,cree_par,maj_le"


class Invalide(ValueError):
    pass


def norm(s) -> str:
    s = unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def acteur(identifiant: str) -> str:
    return f"{PREFIXE}{identifiant}"


def est_collaborateur(user: str) -> bool:
    return str(user or "").startswith(PREFIXE)


def acces_route(methode: str, gabarit: str, params: dict) -> tuple[bool, str | None]:
    """(ouverte, id de l'entreprise visée) pour un collaborateur connecté, d'après le gabarit de la route appelée.
    Tout le reste de /api/admin (route standard, import, export, tarifs) lui est fermé."""
    if (methode, gabarit) in LIBRES:
        return True, None
    if gabarit == GABARIT_CLIENT or gabarit.startswith(GABARIT_CLIENT + "/"):
        pid = str(params.get("pid") or "")
        if re.fullmatch(_UUID, pid):
            return True, pid
    return False, None


def mot_de_passe_genere() -> str:
    """Mot de passe de 16 caractères sans caractères ambigus, à remettre au collaborateur (montré une seule fois)."""
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(16))


def _mot_de_passe(v) -> str:
    if not isinstance(v, str) or len(v) < MOT_DE_PASSE_MIN or len(v) > 200:
        raise Invalide(f"mot_de_passe : {MOT_DE_PASSE_MIN} caractères au moins")
    if v.strip() != v:
        raise Invalide("mot_de_passe : pas d'espace au début ni à la fin")
    return v


def _noms(v) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        v = v.split(",")
    if not isinstance(v, list):
        raise Invalide("noms_portefeuille : liste de noms")
    out = [str(x).strip()[:120] for x in v if str(x).strip()]
    if len(out) > 10:
        raise Invalide("noms_portefeuille : 10 noms au plus")
    return out


def valider_creation(payload: dict) -> dict:
    """{identifiant, nom, mot_de_passe, noms_portefeuille?} -> ligne à insérer (mot de passe haché)."""
    if not isinstance(payload, dict):
        raise Invalide("objet JSON attendu")
    identifiant = str(payload.get("identifiant") or "").strip().lower()
    if not IDENTIFIANT.match(identifiant):
        raise Invalide("identifiant : 3 à 120 caractères, lettres minuscules, chiffres, point, tiret, @ (par exemple prenom.nom)")
    nom = str(payload.get("nom") or "").strip()
    if not 1 <= len(nom) <= 120:
        raise Invalide("nom : obligatoire (120 caractères au plus)")
    return {"identifiant": identifiant, "nom": nom, "noms_portefeuille": _noms(payload.get("noms_portefeuille")),
            "mot_de_passe": hash_password(_mot_de_passe(payload.get("mot_de_passe")))}


def valider_modification(payload: dict, version: int) -> dict:
    """Champs modifiables : nom, noms_portefeuille, actif, mot_de_passe. Nouveau mot de passe ou désactivation : sessions fermées."""
    if not isinstance(payload, dict):
        raise Invalide("objet JSON attendu")
    v: dict = {}
    if "nom" in payload:
        nom = str(payload.get("nom") or "").strip()
        if not 1 <= len(nom) <= 120:
            raise Invalide("nom : obligatoire (120 caractères au plus)")
        v["nom"] = nom
    if "noms_portefeuille" in payload:
        v["noms_portefeuille"] = _noms(payload["noms_portefeuille"])
    if "actif" in payload:
        if not isinstance(payload["actif"], bool):
            raise Invalide("actif : true ou false")
        v["actif"] = payload["actif"]
        if not payload["actif"]:
            v["jeton_version"] = version + 1
    if "mot_de_passe" in payload:
        v["mot_de_passe"] = hash_password(_mot_de_passe(payload["mot_de_passe"]))
        v["jeton_version"] = version + 1
    if not v:
        raise Invalide("rien à modifier")
    return v


def ids_entreprises(v) -> list[str]:
    if not isinstance(v, list) or not v or len(v) > 500:
        raise Invalide("portefeuille_ids : liste de 1 à 500 identifiants")
    ids = list(dict.fromkeys(str(x) for x in v))
    if not all(re.fullmatch(_UUID, x) for x in ids):
        raise Invalide("portefeuille_ids : identifiant invalide")
    return ids


def correspondances(clients: list[dict], collaborateurs: list[dict], attribues: set[str]) -> dict[str, str]:
    """Pré-remplissage : entreprise libre -> collaborateur dont le nom (ou un nom du portefeuille) est celui écrit dans la
    colonne « collaborateur » du fichier de suivi. Un nom qui désigne plusieurs collaborateurs n'est pas utilisé."""
    noms: dict[str, set[str]] = {}
    for c in collaborateurs:
        if not c.get("actif", True):
            continue
        for n in [c["nom"], *(c.get("noms_portefeuille") or [])]:
            if k := norm(n):
                noms.setdefault(k, set()).add(c["id"])
    out = {}
    for cl in clients:
        if cl["id"] in attribues:
            continue
        ids = noms.get(norm(cl.get("collaborateur")))
        if ids and len(ids) == 1:
            out[cl["id"]] = next(iter(ids))
    return out


def vue_collaborateur(c: dict, attributions: list[dict]) -> dict:
    """Collaborateur tel que le super admin le voit : jamais l'empreinte du mot de passe."""
    a = [x for x in attributions if x["collaborateur_id"] == c["id"]]
    compte = {k: sum(1 for x in a if x["statut"] == k) for k in STATUTS}
    return {k: c.get(k) for k in COLONNES.split(",")} | {"nb_entreprises": len(a), "par_statut": compte}
