"""API FastAPI Check-up 360 (déployée sur Vercel) : dépôt, traitement, suivi, Mes diagnostics, entretiens, espace conseiller.

Comptes visiteurs : Supabase Auth (code à 6 chiffres reçu par e-mail). Le front envoie le jeton de session Supabase
en « Authorization: Bearer » ; le serveur le vérifie auprès de Supabase puis agit avec la clé service_role.
Les fichiers sont déposés par le navigateur directement dans Supabase Storage (bucket privé « documents »).
"""
from __future__ import annotations

import base64
import csv
import hmac
import io
import logging
import re
import tempfile
import unicodedata
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import analyse_prealable, antivirus, completion, evenement, ics, portefeuille, satisfaction
from . import chartes_etablies as chartes
from . import collaborateurs as collab
from . import depot as validation_depot
from .config import Settings, get_settings
from .db import DATE, NON_TRAITABLES, Database, DocumentsIndisponibles, QuotaDepasse, a_valider, now_iso
from .llm import LLMClient, make_llm_client
from .pipeline import FRONT_ETAPE, TYPES_FICHIERS, Pipeline
from .readers import ALLOWED_EXT, ReaderError, sniff_kind
from .schemas import EMAIL_RE, SECTEURS
from .security import (
    RateLimiter,
    account_fingerprint,
    dummy_password_check,
    is_hashed,
    sign_token,
    verify_password,
    verify_token,
    verify_totp,
)
from .supa import Supabase, SupabaseError

MIME = {".csv": "text/csv", ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".pdf": "application/pdf"}
ADMIN_COOKIE = "ck_admin"
MSG_INTERROMPU = "Votre diagnostic n'a pas pu être produit automatiquement. Un conseiller DC-KNOWING vous rappelle très vite."
MSG_A_COMPLETER = "Dossier enregistré : votre collaborateur DC-KNOWING le complète et vous envoie votre rapport"
PREFIXE_CABINET = "cabinet-"  # fichiers ajoutés par un conseiller : « {user_id}/cabinet-{uuid}.ext » (les autres viennent du client)
MSG_NON_MODIFIABLE = "Ce dossier ne peut plus être modifié (rapport déjà envoyé ou traitement en cours)."
MSG_CHARTE_A_TRAITER = "Courrier d'honoraires à traiter : confirmez le courrier de ce client ou choisissez « aucune » avant l'envoi."
TYPES_CLIENT = ("ACTUEL", "REACTIVER", "PROSPECT")
MAX_IMPORT_CHARTES = 8 * 1024 * 1024  # corps de l'import des courriers (Vercel limite une requête à 4,5 Mo ; en local, plus large)
MAX_FICHIERS_IMPORT = 100
NCC_VALIDE = re.compile(r"^\d{7}[A-Z]$")

log = logging.getLogger("jpo.api")
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
HEURE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def csv_sur(v):
    """Anti-injection de formules (Excel, Calc) : un texte qui commence par = + - @ (ou tabulation, retour chariot) est préfixé
    d'une apostrophe. Un texte vide reste vide."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def disposition_telechargement(nom: str) -> str:
    """En-tête Content-Disposition d'un fichier au nom d'origine (accents compris) : repli ASCII + nom complet encodé (RFC 5987)."""
    ascii_ = unicodedata.normalize("NFKD", nom).encode("ascii", "ignore").decode()
    return f"attachment; filename=\"{re.sub(r'[^A-Za-z0-9._ -]', '_', ascii_) or 'courrier.docx'}\"; filename*=UTF-8''{quote(nom)}"


def chemin_planning(docx_path: str, ext: str) -> str:
    """Planning 2027 (« docx » ou « ics ») : rangé à côté du rapport, sous le même nom suivi de « -planning »."""
    return docx_path[: -len(".docx")] + f"-planning.{ext}"


def mark_interrupted(db: Database, job: dict) -> None:
    """Traitement coupé (délai de la fonction Vercel dépassé) : dossier passé en erreur, le visiteur est prévenu."""
    db.update_job(job["id"], erreur="traitement interrompu (délai de la fonction dépassé)", erreur_publique=MSG_INTERROMPU,
                  completed_at=now_iso())
    db.log_event(job["id"], "ERREUR", job["progression"], {"etape": "ERREUR", "progression": job["progression"],
                 "message": "Traitement interrompu · un conseiller vous rappelle", "niveau": "erreur", "t": now_iso()})


def purge(db: Database, sb: Supabase, s: Settings, max_lots: int = 200) -> dict:
    """Rétention (notice, spec §13) :
    - fichiers bruts : objets ET lignes documents supprimés après RETENTION_RAW_HOURS (24 h) ;
    - dossiers : rapport Word/Markdown, planning 2027 (Word et agenda) ET ligne rapports (formulaire, résultats, journal ;
      documents et entretiens en cascade) supprimés après RETENTION_REPORT_DAYS (30 jours). Le rattachement au courrier
      d'honoraires et la réponse du client (chartes_honoraires) sont CONSERVÉS : la date limite de réponse (15 janvier) tombe
      avant la fin de la rétention ;
    - journal d'audit : lignes de plus de RETENTION_AUDIT_DAYS supprimées ;
    - traitements interrompus passés en erreur.
    Lecture par lots supprimés au fur et à mesure : jamais tronquée par la limite max_rows de PostgREST."""
    n_docs = n_rapports = 0
    for _ in range(max_lots):
        docs = db.old_documents_batch(timedelta(hours=s.retention_raw_hours))
        if not docs:
            break
        sb.remove("documents", [d["chemin"] for d in docs])
        db.delete_documents([d["id"] for d in docs])
        n_docs += len(docs)
    for _ in range(max_lots):
        jobs = db.old_jobs_batch(timedelta(days=s.retention_report_days))
        if not jobs:
            break
        chemins = [p for j in jobs for p in (j["chemin_fichier"], j["chemin_markdown"]) if p]
        chemins += [chemin_planning(j["chemin_fichier"], ext) for j in jobs if j["chemin_fichier"] for ext in ("docx", "ics")]
        sb.remove("rapports", chemins)
        db.delete_jobs([j["id"] for j in jobs])
        n_rapports += len(jobs)
    db.purge_audit(s.audit_retention_days)
    db.purge_quotas()
    bloques = db.stale_jobs(minutes=15)
    for job in bloques:
        mark_interrupted(db, job)
    out = {"fichiers_bruts": n_docs, "rapports": n_rapports, "traitements_interrompus": len(bloques)}
    log.info("purge : %s", out)
    return out


def envoyer_rappels(s: Settings, db: Database, sb: Supabase, maintenant: datetime | None = None) -> dict:
    demain = ((maintenant or datetime.now(UTC)) + timedelta(days=1)).date().isoformat()
    if demain not in s.event_days or not s.emails_actifs:
        return {"jour": demain, "envoyes": 0, "echecs": 0}
    par_visiteur: dict[str, list[dict]] = {}
    for job in db.list_jobs(jour=demain, limit=1000):  # du plus récent au plus ancien
        par_visiteur.setdefault(job["owner"], []).append(job)
    envoyes = echecs = 0
    for owner, jobs in par_visiteur.items():
        if any(demain in (j["donnees"].get("rappels") or []) for j in jobs):
            continue  # déjà prévenu : la tâche peut être relancée sans doublon
        job = jobs[0]
        booking = db.latest_booking(owner)
        try:
            sb.invoke("envoyer-rapport", {
                "type": "rappel", "rapport_id": job["id"], "jour_long": evenement.jour_long(demain),
                "accroche": evenement.ACCROCHES.get(demain, ""), "programme": evenement.PROGRAMMES.get(demain, []),
                "entretien": evenement.heure_fr(booking["heure"]) if booking and booking["jour"] == demain else None})
        except Exception:  # noqa: BLE001 — un échec ne bloque pas les autres rappels
            log.exception("rappel en échec pour le dossier %s", job["id"])
            echecs += 1
            continue
        db.update_job(job["id"], rappels=[*(job["donnees"].get("rappels") or []), demain])
        envoyes += 1
    out = {"jour": demain, "envoyes": envoyes, "echecs": echecs}
    log.info("rappels : %s", out)
    return out


def create_app(settings: Settings | None = None, llm: LLMClient | None = None, sb: Supabase | None = None) -> FastAPI:
    s = settings or get_settings()
    if s.production and (pb := s.problemes_config()):
        # refuser de démarrer plutôt que de tourner à moitié (rendus Word en 401, purge désactivée, jetons incohérents)
        raise RuntimeError("Configuration de production incomplète : " + " ; ".join(pb))
    if s.production and (pb := s.blocages_ia()):
        log.error("IA désactivée en production tant que : %s", " ; ".join(pb))
    for user, acc in s.admin_accounts.items():
        if not is_hashed(acc["secret"]):
            refus = " — refusé en production" if s.production and not s.mots_de_passe_clair else ""
            log.warning("compte conseiller %s : mot de passe en clair%s", user, refus)
    s.ensure_dirs()
    if s.sentry_dsn:
        try:
            import sentry_sdk
            sentry_sdk.init(dsn=s.sentry_dsn, environment=s.vercel_env or "local", send_default_pii=False, traces_sample_rate=0.0)
        except ImportError:
            log.warning("SENTRY_DSN défini mais sentry-sdk absent")
    if sb is None:
        if not (s.supabase_url and s.supabase_service_key):
            log.error("SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY manquantes : l'API ne peut pas fonctionner")
        sb = Supabase(s.supabase_url or "http://supabase.invalid", s.supabase_service_key, s.supabase_anon_key,
                      internal_secret=s.internal_secret)
    db = Database(sb)
    pipeline = Pipeline(s, db, sb, llm or make_llm_client(s))
    login_limiter = RateLimiter(10, 900)  # repli si la base ne répond pas

    docs = (None, None) if s.production else ("/api/docs", "/api/openapi.json")
    app = FastAPI(title="DC-KNOWING — Check-up 360 (JPO)", version="3.1", docs_url=docs[0], openapi_url=docs[1], redoc_url=None)
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["*"])
    app.state.db, app.state.pipeline, app.state.settings, app.state.sb = db, pipeline, s, sb

    @app.middleware("http")
    async def _no_store(request: Request, call_next):
        """Réponses personnelles : jamais en cache (navigateur, proxy, CDN)."""
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(SupabaseError)
    async def _supabase_error(_: Request, exc: SupabaseError):
        log.error("Supabase : %s", exc)
        msg = str(exc).lower()
        if any(t in msg for t in ("collaborateurs_jpo", "portefeuille_attributions")) and \
                any(t in msg for t in ("does not exist", "schema cache", "could not find", "n'existe pas")):
            return JSONResponse(status_code=503, content={"detail": "La base n'a pas encore les tables des collaborateurs du Parcours JPO : "
                                "appliquer dans Supabase (SQL Editor) la migration 20261217140000_collaborateurs_jpo.sql, puis recharger la page."})
        if any(t in msg for t in ("portefeuille", "offre_tarifs", "honoraires")) and \
                any(t in msg for t in ("does not exist", "schema cache", "could not find", "n'existe pas")):
            return JSONResponse(status_code=503, content={"detail": "La base n'a pas encore les tables du portefeuille JPO : appliquer dans "
                                "Supabase (SQL Editor) les migrations 20261216180000 et 20261217100000, puis recharger la page."})
        return JSONResponse(status_code=502, content={"detail": "Service de données momentanément indisponible. Réessayez dans un instant."})

    # ------------------------------------------------------------------ utilitaires
    def client_ip(request: Request) -> str:
        if s.trust_proxy and (fwd := request.headers.get("x-forwarded-for")):
            return fwd.split(",")[0].strip()
        return request.client.host if request.client else "inconnu"

    def bearer(request: Request) -> str:
        auth = request.headers.get("authorization", "")
        return auth[7:].strip() if auth.lower().startswith("bearer ") else ""

    def visitor(request: Request) -> dict:
        """Utilisateur Supabase connecté : {id, email, token}."""
        token = bearer(request)
        user = sb.get_user(token) if token else None
        if not user or not user.get("email"):
            raise HTTPException(401, "Session expirée : reconnectez-vous avec un nouveau code.")
        return {"id": user["id"], "email": user["email"].lower(), "token": token}

    def account(user: str) -> dict | None:
        acc = s.admin_accounts.get(user)
        if not acc or (s.production and not s.mots_de_passe_clair and not is_hashed(acc["secret"])):
            return None
        return acc

    def fingerprint(acc: dict) -> str:
        return account_fingerprint(s.secret_key, acc["secret"] + "|" + acc["totp"], s.admin_token_version)

    def admin_email(request: Request) -> str:
        """Conseiller connecté. Jeton lié à l'empreinte du compte : changer le mot de passe, la clé TOTP ou
        ADMIN_TOKEN_VERSION révoque les jetons déjà émis ; retirer le compte aussi."""
        if not s.admin_accounts:
            raise HTTPException(503, "Espace conseiller désactivé (aucun compte configuré)")
        jeton = bearer(request)
        if not jeton and request.headers.get("authorization") is None:
            # navigateur : jeton dans un cookie HttpOnly (illisible par un script). Anti-CSRF : cookie SameSite=Strict
            # ET en-tête X-Checkup exigé pour toute action (un site tiers ne peut pas l'ajouter sans pré-vérification CORS)
            jeton = request.cookies.get(ADMIN_COOKIE, "")
            if jeton and request.method != "GET" and request.headers.get("x-checkup") != "1":
                raise HTTPException(403, "Requête refusée (en-tête de sécurité absent)")
        sujet = verify_token(s.secret_key, jeton, "admin") or ""
        user, _, fp = sujet.rpartition(":")
        acc = account(user)
        if not acc or not hmac.compare_digest(fp, fingerprint(acc)):
            # Parcours JPO : un collaborateur connecté n'ouvre que la page client de ses entreprises (collaborateurs.acces_route)
            if collaborateur := acces_collaborateur(request):
                return collaborateur
            raise HTTPException(401, "Authentification requise", headers={"WWW-Authenticate": "Bearer"})
        return user

    def admin_ecriture(user: str = Depends(admin_email)) -> str:
        """Actions (export, envoi, relance, suivi) : rôle « conseiller » ; le rôle « lecture » consulte seulement."""
        if collab.est_collaborateur(user):  # Parcours JPO : déjà limité à la page client de ses entreprises
            return user
        if s.admin_accounts[user]["role"] != "conseiller":
            raise HTTPException(403, "Action réservée aux conseillers (votre compte est en lecture seule)")
        return user

    def own_job(job_id: str, user: dict) -> dict:
        job = db.get_job(job_id) if UUID.match(job_id) else None
        if not job or not hmac.compare_digest(job["owner"], user["id"]):
            raise HTTPException(404, "Diagnostic introuvable")
        return job

    def any_job(job_id: str) -> dict:
        job = db.get_job(job_id) if UUID.match(job_id) else None
        if not job:
            raise HTTPException(404, "Diagnostic introuvable")
        return job

    def signed_report(job: dict) -> str:
        """URL signée (7 jours) du rapport Word, nommée Diagnostic_DC-KNOWING_<référence>.docx au téléchargement."""
        return sb.signed_url("rapports", job["docx_path"], s.download_ttl, f"Diagnostic_DC-KNOWING_{job['ref']}.docx")

    def planning_pret(job: dict) -> bool:
        """Le planning a été produit avec le rapport (le pipeline le note dans le résumé) ; un rapport plus ancien n'en a pas."""
        return bool(job["docx_path"]) and bool((job["resume"] or {}).get("planning"))

    def statut_visiteur(job: dict) -> str:
        """Étape affichée au visiteur. Un rapport généré qui attend la validation d'un conseiller reste « en cours » : il n'est
        jamais présenté comme prêt, ni ses résultats, ni son lien (voir a_valider)."""
        return "PDF" if a_valider(job) else FRONT_ETAPE[job["statut"]]

    def chartes_visiteur(jobs: list[dict]) -> dict[str, dict]:
        """Courrier d'honoraires de chaque dossier ENVOYÉ dont le courrier est CONFIRMÉ (vue du visiteur, par identifiant de dossier).
        Une panne de lecture ne casse pas « Mes diagnostics » : le courrier n'est simplement pas annoncé."""
        envoyes = [j for j in jobs if j["statut"] == "ENVOYE" and chartes.est_ancien_client(j)]
        if not envoyes:
            return {}
        try:
            lignes = db.chartes_de([j["id"] for j in envoyes])
            if not any(lg["statut"] == "CONFIRMEE" for lg in lignes.values()):
                return {}
            catalogue = {c["id"]: c for c in db.catalogue()}
        except Exception:  # noqa: BLE001
            log.exception("courriers d'honoraires illisibles : non annoncés au visiteur")
            return {}
        vues = {j["id"]: chartes.vue_visiteur(j, lignes.get(j["id"]), catalogue.get((lignes.get(j["id"]) or {}).get("catalogue_id") or ""))
                for j in envoyes}
        return {k: v for k, v in vues.items() if v}

    def summary(job: dict, booking: dict | None = None, charte: dict | None = None) -> dict:
        """Résumé d'un diagnostic pour le visiteur (README du front, « Résumé d'un diagnostic »). `charte` : son courrier d'honoraires
        (chartes_visiteur), absent tant que le dossier n'est pas envoyé avec un courrier confirmé. `ancien_client` : dossier d'un client
        actuel ou réactivé ; `en_relecture` : son rapport est généré et attend la validation d'un collaborateur (jamais « envoyé »)."""
        attente = a_valider(job)
        done = job["statut"] in ("ENVOYE", "TERMINE") and not attente
        resume = job["resume"] or {}
        out = {"job_id": job["id"], "reference": job["ref"], "entreprise": job["form"]["raison_sociale"], "statut": statut_visiteur(job),
               "progression": job["progression"], "created_at": job["created_at"], "entretien": booking["heure"] if booking else None,
               "entretien_jour": booking["jour"] if booking else None, "jours_visite": job["jours_visite"],
               "email_envoye": bool(job["email_envoye_at"]), "rapport_disponible": bool(job["docx_path"]) and not attente,
               "planning_disponible": planning_pret(job) and not attente, "charte": charte,
               "ancien_client": chartes.est_ancien_client(job), "en_relecture": chartes.est_ancien_client(job) and attente}
        if done:
            out |= {"score_performance": job["score_performance"], "grade_performance": job["grade_performance"],
                    "score_conformite": job["score_conformite"], "grade_conformite": job["grade_conformite"],
                    "couverture_pct": job["couverture_pct"], "indicatif": bool(resume.get("indicatif")), "verdict": resume.get("verdict", ""),
                    "points_forts": resume.get("points_forts", []), "points_a_traiter": resume.get("points_a_traiter", []),
                    "alerte_principale": resume.get("alerte_principale", ""), "plan_action": job["plan_action"]}
        elif job["statut"] == "ERREUR":
            out["message"] = job["erreur_publique"]
        return out

    # ------------------------------------------------------------------ public
    @app.get("/api/health")
    def health(profond: int = 0):
        """Supervision : configuration (secrets, IA, rendu Word) et, avec ?profond=1, accès à la base."""
        checks = {"configuration": not s.problemes_config(), "ia_conforme": not s.problemes_ia(),
                  "rendu_word": bool(s.docx_render_url or s.node_path), "comptes_conseillers_haches":
                  all(is_hashed(a["secret"]) for a in s.admin_accounts.values()) if s.admin_accounts else None}
        if profond:
            try:
                sb.select("compteurs", {"select": "annee", "limit": "1"})
                checks["base"] = True
            except Exception:  # noqa: BLE001
                checks["base"] = False
        ok = checks["configuration"] and checks.get("base", True) is not False and (not s.blocages_ia() or not s.production)
        detail = {"ok": ok, "checks": checks}
        if not s.production:  # en production, le détail des réglages manquants reste dans les journaux
            detail["problemes"] = s.problemes_config() + s.problemes_ia()
        return JSONResponse(status_code=200 if ok else 503, content=detail)

    @app.get("/api/meta")
    def meta():
        return {"secteurs": SECTEURS, "jours": s.event_days, "formats": sorted(e.lstrip(".") for e in ALLOWED_EXT),
                "taille_max_mo": s.max_upload_bytes // (1024 * 1024), "fichiers_max": s.max_files,
                "diagnostic": {"modeles": s.ia_modeles, "cle_ia": s.ia_cle_presente, "supabase": bool(s.supabase_service_key),
                               "word": bool(s.docx_render_url or s.node_path)}}

    # ------------------------------------------------------------------ dépôt et traitement
    @app.post("/api/fichiers")
    def autoriser_fichiers(payload: dict, user: dict = Depends(visitor)):
        """Étape 1 du dépôt : le serveur vérifie formats, tailles et quotas AVANT tout envoi, crée les lignes documents
        et remet un jeton d'envoi signé par fichier. Les visiteurs n'ont aucun autre droit de dépôt dans Storage."""
        fichiers = payload.get("fichiers") or []
        if not isinstance(fichiers, list) or len(fichiers) > s.max_files:
            raise HTTPException(422, f"Déposez au plus {s.max_files} fichiers.")
        if not fichiers:  # les fichiers sont facultatifs (saisie des chiffres, dépôt à compléter par un conseiller)
            return {"fichiers": []}
        rows, total = [], 0
        for f in fichiers:
            nom = str((f or {}).get("nom", "")).strip()[:200]
            ext = "." + nom.rsplit(".", 1)[-1].lower() if "." in nom else ""
            try:
                taille = int((f or {}).get("taille", 0))
            except (TypeError, ValueError):
                taille = 0
            if ext not in ALLOWED_EXT:
                raise HTTPException(422, f"Format non accepté pour « {nom or '?'} » (CSV, XLSX ou PDF).")
            if not 0 < taille <= s.max_upload_bytes:
                raise HTTPException(413, f"« {nom} » : {s.max_upload_bytes // (1024 * 1024)} Mo maximum par fichier.")
            total += taille
            cat = str((f or {}).get("categorie", "autre"))
            rows.append({"user_id": user["id"], "nom_fichier": nom, "chemin": f"{user['id']}/{uuid.uuid4()}{ext}", "taille": taille,
                         "type": MIME[ext], "categorie": cat if cat in TYPES_FICHIERS else "autre"})
        if total > s.max_total_bytes:
            raise HTTPException(413, f"{s.max_total_bytes // (1024 * 1024)} Mo maximum pour l'ensemble des fichiers.")
        if not db.consume(f"fichiers:{user['id']}", len(rows), s.max_files_hour, 3600):
            raise HTTPException(429, "Trop de fichiers envoyés en une heure : réessayez plus tard.")
        if not db.consume(f"octets:{user['id']}", total, s.max_user_bytes_day, 86400):
            raise HTTPException(429, "Volume d'envoi quotidien atteint : réessayez demain ou contactez un conseiller.")
        out = []
        for row in db.create_documents(rows):
            out.append({"id": row["id"], "chemin": row["chemin"], "jeton": sb.signed_upload("documents", row["chemin"]),
                        "type": row["type"]})
        return {"fichiers": out}

    @app.post("/api/diagnostics", status_code=202)
    def depot(payload: dict, request: Request, user: dict = Depends(visitor)):
        """Étape 2 : crée le diagnostic à partir des réponses du formulaire et des documents déposés (étape 1) et/ou des chiffres
        saisis. Sans fichier ni chiffre, ou avec des questions du formulaire restées vides (depot.ELEMENTS_FORMULAIRE), le dossier
        est enregistré « à compléter » (a_completer: true) : un conseiller le complète avant tout envoi."""
        f = payload
        jours = f.get("jours_visite") or [f.get("jour_evenement")]
        if not isinstance(jours, list) or not jours or not all(isinstance(j, str) and j in s.event_days for j in jours):
            raise HTTPException(422, "Choisissez au moins un jour de visite parmi les jours de l'événement.")
        jours = sorted(set(jours))
        creneau = f.get("creneau_entretien") or None
        if creneau is not None:
            jour_c, heure_c = (str(creneau.get("jour", "")), str(creneau.get("heure", ""))) if isinstance(creneau, dict) else ("", "")
            if jour_c not in jours or heure_c not in s.slots.get(jour_c, []):
                raise HTTPException(422, "Créneau d'entretien invalide : choisissez-le parmi vos jours de visite.")
            creneau = (jour_c, heure_c)
        try:  # l'e-mail du dépôt est toujours celui de la session, jamais celui du formulaire
            valide = validation_depot.valider(f, user["email"], jours)
        except validation_depot.ErreursDepot as e:
            return JSONResponse(status_code=422, content={"detail": e.erreurs})
        form = valide.form
        demandes = payload.get("documents") or []  # facultatifs : saisie des chiffres, ou dépôt à compléter par un conseiller
        if not isinstance(demandes, list):
            raise HTTPException(422, "Liste de documents invalide.")
        ids = [str(d.get("id", "")) for d in demandes if isinstance(d, dict)]
        if len(ids) > s.max_files:
            raise HTTPException(422, f"Déposez au plus {s.max_files} fichiers.")
        if not all(UUID.match(i) for i in ids) or len(set(ids)) != len(ids):
            raise HTTPException(422, "Documents introuvables ou déjà utilisés : redéposez vos fichiers.")
        docs = db.documents_for(user["id"], ids)
        if len(docs) != len(ids) or any(d["rapport_id"] for d in docs):
            raise HTTPException(422, "Documents introuvables ou déjà utilisés : redéposez vos fichiers.")
        for d in docs:
            ext = "." + d["nom_fichier"].rsplit(".", 1)[-1].lower() if "." in d["nom_fichier"] else ""
            if ext not in ALLOWED_EXT:
                raise HTTPException(422, f"Format non accepté pour « {d['nom_fichier']} » (CSV, XLSX ou PDF).")
        categories = {str(d.get("id")): d.get("type") for d in demandes if isinstance(d, dict) and d.get("type") in TYPES_FICHIERS}
        reponses = form.model_dump(mode="json")
        try:  # quota horaire + rattachement des documents : une seule transaction en base
            job = db.create_job(user["id"], user["email"], reponses, form.jour_evenement, form.secteur,
                                form.raison_sociale, ids, categories, s.rate_limit)
        except QuotaDepasse:
            raise HTTPException(429, "Trop de dépôts : réessayez dans une heure.") from None
        except DocumentsIndisponibles:
            raise HTTPException(422, "Documents introuvables ou déjà utilisés : redéposez vos fichiers.") from None
        manquants = valide.elements_manquants(len(ids))
        # réponses d'origine du visiteur (jamais modifiées ensuite : un conseiller complète le dossier ailleurs), mode des
        # données et chiffres saisis, rangés avec le dossier
        # dossier à compléter, ou ancien client (rapport et courrier d'honoraires relus par un collaborateur) : validé avant tout envoi
        marqueur = {"validation_requise": True} if manquants or form.type_client in chartes.ANCIENS_CLIENTS else {}
        db.update_job(job["id"], formulaire_origine=reponses, mode_donnees=valide.mode_donnees(len(ids)),
                      saisie_manuelle=valide.saisie.model_dump() if valide.saisie else None, elements_manquants=manquants, **marqueur)
        db.update_profile(user["id"], nom=form.contact_nom, entreprise=form.raison_sociale, telephone=form.contact_telephone)
        db.audit(job["id"], "visiteur", "depot", client_ip(request))
        try:  # ancien client : son courrier d'honoraires est cherché dès le dépôt ; une panne ne fait jamais échouer le dépôt
            chartes.rattacher(db, job)
        except Exception:  # noqa: BLE001
            log.exception("dossier %s : rattachement au courrier d'honoraires non fait (repris au traitement)", job["id"])
        if manquants:  # ni fichier ni chiffre, ou questions sans réponse : le dossier attend un conseiller, aucun traitement ne part
            pct = job["progression"]
            db.log_event(job["id"], "A_COMPLETER", pct, {"etape": "A_COMPLETER", "progression": pct, "message": MSG_A_COMPLETER,
                                                          "niveau": "", "t": now_iso()})
            db.audit(job["id"], "visiteur", "depot_incomplet", client_ip(request))
        try:  # cap 2027, enquête ou attentes : une réponse perdue ne doit jamais faire échouer le dépôt
            ligne = satisfaction.ligne(form, job["id"], user["id"], valide.avis, valide.attentes)
            if ligne:
                db.insert_satisfaction(ligne)
        except Exception:  # noqa: BLE001
            log.exception("dossier %s : réponses de satisfaction non enregistrées", job["id"])
        out = {"job_id": job["id"], "reference": job["ref"], "a_completer": bool(manquants), "elements_manquants": manquants}
        if creneau:  # le dépôt n'échoue pas si le créneau vient d'être pris : le visiteur en choisira un autre
            pris = db.book_slot(job["id"], user["id"], creneau[0], creneau[1], s.slot_capacity)
            out["entretien_refuse"] = not pris
            if pris:
                db.audit(job["id"], "visiteur", f"entretien_{creneau[0]}_{creneau[1]}")
        return out

    @app.post("/api/diagnostics/{job_id}/traiter")
    def traiter(job_id: str, user: dict = Depends(visitor)):
        """Exécute le traitement (jusqu'à ~5 min). Le front suit l'avancement par /journal pendant ce temps.
        Verrou en base : un deuxième appel pendant le traitement répond tout de suite « en_cours »."""
        job = own_job(job_id, user)
        if job["statut"] in NON_TRAITABLES:  # terminé, ou en attente d'un conseiller (A_COMPLETER, VALIDE) : rien à traiter
            return {"etat": "termine"}
        if job["tentatives"] >= s.max_tentatives and db.is_stale(job):
            mark_interrupted(db, job)
            return {"etat": "termine"}
        if not db.claim(job_id):
            return JSONResponse(status_code=202, content={"etat": "en_cours"})
        if job["tentatives"] >= 1:  # verrou repris après une coupure : reprise là où le traitement s'était arrêté
            pipeline.note_reprise(job_id, job["tentatives"] + 1)
        pipeline.process(job_id, user["token"])
        return {"etat": "termine"}

    @app.get("/api/diagnostics/{job_id}/journal")
    def journal(job_id: str, depuis: int = 0, user: dict = Depends(visitor)):
        job = own_job(job_id, user)
        reprendre = False
        if db.is_stale(job):  # fonction coupée en cours de route : reprise automatique, puis erreur si elle échoue encore
            if job["tentatives"] < s.max_tentatives:
                reprendre = True  # le navigateur relance POST /traiter, qui reprend depuis la dernière étape enregistrée
            else:
                mark_interrupted(db, job)
                job = own_job(job_id, user)
        events = job["journal"]
        return {"evenements": events[max(depuis, 0):], "suivant": len(events), "termine": job["statut"] in NON_TRAITABLES,
                "statut": statut_visiteur(job), "reprendre": reprendre}

    @app.get("/api/diagnostics/{job_id}")
    def diagnostic(job_id: str, user: dict = Depends(visitor)):
        job = own_job(job_id, user)
        return summary(job, db.get_booking(job_id), chartes_visiteur([job]).get(job_id))

    @app.get("/api/diagnostics/{job_id}/pdf")
    def lien_rapport(job_id: str, user: dict = Depends(visitor)):
        job = own_job(job_id, user)
        if not job["docx_path"] or a_valider(job):
            raise HTTPException(404, "Rapport indisponible")
        db.audit(job_id, "visiteur", "lien_docx")
        return {"url": signed_report(job), "format": "docx"}

    @app.get("/api/diagnostics/{job_id}/planning")
    def lien_planning(job_id: str, user: dict = Depends(visitor)):
        """Planning des obligations 2027 (Word) : disponible avec le rapport, jamais avant sa validation par un conseiller."""
        job = own_job(job_id, user)
        if not planning_pret(job) or a_valider(job):
            raise HTTPException(404, "Planning indisponible")
        db.audit(job_id, "visiteur", "lien_planning")
        return {"url": sb.signed_url("rapports", chemin_planning(job["docx_path"], "docx"), s.download_ttl, f"Planning_obligations_2027_{job['ref']}.docx"),
                "format": "docx"}

    @app.get("/api/diagnostics/{job_id}/planning.ics")
    def agenda_planning(job_id: str, user: dict = Depends(visitor)):
        """Agenda des échéances 2027 (une date par échéance, avec rappels), à ajouter à l'agenda du visiteur."""
        job = own_job(job_id, user)
        if not planning_pret(job) or a_valider(job):
            raise HTTPException(404, "Planning indisponible")
        db.audit(job_id, "visiteur", "agenda_planning")
        return Response(sb.download("rapports", chemin_planning(job["docx_path"], "ics")), media_type="text/calendar; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="Planning_obligations_2027_{job["ref"]}.ics"'})

    def courrier_disponible(job: dict) -> tuple[dict, dict] | None:
        """(rattachement, courrier) si le dossier est ENVOYÉ avec un courrier d'honoraires CONFIRMÉ ; sinon None."""
        ligne = db.charte_de(job["id"]) if chartes.est_ancien_client(job) and job["statut"] == "ENVOYE" else None
        if not chartes.disponible(job, ligne):
            return None
        entree = db.catalogue_entree(ligne["catalogue_id"]) if ligne["catalogue_id"] else None
        return (ligne, entree) if entree else None

    @app.get("/api/diagnostics/{job_id}/charte")
    def courrier_honoraires(job_id: str, user: dict = Depends(visitor)):
        """Courrier d'honoraires 2027 (Word) du propriétaire du dossier, une fois le dossier envoyé et le courrier confirmé."""
        job = own_job(job_id, user)
        if not (dispo := courrier_disponible(job)):
            raise HTTPException(404, "Courrier indisponible")
        db.audit(job_id, "visiteur", "telechargement_charte")
        return Response(sb.download("rapports", dispo[1]["fichier_path"]), media_type=chartes.DOCX_MIME,
                        headers={"Content-Disposition": f'attachment; filename="Courrier_honoraires_2027_{job["ref"]}.docx"'})

    @app.post("/api/diagnostics/{job_id}/charte/reponse")
    def reponse_courrier(job_id: str, payload: dict, user: dict = Depends(visitor)):
        """Réponse du client au coupon de son courrier : le code doit être l'un des choix du courrier ; la dernière réponse compte."""
        job = own_job(job_id, user)
        if not (dispo := courrier_disponible(job)):
            raise HTTPException(409, "Votre courrier d'honoraires n'est pas disponible : vous ne pouvez pas y répondre en ligne.")
        code = str(payload.get("code") or "")
        try:
            reponse = chartes.repondre(db, dispo[0], dispo[1], code)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        db.audit(job_id, "visiteur", f"reponse_charte : {code}"[:120])
        return {"ok": True, "reponse": reponse}

    @app.post("/api/diagnostics/{job_id}/rappel")
    def rappel(job_id: str, user: dict = Depends(visitor)):
        own_job(job_id, user)
        db.update_job(job_id, rappel_demande=True)
        db.audit(job_id, "visiteur", "demande_rappel")
        return {"ok": True}

    # ------------------------------------------------------------------ Mes diagnostics, entretiens, invitation
    @app.get("/api/me/diagnostics")
    def mes_diagnostics(user: dict = Depends(visitor)):
        jobs = db.list_jobs(owner=user["id"])
        bookings = db.bookings_for([j["id"] for j in jobs])
        courriers = chartes_visiteur(jobs)
        return [summary(j, bookings.get(j["id"]), courriers.get(j["id"])) for j in jobs]

    @app.get("/api/entretiens/creneaux")
    def creneaux(jour: str, user: dict = Depends(visitor)):
        if jour not in s.event_days:
            raise HTTPException(422, "Jour inconnu")
        return {"pris": db.taken_slots(jour, s.slot_capacity, exclude_owner=user["id"])}

    @app.post("/api/diagnostics/{job_id}/entretien")
    def reserver(job_id: str, payload: dict, user: dict = Depends(visitor)):
        job = own_job(job_id, user)
        jour, heure = str(payload.get("jour", "")), str(payload.get("heure", ""))
        if jour not in s.event_days or not HEURE.match(heure) or heure not in s.slots.get(jour, []):
            raise HTTPException(422, "Créneau invalide pour ce jour.")
        if job["statut"] not in ("ENVOYE", "TERMINE") or a_valider(job):
            raise HTTPException(409, "L'entretien se réserve une fois le diagnostic terminé.")
        if not db.book_slot(job_id, user["id"], jour, heure, s.slot_capacity):
            raise HTTPException(409, "Ce créneau vient d'être réservé : choisissez-en un autre.")
        db.audit(job_id, "visiteur", f"entretien_{jour}_{heure}")
        return {"ok": True}

    def invitation_data(user: dict) -> tuple[bytes, str, str, str | None, str]:
        jobs = db.list_jobs(owner=user["id"], limit=1)
        booking = db.latest_booking(user["id"])
        jours = jobs[0]["jours_visite"] if jobs else s.event_days[:1]
        if booking and booking["jour"] not in jours:
            jours = sorted([*jours, booking["jour"]])
        journees = [(j, *s.event_hours.get(j, ("08:30", "17:30")), evenement.DESCRIPTIONS.get(j, "")) for j in jours]
        entretien = (booking["jour"], booking["heure"]) if booking else None
        data = ics.build_ics(user["id"].replace("-", "")[:12], journees, s.event_location, entretien, s.slot_minutes)
        nom = jobs[0]["form"]["contact_nom"] if jobs else ""
        horaire = "à partir de " + evenement.liste_fr([evenement.heure_fr(debut) for _, debut, _, _ in journees])
        quand = f"{evenement.NOMS.get(entretien[0], entretien[0])} décembre à {evenement.heure_fr(entretien[1])}" if entretien else None
        return data, evenement.jours_longs(jours), horaire, quand, nom

    @app.get("/api/me/invitation.ics")
    def invitation_ics(user: dict = Depends(visitor)):
        data, *_ = invitation_data(user)
        return Response(data, media_type="text/calendar; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="JPO-DC-KNOWING.ics"'})

    @app.post("/api/me/invitation/envoi")
    def invitation_envoi(user: dict = Depends(visitor)):
        data, jour_long, horaire, entretien, nom = invitation_data(user)
        try:  # envoyée par l'Edge Function, toujours à l'adresse de la session
            sb.invoke("envoyer-rapport", {"type": "invitation", "nom": nom, "jour_long": jour_long, "horaire": horaire,
                                          "entretien": entretien, "ics_base64": base64.b64encode(data).decode()}, user["token"])
        except Exception:  # noqa: BLE001
            log.exception("envoi de l'invitation en échec")
            raise HTTPException(502, "Impossible d'envoyer l'e-mail pour le moment.") from None
        return {"ok": True}

    @app.delete("/api/me")
    def supprimer_mes_donnees(request: Request, user: dict = Depends(visitor)):
        """Droit à l'effacement (loi n°2013-450) : fichiers, rapports, entretiens, profil et compte."""
        sb.remove("documents", [d["chemin"] for d in db.owner_documents(user["id"])])
        for job in db.delete_owner(user["id"]):
            chemins = [p for p in (job["docx_path"], job["md_path"]) if p]
            if job["docx_path"]:  # le planning 2027 et son agenda, rangés à côté du rapport
                chemins += [chemin_planning(job["docx_path"], "docx"), chemin_planning(job["docx_path"], "ics")]
            sb.remove("rapports", chemins)
        db.audit(None, "visiteur", "effacement_donnees")  # ni identifiant ni IP : le compte n'existe plus
        sb.delete_user(user["id"])  # supprime aussi le profil et les documents restants (cascade)
        if hasattr(sb, "forget_user"):
            sb.forget_user(user["token"])
        return {"ok": True}

    # ------------------------------------------------------------------ tâche planifiée (Vercel Cron)
    @app.get("/api/cron/purge")
    def cron_purge(request: Request):
        if not s.cron_secret or not hmac.compare_digest(bearer(request), s.cron_secret):
            raise HTTPException(401, "Non autorisé")
        return purge(db, sb, s)

    @app.get("/api/cron/rappels")
    def cron_rappels(request: Request):
        """La veille de chaque jour de visite (Vercel Cron, 17 h UTC = heure d'Abidjan) : un e-mail par visiteur."""
        if not s.cron_secret or not hmac.compare_digest(bearer(request), s.cron_secret):
            raise HTTPException(401, "Non autorisé")
        return envoyer_rappels(s, db, sb)

    @app.api_route("/api/worker", methods=["GET", "POST"])
    def worker(request: Request):
        """Reprise automatique sans navigateur (visiteur parti) : appelé chaque minute par pg_cron + pg_net (voir
        DEPLOIEMENT.md §9.1), protégé par CRON_SECRET. Traite au plus un dossier par appel (une fonction = un traitement)."""
        if not s.cron_secret or not hmac.compare_digest(bearer(request), s.cron_secret):
            raise HTTPException(401, "Non autorisé")
        interrompus = 0
        for job in db.pending_jobs():
            if not db.is_stale(job, attente_minutes=2):
                continue
            if job["tentatives"] >= s.max_tentatives:
                mark_interrupted(db, job)
                interrompus += 1
                continue
            if db.claim(job["id"]):
                if job["tentatives"] >= 1:
                    pipeline.note_reprise(job["id"], job["tentatives"] + 1)
                pipeline.process(job["id"])
                return {"traite": job["id"], "interrompus": interrompus}
        return {"traite": None, "interrompus": interrompus}

    # ------------------------------------------------------------------ conseillers
    def tentative(cle: str, maximum: int, fenetre: int) -> bool:
        """Limitation partagée entre toutes les instances (base) ; repli en mémoire si la base ne répond pas."""
        try:
            return db.consume(cle, 1, maximum, fenetre)
        except Exception:  # noqa: BLE001
            log.exception("limiteur en base indisponible : repli en mémoire")
            return login_limiter.allow(cle)

    @app.post("/api/admin/login")
    def login(request: Request, payload: dict):
        ip = client_ip(request)
        if not s.admin_accounts:
            raise HTTPException(503, "Espace conseiller désactivé (aucun compte configuré)")
        user = str(payload.get("email") or payload.get("username") or "").strip().lower()[:120]
        # 10 essais / 15 min par adresse IP ; 5 échecs / 15 min par compte (verrouillage temporaire)
        if not tentative(f"login-ip:{ip}", 10, 900) or not tentative(f"login-compte:{user}", 5, 900):
            db.audit(None, user or "?", "login_bloque", ip)
            raise HTTPException(429, "Trop de tentatives : réessayez dans 15 minutes.")
        password = str(payload.get("password", ""))
        acc = account(user)
        if acc:
            ok = verify_password(password, acc["secret"], allow_plain=s.mots_de_passe_clair or not s.production)
        else:
            dummy_password_check(password)
            ok = False
        if ok and acc["totp"]:
            code = str(payload.get("code") or "")
            if not code:
                raise HTTPException(401, "Code de l'application d'authentification requis", headers={"X-Totp-Requis": "1"})
            ok = verify_totp(acc["totp"], code)
        if not ok:
            db.audit(None, user or "?", "login_echec", ip)
            raise HTTPException(401, "Identifiants invalides")
        db.audit(None, user, "login", ip)
        token = sign_token(s.secret_key, "admin", f"{user}:{fingerprint(acc)}", s.admin_token_ttl)
        # le jeton n'est remis que dans un cookie HttpOnly : aucun script de la page ne peut le lire ni l'exfiltrer
        resp = JSONResponse({"ok": True, "expire_dans_s": s.admin_token_ttl, "role": acc["role"]})
        resp.set_cookie(ADMIN_COOKIE, token, max_age=s.admin_token_ttl, path="/api/admin", httponly=True, secure=s.on_vercel,
                        samesite="strict")
        return resp

    @app.post("/api/admin/logout")
    def logout():
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(ADMIN_COOKIE, path="/api/admin", httponly=True, secure=s.on_vercel, samesite="strict")
        return resp

    SANS_CONTACT = ("contact_nom", "contact_email", "contact_telephone")  # le contact figure déjà dans « contact »

    def vue_document(d: dict) -> dict:
        """Document d'un dossier, sans contenu ni chemin de stockage."""
        cabinet = d["chemin"].split("/", 1)[-1].startswith(PREFIXE_CABINET)
        return {"id": d["id"], "type": d.get("categorie") or "autre", "nom": d["nom_fichier"], "taille": d["taille"],
                "ajoute_par": "cabinet" if cabinet else "client", "cree_le": d["created_at"]}

    def contexte_chartes(jobs: list[dict]) -> tuple[dict[str, dict], dict[str, dict]]:
        """(rattachements des anciens clients par dossier, courriers du catalogue par identifiant) : lus une fois pour une liste."""
        ids = [j["id"] for j in jobs if chartes.est_ancien_client(j)]
        return (db.chartes_de(ids), {c["id"]: c for c in db.catalogue()}) if ids else ({}, {})

    def honoraire_calcule(job: dict, ligne: dict | None) -> dict | None:
        """Honoraire 2027 calculé du rapport (rangé dans son résumé à la génération). null : courrier d'honoraires confirmé (c'est lui
        qui fait foi), rapport pas encore généré, ou rapport à régénérer (les réponses ont changé depuis : le chiffre serait périmé)."""
        if (ligne or {}).get("statut") == "CONFIRMEE" or completion.REGENERER in job["elements_manquants"]:
            return None
        return (job["resume"] or {}).get("honoraire_calcule")

    def admin_view(job: dict, booking: dict | None, detail: bool = False, ctx_chartes: tuple[dict, dict] | None = None) -> dict:
        form = job["form"]
        lignes, catalogue = ctx_chartes if ctx_chartes is not None else contexte_chartes([job])
        attente = a_valider(job)
        out = {"id": job["id"], "job_id": job["id"], "reference": job["ref"], "nom_reel": form["raison_sociale"], "type_client": form["type_client"],
               "secteur": job["secteur"], "effectif": form["effectif"], "created_at": job["created_at"], "completed_at": job["completed_at"],
               "statut": "A_VALIDER" if attente else FRONT_ETAPE[job["statut"]], "a_valider": attente,
               "statut_envoi": job["statut_global"], "score_performance": job["score_performance"],
               "score_conformite": job["score_conformite"], "grade_performance": job["grade_performance"], "grade_conformite": job["grade_conformite"],
               "couverture_pct": job["couverture_pct"], "indicatif": bool((job["resume"] or {}).get("indicatif")),
               "entretien": booking["heure"] if booking else None, "entretien_jour": booking["jour"] if booking else None,
               "jours_visite": job["jours_visite"], "entretien_realise": bool(job["entretien_realise"]),
               "rappel_demande": bool(job["rappel_demande"]), "rappel_effectue": bool(job["rappel_effectue"]), "alertes": job["alertes"],
               "plan_action": job["plan_action"], "erreur": job["erreur"], "pages": job["pages"],
               "lecture_partielle": bool(job["lecture_partielle"]), "modele_ia": job["modele_ia"], "email_envoye_at": job["email_envoye_at"],
               "mode_donnees": job["mode_donnees"], "elements_manquants": job["elements_manquants"], "planning_disponible": planning_pret(job),
               "contact": {"nom": form["contact_nom"], "email": job["email"], "telephone": form["contact_telephone"]},
               "charte": chartes.vue_conseiller(job, lignes.get(job["id"]), catalogue),
               "honoraire_calcule": honoraire_calcule(job, lignes.get(job["id"])),
               "ca_exact": form.get("ca_exact"), "honoraire_actuel": form.get("honoraire_actuel")}  # aussi dans « formulaire » du détail
        if detail:
            origine = job["formulaire_origine"]
            out |= {"saisie_manuelle": job["saisie_manuelle"],
                    "formulaire": {k: v for k, v in form.items() if k not in SANS_CONTACT},
                    "formulaire_origine": {k: v for k, v in origine.items() if k not in SANS_CONTACT} if origine else None,
                    "champs_completes": job["champs_completes"], "documents": [vue_document(d) for d in db.job_documents(job["id"])],
                    "valide_par": job["valide_par"], "valide_le": job["valide_le"],
                    "satisfaction": satisfaction.vue_dossier(db.satisfaction_for(job["id"])),
                    "avertissements_ia": ((job["resultat_ia"] or {}).get("ia") or {}).get("meta", {}).get("warnings", []),
                    "journal": job["journal"], "audit": db.audit_for(job["id"])}
        return out

    @app.get("/api/admin/diagnostics")
    def admin_liste(request: Request, jour: str | None = None, statut: str | None = None, user: str = Depends(admin_email)):
        db.audit(None, user, "liste", client_ip(request))
        if statut == "A_VALIDER":  # statut calculé : rapport généré (étape TERMINE) qui attend la validation d'un conseiller
            jobs = [j for j in db.list_jobs(jour, "TERMINE") if a_valider(j)]
        else:  # les autres valeurs sont des étapes en base : A_COMPLETER, ERREUR, ENVOYE...
            jobs = db.list_jobs(jour, statut)
        bookings = db.bookings_for([j["id"] for j in jobs])
        ctx = contexte_chartes(jobs)
        return [admin_view(j, bookings.get(j["id"]), ctx_chartes=ctx) for j in jobs]

    def libelle_charte(ligne: dict | None, honoraire: dict | None) -> str:
        """Colonne « Charte » : « établie » (courrier confirmé), « calculée » (honoraire calculé sur le chiffre d'affaires), sinon la
        situation du courrier (suggérée, aucune, ou vide)."""
        base = chartes.libelle_csv(ligne)
        return base if base == "établie" else "calculée" if honoraire else base

    @app.get("/api/admin/diagnostics.csv")
    def admin_csv(request: Request, jour: str | None = None, user: str = Depends(admin_ecriture)):
        db.audit(None, user, "export_csv", client_ip(request))
        cols = ["reference", "entreprise", "contact", "email", "telephone", "type_client", "secteur", "effectif", "statut", "performance",
                "conformite", "couverture_pct", "jours_visite", "entretien", "entretien_realise", "rappel_demande", "rappel_effectue", "cree_le",
                "Charte", "Réponse"]
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(cols)
        jobs = db.list_jobs(jour)
        bookings = db.bookings_for([j["id"] for j in jobs])
        ctx = contexte_chartes(jobs)
        for j in jobs:
            a = admin_view(j, bookings.get(j["id"]), ctx_chartes=ctx)
            charte = a["charte"] or {}
            w.writerow([csv_sur(x) for x in (a["reference"], a["nom_reel"], a["contact"]["nom"], a["contact"]["email"], a["contact"]["telephone"],
                                          a["type_client"], a["secteur"], a["effectif"], a["statut"], a["score_performance"], a["score_conformite"],
                                          a["couverture_pct"], ", ".join(a["jours_visite"]),
                                          f"{a['entretien_jour']} {a['entretien']}" if a["entretien"] else None, int(a["entretien_realise"]), int(a["rappel_demande"]),
                                          int(a["rappel_effectue"]), a["created_at"], libelle_charte(ctx[0].get(j["id"]), a["honoraire_calcule"]),
                                          (charte.get("reponse") or {}).get("libelle") or "")])
        name = f"diagnostics_{jour or 'tous'}.csv"
        return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/api/admin/diagnostics/{job_id}")
    def admin_detail(job_id: str, request: Request, user: str = Depends(admin_email)):
        db.audit(job_id, user, "consultation", client_ip(request))
        return admin_view(any_job(job_id), db.get_booking(job_id), detail=True)

    @app.get("/api/admin/diagnostics/{job_id}/pdf")
    def admin_lien(job_id: str, request: Request, user: str = Depends(admin_email)):
        job = any_job(job_id)
        if not job["docx_path"]:
            raise HTTPException(404, "Rapport indisponible")
        db.audit(job_id, user, "lien_docx", client_ip(request))
        return {"url": signed_report(job), "format": "docx"}

    @app.get("/api/admin/diagnostics/{job_id}/planning")
    def admin_planning(job_id: str, request: Request, user: str = Depends(admin_email)):
        """Planning 2027 du dossier (Word), même avant la validation : le conseiller le relit avec le rapport."""
        job = any_job(job_id)
        if not planning_pret(job):
            raise HTTPException(404, "Planning indisponible")
        db.audit(job_id, user, "lien_planning", client_ip(request))
        return {"url": sb.signed_url("rapports", chemin_planning(job["docx_path"], "docx"), s.download_ttl, f"Planning_obligations_2027_{job['ref']}.docx"),
                "format": "docx"}

    @app.get("/api/admin/diagnostics/{job_id}/md")
    def admin_md(job_id: str, request: Request, user: str = Depends(admin_ecriture)):
        job = any_job(job_id)
        if not job["md_path"]:
            raise HTTPException(404, "Fichier non disponible")
        db.audit(job_id, user, "telechargement_md", client_ip(request))
        return Response(sb.download("rapports", job["md_path"]), media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="Diagnostic_DC-KNOWING_{job["ref"]}.md"'})

    @app.post("/api/admin/diagnostics/{job_id}/renvoyer")
    def admin_renvoyer(job_id: str, request: Request, user: str = Depends(admin_ecriture)):
        if a_valider(any_job(job_id)):  # un renvoi ne contourne pas la validation : il passerait le dossier à « envoyé »
            raise HTTPException(409, "Ce rapport attend votre validation : utilisez « Valider l'envoi » (un renvoi ne le remplace pas).")
        try:
            pipeline.resend(job_id)
        except ValueError as e:
            raise HTTPException(409, str(e)) from e
        except Exception:  # noqa: BLE001
            log.exception("renvoi de l'e-mail en échec")
            raise HTTPException(502, "Impossible d'envoyer l'e-mail pour le moment.") from None
        db.audit(job_id, user, "renvoi_email", client_ip(request))
        return {"ok": True}

    @app.post("/api/admin/diagnostics/{job_id}/relancer")
    def admin_relancer(job_id: str, request: Request, user: str = Depends(admin_ecriture)):
        """Relance un dépôt en erreur ; le traitement s'exécute dans cette requête (jusqu'à ~5 min)."""
        job = any_job(job_id)
        if job["statut"] != "ERREUR":
            raise HTTPException(409, "Seuls les dépôts en erreur peuvent être relancés")
        if not job["resultat_ia"] and not job["saisie_manuelle"] and not db.job_documents(job_id):
            raise HTTPException(409, "Fichiers sources supprimés : le visiteur doit refaire un dépôt")
        db.update_job(job_id, erreur=None, erreur_publique=None, completed_at=None)
        db.log_event(job_id, "EN_ATTENTE", 5, {"etape": "EN_ATTENTE", "progression": 5, "message": "Traitement relancé par un conseiller", "niveau": "", "t": now_iso()})
        db.audit(job_id, user, "relance", client_ip(request))
        if db.claim(job_id):
            pipeline.process(job_id)
        return {"ok": True}

    def _flag(job_id: str, user: str, request: Request, **fields):
        any_job(job_id)
        db.update_job(job_id, **fields)
        db.audit(job_id, user, "/".join(fields), client_ip(request))
        return {"ok": True}

    @app.post("/api/admin/diagnostics/{job_id}/entretien-realise")
    def admin_entretien_realise(job_id: str, request: Request, user: str = Depends(admin_ecriture)):
        return _flag(job_id, user, request, entretien_realise=True)

    @app.post("/api/admin/diagnostics/{job_id}/rappel-effectue")
    def admin_rappel_effectue(job_id: str, request: Request, user: str = Depends(admin_ecriture)):
        return _flag(job_id, user, request, rappel_effectue=True)

    # ------------------------------------------------------------------ compléter un dossier, le générer, le valider (conseillers)
    def etat_modifiable(job: dict) -> None:
        if job["statut"] not in ("A_COMPLETER", "ERREUR") and not a_valider(job):
            raise HTTPException(409, MSG_NON_MODIFIABLE)

    def enregistrer_completion(job: dict, valeurs: dict, saisie: dict | None, nb_documents: int, donnees_modifiees: bool) -> None:
        """Écrit les `valeurs` du dossier et recalcule le mode des données et les éléments manquants. Chiffres ou documents
        modifiés : la lecture enregistrée (resultat_ia) est jetée, sinon la génération l'utiliserait telle quelle ; les
        fichiers d'origine ayant été supprimés après leur analyse, le rapport se refait sur les documents et chiffres présents.
        Rapport déjà généré (A_VALIDER) : il ne correspond plus aux réponses, le dossier repasse « à compléter »."""
        perime = a_valider(job)
        if donnees_modifiees:
            valeurs["mode_donnees"] = validation_depot.mode_donnees(nb_documents, bool(saisie))
            if job["resultat_ia"]:
                valeurs["resultat_ia"] = None
        a_regenerer = perime or completion.REGENERER in job["elements_manquants"]
        # tant que le dossier attend un conseiller (A_COMPLETER, ou rapport périmé qui y revient), la liste suit le formulaire
        attente = job["statut"] == "A_COMPLETER" or perime
        valeurs["elements_manquants"] = completion.elements_manquants(nb_documents, bool(saisie),
                                                                      bool(job["resultat_ia"]) and not donnees_modifiees, a_regenerer,
                                                                      (valeurs.get("form") or job["form"]) if attente else None)
        db.update_job(job["id"], **valeurs)
        if perime:
            db.log_event(job["id"], "A_COMPLETER", 5, {"etape": "A_COMPLETER", "progression": 5, "niveau": "", "t": now_iso(),
                                                       "message": "Dossier modifié par un conseiller : le rapport est à régénérer"})

    def vue_detail(job_id: str) -> dict:
        return admin_view(any_job(job_id), db.get_booking(job_id), detail=True)

    @app.patch("/api/admin/diagnostics/{job_id}/reponses")
    def admin_reponses(job_id: str, payload: dict, request: Request, user: str = Depends(admin_ecriture)):
        """Corrige les réponses du formulaire et/ou les chiffres saisis (dossier à compléter, en erreur ou à valider).
        Corps : {"reponses": {...clés du dépôt...}, "saisie_manuelle": {"N": {...}, "N1": {...}}}. Les corrections sont fusionnées
        avec l'existant, revalidées comme au dépôt, tracées champ par champ (champs_completes) ; les réponses d'origine restent
        intactes (formulaire_origine)."""
        job = any_job(job_id)
        etat_modifiable(job)
        erreurs: list[dict] = []
        try:
            reponses = completion.cles_reponses(payload.get("reponses"))
        except validation_depot.ErreursDepot as e:
            reponses, erreurs = {}, erreurs + e.erreurs
        form = job["form"]
        jours = form.get("jours_visite") or job["jours_visite"]
        charge = completion.form_vers_charge(form)
        try:  # l'ancien formulaire passe par la même validation : un ancien format ne produit pas de faux écarts
            ancien = validation_depot.valider(charge, job["email"], jours).form.model_dump(mode="json")
        except validation_depot.ErreursDepot:
            ancien = form
        nouveau = None
        try:
            nouveau = validation_depot.valider(completion.fusionner(charge, reponses), job["email"], jours).form.model_dump(mode="json")
        except validation_depot.ErreursDepot as e:
            erreurs += e.erreurs
        saisie_avant = saisie_apres = job["saisie_manuelle"]
        if payload.get("saisie_manuelle") is not None:
            try:
                valide = validation_depot.valider_saisie(completion.fusionner_saisie(saisie_avant, payload["saisie_manuelle"]))
                saisie_apres = valide.model_dump() if valide else None
            except validation_depot.ErreursDepot as e:
                erreurs += e.erreurs
        if erreurs:
            return JSONResponse(status_code=422, content={"detail": erreurs})
        changements = completion.champs_modifies(
            completion.aplatir(completion.form_vers_charge(ancien), saisie_avant),
            completion.aplatir(completion.form_vers_charge(nouveau), saisie_apres), user, now_iso())
        if not changements:  # rien à écrire : ni trace, ni audit
            return vue_detail(job_id)
        valeurs = {"form": nouveau, "champs_completes": [*job["champs_completes"], *changements]}
        if not job["formulaire_origine"]:  # filet pour un dossier ancien : la copie d'origine n'est jamais réécrite ensuite
            valeurs["formulaire_origine"] = form
        if nouveau["secteur"] != form["secteur"]:
            valeurs["secteur"] = nouveau["secteur"]
        if nouveau["raison_sociale"] != form["raison_sociale"]:
            valeurs["titre"] = f"Diagnostic {job['ref']} — {nouveau['raison_sociale']}"[:200]
        donnees_modifiees = saisie_apres != saisie_avant
        if donnees_modifiees:
            valeurs["saisie_manuelle"] = saisie_apres
        enregistrer_completion(job, valeurs, saisie_apres, len(db.job_documents(job_id)), donnees_modifiees)
        db.audit(job_id, user, "completion_reponses : " + ", ".join(c["champ"] for c in changements), client_ip(request))
        return vue_detail(job_id)

    def ajouter_documents(job_id: str, user: str, recus: list[tuple[str, bytes]], ip: str) -> dict:
        job = any_job(job_id)
        etat_modifiable(job)
        if not recus:
            raise HTTPException(422, "Ajoutez au moins un fichier.")
        existants = db.job_documents(job_id)
        if len(existants) + len(recus) > s.max_files:
            raise HTTPException(422, f"Un dossier compte {s.max_files} fichiers au plus.")
        total, fichiers = sum(d["taille"] for d in existants), []
        for brut, data in recus:
            nom = re.sub(r"[\x00-\x1f\x7f/\\]", " ", brut).strip()[:200]  # ni chemin, ni retour à la ligne
            ext = "." + nom.rsplit(".", 1)[-1].lower() if "." in nom else ""
            if ext not in ALLOWED_EXT:
                raise HTTPException(422, f"Format non accepté pour « {nom or '?'} » (CSV, XLSX ou PDF).")
            if not data:
                raise HTTPException(422, f"« {nom} » est vide.")
            if len(data) > s.max_upload_bytes:
                raise HTTPException(413, f"« {nom} » : {s.max_upload_bytes // (1024 * 1024)} Mo maximum par fichier.")
            total += len(data)
            fichiers.append((nom, ext, data))
        if total > s.max_total_bytes:
            raise HTTPException(413, f"{s.max_total_bytes // (1024 * 1024)} Mo maximum pour l'ensemble des fichiers du dossier.")
        for nom, ext, data in fichiers:  # contenu actif et antivirus, comme au dépôt du visiteur
            try:
                antivirus.verifier(data, nom, ext, s.clamav_host, s.clamav_port, s.clamav_obligatoire)
            except antivirus.FichierRefuse as e:
                raise HTTPException(422, str(e)) from e
        lignes, deposes = [], []
        try:  # rattachés au client propriétaire du dossier, dans son dossier de stockage
            for nom, ext, data in fichiers:
                chemin = f"{job['owner']}/{PREFIXE_CABINET}{uuid.uuid4()}{ext}"
                sb.upload("documents", chemin, data, MIME[ext])
                deposes.append(chemin)
                lignes.append({"user_id": job["owner"], "nom_fichier": nom, "chemin": chemin, "taille": len(data), "type": MIME[ext],
                               "categorie": "autre", "rapport_id": job_id})
            db.create_documents(lignes)
        except Exception:
            try:
                sb.remove("documents", deposes)
            except SupabaseError:
                log.exception("dossier %s : fichiers déposés non retirés après un échec", job_id)
            raise
        enregistrer_completion(job, {}, job["saisie_manuelle"], len(existants) + len(lignes), True)
        db.audit(job_id, user, "ajout_documents : " + ", ".join(n for n, _, _ in fichiers), ip)
        return vue_detail(job_id)

    @app.post("/api/admin/diagnostics/{job_id}/documents")
    async def admin_documents(job_id: str, request: Request, user: str = Depends(admin_ecriture)):
        """Ajoute des documents (multipart, champ « fichiers », un ou plusieurs) au dossier du client : mêmes contrôles que son
        dépôt (formats, tailles, contenu actif, antivirus, nombre de fichiers). Sur Vercel, une requête ne dépasse pas 4,5 Mo."""
        try:
            declare = int(request.headers.get("content-length") or 0)
        except ValueError:
            declare = 0
        if declare > s.max_total_bytes + 512 * 1024:
            raise HTTPException(413, f"{s.max_total_bytes // (1024 * 1024)} Mo maximum pour l'ensemble des fichiers du dossier.")
        etat_modifiable(await run_in_threadpool(any_job, job_id))  # avant de lire les fichiers
        form = await request.form(max_files=s.max_files + 1)
        try:
            recus = []
            for f in form.getlist("fichiers"):
                if not hasattr(f, "filename"):  # champ texte du même nom : ignoré
                    continue
                if f.size is not None and f.size > s.max_upload_bytes:
                    raise HTTPException(413, f"« {f.filename} » : {s.max_upload_bytes // (1024 * 1024)} Mo maximum par fichier.")
                recus.append((f.filename or "", await f.read()))
        finally:
            await form.close()
        return await run_in_threadpool(ajouter_documents, job_id, user, recus, client_ip(request))

    @app.post("/api/admin/diagnostics/{job_id}/generer")
    def admin_generer(job_id: str, request: Request, user: str = Depends(admin_ecriture)):
        """Génère le rapport d'un dossier à compléter (ou en erreur) dans cette requête (jusqu'à ~5 min). Le traitement
        s'arrête au rapport prêt (A_VALIDER) : aucun e-mail ne part avant la validation d'un conseiller."""
        job = any_job(job_id)
        if job["statut"] not in ("A_COMPLETER", "ERREUR"):
            raise HTTPException(409, "Seuls les dossiers à compléter ou en erreur peuvent être générés.")
        if not (db.job_documents(job_id) or job["saisie_manuelle"] or job["resultat_ia"]):  # resultat_ia : lecture déjà faite
            raise HTTPException(409, "Ajoutez des documents ou saisissez des chiffres avant de générer le rapport.")
        db.update_job(job_id, erreur=None, erreur_publique=None, completed_at=None, elements_manquants=[], validation_requise=True)
        db.log_event(job_id, "EN_ATTENTE", 5, {"etape": "EN_ATTENTE", "progression": 5, "niveau": "", "t": now_iso(),
                                               "message": "Génération lancée par un conseiller"})
        db.audit(job_id, user, "generation", client_ip(request))
        if not db.claim(job_id):
            raise HTTPException(409, "Un traitement est déjà en cours pour ce dossier.")
        pipeline.process(job_id)
        return vue_detail(job_id)

    @app.post("/api/admin/diagnostics/{job_id}/valider-envoi")
    def admin_valider_envoi(job_id: str, request: Request, user: str = Depends(admin_ecriture)):
        """Valide le rapport d'un dossier « à valider » et l'envoie au client (VALIDE puis ENVOYE)."""
        job = any_job(job_id)
        if not a_valider(job):
            raise HTTPException(409, "Seuls les rapports en attente de validation peuvent être envoyés.")
        if not job["docx_path"]:
            raise HTTPException(409, "Le rapport n'existe plus : régénérez-le.")
        if chartes.est_ancien_client(job) and chartes.a_traiter(db.charte_de(job_id)):  # une décision humaine d'abord
            return JSONResponse(status_code=409, content={"code": "charte_a_traiter", "detail": MSG_CHARTE_A_TRAITER})
        if not db.prendre_validation(job_id):  # une validation simultanée a déjà pris le dossier
            raise HTTPException(409, "Ce rapport est déjà en cours de validation.")
        try:
            pipeline.valider_envoi(job_id, user)
        except Exception:  # noqa: BLE001 — le dossier est redevenu « à valider »
            log.exception("validation et envoi en échec pour le dossier %s", job_id)
            db.audit(job_id, user, "validation_envoi_echec", client_ip(request))
            raise HTTPException(502, "Impossible d'envoyer l'e-mail pour le moment : le rapport reste à valider.") from None
        db.audit(job_id, user, "validation_envoi", client_ip(request))
        return vue_detail(job_id)

    # ------------------------------------------------------------------ courriers d'honoraires établis (conseillers)
    def courrier_ou_404(charte_id: str) -> dict:
        entree = db.catalogue_entree(charte_id) if UUID.match(charte_id) else None
        if not entree:
            raise HTTPException(404, "Courrier inconnu.")
        return entree

    def vue_courrier(entree: dict, liees: list[dict], refs: dict[str, str]) -> dict:
        """Courrier du catalogue + les dossiers qui s'y rattachent (références publiques) et les réponses reçues (conservées après la
        purge du dossier : sa référence est alors absente). Pas de contenu de courrier dans les journaux : seulement ici, pour le cabinet."""
        propres = [lg for lg in liees if lg["catalogue_id"] == entree["id"]]

        def nom(lg: dict) -> str | None:
            return refs.get(lg.get("rapport_id") or "")

        cles = ("id", "reference", "numero", "raison_sociale", "attention", "objet", "type_courrier", "honoraire_actuel", "honoraire_2027",
                "formules", "date_effet", "date_reponse", "socle", "coupon", "alertes", "ncc", "email", "nom_fichier")
        return {**{k: entree.get(k) for k in cles},
                "dossiers": sorted(n for lg in propres if lg["statut"] == "CONFIRMEE" and (n := nom(lg))),
                "dossiers_suggeres": sorted(n for lg in propres if lg["statut"] == "SUGGEREE" and (n := nom(lg))),
                "reponses": [{"dossier": nom(lg), "code": lg["reponse"], "libelle": lg["reponse_libelle"], "le": lg["reponse_le"]}
                             for lg in propres if lg.get("reponse")]}

    def vues_courriers(entrees: list[dict]) -> list[dict]:
        liees = db.chartes_liees()
        refs = db.references_dossiers([lg["rapport_id"] for lg in liees if lg.get("rapport_id")])
        return [vue_courrier(e, liees, refs) for e in entrees]

    def rapports_a_refaire(ids: list[str]) -> None:
        """Le rattachement ou le courrier d'un dossier dont le rapport est déjà généré a changé : ce rapport (page 5) est périmé,
        le dossier repasse « à compléter / rapport à régénérer »."""
        for job_id in dict.fromkeys(ids):
            job = db.get_job(job_id)
            if job and a_valider(job):
                enregistrer_completion(job, {}, job["saisie_manuelle"], len(db.job_documents(job_id)), False)

    def relancer_rattachements(courriers_modifies: set[str] = frozenset()) -> int:
        """Après un import ou une modification d'e-mail/NCC : les dossiers d'anciens clients encore ouverts sont rapprochés des courriers ;
        ceux dont le rapport est prêt et qui changent (ou dont le courrier confirmé a été mis à jour) sont à régénérer."""
        modifies = chartes.rattacher_tous(db, db.list_jobs(limit=1000))
        mis_a_jour = [lg["rapport_id"] for lg in db.chartes_liees()
                      if lg.get("rapport_id") and lg["statut"] == "CONFIRMEE" and lg["catalogue_id"] in courriers_modifies]
        rapports_a_refaire(modifies + mis_a_jour)
        return len(modifies)

    @app.get("/api/admin/chartes")
    def admin_chartes(request: Request, user: str = Depends(admin_email)):
        db.audit(None, user, "consultation_chartes", client_ip(request))
        return {"chartes": vues_courriers(db.catalogue())}

    def importer_courriers(recus: list[tuple[str, bytes]], user: str, ip: str) -> dict:
        if not recus:
            raise HTTPException(422, "Ajoutez au moins un courrier (.docx) ou une archive .zip de courriers.")
        docx, ignores = chartes.deplier(recus)
        sains = []
        for nom, data in docx:  # contenu actif et antivirus, comme les autres dépôts
            try:
                antivirus.verifier(data, nom, ".docx", s.clamav_host, s.clamav_port, s.clamav_obligatoire)
                sains.append((nom, data))
            except antivirus.FichierRefuse as e:
                ignores.append({"nom": nom, "motif": str(e)})
        importes, refuses = chartes.importer(db, sb, sains)
        for i in importes:  # la référence seulement : ni montant ni contenu dans le journal
            db.audit(None, user, f"import_charte : {i['reference']} ({i['statut']})", ip)
        ids = {c["id"] for c in db.catalogue() if c["reference"] in {i["reference"] for i in importes if i["statut"] == "mis_a_jour"}}
        relancer_rattachements(ids)
        return {"importes": importes, "ignores": ignores + refuses}

    @app.post("/api/admin/chartes/import")
    async def admin_chartes_import(request: Request, user: str = Depends(admin_ecriture)):
        """Importe des courriers d'honoraires (multipart, champ « fichiers » : des .docx ou une archive .zip de .docx). Chaque courrier
        est lu, rangé dans le stockage et ajouté au catalogue (clé : sa référence ; un second import met le courrier à jour)."""
        try:
            declare = int(request.headers.get("content-length") or 0)
        except ValueError:
            declare = 0
        if declare > MAX_IMPORT_CHARTES + 512 * 1024:
            raise HTTPException(413, f"{MAX_IMPORT_CHARTES // (1024 * 1024)} Mo maximum par import.")
        form = await request.form(max_files=MAX_FICHIERS_IMPORT + 1)
        try:
            recus = []
            for f in form.getlist("fichiers"):
                if not hasattr(f, "filename"):  # champ texte du même nom : ignoré
                    continue
                if f.size is not None and f.size > MAX_IMPORT_CHARTES:
                    raise HTTPException(413, f"« {f.filename} » : {MAX_IMPORT_CHARTES // (1024 * 1024)} Mo maximum par import.")
                recus.append((f.filename or "", await f.read()))
        finally:
            await form.close()
        return await run_in_threadpool(importer_courriers, recus, user, client_ip(request))

    def valeur_ncc(brut) -> str | None:
        texte = chartes.normaliser_ncc(str(brut)) if brut is not None else None
        if texte is not None and not NCC_VALIDE.match(texte):
            raise HTTPException(422, "NCC invalide : 7 chiffres suivis d'une lettre (exemple : 1234567A).")
        return texte

    def valeur_email(brut) -> str | None:
        texte = str(brut).strip().lower() if brut is not None else ""
        if texte and (len(texte) > 200 or not EMAIL_RE.match(texte)):
            raise HTTPException(422, "Adresse e-mail invalide.")
        return texte or None

    @app.patch("/api/admin/chartes/{charte_id}")
    def admin_chartes_modifier(charte_id: str, payload: dict, request: Request, user: str = Depends(admin_ecriture)):
        """NCC et/ou e-mail du client sur le courrier : ils servent à retrouver le dossier (l'e-mail identique à celui de la session
        confirme le courrier tout seul). Les dossiers encore ouverts sont rapprochés de nouveau."""
        entree = courrier_ou_404(charte_id)
        valeurs = {}
        if "ncc" in payload:
            valeurs["ncc"] = valeur_ncc(payload["ncc"])
        if "email" in payload:
            valeurs["email"] = valeur_email(payload["email"])
        if not valeurs:
            raise HTTPException(422, "Rien à modifier : indiquez « ncc » et/ou « email ».")
        if any(entree.get(k) != v for k, v in valeurs.items()):
            entree = db.catalogue_modifier(charte_id, valeurs) or entree
            db.audit(None, user, f"modification_charte : {entree['reference']} ({', '.join(valeurs)})", client_ip(request))
            relancer_rattachements()
        return vues_courriers([entree])[0]

    @app.get("/api/admin/chartes/{charte_id}/fichier")
    def admin_chartes_fichier(charte_id: str, request: Request, user: str = Depends(admin_email)):
        entree = courrier_ou_404(charte_id)
        db.audit(None, user, f"telechargement_charte : {entree['reference']}", client_ip(request))
        return Response(sb.download("rapports", entree["fichier_path"]), media_type=chartes.DOCX_MIME,
                        headers={"Content-Disposition": disposition_telechargement(entree["nom_fichier"])})

    @app.get("/api/admin/diagnostics/{job_id}/charte/fichier")
    def admin_charte_fichier(job_id: str, request: Request, user: str = Depends(admin_email)):
        """Le courrier CONFIRMÉ du dossier (404 sinon : ni suggestion, ni « aucune »)."""
        job = any_job(job_id)
        ligne = db.charte_de(job_id) if chartes.est_ancien_client(job) else None
        entree = db.catalogue_entree(ligne["catalogue_id"]) if ligne and ligne["statut"] == "CONFIRMEE" and ligne["catalogue_id"] else None
        if not entree:
            raise HTTPException(404, "Aucun courrier confirmé pour ce dossier")
        db.audit(job_id, user, "telechargement_charte", client_ip(request))
        return Response(sb.download("rapports", entree["fichier_path"]), media_type=chartes.DOCX_MIME,
                        headers={"Content-Disposition": disposition_telechargement(entree["nom_fichier"])})

    @app.put("/api/admin/diagnostics/{job_id}/charte")
    def admin_charte(job_id: str, payload: dict, request: Request, user: str = Depends(admin_ecriture)):
        """Décision du collaborateur sur le courrier d'honoraires du dossier : {"action": "confirmer", "catalogue_id": …}, "aucune"
        ou "reinitialiser". Le rapport déjà généré ne reprend pas ce choix : le dossier repasse « à compléter / rapport à régénérer »."""
        job = any_job(job_id)
        if not chartes.est_ancien_client(job):
            raise HTTPException(409, "Ce dossier n'est pas celui d'un ancien client : il n'a pas de courrier d'honoraires.")
        etat_modifiable(job)
        action, avant = payload.get("action"), db.charte_de(job_id)
        if action == "confirmer":
            entree = courrier_ou_404(str(payload.get("catalogue_id") or ""))
            if avant and avant["statut"] == "CONFIRMEE" and avant["catalogue_id"] == entree["id"]:
                return vue_detail(job_id)
            chartes.confirmer(db, job, entree, user)
            trace = f"courrier {entree['reference']} confirmé"
        elif action == "aucune":
            if avant and avant["statut"] == "AUCUNE":
                return vue_detail(job_id)
            chartes.ecarter(db, job, user)
            trace = "courrier d'honoraires : aucun pour ce dossier"
        elif action == "reinitialiser":
            if avant is None:
                return vue_detail(job_id)
            chartes.reinitialiser(db, job)
            trace = "courrier d'honoraires réinitialisé"
        else:
            raise HTTPException(422, "Action inconnue : « confirmer », « aucune » ou « reinitialiser ».")
        rapports_a_refaire([job_id])
        db.audit(job_id, user, trace, client_ip(request))
        return vue_detail(job_id)

    # ------------------------------------------------------------------ onglet Satisfaction (conseillers)
    def reponses_filtrees(jour: str | None, offre: str | None, collaborateur: str | None, type_client: str | None) -> list[tuple[dict, dict | None]]:
        if jour and not DATE.match(jour):
            raise HTTPException(422, "Date invalide (AAAA-MM-JJ).")
        if offre and offre not in ("CGA", "CABINET"):
            raise HTTPException(422, "Offre inconnue (CGA ou CABINET).")
        if type_client and type_client not in TYPES_CLIENT:
            raise HTTPException(422, "Type de client inconnu.")
        if collaborateur and len(collaborateur) > 120:
            raise HTTPException(422, "Nom de collaborateur trop long.")
        lignes = [r for r in db.satisfaction_rows(jour, offre, collaborateur, type_client) if satisfaction.est_reponse(r)]
        rapports = db.rapports_pour_satisfaction([r["rapport_id"] for r in lignes if r.get("rapport_id")])  # absents si purgés
        return [(satisfaction.reponse(r, rapports.get(r.get("rapport_id"))), rapports.get(r.get("rapport_id"))) for r in lignes]

    @app.get("/api/admin/satisfaction")
    def admin_satisfaction(request: Request, jour: str | None = None, offre: str | None = None, collaborateur: str | None = None,
                           type_client: str | None = None, user: str = Depends(admin_email)):
        """Synthèse, réponses (avec le nom de l'entreprise : visible ici seulement) et alertes à rappeler sous 48 h."""
        paires = reponses_filtrees(jour, offre, collaborateur, type_client)
        db.audit(None, user, "consultation_satisfaction", client_ip(request))
        reps = [r for r, _ in paires]
        return {"synthese": satisfaction.synthese(reps), "reponses": reps,
                "alertes": [satisfaction.a_rappeler(r, rapport) for r, rapport in paires if r["alerte"]]}

    @app.get("/api/admin/satisfaction.csv")
    def admin_satisfaction_csv(request: Request, jour: str | None = None, offre: str | None = None, collaborateur: str | None = None,
                               type_client: str | None = None, user: str = Depends(admin_ecriture)):
        paires = reponses_filtrees(jour, offre, collaborateur, type_client)
        db.audit(None, user, "export_satisfaction", client_ip(request))
        cols = ["reference", "entreprise", "type_client", "offre", "jour", "cree_le", "note_globale", "note_recommandation", "points_forts",
                "points_forts_libre", "a_ameliorer", "a_ameliorer_libre", "attentes_2027", "accord_recontact", "alerte", "attentes_cabinet",
                "comptable_actuel", "manque_actuel", "souhaite_rdv", "cap_2027_categorie", "cap_2027_phrase", "collaborateur"]
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(cols)
        for r, _ in paires:
            ligne = {**r, "reference": r["ref"], "points_forts": ", ".join(r["points_forts"]), "a_ameliorer": ", ".join(r["a_ameliorer"]),
                     "attentes_cabinet": ", ".join(r["attentes_cabinet"]), "accord_recontact": int(r["accord_recontact"]),
                     "alerte": int(r["alerte"]), "souhaite_rdv": None if r["souhaite_rdv"] is None else int(r["souhaite_rdv"])}
            w.writerow([csv_sur(ligne[c]) for c in cols])
        name = f"satisfaction_{jour or 'tous'}.csv"
        return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})

    # ------------------------------------------------------------------ portefeuille JPO : fiche pré-remplie, case « Venu », KPI, offre 2027
    def pf_get(pid: str) -> dict:
        c = sb.select_one("portefeuille", {"id": f"eq.{pid}"}) if UUID.match(pid) else None
        if not c:
            raise HTTPException(404, "Client introuvable dans le portefeuille")
        return c

    def pf_tarifs() -> dict[str, dict]:
        return {t["code"]: t for t in sb.select("offre_tarifs", {"select": "*"})}

    def pf_vue(c: dict, tarifs: dict[str, dict]) -> dict:
        return {**c, "kpi": portefeuille.fiche_kpi(c), "offre_2027": portefeuille.offre_chiffree(c, tarifs),
                "honoraires_calcul": portefeuille.calcul_honoraires(c.get("honoraires"), (c.get("chiffres") or {}).get("ca"),
                                                                     c.get("honoraires_mensuels"))}

    def pf_invalide(e: portefeuille.Invalide) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": e.erreurs})

    @app.get("/api/admin/portefeuille")
    def admin_portefeuille(request: Request, user: str = Depends(admin_email)):
        """Tout le portefeuille, trié par nom : la liste de l'accueil et des conseillers (collaborateur : ses entreprises seulement)."""
        lignes = sb.select("portefeuille", {"select": "id,numero,raison_sociale,telephone,email_contact,ncc,collaborateur,notes_appel,"
                                            "comptes_apps,prestations,honoraires_mensuels,jour_prevu,venu,venu_le,venu_par,chiffres,offre,honoraires,effectif,maj_le",
                                            "order": "raison_sociale.asc"})
        if collab.est_collaborateur(user):
            miens = {a["portefeuille_id"]: a["statut"] for a in attributions_de(request.state.collaborateur["id"])}
            lignes = [{**c, "statut_checkup": miens[c["id"]]} for c in lignes if c["id"] in miens]
        db.audit(None, user, "portefeuille_liste", client_ip(request))
        for c in lignes:
            c["a_chiffres"] = bool((c.pop("chiffres", None) or {}).get("ca"))
        return {"clients": lignes, "tarifs": list(pf_tarifs().values()), "applications": portefeuille.NOMS_APPS,
                "descriptions_apps": portefeuille.DESC_APPS, "missions": portefeuille.missions_publiques(),
                "prestations": portefeuille.PRESTATIONS, "role": role_de(user), "super_admin": est_super_admin(user)}

    @app.get("/api/admin/portefeuille.csv")
    def admin_portefeuille_csv(request: Request, user: str = Depends(admin_ecriture)):
        """Plan de départ 2027 : ce que fait le cabinet, honoraires actuels, applications retenues et montant 2027."""
        tarifs = pf_tarifs()
        clients = sb.select("portefeuille", {"select": "*", "order": "raison_sociale.asc"})
        db.audit(None, user, "export_portefeuille", client_ip(request))
        cols = ["numero", "entreprise", "collaborateur", "venu", "ce_que_fait_le_cabinet", "honoraires_actuels", "applications_2027",
                "honoraires_base_2027", "total_2027", "a_completer", "note_collaboration", "perspectives_2027"]
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(cols)
        for c in clients:
            ligne = portefeuille.plan_ligne(c, tarifs)
            w.writerow([csv_sur(ligne[k]) for k in cols])
        return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="plan-2027-portefeuille.csv"'})

    @app.get("/api/admin/portefeuille/{pid}")
    def admin_portefeuille_detail(pid: str, request: Request, user: str = Depends(admin_email)):
        c = pf_get(pid)
        db.audit(None, user, f"portefeuille_consultation:{pid}", client_ip(request))
        return pf_vue(c, pf_tarifs())

    @app.patch("/api/admin/portefeuille/{pid}")
    def admin_portefeuille_maj(pid: str, payload: dict, request: Request, user: str = Depends(admin_ecriture)):
        """Compléter une fiche : champs absents inchangés ; chiffres, entretien et offre remplacés en bloc."""
        c = pf_get(pid)
        try:
            valeurs = portefeuille.valider(payload)
        except portefeuille.Invalide as e:
            return pf_invalide(e)
        if "raison_sociale" in valeurs:
            valeurs["cle"] = portefeuille.cle(valeurs["raison_sociale"])
            autre = sb.select_one("portefeuille", {"cle": f"eq.{valeurs['cle']}"})
            if autre and autre["id"] != pid:
                raise HTTPException(409, "Une autre fiche porte déjà ce nom")
        valeurs.update(maj_le=now_iso(), maj_par=user)
        c = sb.update("portefeuille", {"id": f"eq.{pid}"}, valeurs)[0]
        db.audit(None, user, f"portefeuille_maj:{pid}:" + ",".join(sorted(payload))[:80], client_ip(request))
        return pf_vue(c, pf_tarifs())

    @app.post("/api/admin/portefeuille/{pid}/venu")
    def admin_portefeuille_venu(pid: str, payload: dict, request: Request, user: str = Depends(admin_ecriture)):
        """Case « Venu » de l'accueil : {"venu": true|false}."""
        pf_get(pid)
        venu = payload.get("venu")
        if not isinstance(venu, bool):
            raise HTTPException(422, "venu : true ou false")
        c = sb.update("portefeuille", {"id": f"eq.{pid}"}, {"venu": venu, "venu_le": now_iso() if venu else None,
                                                             "venu_par": user if venu else None, "maj_le": now_iso(), "maj_par": user})[0]
        db.audit(None, user, f"portefeuille_venu:{pid}:{int(venu)}", client_ip(request))
        return {"ok": True, "venu": c["venu"], "venu_le": c["venu_le"]}

    @app.post("/api/admin/portefeuille")
    def admin_portefeuille_ajout(payload: dict, request: Request, user: str = Depends(admin_ecriture)):
        """Client absent de la liste (arrivé sans être inscrit) : nouvelle fiche."""
        try:
            valeurs = portefeuille.valider(payload)
        except portefeuille.Invalide as e:
            return pf_invalide(e)
        if not valeurs.get("raison_sociale"):
            return JSONResponse(status_code=422, content={"detail": ["raison_sociale : obligatoire"]})
        ligne = {**portefeuille.ligne_vide(valeurs["raison_sociale"]), **valeurs, "maj_le": now_iso(), "maj_par": user}
        if sb.select_one("portefeuille", {"cle": f"eq.{ligne['cle']}"}):
            raise HTTPException(409, "Ce client est déjà dans le portefeuille")
        c = sb.insert("portefeuille", ligne)[0]
        db.audit(None, user, f"portefeuille_ajout:{c['id']}", client_ip(request))
        return pf_vue(c, pf_tarifs())

    @app.post("/api/admin/portefeuille/import")
    def admin_portefeuille_import(payload: dict, request: Request, user: str = Depends(admin_ecriture)):
        """Import CSV du fichier de suivi : {"csv": "..."}. Crée les fiches absentes, complète les autres sans rien effacer."""
        texte = payload.get("csv")
        if not isinstance(texte, str) or not texte.strip() or len(texte) > 1_000_000:
            raise HTTPException(422, "csv : texte CSV attendu (1 Mo au plus)")
        try:
            lignes, erreurs = portefeuille.lire_import(texte)
        except portefeuille.Invalide as e:
            return pf_invalide(e)
        existants = {c["cle"]: c for c in sb.select("portefeuille", {"select": "id,cle,numero,telephone,email_contact,ncc,collaborateur,"
                                                                      "notes_appel,comptes_apps,venu,jour_prevu"})}
        nouveaux, maj, vus = [], 0, set()
        for ligne in lignes:
            if ligne["cle"] in vus:
                erreurs.append(f"{ligne['raison_sociale']} : en double dans le fichier, ligne ignorée")
                continue
            vus.add(ligne["cle"])
            if ex := existants.get(ligne["cle"]):
                if diff := portefeuille.fusion_import(ex, ligne):
                    if diff.get("venu"):
                        diff.update(venu_le=now_iso(), venu_par=user)
                    sb.update("portefeuille", {"id": f"eq.{ex['id']}"}, {**diff, "maj_le": now_iso(), "maj_par": user})
                    maj += 1
            else:
                n = {**portefeuille.ligne_vide(ligne["raison_sociale"]), **ligne, "maj_le": now_iso(), "maj_par": user}
                if n["venu"]:
                    n.update(venu_le=now_iso(), venu_par=user)
                nouveaux.append(n)
        for i in range(0, len(nouveaux), 200):
            sb.insert("portefeuille", nouveaux[i:i + 200])
        db.audit(None, user, f"portefeuille_import:{len(nouveaux)}+{maj}", client_ip(request))
        return {"crees": len(nouveaux), "mis_a_jour": maj, "erreurs": erreurs[:50], "nb_erreurs": len(erreurs)}

    @app.get("/api/admin/tarifs")
    def admin_tarifs(user: str = Depends(admin_email)):
        return {"tarifs": list(pf_tarifs().values())}

    @app.put("/api/admin/tarifs")
    def admin_tarifs_maj(payload: dict, request: Request, user: str = Depends(admin_ecriture)):
        """Prix mensuels 2027 des applications : {"comptaflow": 25000, "sellflow": null, ...} (null = à compléter)."""
        try:
            prix = portefeuille.valider_tarifs(payload)
        except portefeuille.Invalide as e:
            return pf_invalide(e)
        for code, p in prix.items():
            sb.update("offre_tarifs", {"code": f"eq.{code}"}, {"prix_mensuel": p, "maj_le": now_iso(), "maj_par": user})
        db.audit(None, user, "tarifs_maj:" + ",".join(sorted(prix)), client_ip(request))
        return {"tarifs": list(pf_tarifs().values())}

    # ------------------------------------------------------------------ analyse préalable : balance, grand livre ou états financiers
    # Le cabinet dépose les fichiers comptables d'un client avant sa venue ; le serveur en sort chiffres, impôts (estimé, comptabilisé,
    # payé, reste dû), FNE, risques et plan pas à pas (analyse_prealable.py). Les fichiers ne sont pas conservés, seul le résultat l'est.
    ANALYSE_NON_ENREGISTREE = ("L'analyse n'a pas pu être enregistrée : la table des analyses n'existe pas encore dans Supabase "
                               "(migration 20261217120000_analyses_prealables.sql à appliquer).")

    async def recus_analyse(request: Request) -> list[tuple[str, bytes]]:
        try:
            declare = int(request.headers.get("content-length") or 0)
        except ValueError:
            declare = 0
        if declare > s.max_total_bytes + 512 * 1024:
            raise HTTPException(413, f"{s.max_total_bytes // (1024 * 1024)} Mo maximum pour l'ensemble des fichiers.")
        form = await request.form(max_files=s.max_files + 1)
        try:
            recus = []
            for f in form.getlist("fichiers"):
                if not hasattr(f, "filename"):
                    continue
                if f.size is not None and f.size > s.max_upload_bytes:
                    raise HTTPException(413, f"« {f.filename} » : {s.max_upload_bytes // (1024 * 1024)} Mo maximum par fichier.")
                recus.append((f.filename or "", await f.read()))
        finally:
            await form.close()
        return recus

    def lire_analyse(recus: list[tuple[str, bytes]], contexte: dict) -> tuple[dict, list[dict]]:
        if not recus:
            raise HTTPException(422, "Ajoutez la balance, le grand livre ou les états financiers du client.")
        if len(recus) > s.max_files:
            raise HTTPException(422, f"{s.max_files} fichiers au plus.")
        if sum(len(d) for _, d in recus) > s.max_total_bytes:
            raise HTTPException(413, f"{s.max_total_bytes // (1024 * 1024)} Mo maximum pour l'ensemble des fichiers.")
        fichiers = []
        for brut, data in recus:
            nom = re.sub(r"[\x00-\x1f\x7f/\\]", " ", brut).strip()[:200]
            ext = "." + nom.rsplit(".", 1)[-1].lower() if "." in nom else ""
            if ext not in ALLOWED_EXT:
                raise HTTPException(422, f"Format non accepté pour « {nom or '?'} » (CSV, XLSX ou PDF).")
            if not data:
                raise HTTPException(422, f"« {nom} » est vide.")
            try:
                sniff_kind(data[:4096], ext)
                antivirus.verifier(data, nom, ext, s.clamav_host, s.clamav_port, s.clamav_obligatoire)
            except (ReaderError, antivirus.FichierRefuse) as e:
                raise HTTPException(422, f"« {nom} » : {e}") from e
            fichiers.append((nom, ext, data))
        with tempfile.TemporaryDirectory(prefix="analyse-") as tmp:
            chemins = []
            for i, (nom, ext, data) in enumerate(fichiers):
                chemin = Path(tmp) / f"{i}{ext}"
                chemin.write_bytes(data)
                chemins.append((nom, chemin))
            try:
                base = analyse_prealable.analyser(chemins, contexte)
            except analyse_prealable.AnalyseImpossible as e:
                raise HTTPException(422, str(e)) from e
        return base, [{"nom": n, "taille": len(d)} for n, _, d in fichiers]

    def contexte_client(c: dict) -> dict:
        regime = (c.get("regime_fiscal") or "").upper().replace(" ", "_").replace("É", "E")
        regime = next((r for r in ("TEE", "RME", "REEL_SIMPLIFIE", "REEL_NORMAL") if r in regime), None)
        return {"regime": regime, "effectif": c.get("effectif") or 0}

    def analyse_vue(ligne: dict | None, enregistre: bool = True) -> dict:
        if not ligne:
            return {"analyse": None}
        return {"analyse": {**analyse_prealable.vue(ligne["resultat"], ligne.get("saisies") or {}), "id": ligne.get("id"),
                            "fichiers": ligne.get("fichiers") or [], "cree_le": ligne.get("cree_le"), "cree_par": ligne.get("cree_par"),
                            "maj_le": ligne.get("maj_le"), "enregistre": enregistre}}

    def analyses_client(pid: str) -> list[dict]:
        """Dernière analyse de chaque exercice du client, la plus récente d'abord."""
        lignes = sb.select("analyses_prealables", {"portefeuille_id": f"eq.{pid}", "order": "cree_le.desc", "limit": "60"})
        vus, out = set(), []
        for x in lignes:
            if (x.get("exercice") or "") not in vus:
                vus.add(x.get("exercice") or "")
                out.append(x)
        return out

    def derniere_analyse(pid: str, exercice: str | None = None, lignes: list[dict] | None = None) -> dict | None:
        lignes = analyses_client(pid) if lignes is None else lignes
        if exercice is not None:
            return next((x for x in lignes if (x.get("exercice") or "") == exercice), None)
        return lignes[0] if lignes else None

    def analyse_avec_exercices(pid: str, exercice: str | None) -> dict:
        lignes = analyses_client(pid)
        out = analyse_vue(derniere_analyse(pid, exercice, lignes))
        out["exercices"] = [{"exercice": x.get("exercice"), "cree_le": x.get("cree_le")} for x in lignes]
        return out

    @app.post("/api/admin/analyse")
    async def admin_analyse_essai(request: Request, user: str = Depends(admin_ecriture)):
        """Analyse sans fiche client (rien n'est enregistré) : utile avant l'import du portefeuille."""
        recus = await recus_analyse(request)
        base, fichiers = await run_in_threadpool(lire_analyse, recus, {})
        await run_in_threadpool(db.audit, None, user, "analyse_prealable_essai", client_ip(request))
        return analyse_vue({"resultat": base, "fichiers": fichiers, "cree_le": now_iso(), "cree_par": user}, enregistre=False)

    @app.post("/api/admin/analyse/vue")
    def admin_analyse_recalcul(payload: dict, user: str = Depends(admin_email)):
        """Recalcul d'une analyse d'essai avec les saisies du conseiller : {"base": {...}, "saisies": {...}}."""
        base = payload.get("base")
        try:
            saisies = analyse_prealable.valider_saisies(payload.get("saisies") or {})
            if not isinstance(base, dict) or base.get("version") != analyse_prealable.VERSION:
                raise ValueError("base : analyse attendue")
            return analyse_vue({"resultat": base, "saisies": saisies}, enregistre=False)
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            raise HTTPException(422, f"Analyse illisible : {e}") from e

    @app.get("/api/admin/portefeuille/{pid}/analyse")
    def admin_analyse(pid: str, request: Request, exercice: str | None = None, user: str = Depends(admin_email)):
        """Dernière analyse du client, ou celle d'un exercice (?exercice=2024), avec la liste des exercices analysés."""
        pf_get(pid)
        try:
            out = analyse_avec_exercices(pid, exercice)
        except SupabaseError:
            out = {"analyse": None, "avertissement": ANALYSE_NON_ENREGISTREE}
        db.audit(None, user, f"analyse_prealable_consultation:{pid}", client_ip(request))
        return out

    @app.post("/api/admin/portefeuille/{pid}/analyse")
    async def admin_analyse_depot(pid: str, request: Request, user: str = Depends(admin_ecriture)):
        """Dépôt de la balance, du grand livre ou des états financiers du client (multipart, champ « fichiers »). Les montants
        déclarés et le suivi des étapes saisis sur l'analyse précédente sont repris."""
        c = await run_in_threadpool(pf_get, pid)
        recus = await recus_analyse(request)
        base, fichiers = await run_in_threadpool(lire_analyse, recus, contexte_client(c))

        def enregistrer() -> dict:
            ligne = {"portefeuille_id": pid, "exercice": str(base["exercice"]["annee"] or "")[:20] or None, "fichiers": fichiers,
                     "resultat": base, "saisies": {}, "cree_par": user, "maj_par": user}
            try:
                avant = derniere_analyse(pid, ligne["exercice"] or "")  # déclaré et suivi repris du même exercice seulement
                ligne["saisies"] = (avant or {}).get("saisies") or {}
                sb.insert("analyses_prealables", ligne)
                out = analyse_avec_exercices(pid, ligne["exercice"] or "")
            except SupabaseError:
                # Table absente tant que la migration 20261217120000 n'est pas appliquée : l'analyse s'affiche quand même.
                out = analyse_vue({**ligne, "cree_le": now_iso()}, enregistre=False)
                out["avertissement"] = ANALYSE_NON_ENREGISTREE
            db.audit(None, user, f"analyse_prealable:{pid}", client_ip(request))
            return out
        return await run_in_threadpool(enregistrer)

    @app.patch("/api/admin/portefeuille/{pid}/analyse")
    def admin_analyse_saisies(pid: str, payload: dict, request: Request, exercice: str | None = None, user: str = Depends(admin_ecriture)):
        """Saisies du conseiller sur la dernière analyse : {declare: {tva: 1200000, ...}, suivi: {echeancier: "fait"}, fne_ca, ventes_exonerees, note}."""
        pf_get(pid)
        try:
            saisies = analyse_prealable.valider_saisies(payload)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        ligne = derniere_analyse(pid, exercice)
        if not ligne:
            raise HTTPException(404, "Aucune analyse pour ce client : déposez d'abord sa balance ou son grand livre.")
        sb.update("analyses_prealables", {"id": f"eq.{ligne['id']}"},
                  {"saisies": analyse_prealable.fusion_saisies(ligne.get("saisies") or {}, saisies), "maj_le": now_iso(), "maj_par": user})
        db.audit(None, user, f"analyse_prealable_saisies:{pid}:" + ",".join(sorted(payload))[:60], client_ip(request))
        return analyse_avec_exercices(pid, ligne.get("exercice") or "")

    @app.get("/api/admin/portefeuille/{pid}/fiche-description")
    def admin_fiche_description(pid: str, request: Request, user: str = Depends(admin_email)):
        """Fiche de description du check-up (à imprimer, jointe à la fiche honoraires) : situation du client année par année,
        impôts, risques, plan et applications utiles, à partir des analyses de sa balance. ca_reference : chiffre d'affaires du
        dernier exercice analysé, base de l'honoraire 2027."""
        c = pf_get(pid)
        try:
            lignes = analyses_client(pid)
        except SupabaseError:
            lignes = []
        db.audit(None, user, f"fiche_description:{pid}", client_ip(request))
        return analyse_prealable.fiche_description(c, lignes, pf_tarifs())

    # ------------------------------------------------------------------ Parcours JPO : collaborateurs du cabinet et leur portefeuille
    # Le super admin crée les collaborateurs (collaborateurs.html) et leur attribue des entreprises ; chaque collaborateur se
    # connecte (espace-collaborateur.html) et ne voit que les siennes. Rien ici ne touche la route standard : un collaborateur
    # n'ouvre, dans /api/admin, que les routes de la page client de ses entreprises (admin_email -> acces_collaborateur).
    def empreinte_collab(c: dict) -> str:
        """Liée à l'empreinte du mot de passe et à jeton_version : nouveau mot de passe, désactivation ou ADMIN_TOKEN_VERSION
        changé = sessions fermées."""
        return account_fingerprint(s.secret_key, f"{c['mot_de_passe']}|{c['jeton_version']}", s.admin_token_version)

    def collaborateur_session(request: Request) -> dict | None:
        """Collaborateur connecté (cookie HttpOnly ck_collab), compte actif ; None sinon."""
        if request.headers.get("authorization") is not None:
            return None
        jeton = request.cookies.get(collab.COOKIE, "")
        if not jeton:
            return None
        if request.method != "GET" and request.headers.get("x-checkup") != "1":
            raise HTTPException(403, "Requête refusée (en-tête de sécurité absent)")
        cid, _, fp = (verify_token(s.secret_key, jeton, collab.JETON) or "").rpartition(":")
        if not UUID.match(cid):
            return None
        c = sb.select_one("collaborateurs_jpo", {"id": f"eq.{cid}", "select": "id,identifiant,nom,actif,mot_de_passe,jeton_version"})
        if not c or not c["actif"] or not hmac.compare_digest(fp, empreinte_collab(c)):
            return None
        return c

    def attributions_de(cid: str) -> list[dict]:
        return sb.select("portefeuille_attributions", {"select": "*", "collaborateur_id": f"eq.{cid}"})

    def acces_collaborateur(request: Request) -> str | None:
        route = request.scope.get("route")
        ouverte, pid = collab.acces_route(request.method, getattr(route, "path", ""), request.path_params)
        if not ouverte or not (c := collaborateur_session(request)):
            return None
        if pid:
            a = sb.select_one("portefeuille_attributions", {"portefeuille_id": f"eq.{pid}", "collaborateur_id": f"eq.{c['id']}"})
            if not a:
                raise HTTPException(403, "Cette entreprise n'est pas dans votre portefeuille : demandez-la au super admin ou prenez-la "
                                         "depuis votre espace si elle est libre.")
            if a["statut"] == "a_faire" and request.method != "GET":  # première saisie : le check-up est commencé
                sb.update("portefeuille_attributions", {"portefeuille_id": f"eq.{pid}"},
                          {"statut": "en_cours", "commence_le": now_iso(), "maj_le": now_iso()})
        request.state.collaborateur = c
        return collab.acteur(c["identifiant"])

    def role_de(user: str) -> str:
        return "collaborateur" if collab.est_collaborateur(user) else s.admin_accounts[user]["role"]

    def est_super_admin(user: str) -> bool:
        if collab.est_collaborateur(user) or s.admin_accounts.get(user, {}).get("role") != "conseiller":
            return False
        return not s.jpo_super_admins or user in s.jpo_super_admins

    def super_admin(user: str = Depends(admin_ecriture)) -> str:
        if not est_super_admin(user):
            raise HTTPException(403, "Réservé au super admin du Parcours JPO")
        return user

    def collaborateur_connecte(request: Request) -> dict:
        c = collaborateur_session(request)
        if not c:
            raise HTTPException(401, "Connectez-vous à votre espace collaborateur", headers={"WWW-Authenticate": "Bearer"})
        return c

    def collab_ou_404(cid: str) -> dict:
        c = sb.select_one("collaborateurs_jpo", {"id": f"eq.{cid}", "select": "id,identifiant,nom,actif,jeton_version"}) \
            if UUID.match(cid) else None
        if not c:
            raise HTTPException(404, "Collaborateur introuvable")
        return c

    def collab_invalide(e: collab.Invalide) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": [str(e)]})

    PF_RESUME = "id,numero,raison_sociale,telephone,ncc,secteur,collaborateur,jour_prevu,venu,effectif"

    def vue_super_admin() -> dict:
        collabs = sb.select("collaborateurs_jpo", {"select": collab.COLONNES, "order": "nom.asc"})
        attribs = sb.select("portefeuille_attributions", {"select": "*"})
        noms = {c["id"]: c["nom"] for c in collabs}
        par_client = {a["portefeuille_id"]: a for a in attribs}
        clients = []
        for cl in sb.select("portefeuille", {"select": PF_RESUME, "order": "raison_sociale.asc"}):
            a = par_client.get(cl["id"])
            clients.append({**cl, "attribution": {"collaborateur_id": a["collaborateur_id"], "collaborateur": noms.get(a["collaborateur_id"]),
                                                  "statut": a["statut"], "termine_le": a.get("termine_le")} if a else None})
        return {"collaborateurs": [collab.vue_collaborateur(c, attribs) for c in collabs], "clients": clients,
                "mot_de_passe_min": collab.MOT_DE_PASSE_MIN}

    @app.get("/api/admin/jpo/collaborateurs")
    def jpo_collaborateurs(request: Request, user: str = Depends(super_admin)):
        """Super admin : collaborateurs, avancement, et portefeuille avec l'attribution de chaque entreprise."""
        out = vue_super_admin()
        db.audit(None, user, "jpo_collaborateurs_liste", client_ip(request))
        return out

    @app.get("/api/admin/jpo/mot-de-passe")
    def jpo_mot_de_passe(user: str = Depends(super_admin)):
        """Proposition de mot de passe solide (rien n'est enregistré)."""
        return {"mot_de_passe": collab.mot_de_passe_genere()}

    @app.post("/api/admin/jpo/collaborateurs")
    def jpo_collaborateur_creer(payload: dict, request: Request, user: str = Depends(super_admin)):
        """{identifiant, nom, mot_de_passe, noms_portefeuille?} : le mot de passe est haché aussitôt, jamais renvoyé."""
        try:
            ligne = collab.valider_creation(payload)
        except collab.Invalide as e:
            return collab_invalide(e)
        if sb.select_one("collaborateurs_jpo", {"identifiant": f"eq.{ligne['identifiant']}", "select": "id"}):
            raise HTTPException(409, "Cet identifiant est déjà pris")
        c = sb.insert("collaborateurs_jpo", {**ligne, "cree_par": user, "maj_par": user})[0]
        db.audit(None, user, f"jpo_collaborateur_creation:{c['id']}", client_ip(request))
        return collab.vue_collaborateur(c, [])

    @app.patch("/api/admin/jpo/collaborateurs/{cid}")
    def jpo_collaborateur_modifier(cid: str, payload: dict, request: Request, user: str = Depends(super_admin)):
        """{nom?, noms_portefeuille?, actif?, mot_de_passe?} : nouveau mot de passe ou désactivation ferment ses sessions."""
        c = collab_ou_404(cid)
        try:
            valeurs = collab.valider_modification(payload, c["jeton_version"])
        except collab.Invalide as e:
            return collab_invalide(e)
        c = sb.update("collaborateurs_jpo", {"id": f"eq.{cid}"}, {**valeurs, "maj_le": now_iso(), "maj_par": user})[0]
        db.audit(None, user, f"jpo_collaborateur_maj:{cid}:" + ",".join(sorted(payload))[:60], client_ip(request))
        return collab.vue_collaborateur(c, attributions_de(cid))

    @app.delete("/api/admin/jpo/collaborateurs/{cid}")
    def jpo_collaborateur_supprimer(cid: str, request: Request, user: str = Depends(super_admin)):
        """Supprime le compte ; ses entreprises redeviennent libres (les fiches et analyses saisies restent sur chaque client)."""
        collab_ou_404(cid)
        liberees = len(attributions_de(cid))
        sb.delete("portefeuille_attributions", {"collaborateur_id": f"eq.{cid}"})
        sb.delete("collaborateurs_jpo", {"id": f"eq.{cid}"})
        db.audit(None, user, f"jpo_collaborateur_suppression:{cid}", client_ip(request))
        return {"ok": True, "entreprises_liberees": liberees}

    @app.post("/api/admin/jpo/attributions")
    def jpo_attribuer(payload: dict, request: Request, user: str = Depends(super_admin)):
        """{portefeuille_ids: [...], collaborateur_id: "..." | null} : attribue (ou réattribue) les entreprises à ce collaborateur ;
        null les rend libres. Le statut d'une entreprise déjà commencée est gardé quand elle change de collaborateur."""
        try:
            ids = collab.ids_entreprises(payload.get("portefeuille_ids"))
        except collab.Invalide as e:
            return collab_invalide(e)
        cid = payload.get("collaborateur_id")
        existants = {c["id"] for c in sb.select("portefeuille", {"select": "id", "id": f"in.({','.join(ids)})"})}
        if inconnus := [x for x in ids if x not in existants]:
            raise HTTPException(404, f"{len(inconnus)} entreprise(s) introuvable(s) dans le portefeuille")
        if cid is None:
            sb.delete("portefeuille_attributions", {"portefeuille_id": f"in.({','.join(ids)})"})
            db.audit(None, user, f"jpo_attributions_retrait:{len(ids)}", client_ip(request))
            return vue_super_admin()
        c = collab_ou_404(str(cid))
        if not c["actif"]:
            raise HTTPException(409, "Ce collaborateur est désactivé : réactivez-le avant de lui attribuer des entreprises")
        deja = {a["portefeuille_id"]: a for a in sb.select("portefeuille_attributions", {"select": "*", "portefeuille_id": f"in.({','.join(ids)})"})}
        nouveaux = []
        for pid in ids:
            if pid in deja:
                if deja[pid]["collaborateur_id"] != c["id"]:
                    sb.update("portefeuille_attributions", {"portefeuille_id": f"eq.{pid}"},
                              {"collaborateur_id": c["id"], "attribue_le": now_iso(), "attribue_par": user, "maj_le": now_iso()})
            else:
                nouveaux.append({"portefeuille_id": pid, "collaborateur_id": c["id"], "attribue_par": user})
        if nouveaux:
            sb.insert("portefeuille_attributions", nouveaux)
        db.audit(None, user, f"jpo_attributions:{c['id']}:{len(ids)}", client_ip(request))
        return vue_super_admin()

    @app.post("/api/admin/jpo/attributions/pre-remplir")
    def jpo_pre_remplir(request: Request, user: str = Depends(super_admin)):
        """Attribue chaque entreprise libre au collaborateur dont le nom est écrit dans sa colonne « collaborateur » du portefeuille
        (nom du compte ou un de ses « noms dans le portefeuille »). Les entreprises déjà attribuées ne bougent pas."""
        attribuees = {a["portefeuille_id"] for a in sb.select("portefeuille_attributions", {"select": "portefeuille_id"})}
        collabs = sb.select("collaborateurs_jpo", {"select": "id,nom,noms_portefeuille,actif"})
        clients = sb.select("portefeuille", {"select": "id,collaborateur"})
        paires = collab.correspondances(clients, collabs, attribuees)
        if paires:
            sb.insert("portefeuille_attributions", [{"portefeuille_id": p, "collaborateur_id": c, "attribue_par": user} for p, c in paires.items()])
        db.audit(None, user, f"jpo_attributions_pre_remplies:{len(paires)}", client_ip(request))
        return {**vue_super_admin(), "pre_remplies": len(paires)}

    # ---- connexion et espace du collaborateur (cookie distinct de celui des conseillers)
    @app.post("/api/admin/jpo/connexion")
    def jpo_connexion(request: Request, payload: dict):
        ip = client_ip(request)
        identifiant = str(payload.get("identifiant") or "").strip().lower()[:120]
        if not tentative(f"login-ip:{ip}", 10, 900) or not tentative(f"jpo-login:{identifiant}", 5, 900):
            db.audit(None, collab.acteur(identifiant or "?"), "login_bloque", ip)
            raise HTTPException(429, "Trop de tentatives : réessayez dans 15 minutes.")
        mot_de_passe = str(payload.get("mot_de_passe") or "")
        c = sb.select_one("collaborateurs_jpo", {"identifiant": f"eq.{identifiant}", "select": "id,identifiant,nom,actif,mot_de_passe,jeton_version"}) \
            if collab.IDENTIFIANT.match(identifiant) else None
        if c and c["actif"]:
            ok = verify_password(mot_de_passe, c["mot_de_passe"])
        else:
            dummy_password_check(mot_de_passe)  # même temps de réponse : pas d'indice sur l'existence du compte
            ok = False
        if not ok:
            db.audit(None, collab.acteur(identifiant or "?"), "login_echec", ip)
            raise HTTPException(401, "Identifiant ou mot de passe incorrect")
        sb.update("collaborateurs_jpo", {"id": f"eq.{c['id']}"}, {"derniere_connexion": now_iso()})
        db.audit(None, collab.acteur(c["identifiant"]), "login", ip)
        jeton = sign_token(s.secret_key, collab.JETON, f"{c['id']}:{empreinte_collab(c)}", s.jpo_collab_ttl)
        resp = JSONResponse({"ok": True, "nom": c["nom"], "identifiant": c["identifiant"], "expire_dans_s": s.jpo_collab_ttl})
        resp.set_cookie(collab.COOKIE, jeton, max_age=s.jpo_collab_ttl, path="/api/admin", httponly=True, secure=s.on_vercel, samesite="strict")
        return resp

    @app.post("/api/admin/jpo/deconnexion")
    def jpo_deconnexion():
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(collab.COOKIE, path="/api/admin", httponly=True, secure=s.on_vercel, samesite="strict")
        return resp

    def vue_espace(c: dict) -> dict:
        attribs = attributions_de(c["id"])
        toutes = {a["portefeuille_id"] for a in sb.select("portefeuille_attributions", {"select": "portefeuille_id"})}
        clients = {cl["id"]: cl for cl in sb.select("portefeuille", {"select": PF_RESUME, "order": "raison_sociale.asc"})}
        mes = [{**clients[a["portefeuille_id"]], "statut": a["statut"], "attribue_par_moi": a.get("attribue_par") == collab.acteur(c["identifiant"]),
                "commence_le": a.get("commence_le"), "termine_le": a.get("termine_le")} for a in attribs if a["portefeuille_id"] in clients]
        ordre = {k: i for i, k in enumerate(("en_cours", "a_faire", "termine"))}
        mes.sort(key=lambda x: (ordre[x["statut"]], x.get("jour_prevu") or "9999", x["raison_sociale"]))
        libres = [{k: cl[k] for k in ("id", "raison_sociale", "collaborateur", "jour_prevu", "venu")} for pid, cl in clients.items() if pid not in toutes]
        return {"collaborateur": {"nom": c["nom"], "identifiant": c["identifiant"]}, "entreprises": mes, "libres": libres,
                "compte": {k: sum(1 for x in mes if x["statut"] == k) for k in collab.STATUTS}}

    @app.get("/api/admin/jpo/espace")
    def jpo_espace(c: dict = Depends(collaborateur_connecte)):
        """Espace du collaborateur : ses entreprises (en cours, à faire, terminées) et les entreprises encore libres."""
        return vue_espace(c)

    @app.post("/api/admin/jpo/espace/prendre")
    def jpo_prendre(payload: dict, request: Request, c: dict = Depends(collaborateur_connecte)):
        """{portefeuille_id} : le collaborateur prend une entreprise libre (refus si un autre l'a déjà)."""
        pid = str(payload.get("portefeuille_id") or "")
        pf_get(pid)
        if sb.select_one("portefeuille_attributions", {"portefeuille_id": f"eq.{pid}", "select": "collaborateur_id"}):
            raise HTTPException(409, "Cette entreprise vient d'être attribuée à un autre collaborateur")
        try:
            sb.insert("portefeuille_attributions", {"portefeuille_id": pid, "collaborateur_id": c["id"], "attribue_par": collab.acteur(c["identifiant"])})
        except SupabaseError as e:
            if e.status == 409:
                raise HTTPException(409, "Cette entreprise vient d'être attribuée à un autre collaborateur") from e
            raise
        db.audit(None, collab.acteur(c["identifiant"]), f"jpo_prise:{pid}", client_ip(request))
        return vue_espace(c)

    @app.post("/api/admin/jpo/espace/{pid}/statut")
    def jpo_statut(pid: str, payload: dict, request: Request, c: dict = Depends(collaborateur_connecte)):
        """{statut: a_faire | en_cours | termine} sur une de ses entreprises (« termine » : il passe à la suivante)."""
        statut = payload.get("statut")
        if statut not in collab.STATUTS:
            raise HTTPException(422, "statut : a_faire, en_cours ou termine")
        a = sb.select_one("portefeuille_attributions", {"portefeuille_id": f"eq.{pid}", "collaborateur_id": f"eq.{c['id']}"}) \
            if UUID.match(pid) else None
        if not a:
            raise HTTPException(404, "Cette entreprise n'est pas dans votre portefeuille")
        v = {"statut": statut, "maj_le": now_iso(), "termine_le": now_iso() if statut == "termine" else None}
        if statut != "a_faire" and not a.get("commence_le"):
            v["commence_le"] = now_iso()
        sb.update("portefeuille_attributions", {"portefeuille_id": f"eq.{pid}"}, v)
        db.audit(None, collab.acteur(c["identifiant"]), f"jpo_statut:{pid}:{statut}", client_ip(request))
        return vue_espace(c)

    @app.post("/api/admin/jpo/espace/{pid}/rendre")
    def jpo_rendre(pid: str, request: Request, c: dict = Depends(collaborateur_connecte)):
        """Rend libre une entreprise qu'il avait prise lui-même (celles du super admin restent : le super admin les retire)."""
        a = sb.select_one("portefeuille_attributions", {"portefeuille_id": f"eq.{pid}", "collaborateur_id": f"eq.{c['id']}"}) \
            if UUID.match(pid) else None
        if not a:
            raise HTTPException(404, "Cette entreprise n'est pas dans votre portefeuille")
        if a.get("attribue_par") != collab.acteur(c["identifiant"]):
            raise HTTPException(403, "Entreprise attribuée par le super admin : demandez-lui de la retirer")
        sb.delete("portefeuille_attributions", {"portefeuille_id": f"eq.{pid}"})
        db.audit(None, collab.acteur(c["identifiant"]), f"jpo_rendue:{pid}", client_ip(request))
        return vue_espace(c)

    # ------------------------------------------------------------------ front statique en local (sur Vercel : servi par le CDN)
    if s.front_dir and not s.on_vercel:
        app.mount("/", StaticFiles(directory=s.front_dir, html=True), name="front")
    return app
