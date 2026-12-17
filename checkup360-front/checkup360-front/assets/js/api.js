/*!
 * api.js — toute la communication avec la backend Check-up 360 passe par ce fichier.
 * Mode démo : window.CHECKUP_CONFIG.mock = true (aucun appel réseau, données fictives).
 * Mode réel : mock = false et apiBase pointe vers FastAPI (ex. "/api").
 * Les routes attendues sont décrites dans README.md (section « Contrat API »).
 */
(function () {
  'use strict';
  var cfg = Object.assign({ apiBase: '/api', mock: true, mockCode: '482913' }, window.CHECKUP_CONFIG || {});
  var HONORAIRE_ACTUEL_MAX = 100000000000; /* borne du montant de `honoraire_actuel` (formulaire-k.js, backend/app/schemas.py) */
  var CA_EXACT_MAX = 10000000000000; /* borne du champ `ca_exact` (formulaire-k.js, backend/app/schemas.py) */

  var store = {
    get: function (k) { try { return JSON.parse(localStorage.getItem(k)); } catch (e) { return null; } },
    set: function (k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} },
    del: function (k) { try { localStorage.removeItem(k); } catch (e) {} }
  };
  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  /* Session conseiller : le jeton est dans un cookie HttpOnly posé par le serveur (illisible ici). On ne garde, pour
     l'affichage, qu'un indicateur « connecté » et le rôle, en sessionStorage (effacés à la fermeture de l'onglet). */
  var adminStore = {
    get: function (k) { try { return JSON.parse(sessionStorage.getItem(k)); } catch (e) { return null; } },
    set: function (k, v) { try { sessionStorage.setItem(k, JSON.stringify(v)); } catch (e) {} },
    del: function (k) { try { sessionStorage.removeItem(k); localStorage.removeItem(k); } catch (e) {} }
  };
  try { localStorage.removeItem('ck_admin_token'); sessionStorage.removeItem('ck_admin_token'); } catch (e) {} /* anciens emplacements */
  function adminToken() { return cfg.mock ? adminStore.get('ck_admin_token') : null; }

  /* ---------- Supabase : comptes visiteurs (code à 6 chiffres par e-mail) et dépôt des fichiers ---------- */
  var sb = (!cfg.mock && window.supabase && cfg.supabaseUrl && cfg.supabaseKey)
    ? window.supabase.createClient(cfg.supabaseUrl, cfg.supabaseKey, { auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: true } })
    : null;
  var sessionListeners = [];
  if (sb) {
    sb.auth.onAuthStateChange(function (event, session) {
      if (session && session.user) {
        var known = store.get('ck_session');
        store.set('ck_session', { email: session.user.email });
        if (!known || known.email !== session.user.email) sessionListeners.forEach(function (cb) { try { cb({ email: session.user.email }); } catch (e) {} });
      } else if (event === 'SIGNED_OUT') {
        store.del('ck_session');
      }
    });
  }
  /* Jeton de session à jour (supabase-js le renouvelle avant expiration) */
  function token() {
    if (cfg.mock) { var s = store.get('ck_session'); return Promise.resolve(s && s.token); }
    if (!sb) return Promise.resolve(null);
    return sb.auth.getSession().then(function (r) { return r.data && r.data.session ? r.data.session.access_token : null; });
  }

  /* Messages d'erreur Supabase en français */
  function frError(error, fallback) {
    var m = String((error && error.message) || '');
    var st = (error && error.status) || 0;
    var out = fallback || 'Une erreur est survenue. Réessayez dans un instant.';
    if (st === 429 || /rate limit|security purposes|too many/i.test(m)) { out = 'Trop de demandes. Patientez une minute avant de redemander un code.'; st = 429; }
    else if (/expired|invalid/i.test(m) && /token|otp|code/i.test(m)) { out = 'Code incorrect ou expiré.'; st = 401; }
    else if (/email.*invalid|invalid.*email|unable to validate email/i.test(m)) { out = 'Adresse e-mail invalide.'; st = 422; }
    else if (/signups not allowed/i.test(m)) out = 'Les inscriptions sont fermées pour le moment.';
    else if (/payload too large|exceeded the maximum allowed size|too large/i.test(m)) { out = 'Fichier trop lourd : 20 Mo maximum.'; st = 413; }
    else if (/mime type|not supported/i.test(m)) { out = 'Format de fichier non accepté (CSV, XLSX ou PDF).'; st = 422; }
    else if (/failed to fetch|network/i.test(m)) out = 'Connexion impossible. Vérifiez votre accès à Internet.';
    else if (/email.*not.*confirm/i.test(m)) out = 'Adresse e-mail non confirmée : saisissez le code reçu.';
    var err = new Error(out); err.status = st; err.cause = error; return err;
  }

  function req(method, path, body, opts) {
    opts = opts || {};
    return (opts.admin ? Promise.resolve(adminToken()) : token()).then(function (t) {
      var headers = { Accept: 'application/json', 'X-Checkup': '1' };
      if (t) headers.Authorization = 'Bearer ' + t;
      var payload = body;
      if (body && !(body instanceof FormData)) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body); }
      return fetch(cfg.apiBase + path, { method: method, headers: headers, body: payload, credentials: 'same-origin', keepalive: !!opts.keepalive });
    }).then(function (r) {
      return r.text().then(function (txt) {
        var data = {};
        try { data = txt ? JSON.parse(txt) : {}; } catch (e) { data = { detail: txt }; }
        if (!r.ok) {
          /* detail peut être un texte, une liste d'erreurs de validation, ou un objet { code, message } */
          var det = data && data.detail, msg = '';
          if (typeof det === 'string') msg = det;
          else if (Array.isArray(det)) msg = det[0] && (det[0].msg || (typeof det[0] === 'string' ? det[0] : ''));
          else if (det && typeof det === 'object') msg = det.message || det.detail || '';
          msg = msg || (data && data.message) || ('Erreur ' + r.status);
          var err = new Error(msg); err.status = r.status; err.data = data; throw err;
        }
        if (r.status === 202) data._status = 202;
        return data;
      });
    });
  }

  /* Téléchargement d'un fichier protégé par jeton : une navigation directe n'enverrait pas l'en-tête Authorization. */
  function downloadBlob(path, filename, admin) {
    return (admin ? Promise.resolve(adminToken()) : token()).then(function (t) {
      var headers = {};
      if (t) headers.Authorization = 'Bearer ' + t;
      return fetch(cfg.apiBase + path, { headers: headers, credentials: 'same-origin' });
    }).then(function (r) {
      if (!r.ok) return r.text().then(function (txt) {
        var d = {}; try { d = JSON.parse(txt); } catch (e) {}
        var det = d && d.detail, msg = typeof det === 'string' ? det : (det && typeof det === 'object' && !Array.isArray(det) && det.message) || '';
        var err = new Error(msg || 'Erreur ' + r.status); err.status = r.status; err.data = d; throw err;
      });
      return r.blob();
    }).then(function (blob) {
      var a = document.createElement('a');
      a.href = URL.createObjectURL(blob); a.download = filename;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(a.href); }, 4000);
    });
  }

  /* Paramètres de requête : seuls les filtres renseignés sont envoyés */
  function qs(p) {
    var parts = Object.keys(p || {}).filter(function (k) { return p[k]; }).map(function (k) { return encodeURIComponent(k) + '=' + encodeURIComponent(p[k]); });
    return parts.length ? '?' + parts.join('&') : '';
  }

  /* Courrier d'honoraires 2027 d'un résumé visiteur (objet `charte`, null tant que le dossier n'est pas envoyé avec un courrier confirmé). */
  function normalizeCharte(c) {
    if (!c || typeof c !== 'object' || c.disponible === false) return null;
    return {
      reference: c.reference || '', objet: c.objet || '', type: c.type_courrier || '',
      actuel: c.honoraire_actuel != null ? c.honoraire_actuel : null, h2027: c.honoraire_2027 != null ? c.honoraire_2027 : null,
      formules: (Array.isArray(c.formules) ? c.formules : []).map(function (f) { return { code: f.code || '', libelle: f.libelle || '', montant: f.montant != null ? f.montant : null }; }),
      dateEffet: c.date_effet || null, dateReponse: c.date_reponse || null,
      coupon: (Array.isArray(c.coupon) ? c.coupon : []).map(function (x) { return { code: x.code, libelle: x.libelle }; }),
      reponse: c.reponse && c.reponse.code ? { code: c.reponse.code, libelle: c.reponse.libelle || '', le: c.reponse.le || null } : null
    };
  }
  /* Nom de fichier sûr à partir d'une référence de courrier (« DCK/HON-2027/n°010 » → « DCK-HON-2027-010 ») */
  function refFichier(ref) { return String(ref || 'courrier').replace(/n°/gi, '').replace(/[^A-Za-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'courrier'; }

  /* Mise en forme commune d'un diagnostic (la backend peut renvoyer ses propres noms de champs). */
  function normalize(d) {
    if (!d) return d;
    var st = d.statut || d.status || 'EN_ATTENTE';
    var etat = st === 'ENVOYE' ? 'ENVOYE' : st === 'ERREUR' ? 'ERREUR' : st === 'A_COMPLETER' ? 'A_COMPLETER' : 'EN_COURS';
    var pct = d.progression != null ? d.progression : etat === 'ENVOYE' ? 100 : 0;
    /* Rapport généré, en attente de la relecture du collaborateur : le serveur annonce « PDF » à 95 % (ou un indicateur explicite) */
    if (etat === 'EN_COURS' && (d.en_relecture === true || d.a_valider === true || (st === 'PDF' && pct >= 95))) etat = 'EN_RELECTURE';
    return {
      id: d.id || d.job_id,
      ref: d.reference || d.ref || d.job_id || d.id,
      ent: d.entreprise || d.raison_sociale || d.ent || 'Votre entreprise',
      date: d.date_affichee || d.date || (d.created_at ? new Date(d.created_at).toLocaleString('fr-FR', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : ''),
      st: etat,
      statut: st,
      pct: pct,
      perf: d.score_performance != null ? d.score_performance : d.perf,
      conf: d.score_conformite != null ? d.score_conformite : d.conf,
      gp: d.grade_performance || d.gp,
      gc: d.grade_conformite || d.gc,
      couverture: d.couverture_pct != null ? d.couverture_pct : d.couverture,
      indicatif: !!d.indicatif,
      verdict: d.verdict || '',
      bien: d.points_forts || d.bien || [],
      traiter: d.points_a_traiter || d.traiter || [],
      plan: (d.plan_action || d.plan || []).map(function (p) {
        return { prio: p.priorite || p.prio, action: p.action, delai: p.delai, module: p.module || p.outil };
      }),
      alerte: d.alerte_principale || d.alerte || '',
      entretien: d.entretien || null,
      entretienJour: d.entretien_jour || d.entretienJour || null,
      joursVisite: d.jours_visite || d.joursVisite || [],
      emailEnvoye: d.email_envoye !== false,
      rapportDispo: d.rapport_disponible !== false,
      /* planning des obligations 2027 (Word + agenda .ics) : annoncé par le serveur ; en démo, les boutons s'affichent pour les voir */
      planningDispo: cfg.mock ? true : d.planning_disponible === true,
      /* ancien client (adhérent ou client du cabinet) : annoncé par le serveur s'il le dit ; sert seulement à un texte d'attente */
      ancienClient: d.ancien_client === true || d.type_client === 'ACTUEL' || d.type_client === 'REACTIVER',
      charte: normalizeCharte(d.charte)
    };
  }

  /* ------------------------------------------------------------------ */
  /* Données de démonstration                                            */
  /* ------------------------------------------------------------------ */
  var GOLDEN = {
    score_performance: 50, grade_performance: 'C', score_conformite: 75, grade_conformite: 'B', couverture_pct: 95,
    verdict: 'Une activité en croissance (+5,0 %), mais une trésorerie négative et une FNE non activée à traiter dans les 30 jours.',
    points_forts: ['Chiffre d’affaires en hausse de 5,0 % (420 M FCFA)', 'Déclarations DGI et cotisations CNPS à jour', 'Régime fiscal cohérent avec votre chiffre d’affaires', 'Endettement maîtrisé (45 % des capitaux propres)'],
    points_a_traiter: ['FNE non activée', 'Trésorerie nette négative (−12,5 M FCFA)', 'Clients payés en 78 jours (repère 60)', 'CMU déclarée en retard'],
    alerte_principale: 'FNE à activer',
    plan_action: [
      { priorite: 'P1', action: 'Activer la facture normalisée électronique (FNE)', delai: 'sous 30 jours', module: 'Flow Sell' },
      { priorite: 'P2', action: 'Régulariser la CMU', delai: 'sous 30 jours', module: 'Flow RH' },
      { priorite: 'P2', action: 'Plan de trésorerie à 13 semaines', delai: 'sous 30 jours', module: 'Flow Compta' },
      { priorite: 'P2', action: 'Ramener le délai clients à 60 jours (+24,4 M)', delai: '3 à 6 mois', module: 'Flow Sell' },
      { priorite: 'P3', action: 'Allonger le délai fournisseurs à 45 jours (+10,2 M)', delai: '3 à 6 mois', module: 'Flow Compta' },
      { priorite: 'P3', action: 'Gagner 2 points de marge brute (+8,4 M d’EBE/an)', delai: '6 à 12 mois', module: 'Flow Sell' }
    ]
  };
  /* Courrier d'honoraires fictif pour la démonstration (noms et montants inventés, aucun client réel). Même forme que l'objet `charte` du résumé visiteur. */
  function demoCharte() {
    return {
      disponible: true, reference: 'DCK/HON-2027/n°901', objet: 'Honoraires de l’exercice 2027', type_courrier: 'FORMULES',
      honoraire_actuel: 100000, honoraire_2027: null,
      formules: [{ code: 'A', libelle: 'Périmètre limité', montant: 110000 }, { code: 'B', libelle: 'Périmètre complet', montant: 135000 }],
      date_effet: '2027-01-01', date_reponse: '2027-01-15',
      coupon: [{ code: 'formule_a', libelle: 'Je retiens la formule A (périmètre limité)' }, { code: 'formule_b', libelle: 'Je retiens la formule B (périmètre complet)' }, { code: 'entretien', libelle: 'Je souhaite un entretien avant de me décider' }],
      reponse: null
    };
  }
  /* Catalogue fictif des courriers (espace conseillers, démo) : sociétés, montants et adresses inventés. Les dossiers rattachés sont ceux du jeu de démonstration. */
  var catalogueDemo = null;
  function catDemo() {
    if (catalogueDemo) return catalogueDemo;
    var K = {
      accepte: { code: 'accepte', libelle: 'J’accepte la proposition d’honoraires ci-dessus' },
      pris: { code: 'pris_connaissance', libelle: 'J’ai pris connaissance des honoraires 2027 et les accepte' },
      entretien: { code: 'entretien', libelle: 'Je souhaite un entretien avant de me décider' },
      fa: { code: 'formule_a', libelle: 'Je retiens la formule A (périmètre limité)' },
      fb: { code: 'formule_b', libelle: 'Je retiens la formule B (périmètre complet)' }
    };
    var R = function (n, soc, att, type, act, h27, formules, effet, socle, coupon, alertes, ncc, email, dossiers) {
      return { id: 'cat-demo-' + n, reference: 'DCK/HON-2027/n°' + String(n).padStart(3, '0'), numero: n, raison_sociale: soc, attention: att, objet: 'Honoraires de l’exercice 2027', type_courrier: type,
        honoraire_actuel: act, honoraire_2027: h27, formules: formules, date_effet: effet, date_reponse: '2027-01-15', socle: socle, coupon: coupon, alertes: alertes,
        ncc: ncc, email: email, nom_fichier: 'Courrier_demo_' + String(n).padStart(3, '0') + '.docx', dossiers: dossiers || [] };
    };
    catalogueDemo = [
      R(1, 'SOCIETE EXEMPLE ALPHA', 'Mme Aïcha Exemple', 'HAUSSE', 150000, 175000, null, '2027-01-01', 'OFFERT', [K.accepte, K.entretien], [], '1234567A', 'direction@alpha-exemple.ci', ['JPO-1612-023']),
      R(2, 'ETS EXEMPLE BETA', null, 'MAINTIEN', 90000, 90000, null, '2027-01-01', 'INCLUS', [K.pris, K.entretien], [], null, 'contact@beta-exemple.ci', ['JPO-1612-024']),
      R(3, 'GROUPE EXEMPLE GAMMA', 'M. Koffi Exemple', 'FORMULES', 200000, null, [{ code: 'A', libelle: 'Périmètre limité', montant: 210000 }, { code: 'B', libelle: 'Périmètre complet', montant: 260000 }], '2027-01-01', 'NON_PRECISE', [K.fa, K.fb, K.entretien],
        ['Deux montants ont été lus pour la formule B : vérifier le montant dans le courrier.'], '2345678B', 'gamma@exemple.ci', ['JPO-1612-025']),
      R(4, 'CABINET EXEMPLE DELTA', 'Dr Awa Exemple', 'PROPOSITION', null, 120000, null, null, 'NON_PRECISE', [K.accepte, K.entretien],
        ['La date d’effet n’a pas pu être lue : à vérifier dans le courrier.', 'Aucun honoraire actuel n’est mentionné.'], null, null, []),
      R(5, 'SOCIETE EXEMPLE EPSILON', null, 'HAUSSE', 80000, 95000, null, '2027-01-01', 'OFFERT', [K.accepte, K.entretien], [], '3456789C', 'epsilon@exemple.ci', ['JPO-1612-026']),
      R(6, 'ENTREPRISE EXEMPLE ZETA', 'M. Yao Exemple', 'MAINTIEN', 300000, 300000, null, '2027-01-01', 'INCLUS', [K.pris, K.entretien], [], '4567890D', 'zeta@exemple.ci', [])
    ];
    return catalogueDemo;
  }
  var copie = function (o) { return JSON.parse(JSON.stringify(o)); };
  /* Honoraire 2027 calculé (démo) : même objet que `honoraire_calcule` de la backend (backend/app/honoraires_calcules.py), mêmes règles :
     max(minimum, taux x chiffre d'affaires) arrondi au franc, mensualité = annuel / 12, sur devis au-delà du plafond ; chiffre d'affaires saisi et chiffre
     d'affaires de l'analyse qui divergent de plus de la tolérance = « à calculer » (motif ECART). Écart démo calculé par rapport au chiffre des documents.
     Honoraire actuel (facultatif, { montant, periode 'M' | 'A' }) : s'il dépasse le calcul du barème, le statut devient A_CALCULER / INFERIEUR_ACTUEL (aucun montant n'est annoncé au client).
     Sert aux dossiers fictifs de l'espace conseillers et à leur régénération ; en réel, c'est le serveur qui calcule. */
  var BAREME_DEMO = { taux: 0.01, minimum: 60000, plafond: 200000000, tolerance: 0.10, socle: 10000 };
  function honoraireDemo(caDeclare, caDocuments, sourceDocuments, ancienClient, actuel) {
    var B = BAREME_DEMO, valide = function (v) { return typeof v === 'number' && isFinite(v) && v > 0 && Math.floor(v) === v; };
    var d = valide(caDeclare) ? caDeclare : null, a = valide(caDocuments) ? caDocuments : null;
    var h = { statut: 'A_CALCULER', motif: null, source: null, ca: null, ca_documents: a, ecart_pct: null, annuel: null, mensuel: null, minimum_applique: false, actuel_annuel: null, actuel_mensuel: null, calcule_annuel: null,
      socle_mensuel: B.socle, total_mensuel: null, total_annuel: null, taux: B.taux, minimum: B.minimum, plafond: B.plafond, titre: ancienClient ? 'Votre charte d’honoraires 2027' : 'Votre offre DC-KNOWING' };
    if (actuel && valide(actuel.montant)) { h.actuel_annuel = actuel.periode === 'A' ? actuel.montant : actuel.montant * 12; h.actuel_mensuel = Math.round(h.actuel_annuel / 12); }
    if (d == null && a == null) { h.motif = 'ABSENT'; return h; }
    var ca = d != null ? d : a, source = d != null ? 'DECLARE' : (sourceDocuments === 'SAISIE' ? 'SAISIE' : 'DOCUMENTS');
    if (d != null && a != null) {
      var ecart = Math.abs(d - a) / a;
      if (ecart > B.tolerance) { h.motif = 'ECART'; h.ecart_pct = Math.round(ecart * 1000) / 10; return h; }
    }
    h.source = source; h.ca = ca;
    if (ca > B.plafond) { h.statut = 'SUR_DEVIS'; return h; }
    var brut = Math.round(ca * B.taux * 1000) / 1000; /* exact : 1 % d'un entier a au plus deux décimales */
    var annuel = Math.max(B.minimum, Math.round(brut)); h.calcule_annuel = annuel;
    if (h.actuel_annuel != null && annuel < h.actuel_annuel) { h.motif = 'INFERIEUR_ACTUEL'; return h; }
    h.statut = 'CALCULE'; h.annuel = annuel; h.minimum_applique = brut < B.minimum; h.mensuel = Math.round(annuel / 12);
    h.total_mensuel = h.mensuel + B.socle; h.total_annuel = annuel + 12 * B.socle; /* socle des applications, 10 000 F par mois */
    return h;
  }
  /* Import fictif : un .docx = un courrier, un .zip = deux courriers ; rien n'est lu dans les fichiers choisis */
  function importDemo(files) {
    var cat = catDemo(), out = { importes: [], ignores: [] };
    files.forEach(function (f) {
      var ext = (f.name.split('.').pop() || '').toLowerCase();
      if (ext !== 'docx' && ext !== 'zip') { out.ignores.push({ nom: f.name, motif: 'Format non pris en charge : .docx ou .zip attendus.' }); return; }
      var h = 0; for (var i = 0; i < f.name.length; i++) h = (h * 31 + f.name.charCodeAt(i)) % 90;
      for (var k = 0; k < (ext === 'zip' ? 2 : 1); k++) {
        var n = 100 + ((h + k * 7) % 90), ref = 'DCK/HON-2027/n°' + n, ex = cat.find(function (c) { return c.reference === ref; });
        var al = (n % 2 === 0) ? ['Le montant 2027 apparaît deux fois avec des valeurs différentes : vérifier dans le courrier.'] : [];
        if (ex) { ex.alertes = al; out.importes.push({ reference: ref, raison_sociale: ex.raison_sociale, statut: 'mis_a_jour', alertes: al }); continue; }
        var soc = 'SOCIETE EXEMPLE IMPORTEE ' + n;
        cat.push({ id: 'cat-demo-' + n, reference: ref, numero: n, raison_sociale: soc, attention: null, objet: 'Honoraires de l’exercice 2027', type_courrier: 'MAINTIEN', honoraire_actuel: 120000, honoraire_2027: 120000, formules: null,
          date_effet: '2027-01-01', date_reponse: '2027-01-15', socle: 'INCLUS', coupon: [{ code: 'pris_connaissance', libelle: 'J’ai pris connaissance des honoraires 2027 et les accepte' }, { code: 'entretien', libelle: 'Je souhaite un entretien avant de me décider' }],
          alertes: al, ncc: null, email: null, nom_fichier: f.name, dossiers: [] });
        out.importes.push({ reference: ref, raison_sociale: soc, statut: 'cree', alertes: al });
      }
    });
    cat.sort(function (a, b) { return a.numero - b.numero; });
    return out;
  }
  function mockList() { return store.get('ck_mock_diags') || []; }
  function mockSave(list) { store.set('ck_mock_diags', list); }
  function mockUpdate(id, patch) { mockSave(mockList().map(function (d) { return d.id === id ? Object.assign({}, d, patch) : d; })); }
  var mockScenario = function () { try { return new URLSearchParams(location.search).get('scenario') || 'succes'; } catch (e) { return 'succes'; } };

  /* ------------------------------------------------------------------ */
  /* API publique                                                        */
  /* ------------------------------------------------------------------ */
  var API = {
    config: cfg,
    normalize: normalize,
    session: function () { return store.get('ck_session'); },
    /* Appelé quand une session s'ouvre hors de l'écran de code (lien reçu par e-mail, autre onglet) */
    onSession: function (cb) { sessionListeners.push(cb); },
    /* Erreur renvoyée par un lien d'e-mail (#error_description=...), en français ; null sinon */
    linkError: function () {
      try {
        var h = new URLSearchParams((location.hash || '').replace(/^#/, '') || location.search);
        if (!h.get('error') && !h.get('error_code')) return null;
        history.replaceState(null, '', location.pathname);
        var code = h.get('error_code') || '';
        return code === 'otp_expired' ? 'Ce lien a expiré ou a déjà servi. Demandez un nouveau code.' : 'Ce lien n’est pas valide. Demandez un nouveau code.';
      } catch (e) { return null; }
    },

    /* -- Connexion visiteur par code e-mail -- */
    requestCode: function (email) {
      if (cfg.mock) return sleep(700).then(function () { return { ok: true, expires_in: 600, resend_after: 30 }; });
      if (!sb) return Promise.reject(new Error('Configuration Supabase absente (config.js).'));
      return sb.auth.signInWithOtp({ email: email, options: { shouldCreateUser: true, emailRedirectTo: location.origin + '/' } }).then(function (r) {
        if (r.error) throw frError(r.error, 'Impossible d’envoyer le code pour le moment.');
        return { expires_in: 600, resend_after: 60 };
      });
    },
    verifyCode: function (email, code) {
      if (cfg.mock) {
        return sleep(600).then(function () {
          if (code !== cfg.mockCode) { var e = new Error('Code incorrect'); e.status = 401; e.data = { essais_restants: null }; throw e; }
          var s = { email: email, token: 'demo-token' }; store.set('ck_session', s); return s;
        });
      }
      return sb.auth.verifyOtp({ email: email, token: code, type: 'email' }).then(function (r) {
        if (r.error) { var e = frError(r.error, 'Code incorrect.'); e.status = e.status === 429 ? 429 : 401; e.data = { essais_restants: null }; throw e; }
        var s = { email: r.data.user.email }; store.set('ck_session', s); return s;
      });
    },
    logout: function () {
      if (sb) sb.auth.signOut().catch(function () {});
      store.del('ck_session');
    },

    /* -- Mes diagnostics -- */
    myDiagnostics: function () {
      if (cfg.mock) return sleep(200).then(function () { return mockList().map(normalize); });
      return req('GET', '/me/diagnostics').then(function (d) { return (d.items || d || []).map(normalize); });
    },
    getDiagnostic: function (id) {
      if (cfg.mock) return sleep(150).then(function () { return normalize(mockList().find(function (d) { return d.id === id; })); });
      return req('GET', '/diagnostics/' + encodeURIComponent(id)).then(normalize);
    },
    /* form : objet des champs du formulaire ; files : { balance: File, cr: File, bilan: File, autre: File } */
    createDiagnostic: function (form, files) {
      if (cfg.mock) {
        /* Même contrôle que le serveur : `ca_exact` est facultatif ; présent, c'est un entier de 1 à 10 000 000 000 000 F CFA (sinon 422) */
        if (form.ca_exact != null && !(Number.isInteger(form.ca_exact) && form.ca_exact >= 1 && form.ca_exact <= CA_EXACT_MAX)) {
          var e422 = new Error('Chiffre d’affaires exact : un montant entier de 1 à 10 000 000 000 000 F CFA est attendu.'); e422.status = 422;
          return Promise.reject(e422);
        }
        /* `honoraire_actuel` est facultatif : { montant entier de 1 à 100 000 000 000 F CFA HT, periode 'M' (par mois, défaut) | 'A' (par an) } ; sinon 422 */
        var ha = form.honoraire_actuel;
        if (ha != null && !(typeof ha === 'object' && Number.isInteger(ha.montant) && ha.montant >= 1 && ha.montant <= HONORAIRE_ACTUEL_MAX && (ha.periode == null || ha.periode === 'M' || ha.periode === 'A'))) {
          var e422b = new Error('Honoraire actuel : un montant entier de 1 à 100 000 000 000 F CFA HT et une période M ou A sont attendus.'); e422b.status = 422;
          return Promise.reject(e422b);
        }
        return sleep(800).then(function () {
          var id = 'JPO-2026-' + String(25 + Math.floor(Math.random() * 900)).padStart(4, '0');
          var rdv = form.creneau_entretien || {};
          /* Même règle que le serveur : sans fichier ni chiffre saisi, ou avec des questions du formulaire sans réponse, le dossier attend le cabinet (étape A_COMPLETER) */
          var chiffres = form.saisie_manuelle ? Object.keys(form.saisie_manuelle).some(function (an) { return Object.keys(form.saisie_manuelle[an]).some(function (k) { return form.saisie_manuelle[an][k] != null; }); }) : false;
          var vide = function (v) { return v == null || v === '' || (typeof v === 'object' && !Object.keys(v).some(function (k) { return !!v[k] || v[k] === 0; })); };
          var manquants = (!Object.keys(files || {}).length && !chiffres ? ['Documents comptables ou chiffres'] : []).concat([['forme_juridique', 'Forme juridique'], ['tranche_ca', 'Tranche de chiffre d’affaires'], ['factures_mois', 'Factures émises par mois'], ['obligations', 'Obligations (étape 3)'], ['financement', 'Financement (étape 4)'], ['cap_2027', 'Cap 2027 (étape 5)']].filter(function (c) { return vide(form[c[0]]); }).map(function (c) { return c[1]; }));
          var aCompleter = manquants.length > 0;
          var list = mockList().filter(function (d) { return d.id !== id; });
          list.unshift({ id: id, reference: id, entreprise: form.raison_sociale, date: 'À l’instant', statut: aCompleter ? 'A_COMPLETER' : 'EN_ATTENTE', progression: 0, type_client: form.type_client, jours_visite: form.jours_visite, entretien: rdv.heure || null, entretien_jour: rdv.jour || null, ca_exact: form.ca_exact || null, honoraire_actuel: form.honoraire_actuel && form.honoraire_actuel.montant ? { montant: form.honoraire_actuel.montant, periode: form.honoraire_actuel.periode || 'M' } : null });
          mockSave(list);
          return { job_id: id, reference: id, a_completer: aCompleter, elements_manquants: manquants };
        });
      }
      /* 1. l'API vérifie formats, tailles et quotas AVANT tout envoi, crée les lignes documents et remet un jeton signé
         2. chaque fichier part dans Supabase Storage avec son jeton (aucun autre dépôt n'est permis aux visiteurs)
         3. l'API crée le diagnostic à partir du formulaire et des identifiants de documents */
      if (!sb) return Promise.reject(new Error('Configuration Supabase absente (config.js).'));
      var slots = Object.keys(files || {}).filter(function (k) { return files[k]; });
      /* Sans fichier (saisie manuelle des chiffres, ou dossier à compléter par le cabinet) : pas de dépôt Storage */
      if (!slots.length) return req('POST', '/diagnostics', Object.assign({}, form, { documents: [] }));
      var demande = slots.map(function (slot) { var f = files[slot]; return { nom: f.name.slice(0, 200), taille: f.size, categorie: slot.split(':')[0] }; });
      return req('POST', '/fichiers', { fichiers: demande }).then(function (r) {
        return Promise.all((r.fichiers || []).map(function (a, i) {
          var f = files[slots[i]];
          return sb.storage.from('documents').uploadToSignedUrl(a.chemin, a.jeton, f, { contentType: a.type }).then(function (u) {
            if (u.error) throw frError(u.error, 'Envoi du fichier « ' + f.name + ' » impossible.');
            return { id: a.id, type: slots[i].split(':')[0] };
          });
        }));
      }).then(function (docs) {
        return req('POST', '/diagnostics', Object.assign({}, form, { documents: docs }));
      });
    },
    /* Lance le traitement (requête longue, jusqu'à ~5 min) et suit l'avancement en relisant le journal toutes les 1,5 s.
       onEvent({etape, progression, message, niveau}) ; retourne une fonction d'arrêt. */
    subscribe: function (id, onEvent) {
      if (cfg.mock) return mockStream(id, onEvent);
      var stopped = false, next = 0, timer = null, fails = 0, debut = Date.now(), derniere = '';
      var MAX_MS = 14 * 60 * 1000; /* 2 tentatives de 5 min au plus (reprise automatique) + marge */
      var derniereReprise = 0;
      var base = '/diagnostics/' + encodeURIComponent(id);
      req('POST', base + '/traiter', null, { keepalive: false }).catch(function () { /* le suivi continue : l'état est en base */ });
      function poll() {
        if (stopped) return;
        req('GET', base + '/journal?depuis=' + next).then(function (d) {
          fails = 0;
          (d.evenements || []).forEach(function (ev) {
            derniere = ev.etape || derniere;
            onEvent({ etape: ev.etape, progression: ev.progression, message: ev.message || '', niveau: ev.niveau || '' });
          });
          next = d.suivant != null ? d.suivant : next;
          if (d.termine) {
            stopped = true;
            /* Traitement fini sans « ENVOYE » ni « ERREUR » : le rapport est généré et attend la relecture du collaborateur
               (tous les dossiers d'anciens clients passent par là). Événement propre au front, pour afficher un message d'attente. */
            if (['ENVOYE', 'ERREUR', 'A_COMPLETER'].indexOf(derniere) < 0 && ['ENVOYE', 'ERREUR', 'A_COMPLETER'].indexOf(d.statut) < 0) {
              onEvent({ etape: 'EN_RELECTURE', progression: 95, message: '', niveau: '' });
            }
            return;
          }
          if (d.reprendre && Date.now() - derniereReprise > 30000) {
            /* traitement coupé côté serveur : on le relance, il reprend à la dernière étape enregistrée */
            derniereReprise = Date.now();
            req('POST', base + '/traiter', null).catch(function () {});
          }
          if (Date.now() - debut > MAX_MS) {
            stopped = true;
            onEvent({ etape: 'ERREUR', progression: 0, niveau: 'erreur', message: 'Le traitement prend plus de temps que prévu. Un conseiller DC-KNOWING vous rappelle ; votre dossier reste visible dans Mes diagnostics.' });
            return;
          }
          timer = setTimeout(poll, 1500);
        }).catch(function (e) {
          if (e.status === 401 || e.status === 404) { stopped = true; onEvent({ etape: 'ERREUR', progression: 0, message: e.message, niveau: 'erreur' }); return; }
          fails += 1;
          timer = setTimeout(poll, Math.min(10000, 1500 * (fails + 1)));
        });
      }
      timer = setTimeout(poll, 600);
      return function () { stopped = true; if (timer) clearTimeout(timer); };
    },
    pdfUrl: function (id) {
      if (cfg.mock) return Promise.resolve({ url: 'rapport.html' });
      return req('GET', '/diagnostics/' + encodeURIComponent(id) + '/pdf');
    },

    /* -- Planning des obligations 2027 : document Word (lien signé) et agenda .ics, produits avec le rapport -- */
    planningUrl: function (id) {
      if (cfg.mock) return Promise.resolve({ url: null, demo: true });
      return req('GET', '/diagnostics/' + encodeURIComponent(id) + '/planning');
    },
    downloadPlanningIcs: function (id, ref) {
      if (cfg.mock) return Promise.resolve({ demo: true });
      return downloadBlob('/diagnostics/' + encodeURIComponent(id) + '/planning.ics', 'Planning_obligations_2027_' + ref + '.ics', false);
    },

    /* -- Courrier d'honoraires 2027 (dossier envoyé, courrier confirmé par le cabinet) -- */
    charteFichier: function (id, ref) {
      if (cfg.mock) return Promise.resolve({ demo: true });
      return downloadBlob('/diagnostics/' + encodeURIComponent(id) + '/charte', 'Courrier_honoraires_2027_' + refFichier(ref) + '.docx', false);
    },
    /* Réponse au coupon : { ok, reponse: { code, libelle, le } } ; refaire l'appel change la réponse (la dernière compte) */
    charteReponse: function (id, code) {
      if (cfg.mock) {
        return sleep(450).then(function () {
          var d0 = mockList().find(function (d) { return d.id === id; }), c = d0 && d0.charte;
          var x = c && (c.coupon || []).find(function (k) { return k.code === code; });
          if (!c) { var e1 = new Error('Ce courrier n’est pas disponible.'); e1.status = 409; throw e1; }
          if (!x) { var e2 = new Error('Cette réponse ne figure pas sur le coupon du courrier.'); e2.status = 422; throw e2; }
          var rep = { code: x.code, libelle: x.libelle, le: new Date().toISOString() };
          mockUpdate(id, { charte: Object.assign({}, c, { reponse: rep }) });
          return { ok: true, reponse: rep };
        });
      }
      return req('POST', '/diagnostics/' + encodeURIComponent(id) + '/charte/reponse', { code: code });
    },
    /* Écrans de démonstration (?ecran=…) : dossiers fictifs rangés dans « Mes diagnostics » */
    demo: {
      diagnostic: function (avecCourrier) {
        var raw = Object.assign({ id: 'JPO-2026-0042', reference: 'JPO-2026-0042', entreprise: 'Société Exemple Alpha', date: '16 déc. 2026 · 09:41', statut: 'ENVOYE', progression: 100, jours_visite: ['2026-12-16'], type_client: avecCourrier ? 'ACTUEL' : 'PROSPECT' }, GOLDEN, avecCourrier ? { charte: demoCharte() } : {});
        mockSave([raw].concat(mockList().filter(function (d) { return d.id !== raw.id; }))); /* la réponse au coupon (démo) s'enregistre sur ce dossier */
        return normalize(raw);
      },
      espace: function () {
        mockSave([
          Object.assign({ id: 'JPO-2026-0042', reference: 'JPO-2026-0042', entreprise: 'Société Exemple Alpha', date: '16 déc. 2026 · 09:41', statut: 'ENVOYE', progression: 100, jours_visite: ['2026-12-16'], type_client: 'ACTUEL', charte: demoCharte() }, GOLDEN),
          { id: 'JPO-2026-0043', reference: 'JPO-2026-0043', entreprise: 'Ets Exemple Bêta', date: '16 déc. 2026 · 10:05', statut: 'PDF', progression: 95, jours_visite: ['2026-12-16'], type_client: 'REACTIVER' }
        ]);
      }
    },

    /* -- Entretien et invitation -- */
    slots: function (jour) {
      if (cfg.mock) return sleep(150).then(function () { return { pris: ['09:45', '14:45'] }; });
      return req('GET', '/entretiens/creneaux?jour=' + encodeURIComponent(jour));
    },
    bookSlot: function (id, jour, heure) {
      if (cfg.mock) return sleep(500).then(function () { var d0 = mockList().find(function (d) { return d.id === id; }) || {}; var jours = (d0.jours_visite || []).slice(); if (jours.indexOf(jour) < 0) jours.push(jour); mockUpdate(id, { entretien: heure, entretien_jour: jour, jours_visite: jours.sort() }); return { ok: true }; });
      return req('POST', '/diagnostics/' + encodeURIComponent(id) + '/entretien', { jour: jour, heure: heure });
    },
    sendInvitation: function () {
      if (cfg.mock) return sleep(500).then(function () { return { ok: true }; });
      return req('POST', '/me/invitation/envoi');
    },
    icsUrl: function () { return cfg.mock ? null : cfg.apiBase + '/me/invitation.ics'; },
    downloadIcs: function () { return downloadBlob('/me/invitation.ics', 'JPO-DC-KNOWING.ics', false); },
    deleteMyData: function () {
      if (cfg.mock) return sleep(600).then(function () { store.del('ck_mock_diags'); store.del('ck_session'); return { ok: true }; });
      return req('DELETE', '/me').then(function (r) { store.del('ck_session'); if (sb) sb.auth.signOut({ scope: 'local' }).catch(function () {}); return r; });
    },
    callback: function (id) {
      if (cfg.mock) return sleep(400).then(function () { return { ok: true }; });
      return req('POST', '/diagnostics/' + encodeURIComponent(id) + '/rappel');
    },

    /* -- Espace conseiller (JWT) -- */
    admin: {
      login: function (email, password, code) {
        if (cfg.mock) return sleep(800).then(function () { adminStore.set('ck_admin_token', 'demo-admin'); return { ok: true }; });
        var body = { email: email, password: password };
        if (code) body.code = code;
        return req('POST', '/admin/login', body, { admin: true }).then(function (d) { adminStore.set('ck_admin_logged', true); adminStore.set('ck_admin_role', d.role || 'conseiller'); return d; });
      },
      logout: function () {
        if (!cfg.mock) req('POST', '/admin/logout', null, { admin: true }).catch(function () {});
        adminStore.del('ck_admin_token'); adminStore.del('ck_admin_logged'); adminStore.del('ck_admin_role');
      },
      role: function () { return adminStore.get('ck_admin_role') || 'conseiller'; },
      isLogged: function () { return cfg.mock ? !!adminToken() : !!adminStore.get('ck_admin_logged'); },
      list: function (jour) { return req('GET', '/admin/diagnostics' + (jour ? '?jour=' + encodeURIComponent(jour) : ''), null, { admin: true }); },  /* sans jour : tous les dossiers */
      resend: function (id) { return req('POST', '/admin/diagnostics/' + encodeURIComponent(id) + '/renvoyer', null, { admin: true }); },
      retry: function (id) { return req('POST', '/admin/diagnostics/' + encodeURIComponent(id) + '/relancer', null, { admin: true }); },
      markInterview: function (id) { return req('POST', '/admin/diagnostics/' + encodeURIComponent(id) + '/entretien-realise', null, { admin: true }); },
      markCalled: function (id) { return req('POST', '/admin/diagnostics/' + encodeURIComponent(id) + '/rappel-effectue', null, { admin: true }); },
      pdf: function (id) { return req('GET', '/admin/diagnostics/' + encodeURIComponent(id) + '/pdf', null, { admin: true }); },
      planning: function (id) { return cfg.mock ? Promise.resolve({ url: null, demo: true }) : req('GET', '/admin/diagnostics/' + encodeURIComponent(id) + '/planning', null, { admin: true }); },
      detail: function (id) { return req('GET', '/admin/diagnostics/' + encodeURIComponent(id), null, { admin: true }); },
      /* Dossier à compléter : modifications tracées, documents ajoutés pour le client, génération puis validation de l'envoi */
      completer: function (id, body) { return req('PATCH', '/admin/diagnostics/' + encodeURIComponent(id) + '/reponses', body, { admin: true }); },
      /* Ajout de documents par un conseiller, comme le dépôt du visiteur : 1. l'API vérifie formats, tailles et nombre et remet
         un jeton signé par fichier ; 2. chaque fichier part directement dans Supabase Storage (il ne traverse pas la fonction
         Vercel, limitée à 4,5 Mo par requête) ; 3. l'API contrôle les fichiers déposés et les rattache au dossier. */
      ajouterDocuments: function (id, files) {
        var base = '/admin/diagnostics/' + encodeURIComponent(id) + '/documents';
        if (cfg.mock || !cfg.supabaseUrl || !cfg.supabaseKey) { var fd = new FormData(); files.forEach(function (f) { fd.append('fichiers', f, f.name); }); return req('POST', base, fd, { admin: true }); }
        var demande = files.map(function (f) { return { nom: f.name.slice(0, 200), taille: f.size }; });
        return req('POST', base + '/envoi', { fichiers: demande }, { admin: true }).then(function (r) {
          var autorises = r.fichiers || [];
          return Promise.all(autorises.map(function (a, i) {
            var f = files[i], fd = new FormData();
            fd.append('cacheControl', '3600');
            fd.append('', new Blob([f], { type: a.type }), f.name); /* type MIME fixé par le serveur, accepté par le bucket */
            var cible = cfg.supabaseUrl.replace(/\/+$/, '') + '/storage/v1/object/upload/sign/documents/' + a.chemin.split('/').map(encodeURIComponent).join('/') + '?token=' + encodeURIComponent(a.jeton);
            return fetch(cible, { method: 'PUT', headers: { apikey: cfg.supabaseKey, Authorization: 'Bearer ' + cfg.supabaseKey, 'x-upsert': 'false' } /* comme supabase-js sans session */, body: fd })
              .catch(function (e) { throw frError(e, 'Envoi du fichier « ' + f.name + ' » impossible.'); })
              .then(function (u) {
                if (u.ok) return { nom: f.name.slice(0, 200), chemin: a.chemin };
                return u.text().then(function (txt) {
                  var d = {}; try { d = JSON.parse(txt); } catch (e) {}
                  var st = Number(d.statusCode) || u.status;
                  throw frError({ message: d.message || d.error || txt || '', status: st === 413 ? 413 : u.status }, 'Envoi du fichier « ' + f.name + ' » impossible (erreur ' + u.status + ').');
                });
              });
          }));
        }).then(function (deposes) {
          return req('POST', base + '/confirmer', { fichiers: deposes }, { admin: true });
        });
      },
      generer: function (id) { return req('POST', '/admin/diagnostics/' + encodeURIComponent(id) + '/generer', null, { admin: true }); },
      validerEnvoi: function (id) { return req('POST', '/admin/diagnostics/' + encodeURIComponent(id) + '/valider-envoi', null, { admin: true }); },
      satisfaction: function (p) { return req('GET', '/admin/satisfaction' + qs(p), null, { admin: true }); },
      exportSatisfaction: function (p) { return downloadBlob('/admin/satisfaction.csv' + qs(p), 'satisfaction.csv', true); },
      exportUrl: function (jour) { return cfg.apiBase + '/admin/diagnostics.csv?jour=' + encodeURIComponent(jour); },
      exportCsv: function (jour) { return downloadBlob('/admin/diagnostics.csv' + (jour ? '?jour=' + encodeURIComponent(jour) : ''), 'diagnostics_' + (jour || 'tous') + '.csv', true); },

      /* Courriers d'honoraires 2027 : catalogue (import Word, NCC et e-mail de rattachement) et courrier de chaque dossier ancien client */
      chartes: function () {
        if (cfg.mock) return sleep(200).then(function () { return { chartes: copie(catDemo()) }; });
        return req('GET', '/admin/chartes', null, { admin: true });
      },
      chartesDemo: function () { return copie(catDemo()); },
      /* Démo : objet `honoraire_calcule` d'un dossier fictif (voir honoraireDemo) */
      honoraireDemo: honoraireDemo,
      /* Une requête d'import : un .docx, plusieurs, ou un .zip de .docx. Réponse { importes: [{ reference, raison_sociale, statut: 'cree'|'mis_a_jour', alertes }], ignores: [{ nom, motif }] } */
      importerChartesLot: function (files) {
        if (cfg.mock) return sleep(700).then(function () { return importDemo(files); });
        var fd = new FormData(); files.forEach(function (f) { fd.append('fichiers', f, f.name); });
        return req('POST', '/admin/chartes/import', fd, { admin: true });
      },
      /* Import par lots : Vercel limite le corps d'une requête à 4,5 Mo, on groupe les fichiers sous ~4 Mo. onLot(numéro, total) pour l'avancement. */
      importerChartes: function (files, onLot) {
        var LOT = 4000000, UNIQUE = 4300000, out = { importes: [], ignores: [] }, lots = [], cur = [], taille = 0;
        files.forEach(function (f) {
          if (f.size > UNIQUE) { out.ignores.push({ nom: f.name, motif: 'Fichier de plus de 4,3 Mo : l’envoi est limité à 4,5 Mo par requête. Importez les .docx séparément plutôt qu’un gros .zip.' }); return; }
          if (cur.length && taille + f.size > LOT) { lots.push(cur); cur = []; taille = 0; }
          cur.push(f); taille += f.size;
        });
        if (cur.length) lots.push(cur);
        return lots.reduce(function (p, lot, i) {
          return p.then(function () {
            if (onLot) onLot(i + 1, lots.length);
            return API.admin.importerChartesLot(lot).then(function (r) {
              out.importes = out.importes.concat(r.importes || []); out.ignores = out.ignores.concat(r.ignores || []);
            }, function (e) {
              if (e.status === 401) throw e; /* session expirée : on arrête, l'écran se reconnecte */
              lot.forEach(function (f) { out.ignores.push({ nom: f.name, motif: e.message || 'Envoi impossible.' }); });
            });
          });
        }, Promise.resolve()).then(function () { return out; });
      },
      /* Corps { ncc?: texte|null, email?: texte|null } ; le serveur normalise et relance le rattachement des dossiers non confirmés */
      majCharte: function (id, body) {
        if (cfg.mock) return sleep(300).then(function () { var c = catDemo().find(function (x) { return x.id === id; }); if (c) { if ('ncc' in body) c.ncc = body.ncc || null; if ('email' in body) c.email = body.email || null; } return copie(c || {}); });
        return req('PATCH', '/admin/chartes/' + encodeURIComponent(id), body, { admin: true });
      },
      fichierCharte: function (id, nom) {
        if (cfg.mock) return Promise.resolve({ demo: true });
        return downloadBlob('/admin/chartes/' + encodeURIComponent(id) + '/fichier', nom || 'Courrier_honoraires_2027.docx', true);
      },
      /* Courrier d'un dossier : { action: 'confirmer', catalogue_id } | { action: 'aucune' } | { action: 'reinitialiser' } ; réponse : vue admin du dossier */
      charteDossier: function (id, body) { return req('PUT', '/admin/diagnostics/' + encodeURIComponent(id) + '/charte', body, { admin: true }); },
      fichierCharteDossier: function (id, ref) {
        if (cfg.mock) return Promise.resolve({ demo: true });
        return downloadBlob('/admin/diagnostics/' + encodeURIComponent(id) + '/charte/fichier', 'Courrier_honoraires_2027_' + refFichier(ref) + '.docx', true);
      },
      /* Portefeuille JPO : fiches pré-remplies, case « Venu », check-up KPI et offre 2027 */
      portefeuille: function () { return req('GET', '/admin/portefeuille', null, { admin: true }); },
      client: function (id) { return req('GET', '/admin/portefeuille/' + encodeURIComponent(id), null, { admin: true }); },
      majClient: function (id, body) { return req('PATCH', '/admin/portefeuille/' + encodeURIComponent(id), body, { admin: true }); },
      venu: function (id, venu) { return req('POST', '/admin/portefeuille/' + encodeURIComponent(id) + '/venu', { venu: venu }, { admin: true }); },
      ajouterClient: function (body) { return req('POST', '/admin/portefeuille', body, { admin: true }); },
      analyse: function (id, exercice) {
        return req('GET', '/admin/portefeuille/' + encodeURIComponent(id) + '/analyse' + (exercice !== undefined && exercice !== null ? '?exercice=' + encodeURIComponent(exercice) : ''), null, { admin: true });
      },
      ficheDescription: function (id) { return req('GET', '/admin/portefeuille/' + encodeURIComponent(id) + '/fiche-description', null, { admin: true }); },
      deposerAnalyse: function (id, fichiers) {
        var fd = new FormData();
        Array.prototype.forEach.call(fichiers, function (f) { fd.append('fichiers', f, f.name); });
        return req('POST', '/admin/portefeuille/' + encodeURIComponent(id) + '/analyse', fd, { admin: true });
      },
      saisiesAnalyse: function (id, body, exercice) {
        return req('PATCH', '/admin/portefeuille/' + encodeURIComponent(id) + '/analyse' + (exercice !== undefined && exercice !== null ? '?exercice=' + encodeURIComponent(exercice) : ''), body, { admin: true });
      },
      importerPortefeuille: function (texte) { return req('POST', '/admin/portefeuille/import', { csv: texte }, { admin: true }); },
      tarifs: function (prix) { return req('PUT', '/admin/tarifs', prix, { admin: true }); },
      exportPlan: function () { return downloadBlob('/admin/portefeuille.csv', 'plan-2027-portefeuille.csv', true); }
    }
  };

  /* Flux simulé : mêmes étapes que la backend (LECTURE → MAPPING_IA → CALCUL → INTERPRETATION → PDF → ENVOYE). */
  function mockStream(id, onEvent) {
    var timers = [];
    var fail = mockScenario() === 'erreur';
    /* Anciens clients : le rapport attend la relecture du collaborateur (aucun envoi immédiat), sauf scénario ?scenario=courrier
       qui montre directement un dossier envoyé avec son courrier d'honoraires. */
    var d0 = mockList().find(function (d) { return d.id === id; }) || {};
    var courrier = mockScenario() === 'courrier';
    var relecture = !courrier && (d0.type_client === 'ACTUEL' || d0.type_client === 'REACTIVER');
    var at = function (ms, ev) { timers.push(setTimeout(function () {
      mockUpdate(id, { statut: ev.etape === 'EN_RELECTURE' ? 'PDF' : ev.etape, progression: ev.progression });
      if (ev.etape === 'ENVOYE') mockUpdate(id, Object.assign({}, GOLDEN, { date: '16 déc. 2026 · à l’instant' }, courrier ? { charte: demoCharte() } : {}));
      onEvent(ev);
    }, ms)); };
    at(300, { etape: 'LECTURE', progression: 3, message: 'Fichiers reçus · empreinte calculée' });
    at(1200, { etape: 'LECTURE', progression: 9, message: 'Lecture en environnement isolé · encodage détecté UTF-8' });
    if (fail) {
      at(2200, { etape: 'LECTURE', progression: 16, message: 'Document numérisé : passage en OCR' });
      at(3600, { etape: 'LECTURE', progression: 22, message: 'OCR : confiance globale 0,24 (seuil 0,30)', niveau: 'erreur' });
      at(4100, { etape: 'ERREUR', progression: 22, message: 'Rapport automatique annulé · un conseiller vous rappelle', niveau: 'erreur' });
    } else {
      at(2200, { etape: 'LECTURE', progression: 17, message: 'Texte extrait, totaux par classe repérés' });
      at(3000, { etape: 'MAPPING_IA', progression: 24, message: 'Anonymisation : noms, NCC, RIB et téléphones remplacés' });
      at(4200, { etape: 'MAPPING_IA', progression: 34, message: 'Extraction IA : confiance globale 0,91' });
      at(5300, { etape: 'MAPPING_IA', progression: 43, message: 'Contrôles : bilan équilibré · données exploitées 95 %' });
      at(6300, { etape: 'CALCUL', progression: 51, message: '8 indicateurs calculés (SYSCOHADA révisé)' });
      at(7200, { etape: 'CALCUL', progression: 58, message: 'Performance 50/100 (C) · Conformité 75/100 (B)' });
      at(8000, { etape: 'CALCUL', progression: 65, message: 'Plan d’action : 6 actions priorisées' });
      at(8900, { etape: 'INTERPRETATION', progression: 72, message: 'Interprétation rédigée · chaque nombre vérifié' });
      at(10100, { etape: 'PDF', progression: 82, message: 'PDF généré : 6 pages · polices embarquées' });
      if (relecture) {
        at(11200, { etape: 'PDF', progression: 95, message: 'Rapport généré · en attente de la validation d’un conseiller avant tout envoi' });
        at(11800, { etape: 'EN_RELECTURE', progression: 95, message: '' });
      } else {
        at(11200, { etape: 'PDF', progression: 92, message: 'E-mail en cours d’envoi' });
        at(12400, { etape: 'ENVOYE', progression: 100, message: 'E-mail envoyé · ajouté à Mes diagnostics', niveau: 'ok' });
      }
    }
    return function () { timers.forEach(clearTimeout); };
  }

  window.CheckupAPI = API;
})();
