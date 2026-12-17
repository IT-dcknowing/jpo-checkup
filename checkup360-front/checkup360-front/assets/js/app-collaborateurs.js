/*!
 * app-collaborateurs.js — Parcours JPO, réservé au super admin (compte conseiller du cabinet).
 * Créer les comptes des collaborateurs, leur remettre un mot de passe (montré une seule fois), attribuer les entreprises
 * du portefeuille à chacun, ou pré-remplir d'après la colonne « Collaborateur » du portefeuille.
 * Rendu Preact sans gabarit (la CSP interdit les scripts en ligne).
 */
(function () {
  'use strict';
  var P = window.preact, h = P.h, J = window.CheckupAPI && window.CheckupAPI.jpo, ST = window.JPO_STATUTS;

  function vide() { return { identifiant: '', nom: '', mot_de_passe: '', noms: '' }; }
  function txt(v) { return v == null ? '' : String(v); }
  function norm(v) { return txt(v).toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, ''); }
  function quand(iso) {
    if (!iso) return 'jamais';
    var d = new Date(iso);
    return isNaN(d) ? iso : d.toLocaleDateString('fr-FR') + ' ' + d.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
  }

  function App() {
    P.Component.call(this);
    this.state = { etat: 'chargement', collabs: [], clients: [], min: 12, form: vide(), montre: null, sel: {}, q: '', filtre: 'tous',
      cible: '', msg: '', err: '', occupe: false };
  }
  App.prototype = Object.create(P.Component.prototype);
  App.prototype.constructor = App;
  App.prototype.componentDidMount = function () { this.charger(); };

  App.prototype.echec = function (e) {
    if (e && e.status === 401) return this.setState({ etat: 'connexion', occupe: false });
    if (e && e.status === 403 && this.state.etat === 'chargement') return this.setState({ etat: 'interdit', occupe: false, err: e.message });
    this.setState({ err: (e && e.message) || 'Une erreur est survenue.', msg: '', occupe: false });
  };
  App.prototype.donnees = function (d, extra) {
    this.setState(Object.assign({ etat: 'pret', collabs: d.collaborateurs || [], clients: d.clients || [], min: d.mot_de_passe_min || 12, occupe: false }, extra || {}));
  };
  App.prototype.charger = function () {
    var self = this;
    if (!J) return this.setState({ etat: 'connexion' });
    return J.collaborateurs().then(function (d) { self.donnees(d); }).catch(function (e) { self.echec(e); });
  };
  App.prototype.action = function (promesse, msg, apres) {
    var self = this;
    this.setState({ occupe: true, err: '', msg: '' });
    return promesse.then(function (r) {
      self.setState({ occupe: false, msg: typeof msg === 'function' ? msg(r) : msg || '' });
      if (apres) apres(r);
      return self.charger();
    }).catch(function (e) { self.echec(e); });
  };

  App.prototype.majForm = function (k, v) { this.setState({ form: Object.assign({}, this.state.form, (function () { var o = {}; o[k] = v; return o; })()) }); };
  App.prototype.generer = function () {
    var self = this;
    J.motDePasse().then(function (r) { self.majForm('mot_de_passe', r.mot_de_passe); }).catch(function (e) { self.echec(e); });
  };
  App.prototype.creer = function (e) {
    e.preventDefault();
    var self = this, f = this.state.form;
    if (!f.identifiant.trim() || !f.nom.trim()) return this.setState({ err: 'Renseignez le nom et l’identifiant de connexion.' });
    if (f.mot_de_passe.length < this.state.min) return this.setState({ err: 'Le mot de passe doit faire ' + this.state.min + ' caractères au moins (bouton « Générer »).' });
    this.action(J.creer({ identifiant: f.identifiant.trim().toLowerCase(), nom: f.nom.trim(), mot_de_passe: f.mot_de_passe, noms_portefeuille: f.noms }),
      'Compte créé. Remettez l’identifiant et le mot de passe au collaborateur.',
      function (c) { self.setState({ form: vide(), montre: { nom: c.nom, identifiant: c.identifiant, mot_de_passe: f.mot_de_passe } }); });
  };
  App.prototype.basculer = function (c) {
    this.action(J.modifier(c.id, { actif: !c.actif }), c.actif ? c.nom + ' est désactivé : sa session est fermée.' : c.nom + ' est réactivé.');
  };
  App.prototype.nouveauMdp = function (c) {
    var self = this;
    if (!window.confirm('Donner un nouveau mot de passe à ' + c.nom + ' ? L’ancien ne marchera plus et sa session ouverte sera fermée.')) return;
    J.motDePasse().then(function (r) {
      self.action(J.modifier(c.id, { mot_de_passe: r.mot_de_passe }), 'Nouveau mot de passe enregistré.',
        function () { self.setState({ montre: { nom: c.nom, identifiant: c.identifiant, mot_de_passe: r.mot_de_passe } }); });
    }).catch(function (e) { self.echec(e); });
  };
  App.prototype.noms = function (c) {
    var v = window.prompt('Noms écrits pour ' + c.nom + ' dans la colonne « Collaborateur » du portefeuille (séparés par des virgules).\n'
      + 'Ils servent au bouton « Pré-remplir ».', (c.noms_portefeuille || []).join(', '));
    if (v === null) return;
    this.action(J.modifier(c.id, { noms_portefeuille: v }), 'Noms enregistrés.');
  };
  App.prototype.supprimer = function (c) {
    if (!window.confirm('Supprimer le compte de ' + c.nom + ' ? Ses ' + c.nb_entreprises + ' entreprise(s) redeviennent libres ; '
      + 'les fiches et analyses déjà saisies restent sur chaque client.')) return;
    this.action(J.supprimer(c.id), 'Compte supprimé.');
  };
  App.prototype.ids = function () { var s = this.state.sel; return Object.keys(s).filter(function (k) { return s[k]; }); };
  App.prototype.attribuer = function (cible) {
    var self = this, ids = this.ids();
    if (!ids.length) return this.setState({ err: 'Cochez d’abord les entreprises.' });
    if (cible === undefined) {
      if (!this.state.cible) return this.setState({ err: 'Choisissez le collaborateur.' });
      cible = this.state.cible;
    }
    var nom = cible ? (this.state.collabs.filter(function (c) { return c.id === cible; })[0] || {}).nom : null;
    this.action(J.attribuer(ids, cible), nom ? ids.length + ' entreprise(s) attribuée(s) à ' + nom + '.' : ids.length + ' entreprise(s) remise(s) en libre.',
      function () { self.setState({ sel: {} }); });
  };
  App.prototype.preRemplir = function () {
    if (!window.confirm('Attribuer chaque entreprise libre au collaborateur dont le nom est écrit dans sa colonne « Collaborateur » ? '
      + 'Les entreprises déjà attribuées ne bougent pas.')) return;
    this.action(J.preRemplir(), function (r) { return r.pre_remplies + ' entreprise(s) pré-remplie(s) d’après la colonne « Collaborateur ».'; });
  };

  App.prototype.visibles = function () {
    var s = this.state, q = norm(s.q);
    return s.clients.filter(function (c) {
      var a = c.attribution;
      if (s.filtre === 'libres' && a) return false;
      if (s.filtre === 'attribuees' && !a) return false;
      if (s.filtre !== 'tous' && s.filtre !== 'libres' && s.filtre !== 'attribuees' && (!a || a.collaborateur_id !== s.filtre)) return false;
      return !q || norm([c.raison_sociale, c.numero, c.telephone, c.ncc, c.collaborateur, a && a.collaborateur].join(' ')).indexOf(q) >= 0;
    });
  };

  App.prototype.renderCreation = function () {
    var self = this, s = this.state, f = s.form;
    function ch(lib, k, opts) {
      opts = opts || {};
      return h('label', null, lib, h('input', { class: 'in', value: f[k], placeholder: opts.ph || '', autocomplete: opts.ac || 'off', type: opts.type || 'text',
        onInput: function (e) { self.majForm(k, e.target.value); } }));
    }
    return h('form', { class: 'card pf-sec', onSubmit: function (e) { self.creer(e); } },
      h('h2', null, 'Créer un collaborateur'),
      h('div', { class: 'cj-ligne' }, ch('Nom affiché', 'nom', { ph: 'Awa Koné' }), ch('Identifiant de connexion', 'identifiant', { ph: 'awa.kone' }),
        h('label', null, 'Mot de passe (' + s.min + ' caractères au moins)',
          h('span', { style: 'display:flex;gap:6px' },
            h('input', { class: 'in', value: f.mot_de_passe, autocomplete: 'new-password', spellcheck: false, onInput: function (e) { self.majForm('mot_de_passe', e.target.value); } }),
            h('button', { type: 'button', class: 'btn btn-g btn-sm', onClick: function () { self.generer(); } }, 'Générer')))),
      h('div', { class: 'cj-ligne', style: 'margin-top:12px' },
        ch('Noms dans la colonne « Collaborateur » du portefeuille (facultatif, séparés par des virgules)', 'noms', { ph: 'Awa, A. Koné' }),
        h('button', { type: 'submit', class: 'btn btn-p', disabled: s.occupe }, 'Créer le compte')),
      h('p', { class: 'muted', style: 'font-size:13px;margin:10px 0 0' },
        'Le mot de passe est chiffré dès l’enregistrement : il ne sera plus jamais affiché. Notez-le pour le remettre au collaborateur.'));
  };

  App.prototype.renderCollabs = function () {
    var self = this, s = this.state;
    if (!s.collabs.length) return h('div', { class: 'card pf-sec' }, h('h2', null, 'Collaborateurs'), h('p', { class: 'muted' }, 'Aucun collaborateur pour l’instant.'));
    return h('div', { class: 'card pf-sec' }, h('h2', null, 'Collaborateurs (' + s.collabs.length + ')'),
      h('div', { class: 'cj-defile' }, h('table', null,
        h('thead', null, h('tr', null, ['Collaborateur', 'Entreprises', 'Avancement', 'Dernière connexion', ''].map(function (t) { return h('th', { style: 'text-align:left;padding:8px 12px' }, t); }))),
        h('tbody', null, s.collabs.map(function (c) {
          var p = c.par_statut || {};
          return h('tr', { key: c.id, style: c.actif ? '' : 'opacity:.6' },
            h('td', null, h('b', null, c.nom), h('span', { class: 'note' }, c.identifiant + (c.actif ? '' : ' · désactivé')),
              (c.noms_portefeuille || []).length ? h('span', { class: 'note' }, 'Portefeuille : ' + c.noms_portefeuille.join(', ')) : null),
            h('td', null, c.nb_entreprises),
            h('td', null, h('span', { class: 'cj-st termine' }, (p.termine || 0) + ' terminée(s)'), ' ',
              h('span', { class: 'cj-st en_cours' }, (p.en_cours || 0) + ' en cours'), ' ', h('span', { class: 'cj-st a_faire' }, (p.a_faire || 0) + ' à faire')),
            h('td', null, quand(c.derniere_connexion)),
            h('td', null, h('span', { class: 'cj-actions' },
              h('button', { type: 'button', class: 'btn btn-g btn-sm', disabled: s.occupe, onClick: function () { self.setState({ filtre: c.id }); } }, 'Voir ses entreprises'),
              h('button', { type: 'button', class: 'btn btn-g btn-sm', disabled: s.occupe, onClick: function () { self.nouveauMdp(c); } }, 'Nouveau mot de passe'),
              h('button', { type: 'button', class: 'btn btn-g btn-sm', disabled: s.occupe, onClick: function () { self.noms(c); } }, 'Noms portefeuille'),
              h('button', { type: 'button', class: 'btn btn-g btn-sm', disabled: s.occupe, onClick: function () { self.basculer(c); } }, c.actif ? 'Désactiver' : 'Réactiver'),
              h('button', { type: 'button', class: 'btn btn-g btn-sm', disabled: s.occupe, onClick: function () { self.supprimer(c); } }, 'Supprimer'))));
        })))));
  };

  App.prototype.renderAttributions = function () {
    var self = this, s = this.state, liste = this.visibles(), n = this.ids().length;
    var actifs = s.collabs.filter(function (c) { return c.actif; });
    var tousCoches = liste.length > 0 && liste.every(function (c) { return s.sel[c.id]; });
    var libres = s.clients.filter(function (c) { return !c.attribution; }).length;
    return h('div', { class: 'card pf-sec' },
      h('h2', null, 'Attribuer les entreprises du portefeuille'),
      h('p', { class: 'muted', style: 'font-size:13px;margin-top:-6px' }, s.clients.length + ' entreprises, ' + libres + ' libres. '
        + 'Un collaborateur voit seulement les siennes ; il peut aussi prendre lui-même une entreprise libre.'),
      h('div', { class: 'pf-filtres' },
        h('input', { class: 'in', type: 'search', placeholder: 'Rechercher une entreprise, un téléphone, un collaborateur…', value: s.q, 'aria-label': 'Rechercher',
          onInput: function (e) { self.setState({ q: e.target.value }); } }),
        h('select', { class: 'in', style: 'flex:0 0 auto;min-width:200px', value: s.filtre, 'aria-label': 'Filtre', onChange: function (e) { self.setState({ filtre: e.target.value }); } },
          [h('option', { value: 'tous' }, 'Toutes les entreprises'), h('option', { value: 'libres' }, 'Libres'), h('option', { value: 'attribuees' }, 'Attribuées')]
            .concat(s.collabs.map(function (c) { return h('option', { value: c.id }, 'De ' + c.nom); }))),
        h('button', { type: 'button', class: 'btn btn-a btn-sm', disabled: s.occupe || !actifs.length, onClick: function () { self.preRemplir(); } },
          'Pré-remplir d’après la colonne « Collaborateur »')),
      h('div', { class: 'pf-filtres' },
        h('b', { style: 'font-size:13px' }, n + ' cochée(s)'),
        h('select', { class: 'in', style: 'flex:0 0 auto;min-width:220px', value: s.cible, 'aria-label': 'Collaborateur cible', onChange: function (e) { self.setState({ cible: e.target.value }); } },
          [h('option', { value: '' }, 'Choisir le collaborateur…')].concat(actifs.map(function (c) { return h('option', { value: c.id }, c.nom); }))),
        h('button', { type: 'button', class: 'btn btn-p btn-sm', disabled: s.occupe || !n, onClick: function () { self.attribuer(); } }, 'Attribuer'),
        h('button', { type: 'button', class: 'btn btn-g btn-sm', disabled: s.occupe || !n, onClick: function () { self.attribuer(null); } }, 'Remettre en libre'),
        n ? h('button', { type: 'button', class: 'btn btn-g btn-sm', onClick: function () { self.setState({ sel: {} }); } }, 'Tout décocher') : null),
      h('div', { class: 'cj-defile' }, h('table', null,
        h('thead', null, h('tr', null,
          h('th', { style: 'width:36px;padding:8px 12px' }, h('input', { type: 'checkbox', checked: tousCoches, 'aria-label': 'Tout cocher',
            onChange: function (e) { var sel = Object.assign({}, s.sel); liste.forEach(function (c) { sel[c.id] = e.target.checked; }); self.setState({ sel: sel }); } })),
          ['Entreprise', 'Colonne « Collaborateur »', 'Attribuée à', 'Avancement'].map(function (t) { return h('th', { style: 'text-align:left;padding:8px 12px' }, t); }))),
        h('tbody', null, liste.map(function (c) {
          var a = c.attribution;
          return h('tr', { key: c.id },
            h('td', null, h('input', { type: 'checkbox', checked: !!s.sel[c.id], 'aria-label': 'Cocher ' + c.raison_sociale,
              onChange: function (e) { var sel = Object.assign({}, s.sel); sel[c.id] = e.target.checked; self.setState({ sel: sel }); } })),
            h('td', null, h('a', { href: 'portefeuille.html#client/' + c.id }, c.raison_sociale), c.numero ? h('span', { class: 'note' }, 'N° ' + c.numero) : null),
            h('td', null, txt(c.collaborateur) || h('span', { class: 'muted' }, '—')),
            h('td', null, a ? a.collaborateur || '—' : h('span', { class: 'cj-st libre' }, 'Libre')),
            h('td', null, a ? h('span', { class: 'cj-st ' + a.statut }, ST[a.statut] || a.statut) : null));
        }))),
        liste.length ? null : h('p', { class: 'muted' }, 'Aucune entreprise ne correspond.')));
  };

  App.prototype.render = function () {
    var self = this, s = this.state, corps;
    var onglets = [{ href: 'portefeuille.html', texte: 'Parcours JPO : portefeuille' }, { href: 'collaborateurs.html', texte: 'Collaborateurs', on: true }];
    if (s.etat === 'chargement') corps = s.err ? h('div', { class: 'pf-erreur', role: 'alert' }, s.err) : h('p', { class: 'muted' }, 'Chargement…');
    else if (s.etat === 'connexion') corps = h('div', { class: 'card pf-sec', style: 'max-width:560px;margin:40px auto' },
      h('h2', null, 'Connexion requise'),
      h('p', null, 'Cette page est réservée au super admin : connectez-vous à l’espace conseiller, puis revenez ici.'),
      h('p', { class: 'muted', style: 'font-size:13px' }, 'Vous êtes collaborateur ? Votre espace est sur une autre page.'),
      h('span', { class: 'cj-actions' }, h('a', { class: 'btn btn-p', href: 'conseiller.html' }, 'Se connecter (conseiller)'),
        h('a', { class: 'btn btn-g', href: 'espace-collaborateur.html' }, 'Espace collaborateur')));
    else if (s.etat === 'interdit') corps = h('div', { class: 'card pf-sec', style: 'max-width:560px;margin:40px auto' },
      h('h2', null, 'Réservé au super admin'), h('p', null, s.err || 'Votre compte ne peut pas gérer les collaborateurs.'),
      h('a', { class: 'btn btn-g', href: 'portefeuille.html' }, '← Portefeuille'));
    else corps = h('div', null,
      h('div', { class: 'pf-top' }, h('h1', null, 'Collaborateurs du cabinet'),
        h('span', { class: 'muted', style: 'font-size:13px' }, 'Chaque collaborateur se connecte sur la page « Espace collaborateur » et ne voit que ses entreprises.')),
      s.err ? h('div', { class: 'pf-erreur', role: 'alert' }, s.err) : null,
      s.msg ? h('div', { class: 'pf-info', role: 'status' }, s.msg) : null,
      s.montre ? h('div', { class: 'cj-mdp', role: 'status' },
        h('p', { style: 'margin:0 0 6px' }, h('b', null, s.montre.nom), ' : identifiant ', h('code', null, s.montre.identifiant), ', mot de passe ', h('code', null, s.montre.mot_de_passe)),
        h('p', { class: 'muted', style: 'margin:0 0 8px;font-size:13px' }, 'Affiché une seule fois. Connexion sur la page « Espace collaborateur » ('
          + window.location.origin + '/espace-collaborateur.html).'),
        h('button', { type: 'button', class: 'btn btn-g btn-sm', onClick: function () { self.setState({ montre: null }); } }, 'C’est noté, masquer')) : null,
      this.renderCreation(), this.renderCollabs(), this.renderAttributions());
    return h('div', null, window.JPO_ENTETE(h, onglets), h('main', { class: 'pf' }, corps));
  };

  P.render(h(App), document.getElementById('app'));
})();
