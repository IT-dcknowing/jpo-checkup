/*!
 * app-visiteur.js — logique du site visiteur (accueil, connexion par code, formulaire en 6 étapes,
 * suivi en direct, résultat, Mes diagnostics). Toutes les données passent par window.CheckupAPI.
 */
var API = window.CheckupAPI;

class Component extends DCLogic {
  constructor(...a) {
    super(...a);
    this.timers = [];
    this.fileObjs = {};
    this.unsub = null;
    this.poll = null;
    this.K = {
      ...window.CheckupFormulaire,
      JOUR: [['2026-12-16', 'Mer. 16 · 08h30'], ['2026-12-17', 'Jeu. 17 · 08h30'], ['2026-12-18', 'Ven. 18 · 08h30']],
      JOURL: { '2026-12-16': 'Mercredi 16 décembre 2026', '2026-12-17': 'Jeudi 17 décembre 2026', '2026-12-18': 'Vendredi 18 décembre 2026' },
      MAX_FILES: 10,
      DOCS: [['balance', 'Balance générale', 'Le plus complet : il suffit souvent à lui seul.', true], ['cr', 'Compte de résultat', 'Chiffre d’affaires, achats, charges et résultat.', false], ['bilan', 'Bilan', 'Actif, passif, trésorerie et dettes.', false], ['autre', 'Autres documents', 'Plusieurs fichiers possibles : journaux de ventes, d’achats, de paie, grand livre…', false]],
      STEPS: [
        ['Vous', 'Vous et votre entreprise', 'Ces informations identifient le dossier, choisissent les repères adaptés à votre secteur et préparent votre visite.'],
        ['Votre activité', 'Votre activité', 'Quelques repères pour reconnaître votre régime et les règles qui vous concernent. « Je ne sais pas » est accepté.'],
        ['Vos obligations', 'Vos obligations', 'Une réponse par ligne, selon ce que vous savez. Elles alimentent votre conformité et votre planning 2027.'],
        ['Financement', 'Financement : trois questions', 'Le reste (fonds propres, capacité de remboursement, endettement) est lu dans vos chiffres.'],
        ['Votre cap 2027', 'Votre cap 2027', 'Votre objectif ouvre la dernière page de votre rapport.'],
        ['Documents et avis', 'Vos documents et votre avis', 'Déposez vos fichiers, tapez vos chiffres, ou les deux. Rien n’est obligatoire : sans chiffres, votre collaborateur complète le dossier avec vous.']
      ],
      LUMA: 'https://luma.com/adx35b73', // inscription à l'événement, gérée hors de ce site
      JOURS: ['2026-12-16', '2026-12-17', '2026-12-18'],
      COURT: { '2026-12-16': 'Mer. 16', '2026-12-17': 'Jeu. 17', '2026-12-18': 'Ven. 18' },
      MOYEN: { '2026-12-16': 'Mercredi 16 décembre', '2026-12-17': 'Jeudi 17 décembre', '2026-12-18': 'Vendredi 18 décembre' },
      VISITE: { '2026-12-16': ['Mercredi 16 décembre · 08h30', 'Ouverture et entretiens individuels'], '2026-12-17': ['Jeudi 17 décembre · 08h30', 'Panels (fiscalité, bénéficiaire effectif, IA) et entretiens individuels'], '2026-12-18': ['Vendredi 18 décembre · 08h30', 'Plénière de clôture et démonstration de La Suite Flow'] },
      /* Un entretien occupe 45 minutes. Mêmes créneaux côté serveur (backend/app/evenement.py). */
      SLOTS: { '2026-12-16': ['09:00', '09:45', '10:30', '11:15', '12:00', '14:00', '14:45', '15:30'], '2026-12-17': ['14:15', '15:00', '15:45', '16:30'], '2026-12-18': ['14:00', '14:45'] },
      STAGES: [['Lecture', 'Fichiers, encodage, OCR'], ['Analyse', 'Extraction IA et contrôles'], ['Calcul', 'Indicateurs et scores'], ['Rapport', 'Interprétation et rapport Word'], ['Envoyé', 'E-mail et Mes diagnostics']],
      ETAPE: { EN_ATTENTE: 0, LECTURE: 0, MAPPING_IA: 1, CALCUL: 2, INTERPRETATION: 3, PDF: 3, ENVOYE: 5 },
      /* [heure, titre, détail, repère ('diag' | 'panel' | 'pleniere'), intervenants (facultatif, masqué si vide)] */
      PROG: {
        '2026-12-16': [
          ['08:30', 'Accueil des visiteurs', 'Enregistrement, badges, café'],
          ['08:45', 'Ouverture des Journées Portes Ouvertes', 'Mot de bienvenue de la direction et présentation du parcours des 3 jours'],
          ['09:00', 'Entretiens individuels Check-up 360', 'Sur rendez-vous, jusqu’à 12h45', 'diag'],
          ['12:45', 'Pause', ''],
          ['14:00', 'Entretiens individuels Check-up 360', 'Sur rendez-vous, jusqu’à 16h30', 'diag']
        ],
        '2026-12-17': [
          ['08:30', 'Accueil des participants', 'Enregistrement, café, mot d’introduction'],
          ['11:00', 'Panel 1 · Fiscalité 2027 : ce qui change pour votre entreprise', 'FNE, contrôles, régime fiscal, pénalités · échanges et questions du public', 'panel', ''],
          ['11:45', 'Panel 2 · Bénéficiaire effectif : qui possède vraiment votre entreprise ?', 'Obligations de déclaration, risques, exigences des banques · échanges et questions', 'panel', ''],
          ['12:30', 'Panel 3 · L’intelligence artificielle dans l’entreprise', 'Ce que l’IA peut faire dès aujourd’hui dans une PME, et ses limites · échanges et questions', 'panel', ''],
          ['13:15', 'Déjeuner et échanges', ''],
          ['14:15', 'Entretiens individuels Check-up 360', 'Sur rendez-vous, jusqu’à 17h30', 'diag']
        ],
        '2026-12-18': [
          ['08:30', 'Accueil des participants', 'Enregistrement, café'],
          ['09:00', 'Ouverture par la direction', ''],
          ['09:10', 'Ce que nous avons vu en deux jours', 'Bilan anonymisé des diagnostics : les risques et les leviers les plus fréquents', 'pleniere'],
          ['09:40', 'Deux entreprises, deux situations', 'L’entreprise équipée face à l’entreprise non équipée', 'pleniere'],
          ['09:55', 'Démonstration en direct de La Suite Flow', 'Facture FNE, comptabilité sans ressaisie, paie', 'pleniere'],
          ['10:40', 'Témoignage client', '', 'pleniere'],
          ['10:55', 'L’offre des Journées Portes Ouvertes', 'Valable jusqu’au 31 décembre 2026', 'pleniere'],
          ['11:10', 'Questions, échanges et prise de rendez-vous', ''],
          ['11:45', 'Clôture et cocktail', 'Photo de groupe'],
          ['14:00', 'Entretiens individuels de rattrapage', 'Pour ceux qui n’ont pas pu venir mercredi ou jeudi · sur rendez-vous, jusqu’à 16h00', 'diag']
        ]
      }
    };
    this.state = this.initial();
  }
  initial() {
    return { screen: 'accueil', step: 1, f: this.emptyForm(), files: {}, err: {}, dragSlot: null, modal: null, busy: false, toasts: [],
      stage: 0, logs: [], pct: 0, elapsed: 0, failed: false, done: false, job: '', jobId: null, result: null, count: { p: 0, c: 0 }, confetti: false,
      rdv: null, slotPick: null, slotDayPick: null, takenBy: {}, dl: null, relecture: false, charteBusy: null, charteErr: {}, dlc: null,
      user: null, auth: { step: 'email', email: '', code: '', err: null, busy: false, resendIn: 0, intent: 'diag' }, diags: [], diagsLoading: false, progDay: '2026-12-16' };
  }
  emptyForm() {
    return { typeClient: '', raison: '', ncc: '', secteur: '', effectif: '', commune: '', nom: '', tel: '', jours: [], creneau: '',
      trancheCa: '', caExact: '', honAct: '', honPer: 'M', regime: '', forme: '', factures: '', act: {},
      obl: {}, fin: { credit: '', mensualite: '', besoin: '', montant: '', factures: '' }, cap: { cat: '', phrase: '' },
      modes: { fichiers: true, saisie: false }, chiffres: {},
      avis: { note: '', reco: '', forts: [], fortsLibre: '', mieux: [], mieuxLibre: '', attentes: '', recontact: '' },
      attentes: { choix: [], comptable: '', manque: '', rdv: '' }, consent: false };
  }
  sampleForm() {
    return { ...this.emptyForm(), typeClient: 'PROSPECT', raison: 'Entreprise Exemple SARL', secteur: 'Commerce et distribution', effectif: '24', commune: 'Cocody', jours: ['2026-12-16'], nom: 'Aïcha Koné', tel: '07 00 00 00 00',
      trancheCa: '50_200', regime: 'REEL_SIMPLIFIE', forme: 'SARL', factures: '50_200', act: { detail: true },
      obl: { dgi: 'A_JOUR', cnps: 'A_JOUR', cmu: 'EN_RETARD', fne: 'NON_ACTIVE', it_contrats: 'FAIT', mairie_taxes: 'FAIT' }, fin: { credit: 'NON', mensualite: '', besoin: 'TRESORERIE', montant: '15 000 000', factures: 'OUI' },
      cap: { cat: 'financement', phrase: 'Ouvrir un second dépôt à Yopougon.' } };
  }
  componentDidMount() {
    const s = API.session();
    const draft = this.loadDraft();
    this.setState({ user: s ? { email: s.email } : null, f: draft || this.state.f, progDay: this.jourDuDepot() }, () => { if (s) this.refreshDiags(); });
    this.tick = setInterval(() => {
      const a = this.state.auth;
      if (a.resendIn > 0) this.setState({ auth: { ...a, resendIn: a.resendIn - 1 } });
    }, 1000);
    const e = this.props.ecran;
    if (e && API.config.mock) this.demoScreen(e);
    // Session ouverte depuis un lien reçu par e-mail (ou un autre onglet)
    if (API.onSession) API.onSession((sess) => { this.setState({ user: { email: sess.email } }, () => this.refreshDiags()); });
    const linkErr = API.linkError && API.linkError();
    if (linkErr) { this.setState({ screen: 'auth' }); this.toast('bad', 'Lien expiré', linkErr); }
  }
  componentWillUnmount() { this.clearT(); clearInterval(this.tick); this.stopPoll(); if (this.unsub) this.unsub(); }
  componentDidUpdate(pp, ps) {
    if (ps.screen !== this.state.screen || ps.step !== this.state.step || ps.auth.step !== this.state.auth.step) { try { window.scrollTo({ top: 0, behavior: 'smooth' }); } catch (e) {} }
    if (this.state.modal && ps.modal !== this.state.modal) setTimeout(() => { try { const b = document.querySelector('.mdl .mf .btn-a, .mdl .mf .btn-p, .mdl button'); if (b) b.focus(); } catch (e) {} }, 40);
    if (this.state.screen === 'auth' && this.state.auth.step === 'code' && ps.auth.step !== 'code') setTimeout(() => { try { const i = document.getElementById('a-code'); if (i) i.focus(); } catch (e) {} }, 60);
    if (ps.f !== this.state.f && this.state.screen === 'form') this.saveDraft();
    const etapeVous = this.state.screen === 'form' && this.state.step === 1;  // jours de visite et créneaux d'entretien
    if (etapeVous && (ps.screen !== 'form' || ps.step !== 1)) this.loadTaken(this.K.JOURS);
    if (ps.screen !== this.state.screen) {
      if (this.state.screen === 'espace') { this.refreshDiags(); this.startPoll(); } else this.stopPoll();
    }
  }
  /* Brouillon local : ni le consentement, ni les montants saisis (dont le chiffre d'affaires exact et l'honoraire actuel), ni l'avis ne sont conservés sur l'appareil (poste partagé aux JPO) */
  saveDraft() { try { const { consent, chiffres, caExact, honAct, avis, attentes, ...rest } = this.state.f; localStorage.setItem('ck_draft', JSON.stringify(rest)); } catch (e) {} }
  loadDraft() { try { const d = JSON.parse(localStorage.getItem('ck_draft')); if (!d) return null;
    const e = this.emptyForm();
    const jours = d.jours || (d.jour ? [d.jour] : []); // brouillon enregistré avant le choix multiple
    const ancien = !!d.statuts; // brouillon d'avant la refonte du 9 décembre 2026 : les réponses sont reprises, pas la relation (sens modifié)
    const obl = { ...(d.obl || {}) }, act = { ...(d.act || {}) };
    if (ancien) {
      if (d.statuts.DGI) obl.dgi = d.statuts.DGI;
      if (d.statuts.CNPS) obl.cnps = d.statuts.CNPS;
      if (d.statuts.CMU) obl.cmu = d.statuts.CMU;
      if (d.fne) obl.fne = d.fne === 'EN_COURS_ACTIVATION' ? 'NON_ACTIVE' : d.fne;
      if (d.tva === 'OUI') act.tva_exoneree = true;
    }
    const { statuts, tva, fne, ...rest } = d;
    return { ...e, ...rest, jours, obl, act, fin: { ...e.fin, ...d.fin }, cap: { ...e.cap, ...d.cap }, modes: { ...e.modes, ...d.modes },
      typeClient: ancien ? '' : d.typeClient || '', consent: false }; } catch (e) { return null; } }
  clearDraft() { try { localStorage.removeItem('ck_draft'); } catch (e) {} }

  /* Écrans de démonstration (?ecran=...) — uniquement en mode démo */
  demoScreen(e) {
    const u = { email: 'direction@exemple.ci' };
    const sf = { ...this.sampleForm(), consent: true };
    const map = {
      'connexion-email': { screen: 'auth' }, 'connexion-code': { screen: 'auth', auth: { ...this.state.auth, step: 'code', email: u.email, resendIn: 24 } },
      'etape-1': { screen: 'form', step: 1, user: u }, 'etape-2': { screen: 'form', step: 2, user: u, f: sf }, 'etape-2-client': { screen: 'form', step: 2, user: u, f: { ...sf, typeClient: 'ACTUEL' } }, 'etape-3': { screen: 'form', step: 3, user: u, f: sf }, 'etape-4': { screen: 'form', step: 4, user: u, f: sf },
      'etape-5': { screen: 'form', step: 5, user: u, f: sf }, 'etape-6': { screen: 'form', step: 6, user: u, f: { ...sf, consent: false } },
      'etape-6-saisie': { screen: 'form', step: 6, user: u, f: { ...sf, consent: false, modes: { fichiers: false, saisie: true } } },
      'etape-6-client': { screen: 'form', step: 6, user: u, f: { ...sf, typeClient: 'ACTUEL', consent: false } },
      'enregistre': { screen: 'enregistre', user: u, f: sf, job: 'JPO-2026-0042' },
      'espace': { screen: 'espace', user: u, f: sf }, 'programme': { modal: 'programme' },
      /* Courrier d'honoraires 2027 (données fictives) : résultat d'un ancien client, « Mes diagnostics » avec un dossier envoyé et un dossier en relecture, attente après dépôt */
      'resultat-courrier': { screen: 'resultat', user: u, f: { ...sf, typeClient: 'ACTUEL' }, job: 'JPO-2026-0042', jobId: 'JPO-2026-0042', result: API.demo.diagnostic(true), count: { p: 50, c: 75 } },
      'espace-courrier': { screen: 'espace', user: u, f: { ...sf, typeClient: 'ACTUEL' } },
      'relecture': { screen: 'suivi', user: u, f: { ...sf, typeClient: 'ACTUEL' }, job: 'JPO-2026-0043', jobId: 'JPO-2026-0043', relecture: true, stage: 4, pct: 95, elapsed: 12000, logs: [{ id: 1, time: '00:01', text: 'Rapport généré · en attente de la validation d’un conseiller avant tout envoi', kind: '' }] }
    };
    if (e === 'espace-courrier') API.demo.espace();
    if (map[e]) this.setState(map[e]);
  }
  /* Dossiers déposés sur cet appareil par un ancien client : le serveur n'annonce pas toujours le type, ce repère n'ajuste que des textes d'attente */
  retiensAncien(id) { try { const l = JSON.parse(localStorage.getItem('ck_anciens')) || []; if (!l.includes(id)) localStorage.setItem('ck_anciens', JSON.stringify([...l, id].slice(-30))); } catch (e) {} }
  etaitAncien(id) { try { return (JSON.parse(localStorage.getItem('ck_anciens')) || []).includes(id); } catch (e) { return false; } }

  clearT() { this.timers.forEach((t) => { clearTimeout(t); clearInterval(t); }); this.timers = []; }
  later(fn, ms) { const t = setTimeout(fn, ms); this.timers.push(t); return t; }
  toast(kind, title, text) {
    const id = Date.now() + Math.random();
    this.setState((s) => ({ toasts: [...s.toasts, { id, kind, title, text }].slice(-3) }));
    setTimeout(() => this.setState((s) => ({ toasts: s.toasts.filter((x) => x.id !== id) })), 4500);
  }
  fail(err, title) { this.toast('bad', title || 'Une erreur est survenue', (err && err.message) || 'Réessayez dans un instant.'); }
  setF(k, v) { this.setState((s) => ({ f: { ...s.f, [k]: v }, err: { ...s.err, [k]: null } })); }
  /* Écriture dans un sous-objet du formulaire ('obl.dgi', 'fin.credit', 'avis.note'…). `bascule` : toucher la réponse déjà choisie l'efface (champs facultatifs). */
  setPath(path, v, bascule) {
    this.setState((s) => {
      const parts = path.split('.'), f = { ...s.f };
      let node = f;
      for (let i = 0; i < parts.length - 1; i++) { node[parts[i]] = { ...node[parts[i]] }; node = node[parts[i]]; }
      const k = parts[parts.length - 1];
      node[k] = bascule && node[k] === v ? '' : v;
      return { f, err: s.err && s.err[parts[0]] ? { ...s.err, [parts[0]]: null } : s.err };
    });
  }
  /* Choix multiples (cases à cocher) dans une liste, plafonnée à `max` éléments si donné */
  toggleIn(path, v, max) {
    const parts = path.split('.');
    const cur = parts.reduce((o, k) => (o ? o[k] : undefined), this.state.f) || [];
    if (!cur.includes(v) && max && cur.length >= max) { this.toast('info', 'Trois choix au plus', 'Décochez un choix pour en changer.'); return; }
    this.setPath(path, cur.includes(v) ? cur.filter((x) => x !== v) : [...cur, v]);
  }
  setMode(m) { this.setState((s) => ({ f: { ...s.f, modes: { ...s.f.modes, [m]: !s.f.modes[m] } } })); }
  /* Montants en F CFA : chiffres et espaces seulement (un tiret en tête est accepté, la saisie signale alors le montant négatif) */
  setChiffre(k, v) {
    const propre = (/^\s*-/.test(v) ? '-' : '') + v.replace(/[^\d\s]/g, '');
    /* clé à plat ('ca.N') : on n'utilise pas setPath, qui la découperait en sous-objets */
    this.setState((s) => ({ f: { ...s.f, chiffres: { ...s.f.chiffres, [k]: propre } } }));
  }
  nombre(v) { const t = String(v == null ? '' : v).replace(/\s/g, ''); if (t === '' || t === '-') return null; const n = Number(t); return Number.isFinite(n) ? Math.round(n) : null; }
  /* Chiffre d'affaires exact (facultatif) : séparateurs de milliers affichés pendant la frappe, curseur conservé, message sans bloquer la suite */
  setCaExact(e) {
    const r = this.K.CA_EXACT.saisie(e.target, this.state.f.caExact);
    this.setState((s) => ({ f: { ...s.f, caExact: r.texte }, err: { ...s.err, caExact: r.erreur || null } }), r.apres);
  }
  /* Honoraire payé aujourd'hui au cabinet (facultatif, anciens clients seulement) : mêmes séparateurs et mêmes contrôles que le chiffre d'affaires exact */
  setHonAct(e) {
    const r = this.K.HONORAIRE_ACTUEL.saisie(e.target, this.state.f.honAct);
    this.setState((s) => ({ f: { ...s.f, honAct: r.texte }, err: { ...s.err, honAct: r.erreur || null } }), r.apres);
  }
  salaries() { const n = Number(this.state.f.effectif); return Number.isInteger(n) && n > 0 ? n : 0; }
  /* Une question d'obligation est posée selon l'effectif, les cases d'activité et le secteur (FNE) */
  oblVisible(bloc, row) {
    const f = this.state.f;
    if (bloc.si === 'salaries' && !this.salaries()) return false;
    if (bloc.si && bloc.si !== 'salaries' && !f.act[bloc.si]) return false;
    if (row[3] && this.salaries() < row[3]) return false;
    if (row[0] === 'fne' && this.K.EXEMPT.includes(f.secteur)) return false;
    return true;
  }
  /* Incohérences des montants saisis, signalées avant l'envoi sans bloquer (spec : « Saisie manuelle des chiffres ») */
  alertesChiffres() {
    const K = this.K, c = this.state.f.chiffres, out = [];
    const noms = {};
    K.CHIFFRES.forEach((g) => g.rows.forEach(([k, l]) => { noms[k] = l; }));
    Object.keys(noms).forEach((k) => ['N', 'N1'].forEach((an) => { const n = this.nombre(c[k + '.' + an]); if (n != null && n < 0) out.push('« ' + noms[k] + ' » (' + (an === 'N' ? 'dernière année' : 'année d’avant') + ') est négatif : vérifiez le signe.'); }));
    const a = K.ACTIF.map((k) => this.nombre(c[k + '.N'])), p = K.PASSIF.map((k) => this.nombre(c[k + '.N']));
    if (!a.includes(null) && !p.includes(null)) {
      const plus = K.PASSIF_PLUS.reduce((x, k) => x + (this.nombre(c[k + '.N']) || 0), 0);
      const A = a.reduce((x, y) => x + y, 0), P = p.reduce((x, y) => x + y, 0) + plus, M = Math.max(A, P);
      if (M > 0 && Math.abs(A - P) / M > 0.1) out.push('Ce que l’entreprise possède (' + this.fmtF(A) + ') et ce qu’elle doit (' + this.fmtF(P) + ') diffèrent de plus de 10 % : vérifiez vos montants.');
    }
    return out;
  }
  fmtF(n) { return Math.round(n).toLocaleString('fr-FR') + ' F'; }
  aDesChiffres() { return Object.values(this.state.f.chiffres).some((v) => this.nombre(v) != null); }
  /* Sans fichier ni chiffre, le dossier est enregistré et le cabinet le complète (statut A_COMPLETER côté serveur) */
  aucuneDonnee() { const f = this.state.f; return !((f.modes.fichiers && Object.keys(this.state.files).length) || (f.modes.saisie && this.aDesChiffres())); }
  fmtSize(b) { return b >= 1000000 ? (b / 1000000).toFixed(1).replace('.', ',') + ' Mo' : Math.max(1, Math.round(b / 1000)) + ' Ko'; }
  fmtT(sec) { const s = Math.max(0, Math.round(sec)); return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0'); }
  validEmail(x) { return /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test((x || '').trim()); }

  /* ---------- jours de visite et créneaux ---------- */
  setJours(jours) {
    this.setState((s) => {
      const tries = this.K.JOURS.filter((j) => jours.includes(j));
      const creneau = s.f.creneau && tries.includes(s.f.creneau.split(' ')[0]) ? s.f.creneau : '';
      return { f: { ...s.f, jours: tries, creneau }, err: { ...s.err, jours: null } };
    });
  }
  loadTaken(days) {
    days.forEach((d) => API.slots(d).then((r) => this.setState((s) => ({ takenBy: { ...s.takenBy, [d]: (r && r.pris) || [] } }))).catch(() => {}));
  }
  hasFree(day) { const pris = this.state.takenBy[day] || []; return this.K.SLOTS[day].some((t) => !pris.includes(t)); }
  /* Jours de visite et entretien du visiteur : ceux de son dernier diagnostic, sinon ceux du formulaire */
  /* Les jours de passage ne sont plus demandés. Jours où l'on peut encore réserver un entretien : aujourd'hui et les suivants */
  aujourdhui() { const t = new Date(); return t.getFullYear() + '-' + String(t.getMonth() + 1).padStart(2, '0') + '-' + String(t.getDate()).padStart(2, '0'); }
  joursRestants() { const a = this.aujourdhui(); return this.K.JOURS.filter((j) => j >= a); }
  /* Jour de l'événement rattaché au dépôt (le serveur l'exige) : aujourd'hui pendant la JPO, sinon le premier ou le dernier jour */
  jourDuDepot() { const a = this.aujourdhui(), J = this.K.JOURS; return J.includes(a) ? a : a < J[0] ? J[0] : J[J.length - 1]; }
  monRdv() {
    if (this.state.rdv) return this.state.rdv;
    const d = this.state.diags.find((x) => x.entretien);
    return d ? { jour: d.entretienJour || d.joursVisite[0], heure: d.entretien } : null;
  }
  slotL(rdv) { return rdv ? (this.K.MOYEN[rdv.jour] || '') + ' à ' + rdv.heure : ''; }

  /* ---------- Mes diagnostics ---------- */
  refreshDiags() {
    if (!this.state.user) return;
    this.setState({ diagsLoading: true });
    API.myDiagnostics().then((diags) => this.setState({ diags, diagsLoading: false })).catch((e) => {
      this.setState({ diagsLoading: false });
      if (e.status === 401) this.expire(); else this.fail(e, 'Impossible de charger vos diagnostics');
    });
  }
  startPoll() { this.stopPoll(); this.poll = setInterval(() => { if (this.state.diags.some((d) => d.st === 'EN_COURS' || d.st === 'EN_RELECTURE')) this.refreshDiags(); }, 5000); }
  stopPoll() { if (this.poll) clearInterval(this.poll); this.poll = null; }
  expire() { API.logout(); this.setState({ user: null, screen: 'auth', auth: { ...this.initial().auth, intent: 'espace' } }); this.toast('info', 'Session expirée', 'Reconnectez-vous avec un nouveau code.'); }

  /* ---------- connexion ---------- */
  goAuth(intent) { this.setState((s) => ({ screen: 'auth', modal: null, auth: { ...this.initial().auth, intent, email: s.auth.email } })); }
  sendCode() {
    const a = this.state.auth;
    if (!this.validEmail(a.email)) { this.setState({ auth: { ...a, err: 'Saisissez une adresse e-mail valide, par exemple direction@entreprise.ci.' } }); return; }
    this.setState({ auth: { ...a, busy: true, err: null } });
    API.requestCode(a.email.trim()).then((r) => {
      this.setState((s) => ({ auth: { ...s.auth, busy: false, step: 'code', code: '', resendIn: (r && r.resend_after) || 30, tries: 3 } }));
      this.toast('info', 'Code envoyé', 'Consultez la boîte de ' + a.email.trim());
    }).catch((e) => this.setState((s) => ({ auth: { ...s.auth, busy: false, err: e.status === 429 ? 'Trop de demandes. Patientez une minute.' : e.message } })));
  }
  verifyCode() {
    const a = this.state.auth;
    if (a.code.length < 6 || a.busy) return;
    this.setState({ auth: { ...a, busy: true, err: null } });
    API.verifyCode(a.email.trim(), a.code).then((sess) => {
      const intent = this.state.auth.intent;
      this.setState((s) => ({ user: { email: sess.email }, auth: { ...s.auth, busy: false } }));
      Sons.jouer('code_ok');
      this.toast('ok', 'Connexion réussie', intent === 'diag' ? 'Commençons votre diagnostic.' : 'Bienvenue dans Mes diagnostics.');
      if (intent === 'diag') this.newDiag(); else this.setState({ screen: 'espace' });
      this.refreshDiags();
    }).catch((e) => {
      const s = this.state;
      const left = e.data && e.data.essais_restants != null ? e.data.essais_restants : (s.auth.tries ?? 3) - 1;
      const msg = e.status === 410 ? 'Code expiré. Demandez un nouveau code.' : left > 0 ? 'Code incorrect. Il vous reste ' + left + (left > 1 ? ' essais.' : ' essai.') : 'Trop d’essais. Demandez un nouveau code.';
      this.setState({ auth: { ...s.auth, busy: false, tries: left, code: '', err: msg } });
    });
  }

  /* ---------- formulaire ---------- */
  newDiag() {
    this.fileObjs = {};
    this.setState((s) => ({ screen: 'form', step: 1, modal: null, err: {}, files: {}, result: null, f: s.f.raison && !s.job ? s.f : { ...this.emptyForm(), nom: s.f.nom, tel: s.f.tel, typeClient: s.f.typeClient, jours: s.f.jours, creneau: '' } }));
  }
  validate(step) {
    const s = this.state, f = s.f, e = {};
    /* Seule l'étape 1 a des champs obligatoires (identité du dossier) ; le reste est facultatif (décision du 9 décembre 2026) */
    if (step === 1) {
      if (!f.typeClient) e.typeClient = 'Choisissez une réponse.';
      if (!f.raison.trim()) e.raison = 'Indiquez la raison sociale.';
      if (!f.secteur) e.secteur = 'Choisissez un secteur.';
      const n = Number(f.effectif);
      if (f.effectif === '' || !(Number.isInteger(n) && n >= 0)) e.effectif = 'Un nombre entier de salariés (0 si aucun).';
      if (!f.nom.trim()) e.nom = 'Indiquez votre nom.';
      const d = f.tel.replace(/\D/g, '').replace(/^225(?=\d{10}$)/, '');
      if (d.length !== 10) e.tel = 'Numéro incomplet : 10 chiffres attendus.';
    }
    if (step === 6 && !f.consent) e.consent = 'Votre consentement est nécessaire pour lancer l’analyse.';
    return e;
  }
  next() {
    const e = this.validate(this.state.step);
    const n = Object.keys(e).length;
    if (n) { Sons.jouer('erreur'); this.setState({ err: e }); this.toast('bad', 'Il manque une réponse', n > 1 ? n + ' éléments à compléter.' : '1 élément à compléter.'); return; }
    if (this.state.step < 6) { Sons.jouer('etape', { rang: this.state.step }); this.setState((s) => ({ step: s.step + 1, err: {} })); }
    else this.launch();
  }
  /* Case « Autre document » : plusieurs fichiers (sélection multiple ou glisser-déposer) */
  putFiles(slot, list) {
    const arr = Array.from(list || []);
    if (slot !== 'autre') { this.putFile(slot, arr[0]); return; }
    arr.forEach((fl) => this.putFile('autre:' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6), fl));
  }
  putFile(slot, fl) {
    if (!fl) return;
    const MAX = this.K.MAX_FILES;
    const ext = (fl.name.split('.').pop() || '').toLowerCase();
    if (!['csv', 'xlsx', 'pdf'].includes(ext)) { Sons.jouer('erreur'); this.toast('bad', 'Format non accepté', fl.name + ' : CSV, XLSX ou PDF uniquement.'); this.setState({ dragSlot: null }); return; }
    if (fl.size > 20 * 1024 * 1024) { Sons.jouer('erreur'); this.toast('bad', 'Fichier trop lourd', fl.name + ' dépasse 20 Mo.'); this.setState({ dragSlot: null }); return; }
    const files = { ...this.state.files };
    if (!files[slot] && Object.keys(files).length >= MAX) { Sons.jouer('erreur'); this.toast('bad', 'Maximum atteint', MAX + ' fichiers par diagnostic.'); this.setState({ dragSlot: null }); return; }
    if (Object.values(files).some((x) => x.name === fl.name && x.size === fl.size)) { this.toast('info', 'Déjà ajouté', fl.name); this.setState({ dragSlot: null }); return; }
    files[slot] = { name: fl.name, size: fl.size, ext };
    this.fileObjs[slot] = fl;
    this.state.files = files; // plusieurs ajouts dans le même tour (sélection multiple)
    this.setState((s) => ({ files, dragSlot: null, err: { ...s.err, files: null } }));
    Sons.jouer('fichier_ok');
    this.toast('ok', 'Fichier ajouté', fl.name);
  }
  /* Réponses à envoyer. Une question laissée vide n'est pas envoyée (le serveur la traite comme « Je ne sais pas ») ;
     « Je ne sais pas » part sous le nom NON_DISPONIBLE pour les statuts historiques. Contrat : voir backend/app/schemas.py. */
  payload() {
    const f = this.state.f, K = this.K;
    const nsp = (v) => (v === 'NE_SAIT_PAS' ? 'NON_DISPONIBLE' : v || null);
    const sans = (o) => { Object.keys(o).forEach((k) => { if (o[k] === null || o[k] === '' || o[k] === undefined) delete o[k]; }); return o; };
    const obligations = {};
    K.OBL_BLOCS.forEach((b) => b.rows.forEach((r) => { if (r[2] !== 'STAT' && r[2] !== 'FNE' && this.oblVisible(b, r) && f.obl[r[0]]) obligations[r[0]] = f.obl[r[0]]; }));
    const activite = {};
    K.ACT.forEach(([k]) => { activite[k] = !!f.act[k]; });
    const credit = f.fin.credit, besoin = f.fin.besoin;
    const financement = sans({ credit, mensualite: credit === 'OUI' ? this.nombre(f.fin.mensualite) : null, besoin, montant: besoin && besoin !== 'NON' ? this.nombre(f.fin.montant) : null, factures_attente: f.fin.factures });
    const cap_2027 = sans({ categorie: f.cap.cat, phrase: f.cap.phrase.trim().slice(0, 200) });
    /* Jour de l'événement du dépôt, plus celui de l'entretien s'il est réservé (le serveur vérifie que le créneau tombe sur ces jours) */
    const jourRdv = f.creneau ? f.creneau.split(' ')[0] : null;
    const jours = [...new Set([this.jourDuDepot(), jourRdv].filter(Boolean))].sort();
    const p = {
      raison_sociale: f.raison.trim(), ncc: f.ncc.trim() || null, secteur: f.secteur, effectif: Number(f.effectif), commune: f.commune.trim() || null,
      contact_nom: f.nom.trim(), contact_email: this.state.user ? this.state.user.email : '', contact_telephone: f.tel.replace(/\s+/g, ''),
      type_client: f.typeClient, jour_evenement: jours[0], jours_visite: jours,
      creneau_entretien: f.creneau ? { jour: f.creneau.split(' ')[0], heure: f.creneau.split(' ')[1] } : null,
      forme_juridique: f.forme || null, tranche_ca: f.trancheCa || null, regime_fiscal: f.regime || null, factures_mois: f.factures || null,
      activite, tva_exoneree: !!f.act.tva_exoneree,
      fne: K.EXEMPT.includes(f.secteur) ? 'NON_APPLICABLE' : nsp(f.obl.fne),
      statut_dgi: nsp(f.obl.dgi), statut_cnps: nsp(f.obl.cnps), statut_cmu: nsp(f.obl.cmu),
      obligations, financement, cap_2027, consentement_artci: !!f.consent
    };
    const caExact = K.CA_EXACT.nombre(f.caExact);  /* entier, ou absent si vide : jamais obligatoire */
    if (caExact != null) p.ca_exact = caExact;
    /* Honoraire actuel : demandé aux seuls anciens clients ; si le type de client a changé depuis, le champ masqué n'est pas envoyé. Absent si vide. */
    const honAct = K.ANCIENS_CLIENTS.includes(f.typeClient) ? K.HONORAIRE_ACTUEL.valeur(f.honAct, f.honPer) : null;
    if (honAct) p.honoraire_actuel = honAct;
    if (f.modes.saisie && this.aDesChiffres()) {
      const saisie = { N: {}, N1: {} };
      K.CHIFFRES.forEach((g) => g.rows.forEach(([k]) => ['N', 'N1'].forEach((an) => { saisie[an][k] = this.nombre(f.chiffres[k + '.' + an]); })));
      p.saisie_manuelle = saisie;
    }
    const lib = (t, max) => (t || '').trim().slice(0, max) || null;
    if (f.typeClient === 'ACTUEL' || f.typeClient === 'REACTIVER') {
      const a = f.avis;
      const avis = sans({ note_globale: a.note ? Number(a.note) : null, note_recommandation: a.reco !== '' ? Number(a.reco) : null,
        points_forts: a.forts.length ? a.forts : null, points_forts_libre: lib(a.fortsLibre, 500), a_ameliorer: a.mieux.length ? a.mieux : null, a_ameliorer_libre: lib(a.mieuxLibre, 500),
        attentes_2027: lib(a.attentes, 300), accord_recontact: a.recontact ? a.recontact === 'OUI' : null });
      if (Object.keys(avis).length) p.avis = avis;
    } else if (f.typeClient === 'PROSPECT') {
      const a = f.attentes;
      const attentes = sans({ attentes_cabinet: a.choix.length ? a.choix : null, comptable_actuel: a.comptable, manque_actuel: a.comptable === 'autre_cabinet' ? lib(a.manque, 500) : null, souhaite_rdv: a.rdv ? a.rdv === 'OUI' : null });
      if (Object.keys(attentes).length) p.attentes = attentes;
    }
    return p;
  }
  launch() {
    if (this.state.busy) return;
    Sons.jouer('lancer');
    this.setState({ busy: true });
    const f = this.state.f;
    const files = f.modes.fichiers ? this.fileObjs : {};  // des fichiers ajoutés puis désactivés ne partent pas
    API.createDiagnostic(this.payload(), files).then((r) => {
      const id = r.job_id || r.id;
      this.clearDraft();
      if (r.entretien_refuse) this.toast('info', 'Créneau déjà pris', 'Choisissez un autre créneau d’entretien depuis votre résultat.');
      if (r.a_completer) {  // dossier sans fichier ni chiffre, ou à questions sans réponse : le cabinet le complète, aucun rapport partiel n'est envoyé
        const rdv = f.creneau && !r.entretien_refuse ? { jour: f.creneau.split(' ')[0], heure: f.creneau.split(' ')[1] } : null;
        this.setState({ rdv, busy: false, screen: 'enregistre', job: r.reference || id, jobId: id });
        this.refreshDiags();
        return;
      }
      if (f.typeClient === 'ACTUEL' || f.typeClient === 'REACTIVER') this.retiensAncien(id);
      this.setState({ rdv: null, busy: false, screen: 'suivi', stage: 0, logs: [], pct: 0, elapsed: 0, failed: false, done: false, relecture: false, job: r.reference || id, jobId: id }, () => this.follow(id));
      this.refreshDiags();
    }).catch((e) => {
      this.setState({ busy: false });
      if (e.status === 401) this.expire();
      else if (e.status === 413) this.toast('bad', 'Fichiers trop lourds', e.message || '20 Mo par fichier, 50 Mo au total.');
      else if (e.status === 429) this.toast('bad', 'Limite atteinte', e.message || 'Limite de 5 dépôts par heure atteinte.');
      else this.fail(e, 'Envoi impossible');
    });
  }
  follow(id) {
    if (this.unsub) this.unsub();
    this.clearT();
    const start = Date.now();
    const iv = setInterval(() => { if (!this.state.failed && !this.state.done && !this.state.relecture) this.setState({ elapsed: Date.now() - start }); }, 250);
    this.timers.push(iv);
    const t0 = () => this.fmtT((Date.now() - start) / 1000);
    let rangSon = 0; // un son par étape majeure : Lecture, Analyse, Calcul, Rapport
    this.unsub = API.subscribe(id, (ev) => {
      const kind = ev.niveau === 'erreur' || ev.etape === 'ERREUR' ? 'bad' : ev.niveau === 'alerte' ? 'warn' : ev.niveau === 'ok' || ev.etape === 'ENVOYE' ? 'ok' : '';
      this.setState((s) => {
        const patch = { logs: ev.message ? [...s.logs, { id: s.logs.length + 1, time: t0(), text: ev.message, kind }] : s.logs };
        if (ev.progression != null) patch.pct = Math.max(s.pct, Math.min(100, Math.round(ev.progression)));
        if (this.K.ETAPE[ev.etape] != null) patch.stage = Math.max(s.stage, this.K.ETAPE[ev.etape]);
        return patch;
      });
      const idx = this.K.ETAPE[ev.etape];
      if (idx != null && idx <= 3 && idx >= rangSon && this.state.screen === 'suivi') { rangSon = idx + 1; Sons.jouer('etape_calcul', { rang: rangSon }); }
      if (ev.etape === 'ERREUR') {
        Sons.jouer('echec');
        this.setState({ failed: true, failMsg: ev.message || '' });
        this.toast('bad', 'Diagnostic interrompu', 'Un conseiller va vous rappeler.');
        this.refreshDiags();
      }
      if (ev.etape === 'EN_RELECTURE') {  // rapport généré : le collaborateur le relit avant tout envoi (anciens clients)
        this.setState({ relecture: true, pct: 95, stage: 4 });
        this.refreshDiags();
      }
      if (ev.etape === 'ENVOYE') {
        this.setState({ done: true, pct: 100, stage: 5, relecture: false });
        API.getDiagnostic(id).then((d) => {
          this.later(() => { Sons.jouer('pret'); this.setState({ screen: 'resultat', result: d, confetti: true, rdv: d && d.entretien ? { jour: d.entretienJour, heure: d.entretien } : null }); this.finish(d); }, 900);
          this.refreshDiags();
        }).catch((e) => this.fail(e, 'Résultat indisponible'));
      }
    });
  }
  finish(d) {
    const P = (d && d.perf) || 0, C = (d && d.conf) || 0;
    let p = 0, c = 0;
    const iv = setInterval(() => {
      p = Math.min(P, p + Math.max(1, Math.ceil(P / 50))); c = Math.min(C, c + Math.max(1, Math.ceil(C / 40)));
      this.setState({ count: { p, c } });
      if (p >= P && c >= C) clearInterval(iv);
    }, 28);
    this.timers.push(iv);
    this.later(() => this.setState({ confetti: false }), 4600);
    if (d && d.emailEnvoye === false) this.later(() => this.toast('bad', 'E-mail non envoyé', 'Votre rapport est prêt : téléchargez-le avec le bouton « Télécharger le rapport » ou dans Mes diagnostics.'), 600);
    else this.later(() => this.toast('ok', 'Rapport envoyé', 'Aussi disponible dans Mes diagnostics.'), 600);
  }
  openPdf(id, ref) {
    this.setState({ dl: id });
    API.pdfUrl(id).then((r) => {
      this.setState({ dl: null });
      if (r && r.url) window.open(r.url, '_blank', 'noopener');
      this.toast('info', 'Diagnostic_DC-KNOWING_' + ref + (API.config.mock ? '.pdf' : '.docx'), API.config.mock ? 'Aperçu du rapport ouvert (mode démo).' : 'Lien sécurisé valable 7 jours.');
    }).catch((e) => { this.setState({ dl: null }); this.fail(e, 'Rapport indisponible'); });
  }
  /* Planning des obligations 2027 : Word (lien sécurisé) puis agenda .ics. En démo, le planning n'est produit que par le serveur. */
  openPlanning(id, ref) {
    this.setState({ dlp: id });
    API.planningUrl(id).then((r) => {
      this.setState({ dlp: null });
      if (r && r.url) { window.open(r.url, '_blank', 'noopener'); this.toast('info', 'Planning_obligations_2027_' + ref + '.docx', 'Lien sécurisé valable 7 jours.'); }
      else this.toast('info', 'Planning des obligations 2027', 'Mode démo : le planning est produit par le serveur avec votre rapport.');
    }).catch((e) => { this.setState({ dlp: null }); this.fail(e, 'Planning indisponible'); });
  }
  downloadAgenda(id, ref) {
    API.downloadPlanningIcs(id, ref).then((r) => {
      this.toast('info', 'Planning_obligations_2027_' + ref + '.ics', r && r.demo ? 'Mode démo : l’agenda est produit par le serveur.' : 'Ajoutez-le à votre agenda : chaque échéance a un rappel.');
    }).catch((e) => this.fail(e, 'Agenda indisponible'));
  }
  /* ---------- Courrier d'honoraires 2027 ---------- */
  fmtDate(iso) {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || '');
    if (!m) return '';
    const MOIS = ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre'], j = Number(m[3]);
    return (j === 1 ? '1er' : j) + ' ' + (MOIS[Number(m[2]) - 1] || '') + ' ' + m[1];
  }
  fmtLe(iso) {
    const t = new Date(iso || '');
    if (isNaN(t)) return '';
    return this.fmtDate(t.getFullYear() + '-' + String(t.getMonth() + 1).padStart(2, '0') + '-' + String(t.getDate()).padStart(2, '0')) + ' à ' + String(t.getHours()).padStart(2, '0') + ':' + String(t.getMinutes()).padStart(2, '0');
  }
  openCharte(id, ref) {
    this.setState({ dlc: id });
    API.charteFichier(id, ref).then((r) => {
      this.setState({ dlc: null });
      this.toast('info', 'Courrier d’honoraires 2027', r && r.demo ? 'Mode démo : le courrier est produit par le serveur.' : 'Téléchargement lancé : ouvrez le fichier Word reçu.');
    }).catch((e) => {
      this.setState((s) => ({ dlc: null, charteErr: { ...s.charteErr, [id]: e.status === 404 ? 'Ce courrier n’est pas (ou plus) disponible. Contactez votre collaborateur.' : e.message } }));
      if (e.status === 401) this.expire(); else this.fail(e, 'Courrier indisponible');
    });
  }
  /* Réponse au coupon (refaire le choix remplace la réponse précédente) */
  answerCharte(id, code) {
    if (this.state.charteBusy) return;
    this.setState((s) => ({ charteBusy: { id, code }, charteErr: { ...s.charteErr, [id]: null } }));
    API.charteReponse(id, code).then((r) => {
      const cur = (this.state.result && this.state.result.id === id ? this.state.result : this.state.diags.find((x) => x.id === id));
      const x = cur && cur.charte && (cur.charte.coupon || []).find((k) => k.code === code);
      const rep = (r && r.reponse) || { code, libelle: x ? x.libelle : '', le: new Date().toISOString() };
      const maj = (d) => (d && d.id === id && d.charte ? { ...d, charte: { ...d.charte, reponse: rep } } : d);
      this.setState((s) => ({ charteBusy: null, result: maj(s.result), diags: s.diags.map(maj) }));
      this.toast('ok', 'Réponse enregistrée', 'Vous pouvez la modifier jusqu’à la date limite.');
    }).catch((e) => {
      const msg = e.status === 409 ? 'Ce courrier n’est plus ouvert aux réponses en ligne. Contactez votre collaborateur.' : e.status === 422 ? 'Cette réponse ne figure pas sur le coupon de votre courrier. Actualisez la page puis réessayez.' : e.status === 429 ? 'Trop de tentatives. Patientez une minute puis réessayez.' : e.message || 'Votre réponse n’a pas pu être enregistrée. Réessayez dans un instant.';
      this.setState((s) => ({ charteBusy: null, charteErr: { ...s.charteErr, [id]: msg } }));
      if (e.status === 401) this.expire(); else this.toast('bad', 'Réponse non enregistrée', msg);
    });
  }
  /* Données d'affichage de la carte « Votre courrier d'honoraires 2027 » ; null si le dossier n'a pas de courrier confirmé */
  charteVm(d) {
    const c = d && d.charte;
    if (!c) return null;
    const F = (n) => this.fmtF(n).replace(/ F$/, ' F CFA');
    const rows = [];
    if (c.formules.length) {
      if (c.actuel != null) rows.push({ k: 'act', l: 'Honoraire actuel', v: F(c.actuel) });
      c.formules.forEach((f) => rows.push({ k: 'f' + f.code, l: 'Formule ' + f.code + (f.libelle ? ' · ' + f.libelle : ''), v: f.montant != null ? F(f.montant) : '—' }));
    } else if (c.actuel != null && c.h2027 != null) rows.push({ k: 'hon', l: 'Honoraire actuel → honoraire 2027', v: F(c.actuel) + ' → ' + F(c.h2027) });
    else {
      if (c.actuel != null) rows.push({ k: 'act', l: 'Honoraire actuel', v: F(c.actuel) });
      if (c.h2027 != null) rows.push({ k: 'h27', l: 'Honoraire 2027', v: F(c.h2027) });
    }
    if (c.dateEffet) rows.push({ k: 'eff', l: 'Date d’effet', v: this.fmtDate(c.dateEffet) });
    const limite = this.fmtDate(c.dateReponse || '2027-01-15');
    const busy = this.state.charteBusy, occupe = !!busy && busy.id === d.id, rep = c.reponse;
    const err = (this.state.charteErr || {})[d.id] || '';
    return {
      hid: 'h-ch-' + String(d.id).replace(/\W+/g, '-'), ref: c.reference, hasObjet: !!c.objet, objet: c.objet, rows, limite,
      coupon: c.coupon.map((x) => { const sel = !!rep && rep.code === x.code; return { k: x.code, l: x.libelle, cls: sel ? 'mode on' : 'mode', pressed: sel ? 'true' : 'false', dis: !!busy, pick: () => this.answerCharte(d.id, x.code) }; }),
      hasCoupon: c.coupon.length > 0, sending: occupe,
      hasRep: !!rep, repL: rep ? rep.libelle : '', repLe: rep ? this.fmtLe(rep.le) : '',
      hasErr: !!err, err,
      dlCls: this.state.dlc === d.id ? 'loading' : '', download: () => this.openCharte(d.id, c.reference), dlAria: 'Télécharger mon courrier d’honoraires 2027 (' + c.reference + ')'
    };
  }
  goHomeNow() {
    this.clearT(); if (this.unsub) { this.unsub(); this.unsub = null; }
    this.setState((s) => ({ ...this.initial(), user: s.user, diags: s.diags, f: s.screen === 'form' ? s.f : { ...this.emptyForm(), nom: s.f.nom, tel: s.f.tel, jours: s.f.jours } }));
  }
  openSlotFor(diagId) {
    const rdv = this.monRdv();
    this.setState({ modal: 'slot', slotPick: rdv ? rdv.heure : null, slotDayPick: rdv ? rdv.jour : null, slotDiag: diagId, takenBy: {} });
    this.loadTaken(this.K.JOURS);
  }

  renderVals() {
    const s = this.state, f = s.f, K = this.K, err = s.err || {};
    const keys = ['raison', 'secteur', 'effectif', 'nom', 'tel', 'consent'];
    const cls = {}, inv = {}, noErr = {}, on = {};
    keys.forEach((k) => { cls[k] = err[k] ? 'in err' : 'in'; inv[k] = err[k] ? 'true' : 'false'; noErr[k] = !err[k]; });
    ['raison', 'ncc', 'secteur', 'effectif', 'nom', 'tel', 'commune', 'trancheCa', 'regime', 'forme', 'factures'].forEach((k) => { on[k] = (e) => this.setF(k, e.target.value); });
    const exempt = K.EXEMPT.includes(f.secteur);
    const lire = (path) => path.split('.').reduce((o, k) => (o ? o[k] : undefined), f);
    // Boutons à choix unique : toucher la réponse choisie l'efface (questions facultatives). Aucune couleur de jugement pendant la saisie.
    const chips = (path, list) => list.map(([v, l]) => { const sel = lire(path) === v; return { v, l, cls: sel ? 'seg on' : 'seg', pressed: sel ? 'true' : 'false', pick: () => this.setPath(path, v, true) }; });
    // Boutons à choix multiples (liste), plafonnés à `max`
    const multi = (path, list, max) => list.map(([v, l]) => { const sel = (lire(path) || []).includes(v); return { v, l, cls: sel ? 'seg on' : 'seg', pressed: sel ? 'true' : 'false', pick: () => this.toggleIn(path, v, max) }; });
    const opts = (list) => list.map(([v, l]) => ({ v, l }));
    const seg = (key, list) => chips(key, list);
    const textOn = (path, filtre) => (e) => this.setPath(path, filtre ? filtre(e.target.value) : e.target.value);
    const chiffresSeuls = (v) => v.replace(/[^\d\s]/g, '');
    const steps = K.STEPS.map(([l], i) => { const n = i + 1; return { n, l, done: n < s.step, notDone: n >= s.step, cls: n < s.step ? 'done' : n === s.step ? 'cur' : '', dis: n > s.step, ac: n === s.step ? 'step' : undefined, sep: n < 6, sepColor: n < s.step ? '#000000' : '#E0E0E0', go: () => { if (n < s.step) this.setState({ step: n, err: {} }); } }; });
    const userEmail = (s.user && s.user.email) || '';
    const fileList = Object.values(s.files);
    const court = (jours) => jours.map((j) => K.COURT[j]).join(' · ');
    const visiteL = f.jours.length ? court(f.jours) : '—';
    const creneauL = f.creneau ? K.COURT[f.creneau.split(' ')[0]] + ' à ' + f.creneau.split(' ')[1] : 'À réserver';
    // Étape 3 : blocs d'obligations selon l'effectif, les cases d'activité et le secteur
    const oblBlocs = K.OBL_BLOCS.map((b) => ({ t: b.t, rows: b.rows.filter((r) => this.oblVisible(b, r)).map(([code, q, fam]) => ({ q, opts: chips('obl.' + code, K.CHOIX[fam]) })) })).filter((b) => b.rows.length);
    // Étape 6 : saisie des chiffres, avis ou attentes selon la relation
    const chiffresGroups = K.CHIFFRES.map((g) => ({ t: g.t, rows: g.rows.map(([k, l]) => ({ k, l, idN: 'm-' + k, vN: f.chiffres[k + '.N'] || '', vN1: f.chiffres[k + '.N1'] || '',
      onN: (e) => this.setChiffre(k + '.N', e.target.value), onN1: (e) => this.setChiffre(k + '.N1', e.target.value), ariaN: l + ', dernière année (N)', ariaN1: l + ', année d’avant (N-1)' })) }));
    const alertesChiffres = f.modes.saisie ? this.alertesChiffres().map((t) => ({ t })) : [];
    const avisClient = f.typeClient === 'ACTUEL' || f.typeClient === 'REACTIVER', avisProspect = f.typeClient === 'PROSPECT';
    const modeOpts = [['fichiers', 'Déposer mes fichiers', 'Balance, bilan et compte de résultat, ou grand livre. CSV, Excel ou PDF.'], ['saisie', 'Saisir mes chiffres', 'Sans transmettre aucun document : vous tapez seulement les montants demandés.']]
      .map(([m, l, d]) => ({ l, d, cls: f.modes[m] ? 'mode on' : 'mode', pressed: f.modes[m] ? 'true' : 'false', pick: () => this.setMode(m) }));
    const full = fileList.length >= K.MAX_FILES;
    const autres = Object.keys(s.files).filter((k) => k.startsWith('autre:'));
    const docSlots = K.DOCS.flatMap(([k0, l, d, rec]) => (k0 === 'autre' ? [...autres, 'autre'] : [k0]).map((k) => {
      const x = s.files[k];
      const pick = (e) => { this.putFiles(k, e.target.files); e.target.value = ''; };
      return { k, l, d, rec, isFilled: !!x, isEmpty: !x && !full, isOff: !x && full, over: s.dragSlot === k ? 'over' : '', aria: 'Déposer : ' + l, replaceAria: 'Remplacer ' + l, removeAria: 'Retirer ' + l,
        name: x ? x.name : '', size: x ? this.fmtSize(x.size) : '', ext: x ? x.ext.toUpperCase() : '', pick,
        dragOver: (e) => { e.preventDefault(); if (s.dragSlot !== k) this.setState({ dragSlot: k }); },
        dragLeave: (e) => { e.preventDefault(); this.setState({ dragSlot: null }); },
        drop: (e) => { e.preventDefault(); this.putFiles(k, e.dataTransfer && e.dataTransfer.files); },
        remove: () => { delete this.fileObjs[k]; this.setState((st) => { const files = { ...st.files }; delete files[k]; return { files }; }); } };
    }));
    const remainMin = Math.max(1, Math.round((6 - s.step) * 0.5 + 0.5));

    const pct = s.done ? 100 : Math.min(99, s.pct);
    /* Ancien client : le collaborateur relit le dossier avant tout envoi (étape « Relecture » à la place de « Envoyé ») */
    const relecture = s.screen === 'suivi' && s.relecture && !s.failed && !s.done;
    const ancienSuivi = s.screen === 'suivi' && (f.typeClient === 'ACTUEL' || f.typeClient === 'REACTIVER' || this.etaitAncien(s.jobId));
    const running = s.screen === 'suivi' && !s.failed && !s.done && !relecture;
    const stages = K.STAGES.map(([l0, d0], i) => {
      const last = i === K.STAGES.length - 1, l = last && (relecture || ancienSuivi) ? 'Relecture' : l0, d = last && (relecture || ancienSuivi) ? 'Votre collaborateur valide, puis e-mail' : d0;
      const st = s.failed && i === s.stage ? 'fail' : relecture && last ? 'wait' : (i < s.stage || s.done) ? 'done' : i === s.stage ? 'cur' : 'todo';
      return { n: i + 1, l, d, isDone: st === 'done', isCur: st === 'cur', isWait: st === 'wait', isFail: st === 'fail', isTodo: st === 'todo',
        border: st === 'cur' || st === 'wait' ? '#000000' : st === 'fail' ? '#DC2626' : st === 'done' ? '#15803D' : '#E0E0E0', bg: st === 'cur' || st === 'wait' ? '#FEF9E7' : st === 'fail' ? '#FEE2E2' : '#FFFFFF',
        dotBg: st === 'done' ? '#15803D' : st === 'cur' || st === 'wait' ? '#FFD700' : st === 'fail' ? '#DC2626' : '#EDEDED', dotFg: st === 'todo' ? '#525252' : st === 'cur' || st === 'wait' ? '#000000' : '#FFFFFF', anim: st === 'done' ? 'popin .4s both' : 'none' };
    });
    const elapsedSec = s.elapsed / 1000;
    const remainL = relecture ? 'Rapport généré : il part dès que votre collaborateur l’a relu et validé.' : s.failed ? 'Traitement arrêté.' : s.done ? 'Terminé : ouverture de vos résultats…' : pct > 0 ? 'Temps restant estimé : environ ' + Math.max(1, Math.ceil((5.5 * 60 * (100 - pct) / 100) / 60)) + ' min' : 'Démarrage de l’analyse…';
    const logs = s.logs.map((l) => ({ ...l, color: l.kind === 'bad' ? '#FCA5A5' : l.kind === 'warn' ? '#FCD34D' : l.kind === 'ok' ? '#86EFAC' : '#FFFFFF' }));
    const palette = ['#FFD700', '#000000', '#F2C200', '#FEF9E7', '#262626'];
    const confettiPieces = Array.from({ length: 34 }, (_, i) => ({ x: (i * 37 + 7) % 100, w: 6 + (i % 4) * 2, h: 10 + (i % 3) * 4, bg: palette[i % 5], d: ((i * 13) % 20) / 20 }));
    const creneauBtns = (day, pickedKey, pick) => K.SLOTS[day].map((t) => { const taken = (s.takenBy[day] || []).includes(t); const sel = pickedKey === day + ' ' + t; return { t, dis: taken, cls: sel ? 'seg on-a' : 'seg', pressed: sel ? 'true' : 'false', aria: K.MOYEN[day] + ' ' + t + (taken ? ', complet' : ''), pick: () => pick(day, t) }; });
    const restants = this.joursRestants();
    const formSlots = restants.map((day) => ({ day, l: K.MOYEN[day] + (day === '2026-12-18' ? ' · rattrapage, pour ceux qui n’ont pas pu venir mercredi ou jeudi' : ''), slots: creneauBtns(day, f.creneau, (d, t) => this.setState((st) => ({ f: { ...st.f, creneau: st.f.creneau === d + ' ' + t ? '' : d + ' ' + t } }))) }));
    // Fenêtre de réservation : aujourd'hui et les jours suivants de l'événement
    const modalDays = restants.length ? restants : K.JOURS;
    const dayPick = s.slotDayPick && modalDays.includes(s.slotDayPick) ? s.slotDayPick : (modalDays.find((d) => this.hasFree(d)) || modalDays[0]);
    const slotDays = modalDays.map((d) => ({ l: K.COURT[d], cls: dayPick === d ? 'daytab on' : 'daytab', pressed: dayPick === d ? 'true' : 'false', pick: () => this.setState({ slotDayPick: d, slotPick: null }) }));
    const slots = creneauBtns(dayPick, s.slotPick ? dayPick + ' ' + s.slotPick : '', (d, t) => this.setState({ slotDayPick: d, slotPick: t }));
    const toasts = s.toasts.map((t) => ({ ...t, cls: 't-' + t.kind, ok: t.kind === 'ok', bad: t.kind === 'bad', info: t.kind === 'info', close: () => this.setState((st) => ({ toasts: st.toasts.filter((x) => x.id !== t.id) })) }));
    const closeModal = () => this.setState({ modal: null });
    const a = s.auth;
    const intentDiag = a.intent === 'diag';
    const grade = (v) => (v >= 80 ? 'A' : v >= 60 ? 'B' : v >= 40 ? 'C' : 'D');
    const diagRows = s.diags.map((d) => ({ ...d, done: d.st === 'ENVOYE', running: d.st === 'EN_COURS', relecture: d.st === 'EN_RELECTURE', failed: d.st === 'ERREUR', aCompleter: d.st === 'A_COMPLETER',
      stL: d.st === 'ENVOYE' ? 'Envoyé' : d.st === 'EN_COURS' ? 'En cours' : d.st === 'EN_RELECTURE' ? 'En relecture' : d.st === 'A_COMPLETER' ? 'À compléter' : 'À rappeler', stCls: d.st === 'ENVOYE' ? 'b-ok' : d.st === 'EN_COURS' || d.st === 'EN_RELECTURE' || d.st === 'A_COMPLETER' ? 'b-warn' : 'b-bad',
      relectureL: 'Votre dossier est en cours de relecture par votre collaborateur. Vous le recevrez par e-mail' + (d.ancienClient || this.etaitAncien(d.id) ? ', avec votre courrier d’honoraires 2027 le cas échéant.' : '.'),
      charte: d.st === 'ENVOYE' ? this.charteVm(d) : null, hasCharte: d.st === 'ENVOYE' && !!d.charte,
      gpL: d.perf != null ? d.perf + '/100 (' + (d.gp || grade(d.perf)) + ')' : '', gcL: d.conf != null ? d.conf + '/100 (' + (d.gc || grade(d.conf)) + ')' : '',
      perfAria: 'Performance ' + d.perf + ' sur 100', confAria: 'Conformité ' + d.conf + ' sur 100',
      entL: [d.entretien ? 'entretien ' + (this.K.COURT[d.entretienJour] || '') + ' à ' + d.entretien : 'rapport envoyé par e-mail'].filter(Boolean).join(' · '),
      openCls: s.dl === d.id ? 'loading' : '',
      open: () => this.openPdf(d.id, d.ref),
      download: () => this.openPdf(d.id, d.ref),
      hasPlanning: !!d.planningDispo, planCls: s.dlp === d.id ? 'loading' : '',
      planning: () => this.openPlanning(d.id, d.ref), agenda: () => this.downloadAgenda(d.id, d.ref),
      follow: () => this.setState({ screen: 'suivi', job: d.ref, jobId: d.id, stage: 0, logs: [], pct: d.pct || 0, failed: false, done: false, relecture: false }, () => this.follow(d.id)) }));
    const nm = (f.nom || '').trim();
    const firstName = nm ? nm.split(' ')[0] : (userEmail ? userEmail.split('@')[0].split(/[._-]/)[0].replace(/^\w/, (c) => c.toUpperCase()) : '');
    const DOTS = { diag: 'hl2', panel: 'hl3', pleniere: 'hl4' };
    const progItems = (K.PROG[s.progDay] || []).map(([t, title, d, tag, qui]) => ({ t, title, d, hasD: !!d, mine: tag === 'diag', dot: DOTS[tag] || '', qui: qui || '', hasQui: !!qui }));
    const rdv = this.monRdv();
    const progDays = K.JOUR.map(([v, l]) => ({ l, cls: s.progDay === v ? 'daytab on' : 'daytab', pressed: s.progDay === v ? 'true' : 'false', pick: () => this.setState({ progDay: v }) }));
    const doneDiags = s.diags.filter((d) => d.st === 'ENVOYE');
    const r = s.result || {};
    const prioCls = { P1: 'b-bad', P2: 'b-dark', P3: 'b-acc', P4: '' };
    const modCls = (m) => { const x = (m || '').toLowerCase(); return x.includes('rh') ? 'p-rh' : x.includes('compta') ? 'p-compta' : x.includes('legal') ? 'p-legal' : x.includes('task') ? 'p-task' : 'p-sell'; };
    const res = {
      perf: r.perf || 0, conf: r.conf || 0, gp: r.gp || grade(r.perf || 0), gc: r.gc || grade(r.conf || 0),
      perfBadge: (r.perf || 0) < 40 ? 'Risque critique' : (r.perf || 0) < 60 ? 'Performance fragile' : 'Bonne performance',
      perfBadgeCls: (r.perf || 0) < 40 ? 'b-bad' : (r.perf || 0) < 60 ? 'b-warn' : 'b-ok',
      confBadge: r.alerte || ((r.conf || 0) < 50 ? 'Risque de redressement' : 'Conformité solide'),
      confBadgeCls: r.alerte || (r.conf || 0) < 50 ? 'b-bad' : 'b-ok',
      verdict: r.verdict || '', hasVerdict: !!r.verdict,
      bien: r.bien || [], traiter: r.traiter || [],
      actions: (r.plan || []).slice(0, 3).map((p) => ({ ...p, cls: prioCls[p.prio] || '', mod: modCls(p.module) })),
      planCount: (r.plan || []).length,
      perfAria: 'Score de performance ' + (r.perf || 0) + ' sur 100', confAria: 'Score de conformité ' + (r.conf || 0) + ' sur 100',
      indicatif: !!r.indicatif,
      charte: this.charteVm(r), hasCharte: !!r.charte
    };

    return {
      show: { accueil: s.screen === 'accueil', auth: s.screen === 'auth', form: s.screen === 'form', suivi: s.screen === 'suivi', resultat: s.screen === 'resultat', espace: s.screen === 'espace', s1: s.step === 1, s2: s.step === 2, s3: s.step === 3, s4: s.step === 4, s5: s.step === 5, s6: s.step === 6,
        enregistre: s.screen === 'enregistre', credit: f.fin.credit === 'OUI', besoinMontant: !!f.fin.besoin && f.fin.besoin !== 'NON', modeFichiers: !!f.modes.fichiers, modeSaisie: !!f.modes.saisie,
        noData: this.aucuneDonnee(), alertes: alertesChiffres.length > 0, avisClient, avisProspect, autreCabinet: f.attentes.comptable === 'autre_cabinet', noOblBloc: oblBlocs.length === 0 },
      ui: {
        caOpts: opts(K.CA_TR), caExact: f.caExact, onCaExact: (e) => this.setCaExact(e), caLabel: K.CA_EXACT.LIBELLE, caAide: K.CA_EXACT.AIDE, caErr: err.caExact || '', hasCaErr: !!err.caExact, caDesc: err.caExact ? 'h-caexact h-caexact-err' : 'h-caexact',
        ancien: K.ANCIENS_CLIENTS.includes(f.typeClient), honAct: f.honAct, onHonAct: (e) => this.setHonAct(e), haLabel: K.HONORAIRE_ACTUEL.LIBELLE, haAide: K.HONORAIRE_ACTUEL.AIDE, haErr: err.honAct || '', hasHaErr: !!err.honAct, haDesc: err.honAct ? 'h-honact h-honact-err' : 'h-honact',
        honPer: f.honPer, onHonPer: (e) => this.setPath('honPer', e.target.value), haPerLabel: K.HONORAIRE_ACTUEL.LIBELLE_PERIODE, perOpts: opts(K.HONORAIRE_ACTUEL.PERIODES),
        regimeSel: opts(K.REGIME), formeOpts: opts(K.FORME), factOpts: opts(K.FACT),
        actOpts: K.ACT.map(([k, l]) => { const sel = !!f.act[k]; return { l, cls: sel ? 'seg on' : 'seg', pressed: sel ? 'true' : 'false', pick: () => this.setPath('act.' + k, !sel) }; }),
        oblBlocs,
        finCredit: chips('fin.credit', K.OUI_NON), finBesoin: chips('fin.besoin', K.BESOIN), finFactures: chips('fin.factures', K.OUI_NON),
        mensualite: f.fin.mensualite, montant: f.fin.montant, onMensualite: textOn('fin.mensualite', chiffresSeuls), onMontant: textOn('fin.montant', chiffresSeuls),
        capOpts: chips('cap.cat', K.CAP), capPhrase: f.cap.phrase, onCapPhrase: (e) => this.setPath('cap.phrase', e.target.value.slice(0, 200)), capLen: f.cap.phrase.length,
        modeOpts, chiffresGroups, alertesChiffres,
        noteOpts: chips('avis.note', [1, 2, 3, 4, 5].map((n) => [String(n), String(n)])), recoOpts: chips('avis.reco', Array.from({ length: 11 }, (_, n) => [String(n), String(n)])),
        fortsOpts: multi('avis.forts', K.POINTS), mieuxOpts: multi('avis.mieux', K.POINTS), recontactOpts: chips('avis.recontact', [['OUI', 'Oui'], ['NON', 'Non']]),
        fortsLibre: f.avis.fortsLibre, onFortsLibre: textOn('avis.fortsLibre'), mieuxLibre: f.avis.mieuxLibre, onMieuxLibre: textOn('avis.mieuxLibre'),
        avisAttentes: f.avis.attentes, onAvisAttentes: (e) => this.setPath('avis.attentes', e.target.value.slice(0, 300)), avisAttentesLen: f.avis.attentes.length,
        attOpts: multi('attentes.choix', K.ATTENTES, 3), comptableOpts: chips('attentes.comptable', K.COMPTABLE), manque: f.attentes.manque, onManque: textOn('attentes.manque'),
        rdvOpts: chips('attentes.rdv', [['OUI', 'Oui, je veux un rendez-vous'], ['PLUS_TARD', 'Plus tard']])
      },
      formSlots, noSlotDays: restants.length === 0, slotDays, venir: !!rdv && rdv.jour === s.progDay,
      m: { notice: s.modal === 'notice', quit: s.modal === 'quit', slot: s.modal === 'slot', programme: s.modal === 'programme', logout: s.modal === 'logout', del: s.modal === 'del' },
      f, err, cls, inv, noErr, on, exempt, notExempt: !exempt, steps, docSlots, stages, logs, pct, running, slots, toasts, confettiPieces, res,
      secteurs: K.SECTEURS, luma: K.LUMA,
      typeOpts: seg('typeClient', K.TYPE),
      step: s.step, stepTitle: K.STEPS[s.step - 1][1], stepWhy: K.STEPS[s.step - 1][2], remainForm: s.step === 6 ? 'dernière étape' : 'encore environ ' + remainMin + ' min',
      stepPct: Math.round((s.step - 1) / 6 * 100 + 8),
      canBack: s.step > 1, noBack: s.step === 1, isLast: s.step === 6, notLast: s.step < 6,
      fileCount: fileList.length, fileCountCls: full ? 'b-acc' : fileList.length ? 'b-ok' : '',
      failed: s.failed, failMsg: s.failMsg || 'Votre diagnostic n’a pas pu être produit automatiquement.', allDone: s.done && s.screen === 'suivi', elapsedL: this.fmtT(elapsedSec), remainL,
      relecture, notRelecture: !relecture, ancienSuivi, sendWord: ancienSuivi || relecture ? 'envoi après relecture à' : 'envoi à',
      relectureL: 'Vous le recevrez par e-mail' + (ancienSuivi ? ', avec votre courrier d’honoraires 2027 le cas échéant.' : '.'),
      asideAttente: ancienSuivi || relecture ? 'Votre collaborateur relit votre dossier avant l’envoi. Vous recevez ensuite votre rapport par e-mail (avec votre courrier d’honoraires 2027 le cas échéant) ; il se range aussi dans « Mes diagnostics ».' : 'Le rapport arrive par e-mail et se range dans « Mes diagnostics », où vous pouvez suivre l’analyse.',
      barCls: running ? 'stripes' : '', barColor: s.failed ? '#DC2626' : s.done ? '#15803D' : '#FFD700',
      job: s.job, entreprise: f.raison || 'Votre entreprise', emailShown: userEmail || 'votre adresse e-mail', telShown: f.tel || 'votre numéro',
      count: s.count, confetti: s.confetti,
      hasSlot: !!rdv, noSlot: !rdv, slotL: this.slotL(rdv), slotBtn: rdv ? 'Changer de créneau' : 'Réserver mon entretien',
      jourL: K.JOURL[dayPick] || '', noPick: !s.slotPick, noDoneDiag: doneDiags.length === 0,
      launchCls: s.busy ? 'loading' : '', dlCls: s.dl ? 'loading' : '', planCls: s.dlp ? 'loading' : '', hasPlanning: !!(s.result && s.result.planningDispo),
      quitTitle: 'Quitter le diagnostic ?', quitText: 'Votre brouillon est conservé sur cet appareil : vous pourrez reprendre plus tard depuis l’accueil.', quitBtn: 'Quitter',
      sonCoche: Sons.estMuet() ? 'false' : 'true', sonCoupe: Sons.estMuet(), sonActif: !Sons.estMuet(), sonBloque: Sons.estBloque(),
      sonLabel: Sons.estMuet() ? 'Son désactivé' : 'Son activé',
      toggleSon: () => { Sons.basculerMuet(); this.forceUpdate(); },
      sonNav: s.screen === 'accueil' ? undefined : 'clic', // aucun son sur la page d'accueil
      logged: !!s.user, headerCta: !s.user && (s.screen === 'accueil'), userEmail, initials: (firstName || userEmail || '?').slice(0, 2).toUpperCase(), firstName: firstName || 'et bienvenue',
      mesCls: s.screen === 'espace' ? 'navbtn on' : 'navbtn', mesCurrent: s.screen === 'espace' ? 'page' : undefined,
      hasDiags: s.diags.length > 0, noDiags: s.diags.length === 0 && !s.diagsLoading, diagsLoading: s.diagsLoading && !s.diags.length, diagCount: s.diags.length, diagCountL: s.diags.length ? s.diags.length + ' diagnostic' + (s.diags.length > 1 ? 's' : '') + ' · conservés 30 jours' : 'Aucun pour l’instant', diagRows,
      progItems, progDays,
      auth: a, authEmailStep: a.step === 'email', authCodeStep: a.step === 'code',
      authKicker: intentDiag ? 'Diagnostic Check-up 360 · étape préalable' : 'Mes diagnostics',
      authTitle: intentDiag ? 'D’abord, votre e-mail' : 'Accéder à mes diagnostics',
      authLead: intentDiag ? 'Votre rapport sera envoyé à cette adresse et rangé dans « Mes diagnostics ». Un code suffit : pas de mot de passe.' : 'Retrouvez vos rapports, le programme et votre entretien. Saisissez l’e-mail utilisé lors de votre diagnostic.',
      authStep3: intentDiag ? 'Votre diagnostic en 6 étapes courtes' : 'Votre espace « Mes diagnostics »',
      authStep3d: intentDiag ? 'Environ 3 minutes, puis le rapport en 10 minutes maximum.' : 'Rapports, programme et entretien.',
      authBackL: 'Accueil',
      a1bg: a.step === 'email' ? '#FFD700' : '#000000', a1fg: a.step === 'email' ? '#000000' : '#FFFFFF', a2bg: a.step === 'code' ? '#FFD700' : '#FFFFFF', a2fg: a.step === 'code' ? '#000000' : '#525252',
      authMailCls: a.err && a.step === 'email' ? 'in err' : 'in', authMailInv: a.err && a.step === 'email' ? 'true' : 'false',
      otpCls: a.err && a.step === 'code' ? 'otp err' : 'otp', codeInv: a.err && a.step === 'code' ? 'true' : 'false', codeIncomplete: (a.code || '').length < 6 || a.busy,
      authBusyCls: a.busy ? 'loading' : '', resendWait: a.resendIn > 0, resendL: a.resendIn > 0 ? 'Renvoyer dans ' + a.resendIn + ' s' : 'Renvoyer le code',

      goHome: () => { if (s.screen === 'form' && f.raison) this.setState({ modal: 'quit' }); else this.goHomeNow(); },
      start: () => { if (s.user) this.newDiag(); else this.goAuth('diag'); },
      startFromModal: () => { if (s.user) this.newDiag(); else this.goAuth('diag'); },
      openEspace: () => { if (s.user) this.setState({ screen: 'espace', modal: null }); else this.goAuth('espace'); },
      openProgramme: () => this.setState({ modal: 'programme' }),
      addCalendar: () => { if (API.config.mock) this.toast('ok', 'Ajouté à votre agenda', 'Fichier JPO-DC-KNOWING.ics (mode démo).'); else API.downloadIcs().then(() => this.toast('ok', 'Agenda téléchargé', 'Ouvrez JPO-DC-KNOWING.ics pour l’ajouter à votre agenda.')).catch((e) => this.fail(e, 'Agenda indisponible')); },
      askLogout: () => this.setState({ modal: 'logout' }),
      logout: () => { API.logout(); this.clearT(); this.setState({ ...this.initial() }); this.toast('info', 'Déconnecté', 'À bientôt aux Journées Portes Ouvertes.'); },
      askDelete: () => this.setState({ modal: 'del' }),
      confirmDelete: () => { API.deleteMyData().then(() => { this.clearT(); this.clearDraft(); this.setState({ ...this.initial() }); this.toast('ok', 'Données supprimées', 'Votre espace a été effacé.'); }).catch((e) => this.fail(e)); },
      authBack: () => this.goHomeNow(),
      onAuthEmail: (e) => { const v = e.target.value; this.setState((st) => ({ auth: { ...st.auth, email: v, err: null } })); },
      onCode: (e) => { const v = e.target.value.replace(/\D/g, '').slice(0, 6); this.setState((st) => ({ auth: { ...st.auth, code: v, err: null } })); },
      sendCode: (e) => { e.preventDefault(); this.sendCode(); },
      verifyCode: (e) => { e.preventDefault(); this.verifyCode(); },
      changeEmail: () => this.setState({ auth: { ...a, step: 'email', code: '', err: null } }),
      resend: () => { this.setState({ auth: { ...a, step: 'email' } }, () => this.sendCode()); },
      askQuit: () => this.setState({ modal: 'quit' }),
      confirmQuit: () => this.goHomeNow(),
      back: () => this.setState((st) => ({ step: Math.max(1, st.step - 1), err: {} })),
      submitForm: (e) => { e.preventDefault(); this.next(); },
      toggleConsent: (e) => this.setState((st) => ({ f: { ...st.f, consent: e.target.checked }, err: { ...st.err, consent: null } })),
      openNotice: () => this.setState({ modal: 'notice' }),
      acceptNotice: () => this.setState((st) => ({ modal: null, f: { ...st.f, consent: true }, err: { ...st.err, consent: null } })),
      closeModal,
      ovClick: (e) => { if (e.target === e.currentTarget) closeModal(); },
      ovKey: (e) => { if (e.key === 'Escape') closeModal(); },
      retryFiles: () => { this.clearT(); if (this.unsub) this.unsub(); this.setState({ screen: 'form', step: 6, files: {}, failed: false, logs: [], elapsed: 0, stage: 0 }); this.fileObjs = {}; },
      callMe: () => { API.callback(s.jobId).then(() => this.toast('ok', 'Demande transmise', 'Un conseiller vous appelle dans les prochaines minutes.')).catch((e) => this.fail(e)); },
      openReport: () => this.openPdf(s.jobId, s.job),
      download: () => this.openPdf(s.jobId, s.job),
      openPlanning: () => this.openPlanning(s.jobId, s.job), downloadAgenda: () => this.downloadAgenda(s.jobId, s.job),
      openSlot: () => this.openSlotFor(s.jobId || (doneDiags[0] && doneDiags[0].id)),
      confirmSlot: () => {
        const t = s.slotPick, id = s.slotDiag || s.jobId || (doneDiags[0] && doneDiags[0].id);
        API.bookSlot(id, dayPick, t).then(() => { Sons.jouer('rdv_ok'); this.setState({ rdv: { jour: dayPick, heure: t }, modal: null }); this.toast('ok', 'Entretien confirmé', this.slotL({ jour: dayPick, heure: t })); this.refreshDiags(); }).catch((e) => { this.loadTaken(K.JOURS); this.fail(e, 'Réservation impossible'); });
      },
      askRestart: () => this.newDiag()
    };
  }
}
