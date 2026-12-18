"""Orchestration d'un dépôt : lecture (Supabase Storage) → IA → calcul → rapport (Storage) → envoi (Edge Function).
Reprenable à chaque étape : le résultat de l'IA est enregistré dès qu'il existe."""
from __future__ import annotations

import copy
import logging
import re
import tempfile
from pathlib import Path

from . import antivirus, report, saisie, satisfaction
from . import chartes_etablies as chartes
from .anonymize import anonymize
from .comprehension import comprendre
from .config import Settings
from .db import NON_TRAITABLES, Database, now_iso
from .extraction import DocumentsNonReconnus, Extraction, LectureImpossible, extract
from .llm import LLMClient, LLMError
from .pseudonymise import Pseudonymes, pseudonymiser_pdf, pseudonymiser_tableaux
from .readers import ReaderError, read_file
from .schemas import ND, DepotForm
from .supa import Supabase, SupabaseError

log = logging.getLogger("jpo.pipeline")

# Statut interne -> (étape affichée par le front, progression minimale %)
FRONT_ETAPE = {"EN_ATTENTE": "EN_ATTENTE", "LECTURE": "LECTURE", "MAPPING_IA": "MAPPING_IA", "CALCUL": "CALCUL", "RAPPORT": "PDF",
               "ENVOYE": "ENVOYE", "TERMINE": "ENVOYE", "ERREUR": "ERREUR",
               # dossier attendant un conseiller : « A_COMPLETER » ; VALIDE (envoi en cours après validation) reste « en cours ».
               # « A_VALIDER » (rapport prêt, pas encore envoyé) se calcule dans main.py : jamais une étape en base
               "A_COMPLETER": "A_COMPLETER", "VALIDE": "PDF"}
TYPES_FICHIERS = {"balance": "balance générale", "cr": "compte de résultat", "bilan": "bilan", "autre": "autre document"}
MSG_PUBLIC_LECTURE = "Rapport automatique annulé : vos documents n'ont pas pu être lus de façon fiable. Un conseiller DC-KNOWING vous rappelle pour réaliser votre diagnostic avec vous."
MSG_PUBLIC_NON_RECONNU = ("Aucun montant comptable exploitable n'a été trouvé dans vos fichiers (ventes, achats, salaires, comptes). "
                          "Déposez de préférence votre balance générale, ou un journal de ventes, d'achats ou de paie ; "
                          "un conseiller DC-KNOWING peut aussi vous rappeler pour le faire avec vous.")
MSG_PUBLIC_SAISIE = ("Les chiffres saisis ne permettent pas de produire un diagnostic fiable (aucun montant exploitable). "
                     "Un conseiller DC-KNOWING vous rappelle pour le réaliser avec vous.")
MSG_PUBLIC_TECH = "Votre diagnostic n'a pas pu être produit automatiquement. Un conseiller DC-KNOWING vous rappelle très vite."
MSG_A_VALIDER = "Rapport généré · en attente de la validation d'un conseiller avant tout envoi"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
EXT_LECTURE = {".csv", ".xlsx", ".pdf"}


def clean_name(s: str) -> str:
    """Une seule ligne, sans caractères ayant un sens dans le Markdown du rapport."""
    return re.sub(r"\s+", " ", re.sub(r"[\r\n\t*`|<>#\[\]]", " ", s)).strip()


def build_data(form: DepotForm, ref: str, ia: dict, mode_donnees: str = "fichiers") -> dict:
    """Assemble l'entrée du moteur : IA (chiffres) + formulaire (conformité). Les réponses élargies (commune, obligations,
    financement, cap 2027, type de client) servent au rapport en 6 pages. `mode_donnees` : fichiers, saisie ou mixte
    (le rapport le mentionne quand les chiffres sont déclarés)."""
    decl = lambda s: s if s in ("A_JOUR", "EN_RETARD") else ND
    if form.secteur_exempte_fne:
        fne = "NON_APPLICABLE"  # jamais d'exemption sur la seule parole du formulaire : elle dépend du secteur
    else:
        fne = form.fne if form.fne in ("ACTIVE", "EN_COURS_ACTIVATION", "NON_ACTIVE") else ND
    return {
        "entreprise": {"nom_affiche": clean_name(form.raison_sociale), "secteur": form.secteur_label, "effectif": form.effectif,
                       "jour_evenement": form.jour_evenement, "reference_job": ref},
        "formulaire": {"regime_fiscal_declare": form.regime_fiscal, "fne": form.fne, "tva_exoneree": form.tva_exoneree,
                       "commune": form.commune, "forme_juridique": form.forme_juridique, "tranche_ca": form.tranche_ca,
                       "ca_exact": form.ca_exact, "honoraire_actuel": form.honoraire_actuel, "factures_mois": form.factures_mois, "activite": form.activite.model_dump(), "obligations": dict(form.obligations),
                       "financement": form.financement.model_dump() if form.financement else None,
                       "cap_2027": form.cap_2027.model_dump() if form.cap_2027 else None, "mode_donnees": mode_donnees,
                       "type_client": form.type_client},
        "ia": {
            "meta": ia["meta"], "compte_resultat": ia["compte_resultat"], "bilan": ia["bilan"],
            "conformite": {
                "dgi": {"statut": decl(form.dgi), "penalites_connues": ND},
                "cnps": {"statut": decl(form.cnps)},
                "fne": {"statut": fne},
                "regime_fiscal": {"regime_actuel": form.regime_fiscal if form.regime_fiscal != "NE_SAIT_PAS" else ND},
                "obligations_sociales": {"its": decl(form.its), "cmu": decl(form.cmu), "disa": decl(form.disa)},
            },
        },
    }


def combler(ia: dict, ancienne: dict) -> bool:
    """Postes absents (ou non disponibles) de la lecture `ia`, repris de la lecture `ancienne` des documents. Renvoie True si un
    poste a été repris. Les postes lus dans les fichiers présents ne sont jamais remplacés."""
    repris = False
    zones = [(ia.get("compte_resultat"), (ancienne or {}).get("compte_resultat"))]
    for cote in ("actif", "passif", "detail"):
        zones.append(((ia.get("bilan") or {}).setdefault(cote, {}) if isinstance(ia.get("bilan"), dict) else None,
                      ((ancienne or {}).get("bilan") or {}).get(cote)))
    for cible, source in zones:
        if not isinstance(cible, dict) or not isinstance(source, dict):
            continue
        for cle, noeud in source.items():
            if not isinstance(noeud, dict) or noeud.get("valeur") in (None, ND):
                continue
            actuel = cible.get(cle)
            if not isinstance(actuel, dict) or actuel.get("valeur") in (None, ND):
                cible[cle] = copy.deepcopy(noeud)
                repris = True
    return repris


def fr_conf(x: float) -> str:
    return f"{x:.2f}".replace(".", ",")


class Pipeline:
    def __init__(self, settings: Settings, db: Database, sb: Supabase, llm: LLMClient) -> None:
        self.s, self.db, self.sb, self.llm = settings, db, sb, llm

    # ------------------------------------------------------------------ utilitaires
    def _log(self, job_id: str, statut: str, pct: int, message: str, niveau: str = "", etape: str | None = None) -> None:
        """Change d'étape et ajoute un événement au journal, relu par l'écran de suivi du front."""
        self.db.log_event(job_id, statut, pct, {"etape": etape or FRONT_ETAPE[statut], "progression": pct, "message": message, "niveau": niveau,
                                                 "t": now_iso()})

    def _purge_uploads(self, job_id: str) -> None:
        """Les fichiers bruts ne servent plus après l'analyse (le résultat de l'IA est enregistré) : fichiers et lignes
        documents supprimés. Une relance repart du résultat enregistré."""
        try:
            docs = self.db.job_documents(job_id)
            self.sb.remove("documents", [d["chemin"] for d in docs])
            self.db.delete_documents([d["id"] for d in docs])
        except SupabaseError:
            log.exception("job %s : suppression des fichiers bruts en échec (purge quotidienne en filet)", job_id)

    def _email(self, body: dict, user_token: str | None) -> None:
        """Appel de l'Edge Function d'envoi ; désactivé sur les préversions (EMAILS_PREVIEW=1 pour l'autoriser)."""
        if not self.s.emails_actifs:
            raise RuntimeError("e-mails désactivés sur les préversions (EMAILS_PREVIEW)")
        self.sb.invoke("envoyer-rapport", body, user_token)

    def note_reprise(self, job_id: str, tentative: int) -> None:
        job = self.db.get_job(job_id) or {"progression": 5, "statut": "EN_ATTENTE"}
        self._log(job_id, job["statut"], job["progression"], f"Reprise automatique du traitement (tentative {tentative})")

    # ------------------------------------------------------------------ point d'entrée
    def process(self, job_id: str, user_token: str | None = None) -> None:
        """Traite un dépôt. `user_token` : jeton du visiteur, transmis à l'Edge Function d'envoi (contrôle de propriété)."""
        job = self.db.get_job(job_id)
        if not job or job["statut"] in NON_TRAITABLES:
            return
        form = DepotForm.model_validate(job["form"])
        try:
            self._run(job, form, user_token)
        except saisie.SaisieInexploitable as e:  # avant LectureImpossible, dont elle hérite
            self._fail(job, f"chiffres saisis inexploitables : {e}", MSG_PUBLIC_SAISIE, user_token, motif="non_reconnu")
        except DocumentsNonReconnus as e:
            self._fail(job, f"documents non reconnus : {e}", MSG_PUBLIC_NON_RECONNU, user_token, motif="non_reconnu")
        except LectureImpossible as e:
            self._fail(job, str(e), MSG_PUBLIC_LECTURE, user_token, motif="illisible")
        except ReaderError as e:
            self._fail(job, f"fichier illisible : {e}", MSG_PUBLIC_LECTURE, user_token)
        except LLMError as e:
            log.error("job %s : IA indisponible : %s", job_id, e)
            self._fail(job, f"IA : {e}", MSG_PUBLIC_TECH, user_token)
        except report.RenderError as e:
            log.error("job %s : rendu : %s", job_id, e)
            self._fail(job, f"rendu : {e}", MSG_PUBLIC_TECH, user_token)
        except Exception as e:  # noqa: BLE001 — jamais de job bloqué : on journalise et on marque l'erreur
            log.exception("job %s : erreur inattendue", job_id)
            self._fail(job, f"{type(e).__name__}: {e}", MSG_PUBLIC_TECH, user_token)
        finally:
            try:
                self.db.release(job_id)
            except Exception:  # noqa: BLE001
                log.exception("job %s : verrou non libéré", job_id)

    def _fail(self, job: dict, detail: str, public: str, user_token: str | None, motif: str = "technique") -> None:
        pct = (self.db.get_job(job["id"]) or job)["progression"]
        self.db.update_job(job["id"], erreur=detail[:1500], erreur_publique=public, completed_at=now_iso())
        self._log(job["id"], "ERREUR", pct, public, "erreur")
        try:  # e-mail d'excuse (le conseiller est en copie)
            self._email({"rapport_id": job["id"], "type": "excuse", "motif": motif}, user_token)
        except Exception:  # noqa: BLE001
            log.exception("job %s : e-mail d'excuse non envoyé", job["id"])

    # ------------------------------------------------------------------ étapes
    def _extraction(self, job: dict, form: DepotForm) -> dict:
        job_id = job["id"]
        if job["resultat_ia"]:  # reprise : lecture et IA déjà faites
            return job["resultat_ia"]
        chiffres = job["saisie_manuelle"] if job["mode_donnees"] in ("saisie", "mixte") else None  # montants tapés par le visiteur
        fichiers = self.db.job_documents(job_id)
        # lecture des documents déjà faite (bilan, balance... du visiteur) : jamais perdue quand un conseiller modifie le dossier,
        # même une fois les fichiers bruts supprimés (24 h) ; les documents présents l'emportent, elle comble leurs manques
        precedente = (job.get("donnees") or {}).get("lecture_fichiers")
        if not fichiers and precedente:
            self._log(job_id, "LECTURE", 3, "Lecture de vos documents déjà faite : elle est reprise telle quelle")
            saved = copy.deepcopy(precedente)
            if chiffres:
                saisie.completer_avec_saisie(saved, chiffres)
                self._log(job_id, "MAPPING_IA", 44, "Vos chiffres déclarés complètent la lecture de vos documents")
            self.db.update_job(job_id, resultat_ia=saved, lecture_partielle=bool(saved.get("partielle")), modele_ia=saved.get("modele"))
            return saved
        if not fichiers and not chiffres:
            raise DocumentsNonReconnus("aucun fichier ni chiffre saisi à analyser")
        if not fichiers:  # saisie seule : ni lecture de fichier ni appel IA
            self._log(job_id, "LECTURE", 3, "Chiffres saisis par vos soins : analyse sans lecture de documents")
            saved = saisie.resultat_saisie(form, chiffres)
            self.db.update_job(job_id, resultat_ia=saved, lecture_partielle=saved["partielle"], modele_ia=saved["modele"])
            return saved
        self._log(job_id, "LECTURE", 3, f"Fichiers reçus : {len(fichiers)} document{'s' if len(fichiers) > 1 else ''}")
        textes, avertissements, genres = [], [], []
        locaux: list[tuple[str, Path]] = []
        pseudo, total = Pseudonymes(), 0
        with tempfile.TemporaryDirectory(prefix="jpo-") as tmp:
            for i, f in enumerate(fichiers):
                ext = Path(f["nom_fichier"]).suffix.lower()
                if ext not in EXT_LECTURE:
                    raise ReaderError(f"« {f['nom_fichier']} » : format non lu automatiquement (CSV, XLSX ou PDF)")
                try:
                    data = self.sb.download("documents", f["chemin"])
                except SupabaseError as e:
                    raise ReaderError(f"fichier « {f['nom_fichier']} » introuvable (supprimé après 24 h)") from e
                total += len(data)
                if len(data) > self.s.max_upload_bytes or total > self.s.max_total_bytes:
                    raise ReaderError(f"fichiers trop volumineux ({total // (1024 * 1024)} Mo au total, "
                                      f"{self.s.max_total_bytes // (1024 * 1024)} Mo maximum)")
                try:  # contenu actif (macros, JavaScript) et antivirus, avant toute lecture
                    antivirus.verifier(data, f["nom_fichier"], ext, self.s.clamav_host, self.s.clamav_port, self.s.clamav_obligatoire)
                except antivirus.FichierRefuse as e:
                    raise ReaderError(str(e)) from e
                path = Path(tmp) / f"{i}{ext}"
                path.write_bytes(data)
                locaux.append((f["nom_fichier"], path))
                try:
                    r = read_file(path)
                except ReaderError as e:
                    raise ReaderError(f"« {f['nom_fichier']} » : {e}") from e
                avertissements += [f"{f['nom_fichier']} : {w}" for w in r.warnings]
                genres.append(r.kind.upper())
                nature = TYPES_FICHIERS.get(f.get("categorie", ""), "document")
                texte = r.text
                if r.kind in ("csv", "xlsx", "pdf"):  # tiers (clients, fournisseurs, salariés) pseudonymisés, paie non transmise
                    try:
                        if r.kind == "pdf":
                            texte = pseudonymiser_pdf(path, f["nom_fichier"], r.text, pseudo)
                        else:
                            texte = pseudonymiser_tableaux(path, f["nom_fichier"], pseudo) or "[tableau vide]"
                    except Exception:  # noqa: BLE001 — en cas de doute, rien ne part
                        log.exception("job %s : pseudonymisation impossible (%s)", job_id, f["nom_fichier"])
                        texte = "[contenu non transmis : structure du tableau non analysée]"
                        avertissements.append(f"{f['nom_fichier']} : contenu non transmis à l'IA (structure non analysée)")
                textes.append(f"=== FICHIER {i + 1} ({r.kind.upper()} · {nature}) ===\n{anonymize(texte, form)}")
            comp = comprendre(locaux, form.tva_exoneree)  # type de chaque tableau et totaux exacts
        comp.documents = [anonymize(d, form) for d in comp.documents]  # noms de fichiers : peuvent contenir la raison sociale
        comp.avertissements = [anonymize(a, form) for a in comp.avertissements]
        for fait in comp.faits.values():
            fait.source = anonymize(fait.source, form)
        self._log(job_id, "LECTURE", 17, f"Texte extrait ({', '.join(genres)})")
        if comp.documents:
            types = sorted({d.split(" : ", 1)[1].split(" (")[0] for d in comp.documents})
            self._log(job_id, "LECTURE", 20, f"Documents reconnus : {', '.join(types)}")
        if comp.faits:
            self._log(job_id, "LECTURE", 22, f"Totaux calculés sur vos fichiers : {len(comp.faits)} poste{'s' if len(comp.faits) > 1 else ''}")
        self._log(job_id, "MAPPING_IA", 24, "Anonymisation : vos identifiants et les noms des tiers remplacés")
        ext_: Extraction = extract(self.llm, form, "\n\n".join(textes), self.s.context_max_chars, comp)
        ext_.ia["meta"]["warnings"] += avertissements
        self._log(job_id, "MAPPING_IA", 40, f"Extraction IA : confiance globale {fr_conf(ext_.confiance_globale)}")
        self._log(job_id, "MAPPING_IA", 43, f"Contrôles de cohérence terminés · données exploitées {ext_.couverture_pct} %")
        if ext_.couverture_pct < 60:
            self._log(job_id, "MAPPING_IA", 45, "Documents partiels : le rapport porte sur les parties disponibles (note indicative)")
        saved = {"ia": ext_.ia, "couverture_pct": ext_.couverture_pct, "confiance": ext_.confiance_globale,
                 "partielle": ext_.lecture_partielle, "modele": ext_.modele}
        if precedente and combler(saved["ia"], precedente.get("ia") or {}):
            saved["couverture_pct"] = saisie.couverture_pct(saved["ia"])
            self._log(job_id, "MAPPING_IA", 45, "Lecture précédente de vos documents reprise pour les postes absents des fichiers")
        lecture = copy.deepcopy(saved)  # lecture des documents seule, gardée pour les régénérations
        if chiffres:  # mode mixte : les montants saisis l'emportent sur ceux lus dans les fichiers
            saisie.completer_avec_saisie(saved, chiffres)
            self._log(job_id, "MAPPING_IA", 44, "Vos chiffres déclarés complètent la lecture de vos documents")
        # fichiers bruts CONSERVÉS (visibles dans l'espace conseiller, relus à une régénération) jusqu'à la purge (RETENTION_RAW_HOURS)
        self.db.update_job(job_id, resultat_ia=saved, lecture_fichiers=lecture, lecture_partielle=bool(ext_.lecture_partielle),
                           modele_ia=ext_.modele)
        return saved

    def _avis_donne(self, job_id: str, type_client: str) -> bool:
        """Le client actuel a-t-il répondu à l'enquête de satisfaction ? Le rapport le remercie. Une panne ne bloque pas le rapport."""
        if type_client == "PROSPECT":
            return False
        try:
            ligne = self.db.satisfaction_for(job_id)
        except Exception:  # noqa: BLE001
            log.warning("job %s : satisfaction illisible, remerciement omis", job_id)
            return False
        return bool(ligne and satisfaction.est_reponse(ligne))

    def _charte(self, job: dict) -> dict | None:
        """Courrier d'honoraires CONFIRMÉ d'un ancien client, repris tel quel à la page 5 du rapport (None : texte habituel).
        Le rattachement est rafraîchi d'abord (e-mail, NCC, nom) sans jamais défaire une décision d'un collaborateur ; une panne à
        ce stade est journalisée. La lecture du courrier confirmé, elle, n'est pas avalée : un rapport sans la page prévue serait faux."""
        if not chartes.est_ancien_client(job):
            return None
        try:
            chartes.rattacher(self.db, job)
        except Exception:  # noqa: BLE001
            log.exception("job %s : rattachement au courrier d'honoraires non rafraîchi", job["id"])
        ligne = self.db.charte_de(job["id"])
        if not ligne or ligne["statut"] != "CONFIRMEE" or not ligne["catalogue_id"]:
            return None
        return chartes.donnees_rapport(ligne, self.db.catalogue_entree(ligne["catalogue_id"]))

    def _planning(self, job_id: str, ref: str, data: dict, tmp: Path, base: str) -> int | None:
        """Planning des obligations 2027 complet (Word) et son agenda (.ics), rangés à côté du rapport sous `<base>-planning.docx` et
        `<base>-planning.ics`. Renvoie le nombre d'échéances, ou None si le planning n'a pas pu être produit : le rapport part alors sans
        lui, sans erreur pour le visiteur (un conseiller peut relancer la génération)."""
        try:
            res = report.build_planning(self.s, data, tmp, f"Planning_obligations_2027_{ref}")
            self.sb.upload("rapports", f"{base}-planning.docx", res.docx.read_bytes(), DOCX_MIME)
            self.sb.upload("rapports", f"{base}-planning.ics", res.ics, "text/calendar")
        except Exception:  # noqa: BLE001 — le rapport prime sur le planning
            log.exception("job %s : planning 2027 non produit, le rapport part sans lui", job_id)
            return None
        self._log(job_id, "RAPPORT", 84, "Planning des obligations 2027 établi")
        return res.nb_echeances or None

    def _run(self, job: dict, form: DepotForm, user_token: str | None) -> None:
        job_id, ref = job["id"], job["ref"]
        saved = self._extraction(job, form)

        # dossier passé par « à compléter » ou généré par un conseiller : le rapport attend sa validation, et le journal, que le
        # visiteur peut relire, ne dit rien des résultats
        # (tout ancien client y passe : un dossier déposé avant cette règle l'y est mis ici)
        validation = bool(job["donnees"].get("validation_requise")) or chartes.est_ancien_client(job)
        if validation and not job["donnees"].get("validation_requise"):
            self.db.update_job(job_id, validation_requise=True)
        self._log(job_id, "CALCUL", 51, "Indicateurs calculés (SYSCOHADA révisé)")
        data = build_data(form, ref, saved["ia"], job["mode_donnees"])
        data["charte"] = self._charte(job)
        data["formulaire"]["avis_donne"] = self._avis_donne(job_id, form.type_client)
        faits = report.compute(self.s, data)
        self.db.update_job(job_id, score_performance=faits["score_performance"], grade_performance=faits["grade_performance"],
                           score_conformite=faits["score_conformite"], grade_conformite=faits["grade_conformite"],
                           couverture_pct=faits["couverture_pct"], alertes=faits["alertes"], resume=faits["resume"],
                           analyse_ratios=faits["analyse_ratios"])
        self._log(job_id, "CALCUL", 58, "Scores calculés" if validation else
                  f"Performance {faits['score_performance']}/100 ({faits['grade_performance']}) · "
                  f"Conformité {faits['score_conformite']}/100 ({faits['grade_conformite']})")

        self._log(job_id, "RAPPORT", 72, "Rapport rédigé en langage simple", etape="INTERPRETATION")
        with tempfile.TemporaryDirectory(prefix="jpo-rapport-") as tmp:
            res = report.build_report(self.s, data, Path(tmp), f"Diagnostic_DC-KNOWING_{ref}")
            base = f"{job['owner']}/{job_id}"
            self.sb.upload("rapports", f"{base}.docx", res.docx.read_bytes(), DOCX_MIME)
            self.sb.upload("rapports", f"{base}.md", res.md.read_bytes(), "text/markdown")
            nb_planning = self._planning(job_id, ref, data, Path(tmp), base)
        plan = res.resume.get("plan", [])
        # le résumé est remplacé en bloc (db.update_job) : toutes ses clés sont réécrites ici, sans en perdre aucune. L'honoraire calculé
        # est refait à chaque génération (None : courrier d'honoraires confirmé) ; le planning n'y figure que s'il a été produit.
        resume = {**faits["resume"], "honoraire_calcule": res.resume.get("honoraire_calcule"), **({"planning": nb_planning} if nb_planning else {})}
        self.db.update_job(job_id, docx_path=f"{base}.docx", md_path=f"{base}.md", pages=res.pages, plan_action=plan, resume=resume)
        self._log(job_id, "RAPPORT", 80, "Plan d'action établi" if validation else
                  f"Plan d'action : {len(plan)} action{'s' if len(plan) > 1 else ''} priorisée{'s' if len(plan) > 1 else ''}")
        self._log(job_id, "RAPPORT", 88, "Rapport Word généré" if validation else "Rapport Word généré · envoi de l'e-mail")
        self.db.update_job(job_id, completed_at=now_iso())
        if validation:  # aucun e-mail : le conseiller valide d'abord (valider_envoi). Étape affichée au visiteur : « en cours »
            self._log(job_id, "TERMINE", 95, MSG_A_VALIDER, etape="PDF")
            return

        try:  # l'Edge Function vérifie la propriété, signe un lien de 7 jours, envoie l'e-mail et passe le statut à « envoye »
            self._email({"rapport_id": job_id}, user_token)
        except Exception as e:  # noqa: BLE001 — le rapport existe : on ne perd pas le travail
            log.exception("job %s : envoi e-mail en échec", job_id)
            self.db.update_job(job_id, erreur=f"e-mail non envoyé : {str(e)[:300]}")
            # le visiteur est prévenu : rapport prêt mais pas d'e-mail (niveau « alerte », pas « ok »)
            self._log(job_id, "TERMINE", 100, "Rapport prêt, mais l'e-mail n'a pas pu partir : téléchargez-le ci-dessous "
                                              "ou dans Mes diagnostics", "alerte")
            self.sb.update("rapports", {"id": f"eq.{job_id}"}, {"statut": "erreur"})  # rapport généré, envoi en échec
            return
        self._log(job_id, "ENVOYE", 100, "E-mail envoyé · ajouté à Mes diagnostics", "ok")

    def valider_envoi(self, job_id: str, conseiller: str) -> None:
        """Envoie le rapport d'un dossier « à valider » (action conseiller ; l'appelant a déjà passé le dossier de TERMINE à
        VALIDE, db.prendre_validation). Succès : ENVOYE, avec le conseiller et l'heure de validation. Échec de l'envoi : le
        dossier redevient « à valider » et l'exception remonte. Lève ValueError si le rapport n'existe plus."""
        job = self.db.get_job(job_id)
        if not job or not job["docx_path"]:
            self._log(job_id, "TERMINE", 95, MSG_A_VALIDER, "alerte", etape="PDF")
            raise ValueError("Le rapport n'existe plus : relancez le traitement.")
        self._log(job_id, "VALIDE", 97, f"Rapport validé par {conseiller} · envoi de l'e-mail")
        try:
            self._email({"rapport_id": job_id}, None)
        except Exception:
            self._log(job_id, "TERMINE", 95, "Envoi de l'e-mail impossible · le rapport reste à valider", "alerte", etape="PDF")
            raise
        self.db.update_job(job_id, valide_par=conseiller, valide_le=now_iso())
        self._log(job_id, "ENVOYE", 100, f"Rapport validé et envoyé par {conseiller}", "ok")

    def resend(self, job_id: str) -> None:
        """Renvoie l'e-mail du rapport (action conseiller, avec la clé service_role). Lève ValueError si impossible."""
        job = self.db.get_job(job_id)
        if not job or not job["docx_path"]:
            raise ValueError("Le rapport n'existe plus : relancez le traitement.")
        self._email({"rapport_id": job_id}, None)
        if job["statut"] != "ENVOYE":
            self._log(job_id, "ENVOYE", 100, "E-mail renvoyé par un conseiller", "ok")
