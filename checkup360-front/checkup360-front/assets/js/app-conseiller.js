/*!
 * app-conseiller.js — tableau de bord des conseillers (connexion JWT, liste du jour, détail, actions).
 * En mode démo, les dépôts sont fictifs et avancent seuls ; en mode réel, la liste est rechargée toutes les 10 s.
 */
var API = window.CheckupAPI;
var MOCK = API.config.mock;

class Component extends DCLogic {
  constructor(...a) {
    super(...a);
    this.timers = [];
    this.FLOW = ['EN_ATTENTE', 'LECTURE', 'MAPPING_IA', 'CALCUL', 'INTERPRETATION', 'PDF', 'ENVOYE'];
    this.STL = { A_COMPLETER: 'À compléter', A_VALIDER: 'À valider', EN_ATTENTE: 'En attente', LECTURE: 'Lecture', MAPPING_IA: 'Analyse IA', CALCUL: 'Calcul', INTERPRETATION: 'Interprétation', PDF: 'PDF', ENVOYE: 'Envoyé', ERREUR: 'Erreur' };
    this.K = window.CheckupFormulaire;
    /* view : 'liste' | 'completer' | 'satisfaction' ; comp : dossier en cours de complétion ; sat : onglet Satisfaction */
    this.state = { logged: API.admin.isLogged(), lf: { mail: '', pw: '', code: '' }, pwShow: false, loginErr: null, loginBusy: false, day: '16', filter: 'all', q: '', typeF: '', selId: null, jobs: MOCK ? this.seed() : [], loading: false, toasts: [], logoutModal: false, busy: null, newId: null,
      view: 'liste', comp: null, sat: { loading: false, data: null, jour: '', type: '' } };
  }
  golden() {
    return {
      alertes: [['Critique', 'FNE non activée'], ['Élevée', 'Trésorerie nette négative (−12,5 M)'], ['Moyenne', 'CMU déclarée en retard'], ['Info', 'Performance fragile (score < 60)']],
      plan: [['P1', 'Activer la facture normalisée électronique (FNE)', 'sell'], ['P2', 'Régulariser la CMU', 'rh'], ['P2', 'Plan de trésorerie à 13 semaines', 'compta'], ['P2', 'Ramener le délai clients à 60 j (+24,4 M)', 'sell'], ['P3', 'Allonger le délai fournisseurs (+10,2 M)', 'compta'], ['P3', 'Gagner 2 points de marge brute (+8,4 M d’EBE/an)', 'sell']]
    };
  }
  seed() {
    const g = this.golden();
    const J = (ref, nom, type, secteur, eff, heure, statut, perf, conf, couv, ent, extra) => ({ id: ref, ref, nom, type, secteur, eff, heure, statut, perf, conf, couv, ent, dur: extra && extra.dur, indicatif: !!(extra && extra.ind), alertes: (extra && extra.al) || [], plan: (extra && extra.plan) || [], errMsg: extra && extra.err, final: extra && extra.final, manquants: (extra && extra.manq) || [], detail: extra && extra.detail });
    /* Dépôt incomplet (démo) : seules quelques réponses sont renseignées, sans fichier ni chiffre */
    const incomplet = { formulaire: { raison_sociale: 'Boulangerie Cocody Plateau', secteur: 'Commerce et distribution', effectif: 9, type_client: 'PROSPECT', regime_fiscal: 'REEL_SIMPLIFIE', tranche_ca: '50_200', forme_juridique: 'SARL', activite: { detail: true }, dgi: 'A_JOUR', cnps: 'NE_SAIT_PAS', cmu: 'NE_SAIT_PAS', fne: 'NE_SAIT_PAS', obligations: { greffe_rccm: 'FAIT' }, financement: { credit: 'NON', besoin: 'EQUIPEMENT' }, cap_2027: { categorie: 'vendre_plus', phrase: 'Ouvrir un second point de vente à Yopougon.' } },
      contact: { nom: 'Mariam Traoré', email: 'mariam@exemple.ci', telephone: '0707070707' }, saisie_manuelle: null, champs_completes: [], documents: [], elements_manquants: ['Documents comptables ou chiffres'], satisfaction: { type: 'attentes', attentes_cabinet: ['comptabilite', 'paie'], comptable_actuel: 'aucun', souhaite_rdv: true } };
    return [
      J('JPO-1612-022', 'Boulangerie Cocody Plateau', 'PROSPECT', 'Commerce', 9, '11:25', 'A_COMPLETER', null, null, null, null, { manq: ['Documents comptables ou chiffres'], detail: incomplet, final: { perf: 59, conf: 62, couv: 78, al: [['Élevée', 'CNPS : situation inconnue']], plan: [['P2', 'Vérifier la situation CNPS', 'rh'], ['P3', 'Plan de trésorerie à 13 semaines', 'compta']] } }),
      J('JPO-1612-001', 'Société Lagunaire de Négoce', 'ACTUEL', 'Commerce', 32, '09:12', 'ENVOYE', 68, 84, 100, 'Fait', { dur: '4 min 58', al: [['Moyenne', 'Délai clients 71 j']], plan: [['P2', 'Ramener le délai clients à 60 j', 'sell'], ['P3', 'Gagner 2 points de marge brute', 'sell']] }),
      J('JPO-1612-002', 'BTP Akwaba', 'PROSPECT', 'BTP', 58, '09:26', 'ENVOYE', 44, 59, 92, '10:30', { dur: '6 min 12', al: [['Critique', 'Régime plus léger que le CA ne le permet'], ['Élevée', 'CNPS en retard']], plan: [['P1', 'Activer la FNE', 'sell'], ['P2', 'Régulariser CNPS', 'rh'], ['P4', 'Stabiliser l’endettement', 'compta']] }),
      J('JPO-1612-003', 'Clinique Les Palmiers', 'REACTIVER', 'Santé', 41, '09:40', 'ERREUR', null, null, null, null, { err: 'OCR illisible : confiance globale 0,24 (seuil 0,30).' }),
      J('JPO-1612-004', 'Agro Bandama', 'ACTUEL', 'Agriculture', 120, '10:05', 'ENVOYE', 81, 96, 100, 'Fait', { dur: '5 min 21', al: [['Info', 'Masse salariale 31 % du CA']], plan: [['P3', 'Maintenir le délai clients sous 60 j', 'sell']] }),
      J('JPO-1612-005', 'Transports Comoé', 'PROSPECT', 'Transport', 19, '10:18', 'ENVOYE', 36, 42, 58, null, { dur: '7 min 03', ind: true, al: [['Critique', 'Risque critique (score < 40)'], ['Critique', 'Capitaux propres négatifs'], ['Élevée', 'Risque de redressement (conformité < 50)']], plan: [['P1', 'Activer la FNE', 'sell'], ['P1', 'Reconstituer les capitaux propres', 'compta'], ['P2', 'Plan de trésorerie à 13 semaines', 'compta']] }),
      J('JPO-1612-006', 'Yopougon Conseil', 'PROSPECT', 'Services', 8, '10:34', 'ENVOYE', 57, 75, 88, '11:30', { dur: '5 min 05', al: [['Élevée', 'FNE en cours d’activation']], plan: [['P1', 'Finaliser l’activation FNE', 'sell'], ['P3', 'Allonger le délai fournisseurs', 'compta']] }),
      J('JPO-1612-007', 'Pharmacie du Plateau Sud', 'REACTIVER', 'Pharmacie', 14, '10:51', 'ENVOYE', 72, 90, 97, null, { dur: '4 min 40', al: [['Info', 'Secteur exempté de FNE']], plan: [['P2', 'Régulariser la DISA', 'rh']] }),
      J('JPO-1612-017', 'Entreprise Exemple SARL', 'PROSPECT', 'Commerce', 24, '11:02', 'ENVOYE', 50, 75, 95, null, { dur: '5 min 22', al: g.alertes, plan: g.plan }),
      J('JPO-1612-018', 'Imprimerie San Pedro', 'PROSPECT', 'Industrie', 27, '11:14', 'CALCUL', null, null, null, null, { final: { perf: 63, conf: 71, couv: 90, al: [['Élevée', 'FNE non activée']], plan: [['P1', 'Activer la FNE', 'sell'], ['P3', 'Gagner 2 points de marge brute', 'sell']] } }),
      J('JPO-1612-019', 'Hôtel Assinie Lagune', 'ACTUEL', 'Hôtellerie', 46, '11:16', 'MAPPING_IA', null, null, null, null, { final: { perf: 55, conf: 88, couv: 93, al: [['Moyenne', 'Masse salariale 38 % du CA']], plan: [['P3', 'Optimiser la masse salariale', 'rh']] } }),
      J('JPO-1612-020', 'Groupe Scolaire Les Étoiles', 'PROSPECT', 'Éducation', 35, '11:18', 'LECTURE', null, null, null, null, { final: { perf: 47, conf: 64, couv: 81, al: [['Élevée', 'ITS en retard']], plan: [['P2', 'Régulariser l’ITS', 'rh'], ['P2', 'Plan de trésorerie à 13 semaines', 'compta']] } })
    ];
  }
  componentDidMount() { if (this.state.logged) this.startLive(); }
  /* Mise en forme d'un dépôt renvoyé par GET /api/admin/diagnostics */
  fromApi(d) {
    const t = d.created_at ? new Date(d.created_at) : null;
    const mod = (m) => { const x = (m || '').toLowerCase(); return x.includes('rh') ? 'rh' : x.includes('compta') ? 'compta' : x.includes('legal') ? 'legal' : x.includes('task') ? 'task' : 'sell'; };
    const niv = { critique: 'Critique', elevee: 'Élevée', 'élevée': 'Élevée', moyenne: 'Moyenne', info: 'Info' };
    return {
      id: d.id || d.job_id, ref: d.reference || d.ref || d.job_id || d.id, nom: d.nom_reel || d.entreprise || d.nom || '—',
      type: d.type_client || 'PROSPECT', secteur: d.secteur || '—', eff: d.effectif || '—',
      heure: d.heure || (t ? String(t.getHours()).padStart(2, '0') + ':' + String(t.getMinutes()).padStart(2, '0') : '--:--'),
      statut: d.statut || 'EN_ATTENTE', perf: d.score_performance ?? null, conf: d.score_conformite ?? null, couv: d.couverture_pct ?? null,
      ent: d.entretien_realise ? 'Fait' : d.rappel_effectue ? 'Rappelé' : (d.entretien ? (d.entretien_jour && !(d.jours_visite || []).every((j) => j === d.entretien_jour) ? d.entretien_jour.slice(8) + '/12 ' : '') + d.entretien : null), indicatif: !!d.indicatif,
      alertes: (d.alertes || []).map((a) => Array.isArray(a) ? a : [niv[(a.niveau || '').toLowerCase()] || a.niveau || 'Info', a.texte || a.message || '']),
      plan: (d.plan_action || []).map((p) => Array.isArray(p) ? p : [p.priorite || p.prio, p.action, mod(p.module || p.outil)]),
      errMsg: d.erreur || null, journal: d.journal || null, auditApi: d.audit || null, manquants: d.elements_manquants || [], mode: d.mode_donnees || 'fichiers', planning: !!d.planning_disponible
    };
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
      forme_juridique: t(f.forme_juridique), tranche_ca: t(f.tranche_ca), regime_fiscal: t(f.regime_fiscal), factures_mois: t(f.factures_mois),
      activite: { ...(f.activite || {}) }, fne: t(f.fne), dgi: t(f.dgi), cnps: t(f.cnps), cmu: t(f.cmu), obligations: { ...(f.obligations || {}) },
      financement: { credit: t(fin.credit), mensualite: t(fin.mensualite), besoin: t(fin.besoin), montant: t(fin.montant), factures_attente: t(fin.factures_attente) },
      cap_2027: { categorie: t(cap.categorie), phrase: t(cap.phrase) }, chiffres };
  }
  /* Modifications du brouillon, au format du PATCH /api/admin/diagnostics/{id}/reponses ; null si rien n'a changé */
  diff(d, o) {
    const rep = {}, same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    ['raison_sociale', 'ncc', 'secteur', 'commune', 'contact_nom', 'contact_telephone', 'forme_juridique', 'tranche_ca', 'regime_fiscal', 'factures_mois', 'fne'].forEach((k) => { if (d[k] !== o[k]) rep[k] = d[k] === '' ? null : d[k]; });
    if (d.effectif !== o.effectif) rep.effectif = d.effectif === '' ? null : Number(d.effectif);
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
    const serveur = { 'activite.tva_exoneree': 'tva_exoneree', dgi: 'statut_dgi', cnps: 'statut_cnps', cmu: 'statut_cmu' };  /* mêmes noms que le registre champs_completes du serveur */
    return [...ks].filter((k) => k !== 'chiffres' && (a[k] || '') !== (b[k] || '')).map((k) => serveur[k] || k);
  }
  /* Libellé lisible d'un champ du registre champs_completes ('obligations.greffe_rccm', 'saisie_manuelle.N.CA'…) */
  libelle(champ) {
    const K = this.K, simple = { raison_sociale: 'Raison sociale', ncc: 'NCC', secteur: 'Secteur d’activité', effectif: 'Nombre de salariés', commune: 'Commune', contact_nom: 'Nom du contact', contact_telephone: 'Téléphone du contact', forme_juridique: 'Forme juridique', tranche_ca: 'Chiffre d’affaires', regime_fiscal: 'Régime fiscal', factures_mois: 'Factures par mois', tva_exoneree: 'Exonéré de TVA', 'financement.credit': 'Crédit en cours', 'financement.mensualite': 'Mensualité', 'financement.besoin': 'Besoin de financement', 'financement.montant': 'Montant du besoin', 'financement.factures_attente': 'Factures en attente', 'cap_2027.categorie': 'Priorité 2027', 'cap_2027.phrase': 'Objectif 2027' };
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
  detailDemo(j) { return j.detail || { formulaire: { raison_sociale: j.nom, secteur: j.secteur, effectif: j.eff, type_client: j.type, activite: {}, obligations: {}, financement: {}, cap_2027: {} }, contact: {}, saisie_manuelle: null, champs_completes: [], documents: [], elements_manquants: j.manquants || [] }; }
  openComp(id) {
    const j = this.state.jobs.find((x) => x.id === id);
    if (!j) return;
    this.setState({ view: 'completer', selId: null, comp: { id, loading: true, ref: j.ref, nom: j.nom, statut: j.statut, d: null, o: null, champs: [], docs: [], manquants: j.manquants || [], busy: null, avis: null, valide: null } });
    window.scrollTo({ top: 0 });
    const done = (det) => { const d = this.brouillon(det); this.setState((st) => ({ comp: { ...st.comp, loading: false, d, o: this.clone(d), champs: det.champs_completes || [], docs: det.documents || [], manquants: det.elements_manquants || [], statut: det.statut || st.comp.statut, avis: det.satisfaction || null, valide: det.valide_par || null } })); };
    if (MOCK) { done(this.detailDemo(j)); return; }
    API.admin.detail(id).then(done).catch((err) => { this.toast('bad', 'Dossier indisponible', err.message); this.setState({ view: 'liste', comp: null }); });
  }
  closeComp() { this.setState({ view: 'liste', comp: null }); }
  /* Mise à jour de l'état du dossier à partir d'une vue détail renvoyée par le serveur */
  appliqueDetail(det, extra) {
    const d = this.brouillon(det);
    this.setState((st) => ({ comp: { ...st.comp, d, o: this.clone(d), champs: det.champs_completes || [], docs: det.documents || [], manquants: det.elements_manquants || [], statut: det.statut || st.comp.statut, avis: det.satisfaction || st.comp.avis, valide: det.valide_par || null, busy: null, ...(extra || {}) } }));
  }
  setD(p, v, bascule) {
    this.setState((s) => {
      const d = this.clone(s.comp.d);
      if (p.startsWith('chiffres.')) { const k = p.slice(9), neg = /^\s*-/.test(v); d.chiffres[k] = (neg ? '-' : '') + String(v).replace(/[^\d\s]/g, ''); }
      else { const parts = p.split('.'); let node = d; for (let i = 0; i < parts.length - 1; i++) { node[parts[i]] = node[parts[i]] || {}; node = node[parts[i]]; } const k = parts[parts.length - 1]; node[k] = bascule && node[k] === v ? '' : v; }
      return { comp: { ...s.comp, d } };
    });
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
      const maj = { ...c, champs, o: this.clone(c.d), manquants: aDesChiffres ? [] : c.manquants, busy: null };
      this.setState({ comp: maj, jobs: this.state.jobs.map((j) => (j.id === c.id ? { ...j, manquants: maj.manquants, detail: { ...this.detailDemo(j), champs_completes: champs } } : j)) });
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
    API.admin.ajouterDocuments(c.id, list).then((det) => { this.setState((st) => ({ comp: { ...st.comp, docs: det.documents || [], manquants: det.elements_manquants || [], statut: det.statut || st.comp.statut, busy: null } })); this.toast('ok', 'Documents ajoutés', list.length + ' fichier(s) rattaché(s) au dossier.'); this.load(); })
      .catch((err) => { this.setState((st) => ({ comp: { ...st.comp, busy: null } })); this.toast('bad', 'Ajout impossible', err.message); });
  }
  generer() {
    const c = this.state.comp;
    this.saveComp(true).then(() => {
      this.setState((st) => ({ comp: { ...st.comp, busy: 'gen' } }));
      if (MOCK) {
        this.later(() => {
          const j = this.state.jobs.find((x) => x.id === c.id), fin = (j && j.final) || { perf: 60, conf: 70, couv: 80, al: [], plan: [] };
          this.setState({ comp: { ...this.state.comp, statut: 'A_VALIDER', busy: null }, jobs: this.state.jobs.map((x) => (x.id === c.id ? { ...x, statut: 'A_VALIDER', perf: fin.perf, conf: fin.conf, couv: fin.couv, alertes: fin.al, plan: fin.plan, manquants: [] } : x)) });
          this.toast('ok', 'Rapport généré', 'Relisez-le puis validez l’envoi au client.');
        }, 1600);
        return;
      }
      API.admin.generer(c.id).then((det) => { this.appliqueDetail(det); this.toast('ok', 'Rapport généré', 'Relisez-le puis validez l’envoi au client.'); this.load(); })
        .catch((err) => { this.setState((st) => ({ comp: { ...st.comp, busy: null } })); this.toast('bad', 'Génération impossible', err.message); });
    }).catch(() => {});
  }
  validerEnvoi(id) {
    this.setState({ busy: 'valider' });
    if (MOCK) {
      this.later(() => { this.setState((st) => ({ busy: null, view: 'liste', comp: null, jobs: st.jobs.map((j) => (j.id === id ? { ...j, statut: 'ENVOYE' } : j)) })); this.toast('ok', 'Rapport envoyé', 'Le client le reçoit par e-mail ; le cabinet est en copie.'); }, 900);
      return;
    }
    API.admin.validerEnvoi(id).then(() => { this.setState({ busy: null, view: 'liste', comp: null }); this.toast('ok', 'Rapport envoyé', 'Le client le reçoit par e-mail ; le cabinet est en copie.'); this.load(); })
      .catch((err) => { this.setState({ busy: null }); this.toast('bad', 'Envoi impossible', err.message); });
  }
  /* Ouvre le détail : journal et audit réels lus sur l'API */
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
    this.setState({ selId: id });
    if (MOCK) return;
    API.admin.detail(id).then((d) => this.setState((st) => ({ jobs: st.jobs.map((j) => (j.id === id ? { ...j, journal: d.journal || [], auditApi: d.audit || [], errMsg: d.erreur || j.errMsg } : j)) })))
      .catch((err) => this.toast('bad', 'Détail indisponible', err.message));
  }
  load() {
    if (MOCK) return;
    const day = { '16': '2026-12-16', '17': '2026-12-17', '18': '2026-12-18' }[this.state.day];
    this.setState({ loading: true });
    API.admin.list(day).then((r) => this.setState((st) => ({ jobs: (r.items || r || []).map((d) => { const n = this.fromApi(d); const old = st.jobs.find((x) => x.id === n.id); return old && old.journal ? { ...n, journal: old.journal, auditApi: old.auditApi } : n; }), loading: false }), () => { if (this.state.selId) this.openJob(this.state.selId); })).catch((e) => {
      this.setState({ loading: false });
      if (e.status === 401) { API.admin.logout(); this.setState({ logged: false, loginErr: 'Session expirée : reconnectez-vous.' }); }
      else this.toast('bad', 'Chargement impossible', e.message);
    });
  }
  componentDidUpdate(pp, ps) { if (ps.day !== this.state.day && this.state.logged) this.load(); }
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
      const nj = { id: 'JPO-1612-021', ref: 'JPO-1612-021', nom: 'Quincaillerie Adjamé Centrale', type: 'ACTUEL', secteur: 'Commerce', eff: 12, heure: '11:21', statut: 'EN_ATTENTE', perf: null, conf: null, couv: null, ent: null, alertes: [], plan: [], final: { perf: 61, conf: 80, couv: 96, al: [['Moyenne', 'Délai clients 66 j']], plan: [['P2', 'Ramener le délai clients à 60 j', 'sell']] } };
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
    const typeL = { ACTUEL: 'Actuel', REACTIVER: 'À réactiver', PROSPECT: 'Prospect' }[j.type];
    const typeCls = { ACTUEL: 'b-dark', REACTIVER: 'b-acc', PROSPECT: 'b-info' }[j.type];
    const stCls = j.statut === 'ENVOYE' ? 'b-ok' : j.statut === 'ERREUR' ? 'b-bad' : j.statut === 'A_COMPLETER' ? 'b-warn' : j.statut === 'A_VALIDER' ? 'b-acc' : 'b-run';
    const prog = Math.round((this.FLOW.indexOf(j.statut) + 0.5) / 7 * 100);
    const nivCls = { Critique: 'b-bad', 'Élevée': 'b-warn', Moyenne: 'b-acc', Info: 'b-info' };
    const prioCls = { P1: 'b-bad', P2: 'b-dark', P3: 'b-acc', P4: '' };
    const modL = { sell: 'Flow Sell', rh: 'Flow RH', compta: 'Flow Compta', legal: 'Flow Legal', task: 'Flow Task' };
    const idx = j.statut === 'ERREUR' ? 1 : this.FLOW.indexOf(j.statut);
    const [hh, mm] = j.heure.split(':').map(Number);
    const tAt = (k) => { const t = hh * 60 + mm + k; return String(Math.floor(t / 60)).padStart(2, '0') + ':' + String(t % 60).padStart(2, '0'); };
    const hm = (iso) => { if (!iso) return '--:--'; const d = new Date(iso); return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); };
    const real = !MOCK;
    const hist = real ? (j.journal || []).map((ev) => ({ t: hm(ev.t), l: ev.message, c: ev.niveau === 'erreur' ? '#DC2626' : ev.niveau === 'ok' ? '#15803D' : '#000000' })) : this.FLOW.slice(0, Math.max(1, idx + 1)).map((st, k) => ({ t: tAt(k), l: this.STL[st], c: k === idx && run ? '#FFD700' : '#000000' }));
    if (!real && j.statut === 'ERREUR') hist.push({ t: tAt(2), l: 'Erreur : ' + (j.errMsg || 'lecture impossible'), c: '#DC2626' });
    if (j.ent === 'Fait') hist.push({ t: tAt(40), l: 'Entretien réalisé', c: '#15803D' });
    return {
      ...j, typeL, typeCls, stCls, stL: this.STL[j.statut], running: run, prog,
      hasScore: has, noScore: !has, gp: has ? this.grade(j.perf) : '', gc: has ? this.grade(j.conf) : '',
      gpCls: has ? this.gradeCls(j.perf) : '', gcCls: has ? this.gradeCls(j.conf) : '',
      couvL: j.couv != null ? j.couv + ' %' : '—',
      entL: j.ent === 'Fait' ? 'Réalisé' : j.ent === 'Rappelé' ? 'Client rappelé' : j.ent ? 'Réservé ' + j.ent : j.statut === 'ERREUR' ? 'Rappel à faire' : '—',
      entDone: j.ent === 'Fait', entBtn: j.ent === 'Fait' ? 'Entretien réalisé' : 'Marquer l’entretien réalisé',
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
    const sections = [
      { k: 'identite', t: 'Identité et contact', fields: [text('raison_sociale', 'Raison sociale'), select('secteur', 'Secteur d’activité', K.SECTEURS.map((x) => [x, x]), true), text('effectif', 'Nombre de salariés'), text('commune', 'Commune'), text('ncc', 'NCC'), text('contact_nom', 'Nom du contact'), text('contact_telephone', 'Téléphone du contact')] },
      { k: 'activite', t: 'Activité', fields: [select('tranche_ca', 'Chiffre d’affaires de l’an dernier', K.CA_TR), select('regime_fiscal', 'Régime fiscal', K.REGIME), select('forme_juridique', 'Forme juridique', K.FORME), select('factures_mois', 'Factures émises par mois', K.FACT), cases] },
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
    return { loading: false, nom: c.nom, ref: c.ref, ro, sections, oblBlocs, chiffresGroups, dirty, saveDis: !dirty || ro || !!c.busy,
      isComp: c.statut === 'A_COMPLETER' || c.statut === 'ERREUR', isVal: c.statut === 'A_VALIDER', isEnv: c.statut === 'ENVOYE', stL: this.STL[c.statut] || c.statut,
      manquants: (c.manquants || []).map((t, i) => ({ k: i, t })), hasManquants: (c.manquants || []).length > 0,
      docs: (c.docs || []).map((x) => ({ k: x.id, nom: x.nom, taille: taille(x.taille), par: x.ajoute_par === 'cabinet' ? 'Ajouté par le cabinet' : 'Déposé par le client' })), noDocs: (c.docs || []).length === 0,
      addDocs: (e) => { this.addDocs(e.target.files); e.target.value = ''; },
      champs: (c.champs || []).slice().reverse().map((x, i) => ({ k: i, l: this.libelle(x.champ), ancienne: this.valeur(x.ancienne), nouvelle: this.valeur(x.nouvelle), meta: [x.par, when(x.le)].filter(Boolean).join(' · '), detail: x.ancienne != null || x.nouvelle != null })), hasChamps: (c.champs || []).length > 0,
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
    const dayJobs = MOCK ? (s.day === '16' ? s.jobs : []) : s.jobs;
    const q = s.q.trim().toLowerCase();
    const match = (j) => {
      if (s.typeF && j.type !== s.typeF) return false;
      if (q && !(j.nom.toLowerCase().includes(q) || j.ref.toLowerCase().includes(q))) return false;
      if (s.filter === 'comp') return j.statut === 'A_COMPLETER';
      if (s.filter === 'val') return j.statut === 'A_VALIDER';
      if (s.filter === 'run') return this.FLOW.indexOf(j.statut) >= 0 && j.statut !== 'ENVOYE';
      if (s.filter === 'sent') return j.statut === 'ENVOYE';
      if (s.filter === 'err') return j.statut === 'ERREUR';
      return true;
    };
    const rows = dayJobs.filter(match).sort((a, b) => b.heure.localeCompare(a.heure)).map((j) => ({ ...this.decorate(j), trCls: (s.selId === j.id ? 'sel ' : '') + (s.newId === j.id ? 'new' : ''), open: () => this.openJob(j.id) }));
    const run = dayJobs.filter((j) => this.FLOW.indexOf(j.statut) >= 0 && j.statut !== 'ENVOYE').length;
    const sentJ = dayJobs.filter((j) => j.statut === 'ENVOYE' && j.perf != null);
    const err = dayJobs.filter((j) => j.statut === 'ERREUR').length;
    const aCompleter = dayJobs.filter((j) => j.statut === 'A_COMPLETER').length, aValider = dayJobs.filter((j) => j.statut === 'A_VALIDER').length;
    const avg = (k) => sentJ.length ? Math.round(sentJ.reduce((a, j) => a + j[k], 0) / sentJ.length) : '—';
    const chip = (id, l, n) => ({ l, n, cls: s.filter === id ? 'chip on' : 'chip', pressed: s.filter === id ? 'true' : 'false', pick: () => this.setState({ filter: id }) });
    const selJob = s.jobs.find((j) => j.id === s.selId);
    const sel = selJob ? this.decorate(selJob) : { hist: [], audit: [], alertes: [], plan: [] };
    const filtersOn = s.filter !== 'all' || q || s.typeF;
    const dayL = { '16': 'Mercredi 16 décembre 2026 · jour 1', '17': 'Jeudi 17 décembre 2026 · jour 2', '18': 'Vendredi 18 décembre 2026 · jour 3' };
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
      days: [['16', 'Mer. 16'], ['17', 'Jeu. 17'], ['18', 'Ven. 18']].map(([v, l]) => ({ l, cls: s.day === v ? 'tab on' : 'tab', pressed: s.day === v ? 'true' : 'false', pick: () => this.setState({ day: v, selId: null }) })),
      dayLong: dayL[s.day], userName: name, initials,
      stats: { total: dayJobs.length, capPct: Math.min(100, Math.round(dayJobs.length / 15 * 100)), sent: sentJ.length, run, err, p: avg('perf'), c: avg('conf'), avg: sentJ.length ? '5 min 31' : '—' },
      chips: [chip('all', 'Tous', dayJobs.length), chip('comp', 'À compléter', aCompleter), chip('val', 'À valider', aValider), chip('run', 'En cours', run), chip('sent', 'Envoyés', sentJ.length), chip('err', 'Erreurs', err)],
      aCompleter, aValiderN: aValider, hasTodo: aCompleter + aValider > 0, showTodoComp: aCompleter > 0, showTodoVal: aValider > 0, todoComp: () => this.setState({ filter: 'comp' }), todoVal: () => this.setState({ filter: 'val' }),
      showListe: s.view === 'liste', showComp: s.view === 'completer', showSat: s.view === 'satisfaction',
      views: [['portefeuille', 'Portefeuille JPO'], ['liste', 'Diagnostics'], ['satisfaction', 'Satisfaction']].map(([v, l]) => ({ l, cls: s.view === v || (v === 'liste' && s.view === 'completer') ? 'tab on' : 'tab', pressed: s.view === v ? 'true' : 'false', pick: () => (v === 'portefeuille' ? window.location.assign('portefeuille.html') : v === 'satisfaction' ? this.openSat() : this.setState({ view: 'liste', comp: null })) })),
      comp: this.valsCompletion(), sat: this.valsSatisfaction(),
      openComp: () => this.openComp(s.selId), valider: () => this.validerEnvoi(s.selId), validerCls: s.busy === 'valider' ? 'loading' : '',
      q: s.q, typeF: s.typeF,
      onQ: (e) => this.setState({ q: e.target.value }),
      onType: (e) => this.setState({ typeF: e.target.value }),
      rows, hasRows: rows.length > 0, noRows: rows.length === 0,
      emptyTitle: dayJobs.length ? 'Aucun dépôt ne correspond' : 'Journée à venir',
      emptyText: dayJobs.length ? 'Modifiez la recherche ou les filtres pour retrouver un diagnostic.' : 'Les dépôts de ce jour apparaîtront ici en temps réel dès l’ouverture du stand à 9 h.',
      canReset: !!filtersOn && dayJobs.length > 0,
      resetFilters: () => this.setState({ filter: 'all', q: '', typeF: '' }),
      exportCsv: () => MOCK ? this.toast('info', 'Export prêt', 'diagnostics_' + s.day + '-12-2026.csv · ' + dayJobs.length + ' lignes (mode démo)') : API.admin.exportCsv({ '16': '2026-12-16', '17': '2026-12-17', '18': '2026-12-18' }[s.day]).catch((err) => this.toast('bad', 'Export impossible', err.message)),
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
