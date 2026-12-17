/*!
 * app-conseiller.js — tableau de bord des conseillers (connexion JWT, liste du jour, détail, actions).
 * En mode démo, les dépôts sont fictifs et avancent seuls ; en mode réel, la liste est rechargée toutes les 10 s.
 */
var API = window.CheckupAPI;
var MOCK = API.config.mock;
/* Libellés des courriers d'honoraires (valeurs renvoyées par l'API → texte lisible) */
var CH_TYPES = { HAUSSE: 'Hausse', MAINTIEN: 'Maintien', PROPOSITION: 'Proposition', FORMULES: 'Deux formules' };
var CH_SOCLE = { OFFERT: 'Offert', INCLUS: 'Inclus', NON_PRECISE: 'Non précisé' };
var CH_METHODES = { EMAIL: 'même e-mail', NCC: 'même NCC', NOM: 'nom proche', MANUEL: 'choix du cabinet' };
var CH_REPONSES = { accepte: 'Accepte', pris_connaissance: 'A pris connaissance', entretien: 'Veut un entretien', formule_a: 'Formule A', formule_b: 'Formule B' };
/* Honoraire 2027 calculé (objet `honoraire_calcule`) : d'où vient le chiffre d'affaires retenu */
var HON_SOURCES = { DECLARE: 'Chiffre d’affaires exact saisi dans le dossier', DOCUMENTS: 'Lu dans les documents déposés', SAISIE: 'Calculé sur les chiffres saisis dans le formulaire' };

class Component extends DCLogic {
  constructor(...a) {
    super(...a);
    this.timers = [];
    this.FLOW = ['EN_ATTENTE', 'LECTURE', 'MAPPING_IA', 'CALCUL', 'INTERPRETATION', 'PDF', 'ENVOYE'];
    this.STL = { A_COMPLETER: 'À compléter', A_VALIDER: 'À valider', EN_ATTENTE: 'En attente', LECTURE: 'Lecture', MAPPING_IA: 'Analyse IA', CALCUL: 'Calcul', INTERPRETATION: 'Interprétation', PDF: 'PDF', ENVOYE: 'Envoyé', ERREUR: 'Erreur' };
    this.K = window.CheckupFormulaire;
    /* view : 'liste' | 'completer' | 'satisfaction' | 'chartes' ; comp : dossier en cours de complétion ; sat : onglet Satisfaction ;
       ch : onglet « Chartes d'honoraires » (catalogue des courriers, import, brouillons NCC / e-mail) ; chx : action en cours sur le courrier d'un dossier */
    this.state = { logged: API.admin.isLogged(), lf: { mail: '', pw: '', code: '' }, pwShow: false, loginErr: null, loginBusy: false, filter: 'all', q: '', typeF: '', periode: 'tous', sansTests: true, selId: null, jobs: MOCK ? this.seed() : [], loading: false, toasts: [], logoutModal: false, busy: null, newId: null,
      view: 'liste', comp: null, sat: { loading: false, data: null, jour: '', type: '' },
      ch: { loading: false, list: null, err: null, q: '', files: [], importing: false, lot: '', result: null, draft: {}, saving: null },
      chx: { openId: null, pick: '', busyId: null, act: '', err: null, errId: null, regenId: null } };
  }
  golden() {
    return {
      alertes: [['Critique', 'FNE non activée'], ['Élevée', 'Trésorerie nette négative (−12,5 M)'], ['Moyenne', 'CMU déclarée en retard'], ['Info', 'Performance fragile (score < 60)']],
      plan: [['P1', 'Activer la facture normalisée électronique (FNE)', 'sell'], ['P2', 'Régulariser la CMU', 'rh'], ['P2', 'Plan de trésorerie à 13 semaines', 'compta'], ['P2', 'Ramener le délai clients à 60 j (+24,4 M)', 'sell'], ['P3', 'Allonger le délai fournisseurs (+10,2 M)', 'compta'], ['P3', 'Gagner 2 points de marge brute (+8,4 M d’EBE/an)', 'sell']]
    };
  }
  seed() {
    const g = this.golden();
    /* extra.ca : chiffre d'affaires exact saisi ; extra.docs / extra.src : chiffre d'affaires de l'analyse et sa source ; extra.act : honoraire actuel { montant, periode } ; honoraire calculé (démo) à partir de ces valeurs */
    const J = (ref, nom, type, secteur, eff, heure, statut, perf, conf, couv, ent, extra) => ({ id: ref, ref, nom, type, secteur, eff, heure, statut, perf, conf, couv, ent, dur: extra && extra.dur, indicatif: !!(extra && extra.ind), alertes: (extra && extra.al) || [], plan: (extra && extra.plan) || [], errMsg: extra && extra.err, final: extra && extra.final, manquants: (extra && extra.manq) || [], detail: extra && extra.detail, charte: (extra && extra.charte) || null, charte0: (extra && extra.charte) || null,
      caExact: extra && extra.ca != null ? extra.ca : null, caDocs: extra && extra.docs != null ? extra.docs : null, caSrc: (extra && extra.src) || null, honAct: (extra && extra.act) || null,
      honoraire: extra && extra.hon ? this.honNorm(API.admin.honoraireDemo(extra.ca, extra.docs, extra.src, type !== 'PROSPECT', extra.act), extra.ca) : null });
    /* Dépôt incomplet (démo) : seules quelques réponses sont renseignées, sans fichier ni chiffre */
    const incomplet = { formulaire: { raison_sociale: 'Boulangerie Cocody Plateau', secteur: 'Commerce et distribution', effectif: 9, type_client: 'PROSPECT', regime_fiscal: 'REEL_SIMPLIFIE', tranche_ca: '50_200', forme_juridique: 'SARL', activite: { detail: true }, dgi: 'A_JOUR', cnps: 'NE_SAIT_PAS', cmu: 'NE_SAIT_PAS', fne: 'NE_SAIT_PAS', obligations: { greffe_rccm: 'FAIT' }, financement: { credit: 'NON', besoin: 'EQUIPEMENT' }, cap_2027: { categorie: 'vendre_plus', phrase: 'Ouvrir un second point de vente à Yopougon.' } },
      contact: { nom: 'Mariam Traoré', email: 'mariam@exemple.ci', telephone: '0707070707' }, saisie_manuelle: null, champs_completes: [], documents: [], elements_manquants: ['Documents comptables ou chiffres'], satisfaction: { type: 'attentes', attentes_cabinet: ['comptabilite', 'paie'], comptable_actuel: 'aucun', souhaite_rdv: true } };
    /* Courriers d'honoraires (démo) : catalogue fictif de api.js, dossiers d'anciens clients à des stades différents */
    const cats = API.admin.chartesDemo(), cat = (n) => cats.find((c) => c.numero === n);
    const cand = (n, score) => ({ id: cat(n).id, reference: cat(n).reference, raison_sociale: cat(n).raison_sociale, score });
    const sans = (statut) => this.chObj(null, statut, statut === 'AUCUNE' ? 'MANUEL' : null, null);
    const repAccord = { code: 'formule_b', libelle: cat(3).coupon[1].libelle, le: '2026-12-16T10:41:00.000Z' };
    return [
      J('JPO-1612-026', 'Société Exemple Epsilon', 'ACTUEL', 'Commerce', 11, '11:12', 'A_COMPLETER', null, null, null, null, { manq: ['Documents comptables ou chiffres'], charte: this.chObj(cat(5), 'SUGGEREE', 'NCC', 1, { candidats: [cand(5, 1)] }), final: { perf: 58, conf: 66, couv: 80, al: [['Moyenne', 'CMU déclarée en retard']], plan: [['P2', 'Régulariser la CMU', 'rh']] } }),
      J('JPO-1612-023', 'Société Exemple Alpha', 'ACTUEL', 'Commerce', 18, '11:05', 'A_VALIDER', 62, 78, 90, null, { al: [['Moyenne', 'Délai clients 68 j']], plan: [['P2', 'Ramener le délai clients à 60 j', 'sell']], charte: this.chObj(cat(1), 'SUGGEREE', 'NOM', 0.86, { candidats: [cand(1, 0.86), cand(5, 0.62)] }), final: { perf: 62, conf: 78, couv: 90, al: [['Moyenne', 'Délai clients 68 j']], plan: [['P2', 'Ramener le délai clients à 60 j', 'sell']] } }),
      J('JPO-1612-024', 'Ets Exemple Bêta', 'REACTIVER', 'Services', 7, '10:48', 'A_VALIDER', 71, 85, 96, null, { al: [['Info', 'Secteur sans alerte majeure']], plan: [['P3', 'Gagner 2 points de marge brute', 'sell']], charte: this.chObj(cat(2), 'CONFIRMEE', 'EMAIL', 1), final: { perf: 71, conf: 85, couv: 96, al: [['Info', 'Secteur sans alerte majeure']], plan: [['P3', 'Gagner 2 points de marge brute', 'sell']] } }),
      J('JPO-1612-025', 'Groupe Exemple Gamma', 'ACTUEL', 'Industrie', 60, '10:12', 'ENVOYE', 66, 80, 98, null, { dur: '5 min 40', al: [['Moyenne', 'Masse salariale 34 % du CA']], plan: [['P3', 'Optimiser la masse salariale', 'rh']], charte: this.chObj(cat(3), 'CONFIRMEE', 'MANUEL', 1, { reponse: repAccord }) }),
      /* Honoraire 2027 calculé (démo) : un dossier par statut du bloc. 027 calculé sur le chiffre saisi (DECLARE), 028 calculé avec le minimum (DOCUMENTS), 029 sur devis (SAISIE, ancien client sans courrier),
         030 à calculer sans chiffre d'affaires (ABSENT), 031 à calculer car le chiffre saisi diverge des documents (ECART), 032 à calculer car le barème est inférieur à l'honoraire actuel (INFERIEUR_ACTUEL),
         033 calculé avec l'honoraire actuel connu (ligne « Honoraire actuel »). */
      J('JPO-1612-027', 'Société Exemple Kappa', 'PROSPECT', 'Services', 21, '10:41', 'A_VALIDER', 64, 77, 92, null, { al: [['Moyenne', 'Délai clients 63 j']], plan: [['P2', 'Ramener le délai clients à 60 j', 'sell']], ca: 125000000, docs: 120000000, src: 'DOCUMENTS', hon: true, final: { perf: 64, conf: 77, couv: 92, al: [['Moyenne', 'Délai clients 63 j']], plan: [['P2', 'Ramener le délai clients à 60 j', 'sell']] } }),
      J('JPO-1612-028', 'Ets Exemple Lambda', 'PROSPECT', 'Commerce', 4, '10:36', 'ENVOYE', 55, 70, 85, null, { dur: '5 min 12', al: [['Info', 'Petite structure : repères adaptés']], plan: [['P3', 'Plan de trésorerie à 13 semaines', 'compta']], docs: 4500000, src: 'DOCUMENTS', hon: true }),
      J('JPO-1612-029', 'Groupe Exemple Mu', 'ACTUEL', 'Industrie', 85, '10:31', 'A_VALIDER', 70, 82, 97, null, { al: [['Info', 'Masse salariale 29 % du CA']], plan: [['P3', 'Optimiser la masse salariale', 'rh']], charte: sans('AUCUNE'), docs: 340000000, src: 'SAISIE', hon: true, final: { perf: 70, conf: 82, couv: 97, al: [['Info', 'Masse salariale 29 % du CA']], plan: [['P3', 'Optimiser la masse salariale', 'rh']] } }),
      J('JPO-1612-030', 'Entreprise Exemple Nu', 'PROSPECT', 'Commerce', 6, '10:27', 'A_VALIDER', 52, 68, 84, null, { al: [['Moyenne', 'CMU : situation à vérifier']], plan: [['P2', 'Vérifier la situation CMU', 'rh']], hon: true, final: { perf: 52, conf: 68, couv: 84, al: [['Moyenne', 'CMU : situation à vérifier']], plan: [['P2', 'Vérifier la situation CMU', 'rh']] } }),
      J('JPO-1612-031', 'Cabinet Exemple Xi', 'PROSPECT', 'Services', 12, '10:22', 'A_VALIDER', 58, 73, 90, null, { al: [['Moyenne', 'Trésorerie tendue']], plan: [['P2', 'Plan de trésorerie à 13 semaines', 'compta']], ca: 120000000, docs: 90000000, src: 'DOCUMENTS', hon: true, final: { perf: 58, conf: 73, couv: 90, al: [['Moyenne', 'Trésorerie tendue']], plan: [['P2', 'Plan de trésorerie à 13 semaines', 'compta']] } }),
      J('JPO-1612-032', 'Société Exemple Omicron', 'ACTUEL', 'Commerce', 14, '10:17', 'A_VALIDER', 61, 75, 88, null, { al: [['Info', 'Charges fixes élevées pour la taille']], plan: [['P3', 'Revoir les charges fixes', 'compta']], charte: sans('AUCUNE'), ca: 5000000, docs: 5200000, src: 'DOCUMENTS', act: { montant: 100000, periode: 'M' }, hon: true, final: { perf: 61, conf: 75, couv: 88, al: [['Info', 'Charges fixes élevées pour la taille']], plan: [['P3', 'Revoir les charges fixes', 'compta']] } }),
      J('JPO-1612-033', 'Ets Exemple Pi', 'ACTUEL', 'Services', 18, '10:12', 'A_VALIDER', 67, 79, 93, null, { al: [['Info', 'Délai fournisseurs court']], plan: [['P3', 'Allonger le délai fournisseurs', 'compta']], charte: sans('AUCUNE'), ca: 60000000, docs: 62000000, src: 'DOCUMENTS', act: { montant: 40000, periode: 'M' }, hon: true, final: { perf: 67, conf: 79, couv: 93, al: [['Info', 'Délai fournisseurs court']], plan: [['P3', 'Allonger le délai fournisseurs', 'compta']] } }),
      J('JPO-1612-022', 'Boulangerie Cocody Plateau', 'PROSPECT', 'Commerce', 9, '11:25', 'A_COMPLETER', null, null, null, null, { manq: ['Documents comptables ou chiffres'], detail: incomplet, final: { perf: 59, conf: 62, couv: 78, al: [['Élevée', 'CNPS : situation inconnue']], plan: [['P2', 'Vérifier la situation CNPS', 'rh'], ['P3', 'Plan de trésorerie à 13 semaines', 'compta']] } }),
      J('JPO-1612-001', 'Société Lagunaire de Négoce', 'ACTUEL', 'Commerce', 32, '09:12', 'ENVOYE', 68, 84, 100, 'Fait', { dur: '4 min 58', al: [['Moyenne', 'Délai clients 71 j']], plan: [['P2', 'Ramener le délai clients à 60 j', 'sell'], ['P3', 'Gagner 2 points de marge brute', 'sell']], charte: sans('AUCUNE') }),
      J('JPO-1612-002', 'BTP Akwaba', 'PROSPECT', 'BTP', 58, '09:26', 'ENVOYE', 44, 59, 92, '10:30', { dur: '6 min 12', al: [['Critique', 'Régime plus léger que le CA ne le permet'], ['Élevée', 'CNPS en retard']], plan: [['P1', 'Activer la FNE', 'sell'], ['P2', 'Régulariser CNPS', 'rh'], ['P4', 'Stabiliser l’endettement', 'compta']] }),
      J('JPO-1612-003', 'Clinique Les Palmiers', 'REACTIVER', 'Santé', 41, '09:40', 'ERREUR', null, null, null, null, { err: 'OCR illisible : confiance globale 0,24 (seuil 0,30).', charte: sans('NON_TROUVEE') }),
      J('JPO-1612-004', 'Agro Bandama', 'ACTUEL', 'Agriculture', 120, '10:05', 'ENVOYE', 81, 96, 100, 'Fait', { dur: '5 min 21', al: [['Info', 'Masse salariale 31 % du CA']], plan: [['P3', 'Maintenir le délai clients sous 60 j', 'sell']], charte: sans('AUCUNE') }),
      J('JPO-1612-005', 'Transports Comoé', 'PROSPECT', 'Transport', 19, '10:18', 'ENVOYE', 36, 42, 58, null, { dur: '7 min 03', ind: true, al: [['Critique', 'Risque critique (score < 40)'], ['Critique', 'Capitaux propres négatifs'], ['Élevée', 'Risque de redressement (conformité < 50)']], plan: [['P1', 'Activer la FNE', 'sell'], ['P1', 'Reconstituer les capitaux propres', 'compta'], ['P2', 'Plan de trésorerie à 13 semaines', 'compta']] }),
      J('JPO-1612-006', 'Yopougon Conseil', 'PROSPECT', 'Services', 8, '10:34', 'ENVOYE', 57, 75, 88, '11:30', { dur: '5 min 05', al: [['Élevée', 'FNE en cours d’activation']], plan: [['P1', 'Finaliser l’activation FNE', 'sell'], ['P3', 'Allonger le délai fournisseurs', 'compta']] }),
      J('JPO-1612-007', 'Pharmacie du Plateau Sud', 'REACTIVER', 'Pharmacie', 14, '10:51', 'ENVOYE', 72, 90, 97, null, { dur: '4 min 40', al: [['Info', 'Secteur exempté de FNE']], plan: [['P2', 'Régulariser la DISA', 'rh']], charte: sans('AUCUNE') }),
      J('JPO-1612-017', 'Entreprise Exemple SARL', 'PROSPECT', 'Commerce', 24, '11:02', 'ENVOYE', 50, 75, 95, null, { dur: '5 min 22', al: g.alertes, plan: g.plan }),
      J('JPO-1612-018', 'Imprimerie San Pedro', 'PROSPECT', 'Industrie', 27, '11:14', 'CALCUL', null, null, null, null, { final: { perf: 63, conf: 71, couv: 90, al: [['Élevée', 'FNE non activée']], plan: [['P1', 'Activer la FNE', 'sell'], ['P3', 'Gagner 2 points de marge brute', 'sell']] } }),
      J('JPO-1612-019', 'Hôtel Assinie Lagune', 'ACTUEL', 'Hôtellerie', 46, '11:16', 'MAPPING_IA', null, null, null, null, { charte: sans('NON_TROUVEE'), final: { perf: 55, conf: 88, couv: 93, al: [['Moyenne', 'Masse salariale 38 % du CA']], plan: [['P3', 'Optimiser la masse salariale', 'rh']] } }),
      J('JPO-1612-020', 'Groupe Scolaire Les Étoiles', 'PROSPECT', 'Éducation', 35, '11:18', 'LECTURE', null, null, null, null, { final: { perf: 47, conf: 64, couv: 81, al: [['Élevée', 'ITS en retard']], plan: [['P2', 'Régulariser l’ITS', 'rh'], ['P2', 'Plan de trésorerie à 13 semaines', 'compta']] } })
    ];
  }
  /* Objet `charte` d'un dossier ancien client, tel que le renvoie la vue admin (démo) */
  chObj(cat, statut, methode, score, extra) {
    return { ancien_client: true, statut, methode: methode || null, score: score == null ? null : score, catalogue_id: cat ? cat.id : null, reference: cat ? cat.reference : null, raison_sociale: cat ? cat.raison_sociale : null,
      type_courrier: cat ? cat.type_courrier : null, honoraire_actuel: cat ? cat.honoraire_actuel : null, honoraire_2027: cat ? cat.honoraire_2027 : null, formules: cat ? cat.formules : null, date_effet: cat ? cat.date_effet : null,
      alertes: cat ? cat.alertes : [], candidats: [], coupon: cat ? cat.coupon : [], reponse: null, ...(extra || {}) };
  }
  componentDidMount() { if (this.state.logged) this.startLive(); }
  /* Mise en forme d'un dépôt renvoyé par GET /api/admin/diagnostics */
  fromApi(d) {
    const t = d.created_at ? new Date(d.created_at) : null;
    const ca = this.entierOuNull(d.ca_exact != null ? d.ca_exact : d.formulaire && d.formulaire.ca_exact);  /* chiffre d'affaires exact du dossier (liste ou détail) */
    const mod = (m) => { const x = (m || '').toLowerCase(); return x.includes('rh') ? 'rh' : x.includes('compta') ? 'compta' : x.includes('legal') ? 'legal' : x.includes('task') ? 'task' : 'sell'; };
    const niv = { critique: 'Critique', elevee: 'Élevée', 'élevée': 'Élevée', moyenne: 'Moyenne', info: 'Info' };
    return {
      id: d.id || d.job_id, ref: d.reference || d.ref || d.job_id || d.id, nom: d.nom_reel || d.entreprise || d.nom || '—',
      type: d.type_client || 'PROSPECT', secteur: d.secteur || '—', eff: d.effectif || '—',
      heure: d.heure || (t && !isNaN(t) ? String(t.getHours()).padStart(2, '0') + ':' + String(t.getMinutes()).padStart(2, '0') : '--:--'),
      cree: t && !isNaN(t) ? t.toISOString() : null, contact: (d.contact && d.contact.nom) || '',
      statut: d.statut || 'EN_ATTENTE', perf: d.score_performance ?? null, conf: d.score_conformite ?? null, couv: d.couverture_pct ?? null,
      /* entretien : toujours avec son jour (les jours de passage ne sont plus demandés) */
      ent: d.entretien_realise ? 'Fait' : d.rappel_effectue ? 'Rappelé' : (d.entretien ? (d.entretien_jour ? d.entretien_jour.slice(8) + '/12 ' : '') + d.entretien : null), indicatif: !!d.indicatif,
      alertes: (d.alertes || []).map((a) => Array.isArray(a) ? a : [niv[(a.niveau || '').toLowerCase()] || a.niveau || 'Info', a.texte || a.message || '']),
      plan: (d.plan_action || []).map((p) => Array.isArray(p) ? p : [p.priorite || p.prio, p.action, mod(p.module || p.outil)]),
      errMsg: d.erreur || null, journal: d.journal || null, auditApi: d.audit || null, manquants: d.elements_manquants || [], mode: d.mode_donnees || 'fichiers', planning: !!d.planning_disponible,
      charte: d.charte || null,
      honoraire: this.honNorm(d.honoraire_calcule, ca), caExact: ca
    };
  }
  /* Chiffre d'affaires exact d'une vue détail : formulaire stocké (clé `ca_exact`), à défaut `reponses.ca_exact` (nom employé par le contrat) */
  caDetail(det) { const f = det.formulaire || {}; return this.entierOuNull(f.ca_exact != null ? f.ca_exact : det.reponses && det.reponses.ca_exact != null ? det.reponses.ca_exact : det.ca_exact); }
  /* Ce qu'une vue détail apprend sur le dossier de la liste : chiffre d'affaires exact (absent de la liste) et honoraire calculé (null quand le serveur le masque) */
  patchDetail(det, j) { const ca = this.caDetail(det); return { caExact: ca, honoraire: det.honoraire_calcule !== undefined ? this.honNorm(det.honoraire_calcule, ca) : j.honoraire }; }
  /* Honoraire actuel d'une vue détail : { montant, periode 'M' | 'A' } ou null ; clé `formulaire.honoraire_actuel`, à défaut `reponses.honoraire_actuel` */
  haDetail(det) {
    const v = (det.formulaire && det.formulaire.honoraire_actuel) || (det.reponses && det.reponses.honoraire_actuel);
    const m = v && typeof v === 'object' ? this.entierOuNull(v.montant) : null;
    return m ? { montant: m, periode: v.periode === 'A' ? 'A' : 'M' } : null;
  }
  entierOuNull(v) { return v != null && v !== '' && Number.isFinite(Number(v)) ? Number(v) : null; }
  /* ---------- Honoraire 2027 calculé ---------- */
  /* `honoraire_calcule` d'une vue admin (null s'il y a un courrier confirmé ou si le rapport n'est pas généré) → objet sûr pour l'affichage ; null si forme inconnue.
     `caSaisi` : chiffre d'affaires exact du dossier au moment où cet honoraire est lu (le serveur ne le répète pas dans l'objet ; sert au texte du motif ECART). */
  honNorm(h, caSaisi) {
    if (!h || typeof h !== 'object' || !['CALCULE', 'SUR_DEVIS', 'A_CALCULER'].includes(h.statut)) return null;
    const n = (v) => this.entierOuNull(v);
    return { statut: h.statut, motif: h.motif || null, source: h.source || null, ca: n(h.ca), ca_documents: n(h.ca_documents), ecart_pct: n(h.ecart_pct), annuel: n(h.annuel), mensuel: n(h.mensuel),
      minimum_applique: !!h.minimum_applique, taux: n(h.taux), minimum: n(h.minimum), plafond: n(h.plafond), titre: typeof h.titre === 'string' ? h.titre : '',
      actuel_annuel: n(h.actuel_annuel), actuel_mensuel: n(h.actuel_mensuel), calcule_annuel: n(h.calcule_annuel), ca_saisi: n(caSaisi),
      socle_mensuel: n(h.socle_mensuel), total_mensuel: n(h.total_mensuel), total_annuel: n(h.total_annuel) };
  }
  nb(n) { return new Intl.NumberFormat('fr-FR').format(n).replace(/[  ]/g, ' '); }
  /* Intitulé court d'un honoraire calculé (info-bulle de la colonne « Charte ») */
  honTitre(h) {
    if (h.statut === 'CALCULE') return 'Honoraire 2027 calculé' + (h.annuel != null ? ' : ' + this.fcfa(h.annuel) + ' par an' : '');
    if (h.statut === 'SUR_DEVIS') return 'Honoraire 2027 sur devis : chiffre d’affaires au-delà du plafond du barème';
    return 'Honoraire 2027 à calculer : ' + (h.motif === 'ECART' ? 'chiffres d’affaires divergents' : h.motif === 'INFERIEUR_ACTUEL' ? 'le barème est inférieur à l’honoraire actuel' : 'aucun chiffre d’affaires trouvé');
  }
  /* Bloc « Honoraire 2027 calculé » d'un dossier (tiroir : pfx 'd', écran Compléter : pfx 'c'). */
  honBlock(h, pfx, statut) {
    if (!h) return { show: false };
    const caSaisi = h.ca_saisi;  /* « saisi » du motif ECART */
    const SI = (t) => t.replace(/ /g, '\u00A0'), F = (v) => SI(this.fcfa(v)), pct = (v) => String(Math.round(v * 10) / 10).replace('.', ',');
    const tp = h.taux != null ? Math.round(h.taux * 1000) / 10 : null;
    const bareme = tp != null && h.minimum != null ? String(tp).replace('.', ',') + '\u00A0% du chiffre d’affaires, minimum ' + SI(this.nb(h.minimum)) + '\u00A0F' : '';
    const [statL, statCls] = { CALCULE: ['Calculé', 'b-ok'], SUR_DEVIS: ['Sur devis', 'b-info'], A_CALCULER: ['À calculer', 'b-warn'] }[h.statut];
    const rows = [];
    const inferieur = h.statut === 'A_CALCULER' && h.motif === 'INFERIEUR_ACTUEL';
    if (h.statut !== 'A_CALCULER' || inferieur) {
      rows.push({ k: 'ca', l: 'Chiffre d’affaires retenu', v: h.ca != null ? F(h.ca) : '—' }, { k: 'src', l: 'Source', v: HON_SOURCES[h.source] || '—' });
      if (h.source === 'DECLARE' && h.ca_documents != null) rows.push({ k: 'doc', l: 'Chiffre d’affaires des documents', v: F(h.ca_documents) });
      if (h.statut === 'CALCULE' && bareme) rows.push({ k: 'bar', l: 'Barème', v: bareme });
    }
    /* Honoraire que le client paie aujourd'hui, s'il est connu (saisi par le client ou par le cabinet) */
    if (h.actuel_annuel != null) rows.push({ k: 'act', l: 'Honoraire actuel', v: F(h.actuel_annuel) + ' par an' + (h.actuel_mensuel != null ? ' (soit ' + F(h.actuel_mensuel) + ' par mois)' : '') });
    /* Socle des applications (10 000 F par mois) ajouté à l'honoraire calculé : absent des objets rangés avant le 17 décembre après-midi */
    if (h.statut === 'CALCULE' && h.total_mensuel != null) {
      if (h.socle_mensuel != null) rows.push({ k: 'soc', l: 'Socle des applications', v: F(h.socle_mensuel) + ' par mois' });
      rows.push({ k: 'tot', l: 'Total mensuel 2027, socle compris', v: F(h.total_mensuel) + (h.total_annuel != null ? ' (soit ' + F(h.total_annuel) + ' par an)' : '') });
    }
    if (h.statut !== 'A_CALCULER' && h.titre) rows.push({ k: 'tit', l: 'Intitulé dans le rapport', v: h.titre });
    const total = h.statut === 'CALCULE' && h.annuel != null;
    const dans = pfx === 'c' ? 'dans la section «\u00A0Activité\u00A0» ci-dessous' : 'dans «\u00A0Compléter le dossier\u00A0»';
    let text = '', hint = '';
    if (h.statut === 'SUR_DEVIS') {
      text = (h.plafond != null ? 'Au-delà de ' + (h.plafond % 1000000 === 0 ? h.plafond / 1000000 + ' M F' : F(h.plafond)) : 'Au-delà du plafond du barème') + ', honoraires sur devis.';
      hint = 'Aucun montant n’est indiqué au client.';
    } else if (h.statut === 'A_CALCULER' && h.motif === 'ECART') {
      text = 'Le chiffre d’affaires saisi' + (caSaisi != null ? ' (' + F(caSaisi) + ')' : '') + ' diffère de celui des documents' + (h.ca_documents != null ? ' (' + F(h.ca_documents) + ')' : '') + (h.ecart_pct != null ? ' de ' + pct(h.ecart_pct) + '\u00A0%' : '') + ' : vérifiez-le, corrigez-le ' + dans + ' puis régénérez le rapport.';
    } else if (inferieur) {
      text = 'Le calcul à ' + (tp != null ? String(tp).replace('.', ',') + '\u00A0%' : 'taux du barème') + ' (' + (h.calcule_annuel != null ? F(h.calcule_annuel) : '—') + ' par an) est inférieur à l’honoraire actuel (' + (h.actuel_annuel != null ? F(h.actuel_annuel) : '—') + ' par an) : rien n’est affiché au client, à traiter avec lui à l’entretien.';
    } else if (h.statut === 'A_CALCULER') {
      text = 'Aucun chiffre d’affaires trouvé.';
      hint = 'Indiquez le chiffre d’affaires exact ' + dans + ' (ou ajoutez le bilan), puis régénérez le rapport.';
    }
    if (h.statut !== 'A_CALCULER' && statut !== 'ENVOYE') hint = (hint ? hint + ' ' : '') + 'Calculé à la génération du rapport : après une correction du dossier, il réapparaît une fois le rapport régénéré.';
    return { show: true, hid: 'hon-' + pfx, statL, statCls, rows, hasRows: rows.length > 0, hasTotal: total, annuel: total ? F(h.annuel) : '', mensuel: total && h.mensuel != null ? 'soit ' + F(h.mensuel) + ' par mois' : '', hasMensuel: total && h.mensuel != null, min: !!h.minimum_applique,
      text, hasText: !!text, hint, hasHint: !!hint };
  }
  /* Démo : l'honoraire se recalcule à la génération du rapport, comme sur le serveur (jamais s'il y a un courrier confirmé) */
  honRecalcule(j) {
    if (j.charte && j.charte.statut === 'CONFIRMEE') return null;
    return this.honNorm(API.admin.honoraireDemo(j.caExact, j.caDocs, j.caSrc, j.type !== 'PROSPECT', j.honAct), j.caExact);
  }
  /* ---------- Compléter le dossier ---------- */
  nombre(v) { const t = String(v == null ? '' : v).replace(/\s/g, ''); if (t === '' || t === '-') return null; const n = Number(t); return Number.isFinite(n) ? Math.round(n) : null; }
  clone(o) { return JSON.parse(JSON.stringify(o)); }
  /* Valeur d'un champ du brouillon : 'activite.detail', 'obligations.it_contrats', 'chiffres.CA.N' (clé à plat) ou un champ simple */
  val(obj, p) { if (p.startsWith('chiffres.')) return (obj.chiffres || {})[p.slice(9)] || ''; const v = p.split('.').reduce((x, k) => (x == null ? undefined : x[k]), obj); return v == null ? '' : v; }
  /* Brouillon d'édition construit à partir du détail renvoyé par GET /api/admin/diagnostics/{id} */
  brouillon(det) {
    const f = det.formulaire || {}, c = det.contact || {}, sm = det.saisie_manuelle || {}, chiffres = {};
    ['N', 'N1'].forEach((an) => Object.keys(sm[an] || {}).forEach((k) => { chiffres[k + '.' + an] = String(sm[an][k]); }));
    const t = (v) => (v == null ? '' : String(v)), fin = f.financement || {}, cap = f.cap_2027 || {};
    return { raison_sociale: t(f.raison_sociale), ncc: t(f.ncc), secteur: t(f.secteur), effectif: t(f.effectif), commune: t(f.commune), contact_nom: t(c.nom), contact_telephone: t(c.telephone),
      forme_juridique: t(f.forme_juridique), tranche_ca: t(f.tranche_ca), ca_exact: this.K.CA_EXACT.grouper(String(this.caDetail(det) || '')), ha_montant: this.K.HONORAIRE_ACTUEL.grouper(String((this.haDetail(det) || {}).montant || '')), ha_periode: (this.haDetail(det) || {}).periode || 'M', regime_fiscal: t(f.regime_fiscal), factures_mois: t(f.factures_mois),
      activite: { ...(f.activite || {}) }, fne: t(f.fne), dgi: t(f.dgi), cnps: t(f.cnps), cmu: t(f.cmu), obligations: { ...(f.obligations || {}) },
      financement: { credit: t(fin.credit), mensualite: t(fin.mensualite), besoin: t(fin.besoin), montant: t(fin.montant), factures_attente: t(fin.factures_attente) },
      cap_2027: { categorie: t(cap.categorie), phrase: t(cap.phrase) }, chiffres };
  }
  /* Modifications du brouillon, au format du PATCH /api/admin/diagnostics/{id}/reponses ; null si rien n'a changé */
  diff(d, o) {
    const rep = {}, same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    ['raison_sociale', 'ncc', 'secteur', 'commune', 'contact_nom', 'contact_telephone', 'forme_juridique', 'tranche_ca', 'regime_fiscal', 'factures_mois', 'fne'].forEach((k) => { if (d[k] !== o[k]) rep[k] = d[k] === '' ? null : d[k]; });
    if (d.effectif !== o.effectif) rep.effectif = d.effectif === '' ? null : Number(d.effectif);
    /* Chiffre d'affaires exact : entier ou null (efface) ; vide et 0 sont la même chose, comme sur le serveur */
    const ca = this.K.CA_EXACT.nombre(d.ca_exact);
    if (ca !== this.K.CA_EXACT.nombre(o.ca_exact)) rep.ca_exact = ca;
    /* Honoraire actuel : { montant, periode } ou null (efface) ; sans montant, la période ne compte pas */
    const ha = this.K.HONORAIRE_ACTUEL.valeur(d.ha_montant, d.ha_periode);
    if (!same(ha, this.K.HONORAIRE_ACTUEL.valeur(o.ha_montant, o.ha_periode))) rep.honoraire_actuel = ha;
    ['dgi', 'cnps', 'cmu'].forEach((k) => { if (d[k] !== o[k]) rep['statut_' + k] = d[k] || null; });
    if (!same(d.activite, o.activite)) { rep.activite = d.activite; rep.tva_exoneree = !!d.activite.tva_exoneree; }
    /* Obligations : seules les réponses changées sont envoyées ; '' efface une réponse (le serveur fusionne clé par clé) */
    const obl = {};
    new Set([...Object.keys(d.obligations), ...Object.keys(o.obligations)]).forEach((k) => { if ((d.obligations[k] || '') !== (o.obligations[k] || '')) obl[k] = d.obligations[k] || ''; });
    if (Object.keys(obl).length) rep.obligations = obl;
    if (!same(d.financement, o.financement)) { const x = d.financement; rep.financement = { credit: x.credit || null, mensualite: this.nombre(x.mensualite), besoin: x.besoin || null, montant: this.nombre(x.montant), factures_attente: x.factures_attente || null }; }
    if (!same(d.cap_2027, o.cap_2027)) rep.cap_2027 = { categorie: d.cap_2027.categorie || null, phrase: d.cap_2027.phrase.trim() || null };
    let saisie = null;
    if (!same(d.chiffres, o.chiffres)) {  /* seuls les postes changés partent ; null efface un montant (le serveur fusionne poste par poste) */
      saisie = { N: {}, N1: {} };
      new Set([...Object.keys(d.chiffres), ...Object.keys(o.chiffres)]).forEach((k) => { if ((d.chiffres[k] || '') === (o.chiffres[k] || '')) return; const [poste, an] = k.split('.'); saisie[an][poste] = this.nombre(d.chiffres[k]); });
    }
    if (!Object.keys(rep).length && !saisie) return null;
    return saisie ? { reponses: rep, saisie_manuelle: saisie } : { reponses: rep };
  }
  /* Chemins modifiés entre deux brouillons (démo : le serveur tient le même registre dans champs_completes) */
  chemins(d, o) {
    const plat = (x) => { const out = {}; const rec = (v, p) => { if (v && typeof v === 'object') Object.keys(v).forEach((k) => rec(v[k], p ? p + '.' + k : k)); else out[p] = v; }; rec({ ...x, chiffres: undefined }, ''); Object.keys(x.chiffres || {}).forEach((k) => { const [poste, an] = k.split('.'); out['saisie_manuelle.' + an + '.' + poste] = x.chiffres[k]; }); return out; };
    const a = plat(d), b = plat(o), ks = new Set([...Object.keys(a), ...Object.keys(b)]);
    const serveur = { 'activite.tva_exoneree': 'tva_exoneree', dgi: 'statut_dgi', cnps: 'statut_cnps', cmu: 'statut_cmu', ha_montant: 'honoraire_actuel', ha_periode: 'honoraire_actuel' };  /* mêmes noms que le registre champs_completes du serveur */
    return [...new Set([...ks].filter((k) => k !== 'chiffres' && (a[k] || '') !== (b[k] || '')).map((k) => serveur[k] || k))];
  }
  /* Libellé lisible d'un champ du registre champs_completes ('obligations.greffe_rccm', 'saisie_manuelle.N.CA'…) */
  libelle(champ) {
    const K = this.K, simple = { raison_sociale: 'Raison sociale', ncc: 'NCC', secteur: 'Secteur d’activité', effectif: 'Nombre de salariés', commune: 'Commune', contact_nom: 'Nom du contact', contact_telephone: 'Téléphone du contact', forme_juridique: 'Forme juridique', tranche_ca: 'Chiffre d’affaires', ca_exact: 'Chiffre d’affaires exact', honoraire_actuel: 'Honoraire actuel', regime_fiscal: 'Régime fiscal', factures_mois: 'Factures par mois', tva_exoneree: 'Exonéré de TVA', 'financement.credit': 'Crédit en cours', 'financement.mensualite': 'Mensualité', 'financement.besoin': 'Besoin de financement', 'financement.montant': 'Montant du besoin', 'financement.factures_attente': 'Factures en attente', 'cap_2027.categorie': 'Priorité 2027', 'cap_2027.phrase': 'Objectif 2027' };
    if (simple[champ]) return simple[champ];
    const code = champ.startsWith('obligations.') ? champ.slice(12) : ['statut_dgi', 'statut_cnps', 'statut_cmu', 'fne'].includes(champ) ? champ.replace('statut_', '') : null;
    const row = code && K.OBL_BLOCS.flatMap((b) => b.rows).find((r) => r[0] === code);
    if (row) return row[1];
    const act = champ.startsWith('activite.') && K.ACT.find((x) => x[0] === champ.slice(9));
    if (act) return act[1];
    const m = champ.match(/^saisie_manuelle\.(N1?)\.(\w+)$/), poste = m && K.CHIFFRES.flatMap((g) => g.rows).find((r) => r[0] === m[2]);
    if (m) return (poste ? poste[1] : m[2]) + (m[1] === 'N' ? ' (année N)' : ' (année N-1)');
    return champ;
  }
  valeur(v) {
    if (v == null || v === '') return '—';
    const L = { FAIT: 'Fait', PAS_FAIT: 'Pas fait', NE_SAIT_PAS: 'Ne sait pas', PAS_CONCERNE: 'Pas concerné', A_JOUR: 'À jour', EN_RETARD: 'En retard', ACTIVE: 'Activée', NON_ACTIVE: 'Pas encore', EN_COURS_ACTIVATION: 'En cours', NON_APPLICABLE: 'Non applicable', OUI: 'Oui', NON: 'Non', true: 'Oui', false: 'Non' };
    return L[String(v)] || String(v);
  }
  /* Valeur d'un champ du registre champs_completes ; le chiffre d'affaires exact s'affiche en F CFA */
  valeurChamp(champ, v) {
    if (champ === 'honoraire_actuel' && v && typeof v === 'object' && this.entierOuNull(v.montant)) return this.fcfa(Number(v.montant)) + (v.periode === 'A' ? ' par an' : ' par mois');
    return this.valeurSimple(champ, v);
  }
  valeurSimple(champ, v) { return champ === 'ca_exact' && v != null && v !== '' && Number.isFinite(Number(String(v).replace(/\s/g, ''))) ? this.fcfa(Number(String(v).replace(/\s/g, ''))) : this.valeur(v); }
  detailDemo(j) {
    const base = j.detail || { formulaire: { raison_sociale: j.nom, secteur: j.secteur, effectif: j.eff, type_client: j.type, activite: {}, obligations: {}, financement: {}, cap_2027: {} }, contact: {}, saisie_manuelle: null, champs_completes: [], documents: [], elements_manquants: j.manquants || [] };
    return { ...base, formulaire: { ...base.formulaire, ca_exact: j.caExact != null ? j.caExact : null, honoraire_actuel: j.honAct || null } };  /* chiffre d'affaires exact du dossier fictif (enregistré par « Compléter ») */
  }
  openComp(id) {
    const j = this.state.jobs.find((x) => x.id === id);
    if (!j) return;
    this.setState((st) => ({ view: 'completer', selId: null, chx: { ...st.chx, openId: null, err: null, errId: null }, comp: { id, loading: true, ref: j.ref, nom: j.nom, statut: j.statut, d: null, o: null, champs: [], docs: [], manquants: j.manquants || [], busy: null, avis: null, valide: null, charte: j.charte || null, honoraire: j.honoraire || null, caErr: '', haErr: '' } }));
    if (j.charte) this.chCatalogue();
    window.scrollTo({ top: 0 });
    const done = (det) => { const d = this.brouillon(det); this.setState((st) => ({ comp: { ...st.comp, loading: false, d, o: this.clone(d), champs: det.champs_completes || [], docs: det.documents || [], lu: !!det.lecture_documents, manquants: det.elements_manquants || [], statut: det.statut || st.comp.statut, avis: det.satisfaction || null, valide: det.valide_par || null, charte: det.charte !== undefined ? det.charte : st.comp.charte, honoraire: det.honoraire_calcule !== undefined ? this.honNorm(det.honoraire_calcule, this.caDetail(det)) : st.comp.honoraire } })); };
    if (MOCK) { done(this.detailDemo(j)); return; }
    API.admin.detail(id).then(done).catch((err) => { this.toast('bad', 'Dossier indisponible', err.message); this.setState({ view: 'liste', comp: null }); });
  }
  closeComp() { this.setState((st) => ({ view: 'liste', comp: null, chx: { ...st.chx, openId: null } })); }
  /* Mise à jour de l'état du dossier à partir d'une vue détail renvoyée par le serveur */
  appliqueDetail(det, extra) {
    const d = this.brouillon(det);
    this.setState((st) => ({ comp: { ...st.comp, d, o: this.clone(d), champs: det.champs_completes || [], docs: det.documents || [], lu: !!det.lecture_documents, manquants: det.elements_manquants || [], statut: det.statut || st.comp.statut, avis: det.satisfaction || st.comp.avis, valide: det.valide_par || null, busy: null, charte: det.charte !== undefined ? det.charte : st.comp.charte, honoraire: det.honoraire_calcule !== undefined ? this.honNorm(det.honoraire_calcule, this.caDetail(det)) : st.comp.honoraire, caErr: '', haErr: '', ...(extra || {}) }, jobs: st.jobs.map((j) => (j.id === st.comp.id ? { ...j, ...this.patchDetail(det, j) } : j)) }));
  }
  setD(p, v, bascule) {
    this.setState((s) => {
      const d = this.clone(s.comp.d);
      if (p.startsWith('chiffres.')) { const k = p.slice(9), neg = /^\s*-/.test(v); d.chiffres[k] = (neg ? '-' : '') + String(v).replace(/[^\d\s]/g, ''); }
      else { const parts = p.split('.'); let node = d; for (let i = 0; i < parts.length - 1; i++) { node[parts[i]] = node[parts[i]] || {}; node = node[parts[i]]; } const k = parts[parts.length - 1]; node[k] = bascule && node[k] === v ? '' : v; }
      return { comp: { ...s.comp, d } };
    });
  }
  /* Chiffre d'affaires exact : séparateurs de milliers pendant la frappe, curseur conservé, message sans bloquer l'enregistrement */
  setCaExact(e) {
    const r = this.K.CA_EXACT.saisie(e.target, this.state.comp.d.ca_exact);
    this.setState((s) => ({ comp: { ...s.comp, d: { ...s.comp.d, ca_exact: r.texte }, caErr: r.erreur } }), r.apres);
  }
  /* Honoraire actuel : mêmes séparateurs de milliers et mêmes contrôles que le chiffre d'affaires exact */
  setHonAct(e) {
    const r = this.K.HONORAIRE_ACTUEL.saisie(e.target, this.state.comp.d.ha_montant);
    this.setState((s) => ({ comp: { ...s.comp, d: { ...s.comp.d, ha_montant: r.texte }, haErr: r.erreur } }), r.apres);
  }
  /* Enregistre les changements ; renvoie une promesse (résolue sans appel si rien n'a changé) */
  saveComp(silencieux) {
    const c = this.state.comp, body = this.diff(c.d, c.o);
    if (!body) { if (!silencieux) this.toast('info', 'Rien à enregistrer', 'Aucune réponse n’a été modifiée.'); return Promise.resolve(); }
    this.setState((st) => ({ comp: { ...st.comp, busy: 'save' } }));
    if (MOCK) {
      const chemins = this.chemins(c.d, c.o), le = new Date().toISOString(), a = this.nombre.bind(this);
      const champs = [...c.champs, ...chemins.map((champ) => ({ champ, ancienne: null, nouvelle: null, par: 'vous', le }))];
      const aDesChiffres = Object.values(c.d.chiffres).some((v) => a(v) != null) || c.docs.length > 0;
      /* Comme le serveur : un rapport déjà généré dont les réponses changent repasse « à compléter » (rapport à régénérer) */
      const regen = c.statut === 'A_VALIDER' && chemins.length > 0, base = aDesChiffres ? [] : c.manquants;
      const maj = { ...c, champs, o: this.clone(c.d), statut: regen ? 'A_COMPLETER' : c.statut, manquants: regen && !base.includes('Rapport à régénérer') ? [...base, 'Rapport à régénérer'] : base, honoraire: regen ? null : c.honoraire, busy: null };
      const ca = this.K.CA_EXACT.nombre(c.d.ca_exact), honAct = this.K.HONORAIRE_ACTUEL.valeur(c.d.ha_montant, c.d.ha_periode);
      this.setState({ comp: maj, jobs: this.state.jobs.map((j) => (j.id === c.id ? { ...j, statut: maj.statut, caExact: ca, honAct, honoraire: maj.honoraire, manquants: maj.manquants, detail: { ...this.detailDemo({ ...j, caExact: ca, honAct }), elements_manquants: maj.manquants, champs_completes: champs } } : j)) });
      if (!silencieux) this.toast('ok', 'Compléments enregistrés', chemins.length + ' champ(s) marqué(s) « complété par le cabinet ».');
      return Promise.resolve();
    }
    return API.admin.completer(c.id, body).then((det) => { this.appliqueDetail(det); if (!silencieux) this.toast('ok', 'Compléments enregistrés', 'Tracés dans le journal d’audit.'); this.load(); })
      .catch((err) => { this.setState((st) => ({ comp: { ...st.comp, busy: null } })); this.toast('bad', 'Enregistrement impossible', err.message); throw err; });
  }
  addDocs(files) {
    const c = this.state.comp, list = Array.from(files || []);
    if (!list.length) return;
    this.setState((st) => ({ comp: { ...st.comp, busy: 'docs' } }));
    if (MOCK) {
      const docs = [...c.docs, ...list.map((f, i) => ({ id: 'd' + Date.now() + i, nom: f.name, taille: f.size, ajoute_par: 'cabinet' }))];
      this.setState({ comp: { ...c, docs, manquants: [], busy: null }, jobs: this.state.jobs.map((j) => (j.id === c.id ? { ...j, manquants: [], detail: { ...this.detailDemo(j), documents: docs } } : j)) });
      this.toast('ok', 'Documents ajoutés', list.length + ' fichier(s) rattaché(s) au dossier.');
      return;
    }
    API.admin.ajouterDocuments(c.id, list).then((det) => { this.setState((st) => ({ comp: { ...st.comp, docs: det.documents || [], lu: !!det.lecture_documents, manquants: det.elements_manquants || [], statut: det.statut || st.comp.statut, busy: null } })); this.toast('ok', 'Documents ajoutés', list.length + ' fichier(s) rattaché(s) au dossier.'); this.load(); })
      .catch((err) => { this.setState((st) => ({ comp: { ...st.comp, busy: null } })); this.toast('bad', 'Ajout impossible', err.message); });
  }
  generer() {
    const c = this.state.comp;
    if (c.statut === 'ENVOYE' && !window.confirm('Ce rapport a déjà été envoyé au client. Le générer à nouveau ? Il faudra ensuite le relire et valider un nouvel envoi.')) return;
    this.saveComp(true).then(() => {
      this.setState((st) => ({ comp: { ...st.comp, busy: 'gen' } }));
      if (MOCK) {
        this.later(() => {
          const j = this.state.jobs.find((x) => x.id === c.id), fin = (j && j.final) || { perf: 60, conf: 70, couv: 80, al: [], plan: [] };
          const hon = j ? this.honRecalcule(j) : null;  /* l'honoraire calculé se met à jour à chaque génération du rapport */
          this.setState({ comp: { ...this.state.comp, statut: 'A_VALIDER', manquants: [], honoraire: hon, busy: null }, jobs: this.state.jobs.map((x) => (x.id === c.id ? { ...x, statut: 'A_VALIDER', perf: fin.perf, conf: fin.conf, couv: fin.couv, alertes: fin.al, plan: fin.plan, manquants: [], honoraire: hon } : x)) });
          this.toast('ok', 'Rapport généré', 'Relisez-le puis validez l’envoi au client.');
        }, 1600);
        return;
      }
      API.admin.generer(c.id).then((det) => { this.appliqueDetail(det); this.toast('ok', 'Rapport généré', 'Relisez-le puis validez l’envoi au client.'); this.load(); })
        .catch((err) => { this.setState((st) => ({ comp: { ...st.comp, busy: null } })); this.toast('bad', 'Génération impossible', err.message); });
    }).catch(() => {});
  }
  validerEnvoi(id) {
    const c = this.state.comp, job = this.state.jobs.find((x) => x.id === id), blocage = this.chBlocage(c && c.id === id && c.charte !== undefined ? c.charte : job && job.charte);
    if (blocage) { this.toast('bad', 'Courrier d’honoraires à traiter', blocage); return; }
    this.setState({ busy: 'valider' });
    if (MOCK) {
      this.later(() => { this.setState((st) => ({ busy: null, view: 'liste', comp: null, jobs: st.jobs.map((j) => (j.id === id ? { ...j, statut: 'ENVOYE' } : j)) })); this.toast('ok', 'Rapport envoyé', 'Le client le reçoit par e-mail ; le cabinet est en copie.'); }, 900);
      return;
    }
    API.admin.validerEnvoi(id).then(() => { this.setState({ busy: null, view: 'liste', comp: null }); this.toast('ok', 'Rapport envoyé', 'Le client le reçoit par e-mail ; le cabinet est en copie.'); this.load(); })
      .catch((err) => {
        this.setState({ busy: null });
        if (err.status === 409 && /charte_a_traiter/.test(JSON.stringify(err.data || {}) + ' ' + err.message)) { this.toast('bad', 'Courrier d’honoraires à traiter', 'Confirmez le courrier de ce client (ou indiquez qu’il n’y en a pas) avant de valider l’envoi.'); this.chSync(id); this.load(); return; }
        this.toast('bad', 'Envoi impossible', err.message);
      });
  }
  /* Ouvre le détail : journal et audit réels lus sur l'API */
  /* ---------- Courriers d'honoraires 2027 ---------- */
  fcfa(n) { return n == null ? '—' : new Intl.NumberFormat('fr-FR').format(n).replace(/[  ]/g, ' ') + ' F CFA'; }
  dateFr(iso) {
    const m = String(iso || '').match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (!m) return iso ? String(iso) : '—';
    const mois = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre'];
    return (Number(m[3]) === 1 ? '1er' : Number(m[3])) + ' ' + mois[Number(m[2]) - 1] + ' ' + m[1];
  }
  /* « 17/12 14:32 » : date et heure d'un horodatage du serveur ; '--' s'il manque */
  dateHeure(iso) { if (!iso) return '--'; const t = new Date(iso); return isNaN(t) ? '--' : String(t.getDate()).padStart(2, '0') + '/' + String(t.getMonth() + 1).padStart(2, '0') + ' ' + String(t.getHours()).padStart(2, '0') + ':' + String(t.getMinutes()).padStart(2, '0'); }
  /* Jour de dépôt « AAAA-MM-JJ » (heure locale du navigateur, celle d'Abidjan au stand) */
  jourDepot(j) { if (!j.cree) return ''; const t = new Date(j.cree); return t.getFullYear() + '-' + String(t.getMonth() + 1).padStart(2, '0') + '-' + String(t.getDate()).padStart(2, '0'); }
  /* Dossier de test : le nom de l'entreprise ou du contact contient « test » ou « e2e », ou l'entreprise est le cabinet lui-même */
  estTest(j) {
    const n = (s) => (s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
    const nom = n(j.nom), contact = n(j.contact);
    return /\btests?\b|e2e/.test(nom) || /\btests?\b|testeur|e2e/.test(contact) || /^\s*dc[\s-]*knowing\b/.test(nom);
  }
  leFr(iso) { const t = new Date(iso); return isNaN(t) ? '' : 'le ' + String(t.getDate()).padStart(2, '0') + '/' + String(t.getMonth() + 1).padStart(2, '0') + ' à ' + String(t.getHours()).padStart(2, '0') + ':' + String(t.getMinutes()).padStart(2, '0'); }
  refFichier(ref) { return String(ref || 'courrier').replace(/n°/gi, '').replace(/[^A-Za-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'courrier'; }
  catById(id) { return id ? (this.state.ch.list || []).find((c) => c.id === id) || null : null; }
  statutDe(id) { const c = this.state.comp, j = this.state.jobs.find((x) => x.id === id); return c && c.id === id ? c.statut : j ? j.statut : null; }
  /* Honoraire actuel → 2027, ou formules A/B : lignes { l, v, t } (t = texte d'une cellule de tableau) */
  ligneHon(o) {
    const f = Array.isArray(o.formules) ? o.formules : [];
    if (f.length) {
      const out = o.honoraire_actuel != null ? [{ l: 'Honoraire actuel', v: this.fcfa(o.honoraire_actuel) }] : [];
      f.forEach((x) => out.push({ l: 'Formule ' + x.code + (x.libelle ? ' · ' + x.libelle : ''), v: this.fcfa(x.montant) }));
      return out.map((x, k) => ({ ...x, k: 'h' + k, t: x.l + ' : ' + x.v }));
    }
    const v = (o.honoraire_actuel != null ? this.fcfa(o.honoraire_actuel) : '—') + ' → ' + (o.honoraire_2027 != null ? this.fcfa(o.honoraire_2027) : '—');
    return [{ k: 'h0', l: 'Honoraire actuel → 2027', v, t: v }];
  }
  alertesTxt(list) { return (list || []).map((a, i) => ({ k: i, t: typeof a === 'string' ? a : (a && (a.message || a.texte)) || '' })).filter((a) => a.t); }
  /* Un ancien client dont le courrier n'est ni confirmé ni écarté ne peut pas être validé : renvoie la raison, ou '' */
  chBlocage(c) {
    if (!c || c.ancien_client === false) return '';
    if (c.statut === 'SUGGEREE') return 'Courrier d’honoraires à confirmer : confirmez le courrier proposé, choisissez-en un autre ou indiquez qu’il n’y en a pas, avant de valider l’envoi.';
    if (c.statut === 'NON_TROUVEE') return 'Aucun courrier d’honoraires trouvé : choisissez-en un dans le catalogue ou indiquez qu’il n’y en a pas, avant de valider l’envoi.';
    return '';
  }
  aTraiter(j) { const c = j.charte; return !!c && c.ancien_client !== false && (c.statut === 'SUGGEREE' || c.statut === 'NON_TROUVEE') && j.statut !== 'ENVOYE'; }
  /* Bloc « Courrier d'honoraires 2027 » d'un dossier (tiroir : pfx 'd', écran Compléter : pfx 'c') */
  chBlock(id, statut, c, pfx) {
    if (!c) return { show: false };
    const x = this.state.chx, ro = API.admin.role() === 'lecture', stat = c.statut, cat = this.catById(c.catalogue_id);
    const bloque = statut === 'ENVOYE' ? 'sent' : ro ? 'ro' : this.FLOW.indexOf(statut) >= 0 ? 'run' : '';
    const busy = x.busyId === id, open = x.openId === id && !bloque;
    const [statL, statCls] = { SUGGEREE: ['Courrier trouvé : à confirmer', 'b-warn'], CONFIRMEE: ['Courrier confirmé', 'b-ok'], AUCUNE: ['Aucun courrier', 'b-info'], NON_TROUVEE: ['Aucun courrier trouvé', 'b-bad'] }[stat] || [stat || '—', ''];
    const pct = c.score != null ? Math.round(c.score * 100) : null, met = CH_METHODES[c.methode];
    const matchL = stat === 'SUGGEREE' ? 'Correspondance ' + (pct != null ? pct + ' %' : 'à vérifier') + (met ? ' · ' + met : '') : stat === 'CONFIRMEE' && met ? 'Rattachement : ' + met : '';
    const hasC = (stat === 'SUGGEREE' || stat === 'CONFIRMEE') && !!c.reference;
    const rows = [];
    if (hasC) {
      rows.push({ k: 'ref', l: 'Référence', v: c.reference }, { k: 'soc', l: 'Société', v: c.raison_sociale || '—' });
      if (cat || c.attention !== undefined) rows.push({ k: 'att', l: 'Interlocuteur', v: (cat ? cat.attention : c.attention) || 'La Direction' });
      rows.push({ k: 'typ', l: 'Type de courrier', v: CH_TYPES[c.type_courrier] || c.type_courrier || '—' }, ...this.ligneHon(c), { k: 'eff', l: 'Date d’effet', v: this.dateFr(c.date_effet) });
    }
    const alertes = hasC ? this.alertesTxt(c.alertes) : [];
    const rep = c.reponse || null;
    const expl = stat === 'AUCUNE' ? 'Ce client ne recevra pas de courrier : la page 5 du rapport reste inchangée.' : stat === 'NON_TROUVEE' ? 'Aucun courrier du catalogue ne correspond à cette entreprise (e-mail, NCC ou nom).' : '';
    const info = bloque === 'sent' ? 'Dossier déjà envoyé : le courrier ne peut plus être modifié.' : bloque === 'ro' ? 'Lecture seule : votre compte ne peut pas modifier le courrier.' : bloque === 'run' ? 'Traitement en cours : le courrier pourra être confirmé quand le rapport sera généré.' : '';
    const act = (k, l, cls, fn, off) => ({ k, l, cls: cls + (busy && x.act === k ? ' loading' : ''), pick: fn, dis: busy || !!off });
    const acts = [];
    if (!bloque) {
      const conf = () => this.chAction(id, { action: 'confirmer', catalogue_id: c.catalogue_id }, 'conf'), autre = () => this.chOuvre(id), aucune = () => this.chAction(id, { action: 'aucune' }, 'aucune'), reinit = () => this.chAction(id, { action: 'reinitialiser' }, 'reinit');
      if (stat === 'SUGGEREE') acts.push(act('conf', 'Confirmer ce courrier', 'btn-p', conf, !c.catalogue_id), act('autre', 'Choisir un autre courrier', 'btn-g', autre), act('aucune', 'Aucun courrier pour ce client', 'btn-g', aucune));
      else if (stat === 'NON_TROUVEE') acts.push(act('autre', 'Choisir un courrier', 'btn-p', autre), act('aucune', 'Aucun courrier pour ce client', 'btn-g', aucune));
      else if (stat === 'CONFIRMEE') acts.push(act('autre', 'Choisir un autre courrier', 'btn-g', autre), act('aucune', 'Aucun courrier pour ce client', 'btn-g', aucune), act('reinit', 'Réinitialiser', 'btn-g', reinit));
      else if (stat === 'AUCUNE') acts.push(act('autre', 'Choisir un courrier', 'btn-g', autre), act('reinit', 'Réinitialiser', 'btn-g', reinit));
    }
    if (hasC && c.catalogue_id) acts.push({ k: 'voir', l: 'Voir le courrier', cls: 'btn-t', pick: () => this.chVoir(id, c), dis: false });
    return { show: true, hid: 'chb-' + pfx, statL, statCls, matchL, hasMatch: !!matchL, expl, hasExpl: !!expl, rows, hasRows: rows.length > 0, alertes, hasAlertes: alertes.length > 0,
      hasRep: !!rep, repL: rep ? rep.libelle : '', repLe: rep ? 'Réponse enregistrée ' + this.leFr(rep.le) : '',
      regen: x.regenId === id && statut === 'A_COMPLETER', info, hasInfo: !!info, acts, hasActs: acts.length > 0,
      chooser: open ? this.chChooser(id, c) : { open: false }, err: x.errId === id ? x.err : '', hasErr: x.errId === id && !!x.err };
  }
  /* Liste de choix : les courriers proposés (candidats) d'abord, puis le reste du catalogue ; le courrier déjà retenu est exclu */
  chChooser(id, c) {
    const x = this.state.chx, ch = this.state.ch, list = ch.list || [], j = this.state.jobs.find((y) => y.id === id), ref = j ? j.ref : '';
    const seen = new Set(c.catalogue_id ? [c.catalogue_id] : []);
    const rattache = (k) => { const e = list.find((y) => y.id === k.id), autres = e ? (e.dossiers || []).filter((r) => r !== ref) : []; return autres.length ? ' · déjà rattaché à ' + autres.join(', ') : ''; };
    const lab = (k, sc) => (k.reference || '') + ' — ' + (k.raison_sociale || '') + (sc != null ? ' (' + Math.round(sc * 100) + ' %)' : '');
    const chargement = ch.loading && !list.length;
    const opts = [{ k: 'none', v: '', t: chargement ? 'Chargement du catalogue…' : 'Choisir un courrier…' }];
    (c.candidats || []).forEach((k) => { if (seen.has(k.id)) return; seen.add(k.id); opts.push({ k: 'o' + k.id, v: k.id, t: 'Proposé · ' + lab(k, k.score) + rattache(k) }); });
    list.forEach((k) => { if (seen.has(k.id)) return; seen.add(k.id); opts.push({ k: 'o' + k.id, v: k.id, t: lab(k) + rattache(k) }); });
    const note = chargement ? '' : !list.length ? (ch.err ? 'Le catalogue n’a pas pu être chargé : seuls les courriers proposés sont listés.' : 'Le catalogue est vide : importez les courriers depuis l’onglet « Chartes d’honoraires ».') : '';
    const busy = x.busyId === id;
    return { open: true, opts, pick: x.pick, on: (e) => { const v = e.target.value; this.setState((st) => ({ chx: { ...st.chx, pick: v, err: null, errId: null } })); },
      note, hasNote: !!note, useDis: !x.pick || busy, useCls: busy && x.act === 'use' ? 'loading' : '', cancel: () => this.chFerme(), use: () => this.chAction(id, { action: 'confirmer', catalogue_id: x.pick }, 'use') };
  }
  chOuvre(id) {
    this.setState((st) => ({ chx: { ...st.chx, openId: id, pick: '', err: null, errId: null } }));
    this.chCatalogue();
  }
  /* Charge le catalogue une fois (liste de choix, interlocuteur du courrier proposé) */
  chCatalogue() { if (!this.state.ch.list && !this.state.ch.loading) this.loadChartes(true); }
  chFerme() { this.setState((st) => ({ chx: { ...st.chx, openId: null, pick: '' } })); }
  chVoir(id, c) {
    if (MOCK) { this.toast('info', 'Courrier d’honoraires', 'Mode démo : le courrier Word ' + c.reference + ' est téléchargé depuis le serveur.'); return; }
    const nom = 'Courrier_honoraires_2027_' + this.refFichier(c.reference) + '.docx';
    (c.statut === 'CONFIRMEE' ? API.admin.fichierCharteDossier(id, c.reference) : API.admin.fichierCharte(c.catalogue_id, nom)).catch((err) => this.toast('bad', 'Courrier indisponible', err.message));
  }
  /* Confirmer, écarter ou réinitialiser le courrier d'un dossier (PUT …/charte) */
  chAction(id, body, act) {
    if (this.state.chx.busyId) return;
    this.setState((st) => ({ chx: { ...st.chx, busyId: id, act, err: null, errId: null } }));
    if (MOCK) { this.later(() => this.chApplique(id, this.chMock(id, body), body.action), 450); return; }
    API.admin.charteDossier(id, body).then((det) => this.chApplique(id, det, body.action)).catch((err) => this.chErreur(id, err));
  }
  /* Démo : même effet que le serveur (un dossier à valider repasse à compléter) */
  chMock(id, body) {
    const j = this.state.jobs.find((x) => x.id === id) || {};
    let charte = j.charte;
    if (body.action === 'confirmer') { const cat = API.admin.chartesDemo().find((k) => k.id === body.catalogue_id); charte = this.chObj(cat, 'CONFIRMEE', 'MANUEL', 1); }
    else if (body.action === 'aucune') charte = this.chObj(null, 'AUCUNE', 'MANUEL', null);
    else charte = j.charte0 || this.chObj(null, 'NON_TROUVEE', null, null);
    return { statut: j.statut === 'A_VALIDER' ? 'A_COMPLETER' : j.statut, charte };
  }
  chApplique(id, det, action, silencieux) {
    const avant = this.statutDe(id), apres = (det && det.statut) || avant, charte = det && det.charte !== undefined ? det.charte : undefined;
    const regen = !silencieux && avant !== 'A_COMPLETER' && apres === 'A_COMPLETER';
    const maj = (o) => ({ ...o, statut: apres, ...(charte !== undefined ? { charte } : {}), ...(det && det.elements_manquants ? { manquants: det.elements_manquants } : {}) });
    this.setState((st) => ({
      jobs: st.jobs.map((j) => (j.id === id ? maj(j) : j)),
      comp: st.comp && st.comp.id === id ? maj(st.comp) : st.comp,
      ...(silencieux ? {} : { chx: { ...st.chx, busyId: null, act: '', openId: null, pick: '', err: null, errId: null, regenId: regen ? id : st.chx.regenId === id && apres !== 'A_COMPLETER' ? null : st.chx.regenId } })
    }));
    if (silencieux) return;
    const T = { confirmer: ['Courrier confirmé', 'Il sera repris en page 5 du rapport.'], aucune: ['Aucun courrier pour ce client', 'La page 5 du rapport reste inchangée.'], reinitialiser: ['Courrier réinitialisé', 'Le courrier de ce client est remis à son état initial.'] }[action] || ['Courrier mis à jour', ''];
    this.toast('ok', T[0], T[1] + (regen ? ' Régénérez le rapport pour mettre à jour la page 5.' : ''));
    if (!MOCK) this.load();
  }
  chErreur(id, err) {
    if (err.status === 401) { API.admin.logout(); this.setState({ logged: false, loginErr: 'Session expirée : reconnectez-vous.' }); return; }
    const msg = err.status === 409 ? 'Ce dossier a déjà été envoyé : son courrier ne peut plus être modifié.' : err.status === 403 ? 'Votre compte ne peut pas modifier les dossiers (lecture seule).' : err.message;
    this.setState((st) => ({ chx: { ...st.chx, busyId: null, act: '', err: msg, errId: id } }));
    this.toast('bad', 'Courrier non modifié', msg);
    if (err.status === 409) this.load();
  }
  /* Relit le dossier pour remettre à jour son courrier (après un refus du serveur) */
  chSync(id) { if (!MOCK) API.admin.detail(id).then((det) => this.chApplique(id, det, null, true)).catch(() => {}); }
  /* ---------- Onglet Chartes d'honoraires ---------- */
  openChartes() { this.setState((st) => ({ view: 'chartes', selId: null, comp: null, chx: { ...st.chx, openId: null } }), () => this.loadChartes()); }
  loadChartes(silencieux) {
    this.setState((st) => ({ ch: { ...st.ch, loading: true, err: null } }));
    API.admin.chartes().then((r) => this.setState((st) => ({ ch: { ...st.ch, loading: false, list: r.chartes || (Array.isArray(r) ? r : []) } })))
      .catch((err) => {
        this.setState((st) => ({ ch: { ...st.ch, loading: false, err: err.message } }));
        if (err.status === 401) { API.admin.logout(); this.setState({ logged: false, loginErr: 'Session expirée : reconnectez-vous.' }); }
        else if (!silencieux) this.toast('bad', 'Catalogue indisponible', err.message);
      });
  }
  chPick(files) {
    const add = Array.from(files || []);
    if (!add.length) return;
    this.setState((st) => {
      const cur = st.ch.files.slice();
      add.forEach((f) => { if (!cur.some((g) => g.name === f.name && g.size === f.size)) cur.push(f); });
      return { ch: { ...st.ch, files: cur, result: null } };
    });
  }
  chImport() {
    const ch = this.state.ch, files = ch.files;
    if (ch.importing || !files.length) return;
    this.setState((st) => ({ ch: { ...st.ch, importing: true, lot: '', result: null } }));
    API.admin.importerChartes(files, (n, total) => this.setState((st) => ({ ch: { ...st.ch, lot: total > 1 ? 'Envoi du lot ' + n + ' sur ' + total + '…' : '' } }))).then((res) => {
      this.setState((st) => ({ ch: { ...st.ch, importing: false, lot: '', files: [], result: res } }));
      const nb = (res.importes || []).length, al = (res.importes || []).filter((x) => (x.alertes || []).length).length;
      this.toast(nb ? 'ok' : 'info', nb ? nb + ' courrier(s) importé(s)' : 'Aucun courrier importé', (res.ignores || []).length ? (res.ignores.length + ' fichier(s) ignoré(s). ') : al ? al + ' courrier(s) à faire relire.' : '');
      this.loadChartes(true);
      this.load();
    }).catch((err) => {
      this.setState((st) => ({ ch: { ...st.ch, importing: false, lot: '' } }));
      if (err.status === 401) { API.admin.logout(); this.setState({ logged: false, loginErr: 'Session expirée : reconnectez-vous.' }); return; }
      this.toast('bad', 'Import impossible', err.message);
    });
  }
  chDraft(id, key, v) { this.setState((st) => ({ ch: { ...st.ch, draft: { ...st.ch.draft, [id]: { ...(st.ch.draft[id] || {}), [key]: v, err: null } } } })); }
  /* Enregistre le NCC et/ou l'e-mail d'un courrier (PATCH) ; seuls les champs modifiés partent */
  chSave(id) {
    const ch = this.state.ch, c = (ch.list || []).find((x) => x.id === id), d = ch.draft[id] || {};
    if (!c || ch.saving) return;
    const body = {}, bad = [];
    if (d.ncc !== undefined) {
      const v = d.ncc.replace(/\s+/g, '').toUpperCase();
      if (!v) { if (c.ncc) body.ncc = null; } else if (!/^\d{7}[A-Z]$/.test(v)) bad.push('NCC invalide : 7 chiffres suivis d’une lettre (ex. 1234567A).'); else if (v !== (c.ncc || '').toUpperCase()) body.ncc = v;
    }
    if (d.email !== undefined) {
      const v = d.email.trim().toLowerCase();
      if (!v) { if (c.email) body.email = null; } else if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(v)) bad.push('Adresse e-mail invalide.'); else if (v !== (c.email || '').toLowerCase()) body.email = v;
    }
    if (bad.length) { this.setState((st) => ({ ch: { ...st.ch, draft: { ...st.ch.draft, [id]: { ...(st.ch.draft[id] || {}), err: bad.join(' ') } } } })); return; }
    const clear = () => this.setState((st) => { const draft = { ...st.ch.draft }; delete draft[id]; return { ch: { ...st.ch, draft, saving: null } }; });
    if (!Object.keys(body).length) { clear(); return; }
    this.setState((st) => ({ ch: { ...st.ch, saving: id } }));
    API.admin.majCharte(id, body).then(() => {
      clear();
      this.toast('ok', 'Courrier mis à jour', c.reference + ' · le rattachement des dossiers non confirmés est relancé.');
      this.loadChartes(true);
      this.load();
    }).catch((err) => {
      if (err.status === 401) { API.admin.logout(); this.setState({ logged: false, loginErr: 'Session expirée : reconnectez-vous.' }); return; }
      const msg = err.status === 422 ? 'Valeur refusée par le serveur : le NCC doit comporter 7 chiffres suivis d’une lettre, et l’e-mail doit être valide.' : err.message;
      this.setState((st) => ({ ch: { ...st.ch, saving: null, draft: { ...st.ch.draft, [id]: { ...(st.ch.draft[id] || {}), err: msg } } } }));
      this.toast('bad', 'Enregistrement impossible', msg);
    });
  }
  chTelecharger(c) {
    if (MOCK) { this.toast('info', 'Courrier d’honoraires', 'Mode démo : le courrier Word ' + c.reference + ' est téléchargé depuis le serveur.'); return; }
    API.admin.fichierCharte(c.id, c.nom_fichier).catch((err) => this.toast('bad', 'Téléchargement impossible', err.message));
  }
  valsChartes() {
    const s = this.state, ch = s.ch, ro = API.admin.role() === 'lecture', list = ch.list || [], q = ch.q.trim().toLowerCase();
    const taille = (n) => (n > 1048576 ? (n / 1048576).toFixed(1).replace('.', ',') + ' Mo' : Math.max(1, Math.round(n / 1024)) + ' Ko');
    const rows = list.filter((c) => !q || [c.reference, c.raison_sociale, c.attention, c.ncc, c.email].concat(c.dossiers || []).some((t) => String(t || '').toLowerCase().includes(q))).map((c) => {
      const d = ch.draft[c.id] || {}, nccV = d.ncc !== undefined ? d.ncc : c.ncc || '', emV = d.email !== undefined ? d.email : c.email || '';
      const dirty = (d.ncc !== undefined && d.ncc.replace(/\s+/g, '').toUpperCase() !== (c.ncc || '').toUpperCase()) || (d.email !== undefined && d.email.trim().toLowerCase() !== (c.email || '').toLowerCase());
      const al = this.alertesTxt(c.alertes), busy = ch.saving === c.id;
      return { id: c.id, ref: c.reference, soc: c.raison_sociale, attention: c.attention || 'La Direction', typeL: CH_TYPES[c.type_courrier] || c.type_courrier || '—', lines: this.ligneHon(c),
        effet: this.dateFr(c.date_effet), socleL: CH_SOCLE[c.socle] || c.socle || '—', alertes: al, hasAlertes: al.length > 0, nbAl: al.length,
        nccV, emV, nccAria: 'NCC de ' + c.raison_sociale, emAria: 'E-mail de ' + c.raison_sociale, onNcc: (e) => this.chDraft(c.id, 'ncc', e.target.value), onEm: (e) => this.chDraft(c.id, 'email', e.target.value),
        onKey: (e) => { if (e.key === 'Enter' && dirty) { e.preventDefault(); this.chSave(c.id); } },
        nccCls: d.err ? 'in m err' : 'in m', emCls: d.err ? 'in err' : 'in', err: d.err || '', hasErr: !!d.err, ro,
        dirty: dirty && !ro, saveCls: busy ? 'loading' : '', save: () => this.chSave(c.id), saveDis: busy, dl: () => this.chTelecharger(c), dlAria: 'Télécharger le courrier ' + c.reference,
        dossiers: (c.dossiers || []).map((r) => ({ k: r, t: r })), hasDossiers: (c.dossiers || []).length > 0, noDossiers: (c.dossiers || []).length === 0 };
    });
    const res = ch.result, imp = res ? res.importes || [] : [], ign = res ? res.ignores || [] : [];
    const impRows = imp.map((x, i) => { const a = this.alertesTxt(x.alertes); return { k: 'i' + i + x.reference, ref: x.reference, soc: x.raison_sociale, statL: x.statut === 'cree' ? 'Créé' : 'Mis à jour', statCls: x.statut === 'cree' ? 'b-ok' : 'b-dark', alertes: a, hasAlertes: a.length > 0, border: a.length ? '#F2C200' : '#E0E0E0', bg: a.length ? '#FFFBEB' : '#FFFFFF' }; });
    const nbCrees = imp.filter((x) => x.statut === 'cree').length, nbAl = impRows.filter((x) => x.hasAlertes).length;
    const tot = ch.files.reduce((a, f) => a + f.size, 0), n = ch.files.length;
    return { ro, loading: ch.loading && !list.length, none: !ch.loading && !list.length, hasRows: rows.length > 0, noRows: list.length > 0 && rows.length === 0, rows,
      q: ch.q, onQ: (e) => { const v = e.target.value; this.setState((st) => ({ ch: { ...st.ch, q: v } })); }, refresh: () => this.loadChartes(), refreshCls: ch.loading && list.length ? 'loading' : '',
      total: list.length, rattaches: list.filter((c) => (c.dossiers || []).length).length, nbAlertes: list.filter((c) => (c.alertes || []).length).length, hasListe: list.length > 0,
      pickFiles: (e) => { this.chPick(e.target.files); e.target.value = ''; }, files: ch.files.map((f, i) => ({ k: 'f' + i + f.name, nom: f.name, taille: taille(f.size) })), hasFiles: n > 0,
      filesL: n + ' fichier' + (n > 1 ? 's' : '') + ' · ' + taille(tot), gros: tot > 4000000, clear: () => this.setState((st) => ({ ch: { ...st.ch, files: [] } })),
      doImport: () => this.chImport(), importing: ch.importing, importCls: ch.importing ? 'loading' : '', importDis: ro || ch.importing || n === 0, lot: ch.lot, hasLot: ch.importing && !!ch.lot,
      hasResult: !!res, nbCrees, nbMaj: imp.length - nbCrees, nbIgn: ign.length, nbAl, hasAlResult: nbAl > 0, impRows, hasImp: impRows.length > 0, ignores: ign.map((x, i) => ({ k: 'g' + i + x.nom, nom: x.nom, motif: x.motif })), hasIgn: ign.length > 0,
      emptyResult: !!res && imp.length === 0 && ign.length === 0 };
  }
  /* ---------- Onglet Satisfaction ---------- */
  openSat() { this.setState({ view: 'satisfaction', selId: null, comp: null }, () => this.loadSat()); }
  loadSat() {
    const { jour, type } = this.state.sat;
    if (MOCK) { this.setState((st) => ({ sat: { ...st.sat, loading: false, data: this.satDemo(jour, type) } })); return; }
    this.setState((st) => ({ sat: { ...st.sat, loading: true } }));
    API.admin.satisfaction({ jour, type_client: type }).then((data) => this.setState((st) => ({ sat: { ...st.sat, loading: false, data } })))
      .catch((err) => { this.setState((st) => ({ sat: { ...st.sat, loading: false } })); this.toast('bad', 'Satisfaction indisponible', err.message); });
  }
  satDemo(jour, type) {
    const R = (ref, entreprise, type_client, offre, g, r, forts, mieux, att, ok, j) => ({ ref, entreprise, type_client, offre, note_globale: g, note_recommandation: r, points_forts: forts, a_ameliorer: mieux, attentes_2027: att, accord_recontact: ok, jour: j, alerte: (g != null && g <= 2) || (r != null && r <= 6 && ok) });
    const all = [R('JPO-1612-001', 'Société Lagunaire de Négoce', 'ACTUEL', 'CGA', 5, 10, ['reactivite', 'conseils'], [], 'Un tableau de bord mensuel.', false, '2026-12-16'), R('JPO-1612-004', 'Agro Bandama', 'ACTUEL', 'CGA', 4, 9, ['echeances', 'disponibilite'], ['honoraires'], 'Accompagnement export.', true, '2026-12-16'),
      R('JPO-1612-007', 'Pharmacie du Plateau Sud', 'REACTIVER', 'CABINET', 2, 4, ['conseils'], ['reactivite', 'echeances'], 'Réponses plus rapides.', true, '2026-12-17'), R('JPO-1612-011', 'Clinique Les Palmiers', 'REACTIVER', 'CABINET', 4, 7, ['honoraires'], ['flow'], '', false, '2026-12-17')];
    const f = all.filter((x) => (!jour || x.jour === jour) && (!type || x.type_client === type));
    const cnt = (k) => { const m = {}; f.forEach((x) => x[k].forEach((c) => { m[c] = (m[c] || 0) + 1; })); return Object.entries(m).map(([code, n]) => ({ code, n })).sort((a, b) => b.n - a.n); };
    const moy = f.length ? f.reduce((a, x) => a + x.note_globale, 0) / f.length : null;
    const prospects = (!type || type === 'PROSPECT') ? [{ code: 'comptabilite', n: 3 }, { code: 'declarations', n: 2 }, { code: 'financement', n: 2 }] : [];
    return { synthese: { nb: f.length, note_moyenne: moy, part_recommande: f.length ? Math.round(f.filter((x) => x.note_recommandation >= 9).length / f.length * 100) : 0, part_critique: f.length ? Math.round(f.filter((x) => x.note_recommandation <= 6).length / f.length * 100) : 0,
      points_forts: cnt('points_forts'), a_ameliorer: cnt('a_ameliorer'), attentes_2027: f.map((x) => x.attentes_2027).filter(Boolean), attentes_prospects: prospects, rdv_demandes: prospects.length ? 2 : 0 }, reponses: f, alertes: f.filter((x) => x.alerte) };
  }
  openJob(id) {
    this.setState((st) => ({ selId: id, chx: st.selId === id ? st.chx : { ...st.chx, openId: null, err: null, errId: null } }));
    if ((this.state.jobs.find((j) => j.id === id) || {}).charte) this.chCatalogue();
    if (MOCK) return;
    API.admin.detail(id).then((d) => this.setState((st) => ({ jobs: st.jobs.map((j) => (j.id === id ? { ...j, journal: d.journal || [], auditApi: d.audit || [], errMsg: d.erreur || j.errMsg, charte: d.charte !== undefined ? d.charte : j.charte, ...this.patchDetail(d, j) } : j)) })))
      .catch((err) => this.toast('bad', 'Détail indisponible', err.message));
  }
  load() {
    if (MOCK) return;
    this.setState({ loading: true });
    API.admin.list().then((r) => this.setState((st) => ({ jobs: (r.items || r || []).map((d) => { const n = this.fromApi(d); const old = st.jobs.find((x) => x.id === n.id); return old && old.journal ? { ...n, journal: old.journal, auditApi: old.auditApi, caExact: n.caExact != null ? n.caExact : old.caExact, honoraire: n.honoraire && n.honoraire.ca_saisi == null ? { ...n.honoraire, ca_saisi: old.caExact } : n.honoraire } : n; }), loading: false }), () => { if (this.state.selId) this.openJob(this.state.selId); })).catch((e) => {
      this.setState({ loading: false });
      if (e.status === 401) { API.admin.logout(); this.setState({ logged: false, loginErr: 'Session expirée : reconnectez-vous.' }); }
      else this.toast('bad', 'Chargement impossible', e.message);
    });
  }
  componentWillUnmount() { this.clearT(); }
  clearT() { this.timers.forEach((t) => { clearTimeout(t); clearInterval(t); }); this.timers = []; }
  later(fn, ms) { const t = setTimeout(fn, ms); this.timers.push(t); }
  toast(kind, title, text) {
    const id = Date.now() + Math.random();
    this.setState((s) => ({ toasts: [...s.toasts, { id, kind, title, text }].slice(-3) }));
    this.later(() => this.setState((s) => ({ toasts: s.toasts.filter((x) => x.id !== id) })), 4500);
  }
  startLive() {
    this.clearT();
    if (!MOCK) { this.load(); const p = setInterval(() => this.load(), 10000); this.timers.push(p); return; }
    const iv = setInterval(() => this.tick(), 2600);
    this.timers.push(iv);
    this.later(() => {
      const nj = { id: 'JPO-1612-021', ref: 'JPO-1612-021', nom: 'Quincaillerie Adjamé Centrale', type: 'ACTUEL', secteur: 'Commerce', eff: 12, heure: '11:21', statut: 'EN_ATTENTE', perf: null, conf: null, couv: null, ent: null, alertes: [], plan: [], charte: this.chObj(null, 'NON_TROUVEE', null, null), final: { perf: 61, conf: 80, couv: 96, al: [['Moyenne', 'Délai clients 66 j']], plan: [['P2', 'Ramener le délai clients à 60 j', 'sell']] } };
      this.setState((s) => ({ jobs: [...s.jobs, nj], newId: nj.id }));
      this.toast('info', 'Nouveau dépôt', 'Quincaillerie Adjamé Centrale · 2 fichiers');
    }, 7000);
  }
  tick() {
    const sent = [];
    this.setState((s) => ({
      jobs: s.jobs.map((j) => {
        const i = this.FLOW.indexOf(j.statut);
        if (i < 0 || j.statut === 'ENVOYE') return j;
        const nx = this.FLOW[i + 1];
        /* Un ancien client n'est jamais envoyé sans la validation du collaborateur : le dossier attend à « À valider » */
        if (nx === 'ENVOYE' && j.final && j.type !== 'PROSPECT') return { ...j, statut: 'A_VALIDER', perf: j.final.perf, conf: j.final.conf, couv: j.final.couv, alertes: j.final.al, plan: j.final.plan };
        if (nx === 'ENVOYE' && j.final) { sent.push(j.nom); return { ...j, statut: 'ENVOYE', perf: j.final.perf, conf: j.final.conf, couv: j.final.couv, alertes: j.final.al, plan: j.final.plan, dur: '5 min ' + (10 + j.nom.length % 40) }; }
        return { ...j, statut: nx };
      })
    }), () => sent.forEach((n) => this.toast('ok', 'Rapport envoyé', n)));
  }
  grade(v) { return v >= 80 ? 'A' : v >= 60 ? 'B' : v >= 40 ? 'C' : 'D'; }
  gradeCls(v) { return v >= 80 ? 'b-ok' : v >= 60 ? 'b-dark' : v >= 40 ? 'b-warn' : 'b-bad'; }
  decorate(j) {
    const run = this.FLOW.indexOf(j.statut) >= 0 && j.statut !== 'ENVOYE';
    const has = (j.statut === 'ENVOYE' || j.statut === 'A_VALIDER') && j.perf != null;
    const charteConf = !!j.charte && j.charte.statut === 'CONFIRMEE', calc = !charteConf && !!j.honoraire;
    const typeL = { ACTUEL: 'Actuel', REACTIVER: 'À réactiver', PROSPECT: 'Prospect' }[j.type];
    const typeCls = { ACTUEL: 'b-dark', REACTIVER: 'b-acc', PROSPECT: 'b-info' }[j.type];
    const stCls = j.statut === 'ENVOYE' ? 'b-ok' : j.statut === 'ERREUR' ? 'b-bad' : j.statut === 'A_COMPLETER' ? 'b-warn' : j.statut === 'A_VALIDER' ? 'b-acc' : 'b-run';
    const prog = Math.round((this.FLOW.indexOf(j.statut) + 0.5) / 7 * 100);
    const nivCls = { Critique: 'b-bad', 'Élevée': 'b-warn', Moyenne: 'b-acc', Info: 'b-info' };
    const prioCls = { P1: 'b-bad', P2: 'b-dark', P3: 'b-acc', P4: '' };
    const modL = { sell: 'Flow Sell', rh: 'Flow RH', compta: 'Flow Compta', legal: 'Flow Legal', task: 'Flow Task' };
    const idx = j.statut === 'ERREUR' ? 1 : this.FLOW.indexOf(j.statut);
    const [hh, mm] = j.heure.split(':').map(Number);
    const tAt = (k) => { const t = hh * 60 + mm + k; return '16/12 ' + String(Math.floor(t / 60)).padStart(2, '0') + ':' + String(t % 60).padStart(2, '0'); };  /* mode démo */
    const hm = (iso) => this.dateHeure(iso);  /* date et heure : « 17/12 14:32 » */
    const real = !MOCK;
    const hist = real ? (j.journal || []).map((ev) => ({ t: hm(ev.t), l: ev.message, c: ev.niveau === 'erreur' ? '#DC2626' : ev.niveau === 'ok' ? '#15803D' : '#000000' })) : this.FLOW.slice(0, Math.max(1, idx + 1)).map((st, k) => ({ t: tAt(k), l: this.STL[st], c: k === idx && run ? '#FFD700' : '#000000' }));
    if (!real && j.statut === 'ERREUR') hist.push({ t: tAt(2), l: 'Erreur : ' + (j.errMsg || 'lecture impossible'), c: '#DC2626' });
    if (j.ent === 'Fait') hist.push({ t: real ? '—' : tAt(40), l: 'Entretien réalisé', c: '#15803D' });
    return {
      ...j, typeL, typeCls, stCls, stL: this.STL[j.statut], running: run, prog,
      quand: j.cree ? this.dateHeure(j.cree) : '16/12 ' + j.heure, quandL: j.cree ? this.leFr(j.cree) : 'le 16/12 à ' + j.heure, estTest: this.estTest(j),
      hasScore: has, noScore: !has, gp: has ? this.grade(j.perf) : '', gc: has ? this.grade(j.conf) : '',
      gpCls: has ? this.gradeCls(j.perf) : '', gcCls: has ? this.gradeCls(j.conf) : '',
      couvL: j.couv != null ? j.couv + ' %' : '—',
      entL: j.ent === 'Fait' ? 'Réalisé' : j.ent === 'Rappelé' ? 'Client rappelé' : j.ent ? 'Réservé ' + j.ent : j.statut === 'ERREUR' ? 'Rappel à faire' : '—',
      entDone: j.ent === 'Fait', entBtn: j.ent === 'Fait' ? 'Entretien réalisé' : 'Marquer l’entretien réalisé',
      /* Colonne « Charte » : « établie » (courrier confirmé), « calculée » (honoraire 2027 calculé, hors courrier confirmé), sinon l'état du courrier */
      charteL: charteConf ? 'établie' : calc ? 'calculée' : j.charte ? { CONFIRMEE: 'établie', SUGGEREE: 'suggérée', AUCUNE: 'aucune', NON_TROUVEE: 'non trouvée' }[j.charte.statut] || '—' : '—',
      charteCls: charteConf ? 'b-ok' : calc ? { CALCULE: 'b-acc', SUR_DEVIS: 'b-info', A_CALCULER: 'b-warn' }[j.honoraire.statut] : j.charte ? { CONFIRMEE: 'b-ok', SUGGEREE: 'b-warn', AUCUNE: 'b-info', NON_TROUVEE: 'b-bad' }[j.charte.statut] || '' : '',
      charteT: charteConf ? 'Courrier confirmé' : calc ? this.honTitre(j.honoraire) + (j.charte && (j.charte.statut === 'SUGGEREE' || j.charte.statut === 'NON_TROUVEE') ? ' · courrier d’honoraires à traiter' : '') : j.charte ? { CONFIRMEE: 'Courrier confirmé', SUGGEREE: 'Courrier trouvé : à confirmer', AUCUNE: 'Aucun courrier pour ce client', NON_TROUVEE: 'Aucun courrier trouvé' }[j.charte.statut] || '' : '',
      hasCharte: !!j.charte || calc, noCharte: !j.charte && !calc,
      repL: j.charte && j.charte.reponse ? CH_REPONSES[j.charte.reponse.code] || j.charte.reponse.libelle : '—', repT: j.charte && j.charte.reponse ? j.charte.reponse.libelle : '', hasRep: !!(j.charte && j.charte.reponse), noRep: !(j.charte && j.charte.reponse),
      effectif: j.eff, isErr: j.statut === 'ERREUR', isComp: j.statut === 'A_COMPLETER', isVal: j.statut === 'A_VALIDER', isEnv: j.statut === 'ENVOYE', showEnvBtns: has && j.statut === 'ENVOYE', hasPlanning: has && (MOCK || !!j.planning),
      manquants: (j.manquants || []).map((t, i) => ({ k: i, t })), hasManquants: (j.manquants || []).length > 0,
      ringPCls: has && j.perf < 40 ? 'ring bad' : 'ring gold',
      perfAria: 'Performance ' + j.perf + ' sur 100', confAria: 'Conformité ' + j.conf + ' sur 100',
      alertes: (j.alertes || []).map(([niv, t]) => ({ niv, t, cls: nivCls[niv] || '' })),
      plan: (j.plan || []).map(([prio, a, m]) => ({ prio, a, cls: prioCls[prio], mod: 'p-' + m, modL: modL[m] })),
      hasAlerts: (j.alertes || []).length > 0, hasPlan: (j.plan || []).length > 0,
      hist,
      audit: real ? (j.auditApi || []).map((a) => hm(a.horodatage) + ' · ' + a.acteur + ' · ' + a.action) : [tAt(0) + ' · système · dépôt reçu', tAt(1) + ' · système · fichiers lus puis supprimés'].concat(j.statut === 'ENVOYE' ? [tAt(6) + ' · système · rapport Word stocké, e-mail envoyé'] : []),
      openL: 'Voir le détail de ' + j.nom
    };
  }
  /* Valeurs de l'écran « Compléter le dossier » */
  valsCompletion() {
    const s = this.state, c = s.comp;
    if (!c) return { loading: false };
    if (!c.d) return { loading: true, nom: c.nom, ref: c.ref };
    const d = c.d, o = c.o, K = this.K, ro = API.admin.role() === 'lecture' || c.busy === 'gen';
    const serveur = new Set((c.champs || []).map((x) => x.champ));
    const alias = { dgi: 'statut_dgi', cnps: 'statut_cnps', cmu: 'statut_cmu' };
    const srv = (p) => { if (p.startsWith('chiffres.')) { const [poste, an] = p.slice(9).split('.'); return 'saisie_manuelle.' + an + '.' + poste; } return alias[p] || p; };
    const mark = (p) => { const pend = this.val(d, p) !== this.val(o, p); return { pend, cab: !pend && (serveur.has(p) || serveur.has(srv(p))) }; };
    const id = (p) => 'c-' + p.replace(/\W+/g, '-');
    const text = (p, l, ph) => ({ k: p, id: id(p), l, isText: true, v: this.val(d, p), on: (e) => this.setD(p, e.target.value), ph: ph || '', ro, ...mark(p) });
    const area = (p, l) => ({ k: p, id: id(p), l, isArea: true, v: this.val(d, p), on: (e) => this.setD(p, e.target.value.slice(0, 200)), ro, ...mark(p) });
    const select = (p, l, list, requis) => ({ k: p, id: id(p), l, isSelect: true, v: this.val(d, p), on: (e) => this.setD(p, e.target.value), opts: [...(requis ? [] : [{ v: '', t: 'Non renseigné' }]), ...list.map(([v, t]) => ({ v, t }))], ro, ...mark(p) });
    const chips = (p, l, list) => ({ k: p, l, isChips: true, ro, ...mark(p), opts: list.map(([v, t]) => { const sel = this.val(d, p) === v; return { k: v, t, cls: sel ? 'chip on' : 'chip', pressed: sel ? 'true' : 'false', pick: () => this.setD(p, v, true) }; }) });
    const cases = { k: 'activite', l: 'Ce qui concerne l’entreprise', isChips: true, ro, pend: JSON.stringify(d.activite) !== JSON.stringify(o.activite), cab: K.ACT.some(([k]) => serveur.has(k === 'tva_exoneree' ? k : 'activite.' + k)) && JSON.stringify(d.activite) === JSON.stringify(o.activite),
      opts: K.ACT.map(([k, t]) => { const sel = !!d.activite[k]; return { k, t, cls: sel ? 'chip on' : 'chip', pressed: sel ? 'true' : 'false', pick: () => this.setD('activite.' + k, !sel) }; }) };
    const REP = [['FAIT', 'Fait'], ['PAS_FAIT', 'Pas fait'], ['NE_SAIT_PAS', 'Je ne sais pas'], ['PAS_CONCERNE', 'Pas concerné']];
    const FNE = [['ACTIVE', 'Activée'], ['EN_COURS_ACTIVATION', 'En cours d’activation'], ['NON_ACTIVE', 'Pas encore'], ['NON_APPLICABLE', 'Non applicable'], ['NE_SAIT_PAS', 'Je ne sais pas']];
    const oblBlocs = K.OBL_BLOCS.map((b) => ({ k: b.t, t: b.t.split(' · ')[0], fields: b.rows.map(([code, q, fam]) => {
      const top = ['dgi', 'cnps', 'cmu', 'fne'].includes(code), p = top ? code : 'obligations.' + code;
      return chips(p, q, fam === 'STAT' ? K.CHOIX.STAT : fam === 'FNE' ? FNE : REP); }) }));
    const chiffresGroups = K.CHIFFRES.map((g) => ({ k: g.t, t: g.t, rows: g.rows.map(([k, l]) => { const mN = mark('chiffres.' + k + '.N'), mN1 = mark('chiffres.' + k + '.N1');
      return { k, l, vN: this.val(d, 'chiffres.' + k + '.N'), vN1: this.val(d, 'chiffres.' + k + '.N1'), onN: (e) => this.setD('chiffres.' + k + '.N', e.target.value), onN1: (e) => this.setD('chiffres.' + k + '.N1', e.target.value),
        aN: l + ', année N', aN1: l + ', année N-1', ro, flagN: mN.pend || mN1.pend ? 'pend' : mN.cab || mN1.cab ? 'cab' : '' }; }) }));
    /* Chiffre d'affaires exact (facultatif) : l'IA le lit aussi dans le bilan ; vide = effacé (null envoyé) */
    const caField = { ...text('ca_exact', K.CA_EXACT.LIBELLE, 'Ex. 125 000 000'), on: (e) => this.setCaExact(e), im: 'numeric', ac: 'off', cls: 'm', hint: K.CA_EXACT.AIDE, hintId: 'h-ca-exact', hasErr: !!c.caErr, err: c.caErr || '', errId: 'h-ca-exact-err', desc: c.caErr ? 'h-ca-exact h-ca-exact-err' : 'h-ca-exact' };
    /* Honoraire actuel au cabinet (facultatif, tout dossier) : montant et période côte à côte ; vide = effacé (null envoyé) */
    const haPend = this.val(d, 'ha_montant') !== this.val(o, 'ha_montant') || (!!this.val(d, 'ha_montant') && this.val(d, 'ha_periode') !== this.val(o, 'ha_periode'));
    const haField = { ...text('ha_montant', K.HONORAIRE_ACTUEL.LIBELLE, 'Ex. 100 000'), pend: haPend, cab: !haPend && [...serveur].some((x) => x === 'honoraire_actuel' || x.startsWith('honoraire_actuel.')), on: (e) => this.setHonAct(e), im: 'numeric', ac: 'off', cls: 'm', wrap: 'amt', hint: K.HONORAIRE_ACTUEL.AIDE, hintId: 'h-ha', hasErr: !!c.haErr, err: c.haErr || '', errId: 'h-ha-err', desc: c.haErr ? 'h-ha h-ha-err' : 'h-ha',
      per: true, perL: K.HONORAIRE_ACTUEL.LIBELLE_PERIODE, perV: this.val(d, 'ha_periode') || 'M', perOn: (e) => this.setD('ha_periode', e.target.value), perOpts: K.HONORAIRE_ACTUEL.PERIODES.map(([v, t]) => ({ v, t })) };
    const sections = [
      { k: 'identite', t: 'Identité et contact', fields: [text('raison_sociale', 'Raison sociale'), select('secteur', 'Secteur d’activité', K.SECTEURS.map((x) => [x, x]), true), text('effectif', 'Nombre de salariés'), text('commune', 'Commune'), text('ncc', 'NCC'), text('contact_nom', 'Nom du contact'), text('contact_telephone', 'Téléphone du contact')] },
      { k: 'activite', t: 'Activité', fields: [select('tranche_ca', 'Chiffre d’affaires de l’an dernier', K.CA_TR), caField, haField, select('regime_fiscal', 'Régime fiscal', K.REGIME), select('forme_juridique', 'Forme juridique', K.FORME), select('factures_mois', 'Factures émises par mois', K.FACT), cases] },
      { k: 'financement', t: 'Financement', fields: [chips('financement.credit', 'Crédit en cours', K.OUI_NON), text('financement.mensualite', 'Mensualité totale approximative (F CFA)'), chips('financement.besoin', 'Besoin de financement dans les 12 mois', K.BESOIN), text('financement.montant', 'Montant approximatif (F CFA)'), chips('financement.factures_attente', 'Factures clients ou bons de commande en attente', K.OUI_NON)] },
      { k: 'cap', t: 'Cap 2027', fields: [chips('cap_2027.categorie', 'Priorité pour 2027', K.CAP), area('cap_2027.phrase', 'Objectif en une phrase')] }
    ].map((x) => ({ ...x, wide: x.k === 'financement' || x.k === 'cap' }));
    const dirty = !!this.diff(d, o);
    const when = (iso) => { if (!iso) return ''; const t = new Date(iso); return isNaN(t) ? '' : String(t.getDate()).padStart(2, '0') + '/' + String(t.getMonth() + 1).padStart(2, '0') + ' ' + String(t.getHours()).padStart(2, '0') + ':' + String(t.getMinutes()).padStart(2, '0'); };
    const taille = (n) => (n == null ? '' : n > 1048576 ? (n / 1048576).toFixed(1).replace('.', ',') + ' Mo' : Math.max(1, Math.round(n / 1024)) + ' Ko');
    const av = c.avis, lab = (list, v) => (list.find((x) => x[0] === v) || [0, v])[1];
    const avisLignes = !av ? [] : av.type === 'attentes'
      ? [{ k: 'a', l: 'Attend d’un cabinet', v: (av.attentes_cabinet || []).map((x) => lab(K.ATTENTES, x)).join(', ') || '—' }, { k: 'b', l: 'Comptable actuel', v: lab(K.COMPTABLE, av.comptable_actuel) || '—' }, { k: 'c', l: 'Rendez-vous', v: av.souhaite_rdv ? 'Oui, il veut un rendez-vous' : av.souhaite_rdv === false ? 'Plus tard' : '—' }]
      : [{ k: 'a', l: 'Note globale', v: av.note_globale != null ? av.note_globale + ' / 5' : '—' }, { k: 'b', l: 'Recommandation', v: av.note_recommandation != null ? av.note_recommandation + ' / 10' : '—' }, { k: 'c', l: 'Points forts', v: (av.points_forts || []).map((x) => lab(K.POINTS, x)).join(', ') || '—' }, { k: 'd', l: 'À améliorer', v: (av.a_ameliorer || []).map((x) => lab(K.POINTS, x)).join(', ') || '—' }, { k: 'e', l: 'Attentes 2027', v: av.attentes_2027 || '—' }];
    const blocage = this.chBlocage(c.charte);
    return { loading: false, nom: c.nom, ref: c.ref, ro, lecture: API.admin.role() === 'lecture', sections, oblBlocs, chb: this.chBlock(c.id, c.statut, c.charte, 'c'), hon: this.honBlock(c.honoraire, 'c', c.statut), valDis: ro || !!blocage, valWhy: blocage, hasValWhy: !!blocage, valDesc: blocage ? 'comp-val-why' : '', chiffresGroups, dirty, saveDis: !dirty || ro || !!c.busy,
      isComp: c.statut === 'A_COMPLETER' || c.statut === 'ERREUR', isVal: c.statut === 'A_VALIDER', isEnv: c.statut === 'ENVOYE', stL: this.STL[c.statut] || c.statut,
      canGen: ['A_COMPLETER', 'ERREUR', 'A_VALIDER', 'ENVOYE'].includes(c.statut), genL: c.statut === 'A_COMPLETER' || c.statut === 'ERREUR' ? 'Générer le rapport' : 'Générer à nouveau',
      lectureSeule: (c.docs || []).length === 0 && !!c.lu,
      manquants: (c.manquants || []).map((t, i) => ({ k: i, t })), hasManquants: (c.manquants || []).length > 0,
      docs: (c.docs || []).map((x) => ({ k: x.id, nom: x.nom, taille: taille(x.taille), par: x.ajoute_par === 'cabinet' ? 'Ajouté par le cabinet' : 'Déposé par le client' })), noDocs: (c.docs || []).length === 0 && !c.lu,
      addDocs: (e) => { this.addDocs(e.target.files); e.target.value = ''; },
      champs: (c.champs || []).slice().reverse().map((x, i) => ({ k: i, l: this.libelle(x.champ), ancienne: this.valeurChamp(x.champ, x.ancienne), nouvelle: this.valeurChamp(x.champ, x.nouvelle), meta: [x.par, when(x.le)].filter(Boolean).join(' · '), detail: x.ancienne != null || x.nouvelle != null })), hasChamps: (c.champs || []).length > 0,
      avisLignes, hasAvis: avisLignes.length > 0, avisT: av && av.type === 'attentes' ? 'Attentes du prospect' : 'Avis du client',
      busyGen: c.busy === 'gen', genCls: c.busy === 'gen' ? 'loading' : '', saveCls: c.busy === 'save' ? 'loading' : '', docsCls: c.busy === 'docs' ? 'loading' : '', validerCls: s.busy === 'valider' ? 'loading' : '',
      back: () => this.closeComp(), save: () => this.saveComp().catch(() => {}), generer: () => this.generer(), valider: () => this.validerEnvoi(c.id),
      openReport: () => { if (MOCK) { window.open('rapport.html', '_blank', 'noopener'); return; } API.admin.pdf(c.id).then((r) => window.open(r.url, '_blank', 'noopener')).catch((err) => this.toast('bad', 'Rapport indisponible', err.message)); } };
  }
  /* Valeurs de l'onglet Satisfaction */
  valsSatisfaction() {
    const s = this.state, st = s.sat, K = this.K, data = st.data, syn = data && data.synthese;
    const lab = (list, v) => (list.find((x) => x[0] === v) || [0, v])[1];
    const rang = (arr, list) => { const a = arr || [], max = Math.max(1, ...a.map((x) => x.n)); return a.map((x) => ({ k: x.code, l: lab(list, x.code), n: x.n, pct: Math.round(x.n / max * 100) })); };
    const typeL = { ACTUEL: 'Adhérent CGA', REACTIVER: 'Client du cabinet', PROSPECT: 'Prospect' };
    const pct = (v) => (v == null ? '—' : Math.round(v) + ' %');
    const sel = (key, val) => ({ value: val, on: (e) => { const v = e.target.value; this.setState((x) => ({ sat: { ...x.sat, [key]: v } }), () => this.loadSat()); } });
    return { loading: st.loading, has: !!syn, none: !syn && !st.loading,
      jour: sel('jour', st.jour), type: sel('type', st.type),
      nb: syn ? syn.nb : 0, note: syn && syn.note_moyenne != null ? (Math.round(syn.note_moyenne * 10) / 10).toString().replace('.', ',') : '—', reco: syn ? pct(syn.part_recommande) : '—', crit: syn ? pct(syn.part_critique) : '—', rdv: syn ? syn.rdv_demandes || 0 : 0,
      forts: syn ? rang(syn.points_forts, K.POINTS) : [], mieux: syn ? rang(syn.a_ameliorer, K.POINTS) : [], attProsp: syn ? rang(syn.attentes_prospects, K.ATTENTES) : [],
      hasForts: !!syn && (syn.points_forts || []).length > 0, hasMieux: !!syn && (syn.a_ameliorer || []).length > 0, hasProsp: !!syn && (syn.attentes_prospects || []).length > 0,
      attentes: syn ? (syn.attentes_2027 || []).map((t, i) => ({ k: i, t })) : [], hasAttentes: !!syn && (syn.attentes_2027 || []).length > 0,
      rows: data ? (data.reponses || []).map((r) => ({ k: r.ref, ref: r.ref, entreprise: r.entreprise, typeL: typeL[r.type_client] || r.type_client, note: r.note_globale != null ? r.note_globale : '—', reco: r.note_recommandation != null ? r.note_recommandation : '—', rappel: r.accord_recontact ? 'Oui' : 'Non', alerte: !!r.alerte, jour: (r.jour || '').slice(8) + '/12' })) : [],
      nbAlertes: data ? (data.alertes || []).length : 0, hasAlertes: !!data && (data.alertes || []).length > 0,
      exportCsv: () => (MOCK ? this.toast('info', 'Export prêt', 'satisfaction.csv · ' + (data ? data.reponses.length : 0) + ' lignes (mode démo)') : API.admin.exportSatisfaction({ jour: st.jour, type_client: st.type }).catch((err) => this.toast('bad', 'Export impossible', err.message))) };
  }
  renderVals() {
    const s = this.state;
    /* Plus d'onglets par jour de passage : tous les dépôts, du plus récent au plus ancien, filtrés par période de dépôt et sans les tests */
    const now = new Date(), auj = now.getFullYear() + '-' + String(now.getMonth() + 1).padStart(2, '0') + '-' + String(now.getDate()).padStart(2, '0');
    const dansPeriode = (j) => { if (s.periode === 'tous' || MOCK) return true; const d = this.jourDepot(j); return s.periode === 'jour' ? d === auj : d >= '2026-12-16'; };
    const enPeriode = s.jobs.filter(dansPeriode);
    const nbTests = enPeriode.filter((j) => this.estTest(j)).length;
    const dayJobs = s.sansTests ? enPeriode.filter((j) => !this.estTest(j)) : enPeriode;
    const q = s.q.trim().toLowerCase();
    const match = (j) => {
      if (s.typeF && j.type !== s.typeF) return false;
      if (q && !(j.nom.toLowerCase().includes(q) || j.ref.toLowerCase().includes(q) || (j.contact || '').toLowerCase().includes(q))) return false;
      if (s.filter === 'comp') return j.statut === 'A_COMPLETER';
      if (s.filter === 'val') return j.statut === 'A_VALIDER';
      if (s.filter === 'charte') return this.aTraiter(j);
      if (s.filter === 'run') return this.FLOW.indexOf(j.statut) >= 0 && j.statut !== 'ENVOYE';
      if (s.filter === 'sent') return j.statut === 'ENVOYE';
      if (s.filter === 'err') return j.statut === 'ERREUR';
      return true;
    };
    const rows = dayJobs.filter(match).sort((a, b) => (b.cree || b.heure).localeCompare(a.cree || a.heure)).map((j) => ({ ...this.decorate(j), trCls: (s.selId === j.id ? 'sel ' : '') + (s.newId === j.id ? 'new' : ''), open: () => this.openJob(j.id) }));
    const run = dayJobs.filter((j) => this.FLOW.indexOf(j.statut) >= 0 && j.statut !== 'ENVOYE').length;
    const sentJ = dayJobs.filter((j) => j.statut === 'ENVOYE' && j.perf != null);
    const err = dayJobs.filter((j) => j.statut === 'ERREUR').length;
    const aCompleter = dayJobs.filter((j) => j.statut === 'A_COMPLETER').length, aValider = dayJobs.filter((j) => j.statut === 'A_VALIDER').length, aTraiterN = dayJobs.filter((j) => this.aTraiter(j)).length;
    const avg = (k) => sentJ.length ? Math.round(sentJ.reduce((a, j) => a + j[k], 0) / sentJ.length) : '—';
    const chip = (id, l, n) => ({ l, n, cls: s.filter === id ? 'chip on' : 'chip', pressed: s.filter === id ? 'true' : 'false', pick: () => this.setState({ filter: id }) });
    const selJob = s.jobs.find((j) => j.id === s.selId);
    const blocSel = selJob ? this.chBlocage(selJob.charte) : '';
    const sel = selJob ? { ...this.decorate(selJob), chb: this.chBlock(selJob.id, selJob.statut, selJob.charte, 'd'), hon: this.honBlock(selJob.honoraire, 'd', selJob.statut), valDis: !!blocSel || API.admin.role() === 'lecture', valWhy: blocSel, hasValWhy: !!blocSel, valDesc: blocSel ? 'drawer-val-why' : '' } : { hist: [], audit: [], alertes: [], plan: [], chb: { show: false }, hon: { show: false } };
    const filtersOn = s.filter !== 'all' || q || s.typeF || s.periode !== 'tous' || !s.sansTests;
    const periodeL = { tous: 'Tous les dépôts', jpo: 'Dépôts depuis le 16 décembre', jour: 'Dépôts d’aujourd’hui' }[s.periode];
    const deposAuj = s.jobs.filter((j) => this.jourDepot(j) === auj && !(s.sansTests && this.estTest(j))).length;
    const name = s.lf.mail ? s.lf.mail.split('@')[0].replace(/[._-]+/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase()) : 'Conseiller du jour';
    const initials = name.split(' ').map((w) => w[0]).join('').slice(0, 2).toUpperCase();
    const toasts = s.toasts.map((t) => ({ ...t, cls: 't-' + t.kind, ok: t.kind === 'ok', bad: t.kind === 'bad', info: t.kind === 'info' }));
    const upd = (fn) => this.setState((st) => ({ jobs: st.jobs.map((j) => (j.id === st.selId ? fn(j) : j)) }));
    return {
      showLogin: !s.logged, showDash: s.logged,
      lf: s.lf, pwType: s.pwShow ? 'text' : 'password', pwAria: s.pwShow ? 'Masquer le mot de passe' : 'Afficher le mot de passe',
      mailCls: s.loginErr && !s.lf.mail ? 'in err' : 'in', pwCls: s.loginErr && !s.lf.pw ? 'in err' : 'in',
      loginErr: s.loginErr, loginCls: s.loginBusy ? 'loading' : '',
      onMail: (e) => { const v = e.target.value; this.setState((st) => ({ lf: { ...st.lf, mail: v }, loginErr: null })); },
      onPw: (e) => { const v = e.target.value; this.setState((st) => ({ lf: { ...st.lf, pw: v }, loginErr: null })); },
      onCode: (e) => { const v = e.target.value.replace(/\D/g, '').slice(0, 6); this.setState((st) => ({ lf: { ...st.lf, code: v }, loginErr: null })); },
      togglePw: () => this.setState({ pwShow: !s.pwShow }),
      login: (e) => {
        e.preventDefault();
        if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(s.lf.mail) || !s.lf.pw) { this.setState({ loginErr: 'Saisissez votre e-mail professionnel et votre mot de passe.' }); return; }
        this.setState({ loginBusy: true });
        API.admin.login(s.lf.mail.trim(), s.lf.pw, s.lf.code).then(() => { this.setState({ loginBusy: false, logged: true, lf: { ...s.lf, pw: '', code: '' } }); this.startLive(); this.toast('ok', 'Connecté', API.admin.role() === 'lecture' ? 'Compte en lecture seule.' : 'Bonne journée de salon !'); })
          .catch((err) => this.setState({ loginBusy: false, loginErr: err.status === 401 && /code/i.test(err.message) ? 'Saisissez le code à 6 chiffres de votre application d’authentification.' : err.status === 401 ? 'E-mail, mot de passe ou code incorrect.' : err.message }));
      },
      dayLong: 'Journées portes ouvertes · ' + periodeL.toLowerCase() + (s.sansTests ? ', sans les tests' : ', tests compris'), userName: name, initials,
      periode: s.periode, onPeriode: (e) => this.setState({ periode: e.target.value }),
      testsChip: { l: s.sansTests ? 'Tests masqués' : 'Tests affichés', n: nbTests, cls: s.sansTests ? 'chip on' : 'chip', pressed: s.sansTests ? 'true' : 'false', pick: () => this.setState({ sansTests: !s.sansTests }),
        title: 'Dossier de test : le nom de l’entreprise ou du contact contient « test » ou « E2E », ou l’entreprise est DC-KNOWING' },
      stats: { total: dayJobs.length, auj: deposAuj, sent: sentJ.length, run, err, p: avg('perf'), c: avg('conf'), avg: sentJ.length ? '5 min 31' : '—' },
      chips: [chip('all', 'Tous', dayJobs.length), chip('comp', 'À compléter', aCompleter), chip('val', 'À valider', aValider), chip('charte', 'Courrier à traiter', aTraiterN), chip('run', 'En cours', run), chip('sent', 'Envoyés', sentJ.length), chip('err', 'Erreurs', err)],
      aCompleter, aValiderN: aValider, aTraiterN, todoCharteL: aTraiterN + (aTraiterN > 1 ? ' courriers à traiter' : ' courrier à traiter'), hasTodo: aCompleter + aValider + aTraiterN > 0, showTodoComp: aCompleter > 0, showTodoVal: aValider > 0, showTodoCharte: aTraiterN > 0,
      todoComp: () => this.setState({ filter: 'comp' }), todoVal: () => this.setState({ filter: 'val' }), todoCharte: () => this.setState({ filter: 'charte' }),
      showListe: s.view === 'liste', showComp: s.view === 'completer', showSat: s.view === 'satisfaction', showChartes: s.view === 'chartes',
      views: [['portefeuille', 'Portefeuille JPO'], ['liste', 'Diagnostics'], ['satisfaction', 'Satisfaction'], ['chartes', 'Chartes d’honoraires']].map(([v, l]) => ({ l, cls: s.view === v || (v === 'liste' && s.view === 'completer') ? 'tab on' : 'tab', pressed: s.view === v ? 'true' : 'false', pick: () => (v === 'portefeuille' ? window.location.assign('portefeuille.html') : v === 'satisfaction' ? this.openSat() : v === 'chartes' ? this.openChartes() : this.setState({ view: 'liste', comp: null })) })),
      comp: this.valsCompletion(), sat: this.valsSatisfaction(), chartes: this.valsChartes(),
      openComp: () => this.openComp(s.selId), valider: () => this.validerEnvoi(s.selId), validerCls: s.busy === 'valider' ? 'loading' : '',
      q: s.q, typeF: s.typeF,
      onQ: (e) => this.setState({ q: e.target.value }),
      onType: (e) => this.setState({ typeF: e.target.value }),
      rows, hasRows: rows.length > 0, noRows: rows.length === 0,
      emptyTitle: dayJobs.length ? 'Aucun dépôt ne correspond' : 'Aucun dépôt pour l’instant',
      emptyText: dayJobs.length ? 'Modifiez la recherche ou les filtres pour retrouver un diagnostic.' : 'Les dépôts apparaîtront ici en temps réel. Changez la période ou affichez les tests pour voir les autres dossiers.',
      canReset: !!filtersOn,
      resetFilters: () => this.setState({ filter: 'all', q: '', typeF: '', periode: 'tous', sansTests: true }),
      exportCsv: () => MOCK ? this.toast('info', 'Export prêt', 'diagnostics_tous.csv · ' + s.jobs.length + ' lignes (mode démo)') : API.admin.exportCsv().catch((err) => this.toast('bad', 'Export impossible', err.message)),
      hasSel: !!selJob, sel,
      closeSel: () => this.setState({ selId: null }),
      openReport: () => { if (MOCK) { window.open('rapport.html', '_blank', 'noopener'); return; } API.admin.pdf(s.selId).then((r) => window.open(r.url, '_blank', 'noopener')).catch((err) => this.toast('bad', 'Rapport indisponible', err.message)); },
      openPlanning: () => { if (MOCK) { this.toast('info', 'Planning des obligations 2027', 'Mode démo : le planning est produit par le serveur avec le rapport.'); return; } API.admin.planning(s.selId).then((r) => window.open(r.url, '_blank', 'noopener')).catch((err) => this.toast('bad', 'Planning indisponible', err.message)); },
      ovClick: (e) => { if (e.target === e.currentTarget) this.setState({ selId: null }); },
      ovKey: (e) => { if (e.key === 'Escape') this.setState({ selId: null }); },
      resendCls: s.busy === 'resend' ? 'loading' : '', retryCls: s.busy === 'retry' ? 'loading' : '',
      resend: () => { if (!MOCK) { this.setState({ busy: 'resend' }); API.admin.resend(s.selId).then(() => { this.setState({ busy: null }); this.toast('ok', 'E-mail renvoyé', 'Nouveau lien signé valable 7 jours.'); this.load(); }).catch((err) => { this.setState({ busy: null }); this.toast('bad', 'Action impossible', err.message); }); return; } this.setState({ busy: 'resend' }); this.later(() => { this.setState({ busy: null }); this.toast('ok', 'E-mail renvoyé', 'Nouveau lien signé valable 7 jours.'); }, 1000); },
      retry: () => { if (!MOCK) { this.setState({ busy: 'retry' }); API.admin.retry(s.selId).then(() => { this.setState({ busy: null }); this.toast('ok', 'Traitement relancé', 'Repris à l’étape de lecture.'); this.load(); }).catch((err) => { this.setState({ busy: null }); this.toast('bad', 'Action impossible', err.message); }); return; } this.setState({ busy: 'retry' }); this.later(() => { upd((j) => ({ ...j, statut: 'LECTURE', errMsg: null, final: { perf: 58, conf: 70, couv: 74, al: [['Info', 'Lecture partielle']], plan: [['P2', 'Plan de trésorerie à 13 semaines', 'compta']] } })); this.setState({ busy: null }); this.toast('info', 'Traitement relancé', 'Repris à l’étape de lecture.'); }, 900); },
      callClient: () => { if (!MOCK) { this.setState({ busy: 'call' }); API.admin.markCalled(s.selId).then(() => { this.setState({ busy: null }); this.toast('ok', 'Rappel noté', 'Le client a été recontacté.'); this.load(); }).catch((err) => { this.setState({ busy: null }); this.toast('bad', 'Action impossible', err.message); }); return; } upd((j) => ({ ...j, ent: 'Rappelé' })); this.toast('ok', 'Rappel noté', 'Le client a été recontacté.'); },
      markDone: () => { if (!MOCK) { this.setState({ busy: 'done' }); API.admin.markInterview(s.selId).then(() => { this.setState({ busy: null }); this.toast('ok', 'Entretien enregistré', sel.nom); this.load(); }).catch((err) => { this.setState({ busy: null }); this.toast('bad', 'Action impossible', err.message); }); return; } upd((j) => ({ ...j, ent: 'Fait' })); this.toast('ok', 'Entretien enregistré', sel.nom); },
      showLogoutModal: s.logoutModal,
      askLogout: () => this.setState({ logoutModal: true }),
      cancelLogout: () => this.setState({ logoutModal: false }),
      ovcClick: (e) => { if (e.target === e.currentTarget) this.setState({ logoutModal: false }); },
      logout: () => { API.admin.logout(); this.clearT(); this.setState({ logged: false, logoutModal: false, selId: null, lf: { mail: '', pw: '', code: '' }, toasts: [] }); },
      toasts
    };
  }
}
