/*!
 * fiche-description.js — Fiche de description du check-up (fiche-description.html?client=<id>).
 * Accompagne la fiche honoraires : ce que le check-up a vu dans les comptes du client, année par année (chiffre d'affaires,
 * charges, impôts déclarés, payés et dus, FNE, points d'attention), ce qu'il doit faire, et les applications qui l'aident.
 * Construite à partir des éléments analysés dans la page du client : balance, grand livre, états financiers, fichiers de ventes,
 * d'achats, de charges, livre de paie, ou montants saisis à la main. Impression A4 depuis le navigateur.
 * fiche-description.html?vierge=1 : la même fiche, vierge, à remplir à la main pendant l'entretien.
 * Rendu Preact sans gabarit (fichier séparé : la CSP interdit les scripts en ligne).
 */
(function () {
  'use strict';
  var P = window.preact, h = P.h;
  var api = window.CheckupAPI || window.api, A = api && api.admin;

  var STATUT_DECL = { conforme: 'Conforme', sous_declare: 'Sous-déclaré', sur_declare: 'Déclaré > comptabilisé', a_verifier: 'À vérifier' };
  var STATUT_ETAPE = { a_faire: 'À faire', a_verifier: 'À vérifier', fait: 'Fait', sans_objet: 'Sans objet' };
  var NIVEAU_LECTURE = { balance: 'balance', grand_livre: 'grand livre', etats_financiers: 'états financiers', pieces: 'pièces', saisie: 'saisie' };
  var SOURCE = { balance: 'lu dans la balance', grand_livre: 'lu dans le grand livre', etats_financiers: 'lu dans les états financiers',
    pieces: 'lu dans les fichiers de ventes, d’achats et de charges', saisie: 'montants saisis par le conseiller' };
  var COL_COMPTA = { pieces: 'Lu', saisie: 'Saisi' };
  var VIERGE = false;  // fiche vierge : les montants inconnus restent en blanc, à écrire à la main
  var FNE = { conforme: 'Conforme', ecart: 'Écart', a_verifier: 'À vérifier' };

  function txt(v) { return v === null || v === undefined ? '' : String(v); }
  function fmt(n) { return n === null || n === undefined ? (VIERGE ? '' : '—') : Math.round(Number(n)).toLocaleString('fr-FR') + ' F'; }
  function lignesVides(n) { var out = []; for (var i = 0; i < n; i++) out.push(h('div', { key: i })); return h('div', { class: 'fd-lignes' }, out); }
  function pct(n) { return n === null || n === undefined ? '' : (n > 0 ? '+' : '') + String(n).replace('.', ',') + ' %'; }
  function dateTxt(iso) {
    if (!iso) return '';
    var d = new Date(iso);
    return isNaN(d) ? iso : d.toLocaleDateString('fr-FR', { day: 'numeric', month: 'long', year: 'numeric' });
  }
  function bande(n, titre, sous) {
    return h('div', { class: 'fd-band' }, h('span', { class: 'fd-n' }, n), h('b', null, titre), sous ? h('small', null, sous) : null);
  }
  function param(nom) { var m = new RegExp('[?&]' + nom + '=([^&#]*)').exec(window.location.search); return m ? decodeURIComponent(m[1]) : ''; }

  function Fiche(props) { P.Component.call(this, props); this.state = { etat: 'charge', f: null, err: '' }; }
  Fiche.prototype = Object.create(P.Component.prototype);
  Fiche.prototype.constructor = Fiche;

  Fiche.prototype.componentDidMount = function () {
    var self = this, id = param('client');
    if (param('vierge') && A && A.ficheVierge) {
      VIERGE = true;
      return A.ficheVierge().then(function (f) { document.title = 'Fiche de description vierge — DC-KNOWING'; self.setState({ etat: 'ok', f: f }); })
        .catch(function (e) { self.setState({ etat: e && e.status === 401 ? 'connexion' : 'erreur', err: (e && e.message) || String(e) }); });
    }
    if (!id) return this.setState({ etat: 'erreur', err: 'Aucun client indiqué : ouvrez cette fiche depuis la page du client.' });
    if (!A || !A.ficheDescription) return this.setState({ etat: 'erreur', err: 'Fiche indisponible : api.js n’est pas à jour.' });
    A.ficheDescription(id).then(function (f) {
      document.title = 'Fiche de description · ' + (f.client.raison_sociale || 'client') + ' — DC-KNOWING';
      self.setState({ etat: 'ok', f: f });
    }).catch(function (e) {
      self.setState({ etat: e && e.status === 401 ? 'connexion' : 'erreur', err: (e && e.message) || String(e) });
    });
  };

  Fiche.prototype.render = function () {
    var s = this.state, id = param('client'), retour = 'portefeuille.html' + (id ? '#client/' + encodeURIComponent(id) : '');
    if (s.etat === 'charge') return h('div', { class: 'fd-msg' }, 'Préparation de la fiche…');
    if (s.etat === 'connexion') {
      return h('div', { class: 'fd-msg' }, h('p', null, 'Connectez-vous à l’espace conseillers pour ouvrir cette fiche.'),
        h('a', { class: 'btn btn-p', href: 'conseiller.html' }, 'Se connecter'));
    }
    if (s.etat === 'erreur') return h('div', { class: 'fd-msg', role: 'alert' }, h('p', null, s.err), h('a', { class: 'btn btn-g', href: retour }, 'Retour au client'));
    var f = s.f;
    return h('div', null,
      h('div', { class: 'fd-barre no-print' },
        h('a', { class: 'btn btn-g btn-sm', href: retour }, 'Retour au client'),
        h('span', null, f.vierge ? 'Fiche vierge, à remplir à la main pendant l’entretien. Imprimez-la en A4 avec la fiche honoraires.'
          : f.analyse ? 'Fiche construite à partir des éléments analysés. Imprimez-la en A4 avec la fiche honoraires.'
          : 'Aucune analyse pour ce client : déposez ses fichiers ou saisissez ses montants dans sa page, section « Analyse préalable ».'),
        h('button', { type: 'button', class: 'btn btn-a btn-sm', onClick: function () { window.print(); } }, 'Imprimer')),
      h('div', { class: 'fd-pile' }, fiche(f)));
  };

  function fiche(f) {
    var c = f.client || {}, a = f.analyse, ex = a && a.exercice && a.exercice.annee;
    var infos = [['NCC', c.ncc], ['Régime fiscal', c.regime_fiscal || (a && a.regime && a.regime.regime ? a.regime.regime.replace('_', ' ') + ' (déduit)' : '')],
      ['Secteur', c.secteur], ['Effectif', c.effectif], ['Collaborateur', c.collaborateur], ['Exercice analysé', ex]];
    var contenu = [
      h('header', { class: 'fd-tete' },
        h('img', { src: 'assets/img/logo-dc-knowing.png', alt: 'DC Knowing' }),
        h('div', null, h('p', { class: 'fd-micro' }, 'Journées Portes Ouvertes · 16 - 18 décembre 2026'), h('h1', null, 'Fiche de description du check\u2011up'),
          h('p', { class: 'fd-sous' }, 'Ce que le check-up a vu dans vos comptes et vos pièces · accompagne la fiche honoraires'))),
      h('section', { class: 'fd-client' },
        h('div', { class: 'fd-num' }, h('small', null, 'N°'), h('b', null, txt(c.numero) || (VIERGE ? '\u00a0' : '—'))),
        h('div', { class: 'fd-id' }, h('small', null, 'Entreprise'), h('b', null, c.raison_sociale || '\u00a0'),
          h('div', { class: 'fd-infos' }, infos.map(function (x) { return h('div', { key: x[0] }, h('small', null, x[0]), h('span', null, txt(x[1]) || (VIERGE ? '\u00a0' : '—'))); }))))];
    if (!a) {
      contenu.push(h('p', { class: 'fd-vide' }, 'Aucune analyse n’est encore enregistrée pour ce client. Déposez ses fichiers (balance, grand livre, '
        + 'ventes, achats, charges…) ou saisissez ses montants dans sa page, section « Analyse préalable », puis rouvrez cette fiche.'));
      return h('article', { class: 'fd' }, contenu);
    }
    contenu.push(
      bande('01', 'Situation générale', VIERGE ? 'Exercice ………… · balance, grand livre, pièces ou montants relevés'
        : 'Exercice ' + (ex || 'non lu') + ' · ' + (SOURCE[a.niveau] || a.niveau)),
      situation(f, a),
      bande('02', 'Année par année', VIERGE ? 'Une ligne par exercice' : f.annees.length > 1 ? f.annees.length + ' exercices analysés'
        : 'Un exercice analysé : analysez aussi les années précédentes pour comparer'),
      annees(f.annees),
      bande('03', 'Chiffre d’affaires et charges', (VIERGE ? 'Exercice …………' : 'Exercice ' + (ex || 'non lu')) + ' · en % du chiffre d’affaires'),
      chiffres(a),
      detailBloc(a),
      bande('05', 'Impôts et cotisations', 'Estimé · ' + (COL_COMPTA[a.niveau] || 'comptabilisé').toLowerCase() + ' · payé · reste dû · déclaré'),
      impots(a),
      fneBloc(a),
      bande('07', 'Points d’attention', 'Classés du plus urgent au moins urgent'),
      risques(a),
      bande('08', 'Conseils pour faire avancer l’entreprise', 'Tirés des chiffres de l’exercice'),
      conseils(a),
      bande('09', 'Ce que vous devez faire', 'Étapes dans l’ordre, avec l’application qui aide'),
      plan(a),
      bande('10', 'Les applications qui vous aident', 'Suite Flow DC Knowing · tarifs mensuels HT'),
      applications(f.applications),
      f.ca_reference ? h('div', { class: 'fd-base' }, h('b', null, 'Chiffre d’affaires retenu pour l’honoraire 2027 (exercice '
        + (f.ca_reference.exercice || '…………') + ')'), h('em', { class: VIERGE ? 'fd-blanc' : '' }, fmt(f.ca_reference.montant) || '\u00a0')) : null,
      codesQr(),
      h('div', { class: 'fd-signes' }, h('div', null, h('small', null, 'Le conseiller DC Knowing')), h('div', null, h('small', null, 'Le client'))),
      h('footer', { class: 'fd-pied' },
        h('span', null, 'Estimations : TVA 18 %, contributions employeur 2,8 % des salaires, impôt minimum. Montants calculés, à confirmer par le cabinet. '
          + 'Le déclaré est celui relevé sur e-impôts et e-CNPS.'),
        h('span', null, 'Établie le ' + (VIERGE ? '…… / …… / ………' : dateTxt(f.genere_le)) + (a.fichiers && a.fichiers.length ? ' · source : ' + a.fichiers.map(function (x) { return x.nom; }).join(', ') : ''))));
    return h('article', { class: 'fd' }, contenu);
  }

  // Codes QR imprimés sur chaque fiche : le portail du cabinet et le site de la journée porte ouverte.
  var QR = [
    ['assets/img/qr-portail-dck.svg', 'Portail du cabinet', 'portaildck.dc-knowing.com'],
    ['assets/img/qr-jpo-checkup.svg', 'Journée porte ouverte · check-up', 'jpo-checkup.vercel.app']];
  function codesQr() {
    return h('div', { class: 'fd-qr' }, QR.map(function (q) {
      return h('div', { key: q[0] }, h('img', { src: q[0], alt: 'Code QR : ' + q[2], width: 72, height: 72 }),
        h('span', null, h('b', null, q[1]), h('small', null, 'Scannez pour ouvrir ' + q[2])));
    }));
  }

  function situation(f, a) {
    var k = a.kpi || {}, v = a.valeurs || {};
    var tuiles = [['Chiffre d’affaires', fmt(k.ca), 'or'], ['Charges', fmt(k.charges)], ['Résultat', fmt(k.resultat), k.resultat < 0 ? 'noir' : ''],
      ['Trésorerie', fmt(v.tresorerie)], ['Reste dû à l’État et à la CNPS', fmt(k.reste_du_etat), k.reste_du_etat ? 'noir' : ''],
      ['Non déclaré', k.non_declare ? fmt(k.non_declare) : VIERGE ? '' : '—', k.non_declare ? 'noir' : '']];
    var eq = a.equilibre, notes = [];
    if (eq && !eq.ok) notes.push('Balance déséquilibrée de ' + fmt(Math.abs(eq.ecart)) + ' : chiffres à confirmer.');
    if (a.mouvements === false && a.niveau !== 'etats_financiers') notes.push('Balance en soldes seuls : les paiements de l’année ne sont pas visibles.');
    return h('div', { class: 'fd-sit' },
      VIERGE ? lignesVides(6) : h('ul', null, (f.situation || []).concat(notes).map(function (p, i) { return h('li', { key: i }, p); })),
      h('div', { class: 'fd-tuiles' }, tuiles.map(function (t) { return h('div', { key: t[0], class: 'fd-tuile ' + (t[2] || '') }, h('small', null, t[0]), h('b', null, t[1])); })));
  }

  function annees(liste) {
    var cols = [['Exercice'], ['Chiffre d’affaires', 1], ['Évolution', 1], ['Charges', 1], ['Résultat', 1], ['Trésorerie', 1], ['Impôts payés', 1], ['Reste dû', 1], ['Non déclaré', 1]];
    return h('table', { class: 'fd-annees' }, h('thead', null, h('tr', null, cols.map(function (c) { return h('th', { key: c[0], class: c[1] ? 'n' : '' }, c[0]); }))),
      h('tbody', null, liste.map(function (x, i) {
        return h('tr', { key: String(x.exercice) + i, class: VIERGE ? 'fd-vierge' : '' },
          h('td', null, h('b', null, txt(x.exercice) || (VIERGE ? '\u00a0' : '—')), h('span', { class: 'fd-note' }, NIVEAU_LECTURE[x.niveau] || '')),
          h('td', { class: 'n' }, fmt(x.ca)), h('td', { class: 'n' }, pct(x.evolution_ca_pct)), h('td', { class: 'n' }, fmt(x.charges)),
          h('td', { class: 'n' + (x.resultat < 0 ? ' fd-ko' : '') }, fmt(x.resultat)), h('td', { class: 'n' }, fmt(x.tresorerie)),
          h('td', { class: 'n' }, fmt(x.impots_payes)), h('td', { class: 'n' + (x.reste_du ? ' fd-ko' : '') }, fmt(x.reste_du)),
          h('td', { class: 'n' + (x.non_declare ? ' fd-ko' : '') }, x.non_declare ? fmt(x.non_declare) : VIERGE ? '' : '—'));
      })));
  }

  function chiffres(a) {
    var ca = (a.kpi || {}).ca;
    var origine = a.niveau === 'pieces' || a.niveau === 'saisie' || VIERGE;
    return h('table', { class: VIERGE ? 'fd-vierge' : '' }, h('thead', null, h('tr', null, h('th', null, 'Poste'), h('th', null, origine ? 'Origine' : 'Comptes'),
      h('th', { class: 'n' }, 'Montant'), h('th', { class: 'n' }, '% du CA'))),
      h('tbody', null, (a.chiffres || []).map(function (c) {
        var part = ca && c.montant !== null && ['ca', 'tresorerie', 'creances_clients', 'dettes_fournisseurs', 'dettes_fiscales', 'capitaux_propres', 'dettes_fiscales_sociales'].indexOf(c.code) < 0
          ? String(Math.round(1000 * c.montant / ca) / 10).replace('.', ',') + ' %' : '';
        return h('tr', { key: c.code }, h('td', null, c.code === 'ca' || c.code === 'resultat' ? h('b', null, c.libelle) : c.libelle),
          h('td', null, h('span', { class: 'fd-note' }, c.comptes)), h('td', { class: 'n' }, fmt(c.montant)), h('td', { class: 'n' }, part));
      })));
  }

  function partTxt(x) { return x === null || x === undefined ? '' : String(x).replace('.', ',') + ' %'; }

  // D'où vient l'argent, où il va : ce qui rapporte, les clients, les dépenses, les fournisseurs, avec la part de chacun.
  function detailBloc(a) {
    var blocs = a.detail || [];
    if (!blocs.length) return null;
    return h('section', { class: 'fd-garde' }, bande('04', 'D’où vient l’argent, où il va', VIERGE ? 'Exercice ………… · les plus gros montants et leur part'
      : 'Exercice ' + (((a.exercice || {}).annee) || 'non lu') + ' · les plus gros montants et leur part'),
      h('div', { class: 'fd-detail' }, blocs.map(function (b) {
        var lignes = VIERGE ? [0, 1, 2, 3].map(function () { return { libelle: '', montant: null, part: null }; }) : b.lignes;
        return h('div', { key: b.code },
          h('b', null, b.titre), VIERGE ? null : h('small', { class: 'fd-note' }, b.source + ' · total ' + fmt(b.total)),
          h('table', { class: VIERGE ? 'fd-vierge' : '' }, h('tbody', null, lignes.map(function (l, i) {
            return h('tr', { key: i }, h('td', null, l.autres ? h('i', null, l.libelle) : l.libelle || '\u00a0'), h('td', { class: 'n' }, fmt(l.montant)),
              h('td', { class: 'fd-pbar' }, l.part ? h('div', { class: 'fd-jauge' }, h('i', { style: 'width:' + Math.min(100, l.part) + '%' })) : null),
              h('td', { class: 'n' }, partTxt(l.part)));
          }))));
      })));
  }

  function conseils(a) {
    var c = a.conseils || [];
    if (!c.length) return VIERGE ? lignesVides(6) : h('p', { class: 'fd-vide' }, 'Pas de conseil particulier tiré des éléments analysés.');
    var liste = h('ol', { class: 'fd-conseils' }, c.map(function (x) { return h('li', { key: x.code }, h('b', null, x.titre), h('p', null, x.detail)); }));
    return VIERGE ? [liste, lignesVides(5)] : liste;
  }

  function impots(a) {
    var f = a.fiscal || [];
    if (!f.length) return h('p', { class: 'fd-vide' }, 'Le détail des impôts demande la balance ou le grand livre (les états financiers seuls ne le donnent pas).');
    return h('table', { class: VIERGE ? 'fd-vierge' : '' },
      h('thead', null, h('tr', null, ['Impôt', 'Estimé', COL_COMPTA[a.niveau] || 'Comptabilisé', 'Payé', 'Reste dû', 'Déclaré', 'Statut'].map(function (t, i) {
        return h('th', { key: t, class: i && i < 6 ? 'n' : '' }, t);
      }))),
      h('tbody', null, f.map(function (x) {
        return h('tr', { key: x.code },
          h('td', null, h('b', null, x.impot)), h('td', { class: 'n' }, x.theorique === null && !VIERGE ? '—' : fmt(x.theorique)), h('td', { class: 'n' }, fmt(x.comptabilise)),
          h('td', { class: 'n' }, fmt(x.paye)), h('td', { class: 'n' + (x.reste_du ? ' fd-ko' : '') }, fmt(x.reste_du)), h('td', { class: 'n' }, fmt(x.declare)),
          h('td', null, x.statut ? h('span', { class: 'fd-statut s-' + x.statut }, STATUT_DECL[x.statut] || x.statut) : null));
      })));
  }

  function fneBloc(a) {
    var f = a.fne || {};
    if (!f.ca_ht && !VIERGE) return null;
    var couverture = VIERGE ? '' : f.couverture_pct === undefined ? 'à vérifier' : String(f.couverture_pct).replace('.', ',') + ' % (' + (FNE[f.statut] || f.statut) + ')';
    return [bande('06', 'Facture normalisée électronique (FNE)', 'Ventes et achats couverts par une FNE'),
      h('div', { class: 'fd-tuiles', style: 'grid-template-columns:repeat(4,1fr)' },
        h('div', { class: 'fd-tuile' }, h('small', null, 'CA hors taxes'), h('b', null, fmt(f.ca_ht))),
        h('div', { class: 'fd-tuile' }, h('small', null, 'CA facturé en FNE'), h('b', null, fmt(f.ca_fne))),
        h('div', { class: 'fd-tuile' + (f.statut === 'ecart' ? ' noir' : '') }, h('small', null, 'Part couverte'), h('b', null, couverture)),
        h('div', { class: 'fd-tuile' }, h('small', null, 'Achats et services à couvrir par une FNE fournisseur'), h('b', null, fmt(f.charges_concernees))))];
  }

  function risques(a) {
    var r = (a.risques || []).slice(0, 10);
    if (VIERGE) return lignesVides(6);
    if (!r.length) return h('p', { class: 'fd-vide' }, 'Aucun point d’attention repéré dans les éléments analysés.');
    return h('div', { class: 'fd-risques' }, r.map(function (x) {
      return h('div', { key: x.code, class: 'fd-risque n-' + x.niveau }, h('b', null, x.titre + (x.montant ? ' · ' + fmt(x.montant) : '')), h('p', null, x.detail));
    }));
  }

  function plan(a) {
    return h('ol', { class: 'fd-plan' }, (a.plan || []).map(function (e) {
      return h('li', { key: e.code }, h('span', { class: 'fd-ordre' }, e.ordre), h('span', { class: 'fd-case' + (e.statut === 'fait' ? ' on' : '') }),
        h('div', null, h('b', null, e.titre), e.appli ? h('span', { class: 'fd-appli' }, e.appli) : null, h('p', null, e.detail)),
        h('span', null, e.statut ? h('span', { class: 'fd-statut s-' + e.statut }, STATUT_ETAPE[e.statut] || e.statut) : null));
    }));
  }

  function applications(liste) {
    return h('div', { class: 'fd-apps' }, (liste || []).map(function (x) {
      return h('div', { key: x.code, class: 'fd-app' + (x.utile_pour.length ? ' utile' : '') },
        h('div', null, h('b', null, x.nom), h('p', null, x.description),
          x.utile_pour.length ? h('em', null, 'Pour : ' + x.utile_pour.join(' · ')) : null),
        h('div', { class: 'fd-prix' }, x.prix_mensuel === null || x.prix_mensuel === undefined ? h('span', null, '……… F') : fmt(x.prix_mensuel), h('i', null, 'par mois HT')));
    }));
  }

  var racine = document.getElementById('app');
  if (racine) P.render(h(Fiche, null), racine);
})();
