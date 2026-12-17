"""Check-up 360 — rédaction du rapport « Le Dossier sur mesure » en Markdown balisé (6 pages), en langage simple.

Page 1 prise de mesures · 2 Performance · 3 Conformité (planning et budget minimum 2027) · 4 Bancabilité · 5 La retouche
(cap 2027, proposition, décision) · 6 Annexe, le détail des mesures. Le Markdown est mis en page par word/md_vers_word.js.

Tout est déduit des calculs (moteur_rapport, analyse_ratios, conformite_360, budget_obligations, planning_obligations) : aucun
chiffre, aucun seuil ni aucune date n'est écrit ici. L'IA ne décide de rien ; le conseiller relit avant l'envoi.
`compact` (0 à 2) retire des lignes quand le rapport dépasse 6 pages.
"""
from __future__ import annotations

import json

from . import analyse_ratios, budget_obligations, conformite_360, honoraires_calcules, planning_obligations

MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
CONTACT = "27 22 42 14 43 · 07 67 13 19 93 · portaildck.dc-knowing.com"
MESURE_PAR = "[Collaborateur]"  # à remplacer dans le Word par le nom du conseiller : le dossier de données ne le contient pas
MENTION_DONNEES = {"saisie": "Établi sur vos déclarations, sans examen de documents.",
                   "mixte": "Établi sur vos documents, complétés par des chiffres que vous avez déclarés."}
MERCI_AVIS = "Merci d'avoir donné votre avis sur notre relation : il nourrit notre travail pour 2027."
REGIMES = {"TEE": "TEE", "RME": "microentreprise", "REEL_SIMPLIFIE": "réel simplifié", "REEL_NORMAL": "réel normal"}
ZONES = {"bon": ("vert", "Bon"), "surveiller": ("orange", "À surveiller"), "corriger": ("rouge", "À corriger"), "non_evalue": ("gris", "Non évalué")}
BANCABILITE = {"bancable": "Bancable", "bancable_a_renforcer": "Bancable à renforcer", "pas_encore_bancable": "Pas encore bancable"}
CAP = {  # catégorie du cap 2027 -> (libellé, comment le cabinet accompagne)
    "vendre_plus": ("Vendre plus", "Un budget 2027 mois par mois et un suivi mensuel de vos ventes et de votre marge."),
    "gagner_plus": ("Gagner plus", "Un suivi de la marge et de la trésorerie chaque mois, et l'analyse de vos prix d'achat et de vente."),
    "mise_en_regle": ("Vous mettre en règle", "La régularisation de vos obligations, puis vos déclarations faites chaque mois à notre date."),
    "financement": ("Obtenir un financement", "Le montage de votre dossier de financement pour votre banque, avec les pièces à réunir."),
    "ouvrir_investir": ("Ouvrir ou investir", "Le dossier de financement de votre investissement et la déclaration du nouvel établissement."),
    "recruter": ("Recruter", "Votre recrutement et votre paie dans RH Flow, avec les déclarations sociales à notre date."),
    "organisation": ("Mieux vous organiser", "Un budget 2027, un tableau de bord mensuel et les applications Flow pour tenir vos comptes et vos ventes."),
}
SOCLE_COURRIER = {  # socle d'applications du courrier d'honoraires, repris tel que le courrier le dit (NON_PRECISE : rien n'est dit)
    "OFFERT": "Socle applications : 10 000 F par mois, offert d'avril à juin 2027, à payer dès juillet 2027.",
    "INCLUS": "Socle applications : inclus."}
LIBELLE_2027 = {"MAINTIEN": "Honoraire mensuel maintenu en 2027", "PROPOSITION": "Honoraire mensuel proposé"}
SOURCE_CA = {  # d'où vient le chiffre d'affaires de l'honoraire calculé (honoraires_calcules.calculer, clé « source »)
    "DECLARE": "Chiffre d'affaires que vous avez indiqué.", "DOCUMENTS": "Chiffre d'affaires lu dans vos documents.",
    "SAISIE": "Chiffre d'affaires tiré de vos chiffres saisis."}
CASES_PAR_DEFAUT = "J'accepte la proposition | Je souhaite un échange | Je réfléchis"
BESOIN = {"TRESORERIE": "trésorerie", "EQUIPEMENT": "équipement", "MARCHE": "marché ou commande", "AUTRE": "autre besoin"}
MESURES_PAGE2 = ("evolution_ca", "marge_commerciale", "taux_ebe", "marge_nette", "delai_clients", "delai_fournisseurs", "tresorerie_nette", "endettement")
GROUPES_ANNEXE = (("performance", "Performance"), ("structure", "Structure et trésorerie"), ("bancabilite", "Bancabilité"))


# ------------------------------------------------------------------ formats
def nombre(x, dec=1) -> str:
    s = f"{x:,.{dec}f}".replace(",", " ").replace(".", ",")
    return s[: -(dec + 1)] if dec and s.endswith("," + "0" * dec) else s


def francs(x) -> str:
    """125 000 000 -> « 125 M F » ; 450 000 -> « 450 000 F » ; négatif avec le vrai signe moins."""
    if x is None:
        return "n.d."
    a = abs(x)
    s = f"{nombre(a / 1e6, 0 if a >= 1e8 else 1)} M F" if a >= 1e6 else f"{nombre(round(a, -2), 0)} F"
    return ("−" if x < 0 and round(a) else "") + s


def pourcent(x, signe=False) -> str:
    return ("+" if signe and x > 0 else "−" if x < 0 else "") + nombre(abs(x)) + " %"


def duree(j) -> str:
    for lim, txt in [(10, "moins de dix jours"), (20, "deux à trois semaines"), (38, "un mois"), (52, "un mois et demi"), (68, "deux mois"),
                     (83, "deux mois et demi"), (98, "trois mois"), (130, "quatre mois")]:
        if j < lim:
            return txt
    return f"plus de {round(j / 30)} mois"


def date_fr(iso: str) -> str:
    a, mo, j = iso[:10].split("-")
    return f"{'1er' if int(j) == 1 else int(j)} {MOIS[int(mo) - 1]} {a}"


def nette(s) -> str:
    """Texte sûr pour une cellule de tableau ou une ligne de Markdown."""
    return " ".join(str(s).replace("|", "/").split())


def liste(noms: list[str]) -> str:
    return noms[0] if len(noms) == 1 else ", ".join(noms[:-1]) + " et " + noms[-1]


def mot_zone(zone: str) -> str:
    couleur, mot = ZONES[zone]
    return f"{{{couleur}}} {mot}"


def majuscule(s: str) -> str:
    """Première lettre en capitale, le reste inchangé (les sigles CMU, FNE restent des sigles)."""
    return s[:1].upper() + s[1:]


def minuscule(s: str) -> str:
    return s[:1].lower() + s[1:]


def francs_pleins(x) -> str:
    """4 517 000 -> « 4 517 000 F » (le budget s'additionne : chiffres entiers)."""
    return ("−" if x < 0 else "") + nombre(abs(x), 0) + " F"


def ref_court(l: dict) -> str:
    """Référence du texte pour une ligne du budget : « CGI art. 265 à 267 et 285, art. 278 » ; sans article du CGI, le détail."""
    source = l["source"]
    if not source.startswith("CGI"):
        return l["detail"]
    s = source.split(" : ")[0].split(" (")[0].replace("CGI 2026, ", "").replace(" ; ", ", ")
    return "CGI " + s


# ------------------------------------------------------------------ ratios
_REF: dict | None = None


def referentiel() -> dict:
    global _REF
    if _REF is None:
        _REF = {r["id"]: r for r in json.loads(analyse_ratios.REFERENTIEL.read_text(encoding="utf-8"))["ratios"]}
    return _REF


def par_id(analyse: dict | None, k: dict | None = None) -> dict:
    """Ratios par identifiant. Fonds propres négatifs : le rapport d'endettement n'a plus de sens (le moteur le classerait « bon ») ;
    il est présenté « à corriger »."""
    R = {r["ratio"]: r for r in (analyse or {}).get("ratios", [])}
    e = R.get("endettement")
    if e and k and k.get("cp") is not None and k["cp"] <= 0 and (k.get("dfin") or 0) > 0:
        R["endettement"] = {**e, "valeur": None, "zone": "corriger", "special": "Fonds propres négatifs",
                            "commentaire": "Vos fonds propres sont négatifs : les banques lisent cela comme un signal d'alerte avant tout autre ratio."}
    return R


def valeur_ratio(r: dict | None, unite: str) -> str:
    if r is not None and r.get("special"):
        return r["special"]
    if r is None or (r["valeur"] is None and not r.get("infini")):
        return "Non évalué"
    if r.get("infini"):
        return "aucune capacité"
    x = r["valeur"]
    return {"%": pourcent(x, r["ratio"] == "evolution_ca"), "F": francs(x), "jours": f"{nombre(x, 0)} jours", "fois": f"{nombre(x)} fois", "ans": f"{nombre(x)} ans"}[unite]


def repere(ref: dict) -> str:
    bon, unite = ref["seuils"]["bon"], ref["unite"]
    if ref["id"] == "evolution_ca":
        return "≥ +" + nombre(bon) + " %"
    if bon < 0.01:
        return "> 0"
    if bon == 1.0001:
        return "> 1"
    suffixe = {"%": " %", "jours": " jours", "fois": " fois", "ans": " ans", "F": ""}[unite]
    return f"{'≥' if ref['sens'] == 'haut' else '≤'} {nombre(bon)}{suffixe}" + (" du CA" if ref["id"] == "cafg_ca" else "")


def phrase_courte(texte: str, n: int = 85) -> str:
    """Première phrase du commentaire du référentiel ; la valeur étant déjà dans la colonne d'à côté, on garde ce qui suit les deux-points.
    Raccourcie à `n` caractères, à la fin d'un mot."""
    t = nette(texte)
    fin = t.find(". ")
    t = t[: fin + 1] if fin > 0 else t
    if " : " in t and len(t.split(" : ", 1)[1]) >= 25:
        t = t.split(" : ", 1)[1]
        t = t[:1].upper() + t[1:]
    return t if len(t) <= n else t[: n - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"


# ------------------------------------------------------------------ contexte
def contexte(d: dict, M, compact: int) -> dict:
    """Tout ce que les pages utilisent : calculs, conformité, ratios, budget, planning, financement."""
    e, f = d["entreprise"], d.get("formulaire") or {}
    k = M.calc(d)
    k["_annee"] = d["ia"]["meta"]["period_end"][:4]
    perf = M.score_performance(k)
    conf = conformite_360.evaluer(d, M.score_conformite(d, k))
    analyse = d.get("analyse_ratios")
    effectif = int(e.get("effectif") or 0)
    budget = budget_obligations.estimer({
        "ca": k["ca"], "regime": f.get("regime_fiscal_declare"), "adherent_cga": f.get("type_client") == "ACTUEL", "effectif": effectif,
        "commerce": str(e.get("secteur", "")).lower().startswith("commerce"), "station_service": str(e.get("secteur", "")).startswith("Station-service"),
        "masse_salariale": k["perso"], "resultat": k.get("rn"), "tva_exoneree": bool(f.get("tva_exoneree")), "etablissements": bool((f.get("activite") or {}).get("etablissements"))})
    profil = {"type_client": f.get("type_client"), "effectif": effectif, "forme_juridique": f.get("forme_juridique"), "regime": budget["regime"],
              "obligations": f.get("obligations") or {}, "activite": f.get("activite") or {}}
    # honoraire 2027 calculé sur le chiffre d'affaires, seulement sans courrier d'honoraires confirmé (le courrier, lui, est repris tel quel)
    honoraire = None if d.get("charte") else honoraires_calcules.calculer(
        f.get("ca_exact"), k["ca"], f.get("mode_donnees"), f.get("type_client"), f.get("honoraire_actuel"))
    return {"d": d, "M": M, "e": e, "f": f, "k": k, "perf": perf, "conf": conf, "analyse": analyse, "R": par_id(analyse, k), "budget": budget, "profil": profil,
            "honoraire": honoraire,
            # la proforma prend la place des échéances en trop sur la page 3 : le planning complet est remis à part
            "planning": planning_obligations.prochaines(profil, budget, n=((5, 4, 2) if budget.get("proforma") else (7, 6, 5))[compact]), "compact": compact, "effectif": effectif,
            "mode": f.get("mode_donnees", "fichiers"), "regime": f.get("regime_fiscal_declare"), "finance": financement(f, analyse)}


# ------------------------------------------------------------------ bancabilité
def financement(f: dict, analyse: dict | None) -> dict:
    """Verdict de bancabilité (cinq ratios BCEAO ; les obligations en retard ne le changent jamais) et financement proposé, d'après
    les trois réponses du client (crédit en cours, besoin, factures en attente) et la capacité d'endettement à moyen terme."""
    fin = f.get("financement") or {}
    if not analyse:
        return {"verdict": None, "titre": "Non évaluée", "qualif": "", "signature": 0, "faibles": [], "propose": None, "texte": "", "reponses": fin}
    R, verdict, cap = par_id(analyse), analyse["verdict"], analyse.get("capacite_endettement")
    moyen_terme = cap is None or cap > 0
    faibles = [nom for i, nom in (("bceao_liquidite_generale", "la liquidité"), ("bceao_capacite_remboursement", "le remboursement"),
                                   ("bceao_rentabilite", "la rentabilité"), ("bceao_autonomie_financiere", "l'autonomie financière")) if R[i]["zone"] != "bon"]
    besoin, attente = fin.get("besoin"), fin.get("factures_attente") == "OUI"
    if verdict == "pas_encore_bancable":
        points = (["le résultat net"] if R["bceao_resultat_net"]["zone"] != "bon" else []) + faibles
        propose = "Renforcer d'abord votre dossier"
        texte = ("Les banques regardent d'abord le résultat et la structure financière : aujourd'hui, " + (liste(points) if points else "votre dossier")
                 + (" ne permettent pas" if len(points) > 1 else " ne permet pas") + " encore une demande de crédit classique. Nous vous montrons comment le consolider.")
    elif besoin == "EQUIPEMENT" and moyen_terme:
        propose = "Crédit d'équipement à moyen terme"
        texte = "Il finance votre investissement et se rembourse sur plusieurs années" + (f" ; votre capacité d'endettement à moyen terme est estimée à {francs(cap)}." if cap else ".")
    elif besoin == "EQUIPEMENT":
        propose = "Financement à court terme, le temps de renforcer votre dossier"
        texte = "Vos emprunts actuels limitent un crédit à moyen terme : mieux vaut commencer par un financement à court terme, adossé à vos factures."
    elif besoin == "MARCHE":
        propose = "Avance sur marché ou sur bon de commande"
        texte = "La banque finance vos achats ou votre production en s'appuyant sur le marché ou la commande décroché."
    elif besoin == "TRESORERIE" or attente:
        propose = "Avance sur factures clients" if attente else "Facilité de trésorerie à court terme"
        texte = ("La banque vous verse tout de suite une partie du montant de vos factures, sans attendre que vos clients paient. Elle répond à votre besoin de trésorerie et rembourse le découvert."
                 if attente else "Un financement à court terme couvre vos décalages d'encaissement ; il se rembourse avec vos ventes.")
        if not moyen_terme:
            texte += " C'est un crédit à court terme, adapté puisque vos emprunts actuels limitent un nouveau crédit à moyen terme."
    else:
        propose = "Aucun besoin de financement déclaré"
        texte = "Votre dossier est à tenir prêt : si un besoin apparaît, " + (
            "vous pourrez emprunter à moyen terme" + (f" jusqu'à environ {francs(cap)}" if cap else "") + "." if moyen_terme
            else "un financement à court terme restera plus adapté qu'un crédit à moyen terme.")
    return {"verdict": verdict, "titre": BANCABILITE[verdict], "qualif": "à court terme" if verdict == "bancable" and not moyen_terme else "",
            "signature": analyse["ratios_signature_respectes"], "faibles": faibles, "propose": propose, "texte": texte, "reponses": fin, "moyen_terme": moyen_terme}


def pieces_banque(c: dict) -> list[str]:
    fin, an = c["f"].get("financement") or {}, int(c["k"]["_annee"])
    pieces = ["Attestation de régularité fiscale", f"États financiers {an - 1} et {an}", "Relevés bancaires des 6 derniers mois"]
    if c["effectif"] > 0:
        pieces.insert(1, "Attestation de mise à jour CNPS")
    if fin.get("factures_attente") == "OUI":
        pieces += ["Liste des factures clients en attente", "Contrats ou bons de commande des clients"]
    elif fin.get("besoin") == "MARCHE":
        pieces.append("Contrat ou bon de commande du marché")
    return pieces + ([""] if len(pieces) % 2 else [])


# ------------------------------------------------------------------ page 1
def phrase_performance(c: dict) -> str:
    k, perf = c["k"], c["perf"]
    if perf.get("indicatif"):
        return f"**Note indicative.** Elle porte sur {perf['couverture']} des 100 points : vos documents ne couvrent pas toute votre activité."
    g, r = perf["grade"], k["rn_pct"]
    if g == "A":
        return "**Solide.** L'entreprise gagne de l'argent et tient sa trésorerie."
    if g == "B":
        return "**Saine.** Les bases sont bonnes ; quelques points sont à surveiller."
    debut = "Vos ventes progressent, mais " if (k["evol"] or 0) > 0 else ""
    fin = ("l'entreprise perd de l'argent." if r < 0 else f"il ne vous reste que {nombre(r)} F sur 100 F vendus.") if r is not None else "l'entreprise manque de marge de sécurité."
    return f"**{'Fragile' if g == 'C' else 'Critique'}.** " + (debut + fin if debut else fin[:1].upper() + fin[1:])


def phrase_conformite(c: dict) -> str:
    conf = c["conf"]
    nc = conf["non_conformes"]
    if not nc:
        return "**Exemplaire.** Toutes vos obligations connues sont en règle." + (" Quelques points restent à vérifier avec vous." if conf["a_verifier"] else "")
    dgi_ok = c["d"]["ia"]["conformite"]["dgi"]["statut"] == "A_JOUR"
    return ("**Correcte.** " if conf["score"] >= 60 else "**Insuffisante.** ") + ("Déclarations à jour. " if dgi_ok else "") + "À régler : " + liste([x["nom"] for x in nc[:3]]) + ("…" if len(nc) > 3 else ".")


def phrase_bancabilite(c: dict) -> str:
    fin = c["finance"]
    if not fin["verdict"]:
        return "Vos chiffres ne permettent pas encore de l'apprécier : nous la mesurerons avec votre balance générale."
    if fin["verdict"] == "pas_encore_bancable":
        return "Pas encore finançable : renforcer d'abord le dossier."
    return ("Finançable dès maintenant" if fin["verdict"] == "bancable" else "Finançable après quelques renforcements") + f" : {minuscule(fin['propose'])}."


def avis(c: dict) -> str:
    k, conf, fin, R = c["k"], c["conf"], c["finance"], c["R"]
    evol = k["evol"]
    debut = ("Votre activité grandit" if evol > 0 else "Votre activité recule" if evol < 0 else "Votre activité est stable") if evol is not None else "Vos documents ne permettent pas de mesurer l'évolution de vos ventes"
    fonds = R.get("bceao_autonomie_financiere")
    if fonds and fonds["zone"] == "bon":
        debut += ", vos fonds propres tiennent"
    elif fonds and fonds["zone"] == "corriger":
        debut += ", mais vos fonds propres sont à renforcer"
    banque = {"bancable": " : votre dossier est présentable à une banque", "bancable_a_renforcer": " : votre dossier est présentable à une banque après quelques renforcements",
              "pas_encore_bancable": " : une demande de crédit classique est prématurée"}.get(fin["verdict"], "")
    nc = conf["non_conformes"]
    fin_phrase = (f"Régler {liste([x['nom'] for x in nc[:3]])} rendra votre dossier plus solide." if nc
                  else "Vos obligations sont en règle : c'est une vraie protection en cas de contrôle.")
    note = " Ce premier avis repose sur des documents partiels : avec votre balance générale, nous pourrons le compléter." if c["perf"].get("indicatif") else ""
    return f"{debut}{banque}. {fin_phrase}{note}"


def page1(c: dict) -> list[str]:
    e, k, perf, conf, fin = c["e"], c["k"], c["perf"], c["conf"], c["finance"]
    salaries = f"{c['effectif']} salarié{'s' if c['effectif'] > 1 else ''}"
    out = ["<!-- surtitre: Check-up 360 · Dossier sur mesure -->", "# Prise de mesures, de votre entreprise", "",
           "<!-- table: fiche -->",
           "| Établi pour | Activité | Effectif · régime | Exercice mesuré | Mesuré par | Remis le |", "|---|---|---|---|---|---|",
           f"| {nette(e['nom_affiche']).split(' — ')[0]} | {nette(e.get('secteur', ''))} | {salaries} · {REGIMES.get(c['regime'], 'régime non précisé')} | {k['_annee']} "
           f"| {MESURE_PAR} | {date_fr(e['jour_evenement'])} |", ""]
    if c["mode"] in MENTION_DONNEES:
        out += ["<!-- mention -->", MENTION_DONNEES[c["mode"]], ""]
    ratios = f"{fin['signature']}/4" if c["R"] else ""  # sans score chiffré : les ratios BCEAO respectés placent le curseur
    out += ["```scores", f"Performance | {perf['score']} | {perf['grade']} | {phrase_performance(c)} | ce que l'activité rapporte",
            f"Conformité | {conf['score']} | {conf['grade']} | {phrase_conformite(c)} | vos obligations légales",
            f"Bancabilité | {fin['titre']} | {fin['qualif']} | {phrase_bancabilite(c)} | l'accès au financement | {ratios}", "```", "",
            "> [!AVIS] L'éclairage de l'expert", f"> {avis(c)}", "> signature: l'expert-comptable"]
    if c["R"]:
        out.append(f"> tampon: {fin['titre']} | {fin['qualif']}")
    out += ["", "## Vous repartez avec", "",
            "- **Ce dossier** : vos trois mesures, expliquées."]
    if not c["honoraire"]:  # honoraire calculé (sans courrier) : aucun document d'honoraires n'est remis, l'aperçu est dans ce dossier
        out.append("- **Vos honoraires 2027** : justifiés, ligne par ligne.")
    out += ["- **Votre planning 2027** : les échéances et le minimum à payer.", ""]
    if c["compact"] < 1:
        out += ["<!-- mention -->",
                "**Comment lire ce rapport.** Chaque note va de **A** (très bien) à **D** (situation critique). **Vert** : ce qui va bien. **Orange** : à surveiller. **Rouge** : à corriger. "
                "Les pages 2 à 4 expliquent vos trois mesures, la page 5 ce que nous vous proposons, la page 6 le détail de chaque ratio.", ""]
    return out + [f"<!-- pied: {CONTACT} -->", ""]


# ------------------------------------------------------------------ page 2
COULEURS_RUBAN = ("#000000", "#525252", "#8C8C8C", "#C9C9C9", "#E6E6E6")  # du poste le plus lourd au plus léger ; le bénéfice est en or
# Échelle de chaque jauge de la page 2 (minimum, maximum de la barre, dans l'unité du ratio) ; la trésorerie nette se lit en part du CA autour de zéro.
ECHELLES = {"evolution_ca": (0, 20), "marge_commerciale": (0, 100), "taux_ebe": (0, 20), "marge_nette": (0, 10), "delai_clients": (0, 120),
            "delai_fournisseurs": (0, 120), "endettement": (0, 100)}
TRESORERIE_PART_CA = 0.075  # la barre de la trésorerie nette va de −7,5 % à +7,5 % du chiffre d'affaires
LIBELLES_JAUGES = {"evolution_ca": "Évolution des ventes", "marge_commerciale": "Marge sur achats", "taux_ebe": "Excédent brut d'exploitation",
                   "marge_nette": "Bénéfice net", "delai_clients": "Délai de paiement des clients", "delai_fournisseurs": "Délai de paiement des fournisseurs",
                   "tresorerie_nette": "Trésorerie nette", "endettement": "Dettes bancaires / fonds propres"}


def position(x, mini: float, maxi: float) -> str:
    """Position (0 à 100) d'une valeur sur la barre d'une jauge ; vide si la valeur manque."""
    return "" if x is None else str(round(min(max((x - mini) / (maxi - mini) * 100, 0), 100)))


def positions_jauge(i: str, valeur, bon, ca) -> tuple[str, str]:
    """(position de la valeur, position du repère du cabinet) sur la barre de la mesure `i`."""
    if i == "tresorerie_nette":
        demi = TRESORERIE_PART_CA * ca if ca else None
        return (position(valeur, -demi, demi) if demi and valeur is not None else ""), "50"
    mini, maxi = ECHELLES[i]
    return position(valeur, mini, maxi), position(bon, mini, maxi)


def repere_mot(ref: dict) -> str:
    """Le repère du cabinet en mots, sous la jauge : « repère 60 jours au plus »."""
    r = repere(ref)
    if r == "> 0":
        return "repère au-dessus de zéro"
    signe, valeur = r.split(" ", 1)
    precision = "" if signe == "≥" and ref["unite"] == "%" else " au moins" if signe == "≥" else " au plus"
    return f"repère {valeur}{precision}"


def jauges(c: dict) -> list[str]:
    """Bloc des huit jauges : « libellé | valeur | position de la valeur | position du repère | détail » (positions de 0 à 100)."""
    k, R, lignes = c["k"], c["R"], ["```jauges"]
    for i in MESURES_PAGE2:
        ref, r = referentiel()[i], R.get(i)
        valeur = r["valeur"] if r and not r.get("special") else None
        pos_valeur, pos_repere = positions_jauge(i, valeur, ref["seuils"]["bon"], k["ca"])
        det = nette(detail_mesure(i, k, c))
        lignes.append(f"{LIBELLES_JAUGES[i]} | {valeur_ratio(r, ref['unite'])} | {pos_valeur} | {pos_repere} | {det + ' · ' if det else ''}{repere_mot(ref)}")
    return lignes + ["```", ""]


def ruban(k: dict) -> tuple[list[str], str] | None:
    """Les 100 F de ventes : où va l'argent ? None si un poste manque (le bénéfice ne se déduit pas)."""
    ca = k["ca"]
    if not ca or any(k[x] is None for x in ("achats", "perso", "autres", "dot", "chf", "prf", "imp", "rn")) or k["rn"] < 0:
        return None
    morceaux = [("Achats de marchandises", k["achats"]), ("Salaires", k["perso"]), ("Autres charges", k["autres"]),
                ("Amortissements et intérêts", k["dot"] + k["chf"] - k["prf"]), ("Impôt", k["imp"])]
    visibles = [(n, x) for n, x in morceaux if x > 0]
    lignes = [f"{n} | {round(x / ca * 100, 1)} | {col}" for (n, x), col in zip(visibles, COULEURS_RUBAN)]
    lignes.append(f"Bénéfice | {round(k['rn'] / ca * 100, 1)} | #FFD700")
    return lignes, max(morceaux[:3], key=lambda t: t[1])[0].lower()


def detail_mesure(i: str, k: dict, c: dict) -> str:
    if i == "evolution_ca":
        return f"{francs(k['ca'])} contre {francs(k['ca1'])} l'an dernier" if k["ca1"] else ""
    if i == "marge_commerciale":
        return "ce qui reste après les marchandises"
    if i == "taux_ebe":
        return f"{francs(k['ebe'])} avant amortissements" if k["ebe"] is not None else ""
    if i == "marge_nette":
        return f"{francs(k['rn'])} sur l'année" if k["rn"] is not None else ""
    if i == "delai_clients":
        return duree(k["dc"]) if k["dc"] is not None else ""
    if i == "delai_fournisseurs":
        return ("vous payez vite" if k["df"] < 45 else "un bon délai") if k["df"] is not None else ""
    if i == "tresorerie_nette":
        return "" if k["tn"] is None else "vous vivez sur le découvert" if k["tn"] < 0 else "votre compte est créditeur"
    if k["dfin"] is None or k["cp"] is None:
        return ""
    return "fonds propres négatifs" if k["cp"] <= 0 else f"{francs(k['dfin'])} de dettes pour {francs(k['cp'])}"


def bloc_bfr(c: dict) -> list[str]:
    """Détail du besoin en fonds de roulement (stocks + créances − dettes d'exploitation), puis la trésorerie nette. Vide si le BFR n'a pas pu être
    calculé (stocks, créances ou dettes fournisseurs absents)."""
    a = c["analyse"] or {}
    lignes, bfr = a.get("bfr_detail"), a.get("bfr")
    if not lignes or bfr is None:
        return []
    out = ["### Le détail de votre besoin en fonds de roulement", "", "```cartes", "largeurs: 64,36", "style: blanc", "etiquette: Ce que votre activité avance, ce qu'elle doit"]
    for i, l in enumerate(lignes):
        signe = "" if i == 0 else ("+ " if l["signe"] == "+" else "− ")
        out.append(f"ligne: {signe}{nette(l['libelle'])} | {francs_pleins(l['montant'])}")
    out.append(f"total: = Besoin en fonds de roulement | {francs_pleins(bfr)}")
    jours = (c["R"].get("bfr_jours") or {}).get("valeur")
    lecture = ("Vos stocks et vos factures clients dépassent ce que vous devez aux fournisseurs, à l'État, aux organismes sociaux et aux associés : votre activité avance de l'argent"
               if bfr > 0 else "Vos dettes d'exploitation financent votre activité : c'est confortable tant que vos ventes se maintiennent")
    out.append("petit: " + lecture + (f", soit {nombre(jours, 0)} jours de ventes." if bfr > 0 and jours is not None else "."))
    tn = a.get("tresorerie_nette")
    if tn is not None:
        out += ["---", "style: noir", "etiquette: Puis votre trésorerie nette", f"grand: {francs(tn)}",
                "texte: Caisse et banque, moins le découvert : " + ("vous vivez sur le découvert." if tn < 0 else "votre compte est créditeur.")]
    return out + ["```", ""]


def page2(c: dict) -> list[str]:
    k, perf, R = c["k"], c["perf"], c["R"]
    out = ["===PAGE===", "", "# Mesure 01 · Performance", "", f"**{perf['score']} / 100 · note {perf['grade']}** — ce que l'activité rapporte", ""]
    rub = ruban(k)
    if not rub and k["ca"] and k["rn"] is not None and k["rn"] < 0:
        out += ["## Le ruban de 100 F : sur 100 F vendus, où va l'argent ?", "",
                f"Sur 100 F vendus, vos charges et vos impôts représentent {nombre((k['ca'] - k['rn']) / k['ca'] * 100)} F : il ne reste aucun bénéfice, "
                f"l'entreprise perd {nombre(-k['rn'] / k['ca'] * 100)} F.", ""]
    if rub:
        lignes, plus = rub
        r = k["rn_pct"]
        conseil = ("Deux points gagnés sur les prix d'achat ou de vente doubleraient presque votre bénéfice." if 0 < r <= 2 else
                   "Deux points gagnés sur les prix d'achat ou de vente amélioreraient nettement votre bénéfice." if r < 5 else
                   "Mettez une partie du bénéfice en réserve pour financer votre croissance.")
        note = ("La barre jaune, presque invisible, est votre bénéfice. " if r < 3 else "La barre jaune est votre bénéfice. ") + f"Le poste qui pèse : {plus}. {conseil}"
        out += ["```graphique repartition", "titre: Le ruban de 100 F : sur 100 F vendus, où va l'argent ?", f"note: {note}", *lignes, "```", ""]
    out += ["### Les mesures prises · repère du cabinet en or", ""]
    out += jauges(c) if R else ["Les mesures détaillées n'ont pas pu être calculées : nous les reprendrons avec vous lors de l'entretien.", ""]
    valeurs = []
    coef = 1 if c["f"].get("tva_exoneree") else 1 + c["M"].TVA
    if k["dc"] is not None and k["dc"] > 60 and k["ca"]:
        valeurs.append(f"+{francs((k['dc'] - 60) / 365 * k['ca'] * coef)} | de trésorerie libérée si vos clients paient en 60 jours au lieu de {nombre(k['dc'], 0)}.")
    if k["ca"] and (k["rn_pct"] is None or k["rn_pct"] < 5):
        valeurs.append(f"+{francs(0.02 * k['ca'])} | de résultat chaque année en gagnant 2 points de marge sur vos ventes.")
    if valeurs:
        out += ["### Ce que ces mesures valent en francs", "", "```chiffres", *valeurs, "```", ""]
    out += bloc_bfr(c)
    note_pied = "Calculs selon le SYSCOHADA révisé" + (", sur vos seuls documents" if c["mode"] == "fichiers" else "")
    return out + [f"<!-- pied: {note_pied} -->", ""]


# ------------------------------------------------------------------ page 3
SOCLE = ("Impôts (DGI)", "CNPS", "CMU", "Facture électronique (FNE)")


def lignes_conformite(c: dict) -> list[str]:
    """Tableau des obligations : le détail pour ce qui est à régulariser, à revoir ou à vérifier ; ce qui est en règle tient en deux lignes
    (impôts, CNPS, CMU et FNE d'un côté ; mairie, commerce et autres administrations de l'autre). Quand la page est pleine
    (`compact`), les administrations à régulariser se regroupent en une ligne (niveau 1), puis les retards du socle aussi (niveau 2)."""
    rows, socle, autres, groupes_rouges, socle_rouges = [], [], [], [], []
    lignes = c["conf"]["lignes_rapport"]
    fusion_groupes = c["compact"] >= 1 and sum(1 for r in lignes if r.get("groupe") and r["couleur"] == "rouge") >= 3
    fusion_socle = c["compact"] >= 2 and sum(1 for r in lignes if r["nom"] in SOCLE and r["couleur"] == "rouge") >= 2
    for r in lignes:
        if r["nom"] in ("CNPS", "CMU") and c["effectif"] == 0 and r["couleur"] == "gris":
            continue  # sans salarié, pas de CNPS ni de CMU
        if r["couleur"] == "vert" and r["nom"] != "Régime fiscal":
            (socle if r["nom"] in SOCLE else autres).append(r["nom"])
        elif fusion_groupes and r.get("groupe") and r["couleur"] == "rouge":
            groupes_rouges.append(r)
        elif fusion_socle and r["nom"] in SOCLE and r["couleur"] == "rouge":
            socle_rouges.append(r["nom"])
        else:
            rows.append(f"| {nette(r['nom'])} | {{{r['couleur']}}} {r['mot']}{' · ' + nette(r['detail']) if r['detail'] else ''} |")
    if groupes_rouges:
        n = sum(r["n"] for r in groupes_rouges)
        rows.append(f"| {liste([r['court'] for r in groupes_rouges])} | {{rouge}} À régulariser · {n} obligation{'s' if n > 1 else ''} |")
    if socle_rouges:
        rows.append(f"| {liste(socle_rouges)} | {{rouge}} À régulariser |")
    rows = ([f"| {liste(socle)} | {{vert}} À jour |"] if socle else []) + rows + ([f"| {liste(autres)} | {{vert}} En règle |"] if autres else [])
    return ["<!-- table: grille -->", "| Obligation | Situation |", "|---|---|"] + rows + [""]


def carte_budget(b: dict, compact: int = 0) -> list[str]:
    """Cartes « budget minimum 2027 » (lignes, total, économie du centre, hypothèses) et « À mettre de côté » ; sans ligne, une phrase.
    Partagée par la page 3 du rapport et par le planning 2027 remis au client."""
    if not b["lignes"]:
        return ["## Votre budget minimum 2027 selon les textes", "", "Aucune échéance chiffrée à partir de vos réponses : nous la reprendrons avec vous.", ""]
    out = ["```cartes", "largeurs: 64,36", "style: blanc", "etiquette: Votre budget minimum 2027 selon les textes"]
    out += [f"ligne: {nette(l['libelle'])} ({nette(ref_court(l))}) | {francs_pleins(l['montant'])}" for l in b["lignes"]]
    out.append(f"total: Au moins | {francs_pleins(b['total'])}")
    if b["economie_cga"]:
        out.append(f"petit: En adhérant au centre de gestion agréé avant le 31 janvier, vous économiseriez {francs_pleins(b['economie_cga'])} par an.")
    out.append("petit: " + " ".join(b["hypotheses"] if compact == 0 else b["hypotheses"][-1:]))  # niveaux 1 et 2 : « hors TVA, CNPS… » seulement
    return out + ["---", "style: noir", "etiquette: À mettre de côté", f"grand: {francs_pleins(b['par_mois'])}",
                  "texte: par mois, pour payer vos impôts et taxes sans toucher au découvert.", "```", ""]


def _taux(l: dict) -> str:
    if l["taux"] is None:
        return "à confirmer *"
    texte = nombre(l["taux"] * 100) + " %"
    return texte + (" *" if l["a_confirmer"] else "")


def bloc_proforma(b: dict) -> list[str]:
    """Proforma des déclarations 2027 (TEE, DME, IBIC et patente selon le régime) avec les chiffres du client déjà remplis, l'impôt estimé et ce qu'une
    adhésion au centre de gestion change. Les taux que le cabinet n'a pas confirmés portent une étoile ; l'impôt sur les bénéfices du réel n'est pas chiffré
    (son taux ne figure pas dans les données du cabinet). Partagée par la page 3 du rapport et par le planning 2027."""
    lignes = b.get("proforma") or []
    if not lignes:
        return []
    out = ["## Votre déclaration 2027 · proforma préremplie", "",
           "<!-- table: petit ; largeurs: 26,28,15,17,14 ; mono: 3,4,5 ; gras: 1 ; droite: 4,5 -->",
           "| Déclaration | Base préremplie | Taux | Impôt estimé | Avec CGA |", "|---|---|---|---|---|"]
    for l in lignes:
        impot = francs_pleins(l["impot"]) if l["impot"] is not None else "à confirmer *"
        cga = "déjà appliqué" if l["deja_cga"] else francs_pleins(l["avec_cga"]) if l["avec_cga"] is not None else "—"
        out.append(f"| {l['declaration']} | {l['base_libelle']} : {francs(l['base'])} | {_taux(l)} | {impot} | {cga} |")
    note = "Proforma indicative sur vos chiffres, à préparer avec nous."
    if any(l["a_confirmer"] for l in lignes):
        note += " * À confirmer dans le CGI par notre équipe."
    return out + ["", "<!-- mention -->", note, ""]


def page3(c: dict) -> list[str]:
    conf, b, compact = c["conf"], c["budget"], c["compact"]
    out = ["===PAGE===", "", "# Mesure 02 · Conformité", "", f"**{conf['score']} / 100 · note {conf['grade']}** — vos obligations légales", "",
           "<!-- mention -->", b["mention"], ""]
    out += lignes_conformite(c)
    nc, av = conf["non_conformes"], conf["a_verifier"]
    phrases = ([f"{majuscule(liste([x['nom'] for x in nc[:3]]))} à régler vite : votre dossier bancaire n'en sera que plus solide."] if nc else []) \
        + ([f"{len(av)} point{'s' if len(av) > 1 else ''} à vérifier avec vous lors de l'entretien."] if av else [])
    if phrases:
        out += [" ".join(phrases), ""]
    out += ["## Votre planning 2027 · les prochaines échéances", ""]
    if c["planning"]:
        out += ["<!-- table: petit ; largeurs: 10,10,42,18,20 ; mono: 1,2,5 ; gras: 2 ; droite: 5 -->",
                "| Date légale | Notre date | Obligation | Administration | Minimum estimé |", "|---|---|---|---|---|"]
        for p in c["planning"]:
            out.append(f"| {planning_obligations.libelle_date(p['legale'])} | {planning_obligations.libelle_date(p['cabinet'])} | "
                       f"{nette(p['obligation'])}{' (chaque mois)' if p['mensuelle'] else ''}{' *' if p['a_confirmer'] else ''} | {nette(p['administration'])} | {p['montant_texte']} |")
        out += ["", "<!-- mention -->", "Notre date tombe avant la date légale : on ne court jamais après une échéance."
                + (" * Date à confirmer : validation en cours." if any(p["a_confirmer"] for p in c["planning"]) else ""), ""]
    else:
        out += ["Votre planning complet est établi avec vous lors de l'entretien.", ""]
    out += bloc_proforma(b)
    out += carte_budget(b, compact)
    version = date_fr(planning_obligations.charger()["version"])
    return out + [f"<!-- pied: Planning établi selon les décisions du cabinet du {version} : les échéances de janvier 2027 restent à la date légale. -->", ""]


# ------------------------------------------------------------------ page 4
def points_banque(c: dict) -> list[str]:
    R, k, fin = c["R"], c["k"], c["finance"]
    lignes = []

    def ligne(couleur, mot, titre, texte):
        lignes.append(f"| {{{couleur}}} {mot} | **{titre}** — {nette(texte)} |")

    rn = R.get("bceao_resultat_net")
    if rn and rn["valeur"] is not None:
        ok = rn["zone"] == "bon"
        ligne("vert" if ok else "rouge", "Atteint" if ok else "À corriger", "Un résultat positif" if ok else "Un résultat négatif",
              f"{francs(abs(rn['valeur']))} de {'bénéfice : le critère de décision des banques est rempli' if ok else 'perte : le critère de décision des banques n’est pas rempli'}.")
    aut = R.get("bceao_autonomie_financiere")
    if aut and aut["valeur"] is not None:
        ok = aut["zone"] == "bon"
        ligne("vert" if ok else "rouge", "Atteint" if ok else "À corriger", "Des fonds propres solides" if ok else "Des fonds propres à renforcer",
              f"{pourcent(aut['valeur'])} de votre bilan, {'au-dessus du' if ok else 'sous le'} repère BCEAO ({repere(referentiel()['bceao_autonomie_financiere'])}).")
    liq = R.get("bceao_liquidite_generale")
    if liq and liq["valeur"] is not None:
        ok = liq["zone"] == "bon"
        ligne("vert" if ok else "rouge", "Atteint" if ok else "À corriger", "Une bonne liquidité" if ok else "Une liquidité tendue",
              f"ce que vous allez encaisser couvre {nombre(liq['valeur'])} fois vos dettes à court terme (repère BCEAO : {repere(referentiel()['bceao_liquidite_generale'])}).")
    rem = R.get("bceao_capacite_remboursement")
    if rem and (rem["valeur"] is not None or rem.get("infini")):
        ok = rem["zone"] == "bon"
        dettes = francs(k["dfin"]) if k["dfin"] is not None else "vos emprunts"
        norme = repere(referentiel()["bceao_capacite_remboursement"])
        ligne("vert" if ok else "rouge", "Atteint" if ok else "À corriger", "Des emprunts remboursables" if ok else "Des emprunts longs à rembourser",
              (f"{dettes}, soit {nombre(rem['valeur'])} {'an' if rem['valeur'] < 2 else 'ans'} de capacité d'autofinancement (repère BCEAO : {norme})." if rem["valeur"] is not None else
               f"{dettes} sans capacité d'autofinancement pour les rembourser (repère BCEAO : {norme}).")
              + ("" if ok or fin.get("moyen_terme", True) else " Pas de nouveau crédit à moyen terme pour l'instant."))
    if k["tn"] is not None:
        if k["tn"] < 0:
            ligne("orange", "À suivre", "Une trésorerie négative", f"{francs(-k['tn'])} de découvert en fin d'année.")
        else:
            ligne("vert", "Atteint", "Une trésorerie positive", f"{francs(k['tn'])} en fin d'année.")
    ia = c["d"]["ia"]["conformite"]
    retards = [nom for nom, st in (("les déclarations fiscales", ia["dgi"]["statut"]), ("les cotisations CNPS", ia["cnps"]["statut"])) if st == "EN_RETARD"]
    if retards:
        ligne("orange", "À obtenir", "Des attestations à obtenir",
              f"régulariser {liste(retards)} permettra de les obtenir ; ce n'est pas un préalable à votre demande.")
    else:
        ligne("vert", "À portée", "Des attestations à votre portée", "régularité fiscale" + (" et CNPS" if c["effectif"] else "") + " : vous pouvez les demander à l'administration.")
    return ["| Situation | Ce que regarde votre banque |", "|---|---|"] + lignes + [""]


def reponses_financement(fin: dict) -> str:
    r = fin["reponses"]
    if not r:
        return "Vous n'avez pas répondu aux trois questions de financement : nous les reprendrons avec vous."
    credit = "**non**" if r.get("credit") != "OUI" else "**oui**" + (f" (mensualité d'environ {francs(r['mensualite'])})" if r.get("mensualite") else "")
    besoin = "**non**" if r.get("besoin") in (None, "NON") else f"**{BESOIN.get(r['besoin'], 'oui')}**" + (f", environ {francs(r['montant'])}" if r.get("montant") else "")
    return f"Crédit en cours : {credit} · Besoin dans les 12 mois : {besoin} · Factures en attente de paiement : {'**oui**' if r.get('factures_attente') == 'OUI' else '**non**'}"


def page4(c: dict) -> list[str]:
    fin = c["finance"]
    pied = "<!-- pied: Appréciation indicative ; la décision appartient à la banque. -->"
    out = ["===PAGE===", "", "# Mesure 03 · Bancabilité", "", f"**{fin['titre']}{' ' + fin['qualif'] if fin['qualif'] else ''}** — l'accès au financement", ""]
    if not c["R"]:
        return out + ["Vos chiffres ne permettent pas encore d'apprécier la bancabilité : nous la mesurerons avec votre balance générale lors de l'entretien.", "", pied, ""]
    out += ["> [!INFO] Vous nous avez dit", f"> {reponses_financement(fin)}", "", "## Ce que regarde votre banque, point par point", "", "<!-- table: points -->"] + points_banque(c)
    n = fin["signature"]
    sur = f"{n} ratio{'s' if n > 1 else ''} BCEAO sur 4 respecté{'s' if n > 1 else ''}." + (f" Point faible : {liste(fin['faibles'])}." if fin["faibles"] else "")
    out += ["```cartes", "largeurs: 66,34", "style: noir", "etiquette: Le financement qui vous va", f"titre: {nette(fin['propose'])}", f"texte: {nette(fin['texte'])}",
            "---", "style: nu", f"tampon: {fin['titre']} | {fin['qualif']}", f"note: {nette(sur)}", "```", ""]
    if c["compact"] < 2:
        pieces = pieces_banque(c)[:(6, 4)[c["compact"]]]
        out += ["<!-- table: boite: Les pièces à réunir pour la banque -->", "| | |", "|---|---|"]
        out += [f"| □ {pieces[i]} | {'□ ' + pieces[i + 1] if i + 1 < len(pieces) and pieces[i + 1] else ''} |" for i in range(0, len(pieces), 2)] + [""]
    return out + [pied, ""]


# ------------------------------------------------------------------ page 5
def retouches(c: dict) -> list[dict]:
    """Ce que les mesures ont révélé, ce que le cabinet fait, où c'est prévu (applications Flow) — du plus urgent au moins urgent."""
    k, conf, fin = c["k"], c["conf"], c["finance"]
    rows = []
    nc = conf["non_conformes"]
    for x in nc[:2]:
        rows.append(dict(priorite=1, revele=x["titre"], fait=x["faire"][:1].upper() + x["faire"][1:], ou=x["appli"], delai="sous 30 jours"))
    if len(nc) > 2:
        reste = [x["nom"] for x in nc[2:]]
        rows.append(dict(priorite=1, revele=f"{len(reste)} autre{'s' if len(reste) > 1 else ''} obligation{'s' if len(reste) > 1 else ''} à régulariser",
                         fait=f"Régularisation : {liste(reste[:3])}", ou=", ".join(dict.fromkeys(x["appli"] for x in nc[2:])), delai="sous 60 jours"))
    if k["dc"] is not None and k["dc"] > 60:
        rows.append(dict(priorite=2, revele=f"Clients payés en {nombre(k['dc'], 0)} jours", fait="Relances et suivi des encaissements dans Sellflow", ou="Sellflow", delai="3 à 6 mois"))
    if k["rn_pct"] is not None and k["rn_pct"] < 5:
        rows.append(dict(priorite=3, revele=f"{nombre(k['rn_pct']) if k['rn_pct'] >= 0 else 'Aucun'} F de bénéfice sur 100 F" if k["rn_pct"] >= 0 else "Une perte sur l'exercice",
                         fait="Analyse des prix d'achat et de vente, suivi mensuel de la marge", ou="Sellflow, ComptaFlow", delai="6 à 12 mois"))
    if k["tn"] is not None and k["tn"] < 0:
        rows.append(dict(priorite=2, revele="Une trésorerie négative", fait="Suivi de la trésorerie chaque semaine, sur 13 semaines", ou="ComptaFlow", delai="dès ce mois-ci"))
    besoin = fin["reponses"].get("besoin") if fin["reponses"] else None
    if besoin and besoin != "NON":
        rows.append(dict(priorite=3, revele=f"Un besoin de financement ({BESOIN.get(besoin, 'autre')})", fait=f"Montage du dossier pour votre banque : {minuscule(fin['propose'] or 'financement adapté')}",
                         ou="Votre proposition 2027", delai="selon votre calendrier"))
    if k["df"] is not None and k["df"] < 30:
        rows.append(dict(priorite=3, revele=f"Fournisseurs payés en {nombre(k['df'], 0)} jours", fait="Regroupement des achats et négociation des échéances", ou="ComptaFlow", delai="3 à 6 mois"))
    if k["endet"] is not None and k["endet"] > 80:
        rows.append(dict(priorite=3, revele="Un endettement élevé", fait="Aucun nouvel emprunt non productif ; résultat mis en réserve", ou="ComptaFlow", delai="12 mois"))
    if not rows:
        rows.append(dict(priorite=3, revele="Des mesures dans les repères", fait="Tableau de bord mensuel pour garder la maîtrise", ou="ComptaFlow", delai="dès ce mois-ci"))
    rows.sort(key=lambda r: r["priorite"])
    return rows[:(5, 5, 4)[c["compact"]]]


def cap_2027(cap: dict, libelle: str, accompagnement: str) -> list[str]:
    """Boîte « Votre cap 2027 » : la réponse du client à gauche, comment le cabinet l'accompagne à droite."""
    phrase = nette(cap.get("phrase") or "")
    gauche = (["etiquette: Votre cap 2027", f"main: « {phrase} »", f"petit: Votre réponse au formulaire{f' ({libelle})' if libelle else ''}"] if phrase
              else ["etiquette: Votre cap 2027", f"main: {libelle}", "petit: Votre objectif principal pour 2027"] if libelle else [])
    droite = ["etiquette: Comment nous vous y amenons", f"texte: {nette(accompagnement)}"] if accompagnement else []
    if not gauche and not droite:
        return ["Vous n'avez pas précisé d'objectif pour 2027 : nous le définirons ensemble lors de l'entretien.", ""]
    if not gauche:
        return ["```cartes", "style: creme", *droite, "```", ""]
    if not droite:
        return ["```cartes", "style: creme", *gauche, "```", ""]
    return ["```cartes", "disposition: uni", "largeurs: 45,55", "style: creme", *gauche, "---", "style: creme", *droite, "```", ""]


def proposition_type(actuel: bool) -> list[str]:
    """Cartes habituelles de la page 5 : la proposition d'honoraires remise avec le dossier (un client actuel a son courrier)."""
    out = ["", "```cartes", "largeurs: 58,42", "style: noir", "etiquette: Notre proposition", "taille: 17", "titre: Votre proposition d'honoraires 2027",
           "texte: Elle vous est remise avec ce dossier : offre, volume, calcul ligne par ligne. Les frais hors honoraires figurent en additif.",
           "---", "style: blanc", "etiquette: Vos trois documents", "texte: **1.** Ce dossier de mesures", "texte: **2.** Votre proposition d'honoraires 2027",
           "texte: **3.** Votre planning 2027, avec le minimum à payer"]
    if actuel:
        out.append("note: Client actuel : votre courrier remplace la proposition.")
    return out + ["```"]


def montant_cfa(x: int) -> str:
    """100000 -> « 100 000 F CFA » (espaces insécables : le montant ne se coupe pas en fin de ligne)."""
    return f"{nombre(x, 0)} F CFA".replace(" ", " ")


def courrier_honoraires(ch: dict, compact: int) -> list[str]:
    """Cartes « Votre courrier d'honoraires 2027 » : ce que le courrier du cabinet dit, tel quel (rien n'est calculé ni complété) ;
    ce qu'il ne dit pas est absent. `compact` retire les lignes d'appoint."""
    gauche = ["style: noir", f"etiquette: Courrier {nette(ch['reference'])}", "taille: 17", "titre: Votre courrier d'honoraires 2027"]
    if ch.get("honoraire_actuel") is not None:
        gauche.append(f"ligne: Honoraire mensuel actuel | {montant_cfa(ch['honoraire_actuel'])}")
    for formule in ch.get("formules") or []:
        gauche.append(f"ligne: Formule {nette(formule['code'])} · {nette(formule['libelle'])} | {montant_cfa(formule['montant'])}")
    if ch.get("honoraire_2027") is not None:
        gauche.append(f"total: {LIBELLE_2027.get(ch.get('type_courrier'), 'Honoraire mensuel 2027')} | {montant_cfa(ch['honoraire_2027'])}")
    if not any(x.startswith(("ligne:", "total:")) for x in gauche):
        gauche.append("texte: Le détail de vos honoraires figure dans votre courrier.")
    if ch.get("date_effet"):
        gauche.append(f"texte: Date d'effet : {date_fr(ch['date_effet'])}.")
    if SOCLE_COURRIER.get(ch.get("socle")) and compact < 2:
        gauche.append(f"texte: {SOCLE_COURRIER[ch['socle']]}")
    if ch.get("date_reponse"):
        gauche.append(f"note: Réponse attendue au plus tard le {date_fr(ch['date_reponse'])}.")
    droite = ["style: blanc", "etiquette: Vos trois documents", "texte: **1.** Ce dossier de mesures", "texte: **2.** Votre courrier d'honoraires 2027",
              "texte: **3.** Votre planning 2027, avec le minimum à payer"]
    if compact < 1:
        droite.append("note: Votre courrier vous est remis avec ce dossier.")
    return ["```cartes", "largeurs: 62,38", *gauche, "---", *droite, "```"]


def carte_honoraire(h: dict, compact: int, actuel: dict | None = None) -> list[str]:
    """Cartes « Votre honoraire 2027 » d'un client sans courrier d'honoraires : l'honoraire calculé sur son chiffre d'affaires
    (honoraires_calcules), jamais un montant que le calcul n'a pas produit. Au-delà du plafond ou sans chiffre d'affaires fiable,
    une phrase dit que le collaborateur chiffre avec le client. `compact` retire les lignes d'appoint."""
    ancien = h["titre"] == honoraires_calcules.TITRE_ANCIEN_CLIENT
    gauche = ["style: noir", f"etiquette: {'Votre honoraire 2027' if ancien else 'Aperçu'}", "taille: 17", f"titre: {nette(h['titre'])}"]
    if h["statut"] == "SUR_DEVIS":
        gauche.append(f"texte: Au-delà de {nombre(honoraires_calcules.PLAFOND_CA / 1e6, 0)} M F CFA de chiffre d'affaires, vos honoraires sont établis sur devis "
                      "par votre collaborateur.")
    elif h["statut"] == "A_CALCULER" and h["motif"] == "INFERIEUR_ACTUEL":  # le barème donne moins que l'honoraire actuel : aucun montant écrit
        gauche.append("texte: Votre honoraire 2027 sera confirmé avec votre collaborateur à partir de votre situation actuelle.")
    elif h["statut"] == "A_CALCULER":
        gauche.append("texte: Votre honoraire 2027 sera calculé avec votre collaborateur à partir de votre chiffre d'affaires exact."
                      + (" Le chiffre d'affaires indiqué diffère de celui de vos documents." if h["motif"] == "ECART" else ""))
    if h["statut"] != "CALCULE" and h["motif"] != "INFERIEUR_ACTUEL" and h.get("actuel_annuel") and actuel:
        # l'honoraire que le client a indiqué reste écrit (repère pour l'entretien) ; au-dessus du barème, aucun montant n'est écrit
        gauche.append(f"ligne: Honoraire actuel | {montant_cfa(actuel['montant'])} {'par an' if actuel['periode'] == 'A' else 'par mois'}")
    if h["statut"] == "CALCULE":
        taux =nombre(float(honoraires_calcules.TAUX) * 100, 0)
        gauche += [f"ligne: Chiffre d'affaires retenu | {montant_cfa(h['ca'])}"]
        if compact < 2:
            gauche.append(f"petit: {SOURCE_CA[h['source']]}")
        gauche.append(f"petit: Barème : {taux} % du chiffre d'affaires, minimum {montant_cfa(honoraires_calcules.MINIMUM_ANNUEL)} par an.")
        if h["minimum_applique"] and compact < 1:
            gauche.append("petit: Le minimum annuel s'applique à votre chiffre d'affaires.")
        if h["actuel_annuel"] and actuel:  # honoraire que le client paie aujourd'hui, dans la période qu'il a indiquée
            gauche.append(f"ligne: Honoraire actuel | {montant_cfa(actuel['montant'])} {'par an' if actuel['periode'] == 'A' else 'par mois'}")
        gauche += [f"ligne: Honoraire annuel 2027 | {montant_cfa(h['annuel'])}", f"ligne: soit par mois | {montant_cfa(h['mensuel'])}"]
        if h.get("total_mensuel") is not None:  # socle des applications (honoraires_calcules.SOCLE_APPLICATIONS_MENSUEL)
            gauche += [f"ligne: Socle des applications | {montant_cfa(h['socle_mensuel'])} par mois",
                       f"total: Total mensuel 2027 | {montant_cfa(h['total_mensuel'])}"]
        else:  # objet rangé avant l'ajout du socle : l'honoraire annuel reste le total
            gauche[-2] = gauche[-2].replace("ligne: Honoraire annuel 2027", "total: Honoraire annuel 2027", 1)
        gauche.append("note: Aperçu à confirmer avec votre collaborateur lors de l'entretien.")
    droite = ["style: blanc", "etiquette: Vos deux documents", "texte: **1.** Ce dossier de mesures", "texte: **2.** Votre planning 2027, avec le minimum à payer"]
    return ["```cartes", "largeurs: 62,38", *gauche, "---", *droite, "```"]


def page5(c: dict, rows: list[dict]) -> list[str]:
    f = c["f"]
    libelle, accompagnement = CAP.get((f.get("cap_2027") or {}).get("categorie"), ("", ""))
    out = ["===PAGE===", "", "<!-- surtitre: Après la prise de mesures -->", "# La retouche, ajustée à votre entreprise", ""]
    out += cap_2027(f.get("cap_2027") or {}, libelle, accompagnement)
    out += ["<!-- table: " + ("petit ; " if c["compact"] else "") + "largeurs: 36,46,18 ; gras: 1 -->",
            "| Ce que la mesure a révélé | Ce que nous faisons | Où c'est prévu |", "|---|---|---|"]
    out += [f"| {nette(r['revele'])} | {nette(r['fait'])} | {nette(r['ou'])} |" for r in rows]
    courrier = c["d"].get("charte")
    if courrier:  # ancien client dont le courrier d'honoraires est confirmé : il remplace la proposition type
        out += [""] + courrier_honoraires(courrier, c["compact"])
        cases = " | ".join(nette(x["libelle"]) for x in courrier["coupon"])
    elif c["honoraire"]:  # pas de courrier : l'honoraire calculé sur le chiffre d'affaires
        out += [""] + carte_honoraire(c["honoraire"], c["compact"], f.get("honoraire_actuel"))
        cases = CASES_PAR_DEFAUT
    else:
        out += proposition_type(f.get("type_client") in ("ACTUEL", "REACTIVER"))
        cases = CASES_PAR_DEFAUT
    out += ["", "```decision", f"cases: {cases}",
            "champs: Date | Nom et signature du dirigeant", "```", "",
            "<!-- centre -->", "Votre collaborateur vous attend au stand · " + " · ".join(f"**{x}**" if x[0].isdigit() else x for x in CONTACT.split(" · ")), ""]
    if f.get("avis_donne"):
        out += ["<!-- mention -->", MERCI_AVIS, ""]
    # le diagnostic « sur vos seuls documents » n'est vrai qu'en mode fichiers : sinon la mention du mode dit d'où viennent les chiffres
    base = MENTION_DONNEES.get(c["mode"], "Diagnostic établi sur vos seuls documents.")
    return out + [f"<!-- pied: {base} Ni audit, ni certification des comptes, ni avis juridique. -->", ""]


# ------------------------------------------------------------------ page 6
def page6(c: dict) -> list[str]:
    out = ["===PAGE===", "", "# Annexe · le détail de vos mesures, ratio par ratio", ""]
    if not c["R"]:
        return out + ["Les mesures détaillées n'ont pas pu être calculées : nous les reprendrons avec vous lors de l'entretien.", ""]
    out += ["<!-- table: petit ; largeurs: 24,10,12,14,40 ; mono: 2,3 ; gras: 1,2 -->", "| Mesure | Valeur | Repère | Zone | Ce que cela veut dire |", "|---|---|---|---|---|"]
    for cle, titre in GROUPES_ANNEXE:
        out.append(f"| {{titre}} {titre} | | | | |")
        for ref in (r for r in referentiel().values() if r["mesure"] == cle):
            r = c["R"].get(ref["id"])
            texte = phrase_courte(r["commentaire"]) if r and r["commentaire"] else "Donnée manquante : à mesurer avec votre balance générale."
            out.append(f"| {nette(ref['libelle'])} | {valeur_ratio(r, ref['unite'])} | {repere(ref)} | {mot_zone(r['zone'] if r else 'non_evalue')} | {texte} |")
    version = c["analyse"].get("referentiel", "")
    out += ["", "<!-- mention -->",
            "Normes BCEAO : accords de classement des entreprises non financières (mars 2020). Autres repères : référentiel d'analyse du cabinet DC-KNOWING, "
            f"version du {version}. Calculs selon le SYSCOHADA révisé, sur vos seuls documents ou déclarations.", "",
            f"<!-- pied: Référentiel d'analyse des ratios{f', version du {date_fr(version)}' if version else ''} -->", "<!-- pagination: Annexe · page -->", ""]
    return out


# ------------------------------------------------------------------ rapport
def rediger(d: dict, M, compact: int = 0) -> tuple[str, dict]:
    """Markdown du rapport (6 pages) et résumé (scores, verdict, plan d'action) pour la base et la liste des conseillers."""
    c = contexte(d, M, compact)
    e, k, meta = c["e"], c["k"], d["ia"]["meta"]
    rows = retouches(c)
    jj = lambda iso: f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}"
    front = ["---", f"entreprise: {nette(e['nom_affiche'])}", f"periode: Exercice {k['_annee']} (du {jj(meta['period_start'])} au {jj(meta['period_end'])})",
             f"date: {jj(e['jour_evenement'])}", f"reference: {e['reference_job']}", "---", ""]
    md = front + page1(c) + page2(c) + page3(c) + page4(c) + page5(c, rows) + page6(c)
    fin = c["finance"]
    resume = dict(performance=c["perf"]["score"], note_perf=c["perf"]["grade"], conformite=c["conf"]["score"], note_conf=c["conf"]["grade"],
                  bancabilite=fin["verdict"], budget_minimum=c["budget"]["total"], mode_compact=compact,
                  honoraire_calcule=c["honoraire"],  # None : courrier d'honoraires confirmé, repris tel quel
                  actions=[r["fait"] for r in rows],
                  plan=[dict(priorite=f"P{r['priorite']}", action=r["fait"], delai=r["delai"], module=r["ou"]) for r in rows])
    return "\n".join(md), resume
