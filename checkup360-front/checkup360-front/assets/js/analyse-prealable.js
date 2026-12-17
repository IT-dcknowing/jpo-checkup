/*!
 * analyse-prealable.js — Section « Analyse préalable » (ancien « Analyse de la balance ») de la page client (Portefeuille JPO).
 * Avant la venue du client : le conseiller dépose les éléments du client (balance, grand livre, états financiers, fichiers de ventes,
 * d'achats, de charges, livre de paie, export FNE) ou saisit les montants à la main ; le serveur en sort le chiffre
 * d'affaires, les charges, chaque impôt (estimé, comptabilisé, payé, reste dû), la FNE, les risques et un plan pas à pas.
 * Le conseiller saisit ce qui a été déclaré (portail e-impôts, e-CNPS) et le montant facturé en FNE ; les écarts se recalculent.
 * Les fichiers ne sont pas conservés : seul le résultat de l'analyse est enregistré.
 * Branché par window.JPO_SECTIONS['analyse-balance'] (voir app-portefeuille.js, renderAnalyse). Pas de script en ligne (CSP).
 */
(function () {
  'use strict';
  var P = window.preact, h = P.h;
  var api = window.CheckupAPI || window.api, A = api && api.admin;

  var NIVEAU = { eleve: 'Élevé', moyen: 'Moyen', faible: 'Faible' };
  var STATUT_DECL = { conforme: 'Conforme', sous_declare: 'Sous-déclaré', sur_declare: 'Déclaré plus que comptabilisé', a_verifier: 'À vérifier' };
  var STATUT_ETAPE = [['a_faire', 'À faire'], ['a_verifier', 'À vérifier'], ['fait', 'Fait'], ['sans_objet', 'Sans objet']];
  var NIVEAU_LECTURE = { balance: 'Balance', grand_livre: 'Grand livre', etats_financiers: 'États financiers',
    pieces: 'Pièces (ventes, achats, charges, paie)', saisie: 'Montants saisis à la main' };
  var COL_COMPTA = { pieces: 'Lu dans les pièces', saisie: 'Saisi' };
  // Saisie à la main (sans fichier) : mêmes champs que valider_montants côté serveur.
  var CHAMPS = [
    ['Activité de l’année', [['ca', 'Chiffre d’affaires hors taxes'], ['achats', 'Achats de marchandises et matières'],
      ['autres_achats', 'Autres achats (eau, électricité, fournitures)'], ['transports', 'Transports'], ['services', 'Services extérieurs (loyer, honoraires…)'],
      ['impots_taxes', 'Impôts et taxes (patente, foncier…)'], ['autres_charges', 'Autres charges'], ['salaires', 'Salaires bruts'],
      ['charges_sociales', 'Charges sociales patronales'], ['financier', 'Frais financiers'], ['dotations', 'Dotations aux amortissements']]],
    ['À la clôture', [['tresorerie', 'Trésorerie (banques et caisse)'], ['creances_clients', 'Créances clients'], ['dettes_fournisseurs', 'Dettes fournisseurs']]],
    ['TVA', [['tva_collectee', 'TVA collectée sur les ventes'], ['tva_deductible', 'TVA déductible sur achats et charges']]]];
  var IMPOTS = [['tva', 'TVA nette'], ['its', 'ITS et retenues sur salaires'], ['cnps', 'CNPS'], ['benefices', 'Impôt sur le résultat (BIC, IS, IMF)']];
  var FNE = { conforme: 'Conforme', ecart: 'Écart', a_verifier: 'À vérifier' };

  function fmt(n) { return n === null || n === undefined ? '—' : Math.round(Number(n)).toLocaleString('fr-FR') + ' F'; }
  function brut(n) { return n === null || n === undefined ? '' : String(Math.round(Number(n))); }
  function nombre(v) {
    v = String(v === null || v === undefined ? '' : v).replace(/[\s\u00a0\u202f]/g, '').replace(',', '.');
    return v === '' ? null : v;
  }
  function moisTxt(m) {
    var p = m.split('-'), noms = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.'];
    return noms[Number(p[1]) - 1] + ' ' + p[0].slice(2);
  }
  function dateTxt(iso) {
    if (!iso) return '';
    var d = new Date(iso);
    return isNaN(d) ? iso : d.toLocaleDateString('fr-FR', { day: 'numeric', month: 'long', year: 'numeric' });
  }

  function Analyse(props) { P.Component.call(this, props); this.state = this.vide(); }
  Analyse.prototype = Object.create(P.Component.prototype);
  Analyse.prototype.constructor = Analyse;

  Analyse.prototype.vide = function () {
    return { charge: true, occupe: false, a: null, err: '', msg: '', avert: '', declare: {}, fne: '', modifie: false, pour: null, exercices: [],
      saisie: null };
  };
  Analyse.prototype.componentDidMount = function () { this.charger(); };
  Analyse.prototype.componentDidUpdate = function () { if (this.props.client && this.state.pour !== this.props.client.id) this.charger(); };

  Analyse.prototype.recu = function (r, msg) {
    var a = r.analyse, declare = {};
    if (a) (a.fiscal || []).forEach(function (x) { declare[x.code] = brut(x.declare); });
    this.setState({ a: a, exercices: r.exercices || this.state.exercices || [], charge: false, occupe: false, err: '', msg: msg || '', avert: r.avertissement || '', declare: declare, saisie: null,
      fne: a && a.saisies && a.saisies.fne_ca !== undefined && a.saisies.fne_ca !== null ? brut(a.saisies.fne_ca) : '', modifie: false });
  };
  Analyse.prototype.echec = function (e) { this.setState({ charge: false, occupe: false, err: (e && e.message) || String(e) }); };

  Analyse.prototype.exercice = function () { var a = this.state.a; return a ? (a.exercice && a.exercice.annee ? String(a.exercice.annee) : '') : null; };

  Analyse.prototype.charger = function (exercice) {
    var self = this, id = this.props.client.id;
    if (exercice === undefined) this.setState(Object.assign(this.vide(), { pour: id }));
    else this.setState({ occupe: true, err: '', msg: '' });
    A.analyse(id, exercice).then(function (r) { if (self.props.client.id === id) self.recu(r); }).catch(function (e) { self.echec(e); });
  };

  Analyse.prototype.deposer = function (ev) {
    var self = this, fichiers = ev.target.files;
    if (!fichiers || !fichiers.length) return;
    this.setState({ occupe: true, err: '', msg: '' });
    A.deposerAnalyse(this.props.client.id, fichiers).then(function (r) {
      self.recu(r, 'Analyse faite à partir de ' + fichiers.length + ' fichier' + (fichiers.length > 1 ? 's' : '') + '.');
    }).catch(function (e) { self.echec(e); });
    ev.target.value = '';
  };

  Analyse.prototype.ouvrirSaisie = function () {
    var a = this.state.a, m = (a && a.niveau === 'saisie' && a.montants) || {}, f = { exercice: a && a.niveau === 'saisie' ? this.exercice() : String(new Date().getFullYear() - 1) };
    Object.keys(m).forEach(function (k) { f[k] = brut(m[k]); });
    this.setState({ saisie: f, err: '', msg: '' });
  };
  Analyse.prototype.envoyerSaisie = function () {
    var self = this, f = this.state.saisie, corps = {};
    Object.keys(f).forEach(function (k) { var v = k === 'exercice' ? String(f[k] || '').trim() : nombre(f[k]); if (v !== null && v !== '') corps[k] = v; });
    this.setState({ occupe: true, err: '', msg: '' });
    A.analyseMontants(this.props.client.id, corps).then(function (r) { self.recu(r, 'Analyse faite à partir des montants saisis.'); })
      .catch(function (e) { self.echec(e); });
  };
  Analyse.prototype.formSaisie = function () {
    var self = this, f = this.state.saisie;
    function champ(c) {
      return h('label', { key: c[0], class: 'ap-champ' }, h('span', null, c[1]),
        h('input', { class: 'in ap-in', inputmode: 'numeric', value: f[c[0]] || '', disabled: self.state.occupe,
          onInput: function (e) { var g = Object.assign({}, self.state.saisie); g[c[0]] = e.target.value; self.setState({ saisie: g }); } }));
    }
    return h('div', { class: 'ap-bloc ap-saisie no-print' },
      h('h3', null, 'Saisir les montants à la main'),
      h('p', { class: 'muted' }, 'Sans balance ni fichier : saisissez ce que vous connaissez, en francs CFA. Les cases vides restent inconnues. '
        + 'Une nouvelle saisie remplace l’analyse de cet exercice ; le déclaré et le suivi des étapes sont gardés.'),
      h('div', { class: 'ap-grille' }, champ(['exercice', 'Exercice (année)'])),
      CHAMPS.map(function (g) { return h('div', { key: g[0] }, h('h4', null, g[0]), h('div', { class: 'ap-grille' }, g[1].map(champ))); }),
      h('h4', null, 'Impôts et cotisations de l’année'),
      h('div', { class: 'ap-defile' }, h('table', { class: 'ap-table' },
        h('thead', null, h('tr', null, ['Impôt', 'Montant de l’année', 'Payé', 'Reste dû'].map(function (t) { return h('th', { key: t }, t); }))),
        h('tbody', null, IMPOTS.map(function (i) {
          return h('tr', { key: i[0] }, h('td', null, i[1]), ['du', 'paye', 'reste'].map(function (x) {
            var k = i[0] + '_' + x;
            return h('td', { key: k }, h('input', { class: 'in ap-in', inputmode: 'numeric', 'aria-label': i[1] + ' : ' + x, value: f[k] || '', disabled: self.state.occupe,
              onInput: function (e) { var g = Object.assign({}, self.state.saisie); g[k] = e.target.value; self.setState({ saisie: g }); } }));
          }));
        })))),
      h('div', { class: 'ap-depot' },
        h('button', { type: 'button', class: 'btn btn-p btn-sm', disabled: self.state.occupe, onClick: function () { self.envoyerSaisie(); } }, 'Analyser ces montants'),
        h('button', { type: 'button', class: 'btn btn-g btn-sm', disabled: self.state.occupe, onClick: function () { self.setState({ saisie: null }); } }, 'Annuler')));
  };

  Analyse.prototype.enregistrer = function (corps, msg) {
    var self = this;
    this.setState({ occupe: true, err: '', msg: '' });
    return A.saisiesAnalyse(this.props.client.id, corps, this.exercice()).then(function (r) { self.recu(r, msg); }).catch(function (e) { self.echec(e); });
  };

  Analyse.prototype.enregistrerDeclare = function () {
    var s = this.state, declare = {};
    (s.a.fiscal || []).forEach(function (x) { declare[x.code] = nombre(s.declare[x.code]); });
    this.enregistrer({ declare: declare, fne_ca: nombre(s.fne) }, 'Montants déclarés et CA en FNE enregistrés.');
  };

  Analyse.prototype.reporter = function () {
    var ch = (this.state.a && this.state.a.chiffres_fiche) || {}, maj = this.props.maj, n = 0;
    Object.keys(ch).forEach(function (k) { maj('chiffres', k, String(ch[k])); n++; });
    this.setState({ msg: n + ' chiffres reportés dans la fiche ci-dessus. Enregistrez la fiche pour les garder.' });
  };

  Analyse.prototype.render = function () {
    var self = this, s = this.state, a = s.a, ro = this.props.lecture;
    var depot = ro ? null : h('div', { class: 'ap-depot no-print' },
      h('label', { class: 'btn btn-a btn-sm' + (s.occupe ? ' is-disabled' : '') },
        a ? 'Analyser de nouveaux fichiers' : 'Déposer les fichiers du client',
        h('input', { type: 'file', multiple: true, accept: '.csv,.xlsx,.pdf', hidden: true, disabled: s.occupe, onChange: function (e) { self.deposer(e); } })),
      s.saisie ? null : h('button', { type: 'button', class: 'btn btn-g btn-sm', disabled: s.occupe, onClick: function () { self.ouvrirSaisie(); } },
        a && a.niveau === 'saisie' ? 'Modifier les montants saisis' : 'Saisir les montants à la main'),
      h('span', { class: 'muted' }, 'Balance, grand livre, états financiers, ou fichiers de ventes, d’achats, de charges et livre de paie '
        + '(le nom du fichier dit ce qu’il contient). Excel ou CSV de préférence. Ajoutez l’export des factures FNE si vous l’avez. '
        + 'Les fichiers ne sont pas conservés.'));
    var tete = [s.err ? h('div', { class: 'pf-erreur', role: 'alert' }, s.err) : null,
      s.avert ? h('div', { class: 'pf-info' }, s.avert) : null,
      s.msg ? h('div', { class: 'pf-info', role: 'status' }, s.msg) : null, depot,
      s.occupe ? h('p', { class: 'muted' }, 'Analyse en cours…') : null, s.saisie && !ro ? this.formSaisie() : null];
    if (s.charge) return h('div', { class: 'ap' }, h('p', { class: 'muted' }, 'Chargement de l’analyse…'));
    if (!a) {
      return h('div', { class: 'ap' }, tete, h('div', { class: 'pf-attente' }, 'Aucune analyse pour ce client. '
        + (ro ? 'Un conseiller peut déposer ses fichiers ou saisir ses montants.' : 'Déposez ses fichiers (balance, grand livre, ventes, achats, charges…) '
        + 'ou saisissez ses montants pour obtenir le chiffre d’affaires, les charges, les impôts payés et dus, la FNE, les risques et le plan pas à pas.')));
    }
    return h('div', { class: 'ap' }, tete, this.entete(a), this.kpi(a), this.risques(a), this.detail(a), this.conseils(a), this.impots(a, ro), this.fne(a, ro), this.mois(a),
      this.plan(a, ro), this.chiffres(a, ro));
  };

  Analyse.prototype.entete = function (a) {
    var ex = a.exercice || {}, per = ex.debut && ex.fin ? 'du ' + dateTxt(ex.debut) + ' au ' + dateTxt(ex.fin) : ex.annee ? 'exercice ' + ex.annee : 'exercice non lu';
    var self = this, ex_ = this.exercice(), liste = this.state.exercices || [];
    return h('div', { class: 'ap-entete' },
      h('div', { class: 'ap-actions no-print' },
        liste.length > 1 ? h('div', { class: 'ap-exercices', role: 'group', 'aria-label': 'Exercice affiché' }, liste.map(function (x) {
          var e = x.exercice || '';
          return h('button', { key: e, type: 'button', class: 'btn btn-sm ' + (e === ex_ ? 'btn-p' : 'btn-g'), disabled: self.state.occupe,
            'aria-pressed': e === ex_ ? 'true' : 'false', onClick: function () { if (e !== ex_) self.charger(e); } }, e || 'Exercice non lu');
        })) : null,
        a.enregistre === false ? null : h('a', { class: 'btn btn-a btn-sm', href: 'fiche-description.html?client=' + encodeURIComponent(this.props.client.id),
          target: '_blank', rel: 'noopener' }, 'Fiche de description à imprimer')),
      h('p', null, h('b', null, NIVEAU_LECTURE[a.niveau] || a.niveau), ' · ', per, ' · ', (a.fichiers || []).map(function (f) { return f.nom; }).join(', '),
        a.cree_le ? ' · analysé le ' + dateTxt(a.cree_le) : '', a.enregistre === false ? ' · non enregistrée' : ''),
      a.equilibre ? h('p', { class: a.equilibre.ok ? 'ap-ok' : 'ap-ko' }, a.equilibre.ok ? 'Balance équilibrée (débits = crédits).'
        : 'Balance déséquilibrée de ' + fmt(Math.abs(a.equilibre.ecart)) + ' : chiffres à confirmer.') : null,
      a.mouvements === false && a.niveau !== 'etats_financiers' ? h('p', { class: 'ap-ko' }, 'Soldes seuls : les montants payés ne peuvent pas être lus. '
        + 'Une balance à 6 colonnes ou le grand livre donne le détail.') : null,
      (a.avertissements || []).length ? h('ul', { class: 'ap-avert' }, a.avertissements.map(function (t, i) { return h('li', { key: i }, t); })) : null);
  };

  Analyse.prototype.kpi = function (a) {
    var k = a.kpi || {};
    var tuiles = [['Chiffre d’affaires', fmt(k.ca)], ['Charges', fmt(k.charges)], ['Résultat', fmt(k.resultat), k.resultat < 0],
      ['Reste dû à l’État et à la CNPS', fmt(k.reste_du_etat), k.reste_du_etat > 0], ['Non déclaré', k.non_declare ? fmt(k.non_declare) : '—', k.non_declare > 0],
      ['Risques élevés', String(k.risques_eleves || 0), k.risques_eleves > 0]];
    return h('div', { class: 'ap-tuiles' }, tuiles.map(function (t) {
      return h('div', { key: t[0], class: 'ap-tuile' + (t[2] ? ' alerte' : '') }, h('span', null, t[0]), h('b', null, t[1]));
    }));
  };

  Analyse.prototype.risques = function (a) {
    var r = a.risques || [];
    return h('div', { class: 'ap-bloc' }, h('h3', null, 'Ce qui est en danger'),
      r.length ? h('ul', { class: 'ap-risques' }, r.map(function (x) {
        return h('li', { key: x.code, class: 'n-' + x.niveau }, h('span', { class: 'ap-badge' }, NIVEAU[x.niveau]),
          h('div', null, h('b', null, x.titre), x.montant ? ' · ' + fmt(x.montant) : '', h('p', null, x.detail)));
      })) : h('p', { class: 'muted' }, 'Aucun risque repéré dans les fichiers.'));
  };

  function partTxt(x) { return String(x).replace('.', ',') + ' %'; }

  // D'où vient l'argent, où il va : clients, produits, dépenses, fournisseurs, avec la part de chacun.
  Analyse.prototype.detail = function (a) {
    var blocs = a.detail || [];
    if (!blocs.length) return null;
    return h('div', { class: 'ap-bloc' }, h('h3', null, 'D’où vient l’argent, où il va'),
      h('div', { class: 'ap-detail' }, blocs.map(function (b) {
        return h('div', { key: b.code },
          h('h4', null, b.titre), h('small', { class: 'muted' }, 'Lu dans : ' + b.source + ' · total ' + fmt(b.total)),
          h('table', { class: 'ap-table' }, h('tbody', null, b.lignes.map(function (l, i) {
            return h('tr', { key: i }, h('td', null, l.autres ? h('i', null, l.libelle) : l.libelle), h('td', { class: 'n' }, fmt(l.montant)),
              h('td', { class: 'ap-barre' }, h('span', { style: 'width:' + Math.min(100, l.part) + '%' })), h('td', { class: 'n' }, partTxt(l.part)));
          }))));
      })));
  };

  Analyse.prototype.conseils = function (a) {
    var c = a.conseils || [];
    if (!c.length) return null;
    return h('div', { class: 'ap-bloc' }, h('h3', null, 'Conseils pour faire avancer l’entreprise'),
      h('ol', { class: 'ap-conseils' }, c.map(function (x) { return h('li', { key: x.code }, h('b', null, x.titre), h('p', null, x.detail)); })));
  };

  Analyse.prototype.impots = function (a, ro) {
    var self = this, s = this.state, f = a.fiscal || [];
    if (!f.length) return h('div', { class: 'ap-bloc' }, h('h3', null, 'Impôts et cotisations'),
      h('p', { class: 'muted' }, 'Le détail des impôts demande la balance ou le grand livre.'));
    var regime = a.regime && a.regime.regime ? 'Régime ' + (a.regime.regime_lu ? 'de la fiche' : 'déduit du chiffre d’affaires') + ' : ' + a.regime.regime.replace('_', ' ') + '. ' : '';
    return h('div', { class: 'ap-bloc' }, h('h3', null, 'Impôts et cotisations : estimé, comptabilisé, payé, déclaré'),
      h('p', { class: 'muted' }, regime + 'L’estimation est un calcul à partir du chiffre d’affaires et des salaires ; comptabilisé, payé et reste dû '
        + 'sont lus dans les comptes. Saisissez le déclaré relevé sur e-impôts et e-CNPS.'),
      h('div', { class: 'ap-defile' }, h('table', { class: 'ap-table' },
        h('thead', null, h('tr', null, ['Impôt', 'Estimation', COL_COMPTA[a.niveau] || 'Comptabilisé', 'Payé', 'Reste dû', 'Déclaré', 'Écart', 'Statut']
          .map(function (t) { return h('th', { key: t }, t); }))),
        h('tbody', null, f.map(function (x) {
          return h('tr', { key: x.code },
            h('td', null, h('b', null, x.impot), h('span', { class: 'note' }, 'Comptes ' + x.comptes + (x.note ? ' · ' + x.note : ''))),
            h('td', { class: 'n' }, x.theorique === null ? '—' : fmt(x.theorique)), h('td', { class: 'n' }, fmt(x.comptabilise)),
            h('td', { class: 'n' }, fmt(x.paye)), h('td', { class: 'n' + (x.reste_du ? ' ap-ko' : '') }, fmt(x.reste_du)),
            h('td', null, ro ? fmt(x.declare) : h('input', { class: 'in ap-in', inputMode: 'numeric', value: s.declare[x.code] || '', 'aria-label': 'Déclaré : ' + x.impot,
              onInput: function (e) { var d = Object.assign({}, self.state.declare); d[x.code] = e.target.value; self.setState({ declare: d, modifie: true }); } })),
            h('td', { class: 'n' }, x.ecart_declare === null || x.ecart_declare === undefined ? '—' : fmt(x.ecart_declare)),
            h('td', null, h('span', { class: 'ap-statut s-' + x.statut }, STATUT_DECL[x.statut] || x.statut)));
        })))),
      ro ? null : h('button', { type: 'button', class: 'btn btn-p btn-sm no-print', disabled: s.occupe || !s.modifie, onClick: function () { self.enregistrerDeclare(); } },
        'Enregistrer le déclaré'));
  };

  Analyse.prototype.fne = function (a, ro) {
    var self = this, s = this.state, f = a.fne || {};
    if (!f.ca_ht) return null;
    return h('div', { class: 'ap-bloc' }, h('h3', null, 'Facture normalisée électronique (FNE)'),
      h('div', { class: 'ap-tuiles' },
        h('div', { class: 'ap-tuile' }, h('span', null, 'CA hors taxes de l’exercice'), h('b', null, fmt(f.ca_ht))),
        h('div', { class: 'ap-tuile' }, h('span', null, 'CA facturé en FNE' + (f.journal_fne_ht && (a.saisies || {}).fne_ca == null ? ' (export FNE)' : '')),
          ro ? h('b', null, fmt(f.ca_fne)) : h('input', { class: 'in', inputMode: 'numeric', value: s.fne, placeholder: f.journal_fne_ht ? brut(f.journal_fne_ht) : 'à relever sur la plateforme FNE',
            'aria-label': 'CA facturé en FNE', onInput: function (e) { self.setState({ fne: e.target.value, modifie: true }); } })),
        h('div', { class: 'ap-tuile' + (f.statut === 'ecart' ? ' alerte' : '') }, h('span', null, 'Couverture'),
          h('b', null, f.couverture_pct === undefined ? FNE[f.statut] || '—' : String(f.couverture_pct).replace('.', ',') + ' % · ' + FNE[f.statut])),
        f.charges_concernees ? h('div', { class: 'ap-tuile' }, h('span', null, 'Achats et services qui demandent une FNE du fournisseur'),
          h('b', null, fmt(f.charges_concernees))) : null),
      ro ? null : h('label', { class: 'ap-case no-print' }, h('input', { type: 'checkbox', checked: !!(a.saisies || {}).ventes_exonerees, disabled: s.occupe,
        onChange: function (e) { self.enregistrer({ ventes_exonerees: e.target.checked }, 'Enregistré.'); } }),
        'Le client a des ventes exonérées de TVA ou à l’export'));
  };

  Analyse.prototype.mois = function (a) {
    var g = a.mois_payes || [];
    if (!g.length) return null;
    return h('div', { class: 'ap-bloc' }, h('h3', null, 'Paiements vus dans le grand livre, mois par mois'),
      h('div', { class: 'ap-defile' }, h('table', { class: 'ap-table ap-mois' },
        h('thead', null, h('tr', null, h('th', null, ''), g[0].mois.map(function (m) { return h('th', { key: m.mois }, moisTxt(m.mois)); }))),
        h('tbody', null, g.map(function (x) {
          return h('tr', { key: x.code }, h('td', null, h('b', null, x.impot)), x.mois.map(function (m) {
            return h('td', { key: m.mois, class: m.paye ? 'paye' : 'rien', title: m.paye ? fmt(m.paye) : 'aucun paiement' }, m.paye ? '✓' : '·');
          }));
        })))));
  };

  Analyse.prototype.plan = function (a, ro) {
    var self = this, s = this.state;
    return h('div', { class: 'ap-bloc' }, h('h3', null, 'Plan pas à pas'),
      h('ol', { class: 'ap-plan' }, (a.plan || []).map(function (e) {
        return h('li', { key: e.code, class: 'p-' + e.statut },
          h('div', null, h('b', null, e.titre), e.appli ? h('span', { class: 'ap-appli' }, e.appli) : null, h('p', null, e.detail)),
          ro ? h('span', { class: 'ap-statut s-' + e.statut }, (STATUT_ETAPE.filter(function (x) { return x[0] === e.statut; })[0] || [0, e.statut])[1])
            : h('select', { class: 'in ap-in', value: e.statut, disabled: s.occupe, 'aria-label': 'Statut : ' + e.titre,
              onChange: function (ev) { var suivi = {}; suivi[e.code] = ev.target.value; self.enregistrer({ suivi: suivi }, 'Étape mise à jour.'); } },
              STATUT_ETAPE.map(function (x) { return h('option', { key: x[0], value: x[0] }, x[1]); })));
      })));
  };

  Analyse.prototype.chiffres = function (a, ro) {
    var self = this;
    return h('div', { class: 'ap-bloc' }, h('h3', null, 'Chiffres lus'),
      h('div', { class: 'ap-defile' }, h('table', { class: 'ap-table' }, h('tbody', null, (a.chiffres || []).map(function (c) {
        return h('tr', { key: c.code }, h('td', null, c.libelle, h('span', { class: 'note' }, c.comptes)), h('td', { class: 'n' }, fmt(c.montant)));
      })))),
      ro ? null : h('button', { type: 'button', class: 'btn btn-g btn-sm no-print', onClick: function () { self.reporter(); } },
        'Reporter ces chiffres dans la fiche du client'));
  };

  window.JPO_SECTIONS = window.JPO_SECTIONS || {};
  window.JPO_SECTIONS['analyse-balance'] = {
    render: function (hh, ctx) {
      if (!A || !A.analyse) return hh('div', { class: 'pf-erreur' }, 'Analyse indisponible : api.js n’est pas à jour.');
      return hh(Analyse, { client: ctx.client, lecture: ctx.lecture, maj: ctx.maj });
    }
  };
})();
