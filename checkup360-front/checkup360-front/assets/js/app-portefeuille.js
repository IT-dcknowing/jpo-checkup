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


  // Fiche honoraires à imprimer : missions actuelles du cabinet (à cocher, montant à la main) puis applications Flow 2027.
  var FH_GAUCHE = [
    ['Comptabilité et assistance', ['Tenue de la comptabilité', 'Assistance comptable, révision',
      'Situations intermédiaires', 'Portail client (accès en ligne)']],
    ['États financiers (bilan annuel)', ['Bilan SYSCOHADA (actif, passif)', 'Compte de résultat', 'Tableau des flux de trésorerie (TFT)',
      'Notes annexes', 'DSF et dépôt des états financiers', 'Visa de l’expert-comptable']],
    ['Juridique', ['Secrétariat juridique (AGO annuelle)', 'Modifications statutaires', 'Création d’entreprise, formalités']]];
  var FH_DROITE = [
    ['Déclarations fiscales', ['TVA', 'ITS (impôt sur les salaires)', 'Retenues à la source', 'AIRSI',
      'Acomptes d’impôt BIC / IS', 'Patente', 'Impôt foncier', 'TEE, impôt synthétique']],
    ['Social et ressources humaines', ['Bulletins de paie (____ salariés)', 'Déclarations CNPS', 'FDFP (apprentissage, formation)',
      'DISA (salaires de l’année)', 'Gestion RH (contrats, congés)']],
    ['Conseil et accompagnement', ['Assistance aux contrôles fiscaux', 'Conseil fiscal et de gestion', 'Autre : ______________________']]];
  var FH_APPS = [['comptaflow', 'Comptabilité à jour en ligne, états et accès client.'], ['sellflow', 'Ventes, achats, stock et factures normalisées DGI (FNE).'],
    ['rhflow', 'Paie automatique, déclarations sociales (CNPS, ITS).'], ['legalflow', 'Vie juridique : statuts, assemblées, registres.'],
    ['taskflow', 'Suivi des demandes et des tâches avec le cabinet.']];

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

  function formDe(c) {
    var f = { info: {}, chiffres: {}, entretien: {}, prestations: (c.prestations || []).slice(), apps: c.offre_2027 ? c.offre_2027.choisies.slice() : [],
      appsTouchees: !!(c.offre && c.offre.apps), honoraires_mensuels: txt(c.honoraires_mensuels), honoraires_2027: txt(c.honoraires_2027),
      notes_appel: txt(c.notes_appel) };
    INFOS.forEach(function (x) { f.info[x[0]] = txt(c[x[0]]); });
    var ch = c.chiffres || {};
    CHIFFRES.forEach(function (x) { f.chiffres[x[0]] = txt(ch[x[0]]); });
    f.chiffres.exercice = txt(ch.exercice); f.chiffres.meilleure_vente = txt(ch.meilleure_vente); f.chiffres.tva_a_jour = txt(ch.tva_a_jour);
    var en = c.entretien || {};
    ENTRETIEN.forEach(function (x) { f.entretien[x[0]] = txt(en[x[0]]); });
    f.entretien.note_collaboration = txt(en.note_collaboration);
    return f;
  }

  function corpsDe(f) {
    var b = {};
    INFOS.forEach(function (x) { var v = f.info[x[0]].trim(); b[x[0]] = x[2] === 'n' ? num(v) : (v || null); });
    b.notes_appel = f.notes_appel.trim() || null;
    b.prestations = f.prestations;
    b.honoraires_mensuels = num(f.honoraires_mensuels);
    b.honoraires_2027 = num(f.honoraires_2027);
    var ch = {};
    CHIFFRES.forEach(function (x) { var v = num(f.chiffres[x[0]]); if (v !== null) ch[x[0]] = v; });
    ['exercice', 'meilleure_vente', 'tva_a_jour'].forEach(function (k) { if (f.chiffres[k].trim()) ch[k] = f.chiffres[k].trim(); });
    b.chiffres = ch;
    var en = {};
    ENTRETIEN.forEach(function (x) { if (f.entretien[x[0]].trim()) en[x[0]] = f.entretien[x[0]].trim(); });
    if (f.entretien.note_collaboration) en.note_collaboration = f.entretien.note_collaboration;
    b.entretien = en;
    if (f.appsTouchees) b.offre = { apps: f.apps };
    return b;
  }

  function App() {
    P.Component.call(this);
    this.state = { etat: 'chargement', clients: [], tarifs: [], apps: {}, prestations: [], role: 'conseiller', q: '', collab: '', filtre: 'tous',
      sel: null, form: null, occupe: false, msg: '', err: '', panneau: '', ajout: { raison_sociale: '', telephone: '' }, prix: {} };
  }
  App.prototype = Object.create(P.Component.prototype);
  App.prototype.constructor = App;

  App.prototype.componentDidMount = function () { this.charger(); };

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
      self.setState({ clients: d.clients, tarifs: d.tarifs, apps: d.applications, prestations: d.prestations, role: d.role, prix: prix,
        etat: self.state.etat === 'chargement' || self.state.etat === 'connexion' ? 'liste' : self.state.etat });
    }).catch(function (e) { self.echec(e); });
  };

  App.prototype.lecture = function () { return this.state.role !== 'conseiller'; };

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

  App.prototype.ouvrir = function (id, etat) {
    var self = this;
    this.setState({ occupe: true, msg: '', err: '' });
    A.client(id).then(function (c) {
      self.setState({ sel: c, form: formDe(c), etat: etat || 'fiche', occupe: false });
      window.scrollTo(0, 0);
    }).catch(function (e) { self.echec(e); });
  };

  App.prototype.enregistrer = function (suite) {
    var self = this, s = this.state;
    if (this.lecture()) { if (suite) this.setState({ etat: suite }); return; }
    this.setState({ occupe: true, msg: '', err: '' });
    A.majClient(s.sel.id, corpsDe(s.form)).then(function (c) {
      self.setState({ sel: c, form: formDe(c), occupe: false, msg: 'Fiche enregistrée.', etat: suite || s.etat });
      if (suite) window.scrollTo(0, 0);
      self.charger();
    }).catch(function (e) { self.echec(e); });
  };

  App.prototype.maj = function (groupe, cle, valeur) {
    var f = Object.assign({}, this.state.form);
    if (groupe) { f[groupe] = Object.assign({}, f[groupe]); f[groupe][cle] = valeur; } else f[cle] = valeur;
    this.setState({ form: f });
  };

  App.prototype.basculerListe = function (cle, valeur) {
    var f = Object.assign({}, this.state.form), l = f[cle].slice(), i = l.indexOf(valeur);
    if (i >= 0) l.splice(i, 1); else l.push(valeur);
    f[cle] = l;
    if (cle === 'apps') f.appsTouchees = true;
    this.setState({ form: f });
  };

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
      lecture ? null : h('div', { class: 'pf-filtres' },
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
              h('td', null, h('b', null, c.raison_sociale), c.notes_appel ? h('span', { class: 'note' }, c.notes_appel) : null),
              h('td', null, c.collaborateur || h('span', { class: 'muted' }, 'à attribuer')),
              h('td', { style: 'white-space:nowrap' }, c.telephone || '—'),
              h('td', null,
                h('span', { class: c.a_chiffres ? 'bdg ok' : 'bdg ko' }, c.a_chiffres ? 'Chiffres saisis' : 'Chiffres à saisir'), ' ',
                h('span', { class: c.honoraires_mensuels !== null && c.honoraires_mensuels !== undefined ? 'bdg ok' : 'bdg ko' },
                  c.honoraires_mensuels !== null && c.honoraires_mensuels !== undefined ? 'Honoraires connus' : 'Honoraires à saisir')),
              h('td', { style: 'white-space:nowrap' },
                h('button', { type: 'button', class: 'btn btn-p btn-sm', onClick: function () { self.ouvrir(c.id); } }, lecture ? 'Voir' : 'Compléter'), ' ',
                h('button', { type: 'button', class: 'btn btn-g btn-sm', onClick: function () { self.ouvrir(c.id, 'kpi'); } }, 'Fiche KPI')));
          }) : h('tr', null, h('td', { colSpan: 6, class: 'muted' }, s.clients.length ? 'Aucun client ne correspond.' :
            'Portefeuille vide : importez le fichier de suivi (CSV) avec le bouton ci-dessus.'))))));
  };

  App.prototype.renderFiche = function () {
    var self = this, s = this.state, f = s.form, c = s.sel, ro = this.lecture();
    var reco = {};
    (c.offre_2027.recommandations || []).forEach(function (r) { reco[r.code] = r; });
    return h('div', null,
      h('div', { class: 'pf-top' },
        h('button', { type: 'button', class: 'btn btn-g btn-sm', onClick: function () { self.setState({ etat: 'liste', msg: '', err: '' }); } }, '← Liste'),
        h('h1', null, c.raison_sociale),
        h('span', { class: c.venu ? 'bdg ok' : 'bdg ko' }, c.venu ? 'Venu' : 'Pas encore venu')),
      this.messages(),
      h('section', { class: 'card pf-sec' }, h('h2', null, '1. Le client'),
        h('div', { class: 'pf-grille' }, INFOS.map(function (x) {
          return champ(x[1], f.info[x[0]], function (v) { self.maj('info', x[0], v); }, { disabled: ro, num: x[2] === 'n', placeholder: x[2] === 'date' ? '2026-12-17' : '' });
        })),
        h('div', { style: 'margin-top:14px' }, champ('Suivi d’appel', f.notes_appel, function (v) { self.maj(null, 'notes_appel', v); }, { disabled: ro }))),
      h('section', { class: 'card pf-sec' }, h('h2', null, '2. Ce que le cabinet fait aujourd’hui et ce qu’il paie'),
        h('div', { class: 'pf-cases', style: 'margin-bottom:14px' }, s.prestations.concat(f.prestations.filter(function (p) { return s.prestations.indexOf(p) < 0; })).map(function (p) {
          var on = f.prestations.indexOf(p) >= 0;
          return h('button', { type: 'button', class: on ? 'chip on' : 'chip', 'aria-pressed': on ? 'true' : 'false', disabled: ro, onClick: function () { self.basculerListe('prestations', p); } }, p);
        })),
        h('div', { class: 'pf-grille' },
          champ('Honoraires actuels par mois', f.honoraires_mensuels, function (v) { self.maj(null, 'honoraires_mensuels', v); }, { num: true, disabled: ro }),
          champ('Honoraires de base 2027 par mois', f.honoraires_2027, function (v) { self.maj(null, 'honoraires_2027', v); }, { num: true, disabled: ro }))),
      h('section', { class: 'card pf-sec' }, h('h2', null, '3. Les chiffres (dernier bilan ou grand livre)'),
        h('p', { class: 'muted', style: 'font-size:13px;margin-top:-6px' }, 'À saisir avant l’arrivée du client. Montants en FCFA, sans décimales.'),
        h('div', { class: 'pf-grille' },
          champ('Exercice', f.chiffres.exercice, function (v) { self.maj('chiffres', 'exercice', v); }, { disabled: ro, placeholder: '2025' }),
          CHIFFRES.map(function (x) { return champ(x[1], f.chiffres[x[0]], function (v) { self.maj('chiffres', x[0], v); }, { num: true, disabled: ro }); }),
          choix('Déclarations de TVA à jour ?', f.chiffres.tva_a_jour, [['', '—'], ['oui', 'Oui'], ['non', 'Non'], ['inconnu', 'Je ne sais pas']], function (v) { self.maj('chiffres', 'tva_a_jour', v); }, ro),
          champ('Ce qui rapporte le plus (produit, client, service)', f.chiffres.meilleure_vente, function (v) { self.maj('chiffres', 'meilleure_vente', v); }, { disabled: ro }))),
      h('section', { class: 'card pf-sec' }, h('h2', null, '4. L’entretien'),
        h('div', { class: 'pf-grille' }, choix('Note de la collaboration (1 à 5)', f.entretien.note_collaboration,
          [['', '—'], ['5', '5 : très satisfait'], ['4', '4'], ['3', '3'], ['2', '2'], ['1', '1 : pas satisfait']], function (v) { self.maj('entretien', 'note_collaboration', v); }, ro)),
        h('div', { class: 'pf-grille', style: 'margin-top:14px' }, ENTRETIEN.map(function (x) {
          return champ(x[1], f.entretien[x[0]], function (v) { self.maj('entretien', x[0], v); }, { multi: true, disabled: ro });
        }))),
      h('section', { class: 'card pf-sec' }, h('h2', null, '5. Offre 2027 : seulement ce qui est utile'),
        h('div', { class: 'pf-grille' }, Object.keys(s.apps).map(function (code) {
          var r = reco[code] || {}, on = f.apps.indexOf(code) >= 0;
          return h('label', { class: 'card', style: 'padding:14px;display:flex;gap:10px;align-items:flex-start;cursor:pointer;border-radius:16px' + (on ? ';border-color:#000' : '') },
            h('input', { type: 'checkbox', checked: on, disabled: ro, style: 'width:20px;height:20px;margin-top:2px', onChange: function () { self.basculerListe('apps', code); } }),
            h('span', null, h('b', null, s.apps[code]), ' ', h('span', { class: r.statut === 'recommande' ? 'bdg ok' : 'bdg' }, r.statut === 'recommande' ? 'Recommandé' : 'Optionnel'),
              h('span', { class: 'note' }, r.raison || '')));
        }))),
      h('div', { class: 'pf-barre no-print' },
        ro ? null : h('button', { type: 'button', class: 'btn btn-p', disabled: s.occupe, onClick: function () { self.enregistrer(); } }, 'Enregistrer'),
        h('button', { type: 'button', class: 'btn btn-a', disabled: s.occupe, onClick: function () { self.enregistrer('kpi'); } }, ro ? 'Voir la fiche KPI' : 'Enregistrer et voir la fiche KPI'),
        ro ? null : h('button', { type: 'button', class: 'btn btn-g', disabled: s.occupe, onClick: function () { self.basculerVenu(c); self.setState({ sel: Object.assign({}, c, { venu: !c.venu }) }); } },
          c.venu ? 'Annuler « Venu »' : 'Marquer « Venu »')));
  };

  App.prototype.renderKpi = function () {
    var self = this, c = this.state.sel, k = c.kpi, o = c.offre_2027;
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
    return h('div', null,
      h('div', { class: 'pf-top no-print' },
        h('button', { type: 'button', class: 'btn btn-g btn-sm', onClick: function () { self.setState({ etat: 'liste', msg: '', err: '' }); } }, '← Liste'),
        h('button', { type: 'button', class: 'btn btn-g btn-sm', onClick: function () { self.setState({ etat: 'fiche', msg: '' }); } }, 'Compléter la fiche'),
        h('span', { style: 'flex:1' }),
        h('button', { type: 'button', class: 'btn btn-p btn-sm', onClick: function () { window.print(); } }, 'Imprimer / PDF')),
      this.messages(),
      h('article', { class: 'kpi' },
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
          + (o.a_completer.length ? ' Montants à confirmer par écrit : ' + o.a_completer.join(', ') + '.' : ''))));
  };


  function fhMontant(unite) { return h('span', { class: 'fh-mt' }, h('i', null, unite || 'F CFA')); }
  function fhPeriode() { return h('span', { class: 'fh-per' }, h('span', { class: 'fh-mini' }), 'M', h('span', { class: 'fh-mini' }), 'A'); }
  function fhColonne(groupes) {
    return h('div', { class: 'fh-col' },
      h('div', { class: 'fh-leg' }, h('span', null, 'Mission'), h('span', null, 'Période'), h('span', null, 'Montant')),
      groupes.map(function (g) {
        return h('div', { class: 'fh-grp' }, h('h3', null, g[0]), g[1].map(function (m) {
          return h('div', { class: 'fh-l' }, h('span', { class: 'fh-case' }), h('span', { class: 'fh-lib' }, m), fhPeriode(), fhMontant());
        }));
      }));
  }
  function fhTotal(label, sous, unite, valeur, or) {
    return h('div', { class: 'fh-tot' + (or ? ' or' : '') }, h('div', null, h('b', null, label), h('small', null, sous)),
      h('span', { class: 'fh-tot-v' }, valeur ? h('em', null, valeur) : null, h('i', null, unite)));
  }
  function fhDate(d) { return d && d.length === 10 ? d.slice(8, 10) + '/' + d.slice(5, 7) + '/' + d.slice(0, 4) : ''; }

  function ficheHonoraires(c, apps, rang, nb) {
    c = c || {};
    var comptes = c.comptes_apps || {};
    var hm = c.honoraires_mensuels;
    var infos = [['Téléphone', c.telephone], ['Collaborateur', c.collaborateur], ['Interlocuteur', ''], ['NCC', c.ncc], ['Date', fhDate(c.jour_prevu)]];
    var styles = { comptaflow: 'p-compta', sellflow: 'p-sell', rhflow: 'p-rh', legalflow: 'p-legal', taskflow: 'p-task' };
    return h('article', { class: 'fh' },
      h('header', { class: 'fh-tete' },
        h('img', { src: 'assets/img/logo-dc-knowing.png', alt: 'DC Knowing' }),
        h('div', null, h('p', { class: 'fh-micro' }, 'Journées Portes Ouvertes · 16 - 18 décembre 2026'), h('h1', null, 'Fiche honoraires'),
          h('p', { class: 'fh-sous' }, 'Aujourd’hui avec DC Knowing · Perspective 2027 avec la Suite Flow'))),
      h('section', { class: 'fh-client' },
        h('div', { class: 'fh-num' }, h('small', null, 'N°'), h('b', null, txt(c.numero))),
        h('div', { class: 'fh-id' },
          h('div', { class: 'fh-rs' }, h('small', null, 'Client'), h('b', null, c.raison_sociale || '\u00a0'),
            h('span', { class: 'fh-venu' }, h('span', { class: 'fh-case' + (c.venu ? ' on' : '') }), 'Venu à la JPO')),
          h('div', { class: 'fh-infos' }, infos.map(function (x) { return h('div', null, h('small', null, x[0]), h('span', null, txt(x[1]) || '\u00a0')); })))),
      h('div', { class: 'fh-band' }, h('span', { class: 'fh-n' }, '01'), h('b', null, 'Prestations actuelles du cabinet'),
        h('small', null, 'Cochez ce que DC Knowing fait · M = mensuel, A = annuel · montants HT')),
      h('div', { class: 'fh-cols' }, fhColonne(FH_GAUCHE), fhColonne(FH_DROITE)),
      h('div', { class: 'fh-portail' }, h('small', null, 'Lien du portail client'), h('span', null, 'Remarques : périodicité, retards, pièces manquantes…')),
      h('div', { class: 'fh-tots' },
        fhTotal('Honoraire global mensuel', 'Total des missions cochées', 'F CFA / mois', hm !== null && hm !== undefined ? Number(hm).toLocaleString('fr-FR') : ''),
        fhTotal('Honoraire global annuel', 'Mensuel x 12 + missions annuelles', 'F CFA / an')),
      h('div', { class: 'fh-band' }, h('span', { class: 'fh-n' }, '02'), h('b', null, 'Perspective 2027 : en plus de ce que nous faisons'),
        h('small', null, 'Cochez les applications Flow retenues · montant mensuel HT')),
      h('div', { class: 'fh-apps' },
        h('div', { class: 'fh-app' }, h('span', { class: 'fh-pt' }), h('b', null, 'Prestations actuelles du cabinet'),
          h('span', { class: 'fh-desc' }, 'Report de l’honoraire global mensuel (partie 01)'), fhMontant('F CFA / mois')),
        FH_APPS.map(function (a) {
          return h('div', { class: 'fh-app' }, h('span', { class: 'fh-case' }), h('span', { class: 'pill ' + styles[a[0]] }, apps[a[0]] || a[0]),
            h('span', { class: 'fh-desc' }, a[1]), comptes[a[0]] ? h('span', { class: 'fh-ouvert' }, 'Compte déjà ouvert') : null, fhMontant('F CFA / mois'));
        }),
        h('div', { class: 'fh-app' }, h('span', { class: 'fh-case' }), h('b', null, 'Autre : ____________________'),
          h('span', { class: 'fh-desc' }, 'Application ou service complémentaire'), fhMontant('F CFA / mois'))),
      h('div', { class: 'fh-tots' },
        fhTotal('Honoraire 2027 mensuel', 'Actuel + applications cochées', 'F CFA / mois', '', true),
        fhTotal('Honoraire 2027 annuel', 'Mensuel 2027 x 12 + annuelles', 'F CFA / an', '', true)),
      h('footer', { class: 'fh-pied' }, h('span', null, 'Rempli par : ______________________   le ____ / ____ / 2026'),
        h('span', null, 'DC Knowing · Document interne · Montants HT en F CFA' + (nb > 1 ? ' · Fiche ' + rang + ' / ' + nb : ''))));
  }

  App.prototype.renderHonoraires = function () {
    var self = this, s = this.state, liste = s.impression || [null];
    return h('div', null,
      h('div', { class: 'pf-top no-print' },
        h('button', { type: 'button', class: 'btn btn-g btn-sm', onClick: function () { self.setState({ etat: 'liste', impression: null }); } }, '← Liste'),
        h('h1', null, liste[0] ? 'Fiches honoraires · ' + liste.length + ' client' + (liste.length > 1 ? 's' : '') : 'Fiche honoraires vierge'),
        h('button', { type: 'button', class: 'btn btn-p btn-sm', onClick: function () { window.print(); } }, 'Imprimer / PDF')),
      h('p', { class: 'pf-info no-print' }, 'Une page A4 par client. À l’impression, choisissez A4, marges par défaut et cochez « Graphiques d’arrière-plan » pour garder les couleurs.'),
      h('div', { class: 'fh-pile' }, liste.map(function (c, i) { return ficheHonoraires(c, s.apps, i + 1, liste.length); })));
  };

  App.prototype.render = function () {
    var s = this.state, corps;
    if (s.etat === 'chargement') corps = h('p', { class: 'muted' }, 'Chargement du portefeuille…');
    else if (s.etat === 'connexion') corps = h('div', { class: 'card pf-sec', style: 'max-width:520px;margin:40px auto' },
      h('h2', null, 'Connexion requise'), h('p', null, 'Connectez-vous à l’espace conseiller, puis revenez sur cette page.'),
      h('a', { class: 'btn btn-p', href: 'conseiller.html' }, 'Se connecter'));
    else if (s.etat === 'fiche' && s.sel) corps = this.renderFiche();
    else if (s.etat === 'kpi' && s.sel) corps = this.renderKpi();
    else if (s.etat === 'honoraires') corps = this.renderHonoraires();
    else corps = h('div', null,
      h('div', { class: 'pf-top' }, h('h1', null, 'Portefeuille JPO'), h('a', { class: 'btn btn-g btn-sm', href: 'conseiller.html' }, 'Diagnostics et satisfaction')),
      this.messages(), this.renderListe());
    return h('main', { class: 'pf' }, corps);
  };

  P.render(h(App), document.getElementById('app'));
})();
