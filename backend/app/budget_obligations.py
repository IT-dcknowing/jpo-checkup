"""Check-up 360 — estimation indicative du minimum à payer en 2027 (impôts, taxes et cotisations connues).

Règles de la spécification du 9 décembre 2026 (« Estimation indicative du budget d'obligations 2027 »). Les taux, minimums
et plafonds sont dans `parametres_budget.json`, chacun avec sa référence : ce module n'en contient aucun.
Module autonome (bibliothèque standard seulement). Ce n'est pas une simulation fiscale complète : la TVA (collectée auprès
des clients), les cotisations CNPS (taux à confirmer par l'équipe sociale) et les taxes propres à une activité n'y figurent pas.

Entrée : un profil `{ca, regime, adherent_cga, commerce, station_service, effectif, masse_salariale, tva_exoneree,
etablissements, resultat}` (le résultat de l'exercice, facultatif, sert de base à la proforma IBIC). Sortie : lignes (montant annuel et échéances), total, équivalent par mois, économie d'une adhésion au centre.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

PARAMETRES = Path(__file__).with_name("parametres_budget.json")
ORDRE_REGIMES = ("TEE", "RME", "REEL_SIMPLIFIE", "REEL_NORMAL")
REELS = ("REEL_SIMPLIFIE", "REEL_NORMAL")


@lru_cache(maxsize=4)
def parametres(chemin: Path = PARAMETRES) -> dict:
    return json.loads(Path(chemin).read_text(encoding="utf-8"))


def arrondi(x: float, p: dict | None = None) -> int:
    """Au millier de francs le plus proche dès 100 000 F, à la centaine sinon (les chiffres affichés s'additionnent ; le spec donne 25 200 F de contributions pour un salarié)."""
    reg = (p or parametres())["arrondi"]
    pas = 1000 if abs(x) >= reg["au_millier_des"] else reg["sinon_a"]
    return int(abs(x) / pas + 0.5) * pas * (1 if x >= 0 else -1)


def regime_attendu(ca: float | None, p: dict | None = None) -> str | None:
    """Régime fixé par le chiffre d'affaires HT (CGI 2026)."""
    if ca is None:
        return None
    for regime, plafond in (p or parametres())["plafonds_regime"].items():
        if regime != "source" and ca <= plafond:
            return regime
    return "REEL_NORMAL"


def _regime(ca, declare, p, hypotheses) -> str | None:
    """Le régime déclaré, sauf s'il est trop léger pour le chiffre d'affaires : le minimum se calcule selon les textes."""
    attendu = regime_attendu(ca, p)
    if declare in ("TEE", "RME") and attendu in ORDRE_REGIMES and ORDRE_REGIMES.index(attendu) > ORDRE_REGIMES.index(declare):
        hypotheses.append("Votre chiffre d'affaires dépasse le plafond du régime déclaré : estimation faite au régime applicable.")
        return attendu
    return declare if declare in ORDRE_REGIMES else attendu


def _quarts(montant: int, dates: list[str], p: dict) -> dict[str, int]:
    return {d: arrondi(montant / len(dates), p) for d in dates}


def estimer(profil: dict, p: dict | None = None) -> dict:
    p = p or parametres()
    ca = profil.get("ca")
    cga = bool(profil.get("adherent_cga"))
    effectif = int(profil.get("effectif") or 0)
    hypotheses: list[str] = []
    lignes: list[dict] = []
    proforma: list[dict] = []  # une ligne par déclaration à préparer : base remplie, taux, impôt estimé (voir redaction_360.bloc_proforma)
    echeances: dict[str, dict] = {}  # code -> {"dates": {"MM-JJ": montant}} ou {"mensuel": montant}
    economie = None
    regime = _regime(ca, profil.get("regime"), p, hypotheses)
    if ca is None:
        hypotheses.append("Chiffre d'affaires non disponible : seuls les minimums légaux sont chiffrés.")

    def ligne(code, libelle, montant, source, detail=""):
        lignes.append({"code": code, "libelle": libelle, "montant": montant, "source": source, "detail": detail})

    # --- régimes de l'entreprenant et de la microentreprise
    if regime == "TEE" and ca is not None and ca >= p["tee"]["ca_min"]:
        taux = p["tee"]["taux_commerce"] if profil.get("commerce") else p["tee"]["taux"]
        plein = ca * taux
        montant = arrondi(plein / p["tee"]["diviseur_adherent_cga"] if cga else plein, p)
        if not cga:
            economie = arrondi(plein - plein / p["tee"]["diviseur_adherent_cga"], p)
        ligne("tee", "Taxe d'État de l'entreprenant", montant, p["tee"]["source"],
              f"{str(taux * 100).rstrip('0').rstrip('.').replace('.', ',')} % du chiffre d'affaires" + (", moitié pour un adhérent du centre" if cga else ""))
        echeances["tee_rme"] = {"dates": _quarts(montant, p["tee"]["echeances"], p)}
        proforma.append({"code": "tee", "declaration": "Déclaration TEE", "base_libelle": "Chiffre d'affaires", "base": ca, "taux": taux, "impot": montant,
                         "avec_cga": arrondi(plein / p["tee"]["diviseur_adherent_cga"], p), "deja_cga": cga, "a_confirmer": bool(p["tee"].get("a_confirmer"))})
    elif regime == "RME" and ca is not None:
        plein = ca * p["rme"]["taux"]
        montant = arrondi(ca * (p["rme"]["taux_adherent_cga"] if cga else p["rme"]["taux"]), p)
        if not cga:
            economie = arrondi(plein - ca * p["rme"]["taux_adherent_cga"], p)
        ligne("rme", "Impôt des microentreprises", montant, p["rme"]["source"],
              ("4" if cga else "6") + " % du chiffre d'affaires" + (" (adhérent du centre)" if cga else ""))
        echeances["tee_rme"] = {"dates": _quarts(montant, p["rme"]["echeances"], p)}
        proforma.append({"code": "rme", "declaration": "Déclaration DME", "base_libelle": "Chiffre d'affaires", "base": ca,
                         "taux": p["rme"]["taux_adherent_cga"] if cga else p["rme"]["taux"], "impot": montant,
                         "avec_cga": arrondi(ca * p["rme"]["taux_adherent_cga"], p), "deja_cga": cga, "a_confirmer": bool(p["rme"].get("a_confirmer"))})

    # --- régimes réels : impôt minimum forfaitaire et patente
    if regime in REELS:
        imf = p["imf"]
        coef = 1.0 if profil.get("tva_exoneree") else p["tva"]["coef"]
        plancher = imf["minimum_station_service"] if profil.get("station_service") else imf["minimum"]
        montant = arrondi(min(max((ca or 0) * coef * imf["taux"], plancher), imf["plafond"]), p)
        ligne("imf", "Impôt minimum forfaitaire", montant, imf["source"], "le plus élevé de 0,5 % du chiffre d'affaires TTC ou du minimum légal")
        echeances["imf"] = {"dates": _quarts(montant, imf["echeances"], p)}
        # Déclaration IBIC : seuls la base (résultat de l'exercice) et le minimum légal sont connus ; le taux n'est pas dans les données du cabinet.
        proforma.append({"code": "ibic", "declaration": "Déclaration IBIC", "base_libelle": "Résultat de l'exercice", "base": profil.get("resultat"),
                         "taux": p["ibic"]["taux"], "impot": None, "avec_cga": None, "deja_cga": False, "a_confirmer": bool(p["ibic"].get("a_confirmer"))})
        pc, pl = p["patente_chiffre_affaires"], p["patente_valeur_locative"]
        droit_ca = max((ca or 0) * pc["taux"], pc["minimum"])
        droit_loyer = droit_ca * pl["fraction_droit_chiffre_affaires"]
        ligne("patente", "Patente : chiffre d'affaires et valeur locative", arrondi(droit_ca + droit_loyer, p),
              pc["source"] + " ; " + pl["source"].split(" ; ")[0], "droit sur le chiffre d'affaires, plus le tiers de ce droit pour la valeur locative")
        proforma.append({"code": "patente", "declaration": "Patente et valeur locative", "base_libelle": "Chiffre d'affaires", "base": ca, "taux": pc["taux"], "impot": arrondi(droit_ca + droit_loyer, p),
                         "avec_cga": None, "deja_cga": False, "a_confirmer": False, "avec_valeur_locative": True})
        hypotheses.append("Patente : loyer non connu, un tiers du droit sur le chiffre d'affaires retenu"
                          + (" ; le droit sur la valeur locative s'ajoute pour chaque établissement." if profil.get("etablissements") else "."))

    # --- employeurs
    if effectif > 0:
        plancher = effectif * p["salaire_minimum_mensuel"]["valeur"] * 12
        lue = profil.get("masse_salariale") or 0
        masse = max(plancher, lue)
        hypotheses.append("Salaires : masse salariale lue dans vos comptes." if lue > plancher else
                          f"Salaires : {effectif} salarié{'s' if effectif > 1 else ''} au salaire minimum de "
                          f"{p['salaire_minimum_mensuel']['valeur']:,} F par mois (à confirmer).".replace(",", " "))
        contributions = arrondi(masse * p["contributions_employeur"]["taux"], p)
        ligne("contributions", "Contributions employeur", contributions, p["contributions_employeur"]["source"], "2,8 % de la masse salariale brute")
        ligne("its", "Impôt sur les salaires (ITS)", p["its"]["minimum"], p["its"]["source"], "0 F jusqu'à 75 000 F de salaire mensuel")
        cmu = effectif * p["cmu"]["par_personne_et_par_mois"] * 12
        ligne("cmu", "CMU", cmu, p["cmu"]["source"], f"{effectif} salarié{'s' if effectif > 1 else ''} à 1 000 F par mois")
        echeances["retenues"] = {"mensuel": arrondi(contributions / 12 + p["its"]["minimum"], p)}
        echeances["cmu"] = {"mensuel": arrondi(cmu / 12, p)}
    hypotheses.append("Hors TVA collectée, hors cotisations CNPS et hors taxes propres à votre activité (selon votre ministère de tutelle).")

    total = sum(l["montant"] for l in lignes)
    return {"lignes": lignes, "total": total, "par_mois": arrondi(total / 12, p) if total else 0, "economie_cga": economie,
            "proforma": proforma, "echeances": echeances, "hypotheses": hypotheses, "regime": regime, "adherent_cga": cga, "ca_connu": ca is not None,
            "mention": p["mention"], "version": p["version"]}
