/*!
 * app-portefeuille.js — Portefeuille JPO (espace conseillers).
 * Accueil : chercher le client, cocher « Venu », compléter ce qui manque.
 * Conseiller : saisir avant l'arrivée les chiffres du bilan ou du grand livre, mener l'entretien, ouvrir la fiche KPI
 * d'une page (rentabilité, dépenses, TVA, FNE, conseils), puis l'offre 2027 et les honoraires.
 * Fiches honoraires à imprimer : une page A4 par client, missions actuelles et applications Flow 2027 à cocher et chiffrer à la main.
 * Rendu Preact sans gabarit (fichier séparé : la CSP interdit les scripts en ligne).
 */
(function () {
  'use strict';
  var P = window.preact, h = P.h, api = window.CheckupAPI || window.api;
  var A = api && api.admin;

  var INFOS = [['raison_sociale', 'Entreprise'], ['telephone', 'Téléphone'], ['email_contact', 'E-mail du contact'], ['ncc', 'NCC'],
    ['secteur', 'Secteur d’activité'], ['forme_juridique', 'Forme juridique'], ['regime_fiscal', 'Régime fiscal'], ['effectif', 'Effectif', 'n'],
    ['collaborateur', 'Collaborateur DC Knowing'], ['jour_prevu', 'Jour prévu (AAAA-MM-JJ)', 'date']];
  var CHIFFRES = [['ca', 'Chiffre d’affaires'], ['achats', 'Achats de marchandises et matières'], ['sous_traitance', 'Prestataires externes (refacturés)'],
    ['charges_externes', 'Loyer, transport, services extérieurs'], ['charges_personnel', 'Salaires et charges sociales'], ['impots_taxes', 'Impôts et taxes'],
    ['autres_charges', 'Autres charges'], ['resultat_net', 'Résultat net (vide = calculé)'], ['tresorerie', 'Trésorerie'],
    ['creances_clients', 'Créances clients'], ['dettes_fournisseurs', 'Dettes fournisseurs'], ['tva_collectee', 'TVA collectée'],
    ['tva_deductible', 'TVA déductible'], ['ca_fne', 'CA facturé en FNE']];
  var ENTRETIEN = [['commentaire', 'Collaboration avec le cabinet : ce qu’il en dit'], ['perspectives_2027', 'Ses projets pour 2027'],
    ['attentes', 'Ce qu’il attend de DC Knowing'], ['suite', 'Suite à donner (rendez-vous, devis, accès)']];
  var VERDICT = { rentable: 'Activité rentable', equilibre: 'Activité à l’équilibre', deficitaire: 'Activité déficitaire' };


  // Fiche honoraires : missions du cabinet (codes identiques à backend/app/portefeuille.py, GROUPES_MISSIONS).
  // Servies par l'API ; cette copie sert seulement si la base ne répond pas (la fiche vierge reste imprimable).
  var MISSIONS_DEFAUT = [
    { code: 'compta', titre: 'Comptabilité et assistance', colonne: 'g', missions: [['tenue', 'Tenue de la comptabilité'],
      ['assistance', 'Assistance comptable, révision'], ['situations', 'Situations intermédiaires'], ['portail', 'Portail client (accès en ligne)']] },
    { code: 'etats', titre: 'États financiers (bilan annuel)', colonne: 'g', missions: [['bilan', 'Bilan SYSCOHADA (actif, passif)'],
      ['resultat', 'Compte de résultat'], ['tft', 'Tableau des flux de trésorerie (TFT)'], ['annexes', 'Notes annexes'],
      ['dsf', 'DSF et dépôt des états financiers'], ['visa', 'Visa de l’expert-comptable']] },
    { code: 'juridique', titre: 'Juridique', colonne: 'g', missions: [['secretariat', 'Secrétariat juridique (AGO annuelle)'],
      ['statuts', 'Modifications statutaires'], ['creation', 'Création d’entreprise, formalités']] },
    { code: 'fiscal', titre: 'Déclarations fiscales', colonne: 'd', missions: [['tva', 'TVA'], ['its', 'ITS (impôt sur les salaires)'],
      ['ras', 'Retenues à la source'], ['airsi', 'AIRSI'], ['acomptes', 'Acomptes d’impôt BIC / IS'], ['patente', 'Patente'],
      ['foncier', 'Impôt foncier'], ['tee', 'TEE, impôt synthétique']] },
    { code: 'social', titre: 'Social et ressources humaines', colonne: 'd', missions: [['paie', 'Bulletins de paie'], ['cnps', 'Déclarations CNPS'],
      ['fdfp', 'FDFP (apprentissage, formation)'], ['disa', 'DISA (salaires de l’année)'], ['rh', 'Gestion RH (contrats, congés)']] },
    { code: 'conseil', titre: 'Conseil et accompagnement', colonne: 'd', missions: [['controles', 'Assistance aux contrôles fiscaux'],
      ['conseil', 'Conseil fiscal et de gestion'], ['autre', 'Autre']] }
  ].map(function (g) { return { code: g.code, titre: g.titre, colonne: g.colonne, missions: g.missions.map(function (m) { return { code: m[0], libelle: m[1] }; }) }; });
  var APPS_DEFAUT = { comptaflow: 'ComptaFlow', sellflow: 'SellFlow', rhflow: 'RH Flow', legalflow: 'LegalFlow', taskflow: 'TaskFlow' };
  var DESC_DEFAUT = { comptaflow: 'Comptabilité à jour en ligne, états et accès client.', sellflow: 'Ventes, achats, stock et factures normalisées DGI (FNE).',
    rhflow: 'Paie automatique, déclarations sociales (CNPS, ITS).', legalflow: 'Vie juridique : statuts, assemblées, registres.',
    taskflow: 'Suivi des demandes et des tâches avec le cabinet.' };
  var PILLS = { comptaflow: 'p-compta', sellflow: 'p-sell', rhflow: 'p-rh', legalflow: 'p-legal', taskflow: 'p-task' };
  var TEXTES_HON = ['interlocuteur', 'portail', 'remarques', 'rempli_par', 'ca_exercice'];
  var ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

  function jourIso() { var d = new Date(); return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); }
  function txt(v) { return v === null || v === undefined ? '' : String(v); }
  function fmt(n) { return n === null || n === undefined ? '—' : Number(n).toLocaleString('fr-FR') + ' F'; }
  function pct(n) { return n === null || n === undefined ? '—' : String(n).replace('.', ',') + ' %'; }
  function num(v) { v = txt(v).replace(/[\s  ]/g, ''); return v === '' ? null : v; }
  function erreur(e) {
    var d = e && e.data && e.data.detail;
    if (Array.isArray(d)) return d.map(function (x) { return typeof x === 'string' ? x : x.msg; }).join(' · ');
    return (e && e.message) || 'Erreur inattendue';
  }
  function norm(s) { return txt(s).normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase(); }

  function ligneHon(v) {
    v = v || {};
    return { coche: !!v.coche, periode: v.periode || '', montant: txt(v.montant), libelle: txt(v.libelle) };
  }
  function honDe(c) {
    var hn = c.honoraires || {}, out = { missions: {}, groupes: {}, apps: {}, autre_app: ligneHon(hn.autre_app), actuel: ligneHon(hn.actuel),
      ca: txt(hn.ca), ca_exercice: txt(hn.ca_exercice), cga: (hn.cga || []).map(function (l) { return { libelle: txt(l.libelle), montant: txt(l.montant) }; }) };
    Object.keys(hn.missions || {}).forEach(function (k) { out.missions[k] = ligneHon(hn.missions[k]); });
    Object.keys(hn.groupes || {}).forEach(function (k) { out.groupes[k] = ligneHon(hn.groupes[k]); });
    Object.keys(hn.apps || {}).forEach(function (k) { out.apps[k] = ligneHon(hn.apps[k]); });
    if (!Object.keys(out.apps).length && c.offre && c.offre.apps) c.offre.apps.forEach(function (k) { out.apps[k] = ligneHon({ coche: true }); });
    while (out.cga.length < 4) out.cga.push({ libelle: out.cga.length ? '' : 'Adhésion', montant: '' });
    TEXTES_HON.forEach(function (k) { out[k] = txt(hn[k]); });
    return out;
  }
  function corpsHon(hn) {
    function l(v, periode) {
      var o = { coche: !!v.coche }, m = num(v.montant);
      if (m !== null) o.montant = m;
      if (periode && (v.periode || m !== null)) o.periode = v.periode || 'M';
      if (v.libelle && v.libelle.trim()) o.libelle = v.libelle.trim();
      return o.coche || m !== null || o.libelle ? o : null;
    }
    function montant(v) { var m = num(v.montant); return m === null ? null : { montant: m, periode: v.periode || 'M' }; }
    var b = { missions: {}, apps: {} };
    Object.keys(hn.missions).forEach(function (k) { var x = l(hn.missions[k], true); if (x) b.missions[k] = x; });
    Object.keys(hn.groupes).forEach(function (k) { var x = montant(hn.groupes[k]); if (x) { b.groupes = b.groupes || {}; b.groupes[k] = x; } });
    var ac = montant(hn.actuel); if (ac) b.actuel = ac;
    if (num(hn.ca) !== null) b.ca = num(hn.ca);
    Object.keys(hn.apps).forEach(function (k) { var x = l(hn.apps[k], false); if (x) b.apps[k] = x; });
    var au = l(hn.autre_app, false); if (au) b.autre_app = au;
    var cga = hn.cga.filter(function (x) { return x.montant.trim() || (x.libelle.trim() && x.libelle.trim() !== 'Adhésion'); })
      .map(function (x) { return { libelle: x.libelle.trim(), montant: num(x.montant) }; });
    if (cga.length) b.cga = cga;
    TEXTES_HON.forEach(function (k) { if (hn[k].trim()) b[k] = hn[k].trim(); });
    return b;
  }
  function entier(v) { v = num(v); return v === null || !/^\d+$/.test(v) ? null : Number(v); }
  function annuelDe(lignes) {
    var vu = false, t = 0;
    lignes.forEach(function (v) { var m = entier(v.montant); if (m === null) return; vu = true; t += v.periode === 'A' ? m : 12 * m; });
    return vu ? t : null;
  }
  // Barème 2027 des clients du cabinet (backend/app/honoraires_calcules.py) : 1 % du CA, minimum 60 000 F par an, sur devis au-delà de 200 M F.
  var MINIMUM_2027 = 60000, PLAFOND_CA = 200000000;
  function bareme(ca) {
    if (!ca) return null;
    if (ca > PLAFOND_CA) return { statut: 'SUR_DEVIS', annuel: null, mensuel: null, minimum: false };
    var un = Math.floor((ca + 50) / 100), annuel = Math.max(un, MINIMUM_2027);
    return { statut: 'CALCULE', annuel: annuel, mensuel: Math.round(annuel / 12), minimum: un < MINIMUM_2027 };
  }
  // Mêmes règles que calcul_honoraires (serveur).
  function calcHon(hn, caSecours, actuelSecours) {
    var actuel, source = null;
    if (entier(hn.actuel && hn.actuel.montant) !== null) { actuel = annuelDe([hn.actuel]); source = 'fiche'; }
    else {
      var lignes = Object.keys(hn.groupes || {}).map(function (k) { return hn.groupes[k]; })
        .concat(Object.keys(hn.missions || {}).map(function (k) { return hn.missions[k]; }).filter(function (v) { return v.coche; }));
      actuel = annuelDe(lignes); source = actuel === null ? null : 'rubriques';
      if (actuel === null && actuelSecours > 0) { actuel = 12 * actuelSecours; source = 'portefeuille'; }
    }
    var ca = entier(hn.ca), sourceCa = 'fiche';
    if (!ca) { ca = entier(caSecours); sourceCa = 'chiffres'; }
    if (!ca) { ca = null; sourceCa = null; }
    var b = bareme(ca) || { statut: 'A_CALCULER', annuel: null, mensuel: null, minimum: false };
    var apps = 0, vuApps = false;
    Object.keys(hn.apps || {}).map(function (k) { return hn.apps[k]; }).concat(hn.autre_app ? [hn.autre_app] : []).forEach(function (v) {
      var m = entier(v.montant); if (v.coche && m !== null) { apps += m; vuApps = true; }
    });
    var am = actuel === null ? null : Math.round(actuel / 12), hm = b.mensuel === null ? null : b.mensuel + apps;
    var cga = 0, vuCga = false;
    (hn.cga || []).forEach(function (l) { var m = entier(l.montant); if (m !== null) { cga += m; vuCga = true; } });
    return { actuel_mensuel: am, actuel_annuel: actuel, source_actuel: source, ca: ca, source_ca: sourceCa, statut_2027: b.statut,
      minimum_applique: b.minimum, base_2027_annuel: b.annuel, base_2027_mensuel: b.mensuel, apps_mensuel: vuApps ? apps : null,
      h2027_mensuel: hm, h2027_annuel: b.annuel === null ? null : b.annuel + 12 * apps, ecart_mensuel: hm === null || am === null ? null : hm - am,
      cga_total: vuCga ? cga : null,
      missions_cochees: Object.keys(hn.missions || {}).filter(function (k) { return hn.missions[k].coche; }).length };
  }
  function montantTxt(n) { return n === null || n === undefined ? '' : Number(n).toLocaleString('fr-FR'); }

  function formDe(c) {
    var f = { info: {}, chiffres: {}, entretien: {},
      notes_appel: txt(c.notes_appel) };
    INFOS.forEach(function (x) { f.info[x[0]] = txt(c[x[0]]); });
    var ch = c.chiffres || {};
    CHIFFRES.forEach(function (x) { f.chiffres[x[0]] = txt(ch[x[0]]); });
    f.chiffres.exercice = txt(ch.exercice); f.chiffres.meilleure_vente = txt(ch.meilleure_vente); f.chiffres.tva_a_jour = txt(ch.tva_a_jour);
    var en = c.entretien || {};
    ENTRETIEN.forEach(function (x) { f.entretien[x[0]] = txt(en[x[0]]); });
    f.entretien.note_collaboration = txt(en.note_collaboration);
    f.hon = honDe(c);
    return f;
  }

  function corpsDe(f) {
    var b = {};
    INFOS.forEach(function (x) { var v = f.info[x[0]].trim(); b[x[0]] = x[2] === 'n' ? num(v) : (v || null); });
    b.notes_appel = f.notes_appel.trim() || null;
    b.honoraires = corpsHon(f.hon);
    var ch = {};
    CHIFFRES.forEach(function (x) { var v = num(f.chiffres[x[0]]); if (v !== null) ch[x[0]] = v; });
    ['exercice', 'meilleure_vente', 'tva_a_jour'].forEach(function (k) { if (f.chiffres[k].trim()) ch[k] = f.chiffres[k].trim(); });
    b.chiffres = ch;
    var en = {};
    ENTRETIEN.forEach(function (x) { if (f.entretien[x[0]].trim()) en[x[0]] = f.entretien[x[0]].trim(); });
    if (f.entretien.note_collaboration) en.note_collaboration = f.entretien.note_collaboration;
    b.entretien = en;
    return b;
  }

  function App() {
    P.Component.call(this);
    this.state = { etat: 'chargement', clients: [], tarifs: [], apps: {}, prestations: [], role: 'conseiller', q: '', collab: '', filtre: 'tous',
      sel: null, form: null, occupe: false, msg: '', err: '', panneau: '', ajout: { raison_sociale: '', telephone: '' }, prix: {},
      missions: MISSIONS_DEFAUT, descs: DESC_DEFAUT, impression: null, retour: null, imprime: '', modifie: false };
    this.state.apps = APPS_DEFAUT;
  }
  App.prototype = Object.create(P.Component.prototype);
  App.prototype.constructor = App;

  App.prototype.componentDidMount = function () {
    var self = this;
    this.surHash = function () { self.route(); };
    window.addEventListener('hashchange', this.surHash);
    this.charger();
  };
  App.prototype.componentWillUnmount = function () { window.removeEventListener('hashchange', this.surHash); };

  // Adresse #client/<id> : la page unique du client (lien partageable, bouton Retour du navigateur).
  App.prototype.route = function () {
    var m = /^#client\/(.+)$/.exec(window.location.hash || ''), s = this.state, zone = this.zoneVisee || '';
    this.zoneVisee = '';
    if (m && ID.test(m[1])) {
      if (s.etat === 'client' && s.sel && s.sel.id === m[1]) { if (zone) defiler(zone); return; }
      this.ouvrir(m[1], zone);
    } else if (s.etat === 'client' || s.etat === 'honoraires') this.setState({ etat: 'liste', sel: null, form: null, msg: '', err: '', impression: null, retour: null });
  };
  App.prototype.allerClient = function (id, zone) {
    this.zoneVisee = zone || '';
    if (window.location.hash === '#client/' + id) this.route(); else window.location.hash = 'client/' + id;
  };
  App.prototype.allerListe = function () {
    if (this.state.etat === 'client' && this.state.modifie && !this.lecture() &&
      !window.confirm('Des informations ne sont pas enregistrées sur cette fiche. Quitter quand même ?')) return;
    if (window.location.hash) window.location.hash = ''; else this.route();
  };
  function defiler(id) {
    setTimeout(function () { var el = document.getElementById(id); if (el && el.scrollIntoView) el.scrollIntoView({ behavior: 'smooth', block: 'start' }); }, 60);
  }

  App.prototype.echec = function (e) {
    if (e && e.status === 401) return this.setState({ etat: 'connexion', occupe: false });
    this.setState({ err: erreur(e), msg: '', occupe: false });
  };

  App.prototype.charger = function () {
    var self = this;
    if (!A || !A.portefeuille) return this.setState({ etat: 'connexion' });
    return A.portefeuille().then(function (d) {
      var prix = {};
      d.tarifs.forEach(function (t) { prix[t.code] = txt(t.prix_mensuel); });
      var premier = self.state.etat === 'chargement' || self.state.etat === 'connexion';
      self.setState({ clients: d.clients, tarifs: d.tarifs, apps: d.applications, prestations: d.prestations, role: d.role, superAdmin: !!d.super_admin, prix: prix,
        missions: d.missions || MISSIONS_DEFAUT, descs: d.descriptions_apps || DESC_DEFAUT, err: premier ? '' : self.state.err,
        etat: premier ? 'liste' : self.state.etat });
      if (premier) self.route();
    }).catch(function (e) { self.echec(e); });
  };

  App.prototype.lecture = function () { return this.state.role !== 'conseiller' && !this.collaborateur(); };
  // Collaborateur du cabinet (compte créé par le super admin) : il remplit les fiches de ses entreprises, sans les outils d'administration.
  App.prototype.collaborateur = function () { return this.state.role === 'collaborateur'; };
  // Collaborateur : enregistre, marque l'entreprise « terminée » et ouvre la suivante de son espace.
  App.prototype.terminerSuivante = function () {
    var self = this, J = window.CheckupAPI && window.CheckupAPI.jpo, id = this.state.sel && this.state.sel.id;
    if (!J || !id) return;
    this.enregistrer(function () {
      self.setState({ occupe: true });
      J.statut(id, 'termine').then(function (d) {
        var suite = (d.entreprises || []).filter(function (x) { return x.statut !== 'termine'; })[0];
        self.setState({ occupe: false, modifie: false });
        if (suite) window.location.hash = 'client/' + suite.id; else window.location.href = 'espace-collaborateur.html';
      }).catch(function (e) { self.echec(e); });
    });
  };

  App.prototype.basculerVenu = function (c) {
    var self = this, v = !c.venu;
    this.setState({ clients: this.state.clients.map(function (x) { return x.id === c.id ? Object.assign({}, x, { venu: v }) : x; }) });
    A.venu(c.id, v).then(function (r) {
      self.setState({ clients: self.state.clients.map(function (x) { return x.id === c.id ? Object.assign({}, x, { venu: r.venu, venu_le: r.venu_le }) : x; }),
        msg: c.raison_sociale + (v ? ' : arrivée enregistrée.' : ' : arrivée annulée.'), err: '' });
    }).catch(function (e) {
      self.setState({ clients: self.state.clients.map(function (x) { return x.id === c.id ? Object.assign({}, x, { venu: c.venu }) : x; }) });
      self.echec(e);
    });
  };

  App.prototype.ouvrir = function (id, zone) {
    var self = this;
    this.setState({ occupe: true, msg: '', err: '' });
    A.client(id).then(function (c) {
      self.setState({ sel: c, form: formDe(c), etat: 'client', occupe: false, modifie: false, impression: null, retour: null });
      if (zone) defiler(zone); else window.scrollTo(0, 0);
    }).catch(function (e) { self.echec(e); });
  };

  // Enregistre la page du client ; « apres » reçoit la fiche à jour (impression, par exemple).
  App.prototype.enregistrer = function (apres) {
    var self = this, s = this.state;
    if (this.lecture()) { if (apres) apres(s.sel); return; }
    this.setState({ occupe: true, msg: '', err: '' });
    A.majClient(s.sel.id, corpsDe(s.form)).then(function (c) {
      self.setState({ sel: c, form: formDe(c), occupe: false, modifie: false, msg: 'Fiche de ' + c.raison_sociale + ' enregistrée.',
        clients: self.state.clients.map(function (x) {
          return x.id === c.id ? Object.assign({}, x, { raison_sociale: c.raison_sociale, telephone: c.telephone, collaborateur: c.collaborateur, ncc: c.ncc,
            honoraires: c.honoraires, honoraires_mensuels: c.honoraires_mensuels, effectif: c.effectif, offre: c.offre, venu: c.venu,
            a_chiffres: !!(c.chiffres && c.chiffres.ca) }) : x;
        }) });
      if (apres) apres(c);
    }).catch(function (e) { self.echec(e); });
  };

  App.prototype.imprimerFiche = function (c) {
    this.setState({ etat: 'honoraires', impression: [c], retour: c.id, msg: '' });
    window.scrollTo(0, 0);
  };
  App.prototype.imprimerKpi = function () {
    var self = this;
    this.setState({ imprime: 'kpi' }, function () { window.print(); self.setState({ imprime: '' }); });
  };

  App.prototype.maj = function (groupe, cle, valeur) {
    this.setState(function (st) {
      var f = Object.assign({}, st.form);
      if (groupe) { f[groupe] = Object.assign({}, f[groupe]); f[groupe][cle] = valeur; } else f[cle] = valeur;
      return { form: f, modifie: true };
    });
  };

  // Fiche honoraires : zone = 'missions' | 'apps' | 'autre_app' | 'texte'.
  // Mise à jour fonctionnelle : deux saisies rapprochées ne s'écrasent pas.
  App.prototype.majHon = function (zone, code, cle, valeur) {
    this.setState(function (st) { return majHonEtat(st, zone, code, cle, valeur); });
  };
  function majHonEtat(st, zone, code, cle, valeur) {
    var f = st.form, hn = Object.assign({}, f.hon), l;
    if (zone === 'texte') hn[code] = valeur;
    else if (zone === 'cga') {
      hn.cga = hn.cga.slice();
      if (cle === 'ajout') hn.cga.push({ libelle: '', montant: '' });
      else { hn.cga[code] = Object.assign({}, hn.cga[code]); hn.cga[code][cle] = valeur; }
    } else if (zone === 'actuel' || zone === 'autre_app') {
      l = Object.assign(ligneHon(), hn[zone]); l[cle] = valeur;
      if (zone === 'autre_app' && cle === 'montant' && num(valeur) !== null) l.coche = true;
      hn[zone] = l;
    } else {
      hn[zone] = Object.assign({}, hn[zone]); l = Object.assign(ligneHon(), hn[zone][code]);
      l[cle] = valeur;
      if (zone === 'apps' && cle === 'montant' && num(valeur) !== null) l.coche = true;
      if (zone === 'apps' && cle === 'coche' && valeur && !l.montant && num(st.prix[code]) !== null) l.montant = st.prix[code];
      hn[zone][code] = l;
    }
    return { form: Object.assign({}, f, { hon: hn }), modifie: true };
  }


  App.prototype.importer = function (ev) {
    var self = this, fichier = ev.target.files && ev.target.files[0];
    if (!fichier) return;
    var lecteur = new FileReader();
    this.setState({ occupe: true, msg: '', err: '' });
    lecteur.onload = function () {
      A.importerPortefeuille(String(lecteur.result)).then(function (r) {
        var m = r.crees + ' client(s) ajouté(s), ' + r.mis_a_jour + ' complété(s).';
        if (r.nb_erreurs) m += ' ' + r.nb_erreurs + ' ligne(s) ignorée(s) : ' + r.erreurs.slice(0, 5).join(' ; ');
        self.setState({ msg: m, occupe: false, panneau: '' });
        self.charger();
      }).catch(function (e) { self.echec(e); });
    };
    lecteur.onerror = function () { self.setState({ err: 'Fichier illisible.', occupe: false }); };
    lecteur.readAsText(fichier, 'utf-8');
    ev.target.value = '';
  };

  App.prototype.ajouter = function (ev) {
    ev.preventDefault();
    var self = this, a = this.state.ajout;
    if (!a.raison_sociale.trim()) return this.setState({ err: 'Indiquez le nom de l’entreprise.' });
    this.setState({ occupe: true, err: '' });
    A.ajouterClient({ raison_sociale: a.raison_sociale.trim(), telephone: a.telephone.trim() || null, jour_prevu: jourIso() }).then(function (c) {
      self.setState({ panneau: '', ajout: { raison_sociale: '', telephone: '' } });
      self.charger();
      return A.venu(c.id, true).then(function () { self.ouvrir(c.id); });
    }).catch(function (e) { self.echec(e); });
  };

  App.prototype.enregistrerTarifs = function (ev) {
    ev.preventDefault();
    var self = this, corps = {};
    Object.keys(this.state.prix).forEach(function (k) { corps[k] = num(self.state.prix[k]); });
    this.setState({ occupe: true, err: '' });
    A.tarifs(corps).then(function () { self.setState({ msg: 'Tarifs 2027 enregistrés.', panneau: '', occupe: false }); self.charger(); })
      .catch(function (e) { self.echec(e); });
  };

  App.prototype.exporter = function () {
    var self = this;
    A.exportPlan().catch(function (e) { self.echec(e); });
  };

  /* ---------------------------------------------------------------- rendu */
  function champ(label, valeur, onInput, opts) {
    opts = opts || {};
    var attrs = { class: 'in', value: valeur, disabled: opts.disabled, onInput: function (e) { onInput(e.target.value); } };
    if (opts.num) { attrs.inputMode = 'numeric'; attrs.placeholder = 'en FCFA'; }
    if (opts.placeholder) attrs.placeholder = opts.placeholder;
    return h('div', { class: 'fld' }, h('label', { class: 'lbl' }, label), opts.multi ? h('textarea', attrs) : h('input', Object.assign({ type: 'text' }, attrs)));
  }

  function choix(label, valeur, options, onChange, disabled) {
    return h('div', { class: 'fld' }, h('label', { class: 'lbl' }, label),
      h('select', { class: 'in', value: valeur, disabled: disabled, onChange: function (e) { onChange(e.target.value); } },
        options.map(function (o) { return h('option', { value: o[0] }, o[1]); })));
  }

  App.prototype.messages = function () {
    var s = this.state;
    return [s.err ? h('div', { class: 'pf-erreur no-print', role: 'alert' }, s.err) : null,
      s.msg ? h('div', { class: 'pf-info no-print', role: 'status' }, s.msg) : null];
  };

  App.prototype.filtres = function () {
    var s = this.state, auj = jourIso(), q = norm(s.q);
    return s.clients.filter(function (c) {
      if (q && norm(c.raison_sociale + ' ' + txt(c.telephone) + ' ' + txt(c.ncc)).indexOf(q) < 0) return false;
      if (s.collab && (c.collaborateur || '') !== s.collab) return false;
      if (s.filtre === 'venus') return c.venu;
      if (s.filtre === 'attendus') return !c.venu;
      if (s.filtre === 'aujourdhui') return c.jour_prevu === auj || (c.venu_le || '').slice(0, 10) === auj;
      return true;
    });
  };

  function honConnus(c) {
    var hn = c.honoraires || {};
    return (c.honoraires_mensuels !== null && c.honoraires_mensuels !== undefined) || Object.keys(hn.missions || {}).length > 0
      || Object.keys(hn.groupes || {}).length > 0 || !!hn.actuel || !!hn.ca;
  }

  App.prototype.renderListe = function () {
    var self = this, s = this.state, auj = jourIso();
    var collabs = Array.from(new Set(s.clients.map(function (c) { return c.collaborateur || ''; }).filter(Boolean))).sort();
    var liste = this.filtres();
    var venus = s.clients.filter(function (c) { return c.venu; }).length;
    var prevus = s.clients.filter(function (c) { return c.jour_prevu === auj; }).length;
    var lecture = this.lecture();
    var filtres = [['tous', 'Tous'], ['attendus', 'Pas encore venus'], ['venus', 'Venus'], ['aujourdhui', 'Aujourd’hui']];

    return h('div', null,
      h('div', { class: 'pf-stats' },
        h('div', { class: 'pf-stat' }, h('b', null, s.clients.length), 'clients au portefeuille'),
        h('div', { class: 'pf-stat' }, h('b', null, venus), 'venus'),
        h('div', { class: 'pf-stat' }, h('b', null, prevus), 'prévus aujourd’hui'),
        h('span', { style: 'flex:1' }),
        h('button', { type: 'button', class: 'btn btn-p btn-sm', style: 'align-self:center',
          onClick: function () { self.setState({ etat: 'honoraires', impression: liste, msg: '', err: '' }); } },
          'Fiches honoraires à imprimer (' + liste.length + ')'),
        h('button', { type: 'button', class: 'btn btn-g btn-sm', style: 'align-self:center',
          onClick: function () { self.setState({ etat: 'honoraires', impression: [null], msg: '', err: '' }); } }, 'Fiche vierge')),
      lecture || this.collaborateur() ? null : h('div', { class: 'pf-filtres' },
        h('button', { type: 'button', class: 'btn btn-a btn-sm', onClick: function () { self.setState({ panneau: s.panneau === 'ajout' ? '' : 'ajout' }); } }, 'Ajouter un client'),
        h('label', { class: 'btn btn-g btn-sm' }, 'Importer le fichier de suivi (CSV)',
          h('input', { type: 'file', accept: '.csv,.tsv,.txt,text/csv', style: 'display:none', onChange: function (e) { self.importer(e); } })),
        h('button', { type: 'button', class: 'btn btn-g btn-sm', onClick: function () { self.setState({ panneau: s.panneau === 'tarifs' ? '' : 'tarifs' }); } }, 'Tarifs 2027'),
        h('button', { type: 'button', class: 'btn btn-g btn-sm', onClick: function () { self.exporter(); } }, 'Plan 2027 (CSV)')),
      s.panneau === 'ajout' ? h('form', { class: 'card pf-sec', onSubmit: function (e) { self.ajouter(e); } },
        h('h2', null, 'Client arrivé sans être dans la liste'),
        h('div', { class: 'pf-grille' },
          champ('Entreprise', s.ajout.raison_sociale, function (v) { self.setState({ ajout: Object.assign({}, s.ajout, { raison_sociale: v }) }); }),
          champ('Téléphone', s.ajout.telephone, function (v) { self.setState({ ajout: Object.assign({}, s.ajout, { telephone: v }) }); })),
        h('p', { class: 'muted', style: 'font-size:13px' }, 'Le client est ajouté et marqué « Venu ». Vérifiez d’abord qu’il n’est pas déjà dans la liste sous un autre nom.'),
        h('button', { type: 'submit', class: 'btn btn-p btn-sm', disabled: s.occupe }, 'Ajouter et compléter')) : null,
      s.panneau === 'tarifs' ? h('form', { class: 'card pf-sec', onSubmit: function (e) { self.enregistrerTarifs(e); } },
        h('h2', null, 'Prix mensuels 2027 des applications (FCFA HT)'),
        h('p', { class: 'muted', style: 'font-size:13px' }, 'Laisser vide tant que le prix n’est pas décidé : la fiche affichera « à compléter ».'),
        h('div', { class: 'pf-grille' }, s.tarifs.map(function (t) {
          return champ(t.libelle, s.prix[t.code] || '', function (v) { var p = Object.assign({}, s.prix); p[t.code] = v; self.setState({ prix: p }); }, { num: true });
        })),
        h('button', { type: 'submit', class: 'btn btn-p btn-sm', style: 'margin-top:12px', disabled: s.occupe }, 'Enregistrer les tarifs')) : null,
      h('div', { class: 'pf-filtres' },
        h('input', { class: 'in', type: 'search', placeholder: 'Rechercher une entreprise, un téléphone, un NCC…', value: s.q, 'aria-label': 'Rechercher',
          onInput: function (e) { self.setState({ q: e.target.value }); } }),
        h('select', { class: 'in', style: 'flex:0 0 auto;min-width:200px', value: s.collab, 'aria-label': 'Collaborateur',
          onChange: function (e) { self.setState({ collab: e.target.value }); } },
          [h('option', { value: '' }, 'Tous les collaborateurs')].concat(collabs.map(function (c) { return h('option', { value: c }, c); }))),
        filtres.map(function (f) {
          return h('button', { type: 'button', class: s.filtre === f[0] ? 'chip on' : 'chip', 'aria-pressed': s.filtre === f[0] ? 'true' : 'false',
            onClick: function () { self.setState({ filtre: f[0] }); } }, f[1]);
        })),
      h('div', { class: 'card', style: 'overflow-x:auto' },
        h('table', null,
          h('thead', null, h('tr', null, ['Venu', 'Entreprise', 'Collaborateur', 'Téléphone', 'Dossier', ''].map(function (t) {
            return h('th', { style: 'text-align:left;padding:10px 12px;background:#000;color:#fff;font-size:12px' }, t);
          }))),
          h('tbody', null, liste.length ? liste.map(function (c) {
            return h('tr', { key: c.id, class: c.venu ? 'venu' : '' },
              h('td', null, h('label', { class: 'venu-box' },
                h('input', { type: 'checkbox', checked: !!c.venu, disabled: lecture, onChange: function () { self.basculerVenu(c); },
                  'aria-label': 'Venu : ' + c.raison_sociale }), c.venu ? 'Oui, venu' : 'Pas encore')),
              h('td', null, h('a', { class: 'pf-nom', href: '#client/' + c.id, title: 'Ouvrir la page du client' }, c.raison_sociale),
                c.notes_appel ? h('span', { class: 'note' }, c.notes_appel) : null),
              h('td', null, c.collaborateur || h('span', { class: 'muted' }, 'à attribuer')),
              h('td', { style: 'white-space:nowrap' }, c.telephone || '—'),
              h('td', null,
                h('span', { class: c.a_chiffres ? 'bdg ok' : 'bdg ko' }, c.a_chiffres ? 'Chiffres saisis' : 'Chiffres à saisir'), ' ',
                h('span', { class: honConnus(c) ? 'bdg ok' : 'bdg ko' }, honConnus(c) ? 'Honoraires connus' : 'Honoraires à saisir')),
              h('td', { style: 'white-space:nowrap' },
                h('button', { type: 'button', class: 'btn btn-p btn-sm', onClick: function () { self.allerClient(c.id); } }, lecture ? 'Voir' : 'Compléter'), ' ',
                h('button', { type: 'button', class: 'btn btn-g btn-sm', onClick: function () { self.allerClient(c.id, 'zone-fh'); } }, 'Honoraires'), ' ',
                h('button', { type: 'button', class: 'btn btn-g btn-sm', onClick: function () { self.allerClient(c.id, 'zone-kpi'); } }, 'Check-up')));
          }) : h('tr', null, h('td', { colSpan: 6, class: 'muted' }, s.clients.length ? 'Aucun client ne correspond.' :
            'Portefeuille vide : importez le fichier de suivi (CSV) avec le bouton ci-dessus.'))))));
  };

  // ---------------------------------------------------------------- page unique du client
  function zone(id, titre, sous, contenu, cls) {
    return h('section', { id: id, class: 'card pf-sec pf-zone ' + (cls || '') },
      h('div', { class: 'pf-zone-t' }, h('h2', null, titre), sous ? h('span', { class: 'muted' }, sous) : null), contenu);
  }
  function montantEntree(valeur, onInput, disabled, attrs) {
    return h('span', { class: 'fhw-mt' }, h('input', Object.assign({ class: 'in', inputMode: 'numeric', value: valeur, disabled: disabled, placeholder: '0',
      onInput: function (e) { onInput(e.target.value); } }, attrs || {})), h('i', null, 'F'));
  }
  function totalBloc(label, sous, valeur, unite, or) {
    return h('div', { class: 'fhw-tot' + (or ? ' or' : '') }, h('div', null, h('b', null, label), h('small', null, sous)),
      h('span', { class: 'fhw-tot-v' }, valeur === null || valeur === undefined ? '—' : montantTxt(valeur), h('i', null, unite)));
  }

  function bascule(per, onChange, ro) {
    return h('span', { class: 'fhw-per', role: 'group', 'aria-label': 'Période' }, [['M', 'Par mois'], ['A', 'Par an']].map(function (p) {
      return h('button', { type: 'button', class: (per || 'M') === p[0] ? 'on' : '', title: p[1], 'aria-pressed': (per || 'M') === p[0] ? 'true' : 'false',
        disabled: ro, onClick: function () { onChange(p[0]); } }, p[0]);
    }));
  }

  App.prototype.renderHonorairesEnLigne = function () {
    var self = this, s = this.state, f = s.form, hn = f.hon, ro = this.lecture(), c = s.sel, comptes = c.comptes_apps || {};
    var calc = calcHon(hn, f.chiffres.ca, c.honoraires_mensuels);
    function ligne(m) {
      var v = Object.assign(ligneHon(), hn.missions[m.code]), lib;
      if (m.code === 'paie') lib = h('span', { class: 'fhw-lib' }, m.libelle, ' ',
        h('input', { class: 'in fhw-petit', inputMode: 'numeric', value: f.info.effectif, disabled: ro, 'aria-label': 'Nombre de salariés',
          onInput: function (e) { self.maj('info', 'effectif', e.target.value); } }), ' salariés');
      else if (m.code === 'autre') lib = h('span', { class: 'fhw-lib' }, h('input', { class: 'in', value: v.libelle, disabled: ro, placeholder: 'Autre mission (préciser)',
        maxLength: 80, onInput: function (e) { self.majHon('missions', m.code, 'libelle', e.target.value); } }));
      else lib = h('span', { class: 'fhw-lib' }, m.libelle);
      return h('label', { class: 'fhw-l' + (v.coche ? ' on' : ''), key: m.code },
        h('input', { type: 'checkbox', checked: v.coche, disabled: ro, onChange: function (e) { self.majHon('missions', m.code, 'coche', e.target.checked); } }), lib);
    }
    function colonne(col) {
      return h('div', { class: 'fhw-col' }, s.missions.filter(function (g) { return g.colonne === col; }).map(function (g) {
        var gv = Object.assign(ligneHon(), hn.groupes[g.code]);
        return h('div', { class: 'fhw-grp', key: g.code },
          h('div', { class: 'fhw-grp-t' }, h('h3', null, g.titre),
            h('span', { class: 'fhw-facult', title: 'Montant facultatif pour cette rubrique' },
              bascule(gv.periode, function (p) { self.majHon('groupes', g.code, 'periode', p); }, ro),
              montantEntree(gv.montant, function (x) { self.majHon('groupes', g.code, 'montant', x); }, ro,
                { 'aria-label': 'Montant facultatif ' + g.titre, placeholder: 'facultatif' }))),
          h('div', { class: 'fhw-missions' }, g.missions.map(ligne)));
      }));
    }
    var au = Object.assign(ligneHon(), hn.autre_app), ac = Object.assign(ligneHon(), hn.actuel);
    var caAuto = calc.source_ca === 'chiffres' ? 'repris des chiffres : ' + montantTxt(calc.ca) : 'chiffre d’affaires de l’année';
    var actuelAuto = calc.source_actuel === 'rubriques' ? 'somme des rubriques : ' + montantTxt(calc.actuel_mensuel) + ' / mois'
      : calc.source_actuel === 'portefeuille' ? 'déjà connu : ' + montantTxt(calc.actuel_mensuel) + ' / mois' : 'ce qu’il paie aujourd’hui';
    var base = calc.statut_2027 === 'SUR_DEVIS' ? 'Sur devis : chiffre d’affaires au-delà de 200 millions F'
      : calc.base_2027_annuel === null ? 'Saisissez le chiffre d’affaires pour calculer l’honoraire 2027'
      : '1 % du CA = ' + montantTxt(calc.base_2027_annuel) + ' F par an' + (calc.minimum_applique ? ' (minimum de 60 000 F appliqué)' : '')
        + ', soit ' + montantTxt(calc.base_2027_mensuel) + ' F par mois';
    return zone('zone-fh', 'Fiche honoraires', 'Montants HT en F CFA', [
      h('div', { class: 'fhw-band' }, h('span', { class: 'fh-n' }, '01'), h('b', null, 'Prestations actuelles du cabinet'),
        h('small', null, 'Cochez ce que fait le cabinet · montant par rubrique facultatif')),
      h('div', { class: 'fhw-cols' }, colonne('g'), colonne('d')),
      h('div', { class: 'pf-grille', style: 'margin:14px 0' },
        champ('Lien du portail client', hn.portail, function (v) { self.majHon('texte', 'portail', null, v); }, { disabled: ro, placeholder: 'https://' }),
        champ('Remarques (périodicité, retards, pièces manquantes)', hn.remarques, function (v) { self.majHon('texte', 'remarques', null, v); }, { disabled: ro, multi: true })),
      h('div', { class: 'fhw-saisie' }, h('b', null, 'Honoraire actuel (ce qu’il paie aujourd’hui)'),
        bascule(ac.periode, function (p) { self.majHon('actuel', null, 'periode', p); }, ro),
        montantEntree(ac.montant, function (x) { self.majHon('actuel', null, 'montant', x); }, ro, { 'aria-label': 'Honoraire actuel', placeholder: actuelAuto })),
      h('div', { class: 'fhw-tots' },
        totalBloc('Honoraire actuel mensuel', 'Ce qu’il paie aujourd’hui', calc.actuel_mensuel, 'F CFA / mois'),
        totalBloc('Honoraire actuel annuel', 'Mensuel x 12', calc.actuel_annuel, 'F CFA / an')),
      h('div', { class: 'fhw-band', style: 'margin-top:22px' }, h('span', { class: 'fh-n' }, '02'), h('b', null, 'Honoraire 2027 : 1 % du chiffre d’affaires + applications'),
        h('small', null, 'Clients du cabinet')),
      h('div', { class: 'fhw-saisie' }, h('b', null, 'Chiffre d’affaires de l’année'),
        h('input', { class: 'in fhw-exercice', value: hn.ca_exercice, disabled: ro, maxLength: 20, placeholder: '2025', 'aria-label': 'Année du chiffre d’affaires',
          onInput: function (e) { self.majHon('texte', 'ca_exercice', null, e.target.value); } }),
        montantEntree(hn.ca, function (x) { self.majHon('texte', 'ca', null, x); }, ro, { 'aria-label': 'Chiffre d’affaires de l’année', placeholder: caAuto })),
      h('p', { class: 'fhw-formule' + (calc.base_2027_annuel === null ? ' attente' : '') }, base),
      h('div', { class: 'fhw-apps' },
        h('div', { class: 'fhw-app fhw-report' }, h('span', { class: 'fh-pt' }), h('b', null, 'Honoraire de base 2027'),
          h('span', { class: 'fhw-desc' }, '1 % du chiffre d’affaires ÷ 12'), h('span', { class: 'fhw-val' }, montantTxt(calc.base_2027_mensuel) || '—', ' F')),
        Object.keys(s.apps).map(function (code) {
          var v = Object.assign(ligneHon(), hn.apps[code]);
          return h('div', { class: 'fhw-app' + (v.coche ? ' on' : ''), key: code },
            h('input', { type: 'checkbox', checked: v.coche, disabled: ro, 'aria-label': s.apps[code], onChange: function (e) { self.majHon('apps', code, 'coche', e.target.checked); } }),
            h('span', { class: 'pill ' + (PILLS[code] || '') }, s.apps[code]),
            h('span', { class: 'fhw-desc' }, s.descs[code] || '', comptes[code] ? h('span', { class: 'fh-ouvert' }, 'Compte déjà ouvert') : null),
            montantEntree(v.montant, function (x) { self.majHon('apps', code, 'montant', x); }, ro,
              { 'aria-label': 'Montant mensuel ' + s.apps[code], placeholder: num(s.prix[code]) !== null ? montantTxt(num(s.prix[code])) : '0' }));
        }),
        h('div', { class: 'fhw-app' + (au.coche ? ' on' : '') },
          h('input', { type: 'checkbox', checked: au.coche, disabled: ro, 'aria-label': 'Autre application', onChange: function (e) { self.majHon('autre_app', null, 'coche', e.target.checked); } }),
          h('input', { class: 'in fhw-autre', value: au.libelle, disabled: ro, maxLength: 80, placeholder: 'Autre application ou service',
            onInput: function (e) { self.majHon('autre_app', null, 'libelle', e.target.value); } }),
          h('span', { class: 'fhw-desc' }, 'Montant mensuel'),
          montantEntree(au.montant, function (x) { self.majHon('autre_app', null, 'montant', x); }, ro))),
      h('div', { class: 'fhw-tots' },
        totalBloc('Honoraire 2027 mensuel', '1 % du CA ÷ 12 + applications' + (calc.apps_mensuel ? ' (+' + montantTxt(calc.apps_mensuel) + ' F)' : ''), calc.h2027_mensuel, 'F CFA / mois', true),
        totalBloc('Honoraire 2027 annuel', '1 % du CA + applications x 12', calc.h2027_annuel, 'F CFA / an', true)),
      calc.ecart_mensuel !== null ? h('p', { class: 'fhw-formule' }, 'Écart avec aujourd’hui : ' + (calc.ecart_mensuel > 0 ? '+' : '') + montantTxt(calc.ecart_mensuel) + ' F par mois.') : null,
      h('div', { class: 'fhw-band', style: 'margin-top:22px' }, h('span', { class: 'fh-n' }, '03'), h('b', null, 'Perspective 2027 : adhésion CGA'),
        h('small', null, 'Tous les clients du cabinet adhèrent à un CGA')),
      h('p', { class: 'muted', style: 'font-size:13px;margin:0 0 10px' }, 'Saisissez la répartition du montant de l’adhésion, ligne par ligne, avec le montant en face.'),
      h('div', { class: 'fhw-cga' }, hn.cga.map(function (l, i) {
        return h('div', { class: 'fhw-cga-l', key: i },
          h('input', { class: 'in', value: l.libelle, disabled: ro, maxLength: 80, placeholder: 'Poste (adhésion, cotisation…)', 'aria-label': 'Poste CGA ' + (i + 1),
            onInput: function (e) { self.majHon('cga', i, 'libelle', e.target.value); } }),
          montantEntree(l.montant, function (x) { self.majHon('cga', i, 'montant', x); }, ro, { 'aria-label': 'Montant CGA ' + (i + 1) }));
      })),
      ro || hn.cga.length >= 8 ? null : h('button', { type: 'button', class: 'btn btn-g btn-sm', style: 'margin-top:8px', onClick: function () { self.majHon('cga', null, 'ajout'); } }, 'Ajouter une ligne'),
      h('div', { class: 'fhw-tots', style: 'margin-top:12px' }, totalBloc('Total adhésion CGA', 'Somme des lignes ci-dessus', calc.cga_total, 'F CFA', true), h('span')),
      h('div', { class: 'pf-grille', style: 'margin-top:14px' },
        champ('Rempli par', hn.rempli_par, function (v) { self.majHon('texte', 'rempli_par', null, v); }, { disabled: ro }))]);
  };

  // Emplacement réservé à l'analyse de la balance / du grand livre.
  // Un script chargé avant celui-ci peut déclarer :
  //   window.JPO_SECTIONS = window.JPO_SECTIONS || {};
  //   window.JPO_SECTIONS['analyse-balance'] = { render: function (h, ctx) { return h('div', null, …); } };
  // ctx : { client, form, lecture, api, maj(groupe, cle, valeur), recharger() }.
  App.prototype.renderAnalyse = function () {
    var self = this, s = this.state, c = s.sel, sections = window.JPO_SECTIONS || {}, mod = sections['analyse-balance'], contenu = null;
    if (mod && typeof mod.render === 'function') {
      try {
        contenu = mod.render(h, { client: c, form: s.form, lecture: this.lecture(), api: A,
          maj: function (groupe, cle, v) { self.maj(groupe, cle, v); }, recharger: function () { self.ouvrir(c.id, 'analyse-balance'); } });
      } catch (e) { contenu = h('div', { class: 'pf-erreur' }, 'L’analyse de la balance n’a pas pu s’afficher : ' + ((e && e.message) || e)); }
    }
    var routes = h('div', { class: 'pf-routes no-print' },
      h('div', { class: 'pf-route' }, h('b', null, 'Route standard : Check-up 360'),
        h('p', null, 'Le client dépose ses documents au stand ou en ligne ; l’analyse et le rapport sont suivis dans l’espace conseiller.'),
        h('span', { class: 'pf-route-liens' }, h('a', { class: 'btn btn-g btn-sm', href: 'index.html' }, 'Nouveau dépôt au stand'),
          h('a', { class: 'btn btn-g btn-sm', href: 'conseiller.html' }, 'Ouvrir les diagnostics'))),
      h('div', { class: 'pf-route on' }, h('b', null, 'Parcours JPO : analyse préalable'),
        h('p', null, 'Ici, sur la fiche du client : balance, grand livre, ventes, achats, charges ou montants saisis, puis fiche honoraires et fiche de description.')));
    return zone('analyse-balance', 'Analyse préalable', 'Deux routes possibles pour l’analyse du client', [routes,
      contenu || h('div', { class: 'pf-attente' }, 'Cet espace accueillera l’analyse préalable : chiffre d’affaires, charges, CA FNE, impôts payés, '
        + 'déclaré et non déclaré, risques et plan d’action pas à pas.')], 'zone-analyse');
  };

  function articleKpi(c) {
    var k = c.kpi, o = c.offre_2027;
    var verdict = k.verdict ? VERDICT[k.verdict] : 'Chiffres à saisir';
    var tuiles = [
      ['Chiffre d’affaires', fmt(k.ca)],
      ['Résultat' + (k.resultat_estime ? ' (estimé)' : ''), fmt(k.resultat)],
      ['Marge nette', pct(k.marge_pct)],
      k.marge_propre !== null ? ['Marge propre (CA moins prestataires)', fmt(k.marge_propre) + ' · ' + pct(k.marge_propre_pct)] : ['Trésorerie', fmt(k.tresorerie)],
      ['TVA à reverser' + (k.tva_a_jour ? ' · déclarations à jour : ' + k.tva_a_jour : ''), fmt(k.tva_a_payer)],
      ['Écart CA déclaré / CA FNE', k.ecart_fne === null ? '—' : fmt(k.ecart_fne) + ' · ' + pct(k.ecart_fne_pct)]];
    if (k.delai_clients_j !== null) tuiles.push(['Délai moyen de paiement des clients', k.delai_clients_j + ' jours']);
    if (k.marge_propre !== null) tuiles.push(['Trésorerie', fmt(k.tresorerie)]);
    return h('article', { class: 'kpi' },
      h('p', { class: 'micro' }, 'DC Knowing · Check-up 360 · JPO 2026'),
      h('h1', null, c.raison_sociale),
      h('p', { class: 'muted', style: 'margin:4px 0 0;font-size:13px' }, [k.exercice ? 'Exercice ' + k.exercice : null, c.ncc ? 'NCC ' + c.ncc : null, c.collaborateur ? 'Collaborateur : ' + c.collaborateur : null].filter(Boolean).join(' · ')),
      h('div', { class: 'verdict v-' + (k.verdict || 'inconnu') }, verdict,
        k.reste_pour_100 !== null ? h('span', { style: 'display:block;font-size:14px;font-weight:600;margin-top:4px' }, 'Pour 100 F vendus, il vous reste ' + k.reste_pour_100 + ' F.') : null),
      h('h2', null, 'Vos chiffres clés'),
      h('div', { class: 'tuiles' }, tuiles.map(function (t) { return h('div', { class: 'tuile' }, t[0], h('b', null, t[1])); })),
      h('h2', null, 'Où est parti l’argent'),
      k.depenses.length ? h('table', null, h('tbody', null, k.depenses.map(function (d) {
        return h('tr', null, h('td', null, d.poste), h('td', { class: 'n' }, fmt(d.montant)), h('td', { class: 'n' }, pct(d.pct_ca) + ' du CA'));
      }))) : h('p', { class: 'muted' }, 'Dépenses à saisir.'),
      k.meilleure_vente ? h('p', { style: 'font-size:14px;margin:8px 0 0' }, h('b', null, 'Ce qui rapporte le plus : '), k.meilleure_vente) : null,
      h('h2', null, 'Nos conseils'),
      h('ol', null, k.conseils.map(function (x) { return h('li', null, x); })),
      h('h2', null, 'Votre offre 2027'),
      h('table', null, h('tbody', null,
        h('tr', null, h('td', null, 'Ce que le cabinet fait aujourd’hui'), h('td', { class: 'n' }, o.prestations.length ? o.prestations.join(', ') : 'à compléter')),
        h('tr', null, h('td', null, 'Honoraires actuels par mois'), h('td', { class: 'n' }, o.honoraires_actuels === null ? 'à compléter' : fmt(o.honoraires_actuels))),
        h('tr', null, h('td', null, 'Honoraires de base 2027'), h('td', { class: 'n' }, o.honoraires_base_2027 === null ? 'à compléter' : fmt(o.honoraires_base_2027))),
        o.lignes.map(function (l) { return h('tr', null, h('td', null, l.nom), h('td', { class: 'n' }, l.prix_mensuel === null ? 'à compléter' : fmt(l.prix_mensuel))); }),
        h('tr', { class: 'total' }, h('td', null, 'Total 2027 par mois'), h('td', { class: 'n' }, o.total_2027 === null ? 'à compléter' : fmt(o.total_2027))),
        o.ecart !== null ? h('tr', null, h('td', null, 'Écart avec aujourd’hui'), h('td', { class: 'n' }, (o.ecart > 0 ? '+' : '') + fmt(o.ecart))) : null)),
      h('p', { class: 'muted', style: 'font-size:12px;margin-top:10px' }, 'Les applications sont reliées entre elles mais indépendantes : vous ne prenez que ce dont vous avez besoin.'
        + (o.a_completer.length ? ' Montants à confirmer par écrit : ' + o.a_completer.join(', ') + '.' : '')));
  }

  App.prototype.renderClient = function () {
    var self = this, s = this.state, f = s.form, c = s.sel, ro = this.lecture();
    var reco = {};
    (c.offre_2027.recommandations || []).forEach(function (r) { reco[r.code] = r; });
    var nav = [['zone-infos', 'Client'], ['zone-fh', 'Honoraires'], ['zone-chiffres', 'Chiffres'], ['analyse-balance', 'Analyse'],
      ['zone-entretien', 'Entretien'], ['zone-kpi', 'Check-up']];
    return h('div', { class: 'pf-client' + (s.imprime ? ' imprime-' + s.imprime : '') },
      h('div', { class: 'pf-top no-print' },
        h('button', { type: 'button', class: 'btn btn-g btn-sm', onClick: function () { self.allerListe(); } }, '← Portefeuille'),
        h('h1', null, c.raison_sociale, c.numero ? h('span', { class: 'pf-numero' }, 'N° ' + c.numero) : null),
        h('span', { class: c.venu ? 'bdg ok' : 'bdg ko' }, c.venu ? 'Venu à la JPO' : 'Pas encore venu')),
      h('nav', { class: 'pf-ancres no-print', 'aria-label': 'Sections de la fiche' }, nav.map(function (n) {
        return h('button', { type: 'button', class: 'chip', onClick: function () { defiler(n[0]); } }, n[1]);
      })),
      this.messages(),
      zone('zone-infos', 'Le client', null, [
        h('div', { class: 'pf-grille' }, INFOS.map(function (x) {
          return champ(x[1], f.info[x[0]], function (v) { self.maj('info', x[0], v); }, { disabled: ro, num: x[2] === 'n', placeholder: x[2] === 'date' ? '2026-12-17' : '' });
        }).concat([champ('Interlocuteur (nom, fonction)', f.hon.interlocuteur, function (v) { self.majHon('texte', 'interlocuteur', null, v); }, { disabled: ro })])),
        h('div', { style: 'margin-top:14px' }, champ('Suivi d’appel', f.notes_appel, function (v) { self.maj(null, 'notes_appel', v); }, { disabled: ro }))]),
      this.renderHonorairesEnLigne(),
      zone('zone-chiffres', 'Les chiffres du dernier exercice', 'Pour le check-up : montants en F CFA',
        h('div', { class: 'pf-grille' },
          champ('Exercice', f.chiffres.exercice, function (v) { self.maj('chiffres', 'exercice', v); }, { disabled: ro, placeholder: '2025' }),
          CHIFFRES.map(function (x) { return champ(x[1], f.chiffres[x[0]], function (v) { self.maj('chiffres', x[0], v); }, { num: true, disabled: ro }); }),
          choix('Déclarations de TVA à jour ?', f.chiffres.tva_a_jour, [['', '—'], ['oui', 'Oui'], ['non', 'Non'], ['inconnu', 'Je ne sais pas']], function (v) { self.maj('chiffres', 'tva_a_jour', v); }, ro),
          champ('Ce qui rapporte le plus (produit, client, service)', f.chiffres.meilleure_vente, function (v) { self.maj('chiffres', 'meilleure_vente', v); }, { disabled: ro }))),
      this.renderAnalyse(),
      zone('zone-entretien', 'L’entretien', null, [
        h('div', { class: 'pf-grille' }, choix('Note de la collaboration (1 à 5)', f.entretien.note_collaboration,
          [['', '—'], ['5', '5 : très satisfait'], ['4', '4'], ['3', '3'], ['2', '2'], ['1', '1 : pas satisfait']], function (v) { self.maj('entretien', 'note_collaboration', v); }, ro)),
        h('div', { class: 'pf-grille', style: 'margin-top:14px' }, ENTRETIEN.map(function (x) {
          return champ(x[1], f.entretien[x[0]], function (v) { self.maj('entretien', x[0], v); }, { multi: true, disabled: ro });
        })),
        h('h3', { class: 'pf-sous-t' }, 'Applications recommandées par le check-up'),
        h('div', { class: 'pf-cases' }, Object.keys(s.apps).map(function (code) {
          var r = reco[code] || {};
          return h('span', { class: 'chip', title: r.raison || '' }, s.apps[code], ' · ', r.statut === 'recommande' ? 'recommandé' : 'optionnel');
        }))]),
      zone('zone-kpi', 'Check-up du client', 'Mis à jour à chaque enregistrement', articleKpi(c), 'zone-kpi'),
      h('div', { class: 'pf-barre no-print' },
        ro ? null : h('button', { type: 'button', class: 'btn btn-p', disabled: s.occupe, onClick: function () { self.enregistrer(); } }, s.occupe ? 'Enregistrement…' : 'Enregistrer'),
        h('button', { type: 'button', class: 'btn btn-a', disabled: s.occupe, onClick: function () { self.enregistrer(function (x) { self.imprimerFiche(x); }); } },
          ro ? 'Imprimer la fiche honoraires' : 'Enregistrer et imprimer la fiche honoraires'),
        h('button', { type: 'button', class: 'btn btn-g', disabled: s.occupe || s.modifie, title: s.modifie ? 'Enregistrez d’abord' : '', onClick: function () { self.imprimerKpi(); } }, 'Imprimer le check-up'),
        ro ? null : h('button', { type: 'button', class: 'btn btn-g', disabled: s.occupe, onClick: function () { self.basculerVenu(c); self.setState({ sel: Object.assign({}, c, { venu: !c.venu }) }); } },
          c.venu ? 'Annuler « Venu »' : 'Marquer « Venu »'),
        this.collaborateur() ? h('button', { type: 'button', class: 'btn btn-a', disabled: s.occupe, onClick: function () { self.terminerSuivante(); } }, 'Terminé, entreprise suivante') : null,
        this.collaborateur() ? h('a', { class: 'btn btn-g', href: 'espace-collaborateur.html' }, 'Mon espace') : null,
        s.modifie && !ro ? h('span', { class: 'pf-modifie' }, 'Modifications non enregistrées') : null));
  };

  // ---------------------------------------------------------------- fiche honoraires A4 (imprimée, vierge ou remplie)
  function fhMontant(unite, valeur) { return h('span', { class: 'fh-mt' }, valeur ? h('em', null, valeur) : null, h('i', null, unite || 'F CFA')); }
  function fhPeriode(p) {
    return h('span', { class: 'fh-per' }, h('span', { class: 'fh-mini' + (p === 'M' ? ' on' : '') }), 'M', h('span', { class: 'fh-mini' + (p === 'A' ? ' on' : '') }), 'A');
  }
  function fhColonne(groupes, hn, effectif) {
    return h('div', { class: 'fh-col' }, groupes.map(function (g) {
      var gv = hn.groupes[g.code] || ligneHon(), gm = entier(gv.montant);
      return h('div', { class: 'fh-grp' },
        h('div', { class: 'fh-grp-t' }, h('h3', null, g.titre),
          fhPeriode(gm !== null ? (gv.periode || 'M') : ''), fhMontant('F', gm !== null ? montantTxt(gm) : '')),
        h('div', { class: 'fh-ms' }, g.missions.map(function (m) {
          var v = hn.missions[m.code] || ligneHon(), lib = m.libelle;
          if (m.code === 'paie') lib += ' (' + (effectif ? effectif : '____') + ' salariés)';
          if (m.code === 'autre') lib = 'Autre : ' + (v.libelle || '____________');
          return h('div', { class: 'fh-l' }, h('span', { class: 'fh-case' + (v.coche ? ' on' : '') }), h('span', { class: 'fh-lib' }, lib));
        })));
    }));
  }
  function fhTotal(label, sous, unite, valeur, or) {
    return h('div', { class: 'fh-tot' + (or ? ' or' : '') }, h('div', null, h('b', null, label), h('small', null, sous)),
      h('span', { class: 'fh-tot-v' }, valeur ? h('em', null, valeur) : null, h('i', null, unite)));
  }
  function fhDate(d) { return d && d.length === 10 ? d.slice(8, 10) + '/' + d.slice(5, 7) + '/' + d.slice(0, 4) : ''; }

  function ficheHonoraires(c, s, rang, nb) {
    c = c || {};
    var comptes = c.comptes_apps || {}, hn = honDe(c), missions = s.missions || MISSIONS_DEFAUT;
    var calc = calcHon(hn, c.chiffres && c.chiffres.ca, c.honoraires_mensuels);
    var infos = [['Téléphone', c.telephone], ['Collaborateur', c.collaborateur], ['Interlocuteur', hn.interlocuteur], ['NCC', c.ncc], ['Date', fhDate(c.jour_prevu)]];
    var au = hn.autre_app, surDevis = calc.statut_2027 === 'SUR_DEVIS';
    var cga = hn.cga.slice(0, 8);
    while (cga.length < 6 || cga.length % 2) cga.push({ libelle: '', montant: '' });
    return h('article', { class: 'fh' },
      h('header', { class: 'fh-tete' },
        h('img', { src: 'assets/img/logo-dc-knowing.png', alt: 'DC Knowing' }),
        h('div', { class: 'fh-qr' },
          h('figure', null, h('img', { src: 'assets/img/qr-portail-dck.svg', alt: 'Code QR du portail du cabinet' }), h('figcaption', null, 'Portail du cabinet')),
          h('figure', null, h('img', { src: 'assets/img/qr-jpo-checkup.svg', alt: 'Code QR du site de la JPO' }), h('figcaption', null, 'Site de la JPO'))),
        h('div', null, h('p', { class: 'fh-micro' }, 'Journées Portes Ouvertes · 16 - 18 décembre 2026'), h('h1', null, 'Fiche honoraires'),
          h('p', { class: 'fh-sous' }, 'Aujourd’hui avec DC Knowing · Perspective 2027 avec la Suite Flow et le CGA'))),
      h('section', { class: 'fh-client' },
        h('div', { class: 'fh-num' }, h('small', null, 'N°'), h('b', null, txt(c.numero))),
        h('div', { class: 'fh-id' },
          h('div', { class: 'fh-rs' }, h('small', null, 'Client'), h('b', null, c.raison_sociale || '\u00a0'),
            h('span', { class: 'fh-venu' }, h('span', { class: 'fh-case' + (c.venu ? ' on' : '') }), 'Venu à la JPO')),
          h('div', { class: 'fh-infos' }, infos.map(function (x) { return h('div', null, h('small', null, x[0]), h('span', null, txt(x[1]) || '\u00a0')); })))),
      h('div', { class: 'fh-band' }, h('span', { class: 'fh-n' }, '01'), h('b', null, 'Prestations actuelles du cabinet'),
        h('small', null, 'Cochez ce que DC Knowing fait · montant par rubrique facultatif (M = mois, A = an)')),
      h('div', { class: 'fh-cols' },
        fhColonne(missions.filter(function (g) { return g.colonne === 'g'; }), hn, c.effectif),
        fhColonne(missions.filter(function (g) { return g.colonne === 'd'; }), hn, c.effectif)),
      h('div', { class: 'fh-portail' }, h('small', null, 'Lien du portail client'),
        h('span', { class: hn.portail || hn.remarques ? 'rempli' : '' }, [hn.portail, hn.remarques].filter(Boolean).join(' · ') || 'Remarques : périodicité, retards, pièces manquantes…')),
      h('div', { class: 'fh-tots' },
        fhTotal('Honoraire actuel mensuel', 'Ce qu’il paie aujourd’hui', 'F CFA / mois', montantTxt(calc.actuel_mensuel)),
        fhTotal('Honoraire actuel annuel', 'Mensuel x 12', 'F CFA / an', montantTxt(calc.actuel_annuel))),
      h('div', { class: 'fh-band' }, h('span', { class: 'fh-n' }, '02'), h('b', null, 'Honoraire 2027 : 1 % du CA + applications'),
        h('small', null, 'Clients du cabinet · applications Flow retenues, montant mensuel HT')),
      h('div', { class: 'fh-ca' },
        h('div', { class: 'fh-ca-c' }, h('small', null, 'Chiffre d’affaires de l’année ' + (hn.ca_exercice || '______')), fhMontant('F CFA', montantTxt(calc.ca))),
        h('span', { class: 'fh-op' }, 'x 1 %'),
        h('div', { class: 'fh-ca-c' }, h('small', null, '1 % du CA par an (min. 60 000 F)'), fhMontant('F CFA / an', surDevis ? 'Sur devis' : montantTxt(calc.base_2027_annuel))),
        h('span', { class: 'fh-op' }, '÷ 12'),
        h('div', { class: 'fh-ca-c' }, h('small', null, 'Honoraire de base mensuel'), fhMontant('F CFA / mois', surDevis ? 'Sur devis' : montantTxt(calc.base_2027_mensuel)))),
      h('div', { class: 'fh-apps' },
        Object.keys(s.apps).map(function (code) {
          var v = hn.apps[code] || ligneHon(), mt = entier(v.montant);
          return h('div', { class: 'fh-app' }, h('span', { class: 'fh-case' + (v.coche ? ' on' : '') }), h('span', { class: 'pill ' + (PILLS[code] || '') }, s.apps[code]),
            h('span', { class: 'fh-desc' }, (s.descs || DESC_DEFAUT)[code] || ''), comptes[code] ? h('span', { class: 'fh-ouvert' }, 'Compte déjà ouvert') : null,
            fhMontant('F CFA / mois', v.coche && mt !== null ? montantTxt(mt) : ''));
        }),
        h('div', { class: 'fh-app' }, h('span', { class: 'fh-case' + (au.coche ? ' on' : '') }), h('b', null, 'Autre : ' + (au.libelle || '____________________')),
          h('span', { class: 'fh-desc' }, 'Application ou service complémentaire'), fhMontant('F CFA / mois', au.coche && entier(au.montant) !== null ? montantTxt(entier(au.montant)) : ''))),
      h('div', { class: 'fh-tots' },
        fhTotal('Honoraire 2027 mensuel', '1 % du CA ÷ 12 + applications', 'F CFA / mois', montantTxt(calc.h2027_mensuel), true),
        fhTotal('Honoraire 2027 annuel', '1 % du CA + applications x 12', 'F CFA / an', montantTxt(calc.h2027_annuel), true)),
      h('div', { class: 'fh-band' }, h('span', { class: 'fh-n' }, '03'), h('b', null, 'Perspective 2027 : adhésion CGA'),
        h('small', null, 'Tous les clients du cabinet adhèrent à un CGA · répartition du montant')),
      h('div', { class: 'fh-cga' },
        h('div', { class: 'fh-cga-l' }, cga.map(function (l) {
          var m = entier(l.montant);
          return h('div', { class: 'fh-cga-r' }, h('span', { class: 'fh-lib' + (l.libelle ? '' : ' vide') }, l.libelle || '\u00a0'), fhMontant('F CFA', m !== null ? montantTxt(m) : ''));
        })),
        fhTotal('Total CGA', 'Somme des lignes', 'F CFA', montantTxt(calc.cga_total), true)),
      h('footer', { class: 'fh-pied' }, h('span', null, hn.rempli_par ? 'Rempli par : ' + hn.rempli_par : 'Rempli par : ______________________   le ____ / ____ / 2026'),
        h('span', null, 'DC Knowing · Document interne · Montants HT en F CFA' + (nb > 1 ? ' · Fiche ' + rang + ' / ' + nb : ''))));
  }

  App.prototype.renderHonoraires = function () {
    var self = this, s = this.state, liste = s.impression || [null];
    return h('div', null,
      h('div', { class: 'pf-top no-print' },
        h('button', { type: 'button', class: 'btn btn-g btn-sm', onClick: function () {
          if (s.retour && s.sel) self.setState({ etat: 'client', impression: null, retour: null }); else self.setState({ etat: 'liste', impression: null });
        } }, s.retour ? '← Page du client' : '← Liste'),
        h('h1', null, liste[0] ? (liste.length > 1 ? 'Fiches honoraires · ' + liste.length + ' clients' : 'Fiche honoraires · ' + liste[0].raison_sociale) : 'Fiche honoraires vierge'),
        h('button', { type: 'button', class: 'btn btn-p btn-sm', onClick: function () { window.print(); } }, 'Imprimer / PDF')),
      h('p', { class: 'pf-info no-print' }, 'Une page A4 par client. À l’impression, choisissez A4, marges par défaut et cochez « Graphiques d’arrière-plan » pour garder les couleurs.'),
      h('div', { class: 'fh-pile' }, liste.map(function (c, i) { return ficheHonoraires(c, s, i + 1, liste.length); })));
  };

  // ---------------------------------------------------------------- en-tête JPO et aiguillage
  function entete(s) {
    return h('header', { class: 'pf-entete no-print' },
      h('a', { href: '#', class: 'pf-logo', 'aria-label': 'Parcours JPO' },
        h('img', { src: 'assets/img/logo-dc-knowing.png', alt: 'DC-KNOWING — The bespoke partner', style: 'height:34px;width:auto;display:block' }),
        h('span', { 'aria-hidden': 'true', style: 'width:1px;height:40px;background:#E0E0E0' }),
        h('span', { class: 'lockup' },
          h('span', { class: 'script', style: 'font-size:28px;margin-bottom:-10px;position:relative;z-index:1' }, 'Journées'),
          h('span', { class: 'wm', style: 'font-size:15px' }, 'PORTES OUVERTES'),
          h('svg', { viewBox: '0 0 300 44', 'aria-hidden': 'true', style: 'width:92px;height:auto;display:block;margin-top:2px' },
            h('path', { d: 'M8 13 C 90 4, 210 2, 294 6 C 297 8, 293 10, 288 10 C 200 11, 100 16, 10 20 C 4 20, 2 15, 8 13 Z', fill: '#000000' }),
            h('path', { d: 'M64 38 C 120 27, 190 21, 252 18 C 257 18, 257 21, 252 22 C 190 27, 128 34, 68 42 C 60 43, 58 40, 64 38 Z', fill: '#000000' })))),
      // Deux routes : « Parcours JPO » (nouvelle logique, cette page) et la route standard de l'espace conseiller.
      // Collaborateur : seulement son espace et ses entreprises. Super admin : onglet « Collaborateurs » en plus.
      s && s.role === 'collaborateur' ? h('nav', { class: 'pf-onglets', 'aria-label': 'Espace collaborateur' },
        h('a', { class: 'tab', href: 'espace-collaborateur.html' }, 'Mon espace'),
        h('a', { class: 'tab on', href: '#', 'aria-current': 'page' }, 'Mes entreprises')) :
      h('nav', { class: 'pf-onglets', 'aria-label': 'Espace conseiller' },
        h('a', { class: 'tab on', href: '#', 'aria-current': 'page' }, 'Parcours JPO ', h('span', { class: 'pf-nouv' }, 'nouvelle logique')),
        s && s.superAdmin ? h('a', { class: 'tab', href: 'collaborateurs.html' }, 'Collaborateurs') : null,
        h('a', { class: 'tab', href: 'conseiller.html', title: 'Route standard : dépôts Check-up 360, rapports, chartes d’honoraires' }, 'Route standard : Diagnostics'),
        h('a', { class: 'tab', href: 'conseiller.html' }, 'Satisfaction')));
  }

  App.prototype.render = function () {
    var self = this, s = this.state, corps;
    if (s.etat === 'chargement') corps = h('div', null,
      s.err ? null : h('p', { class: 'muted' }, 'Chargement du portefeuille…'),
      this.messages(),
      s.err ? h('div', { class: 'pf-top' },
        h('button', { type: 'button', class: 'btn btn-p btn-sm', onClick: function () { self.setState({ err: '' }); self.charger(); } }, 'Réessayer'),
        h('button', { type: 'button', class: 'btn btn-g btn-sm', onClick: function () { self.setState({ etat: 'honoraires', impression: [null], err: '' }); } }, 'Fiche honoraires vierge')) : null);
    else if (s.etat === 'connexion') corps = h('div', { class: 'card pf-sec', style: 'max-width:520px;margin:40px auto' },
      h('h2', null, 'Connexion requise'), h('p', null, 'Connectez-vous à l’espace conseiller, puis revenez sur cette page.'),
      h('a', { class: 'btn btn-p', href: 'conseiller.html' }, 'Se connecter'), ' ',
      h('a', { class: 'btn btn-g', href: 'espace-collaborateur.html' }, 'Espace collaborateur'));
    else if (s.etat === 'client' && s.sel && s.form) corps = this.renderClient();
    else if (s.etat === 'honoraires') corps = this.renderHonoraires();
    else corps = h('div', null,
      h('div', { class: 'pf-top' }, h('h1', null, 'Parcours JPO : portefeuille clients'),
        h('span', { class: 'muted', style: 'font-size:13px' }, 'Cliquez sur le nom d’un client pour ouvrir sa page complète.')),
      this.messages(), this.renderListe());
    return h('div', null, s.etat === 'honoraires' ? null : entete(s), h('main', { class: 'pf' }, corps));
  };

  P.render(h(App), document.getElementById('app'));
})();
