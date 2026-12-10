"""Check-up 360 — conformité : le socle (impôts, FNE, régime, CNPS, CMU) et les 15 obligations élargies de l'étape 3.

Le socle est noté par `moteur_rapport.score_conformite` (4 blocs de 25 points) ; ce module y ajoute les obligations élargies
(inspection du travail, mairie, greffe, commerce, industrie, CIAPOL, douanes, ARTCI) et prépare les lignes du rapport.

Pondération (à valider par l'expert-comptable du cabinet) :
  - note finale = 60 % socle + 40 % obligations élargies ;
  - chaque groupe d'obligations pèse son poids (inspection du travail 30, greffe 25, mairie 15, commerce 10, industrie 5,
    CIAPOL 5, douanes 5, ARTCI 5) et sa note est la part de ses points « fait » ;
  - « Pas concerné » et « Je ne sais pas » (ou pas de réponse) ne comptent pas : ils ne baissent pas la note, mais les
    « Je ne sais pas » sont signalés « à vérifier » pour l'entretien ;
  - sans aucune réponse élargie, la note est celle du socle (comportement d'avant la mise à jour du 9 décembre 2026).
Une obligation en retard ne rend jamais l'entreprise « non bancable » : ce module ne touche pas au verdict de bancabilité.
"""
from __future__ import annotations

ND = "NON_DISPONIBLE"
POIDS_SOCLE, POIDS_ELARGI = 0.6, 0.4

# code : (libellé du formulaire, court : « il faut … », à faire, application Flow)
OBLIGATIONS = {
    "it_contrats": ("Contrats de travail écrits et déclarés", "les contrats de travail", "écrire et déclarer les contrats de travail", "RH Flow"),
    "it_registre": ("Registre de l'employeur", "le registre de l'employeur", "tenir à jour le registre de l'employeur", "RH Flow"),
    "it_visite_medicale": ("Visite médicale annuelle", "la visite médicale", "organiser la visite médicale annuelle des salariés", "RH Flow"),
    "it_reglement": ("Règlement intérieur", "le règlement intérieur", "déposer le règlement intérieur", "RH Flow"),
    "it_delegues": ("Délégués du personnel", "les délégués du personnel", "faire élire les délégués du personnel", "RH Flow"),
    "mairie_taxes": ("Taxes communales de l'année", "les taxes communales", "payer les taxes communales de l'année", "Legal Flow"),
    "mairie_enseigne": ("Enseigne déclarée à la mairie", "l'enseigne", "déclarer l'enseigne à la mairie", "Legal Flow"),
    "greffe_rccm": ("Registre du commerce (RCCM)", "le registre du commerce", "mettre à jour le registre du commerce (RCCM)", "Legal Flow"),
    "greffe_be": ("Bénéficiaires effectifs", "le registre des bénéficiaires effectifs", "mettre à jour le registre des bénéficiaires effectifs", "Legal Flow"),
    "greffe_ag": ("Assemblée annuelle et procès-verbal", "l'assemblée annuelle", "tenir l'assemblée annuelle et déposer le procès-verbal", "Legal Flow"),
    "greffe_etats": ("États financiers déposés au greffe", "le dépôt des états financiers", "déposer les états financiers au greffe", "Legal Flow"),
    "commerce_prix": ("Prix affichés", "l'affichage des prix", "afficher les prix en point de vente", "Legal Flow"),
    "commerce_metrologie": ("Instruments de mesure vérifiés", "la vignette des instruments de mesure", "faire vérifier les balances et instruments de mesure", "Legal Flow"),
    "pme_agrement": ("Attestation ou agrément PME", "l'attestation PME", "renouveler l'attestation PME", "Legal Flow"),
    "industrie_autorisation": ("Autorisation d'exploitation industrielle", "l'autorisation industrielle", "renouveler l'autorisation d'exploitation industrielle", "Legal Flow"),
    "ciapol_installation": ("Installation classée déclarée", "la déclaration de l'installation classée", "déclarer l'installation classée", "Legal Flow"),
    "ciapol_redevance": ("Redevance environnementale", "la redevance environnementale", "payer la redevance environnementale de l'année", "Legal Flow"),
    "douane_code": ("Code importateur ou exportateur", "le code importateur ou exportateur", "mettre à jour le code importateur ou exportateur", "Legal Flow"),
    "douane_dedouanements": ("Dédouanements réglés", "les dédouanements en suspens", "régler les dédouanements en suspens", "Legal Flow"),
    "artci_declaration": ("Données personnelles (ARTCI)", "la déclaration à l'ARTCI", "déclarer le traitement des données à l'ARTCI", "Legal Flow"),
}

# (code, intitulé, poids, obligations) dans l'ordre du formulaire
GROUPES = (
    ("inspection", "Inspection du travail", 30, ("it_contrats", "it_registre", "it_visite_medicale", "it_reglement", "it_delegues")),
    ("mairie", "Mairie", 15, ("mairie_taxes", "mairie_enseigne")),
    ("greffe", "Tribunal de commerce (greffe)", 25, ("greffe_rccm", "greffe_be", "greffe_ag", "greffe_etats")),
    ("commerce", "Ministère du Commerce", 10, ("commerce_prix", "commerce_metrologie")),
    ("industrie", "Industrie et PME", 5, ("pme_agrement", "industrie_autorisation")),
    ("ciapol", "Environnement (CIAPOL)", 5, ("ciapol_installation", "ciapol_redevance")),
    ("douanes", "Douanes", 5, ("douane_code", "douane_dedouanements")),
    ("artci", "Données personnelles (ARTCI)", 5, ("artci_declaration",)),
)

COULEURS = {"A_JOUR": "vert", "EN_RETARD": "rouge", "ACTIVE": "vert", "NON_APPLICABLE": "vert", "EN_COURS_ACTIVATION": "orange", "NON_ACTIVE": "rouge"}


def concerne(code: str, effectif: int, activite: dict) -> bool:
    """L'obligation s'applique-t-elle à ce profil (même règle d'affichage que le formulaire) ?"""
    if code.startswith("it_"):
        return effectif > 0 and (effectif >= 10 if code == "it_reglement" else effectif >= 11 if code == "it_delegues" else True)
    if code.startswith("ciapol_"):
        return bool(activite.get("classee"))
    if code.startswith("douane_"):
        return bool(activite.get("import_export"))
    return True


def _groupes(reponses: dict, effectif: int, activite: dict) -> list[dict]:
    """Un groupe par administration dont au moins une obligation concerne le profil. Sans aucune réponse (dépôt antérieur à la mise à
    jour du 9 décembre 2026), il n'y a rien à noter ni à signaler."""
    out = []
    if not reponses:
        return out
    for code, titre, poids, codes in GROUPES:
        faits, pas_faits, inconnus = [], [], []
        for c in codes:
            r = reponses.get(c)
            if r == "PAS_CONCERNE":
                continue
            if r == "FAIT":
                faits.append(c)
            elif r == "PAS_FAIT":
                pas_faits.append(c)
            elif concerne(c, effectif, activite):  # « Je ne sais pas », ou question laissée sans réponse
                inconnus.append(c)
        if not (faits or pas_faits or inconnus):
            continue
        evalues = len(faits) + len(pas_faits)
        out.append({"code": code, "titre": titre, "poids": poids, "faits": faits, "pas_faits": pas_faits, "inconnus": inconnus,
                    "part": len(faits) / evalues if evalues else None})
    return out


COURTS = {"inspection": "Inspection du travail", "mairie": "Mairie", "greffe": "Greffe", "commerce": "Commerce", "industrie": "Industrie et PME",
          "ciapol": "CIAPOL", "douanes": "Douanes", "artci": "ARTCI"}


def _ligne_groupe(g: dict) -> dict:
    """Ligne du rapport pour un groupe d'obligations : pastille et phrase courte. `court` et `n` servent à regrouper les lignes quand la page est pleine."""
    base = {"nom": g["titre"], "groupe": True, "court": COURTS[g["code"]], "n": len(g["pas_faits"])}
    if g["pas_faits"]:
        noms = [OBLIGATIONS[c][1] for c in g["pas_faits"]]
        reste = f" et {len(noms) - 2} autre{'s' if len(noms) > 3 else ''}" if len(noms) > 2 else ""
        return {**base, "couleur": "rouge", "mot": "À régulariser", "detail": ", ".join(noms[:2]) + reste}
    if g["inconnus"]:
        return {**base, "couleur": "gris", "mot": "À vérifier", "detail": "à confirmer ensemble lors de l'entretien"}
    return {**base, "couleur": "vert", "mot": "En règle", "detail": ""}


def _non_conformes_socle(d: dict) -> list[dict]:
    c = d["ia"]["conformite"]
    soc = c.get("obligations_sociales", {})
    out = []
    if c["dgi"]["statut"] == "EN_RETARD":
        out.append(dict(code="dgi", nom="les déclarations fiscales", titre="Déclarations fiscales en retard", court="les déclarations fiscales sont en retard",
                        faire="déposer les déclarations en retard", appli="ComptaFlow", socle=True))
    if c["cnps"]["statut"] == "EN_RETARD":
        out.append(dict(code="cnps", nom="les cotisations CNPS", titre="CNPS en retard", court="les cotisations CNPS sont en retard",
                        faire="payer l'arriéré CNPS", appli="RH Flow", socle=True))
    if soc.get("cmu") == "EN_RETARD":
        out.append(dict(code="cmu", nom="la CMU", titre="CMU en retard", court="la CMU est en retard",
                        faire="régulariser la CMU, puis la déclarer chaque mois à notre date", appli="RH Flow", socle=True))
    if c["fne"]["statut"] in ("NON_ACTIVE", "EN_COURS_ACTIVATION"):
        out.append(dict(code="fne", nom="la facture électronique (FNE)", titre="Facture électronique (FNE) non activée", court="la facture électronique (FNE) n'est pas activée",
                        faire="activer la FNE auprès de la DGI et facturer en électronique", appli="Sellflow", socle=True))
    for x, court in (("its", "l'ITS est en retard"), ("disa", "la DISA n'est pas déposée")):  # anciennes réponses : ces questions ne sont plus posées
        if soc.get(x) == "EN_RETARD":
            out.append(dict(code=x, nom="l'ITS" if x == "its" else "la DISA", titre=f"{x.upper()} en retard", court=court, faire=f"régulariser {x.upper()}", appli="RH Flow", socle=True))
    return out


def _lignes_socle(d: dict, socle: dict) -> list[dict]:
    """Lignes du rapport pour le socle : impôts, régime, CNPS, CMU, FNE."""
    c = d["ia"]["conformite"]
    soc = c.get("obligations_sociales", {})
    mots = {"A_JOUR": "À jour", "EN_RETARD": "En retard"}
    lignes = []
    dgi = c["dgi"]["statut"]
    lignes.append({"nom": "Impôts (DGI)", "couleur": COULEURS.get(dgi, "gris"), "mot": mots.get(dgi, "À vérifier"), "detail": ""})
    pts = socle["lignes"][2]["pts"]
    regime = socle["lignes"][2]["statut"]
    lignes.append({"nom": "Régime fiscal", "couleur": "vert" if pts == 25 else "orange" if pts >= 18 else "rouge" if pts else "gris",
                   "mot": "Cohérent" if pts == 25 else "À revoir" if pts >= 5 else "À vérifier",
                   "detail": regime if regime != ND else ""})
    for nom, statut in (("CNPS", c["cnps"]["statut"]), ("CMU", soc.get("cmu", ND))):
        lignes.append({"nom": nom, "couleur": COULEURS.get(statut, "gris"), "mot": mots.get(statut, "À vérifier"), "detail": ""})
    fne = c["fne"]["statut"]
    lignes.append({"nom": "Facture électronique (FNE)", "couleur": COULEURS.get(fne, "gris"),
                   "mot": {"ACTIVE": "Activée", "NON_ACTIVE": "Non activée", "EN_COURS_ACTIVATION": "En cours d'activation", "NON_APPLICABLE": "Non concernée"}.get(fne, "À vérifier"),
                   "detail": ""})
    return lignes


def evaluer(d: dict, socle: dict) -> dict:
    """Note de conformité, lignes du rapport et points à traiter. `socle` : résultat de moteur_rapport.score_conformite.
    Le dictionnaire renvoyé reprend les clés du socle (score, grade, lignes, alertes, risque_redressement, regime_attendu)."""
    f = d.get("formulaire") or {}
    effectif = int((d.get("entreprise") or {}).get("effectif") or 0)
    groupes = _groupes(f.get("obligations") or {}, effectif, f.get("activite") or {})
    notes = [(g["poids"], g["part"]) for g in groupes if g["part"] is not None]
    elargi = round(sum(p * x for p, x in notes) / sum(p for p, _ in notes) * 100) if notes else None
    score = socle["score"] if elargi is None else round(POIDS_SOCLE * socle["score"] + POIDS_ELARGI * elargi)
    lignes = list(socle["lignes"]) + [
        {"nom": g["titre"], "statut": "FAIT" if not g["pas_faits"] and not g["inconnus"] else "PAS_FAIT" if g["pas_faits"] else ND,
         "pts": round(g["poids"] * g["part"]), "max": g["poids"],
         "commentaire": "Toutes les obligations sont en règle." if g["part"] == 1 and not g["inconnus"] else _ligne_groupe(g)["detail"]}
        for g in groupes if g["part"] is not None]
    non_conformes = _non_conformes_socle(d)
    alertes = list(socle["alertes"])
    for g in groupes:
        for c in g["pas_faits"]:
            libelle, court, faire, appli = OBLIGATIONS[c]
            non_conformes.append(dict(code=c, nom=court, titre=libelle + " à régulariser", court=f"{court} à régulariser", faire=faire, appli=appli, socle=False))
            alertes.append(("warn", f"{g['titre']} : {court} à régulariser."))
    a_verifier = [OBLIGATIONS[c][0] for g in groupes for c in g["inconnus"]]
    grade = "A" if score >= 80 else "B" if score >= 60 else "C" if score >= 40 else "D"
    return {**socle, "score": score, "grade": grade, "lignes": lignes, "alertes": alertes, "risque_redressement": score < 50,
            "score_socle": socle["score"], "score_elargi": elargi, "groupes": groupes, "non_conformes": non_conformes,
            "a_verifier": a_verifier, "lignes_rapport": _lignes_socle(d, socle) + [_ligne_groupe(g) for g in groupes]}
