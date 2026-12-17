"""Portefeuille du cabinet pour la JPO : fiche client pré-remplie, case « Venu », check-up KPI d'une page et offre Flow 2027.

Tout est calculé ici, sans IA : les chiffres viennent du dernier bilan ou du grand livre saisis par le conseiller.
Règle 2027 : « nécessaire mais pas obligatoire » ; le client ne prend que les applications utiles à son activité.
"""
from __future__ import annotations

import csv
import io
import re
import unicodedata
from datetime import date

from . import honoraires_calcules as hc

APPS = ("comptaflow", "sellflow", "rhflow", "legalflow", "taskflow")
NOMS_APPS = {"comptaflow": "ComptaFlow", "sellflow": "SellFlow", "rhflow": "RH Flow", "legalflow": "LegalFlow", "taskflow": "TaskFlow"}

PRESTATIONS = ("Tenue comptable", "Déclarations fiscales (TVA, impôts)", "États financiers (bilan)", "Paie et déclarations sociales (CNPS)",
               "Juridique", "Conseil")

# Fiche honoraires : missions du cabinet à cocher (un montant facultatif par rubrique), honoraire actuel, honoraire 2027
# (1 % du chiffre d'affaires de l'année + applications Flow, clients du cabinet) et adhésion CGA (perspective 2027).
# (code, titre, colonne de la fiche imprimée, libellé de PRESTATIONS correspondant, [(code mission, libellé)])
GROUPES_MISSIONS = (
    ("compta", "Comptabilité et assistance", "g", "Tenue comptable", (
        ("tenue", "Tenue de la comptabilité"), ("assistance", "Assistance comptable, révision"),
        ("situations", "Situations intermédiaires"), ("portail", "Portail client (accès en ligne)"))),
    ("etats", "États financiers (bilan annuel)", "g", "États financiers (bilan)", (
        ("bilan", "Bilan SYSCOHADA (actif, passif)"), ("resultat", "Compte de résultat"), ("tft", "Tableau des flux de trésorerie (TFT)"),
        ("annexes", "Notes annexes"), ("dsf", "DSF et dépôt des états financiers"), ("visa", "Visa de l'expert-comptable"))),
    ("juridique", "Juridique", "g", "Juridique", (
        ("secretariat", "Secrétariat juridique (AGO annuelle)"), ("statuts", "Modifications statutaires"),
        ("creation", "Création d'entreprise, formalités"))),
    ("fiscal", "Déclarations fiscales", "d", "Déclarations fiscales (TVA, impôts)", (
        ("tva", "TVA"), ("its", "ITS (impôt sur les salaires)"), ("ras", "Retenues à la source"), ("airsi", "AIRSI"),
        ("acomptes", "Acomptes d'impôt BIC / IS"), ("patente", "Patente"), ("foncier", "Impôt foncier"), ("tee", "TEE, impôt synthétique"))),
    ("social", "Social et ressources humaines", "d", "Paie et déclarations sociales (CNPS)", (
        ("paie", "Bulletins de paie"), ("cnps", "Déclarations CNPS"), ("fdfp", "FDFP (apprentissage, formation)"),
        ("disa", "DISA (salaires de l'année)"), ("rh", "Gestion RH (contrats, congés)"))),
    ("conseil", "Conseil et accompagnement", "d", "Conseil", (
        ("controles", "Assistance aux contrôles fiscaux"), ("conseil", "Conseil fiscal et de gestion"), ("autre", "Autre"))),
)
MISSIONS = {m: (g[0], lib) for g in GROUPES_MISSIONS for m, lib in g[4]}
DESC_APPS = {"comptaflow": "Comptabilité à jour en ligne, états et accès client.",
             "sellflow": "Ventes, achats, stock et factures normalisées DGI (FNE).",
             "rhflow": "Paie automatique, déclarations sociales (CNPS, ITS).",
             "legalflow": "Vie juridique : statuts, assemblées, registres.",
             "taskflow": "Suivi des demandes et des tâches avec le cabinet."}
TEXTES_HONORAIRES = {"interlocuteur": 120, "portail": 300, "remarques": 1000, "rempli_par": 120, "ca_exercice": 20}
GROUPES = {g[0]: g for g in GROUPES_MISSIONS}
MAX_LIGNES_CGA = 8
MAX_CA = 10_000_000_000_000
MAX_HONORAIRE = 100_000_000_000


def missions_publiques() -> list[dict]:
    """Liste servie au navigateur (fiche à remplir et fiche imprimée)."""
    return [{"code": g[0], "titre": g[1], "colonne": g[2], "missions": [{"code": m, "libelle": lib} for m, lib in g[4]]}
            for g in GROUPES_MISSIONS]


# Chiffres du dernier exercice, en FCFA (montants entiers). « sous_traitance » = prestataires externes refacturés au client.
MONTANTS = {
    "ca": "Chiffre d'affaires", "achats": "Achats de marchandises et matières", "sous_traitance": "Prestataires externes",
    "charges_externes": "Loyer, transport et services extérieurs", "charges_personnel": "Salaires et charges sociales",
    "impots_taxes": "Impôts et taxes", "autres_charges": "Autres charges", "resultat_net": "Résultat net",
    "tresorerie": "Trésorerie", "creances_clients": "Créances clients", "dettes_fournisseurs": "Dettes fournisseurs",
    "tva_collectee": "TVA collectée", "tva_deductible": "TVA déductible", "ca_fne": "CA facturé en FNE",
}
DEPENSES = ("achats", "sous_traitance", "charges_externes", "charges_personnel", "impots_taxes", "autres_charges")
TEXTES_CHIFFRES = {"exercice": 20, "meilleure_vente": 200, "tva_a_jour": 10}
TVA_A_JOUR = ("oui", "non", "inconnu")

TEXTES = {"raison_sociale": 200, "telephone": 60, "email_contact": 200, "ncc": 40, "secteur": 120, "forme_juridique": 40,
          "regime_fiscal": 40, "collaborateur": 120, "notes_appel": 500}
ENTIERS = {"effectif": 100_000, "honoraires_mensuels": 100_000_000_000, "honoraires_2027": 100_000_000_000, "numero": 1_000_000}
ENTRETIEN = {"commentaire": 1000, "perspectives_2027": 1000, "attentes": 1000, "suite": 500}
MAX_MONTANT = 10**15
EMAIL = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")


class Invalide(ValueError):
    def __init__(self, erreurs: list[str]) -> None:
        super().__init__("; ".join(erreurs))
        self.erreurs = erreurs


def cle(nom: str) -> str:
    """Clé d'import : majuscules sans accents ni ponctuation (« L'Atelier démo » → « LATELIERDEMO »)."""
    s = unicodedata.normalize("NFKD", nom or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def ligne_vide(raison_sociale: str) -> dict:
    return {"numero": None, "raison_sociale": raison_sociale, "cle": cle(raison_sociale), "telephone": None, "email_contact": None,
            "ncc": None, "secteur": None, "forme_juridique": None, "regime_fiscal": None, "effectif": None, "collaborateur": None,
            "notes_appel": None, "comptes_apps": {}, "prestations": [], "honoraires_mensuels": None, "honoraires_2027": None,
            "jour_prevu": None, "venu": False, "venu_le": None, "venu_par": None, "chiffres": {}, "entretien": {}, "offre": {},
            "honoraires": {}}


def _texte(v, n: int, champ: str, err: list[str]) -> str | None:
    if v is None:
        return None
    if not isinstance(v, str):
        err.append(f"{champ} : texte attendu")
        return None
    v = " ".join(v.split()) if n <= 200 else v.strip()
    if len(v) > n:
        err.append(f"{champ} : {n} caractères au plus")
        return None
    return v or None


def _entier(v, maxi: int, champ: str, err: list[str], mini: int = 0) -> int | None:
    if v is None or v == "":
        return None
    if isinstance(v, str):
        v = v.replace(" ", "").replace(" ", "").replace("\xa0", "")
        if re.fullmatch(r"-?\d+", v):
            v = int(v)
    if isinstance(v, bool) or not isinstance(v, int) or not mini <= v <= maxi:
        err.append(f"{champ} : nombre entier attendu")
        return None
    return v


def valider(body: dict) -> dict:
    """Champs modifiables d'une fiche (PATCH). Champ absent = inchangé ; null ou "" = effacé."""
    if not isinstance(body, dict):
        raise Invalide(["Corps JSON attendu"])
    err: list[str] = []
    out: dict = {}
    connus = set(TEXTES) | set(ENTIERS) | {"prestations", "jour_prevu", "chiffres", "entretien", "offre", "honoraires"}
    for k in body:
        if k not in connus:
            err.append(f"{k} : champ inconnu")
    for k, n in TEXTES.items():
        if k in body:
            out[k] = _texte(body[k], n, k, err)
    if "raison_sociale" in body and not out.get("raison_sociale"):
        err.append("raison_sociale : obligatoire")
    if out.get("email_contact") and not EMAIL.match(out["email_contact"]):
        err.append("email_contact : adresse invalide")
    for k, m in ENTIERS.items():
        if k in body:
            out[k] = _entier(body[k], m, k, err)
    if "prestations" in body:
        p = body["prestations"]
        if not isinstance(p, list) or len(p) > 12 or not all(isinstance(x, str) and 0 < len(x.strip()) <= 80 for x in p):
            err.append("prestations : liste de 12 libellés au plus")
        else:
            out["prestations"] = list(dict.fromkeys(x.strip() for x in p))
    if "jour_prevu" in body:
        j = body["jour_prevu"]
        try:
            out["jour_prevu"] = date.fromisoformat(j).isoformat() if j else None
        except (TypeError, ValueError):
            err.append("jour_prevu : date AAAA-MM-JJ attendue")
    if "chiffres" in body:
        out["chiffres"] = valider_chiffres(body["chiffres"], err)
    if "entretien" in body:
        out["entretien"] = valider_entretien(body["entretien"], err)
    if "offre" in body:
        out["offre"] = valider_offre(body["offre"], err)
    if "honoraires" in body:
        out["honoraires"] = valider_honoraires(body["honoraires"], err)
        # La fiche honoraires fait foi : honoraires actuels, prestations et applications retenues en découlent.
        ca = (out.get("chiffres") or {}).get("ca")
        calc = calcul_honoraires(out["honoraires"], ca_secours=ca)
        if calc["actuel_mensuel"] is not None:
            out["honoraires_mensuels"] = calc["actuel_mensuel"]
        if calc["base_2027_mensuel"] is not None:  # honoraires de base 2027 = 1 % du CA / 12
            out["honoraires_2027"] = calc["base_2027_mensuel"]
        groupes = {MISSIONS[m][0] for m, v in out["honoraires"]["missions"].items() if v["coche"]}
        if groupes:
            out["prestations"] = [g[3] for g in GROUPES_MISSIONS if g[0] in groupes]
        apps = [a for a in APPS if out["honoraires"]["apps"].get(a, {}).get("coche")]
        if apps or any("montant" in v for v in out["honoraires"]["apps"].values()):
            out["offre"] = {"apps": apps}
    if err:
        raise Invalide(err)
    return out


def _ligne_honoraire(v, champ: str, err: list[str], periode: bool) -> dict | None:
    if not isinstance(v, dict) or set(v) - {"coche", "periode", "montant", "libelle"}:
        err.append(f"{champ} : objet {{coche, periode, montant}} attendu")
        return None
    out: dict = {"coche": bool(v.get("coche"))}
    if v.get("coche") is not None and not isinstance(v.get("coche"), bool):
        err.append(f"{champ}.coche : true ou false")
    m = _entier(v.get("montant"), MAX_HONORAIRE, f"{champ}.montant", err)
    if m is not None:
        out["montant"] = m
    if periode:
        p = v.get("periode")
        if p not in (None, "", "M", "A"):
            err.append(f"{champ}.periode : M ou A")
        elif p:
            out["periode"] = p
        elif m is not None:
            out["periode"] = "M"
    if "libelle" in v:
        lib = _texte(v["libelle"], 80, f"{champ}.libelle", err)
        if lib:
            out["libelle"] = lib
    return out if (out["coche"] or len(out) > 1) else None


def valider_honoraires(h, err: list[str]) -> dict:
    """{"missions": {code: {coche}}, "groupes": {rubrique: {montant, periode}}, "actuel": {montant, periode}, "ca": entier,
    "apps": {code: {coche, montant}}, "autre_app": {...}, "cga": [{libelle, montant}], textes}. Les montants par mission des fiches
    du 17 décembre au matin restent acceptés (comptés dans l'honoraire actuel)."""
    out: dict = {"missions": {}, "apps": {}}
    if not isinstance(h, dict):
        err.append("honoraires : objet attendu")
        return out
    for k in set(h) - {"missions", "groupes", "apps", "autre_app", "actuel", "ca", "cga"} - set(TEXTES_HONORAIRES):
        err.append(f"honoraires.{k} : champ inconnu")
    ms = h.get("missions", {})
    if not isinstance(ms, dict):
        err.append("honoraires.missions : objet attendu")
        ms = {}
    for code, v in ms.items():
        if code not in MISSIONS:
            err.append(f"honoraires.missions.{code} : mission inconnue")
        elif (ligne := _ligne_honoraire(v, f"honoraires.missions.{code}", err, True)) is not None:
            out["missions"][code] = ligne
    gs = h.get("groupes", {})
    if not isinstance(gs, dict):
        err.append("honoraires.groupes : objet attendu")
        gs = {}
    for code, v in gs.items():
        if code not in GROUPES:
            err.append(f"honoraires.groupes.{code} : rubrique inconnue")
        elif (ligne := _ligne_honoraire(v, f"honoraires.groupes.{code}", err, True)) is not None and "montant" in ligne:
            out.setdefault("groupes", {})[code] = {"montant": ligne["montant"], "periode": ligne.get("periode", "M")}
    if h.get("actuel") is not None:
        if (ligne := _ligne_honoraire(h["actuel"], "honoraires.actuel", err, True)) is not None and "montant" in ligne:
            out["actuel"] = {"montant": ligne["montant"], "periode": ligne.get("periode", "M")}
    if (ca := _entier(h.get("ca"), MAX_CA, "honoraires.ca", err)) is not None:
        out["ca"] = ca
    cga = h.get("cga", [])
    if not isinstance(cga, list) or len(cga) > MAX_LIGNES_CGA:
        err.append(f"honoraires.cga : liste de {MAX_LIGNES_CGA} lignes au plus attendue")
        cga = []
    for i, v in enumerate(cga):
        if not isinstance(v, dict) or set(v) - {"libelle", "montant"}:
            err.append(f"honoraires.cga.{i} : objet {{libelle, montant}} attendu")
            continue
        lib = _texte(v.get("libelle"), 80, f"honoraires.cga.{i}.libelle", err)
        m = _entier(v.get("montant"), MAX_HONORAIRE, f"honoraires.cga.{i}.montant", err)
        if lib or m is not None:
            out.setdefault("cga", []).append({"libelle": lib, "montant": m})
    aps = h.get("apps", {})
    if not isinstance(aps, dict):
        err.append("honoraires.apps : objet attendu")
        aps = {}
    for code, v in aps.items():
        if code not in APPS:
            err.append(f"honoraires.apps.{code} : application inconnue")
        elif (ligne := _ligne_honoraire(v, f"honoraires.apps.{code}", err, False)) is not None:
            out["apps"][code] = ligne
    if h.get("autre_app") is not None:
        if (ligne := _ligne_honoraire(h["autre_app"], "honoraires.autre_app", err, False)) is not None:
            out["autre_app"] = ligne
    for k, n in TEXTES_HONORAIRES.items():
        if (t := _texte(h.get(k), n, f"honoraires.{k}", err)) is not None:
            out[k] = t
    return out


def _annuel(lignes) -> int | None:
    m = [v["montant"] for v in lignes if v.get("montant") is not None]
    if not m:
        return None
    return sum(v["montant"] * (1 if v.get("periode") == "A" else 12) for v in lignes if v.get("montant") is not None)


def calcul_honoraires(h: dict | None, ca_secours=None, actuel_mensuel_secours=None) -> dict:
    """Totaux de la fiche.
    - Honoraire actuel (ce que le client paie aujourd'hui) : montant saisi (« actuel »), sinon somme des montants par rubrique
      (mensuels x 12 + annuels), sinon l'honoraire mensuel déjà connu du portefeuille. Mensuel = annuel / 12.
    - Honoraire 2027 des clients du cabinet : 1 % du chiffre d'affaires de l'année (barème de honoraires_calcules : minimum
      60 000 F par an, sur devis au-delà de 200 M F de CA), plus le socle des applications (10 000 F par mois,
      honoraires_calcules.SOCLE_APPLICATIONS_MENSUEL), plus les applications cochées (montants mensuels).
      Le CA vient de la fiche, sinon des chiffres du client (saisis ou reportés de l'analyse de la balance).
    - Adhésion CGA : total des lignes de la répartition."""
    h = h or {}
    if h.get("actuel"):
        actuel_annuel, source_actuel = _annuel([h["actuel"]]), "fiche"
    else:
        lignes = list((h.get("groupes") or {}).values()) + [v for v in (h.get("missions") or {}).values() if v.get("coche")]
        actuel_annuel, source_actuel = _annuel(lignes), "rubriques"
        if actuel_annuel is None and isinstance(actuel_mensuel_secours, int) and actuel_mensuel_secours > 0:
            actuel_annuel, source_actuel = 12 * actuel_mensuel_secours, "portefeuille"
    if actuel_annuel is None:
        source_actuel = None
    actuel_mensuel = hc.mensualiser(actuel_annuel)
    ca, source_ca = h.get("ca"), "fiche"
    if not ca:
        ca, source_ca = hc.chiffre_d_affaires(ca_secours), "chiffres"
    if not ca:
        source_ca = None
    bareme = hc.calculer(ca, None) if ca else {"statut": "A_CALCULER", "annuel": None, "mensuel": None, "minimum_applique": False}
    base_annuel, base_mensuel = bareme["annuel"], bareme["mensuel"]
    lignes = list((h.get("apps") or {}).values()) + ([h["autre_app"]] if h.get("autre_app") else [])
    apps = [v["montant"] for v in lignes if v.get("coche") and v.get("montant") is not None]
    apps_mensuel = sum(apps) if apps else None
    socle = hc.SOCLE_APPLICATIONS_MENSUEL  # socle des applications, 10 000 F par mois, compté dans l'honoraire 2027
    h_mensuel = None if base_mensuel is None else base_mensuel + socle + (apps_mensuel or 0)
    h_annuel = None if base_annuel is None else base_annuel + 12 * (socle + (apps_mensuel or 0))
    cga = [v["montant"] for v in (h.get("cga") or []) if v.get("montant") is not None]
    return {"actuel_mensuel": actuel_mensuel, "actuel_annuel": actuel_annuel, "source_actuel": source_actuel,
            "ca": ca, "source_ca": source_ca, "statut_2027": bareme["statut"], "minimum_applique": bareme["minimum_applique"],
            "base_2027_annuel": base_annuel, "base_2027_mensuel": base_mensuel, "socle_mensuel": socle, "apps_mensuel": apps_mensuel,
            "h2027_mensuel": h_mensuel, "h2027_annuel": h_annuel,
            "ecart_mensuel": None if h_mensuel is None or actuel_mensuel is None else h_mensuel - actuel_mensuel,
            "cga_total": sum(cga) if cga else None,
            "missions_cochees": sum(1 for v in (h.get("missions") or {}).values() if v.get("coche"))}


def valider_chiffres(c, err: list[str]) -> dict:
    if not isinstance(c, dict):
        err.append("chiffres : objet attendu")
        return {}
    out: dict = {}
    for k, v in c.items():
        if k in MONTANTS:
            mini = -MAX_MONTANT if k in ("resultat_net", "tresorerie") else 0
            n = _entier(v, MAX_MONTANT, f"chiffres.{k}", err, mini)
            if n is not None:
                out[k] = n
        elif k in TEXTES_CHIFFRES:
            t = _texte(v, TEXTES_CHIFFRES[k], f"chiffres.{k}", err)
            if k == "tva_a_jour" and t and t not in TVA_A_JOUR:
                err.append("chiffres.tva_a_jour : oui, non ou inconnu")
            elif t:
                out[k] = t
        else:
            err.append(f"chiffres.{k} : champ inconnu")
    return out


def valider_entretien(e, err: list[str]) -> dict:
    if not isinstance(e, dict):
        err.append("entretien : objet attendu")
        return {}
    out: dict = {}
    for k, v in e.items():
        if k == "note_collaboration":
            n = _entier(v, 5, "entretien.note_collaboration", err, 1)
            if n is not None:
                out[k] = n
        elif k in ENTRETIEN:
            t = _texte(v, ENTRETIEN[k], f"entretien.{k}", err)
            if t:
                out[k] = t
        else:
            err.append(f"entretien.{k} : champ inconnu")
    return out


def valider_offre(o, err: list[str]) -> dict:
    if not isinstance(o, dict) or set(o) - {"apps"}:
        err.append("offre : objet {apps: [...]} attendu")
        return {}
    apps = o.get("apps", [])
    if not isinstance(apps, list) or not all(a in APPS for a in apps):
        err.append("offre.apps : " + ", ".join(APPS))
        return {}
    return {"apps": [a for a in APPS if a in apps]}


def valider_tarifs(body) -> dict[str, int | None]:
    if not isinstance(body, dict):
        raise Invalide(["Corps JSON attendu"])
    err: list[str] = []
    out: dict[str, int | None] = {}
    for k, v in body.items():
        if k not in APPS:
            err.append(f"{k} : application inconnue")
        else:
            out[k] = _entier(v, 100_000_000_000, k, err)
    if err:
        raise Invalide(err)
    return out


# ---------------------------------------------------------------- import du portefeuille (CSV exporté du fichier de suivi)
COLONNES_IMPORT = {"numero": "numero", "n°": "numero", "num": "numero", "raison_sociale": "raison_sociale", "entreprise": "raison_sociale",
                   "telephone": "telephone", "numero de telephone": "telephone", "collaborateur": "collaborateur",
                   "collaborateurs": "collaborateur", "notes_appel": "notes_appel", "deja appele": "notes_appel", "venu": "venu",
                   "jour_prevu": "jour_prevu", "email_contact": "email_contact", "email": "email_contact", "ncc": "ncc",
                   **{a: a for a in APPS}, "rh flow": "rhflow"}


def _entete(h: str) -> str:
    h = unicodedata.normalize("NFKD", h or "").encode("ascii", "ignore").decode().strip().lower().lstrip("﻿")
    return COLONNES_IMPORT.get(h, COLONNES_IMPORT.get(h.replace("_", " "), ""))


def lire_import(texte: str) -> tuple[list[dict], list[str]]:
    """Lignes valides (dict partiel + « cle ») et erreurs (numéro de ligne). Séparateur ; , ou tabulation détecté."""
    texte = texte.lstrip("﻿")
    premiere = texte.split("\n", 1)[0]
    sep = max(";,\t", key=premiere.count)
    lecteur = csv.reader(io.StringIO(texte), delimiter=sep)
    entetes = [_entete(h) for h in next(lecteur, [])]
    if "raison_sociale" not in entetes:
        raise Invalide(["Colonne « entreprise » ou « raison_sociale » introuvable"])
    lignes, erreurs = [], []
    for i, brut in enumerate(lecteur, start=2):
        rec = {entetes[j]: v.strip() for j, v in enumerate(brut) if j < len(entetes) and entetes[j]}
        if not any(rec.values()):
            continue
        err: list[str] = []
        nom = _texte(rec.get("raison_sociale"), 200, "entreprise", err)
        if not nom:
            erreurs.append(f"ligne {i} : entreprise manquante")
            continue
        ligne: dict = {"raison_sociale": nom, "cle": cle(nom)}
        if not ligne["cle"]:
            erreurs.append(f"ligne {i} : nom d'entreprise illisible")
            continue
        for k in ("telephone", "collaborateur", "notes_appel", "ncc"):
            v = _texte(rec.get(k), TEXTES[k], k, err)
            if v:
                ligne[k] = v
        mail = _texte(rec.get("email_contact"), 200, "email", err)
        if mail and EMAIL.match(mail):
            ligne["email_contact"] = mail
        num = _entier(rec.get("numero"), 1_000_000, "numero", err)
        if num is not None:
            ligne["numero"] = num
        if (rec.get("venu") or "").lower() in ("oui", "1", "true", "x"):
            ligne["venu"] = True
        if rec.get("jour_prevu"):
            try:
                ligne["jour_prevu"] = date.fromisoformat(rec["jour_prevu"]).isoformat()
            except ValueError:
                err.append("jour_prevu : date AAAA-MM-JJ attendue")
        comptes = {a: rec[a][:200] for a in APPS if rec.get(a)}
        if comptes:
            ligne["comptes_apps"] = comptes
        if err:
            erreurs.append(f"ligne {i} : " + "; ".join(err))
            continue
        lignes.append(ligne)
    return lignes, erreurs


def fusion_import(existante: dict, ligne: dict) -> dict:
    """Mise à jour d'une fiche existante : l'import complète, il n'efface jamais ce qu'un conseiller a saisi."""
    maj: dict = {}
    for k, v in ligne.items():
        if k in ("cle", "raison_sociale"):
            continue
        if k == "comptes_apps":
            fus = {**v, **(existante.get("comptes_apps") or {})}
            if fus != (existante.get("comptes_apps") or {}):
                maj[k] = fus
        elif k == "venu":
            if not existante.get("venu"):
                maj[k] = True
        elif k == "notes_appel":
            if v != existante.get(k):
                maj[k] = v  # le suivi d'appel du fichier est le plus récent
        elif existante.get(k) in (None, ""):
            maj[k] = v
    return maj


# ---------------------------------------------------------------- check-up KPI d'une page
def _pct(a: float, b: float) -> float | None:
    return round(100 * a / b, 1) if b else None


def fiche_kpi(c: dict) -> dict:
    ch = c.get("chiffres") or {}
    ca = ch.get("ca")
    depenses = [(k, ch[k]) for k in DEPENSES if ch.get(k)]
    total_dep = sum(v for _, v in depenses)
    resultat = ch.get("resultat_net")
    resultat_estime = False
    if resultat is None and ca is not None and depenses:
        resultat, resultat_estime = ca - total_dep, True
    k: dict = {"exercice": ch.get("exercice"), "ca": ca, "resultat": resultat, "resultat_estime": resultat_estime, "verdict": None,
               "marge_pct": None, "reste_pour_100": None, "marge_propre": None, "marge_propre_pct": None, "depenses": [],
               "meilleure_vente": ch.get("meilleure_vente"), "tresorerie": ch.get("tresorerie"), "delai_clients_j": None,
               "tva_a_payer": None, "tva_a_jour": ch.get("tva_a_jour"), "ecart_fne": None, "ecart_fne_pct": None, "complet": bool(ca)}
    if ca:
        if resultat is not None:
            k["marge_pct"] = _pct(resultat, ca)
            k["reste_pour_100"] = round(100 * resultat / ca)
            k["verdict"] = "rentable" if k["marge_pct"] >= 2 else "deficitaire" if k["marge_pct"] < -2 else "equilibre"
        if ch.get("sous_traitance"):
            k["marge_propre"] = ca - ch["sous_traitance"]
            k["marge_propre_pct"] = _pct(k["marge_propre"], ca)
        if ch.get("creances_clients") is not None:
            k["delai_clients_j"] = round(360 * ch["creances_clients"] / ca)
        if ch.get("ca_fne") is not None:
            k["ecart_fne"] = ca - ch["ca_fne"]
            k["ecart_fne_pct"] = _pct(k["ecart_fne"], ca)
    k["depenses"] = [{"poste": MONTANTS[p], "montant": v, "pct_ca": _pct(v, ca) if ca else None}
                     for p, v in sorted(depenses, key=lambda x: -x[1])[:3]]
    if ch.get("tva_collectee") is not None or ch.get("tva_deductible") is not None:
        k["tva_a_payer"] = (ch.get("tva_collectee") or 0) - (ch.get("tva_deductible") or 0)
    k["conseils"] = conseils(k, ch)
    return k


def _f(n: int) -> str:
    return f"{n:,}".replace(",", " ") + " F"


def conseils(k: dict, ch: dict) -> list[str]:
    out: list[str] = []
    if k["verdict"] == "deficitaire" and k["depenses"]:
        out.append(f"L'activité perd de l'argent : revoir les prix de vente ou réduire le premier poste, {k['depenses'][0]['poste'].lower()}.")
    if k["marge_propre_pct"] is not None and k["marge_propre_pct"] < 50:
        out.append(f"La part reversée aux prestataires est forte : il vous reste {_f(k['marge_propre'])} sur votre chiffre d'affaires. "
                   "Suivre cette marge propre et voir avec le cabinet comment facturer et déclarer la part des prestataires.")
    if k["ecart_fne_pct"] is not None and abs(k["ecart_fne_pct"]) >= 5:
        out.append(f"Écart de {_f(abs(k['ecart_fne']))} entre le chiffre d'affaires déclaré et celui des factures normalisées (FNE) : "
                   "à régulariser avant un contrôle (SellFlow émet les factures normalisées).")
    if k["tva_a_jour"] == "non":
        out.append("Les déclarations de TVA ne sont pas à jour : les régulariser pour éviter les pénalités.")
    if k["delai_clients_j"] is not None and k["delai_clients_j"] > 60:
        out.append(f"Vos clients vous paient en {k['delai_clients_j']} jours en moyenne : relancer les factures en retard.")
    if k["tresorerie"] is not None and k["tresorerie"] < 0:
        out.append("La trésorerie est négative : prévoir les encaissements et décaissements des trois prochains mois.")
    if ch.get("charges_personnel") and k["ca"] and k["ca"] > 0 and ch["charges_personnel"] / k["ca"] > 0.4:
        out.append("Les salaires pèsent plus de 40 % du chiffre d'affaires : vérifier l'organisation et la paie (RH Flow).")
    if len(out) < 3 and k["verdict"] == "rentable":
        out.append(f"Activité rentable : il vous reste {k['reste_pour_100']} F pour 100 F vendus. Garder ce niveau en suivant les chiffres chaque mois.")
    if len(out) < 3:
        out.append("Tenir la comptabilité à jour chaque mois pour suivre ces chiffres en temps réel (ComptaFlow).")
    return out[:3]


# ---------------------------------------------------------------- offre 2027
def recommandations(c: dict) -> list[dict]:
    ch = c.get("chiffres") or {}
    comptes = c.get("comptes_apps") or {}
    prest = " ".join(c.get("prestations") or []).lower()
    secteur = (c.get("secteur") or "").lower()
    k = fiche_kpi(c)
    rec = [{"code": "comptaflow", "statut": "recommande", "raison": "Comptabilité à jour, envoyée automatiquement, avec votre accès client."}]
    if comptes.get("sellflow") or (k["ecart_fne_pct"] is not None and abs(k["ecart_fne_pct"]) >= 5) or "factur" in prest or \
            re.search(r"commerce|distrib|boutique|vente|negoce|négoce", secteur):
        rec.append({"code": "sellflow", "statut": "recommande", "raison": "Ventes, achats et factures normalisées DGI (FNE) ; vos produits les plus vendus."})
    else:
        rec.append({"code": "sellflow", "statut": "optionnel", "raison": "Utile si vous émettez des factures normalisées (FNE) ou gérez un stock."})
    if comptes.get("rhflow") or (c.get("effectif") or 0) > 0 or ch.get("charges_personnel") or "paie" in prest:
        rec.append({"code": "rhflow", "statut": "recommande", "raison": "Paie automatique et déclarations sociales (CNPS, ITS), écritures passées dans ComptaFlow."})
    else:
        rec.append({"code": "rhflow", "statut": "optionnel", "raison": "Utile dès que vous déclarez des salariés."})
    rec.append({"code": "legalflow", "statut": "recommande" if "juridique" in prest or comptes.get("legalflow") else "optionnel",
                "raison": "Vie juridique de l'entreprise : statuts, assemblées, registres."})
    rec.append({"code": "taskflow", "statut": "optionnel", "raison": "Suivi des demandes et des tâches avec le cabinet."})
    for r in rec:
        r["nom"] = NOMS_APPS[r["code"]]
    return rec


def offre_chiffree(c: dict, tarifs: dict[str, dict]) -> dict:
    """Honoraires actuels face à l'offre 2027 (honoraires de base + socle des applications + applications choisies). Prix inconnu = « à compléter »."""
    recs = recommandations(c)
    choisies = (c.get("offre") or {}).get("apps")
    if choisies is None:
        choisies = [r["code"] for r in recs if r["statut"] == "recommande"]
    lignes, manquants = [], []
    saisis = (c.get("honoraires") or {}).get("apps") or {}
    for code in choisies:
        prix = (saisis.get(code) or {}).get("montant")
        if prix is None:
            prix = (tarifs.get(code) or {}).get("prix_mensuel")
        if prix is None:
            manquants.append(NOMS_APPS[code])
        lignes.append({"code": code, "nom": NOMS_APPS[code], "prix_mensuel": prix})
    base = c.get("honoraires_2027")
    if base is None:
        manquants.insert(0, "honoraires de base 2027")
    socle = hc.SOCLE_APPLICATIONS_MENSUEL
    total = None if manquants else base + socle + sum(x["prix_mensuel"] for x in lignes)
    actuel = c.get("honoraires_mensuels")
    return {"recommandations": recs, "choisies": choisies, "lignes": lignes, "honoraires_actuels": actuel, "honoraires_base_2027": base,
            "socle_mensuel": socle, "total_2027": total, "a_completer": manquants, "ecart": None if total is None or actuel is None else total - actuel,
            "prestations": c.get("prestations") or []}


def plan_ligne(c: dict, tarifs: dict[str, dict]) -> dict:
    o = offre_chiffree(c, tarifs)
    return {"numero": c.get("numero"), "entreprise": c["raison_sociale"], "collaborateur": c.get("collaborateur"),
            "venu": "oui" if c.get("venu") else "non", "ce_que_fait_le_cabinet": ", ".join(o["prestations"]) or "à compléter",
            "honoraires_actuels": o["honoraires_actuels"] if o["honoraires_actuels"] is not None else "à compléter",
            "applications_2027": " + ".join(x["nom"] for x in o["lignes"]),
            "honoraires_base_2027": o["honoraires_base_2027"] if o["honoraires_base_2027"] is not None else "à compléter",
            "total_2027": o["total_2027"] if o["total_2027"] is not None else "à compléter",
            "a_completer": ", ".join(o["a_completer"]), "note_collaboration": (c.get("entretien") or {}).get("note_collaboration"),
            "perspectives_2027": (c.get("entretien") or {}).get("perspectives_2027")}
