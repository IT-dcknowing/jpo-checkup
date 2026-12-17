"""Modèles Pydantic : formulaire de dépôt et contrat JSON de l'extraction IA."""
from __future__ import annotations

import math
import re
import unicodedata
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

ND = "NON_DISPONIBLE"

# --------------------------------------------------------------------------- secteurs
# Libellés identiques à ceux du formulaire (index.html) ; les 6 derniers sont exemptés de FNE (spec §4.4).
_SECTEURS = [
    ("Commerce et distribution", False), ("BTP et immobilier", False), ("Industrie et transformation", False),
    ("Services aux entreprises", False), ("Transport et logistique", False), ("Agriculture et agro-industrie", False),
    ("Hôtellerie et restauration", False), ("Santé (hors pharmacie)", False), ("Éducation et formation", False),
    ("Télécoms et TIC", False), ("Banque", True), ("Assurance", True), ("Pharmacie", True),
    ("Station-service (carburant)", True), ("Compagnie aérienne", True),
    ("Concessionnaire eau, électricité ou téléphone", True), ("Autre", False),
]


def _slug(label: str) -> str:
    base = unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", base).strip("_")


SECTEURS = [{"code": _slug(label), "label": label, "fne_exempt": ex} for label, ex in _SECTEURS]
SECTEUR_PAR_LABEL = {s["label"]: s for s in SECTEURS}
SECTEUR_PAR_CODE = {s["code"]: s for s in SECTEURS}

# « Je ne sais pas » arrive du front sous le nom NON_DISPONIBLE ; en interne on garde NE_SAIT_PAS.
StatutDecl = Literal["A_JOUR", "EN_RETARD", "NE_SAIT_PAS"]
EMAIL_RE = re.compile(r"^[^@\s|]+@[^@\s|]+\.[^@\s|]{2,}$")

# Réponses aux obligations de l'étape 3 hors DGI, CNPS, CMU et FNE (Fait / Pas fait / Je ne sais pas / Pas concerné).
OBLIGATIONS_CODES = (
    "it_contrats", "it_registre", "it_visite_medicale", "it_reglement", "it_delegues",   # inspection du travail
    "mairie_taxes", "mairie_enseigne",                                                   # mairie
    "greffe_rccm", "greffe_be", "greffe_ag", "greffe_etats",                             # tribunal de commerce
    "commerce_prix", "commerce_metrologie",                                              # ministère du Commerce
    "pme_agrement", "industrie_autorisation",                                            # ministère de l'Industrie et des PME
    "ciapol_installation", "ciapol_redevance",                                           # environnement
    "douane_code", "douane_dedouanements",                                               # douanes
    "artci_declaration",                                                                 # données personnelles
)
ReponseObligation = Literal["FAIT", "PAS_FAIT", "NE_SAIT_PAS", "PAS_CONCERNE"]
MONTANT_MAX = 10_000_000_000_000  # 10^13 F CFA : au-delà, c'est une faute de frappe
HONORAIRE_ACTUEL_MAX = 100_000_000_000  # 10^11 F CFA HT : borne du montant de l'honoraire actuel (par mois ou par an)
PERIODES_HONORAIRE = ("M", "A")  # M : par mois (convention du portefeuille du cabinet, valeur par défaut) ; A : par an


def _nsp(v):
    return "NE_SAIT_PAS" if v == "NON_DISPONIBLE" else v


def _vide(v):
    """Un champ laissé vide par le formulaire vaut « pas de réponse »."""
    return None if v is None or (isinstance(v, str) and not v.strip()) else v


def _montant(v, nom: str = "montant") -> int | None:
    """Montant en F CFA tapé par le visiteur (« 1 500 000 » accepté) ; vide = pas de réponse."""
    v = _vide(v)
    if v is None:
        return None
    x = parse_number(v)
    if x == ND or isinstance(v, bool):
        raise ValueError(f"{nom} invalide")
    return round(x)


class _Sous(BaseModel):
    """Bloc de réponses facultatives : une chaîne vide vaut « pas de réponse »."""

    @field_validator("*", mode="before")
    @classmethod
    def _champ_vide(cls, v):
        return _vide(v)


class Activite(BaseModel):
    """Cases « Cochez ce qui vous concerne » de l'étape 2."""
    etablissements: bool = False
    detail: bool = False
    expatries: bool = False
    classee: bool = False
    marches: bool = False
    import_export: bool = False
    tva_exoneree: bool = False


class Financement(_Sous):
    """Trois questions de bancabilité (étape 4) ; le reste est lu dans les fichiers déposés."""
    credit: Literal["NON", "OUI"] | None = None
    mensualite: int | None = Field(default=None, ge=0, le=MONTANT_MAX)
    besoin: Literal["NON", "TRESORERIE", "EQUIPEMENT", "MARCHE", "AUTRE"] | None = None
    montant: int | None = Field(default=None, ge=0, le=MONTANT_MAX)
    factures_attente: Literal["NON", "OUI"] | None = None

    @field_validator("mensualite", "montant", mode="before")
    @classmethod
    def _fcfa(cls, v):
        return _montant(v)


class Cap2027(_Sous):
    """Objectif principal du client pour 2027."""
    categorie: Literal["vendre_plus", "gagner_plus", "mise_en_regle", "financement", "ouvrir_investir", "recruter",
                       "organisation"] | None = None
    phrase: str | None = Field(default=None, max_length=200)

    @field_validator("phrase", mode="before")
    @classmethod
    def _phrase(cls, v):
        return v.strip() if isinstance(v, str) else v


class DepotForm(BaseModel):
    raison_sociale: str = Field(min_length=2, max_length=120)
    ncc: str | None = Field(default=None, max_length=30)
    secteur: str
    effectif: int = Field(ge=0, le=100_000)
    contact_nom: str = Field(min_length=2, max_length=120)
    contact_email: str = Field(max_length=200)
    contact_telephone: str = Field(min_length=6, max_length=30)
    type_client: Literal["ACTUEL", "REACTIVER", "PROSPECT"]   # ACTUEL : adhérent CGA · REACTIVER : client du cabinet
    jour_evenement: str                      # premier jour de visite
    jours_visite: list[str] = Field(default_factory=list)
    # Facultatifs : sans réponse = « je ne sais pas » (signalé pour l'entretien)
    regime_fiscal: Literal["TEE", "RME", "REEL_SIMPLIFIE", "REEL_NORMAL", "NE_SAIT_PAS"] = "NE_SAIT_PAS"
    fne: Literal["ACTIVE", "EN_COURS_ACTIVATION", "NON_ACTIVE", "NON_APPLICABLE", "NE_SAIT_PAS"] = "NE_SAIT_PAS"
    dgi: StatutDecl = "NE_SAIT_PAS"
    cnps: StatutDecl = "NE_SAIT_PAS"
    its: StatutDecl = "NE_SAIT_PAS"
    cmu: StatutDecl = "NE_SAIT_PAS"
    disa: StatutDecl = "NE_SAIT_PAS"
    tva_exoneree: bool = False
    consentement: bool
    # Mise à jour du 9 décembre 2026 : profil de l'entreprise, obligations élargies, financement, cap 2027
    commune: str | None = Field(default=None, max_length=80)
    forme_juridique: Literal["EI", "SARL", "SA_SAS", "AUTRE"] | None = None
    tranche_ca: Literal["MOINS_50", "50_200", "200_500", "PLUS_500"] | None = None
    factures_mois: Literal["MOINS_50", "50_200", "PLUS_200"] | None = None
    activite: Activite = Field(default_factory=Activite)
    obligations: dict[str, ReponseObligation] = Field(default_factory=dict)
    financement: Financement | None = None
    cap_2027: Cap2027 | None = None
    # Mise à jour du 17 décembre 2026 : chiffre d'affaires exact de l'an dernier (F CFA), facultatif. Il sert au calcul de l'honoraire
    # 2027 des clients sans courrier d'honoraires (honoraires_calcules) et ne retient jamais un dossier. Vide ou 0 : pas de valeur.
    ca_exact: int | None = None
    # Avenant du 17 décembre 2026 : honoraire que l'ancien client paie aujourd'hui au cabinet, {"montant": F CFA HT, "periode": "M" | "A"},
    # facultatif. Il évite de proposer, par le calcul à 1 %, moins que ce que le client paie déjà. Vide ou montant 0 : pas de valeur.
    honoraire_actuel: dict[str, Any] | None = None

    @field_validator("raison_sociale", "contact_nom", "ncc", "contact_telephone", "commune", mode="before")
    @classmethod
    def _strip(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("contact_email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip()
        if not EMAIL_RE.match(v):
            raise ValueError("adresse e-mail invalide")
        return v

    @field_validator("regime_fiscal", "fne", "dgi", "cnps", "its", "cmu", "disa", mode="before")
    @classmethod
    def _non_dispo(cls, v):
        return _nsp(_vide(v)) or "NE_SAIT_PAS"

    @field_validator("commune", "forme_juridique", "tranche_ca", "factures_mois", "financement", "cap_2027", mode="before")
    @classmethod
    def _optionnel(cls, v):
        return _vide(v)

    @field_validator("ca_exact", mode="before")
    @classmethod
    def _ca_exact(cls, v):
        montant = _montant(v, "chiffre d'affaires exact")
        if not montant:  # vide ou 0 : pas de valeur
            return None
        if not 1 <= montant <= MONTANT_MAX:
            raise ValueError(f"chiffre d'affaires exact : un montant entre 1 et {MONTANT_MAX} F CFA est attendu")
        return montant

    @field_validator("honoraire_actuel", mode="before")
    @classmethod
    def _honoraire_actuel(cls, v):
        v = _vide(v)
        if v is None:
            return None
        if not isinstance(v, dict):
            raise ValueError("honoraire actuel : un objet {montant, periode} est attendu")
        periode = str(_vide(v.get("periode")) or "M").strip().upper()
        if periode not in PERIODES_HONORAIRE:
            raise ValueError("honoraire actuel : la période est M (par mois) ou A (par an)")
        montant = _montant(v.get("montant"), "montant de l'honoraire actuel")
        if not montant:  # vide ou 0 : pas de valeur
            return None
        if not 1 <= montant <= HONORAIRE_ACTUEL_MAX:
            raise ValueError(f"honoraire actuel : un montant entre 1 et {HONORAIRE_ACTUEL_MAX} F CFA est attendu")
        return {"montant": montant, "periode": periode}

    @field_validator("obligations", mode="before")
    @classmethod
    def _obligations(cls, v):
        if v is None:
            return {}
        if not isinstance(v, dict):
            raise ValueError("obligations : un objet {code: réponse} est attendu")
        inconnus = sorted(str(k) for k in v if k not in OBLIGATIONS_CODES)
        if inconnus:
            raise ValueError(f"obligation inconnue : {', '.join(inconnus)}")
        return {k: _nsp(r) for k, r in v.items() if _vide(r) is not None}  # réponse vide = non répondu : rien à ranger

    @model_validator(mode="after")
    def _tva(self):
        """La TVA est demandée à la racine (historique) et dans « activite » : les deux disent toujours la même chose."""
        self.tva_exoneree = self.activite.tva_exoneree = self.tva_exoneree or self.activite.tva_exoneree
        return self

    @field_validator("secteur")
    @classmethod
    def _secteur(cls, v: str) -> str:
        found = SECTEUR_PAR_LABEL.get(v) or SECTEUR_PAR_CODE.get(v)
        if not found:
            raise ValueError("secteur inconnu")
        return found["label"]  # forme canonique : le libellé

    @field_validator("consentement")
    @classmethod
    def _consent(cls, v: bool) -> bool:
        if not v:
            raise ValueError("le consentement au traitement des données est obligatoire")
        return v

    @property
    def secteur_label(self) -> str:
        return self.secteur

    @property
    def secteur_exempte_fne(self) -> bool:
        return SECTEUR_PAR_LABEL[self.secteur]["fne_exempt"]


# --------------------------------------------------------------------------- extraction IA
def parse_number(raw: Any) -> float | str:
    """Nombre tolérant (« 125 000 000 », « 1.250.000,50 », « (1 000) », « 12 M ») ou ND."""
    if raw is None or isinstance(raw, bool):
        return ND
    if isinstance(raw, (int, float)):
        x = float(raw)
        return x if math.isfinite(x) else ND
    s = str(raw).strip()
    if not s or s.upper() == ND:
        return ND
    neg = s.startswith("(") and s.endswith(")") or s.startswith("-") or s.startswith("−")
    s = re.sub(r"(?i)f?cfa|xof|[\s  €$]", "", s).strip("()-−+")
    if not re.fullmatch(r"[\d.,]+", s):
        return ND
    if "," in s and "." in s:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        s = s.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif "," in s or "." in s:
        sep = "," if "," in s else "."
        tail = s.rsplit(sep, 1)[1]
        s = s.replace(sep, "") if (s.count(sep) > 1 or len(tail) == 3) else s.replace(sep, ".")
    try:
        x = float(s)
    except ValueError:
        return ND
    return -x if neg else x


class Champ(BaseModel):
    valeur: float | Literal["NON_DISPONIBLE"] = ND
    confiance: float = 0.0
    sources: str = ""

    @model_validator(mode="before")
    @classmethod
    def _bare_value(cls, data):
        if not isinstance(data, dict):  # l'IA a renvoyé un nombre nu : confiance moyenne par défaut
            return {"valeur": data, "confiance": 0.7 if parse_number(data) != ND else 0.0}
        return data

    @field_validator("valeur", mode="before")
    @classmethod
    def _num(cls, v):
        return parse_number(v)

    @field_validator("confiance", mode="before")
    @classmethod
    def _conf(cls, v):
        try:
            x = float(v)
        except (TypeError, ValueError):
            return 0.0
        if x > 1:  # confiance exprimée en pourcentage
            x = x / 100
        return min(max(x, 0.0), 1.0) if math.isfinite(x) else 0.0

    @field_validator("sources", mode="before")
    @classmethod
    def _src(cls, v):
        return "" if v is None else str(v)[:300]


CR_FIELDS = ["chiffre_affaires_ht", "chiffre_affaires_n1", "cout_achats_marchandises", "cout_achats_matieres", "charges_personnel",
             "charges_exploitation_autres", "dotations_amortissements", "charges_financieres", "produits_financiers", "impot_benefices"]
ACTIF_FIELDS = ["immobilisations_nettes", "stocks", "creances_clients", "autres_creances", "tresorerie_actif"]
PASSIF_FIELDS = ["capitaux_propres", "dettes_financieres", "dettes_fournisseurs", "dettes_fiscales_sociales", "tresorerie_passif"]
# Détail des dettes d'exploitation pour le calcul du BFR (balance : comptes 44 ; 42 et 43 ; 46 ; 45, 47 et 48 ; ou saisie du visiteur). Groupe à part : ni la
# couverture des données ni l'équilibre du bilan ne le comptent. « dettes_fiscales_sociales » reste la somme fiscales + sociales.
DETAIL_FIELDS = ["dettes_fiscales", "dettes_sociales", "dettes_associes", "autres_dettes"]


def _group(name: str, fields: list[str]):
    from pydantic import create_model
    return create_model(name, **{f: (Champ, Field(default_factory=Champ)) for f in fields})


CompteResultat = _group("CompteResultat", CR_FIELDS)
Actif = _group("Actif", ACTIF_FIELDS)
Passif = _group("Passif", PASSIF_FIELDS)
DetailDettes = _group("DetailDettes", DETAIL_FIELDS)


class Bilan(BaseModel):
    actif: Actif = Field(default_factory=Actif)  # type: ignore[valid-type]
    passif: Passif = Field(default_factory=Passif)  # type: ignore[valid-type]
    detail: DetailDettes = Field(default_factory=DetailDettes)  # type: ignore[valid-type]


class Meta(BaseModel):
    document_type: str = "AUTRE"
    period_start: str = ND
    period_end: str = ND
    currency: str = "XOF"
    accounting_standard: str = "SYSCOHADA_REVISE"
    confidence_global: float | None = None
    warnings: list[str] = Field(default_factory=list)

    @field_validator("document_type", "period_start", "period_end", "currency", "accounting_standard", mode="before")
    @classmethod
    def _text(cls, v):
        return ND if v is None else str(v)[:60]

    @field_validator("confidence_global", mode="before")
    @classmethod
    def _conf(cls, v):
        try:
            x = float(v)
        except (TypeError, ValueError):
            return None
        x = x / 100 if x > 1 else x
        return min(max(x, 0.0), 1.0) if math.isfinite(x) else None

    @field_validator("warnings", mode="before")
    @classmethod
    def _warn(cls, v):
        if isinstance(v, str):
            return [v]
        return [str(x)[:300] for x in v][:30] if isinstance(v, list) else []


class IAOutput(BaseModel):
    meta: Meta = Field(default_factory=Meta)
    compte_resultat: CompteResultat = Field(default_factory=CompteResultat)  # type: ignore[valid-type]
    bilan: Bilan = Field(default_factory=Bilan)

    @model_validator(mode="after")
    def _non_vide(self):
        if not ({"compte_resultat", "bilan"} & self.model_fields_set):
            raise ValueError("structure attendue absente : compte_resultat et bilan manquent")
        return self


# --------------------------------------------------------------------------- saisie manuelle, avis et attentes
POSTES_SAISIE = ("CA", "ACH", "PER", "AUT", "DOT", "FIN", "IMP", "IMM", "STK", "CLI", "TRA", "CAP", "EMP", "FOU", "FIS", "SOC", "ASS", "AUD", "DEC")
ANNEES_SAISIE = ("N", "N1")
Court = Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)]
Libre = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


class SaisieManuelle(BaseModel):
    """Chiffres tapés par le visiteur à la place des documents : {"N": {"CA": ..., ...}, "N1": {...}}, en F CFA.
    Postes connus seulement ; une case vide est ignorée ; un montant négatif est accepté ici (il est écarté puis signalé
    au conseiller lors du calcul)."""
    N: dict[str, float] = Field(default_factory=dict)
    N1: dict[str, float] = Field(default_factory=dict)

    @field_validator("N", "N1", mode="before")
    @classmethod
    def _annee(cls, v):
        if v is None:
            return {}
        if not isinstance(v, dict):
            raise ValueError("un objet {poste: montant} est attendu")
        inconnus = sorted(str(k) for k in v if k not in POSTES_SAISIE)
        if inconnus:
            raise ValueError(f"poste inconnu : {', '.join(inconnus)}")
        out = {}
        for poste, brut in v.items():
            montant = _montant(brut, f"montant du poste {poste}")
            if montant is None:
                continue
            if abs(montant) > MONTANT_MAX:
                raise ValueError(f"montant du poste {poste} hors limites")
            out[poste] = float(montant)
        return out

    @property
    def vide(self) -> bool:
        return not (self.N or self.N1)


class Avis(BaseModel):
    """Enquête de satisfaction (adhérents CGA et clients du cabinet) : facultative, moins de deux minutes."""
    note_globale: int | None = Field(default=None, ge=1, le=5)
    note_recommandation: int | None = Field(default=None, ge=0, le=10)
    points_forts: list[Court] = Field(default_factory=list, max_length=10)
    points_forts_libre: Libre | None = None
    a_ameliorer: list[Court] = Field(default_factory=list, max_length=10)
    a_ameliorer_libre: Libre | None = None
    attentes_2027: str | None = Field(default=None, max_length=300)
    accord_recontact: bool = False

    @field_validator("note_globale", "note_recommandation", "points_forts_libre", "a_ameliorer_libre", "attentes_2027", mode="before")
    @classmethod
    def _champ_vide(cls, v):
        return _vide(v)

    @field_validator("attentes_2027", mode="after")
    @classmethod
    def _rogne(cls, v):
        return v.strip() if isinstance(v, str) else v

    @property
    def repondu(self) -> bool:
        return any((self.note_globale is not None, self.note_recommandation is not None, self.points_forts, self.points_forts_libre,
                    self.a_ameliorer, self.a_ameliorer_libre, self.attentes_2027))


class Attentes(BaseModel):
    """Ce que le prospect attend d'un cabinet comptable (trois choix au plus)."""
    attentes_cabinet: list[Court] = Field(default_factory=list, max_length=3)
    comptable_actuel: Literal["aucun", "interne", "autre_cabinet"] | None = None
    manque_actuel: Libre | None = None
    souhaite_rdv: bool | None = None

    @field_validator("comptable_actuel", "manque_actuel", "souhaite_rdv", mode="before")
    @classmethod
    def _champ_vide(cls, v):
        return _vide(v)

    @property
    def repondu(self) -> bool:
        return any((self.attentes_cabinet, self.comptable_actuel, self.manque_actuel, self.souhaite_rdv is not None))
