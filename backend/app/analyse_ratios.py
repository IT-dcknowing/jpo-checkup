"""Check-up 360 — calcul des ratios, des zones et du verdict de bancabilité.

Module autonome (Python 3.10+, bibliothèque standard seulement), à brancher dans
moteur_rapport.py. Il applique le référentiel « referentiel_ratios.json » :
formules, seuils et commentaires y sont paramétrés ; ce code ne contient aucun seuil.

Entrée : un dictionnaire de postes en F CFA (année N, et année N-1 pour le CA),
issus soit de l'extraction IA des fichiers, soit de la saisie manuelle.
Une valeur absente vaut None : le ratio est alors « non_evalue ».
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

REFERENTIEL = Path(__file__).with_name("referentiel_ratios.json")

POSTES = (
    "ca", "ca_n1", "ventes_marchandises", "achats", "personnel", "autres_charges",
    "impots_taxes", "dotations", "reprises", "charges_financieres", "charges_interets",
    "produits_financiers", "resultat_hao", "impot_resultat", "immobilisations",
    "stocks", "stocks_debut", "creances_clients", "autres_creances", "tresorerie_actif",
    "capitaux_propres", "capital_social", "dettes_financieres", "dettes_fournisseurs",
    "dettes_fiscales_sociales", "tresorerie_passif",
    # détail des dettes d'exploitation (balance, saisie) ; absents d'un document lu par l'IA : le moteur retombe sur « dettes_fiscales_sociales »
    "dettes_fiscales", "dettes_sociales", "dettes_associes", "autres_dettes",
)


def _div(a, b):
    if a is None or b in (None, 0):
        return None
    return a / b


def _sub(*xs):
    """a − b − c … ; None si un terme manque."""
    if any(x is None for x in xs):
        return None
    return xs[0] - sum(xs[1:])


def detail_bfr(g: dict, s: dict, detail_fs: bool) -> list[dict] | None:
    """Lignes du calcul du BFR, dans l'ordre où le client les lit : [{"cle", "libelle", "signe", "montant"}] ; None si le BFR n'est pas calculable.
    Sans détail fiscal / social (document lu par l'IA), une seule ligne « dettes fiscales et sociales »."""
    if s["bfr"] is None:
        return None
    lignes = [("stocks", "Stocks", "+", g["stocks"]), ("creances", "Créances", "+", g["creances_clients"] + g["autres_creances"]),
              ("fournisseurs", "Dettes fournisseurs", "-", g["dettes_fournisseurs"])]
    if detail_fs:
        lignes += [("fiscales", "Dettes fiscales", "-", g["dettes_fiscales"] or 0), ("sociales", "Dettes sociales", "-", g["dettes_sociales"] or 0)]
    else:
        lignes.append(("fiscales_sociales", "Dettes fiscales et sociales", "-", g["dettes_fiscales_sociales"]))
    lignes += [("associes", "Dettes envers les associés", "-", g["dettes_associes"]), ("autres", "Autres dettes", "-", g["autres_dettes"])]
    return [{"cle": c, "libelle": lib, "signe": sg, "montant": m} for c, lib, sg, m in lignes]


def soldes(p: dict) -> dict:
    """Soldes intermédiaires de gestion et bilan fonctionnel (SYSCOHADA)."""
    g = {k: p.get(k) for k in POSTES}
    for k in ("impots_taxes", "reprises", "produits_financiers", "resultat_hao", "autres_creances", "dettes_associes", "autres_dettes"):
        g[k] = g[k] or 0
    ventes = g["ventes_marchandises"] if g["ventes_marchandises"] is not None else g["ca"]
    s = {}
    s["marge_commerciale"] = _sub(ventes, g["achats"])
    s["ebe"] = _sub(g["ca"], g["achats"], g["personnel"], g["autres_charges"], g["impots_taxes"])
    s["rex"] = None if s["ebe"] is None or g["dotations"] is None else s["ebe"] + g["reprises"] - g["dotations"]
    if s["rex"] is None or g["charges_financieres"] is None or g["impot_resultat"] is None:
        s["resultat_net"] = None
    else:
        s["resultat_net"] = s["rex"] - g["charges_financieres"] + g["produits_financiers"] + g["resultat_hao"] - g["impot_resultat"]
    # CAFG, méthode additive simplifiée : résultat net + dotations − reprises
    s["cafg"] = None if s["resultat_net"] is None else s["resultat_net"] + g["dotations"] - g["reprises"]
    ress_stables = None if g["capitaux_propres"] is None or g["dettes_financieres"] is None else g["capitaux_propres"] + g["dettes_financieres"]
    s["fonds_roulement"] = _sub(ress_stables, g["immobilisations"])
    actif_circ = None if g["stocks"] is None or g["creances_clients"] is None else g["stocks"] + g["creances_clients"] + g["autres_creances"]
    # dettes fiscales et sociales : somme du détail quand il existe, sinon la ligne unique (document lu par l'IA, anciens résultats)
    detail_fs = g["dettes_fiscales"] is not None or g["dettes_sociales"] is not None
    fisc_soc = (g["dettes_fiscales"] or 0) + (g["dettes_sociales"] or 0) if detail_fs else g["dettes_fiscales_sociales"]
    passif_circ = None if g["dettes_fournisseurs"] is None or fisc_soc is None else g["dettes_fournisseurs"] + fisc_soc
    # BFR : stocks + créances − fournisseurs − dettes fiscales − dettes sociales − dettes d'associés − autres dettes. Les ratios de liquidité et
    # d'autonomie gardent leur définition (passif circulant sans associés ni autres dettes) : seul le BFR est détaillé.
    s["bfr"] = _sub(actif_circ, passif_circ, g["dettes_associes"], g["autres_dettes"])
    s["bfr_detail"] = detail_bfr(g, s, detail_fs)
    s["tresorerie_nette"] = _sub(g["tresorerie_actif"], g["tresorerie_passif"])
    s["actif_court_terme"] = None if actif_circ is None or g["tresorerie_actif"] is None else actif_circ + g["tresorerie_actif"]
    s["dettes_court_terme"] = None if passif_circ is None or g["tresorerie_passif"] is None else passif_circ + g["tresorerie_passif"]
    parts = (g["capitaux_propres"], g["dettes_financieres"], passif_circ, g["tresorerie_passif"])
    s["total_passif"] = None if any(x is None for x in parts) else sum(parts)
    s["_postes"] = g
    return s


def valeurs(p: dict, ref: dict) -> dict:
    s = soldes(p)
    g = s["_postes"]
    j = ref["jours_annee"]
    tva = ref["coef_tva"]
    pct = lambda a, b: None if _div(a, b) is None else 100 * a / b
    v = {
        "evolution_ca": None if g["ca_n1"] in (None, 0) or g["ca"] is None else 100 * (g["ca"] - g["ca_n1"]) / g["ca_n1"],
        "marge_commerciale": pct(s["marge_commerciale"], g["ventes_marchandises"] if g["ventes_marchandises"] is not None else g["ca"]),
        "taux_ebe": pct(s["ebe"], g["ca"]),
        "taux_rex": pct(s["rex"], g["ca"]),
        "marge_nette": pct(s["resultat_net"], g["ca"]),
        "cafg_ca": pct(s["cafg"], g["ca"]),
        "masse_salariale": pct(g["personnel"], g["ca"]),
        "fonds_roulement": s["fonds_roulement"],
        "bfr_jours": None if _div(s["bfr"], g["ca"]) is None else s["bfr"] / g["ca"] * j,
        "tresorerie_nette": s["tresorerie_nette"],
        "delai_clients": None if _div(g["creances_clients"], g["ca"]) is None else g["creances_clients"] / (g["ca"] * tva) * j,
        "delai_fournisseurs": None if _div(g["dettes_fournisseurs"], g["achats"]) is None else g["dettes_fournisseurs"] / (g["achats"] * tva) * j,
        "rotation_stocks": None,
        "bceao_resultat_net": s["resultat_net"],
        "bceao_liquidite_generale": _div(s["actif_court_terme"], s["dettes_court_terme"]),
        "bceao_capacite_remboursement": None,
        "bceao_rentabilite": pct(s["resultat_net"], g["ca"]),
        "bceao_autonomie_financiere": pct(g["capitaux_propres"], s["total_passif"]),
        "endettement": pct(g["dettes_financieres"], g["capitaux_propres"]),
        "couverture_interets": _div(s["rex"], g["charges_interets"] if g["charges_interets"] is not None else g["charges_financieres"]),
    }
    if g["stocks"] is not None and g["achats"]:
        stock_moyen = (g["stocks"] + g["stocks_debut"]) / 2 if g["stocks_debut"] is not None else g["stocks"]
        v["rotation_stocks"] = stock_moyen * j / g["achats"]
    if g["dettes_financieres"] is not None and s["cafg"] is not None:
        # CAFG ≤ 0 : ratio non respecté (aucune ressource propre pour rembourser)
        v["bceao_capacite_remboursement"] = g["dettes_financieres"] / s["cafg"] if s["cafg"] > 0 else float("inf")
    return v, s


def zone(r: dict, x) -> str:
    if x is None:
        return "non_evalue"
    bon, surv = r["seuils"]["bon"], r["seuils"]["surveiller"]
    if r["sens"] == "haut":
        return "bon" if x >= bon else ("surveiller" if x >= surv else "corriger")
    return "bon" if x <= bon else ("surveiller" if x <= surv else "corriger")


def cas_tresorerie(fr, bfr, tn) -> str | None:
    if None in (fr, bfr, tn):
        return None
    if fr > 0 and bfr >= 0 and tn >= 0:
        return "cas_equilibre"
    if fr > 0 and bfr < 0:
        return "cas_bfr_negatif"
    if fr > 0 and tn < 0:
        return "cas_risque_bancaire"
    if fr <= 0 and bfr < 0:
        return "cas_fr_et_bfr_negatifs"
    return "cas_tres_mauvais"


@dataclass
class Resultat:
    ratio: str
    libelle: str
    mesure: str
    valeur: float | None
    zone: str
    commentaire: str


@dataclass
class Analyse:
    ratios: list[Resultat] = field(default_factory=list)
    verdict: str = ""
    ratios_signature_respectes: int = 0
    capacite_endettement: float | None = None
    bfr: float | None = None
    bfr_detail: list[dict] | None = None  # lignes du calcul du BFR (voir detail_bfr)
    tresorerie_nette: float | None = None


def _fmt_m(x):
    return "—" if x is None else f"{x / 1e6:,.1f} M F".replace(",", " ").replace(".", ",")


def analyser(postes: dict, ref_path: Path = REFERENTIEL, coef_tva: float | None = None) -> Analyse:
    """`coef_tva` : remplace celui du référentiel (1 pour une entreprise exonérée de TVA, dont les délais se calculent hors taxe)."""
    ref = json.loads(Path(ref_path).read_text(encoding="utf-8"))
    if coef_tva is not None:
        ref["coef_tva"] = coef_tva
    v, s = valeurs(postes, ref)
    out = Analyse()
    for r in ref["ratios"]:
        x = v.get(r["id"])
        z = zone(r, x)
        com = r["commentaires"]
        if r["id"] == "tresorerie_nette":
            cle = cas_tresorerie(s["fonds_roulement"], s["bfr"], s["tresorerie_nette"])
            z = "non_evalue" if cle is None else ("bon" if cle in ("cas_equilibre", "cas_bfr_negatif") else "corriger")
            texte = com.get(cle, "") if cle else ""
        else:
            texte = com.get(z) or com.get("corriger" if z == "surveiller" else z, "")
        mont = {"bfr_jours": s["bfr"], "taux_ebe": s["ebe"], "marge_nette": s["resultat_net"],
                "cafg_ca": s["cafg"], "fonds_roulement": s["fonds_roulement"],
                "tresorerie_nette": s["tresorerie_nette"]}.get(r["id"], x)
        aff = "—" if x is None else ("plus de 99" if x == float("inf") else f"{x:.1f}".replace(".", ",").replace(",0", ""))
        texte = texte.replace("{x}", aff).replace("{m}", _fmt_m(abs(mont) if mont is not None else None))
        out.ratios.append(Resultat(r["id"], r["libelle"], r["mesure"], x, z, texte))
    # Verdict de bancabilité (cinq ratios BCEAO) — les obligations n'interviennent pas.
    par_id = {res.ratio: res for res in out.ratios}
    rn_ok = par_id["bceao_resultat_net"].zone == "bon"
    sig = [par_id[i].zone == "bon" for i in ("bceao_liquidite_generale", "bceao_capacite_remboursement",
                                              "bceao_rentabilite", "bceao_autonomie_financiere")]
    out.ratios_signature_respectes = sum(sig)
    if rn_ok and out.ratios_signature_respectes >= 3:
        out.verdict = "bancable"
    elif rn_ok and out.ratios_signature_respectes == 2:
        out.verdict = "bancable_a_renforcer"
    else:
        out.verdict = "pas_encore_bancable"
    out.bfr, out.bfr_detail, out.tresorerie_nette = s["bfr"], s["bfr_detail"], s["tresorerie_nette"]
    g = s["_postes"]
    if s["cafg"] is not None and g["dettes_financieres"] is not None and g["capitaux_propres"] is not None:
        cap = min(4 * s["cafg"] - g["dettes_financieres"], g["capitaux_propres"] - g["dettes_financieres"])
        out.capacite_endettement = cap if cap > 0 else 0.0
    return out
