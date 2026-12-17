"""Courriers d'honoraires établis pour les anciens clients (phase 1, décembre 2026).

Le cabinet rédige un courrier Word par client (référence DCK/HON-2027/n°001…). Ce module :
- LIT un courrier importé (`lire_courrier`) : référence, société, honoraires, formules, dates, socle, coupon-réponse. Rien n'est
  inventé : une ambiguïté est signalée dans `alertes`, jamais tranchée en silence ;
- RETROUVE le courrier d'un dossier (`normaliser_nom`, `rechercher`, `rattacher`). Seul l'e-mail de session, identique à celui que
  le conseiller a saisi sur le courrier, confirme tout seul. Le NCC et le nom sont déclaratifs (un visiteur pourrait lire le tarif
  d'un autre client) : ils ne font que SUGGÉRER, un collaborateur confirme ;
- fabrique les vues du courrier pour l'espace conseillers, pour le visiteur et pour la page 5 du rapport.

Les courriers contiennent des tarifs de clients : jamais dans un journal, ni dans un test (les tests fabriquent des courriers fictifs).
"""
from __future__ import annotations

import difflib
import io
import logging
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from datetime import date

from .db import now_iso

log = logging.getLogger("jpo.chartes")
ANCIENS_CLIENTS = ("ACTUEL", "REACTIVER")  # type_client des anciens clients : ADHÉRENT CGA et client du cabinet
SEUIL_SUGGESTION = 0.6
MAX_CANDIDATS = 3
TAILLE_MAX_XML = 4 * 1024 * 1024   # word/document.xml d'un courrier : quelques dizaines de Ko ; garde-fou contre une archive piégée
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_DOCX = 3 * 1024 * 1024         # un courrier fait quelques dizaines de Ko ; au-delà, ce n'est pas un courrier
MAX_DECOMPRESSE = 30 * 1024 * 1024  # total de ce qu'un .zip peut contenir une fois ouvert (garde-fou contre une archive piégée)
MAX_ENTREES_ZIP = 100
SOCLE_FRANCS = 10_000              # socle d'applications des courriers « offert d'avril à juin 2027 »

# ------------------------------------------------------------------ lecture d'un courrier Word
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MOIS = {"janvier": 1, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7, "aout": 8, "septembre": 9,
        "octobre": 10, "novembre": 11, "decembre": 12}
DATE_FR = r"(\d{1,2})(?:er|ère)?\s+([A-Za-zéèêûîôàç]+)\s+(\d{4})"
MONTANT = re.compile(r"(\d[\d ]*\d|\d)\s*F\s*CFA", re.I)
CASE = re.compile(r"^[☐□❏❐❑]\s*(.+)$")


class CourrierIllisible(ValueError):
    """Fichier qui n'est pas un courrier d'honoraires lisible (message sans contenu du courrier)."""


def _sans_accents(texte: str) -> str:
    decompose = unicodedata.normalize("NFKD", texte.replace("œ", "oe").replace("Œ", "OE").replace("æ", "ae"))
    return "".join(c for c in decompose if not unicodedata.combining(c))


def _propre(texte: str) -> str:
    """Espaces insécables et fines remplacés, espaces répétés réduits (les montants s'écrivent « 100 000 F CFA » avec des insécables)."""
    return re.sub(r"[ \t\r\n]+", " ", re.sub(r"[    ]", " ", texte)).strip()


def _apostrophes(texte: str) -> str:
    return re.sub(r"[’‘ʼ`´]", "'", texte)


def _cle(texte: str) -> str:
    """Texte comparable : sans accents, minuscules, apostrophes droites."""
    return _sans_accents(_apostrophes(texte)).lower()


def _texte_paragraphe(p: ET.Element) -> str:
    morceaux = []
    for run in p.iter(W + "r"):  # les « w:tab » des propriétés du paragraphe sont des taquets, pas des tabulations
        for el in run:
            if el.tag == W + "t":
                morceaux.append(el.text or "")
            elif el.tag in (W + "tab", W + "br", W + "cr"):
                morceaux.append(" ")
    return _propre("".join(morceaux))


def _blocs(parent: ET.Element) -> list[tuple[str, object]]:
    """Contenu du document dans l'ordre : ("p", texte) pour un paragraphe, ("tr", [cellules]) pour une ligne de tableau."""
    out: list[tuple[str, object]] = []
    for el in parent:
        if el.tag == W + "p":
            out.append(("p", _texte_paragraphe(el)))
        elif el.tag == W + "tbl":
            for tr in el.iter(W + "tr"):
                cellules = [" / ".join(t for t in (_texte_paragraphe(p) for p in tc.findall(W + "p")) if t) for tc in tr.findall(W + "tc")]
                out.append(("tr", cellules))
        elif el.tag == W + "sdt":  # contrôle de contenu : son contenu compte comme le reste
            for contenu in el.findall(W + "sdtContent"):
                out += _blocs(contenu)
    return out


def _lire_docx(contenu: bytes) -> list[tuple[str, object]]:
    try:
        with zipfile.ZipFile(io.BytesIO(contenu)) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > TAILLE_MAX_XML:
                raise CourrierIllisible("document Word trop volumineux")
            xml = z.read(info)
    except (zipfile.BadZipFile, KeyError) as e:
        raise CourrierIllisible("ce fichier n'est pas un document Word (.docx) lisible") from e
    if b"<!DOCTYPE" in xml[:2000].upper() or b"<!ENTITY" in xml.upper():
        raise CourrierIllisible("document Word refusé (déclaration de type de document)")
    try:  # sans DOCTYPE ni ENTITY (refusés plus haut), l'analyseur n'a ni entité à développer ni ressource externe à charger
        racine = ET.fromstring(xml)  # noqa: S314
    except ET.ParseError as e:
        raise CourrierIllisible("document Word illisible (XML invalide)") from e
    corps = racine.find(W + "body")
    if corps is None:
        raise CourrierIllisible("document Word sans contenu")
    return _blocs(corps)


def _montant(texte: str) -> int | None:
    m = MONTANT.search(_propre(texte))
    return int(m.group(1).replace(" ", "")) if m else None


def _date(texte: str) -> str | None:
    """Première date française du texte (« 1er avril 2027 ») au format AAAA-MM-JJ, ou None."""
    for m in re.finditer(DATE_FR, _propre(texte)):
        mois = MOIS.get(_sans_accents(m.group(2)).lower())
        if mois:
            try:
                return date(int(m.group(3)), mois, int(m.group(1))).isoformat()
            except ValueError:
                return None
    return None


def _slug(texte: str, longueur: int = 40) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _cle(texte)).strip("-")[:longueur].strip("-") or "courrier"


def chemin_stockage(numero: int | None, raison_sociale: str) -> str:
    """Emplacement du courrier dans le bucket « rapports » : préfixe « chartes/ », qui n'est le dossier d'aucun visiteur."""
    return f"chartes/{(numero or 0):03d}-{_slug(raison_sociale)}.docx"


def _code_choix(libelle: str) -> str | None:
    cle = _cle(libelle)
    if m := re.search(r"formule ([a-z])\b", cle):
        return f"formule_{m.group(1)}"
    if "pris connaissance" in cle:
        return "pris_connaissance"
    if "entretien" in cle:
        return "entretien"
    if re.match(r"j'accepte", cle):
        return "accepte"
    return None


def _coupon(paragraphes: list[str], alertes: list[str]) -> list[dict]:
    coupon, vus = [], set()
    for texte in paragraphes:
        if not (m := CASE.match(texte)):
            continue
        libelle = m.group(1).strip()
        code = _code_choix(libelle)
        if code is None:
            alertes.append("Un choix du coupon-réponse n'a pas été reconnu : il porte un code générique.")
            code = f"choix_{len(coupon) + 1}"
        if code in vus:
            code = f"{code}_{len(coupon) + 1}"
        vus.add(code)
        coupon.append({"code": code, "libelle": libelle})
    if not coupon:
        alertes.append("Aucun coupon-réponse (cases ☐) trouvé : le client ne pourra pas répondre en ligne.")
    return coupon


def _formules(lignes: list[list[str]], alertes: list[str]) -> list[dict]:
    formules = []
    for cellules in lignes:
        m = re.match(r"^([A-Z])\s*[—–-]\s*(.+)$", cellules[0]) if cellules else None
        montant = _montant(cellules[-1]) if len(cellules) >= 3 else None
        if not m or montant is None:
            alertes.append("Une ligne du tableau des formules n'a pas pu être lue.")
            continue
        formules.append({"code": m.group(1), "libelle": m.group(2).strip(), "montant": montant})
    return formules


def _tableau(tableau: list[list[str]], alertes: list[str]) -> dict:
    """Lignes du tableau Désignation | Montant : honoraire actuel, honoraire 2027 (et sa nature), socle."""
    t = {"actuel": None, "annee": None, "nature": None, "date_ligne": None, "socle_cellule": None}
    for cellules in tableau:
        if len(cellules) < 2:
            continue
        libelle, valeur = cellules[0], cellules[1]
        cle = _cle(libelle)
        if cle in ("designation", "montant"):
            continue
        if cle.startswith("honoraire mensuel actuel"):
            t["actuel"] = _montant(valeur) if t["actuel"] is None else t["actuel"]
        elif m := re.match(r"honoraire mensuel (a compter du|maintenu|propose)", cle):
            if t["annee"] is None:
                t["annee"], t["nature"], t["date_ligne"] = _montant(valeur), m.group(1), _date(libelle)
        elif cle.startswith("socle"):
            t["socle_cellule"] = valeur
        else:
            alertes.append(f"Ligne inconnue du tableau : « {libelle[:60]} ».")
    return t


def _socle(cellule: str | None, prose: list[str], alertes: list[str]) -> str:
    """OFFERT (10 000 F par mois, avril à juin 2027 offerts) · INCLUS · NON_PRECISE. La ligne du tableau prime sur le texte."""
    if cellule is not None:
        cle = _cle(cellule)
        if "offert" in cle:
            if _montant(cellule) not in (None, SOCLE_FRANCS) or not re.search(r"avril.*juin", cle):
                alertes.append("Socle d'applications offert : montant ou période différents du modèle habituel, à vérifier.")
            return "OFFERT"
        if "inclus" in cle:
            return "INCLUS"
        alertes.append("Socle d'applications : texte de la ligne non reconnu.")
        return "NON_PRECISE"
    if m := re.search(r"socle[^.]*factur[^.]*\.[^.]*trois premiers mois[^.]*offerts[^.]*juillet 2027", _cle(" ".join(prose))):
        alertes.append("Socle d'applications lu dans le texte du courrier (aucune ligne dans le tableau).")
        if _montant(m.group(0)) not in (None, SOCLE_FRANCS):
            alertes.append("Socle d'applications offert : montant différent du modèle habituel, à vérifier.")
        return "OFFERT"
    return "NON_PRECISE"


def _actuel_dans_le_texte(prose: list[str]) -> int | None:
    m = re.search(r"honoraire(?: mensuel)?(?: actuel)? de (\d[\d ]*\d|\d)\s*F\s*CFA par mois", _propre(" ".join(prose)), re.I)
    return int(m.group(1).replace(" ", "")) if m else None


def _type_courrier(formules: list[dict], nature: str | None, objet: str) -> str | None:
    if formules:
        return "FORMULES"
    if nature == "propose" or _cle(objet).startswith("proposition d'honoraires"):
        return "PROPOSITION"
    return {"maintenu": "MAINTIEN", "a compter du": "HAUSSE"}.get(nature or "")


def _entete(paragraphes: list[str], coupon_nom: str | None, alertes: list[str]) -> tuple[str, str | None]:
    """Société et destinataire : la société est entre la ligne « Abidjan, le … » et « À l'attention de … »."""
    visees = [re.match(r"^À\s+l'attention de\s*(.*)$", _apostrophes(p), re.I) for p in paragraphes]
    i_att = next((i for i, m in enumerate(visees) if m), None)
    i_date = next((i for i, p in enumerate(paragraphes) if re.match(r"^[^,]{1,40}, le \d", p)), None)
    attention = None
    if i_att is not None:
        brut = visees[i_att].group(1).strip()
        attention = None if _cle(brut) in ("la direction", "") else brut
    noms = [p for p in paragraphes[i_date + 1:i_att] if p] if i_att is not None and i_date is not None and i_date < i_att else []
    if len(noms) > 1:
        alertes.append("Raison sociale lue sur plusieurs lignes : à vérifier.")
    nom = " ".join(noms) or coupon_nom or ""
    if not noms and coupon_nom:
        alertes.append("Raison sociale lue sur le coupon-réponse (absente de l'en-tête).")
    if noms and coupon_nom and normaliser_nom(nom) != normaliser_nom(coupon_nom):
        alertes.append("La raison sociale du coupon-réponse diffère de celle de l'en-tête : à vérifier.")
    return nom, attention


def _dates(prose: list[str], date_ligne: str | None, alertes: list[str]) -> tuple[str | None, str | None]:
    texte = _propre(" ".join(prose))
    m = re.search(rf"prendront effet le {DATE_FR}", texte, re.I)
    effet_texte = _date(m.group(0)) if m else None
    if date_ligne and effet_texte and date_ligne != effet_texte:
        alertes.append("Deux dates d'effet différentes (ligne d'honoraire du tableau et phrase finale) : la date du tableau est retenue.")
    effet = date_ligne or effet_texte
    if effet is None:
        alertes.append("Date d'effet introuvable.")
    m = re.search(rf"réponse au plus tard le {DATE_FR}", texte, re.I) or re.search(rf"à retourner avant le {DATE_FR}", texte, re.I)
    reponse = _date(m.group(0)) if m else None
    if reponse is None:
        alertes.append("Date limite de réponse introuvable.")
    return effet, reponse


def _montants(type_courrier: str | None, t: dict, formules: list[dict], prose: list[str], alertes: list[str]) -> tuple[int | None, int | None]:
    """(honoraire actuel, honoraire 2027). Un montant absent reste None et se signale ; seul « maintenu » donne l'actuel."""
    actuel, annee = t["actuel"], t["annee"]
    if type_courrier == "MAINTIEN":
        if actuel is None:
            actuel = annee
            alertes.append("Honoraire actuel non indiqué à part : repris de l'honoraire maintenu.")
        elif annee is not None and actuel != annee:
            alertes.append("Honoraire « maintenu » différent de l'honoraire actuel : à vérifier.")
    elif type_courrier == "PROPOSITION":
        if actuel is None:
            alertes.append("Proposition : aucun honoraire actuel dans ce courrier.")
    elif actuel is None:
        actuel = _actuel_dans_le_texte(prose)
        alertes.append("Honoraire actuel absent du tableau : repris du texte du courrier." if actuel is not None else "Honoraire actuel introuvable.")
    if type_courrier == "FORMULES":
        annee = None  # les montants sont ceux des formules
    elif annee is None:
        alertes.append("Honoraire 2027 introuvable.")
    elif actuel is not None and annee < actuel:
        alertes.append("Honoraire 2027 inférieur à l'honoraire actuel : à vérifier.")
    if any("titre d'information" in _cle(p) and MONTANT.search(_propre(p)) for p in prose):
        alertes.append("Un montant cité « à titre d'information » dans le texte n'est pas retenu comme honoraire 2027.")
    return actuel, annee


def lire_courrier(contenu: bytes, nom_fichier: str) -> dict:
    """Ce que le courrier Word définit, sous la forme des colonnes de `chartes_catalogue` (sauf identifiant, NCC, e-mail et chemin).
    Lève CourrierIllisible si ce n'est pas un courrier du cabinet (référence DCK/HON introuvable)."""
    blocs = _lire_docx(contenu)
    paragraphes = [t for genre, t in blocs if genre == "p"]
    texte = "\n".join(p for p in paragraphes if p)
    ref = re.search(r"Réf\.?\s*:\s*DCK/HON-(\d{4})/n[°º]\s*(\d{3})", texte)
    if not ref:
        raise CourrierIllisible("référence « DCK/HON-… » introuvable : ce n'est pas un courrier d'honoraires du cabinet")
    alertes: list[str] = []
    coupon_nom = next((m.group(1).strip() for p in paragraphes if (m := re.match(r"^COUPON.RÉPONSE\s*[—–-]\s*(.+?)\s*[—–-]\s*Réf", p))), None)
    nom, attention = _entete(paragraphes, coupon_nom, alertes)
    if not nom:
        raise CourrierIllisible("raison sociale introuvable")
    objet = next((m.group(1).strip() for p in paragraphes if (m := re.match(r"^Objet\s*:\s*(.+)$", p))), None)
    lignes = [c for genre, c in blocs if genre == "tr"]
    entete_formules = bool(lignes) and len(lignes[0]) >= 3 and _cle(lignes[0][0]).startswith("formule")
    formules = _formules(lignes[1:], alertes) if entete_formules else []
    t = _tableau([] if entete_formules else lignes, alertes)
    prose = [p for p in paragraphes if p and not CASE.match(p)]
    type_courrier = _type_courrier(formules, t["nature"], objet or "")
    if type_courrier is None:
        alertes.append("Type de courrier non reconnu (ni formules, ni honoraire maintenu, proposé ou à compter d'une date).")
    actuel, annee = _montants(type_courrier, t, formules, prose, alertes)
    effet, reponse = _dates(prose, t["date_ligne"], alertes)
    numero = int(ref.group(2))
    return {"reference": f"DCK/HON-{ref.group(1)}/n°{ref.group(2)}", "numero": numero, "raison_sociale": nom, "nom_normalise": normaliser_nom(nom),
            "attention": attention, "objet": objet, "type_courrier": type_courrier, "honoraire_actuel": actuel, "honoraire_2027": annee,
            "formules": formules or None, "date_effet": effet, "date_reponse": reponse, "socle": _socle(t["socle_cellule"], prose, alertes),
            "coupon": _coupon(paragraphes, alertes), "alertes": alertes,
            "nom_fichier": re.sub(r"[\x00-\x1f\x7f]", " ", re.split(r"[/\\]", nom_fichier)[-1]).strip()[:200] or "courrier.docx"}


# ------------------------------------------------------------------ noms : normalisation et ressemblance
FORMES_JURIDIQUES = {"sarl", "sas", "sasu", "sa", "eurl", "snc", "scs", "sci", "gie", "ets", "etablissement", "etablissements"}
LIAISONS = {"de", "du", "des", "d", "la", "le", "les", "l", "et", "au", "aux", "en", "un", "une"}
# Jetons « génériques » : ils ne distinguent pas une société d'une autre (« ORKA GROUP » et « VELTRA GROUP » ne se ressemblent pas
# parce qu'elles sont toutes deux un groupe). Ignorés tant qu'il reste un jeton distinctif.
GENERIQUES = {"group", "groupe", "societe", "entreprise", "cabinet", "centre", "etude", "maitre", "ecole", "international", "ci"}
ELISION = re.compile(r"\b(?:[ldjmnstc]|qu)'(?=[a-z0-9])")
POIDS_LETTRE = 0.4   # un jeton d'une seule lettre (« B » de B-HOME) distingue peu
FAUTE_DE_FRAPPE = 0.9  # valeur d'un mot tapé avec une faute
POIDS_VISITEUR = 0.65  # part de la couverture du nom tapé (un visiteur tape souvent une partie du nom) ; le reste : couverture du courrier


@dataclass(frozen=True)
class Nom:
    jetons: tuple[str, ...]   # jetons distinctifs
    tous: tuple[str, ...]     # sans formes juridiques ni mots de liaison, génériques compris
    alias: tuple[str, ...]    # sigle entre parenthèses, par exemple (SIH)


def _jetons(texte: str) -> list[str]:
    t = ELISION.sub("", _cle(texte))
    mots, fusion = re.sub(r"[^a-z0-9]+", " ", t).split(), []
    for mot in mots:  # « A & I » et « A.I » donnent « ai » ; « S.A.R.L. » donne « sarl »
        if len(mot) == 1 and fusion and len(fusion[-1][-1]) == 1:
            fusion[-1].append(mot)
        else:
            fusion.append([mot])
    return [x for x in ("".join(g) for g in fusion) if x not in FORMES_JURIDIQUES and x not in LIAISONS]


def analyser(texte: str) -> Nom:
    alias: list[str] = []

    def retirer(m: re.Match) -> str:
        mots = _jetons(m.group(1))
        if len(mots) == 1 and len(mots[0]) >= 2:
            alias.append(mots[0])
        return " "

    tous = _jetons(re.sub(r"\(([^()]*)\)", retirer, texte))
    return Nom(tuple(x for x in tous if x not in GENERIQUES) or tuple(tous), tuple(tous), tuple(alias))


def normaliser_nom(texte: str) -> str:
    """Minuscules, sans accents ni ponctuation, formes juridiques (SARL, SAS…) retirées, sigle entre parenthèses gardé en dernier."""
    n = analyser(texte)
    return " ".join([*n.tous, *n.alias])


def _poids(jeton: str) -> float:
    return POIDS_LETTRE if len(jeton) == 1 else 1.0


def _distance(a: str, b: str) -> int:
    """Distance d'édition (insertion, suppression, remplacement, inversion de deux lettres voisines comptent pour 1)."""
    d = [[max(i, j) if min(i, j) == 0 else 0 for j in range(len(b) + 1)] for i in range(len(a) + 1)]
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[-1][-1]


def _jetons_proches(a: str, b: str) -> float:
    """1 si identiques ; 0,9 pour une seule faute de frappe (deux dans un mot de 9 lettres ou plus), seulement dans un mot de 5 lettres
    ou plus : « voltique » et « ovtique » sont deux mots, pas une faute."""
    if a == b:
        return 1.0
    plus_court = min(len(a), len(b))
    if plus_court < 5:
        return 0.0
    return FAUTE_DE_FRAPPE if _distance(a, b) <= (2 if plus_court >= 9 else 1) else 0.0


def _score_jetons(tape: tuple[str, ...], courrier: tuple[str, ...]) -> float:
    if not tape or not courrier:
        return 0.0
    paires = sorted(((_jetons_proches(a, b), i, j) for i, a in enumerate(tape) for j, b in enumerate(courrier)), key=lambda p: (-p[0], p[1], p[2]))
    pris_a: set[int] = set()
    pris_b: set[int] = set()
    couvert_a = couvert_b = 0.0
    for s, i, j in paires:
        if s and i not in pris_a and j not in pris_b:
            pris_a.add(i)
            pris_b.add(j)
            couvert_a += _poids(tape[i]) * s
            couvert_b += _poids(courrier[j]) * s
    part_a = couvert_a / sum(map(_poids, tape))
    part_b = couvert_b / sum(map(_poids, courrier))
    return POIDS_VISITEUR * part_a + (1 - POIDS_VISITEUR) * part_b


def _variantes(n: Nom) -> list[tuple[str, ...]]:
    return [n.jetons, *([(*n.jetons, *n.alias)] if n.alias else []), *[(a,) for a in n.alias]]


def _score_chaines(a: str, b: str) -> float:
    """Ressemblance des noms collés (« bhome » = « b home »). Sous 0,5, difflib ne mesure que le hasard : l'écart est ramené à 0."""
    return max(0.0, (difflib.SequenceMatcher(None, a, b).ratio() - 0.5) * 2)


def score_noms(tape: str, courrier: str) -> float:
    """Ressemblance entre le nom tapé et le nom du courrier, de 0 à 1 (voir rechercher)."""
    n_tape, n_courrier = analyser(tape), analyser(courrier)
    meilleur = 0.0
    for vt in _variantes(n_tape):
        for vc in _variantes(n_courrier):
            if vt and vc:
                meilleur = max(meilleur, _score_jetons(vt, vc), _score_chaines("".join(vt), "".join(vc)))
    return round(min(meilleur, 1.0), 3)


def rechercher(nom: str, catalogue: list[dict], seuil: float = SEUIL_SUGGESTION, maximum: int = MAX_CANDIDATS) -> list[dict]:
    """Courriers dont la société ressemble à `nom` : [{id, reference, raison_sociale, score}], du plus proche au moins proche.
    Le score combine les jetons communs (pondérés : une lettre seule compte peu, le sigle entre parenthèses est un jeton de plus)
    et la ressemblance des noms collés. Une suggestion, jamais une certitude : « X HOME » et « X CONSTRUCTION » d'un même groupe
    ne se confondent pas (score 0,5), « X » seul propose les deux."""
    trouves = []
    for entree in catalogue:
        score = score_noms(nom, entree["raison_sociale"])
        if score >= seuil:
            trouves.append({"id": entree["id"], "reference": entree["reference"], "raison_sociale": entree["raison_sociale"], "score": score})
    trouves.sort(key=lambda c: (-c["score"], c["reference"]))
    return trouves[:maximum]


def normaliser_ncc(texte: str | None) -> str | None:
    """NCC en majuscules, sans espace, point ni tiret ; None si vide."""
    brut = re.sub(r"[\s.\-]", "", texte or "").upper()
    return brut or None


# ------------------------------------------------------------------ rattachement d'un dossier à son courrier
def est_ancien_client(job: dict) -> bool:
    return (job.get("form") or {}).get("type_client") in ANCIENS_CLIENTS


def a_traiter(ligne: dict | None) -> bool:
    """Un collaborateur doit encore décider (confirmer un courrier ou choisir « aucune ») : suggestion en attente, ou rien trouvé."""
    return ligne is None or ligne["statut"] == "SUGGEREE"


def _candidat(entree: dict, score: float) -> dict:
    return {"id": entree["id"], "reference": entree["reference"], "raison_sociale": entree["raison_sociale"], "score": score}


def _evaluer(job: dict, catalogue: list[dict]) -> dict | None:
    """Ce que le serveur peut déduire seul. E-mail de session identique à celui du courrier (un seul courrier) : confirmé.
    Sinon des suggestions (e-mail partagé par plusieurs courriers, NCC identique, nom proche) ; aucune : None."""
    form = job["form"]
    courriel, ncc = (job.get("email") or "").lower(), normaliser_ncc(form.get("ncc"))
    par_email = [c for c in catalogue if c.get("email") and c["email"].lower() == courriel]
    if len(par_email) == 1:
        c = par_email[0]
        return {"statut": "CONFIRMEE", "methode": "EMAIL", "score": 1.0, "catalogue_id": c["id"], "reference": c["reference"],
                "raison_sociale": c["raison_sociale"], "candidats": [], "confirme_par": "e-mail vérifié", "confirme_le": now_iso()}
    nom = form.get("raison_sociale") or ""
    candidats = [_candidat(c, score_noms(nom, c["raison_sociale"])) for c in par_email]  # plusieurs courriers pour une même adresse
    candidats.sort(key=lambda c: (-c["score"], c["reference"]))
    par_ncc = [c for c in catalogue if ncc and normaliser_ncc(c.get("ncc")) == ncc and c not in par_email]
    candidats += [_candidat(c, 1.0) for c in par_ncc]
    candidats += [c for c in rechercher(nom, catalogue) if c["id"] not in {x["id"] for x in candidats}]
    if not candidats:
        return None
    methode = "EMAIL" if par_email else "NCC" if par_ncc else "NOM"
    meilleur = candidats[0]
    return {"statut": "SUGGEREE", "methode": methode, "score": meilleur["score"], "catalogue_id": meilleur["id"],
            "reference": meilleur["reference"], "raison_sociale": meilleur["raison_sociale"], "candidats": candidats[:MAX_CANDIDATS],
            "confirme_par": None, "confirme_le": None}


def _figee(ligne: dict, job: dict, par_id: dict[str, dict]) -> bool:
    """Décision à ne jamais défaire en rafraîchissant : « aucune », une confirmation de collaborateur, et une confirmation par e-mail
    tant que l'e-mail du courrier est toujours celui du dossier (ou que le dossier est parti)."""
    if ligne["statut"] == "AUCUNE":
        return True
    if ligne["statut"] != "CONFIRMEE":
        return False
    if ligne["methode"] != "EMAIL" or job.get("statut") == "ENVOYE":
        return True
    entree = par_id.get(ligne.get("catalogue_id") or "")
    return bool(entree and entree.get("email") and entree["email"].lower() == (job.get("email") or "").lower())


def rattacher(db, job: dict, catalogue: list[dict] | None = None) -> dict | None:
    """Crée ou rafraîchit la ligne `chartes_honoraires` d'un ancien client (idempotent). Renvoie la ligne, ou None (pas un ancien
    client, ou aucun courrier ne correspond). Ne défait jamais « aucune » ni la confirmation d'un collaborateur."""
    if not est_ancien_client(job):
        return None
    ligne = db.charte_de(job["id"])
    catalogue = db.catalogue() if catalogue is None else catalogue
    if ligne and _figee(ligne, job, {c["id"]: c for c in catalogue}):
        return ligne
    nouvelle = _evaluer(job, catalogue)
    if nouvelle is None:
        if ligne:
            db.charte_supprimer(job["id"])
        return None
    if ligne and all(ligne.get(k) == nouvelle[k] for k in ("statut", "methode", "catalogue_id", "score", "candidats")):
        return ligne
    return db.charte_enregistrer(job["id"], {**nouvelle, "reponse": None, "reponse_libelle": None, "reponse_le": None})


def rattacher_tous(db, jobs: list[dict]) -> list[str]:
    """Relance le rattachement des dossiers d'anciens clients dont la décision reste ouverte (import, e-mail ou NCC modifié) ;
    un dossier déjà envoyé n'est jamais retouché. Renvoie les identifiants des dossiers dont le rattachement a changé. Une panne
    sur un dossier n'arrête pas les autres."""
    anciens = [j for j in jobs if est_ancien_client(j) and j["statut"] != "ENVOYE"]
    lignes = db.chartes_de([j["id"] for j in anciens])
    catalogue = db.catalogue()
    par_id = {c["id"]: c for c in catalogue}
    modifies: list[str] = []
    for job in anciens:
        ligne = lignes.get(job["id"])
        if ligne and _figee(ligne, job, par_id):
            continue
        try:
            if rattacher(db, job, catalogue) != ligne:
                modifies.append(job["id"])
        except Exception:  # noqa: BLE001 — un dossier en échec ne bloque pas les autres
            log.exception("rattachement du dossier %s impossible", job["id"])
    return modifies


def confirmer(db, job: dict, entree: dict, par: str) -> dict:
    """Un collaborateur confirme le courrier du dossier (méthode MANUEL). Garde le score de la suggestion si c'était ce courrier."""
    ancienne = db.charte_de(job["id"]) or {}
    meme = ancienne.get("catalogue_id") == entree["id"]
    return db.charte_enregistrer(job["id"], {
        "statut": "CONFIRMEE", "methode": "MANUEL", "score": ancienne.get("score") if meme else None, "catalogue_id": entree["id"],
        "reference": entree["reference"], "raison_sociale": entree["raison_sociale"], "candidats": ancienne.get("candidats") or [],
        "confirme_par": par, "confirme_le": now_iso(), "reponse": None, "reponse_libelle": None, "reponse_le": None})


def ecarter(db, job: dict, par: str) -> dict:
    """Un collaborateur décide que ce dossier n'a pas de courrier d'honoraires (statut AUCUNE)."""
    ancienne = db.charte_de(job["id"]) or {}
    return db.charte_enregistrer(job["id"], {
        "statut": "AUCUNE", "methode": "MANUEL", "score": None, "catalogue_id": None, "reference": None, "raison_sociale": None,
        "candidats": ancienne.get("candidats") or [], "confirme_par": par, "confirme_le": now_iso(), "reponse": None,
        "reponse_libelle": None, "reponse_le": None})


def reinitialiser(db, job: dict) -> dict | None:
    """Annule toute décision : le rattachement repart de zéro (e-mail, NCC, nom)."""
    db.charte_supprimer(job["id"])
    return rattacher(db, job)


def repondre(db, ligne: dict, entree: dict, code: str) -> dict:
    """Réponse du client au coupon : `code` doit être un choix du courrier. La dernière réponse compte. Lève ValueError sinon."""
    choix = next((c for c in entree["coupon"] if c["code"] == code), None)
    if choix is None:
        raise ValueError("Ce choix ne figure pas dans le coupon-réponse de votre courrier.")
    maintenant = now_iso()
    db.charte_enregistrer(ligne["rapport_id"], {"reponse": code, "reponse_libelle": choix["libelle"], "reponse_le": maintenant})
    return {"code": code, "libelle": choix["libelle"], "le": maintenant}


# ------------------------------------------------------------------ vues
def _reponse(ligne: dict | None) -> dict | None:
    return {"code": ligne["reponse"], "libelle": ligne["reponse_libelle"], "le": ligne["reponse_le"]} if ligne and ligne.get("reponse") else None


def vue_conseiller(job: dict, ligne: dict | None, catalogue: dict[str, dict]) -> dict | None:
    """Objet `charte` de chaque dossier dans l'espace conseillers : null pour un prospect. Pour une suggestion, le détail est celui du
    meilleur candidat (le conseiller compare avant de confirmer)."""
    if not est_ancien_client(job):
        return None
    entree = catalogue.get((ligne or {}).get("catalogue_id") or "") or {}
    return {
        "ancien_client": True, "statut": ligne["statut"] if ligne else "NON_TROUVEE", "methode": (ligne or {}).get("methode"),
        "attention": entree.get("attention"),
        "score": float(ligne["score"]) if ligne and ligne.get("score") is not None else None,
        "catalogue_id": entree.get("id") or (ligne or {}).get("catalogue_id"),
        "reference": entree.get("reference") or (ligne or {}).get("reference"),
        "raison_sociale": entree.get("raison_sociale") or (ligne or {}).get("raison_sociale"),
        "type_courrier": entree.get("type_courrier"), "honoraire_actuel": entree.get("honoraire_actuel"),
        "honoraire_2027": entree.get("honoraire_2027"), "formules": entree.get("formules"), "date_effet": entree.get("date_effet"),
        "alertes": entree.get("alertes") or [], "candidats": (ligne or {}).get("candidats") or [], "coupon": entree.get("coupon") or [],
        "reponse": _reponse(ligne), "confirme_par": (ligne or {}).get("confirme_par"), "confirme_le": (ligne or {}).get("confirme_le")}


def vue_visiteur(job: dict, ligne: dict | None, entree: dict | None) -> dict | None:
    """Résumé du courrier pour son destinataire : seulement une fois le dossier ENVOYÉ avec un courrier CONFIRMÉ."""
    if not disponible(job, ligne) or not entree:
        return None
    return {"disponible": True, "reference": entree["reference"], "objet": entree.get("objet"), "type_courrier": entree.get("type_courrier"),
            "honoraire_actuel": entree.get("honoraire_actuel"), "honoraire_2027": entree.get("honoraire_2027"), "formules": entree.get("formules"),
            "date_effet": entree.get("date_effet"), "date_reponse": entree.get("date_reponse"), "coupon": entree["coupon"],
            "reponse": _reponse(ligne)}


def disponible(job: dict, ligne: dict | None) -> bool:
    """Le visiteur voit, télécharge et reçoit le courrier seulement quand le dossier est envoyé et le courrier confirmé."""
    return bool(ligne) and ligne["statut"] == "CONFIRMEE" and job["statut"] == "ENVOYE" and est_ancien_client(job)


def libelle_csv(ligne: dict | None) -> str:
    return {"CONFIRMEE": "établie", "SUGGEREE": "suggérée", "AUCUNE": "aucune"}.get((ligne or {}).get("statut"), "")


def donnees_rapport(ligne: dict | None, entree: dict | None) -> dict | None:
    """Ce que la page 5 du rapport reprend d'un courrier CONFIRMÉ, tel quel (rien n'est recalculé ni complété)."""
    if not ligne or ligne["statut"] != "CONFIRMEE" or not entree:
        return None
    return {k: entree.get(k) for k in ("reference", "type_courrier", "honoraire_actuel", "honoraire_2027", "formules", "date_effet",
                                       "date_reponse", "socle", "coupon")}


# ------------------------------------------------------------------ import des courriers par un conseiller
def deplier(fichiers: list[tuple[str, bytes]]) -> tuple[list[tuple[str, bytes]], list[dict]]:
    """Fichiers reçus -> (documents .docx à lire, ignorés avec leur motif). Un .zip est ouvert en mémoire (jamais sur le disque, donc
    aucun chemin d'archive n'est suivi) ; le nombre d'entrées et la taille décompressée sont bornés."""
    docx: list[tuple[str, bytes]] = []
    ignores: list[dict] = []
    for nom, contenu in fichiers:
        court = re.split(r"[/\\]", nom)[-1] or "?"
        bas = court.lower()
        if bas.endswith(".zip"):
            _ouvrir_zip(court, contenu, docx, ignores)
        elif bas.endswith(".docx"):
            _ajouter_docx(court, contenu, docx, ignores)
        else:
            ignores.append({"nom": court, "motif": "Format non accepté (courrier Word .docx, ou archive .zip de courriers)."})
    return docx, ignores


def _ajouter_docx(nom: str, contenu: bytes, docx: list, ignores: list[dict]) -> None:
    if nom.startswith(("~$", ".")):
        return  # fichier temporaire de Word ou fichier caché : pas un courrier
    if not contenu:
        ignores.append({"nom": nom, "motif": "Fichier vide."})
    elif len(contenu) > MAX_DOCX:
        ignores.append({"nom": nom, "motif": f"Fichier trop volumineux ({MAX_DOCX // (1024 * 1024)} Mo maximum par courrier)."})
    else:
        docx.append((nom, contenu))


def _ouvrir_zip(nom: str, contenu: bytes, docx: list, ignores: list[dict]) -> None:
    try:
        z = zipfile.ZipFile(io.BytesIO(contenu))
    except zipfile.BadZipFile:
        ignores.append({"nom": nom, "motif": "Archive .zip illisible."})
        return
    entrees = [i for i in z.infolist() if not i.is_dir() and "__MACOSX" not in i.filename]
    if len(entrees) > MAX_ENTREES_ZIP or sum(i.file_size for i in entrees) > MAX_DECOMPRESSE:
        ignores.append({"nom": nom, "motif": "Archive trop volumineuse ou trop de fichiers."})
        return
    for info in entrees:
        court = re.split(r"[/\\]", info.filename)[-1]
        if not court.lower().endswith(".docx"):
            if not court.startswith(("~$", ".")):
                ignores.append({"nom": court, "motif": "Format non accepté (courrier Word .docx)."})
            continue
        with z.open(info) as f:  # lecture bornée : l'en-tête de l'archive pourrait annoncer une taille fausse
            _ajouter_docx(court, f.read(MAX_DOCX + 1), docx, ignores)


def importer(db, sb, courriers: list[tuple[str, bytes]], bucket: str = "rapports") -> tuple[list[dict], list[dict]]:
    """Lit chaque courrier, le range dans le stockage puis crée ou met à jour sa ligne du catalogue (clé : la référence).
    Renvoie (importés, ignorés). Une référence présente deux fois dans le lot : la dernière est retenue, l'autre est signalée."""
    ignores: list[dict] = []
    retenus: dict[str, tuple[str, bytes, dict]] = {}
    for nom, contenu in courriers:
        try:
            lu = lire_courrier(contenu, nom)
        except CourrierIllisible as e:
            ignores.append({"nom": nom, "motif": str(e)})
            continue
        if precedent := retenus.get(lu["reference"]):
            ignores.append({"nom": precedent[0], "motif": "Même référence qu'un autre fichier du lot : le dernier est retenu."})
        retenus[lu["reference"]] = (nom, contenu, lu)
    anciens = {c["reference"]: c for c in db.catalogue()}
    importes: list[dict] = []
    for _nom, contenu, lu in retenus.values():
        chemin = chemin_stockage(lu["numero"], lu["raison_sociale"])
        sb.upload(bucket, chemin, contenu, DOCX_MIME)
        ligne, cree = db.catalogue_enregistrer({**lu, "fichier_path": chemin})
        ancien_chemin = (anciens.get(lu["reference"]) or {}).get("fichier_path")
        if ancien_chemin and ancien_chemin != chemin:  # raison sociale corrigée : l'ancien fichier n'est plus référencé
            try:
                sb.remove(bucket, [ancien_chemin])
            except Exception:  # noqa: BLE001 — un fichier orphelin ne bloque pas l'import
                log.warning("courrier %s : ancien fichier non retiré", lu["reference"])
        importes.append({"reference": ligne["reference"], "raison_sociale": ligne["raison_sociale"],
                         "statut": "cree" if cree else "mis_a_jour", "alertes": lu["alertes"]})
    return importes, ignores
