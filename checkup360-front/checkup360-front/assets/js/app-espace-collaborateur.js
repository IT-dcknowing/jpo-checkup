/*!
 * app-espace-collaborateur.js — Parcours JPO : l'espace de chaque collaborateur du cabinet.
 * Connexion par identifiant et mot de passe remis par le super admin ; le collaborateur voit les entreprises qui lui sont
 * attribuées, peut en prendre une libre, ouvre le check-up (page client du portefeuille) et passe à la suivante.
 * Rendu Preact sans gabarit (la CSP interdit les scripts en ligne).
 */
(function () {
  'use strict';
  var P = window.preact, h = P.h, J = window.CheckupAPI && window.CheckupAPI.jpo, ST = window.JPO_STATUTS;

  function norm(v) { return String(v == null ? '' : v).toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, ''); }
  function ouvrir(id) { window.location.href = 'portefeuille.html#client/' + encodeURIComponent(id); }

  function App() {
    P.Component.call(this);
    this.state = { etat: 'chargement', d: null, identifiant: '', mdp: '', q: '', voirTermines: false, msg: '', err: '', occupe: false };
  }
  App.prototype = Object.create(P.Component.prototype);
  App.prototype.constructor = App;
  App.prototype.componentDidMount = function () { this.charger(); };

  App.prototype.echec = function (e) {
    if (e && e.status === 401) return this.setState({ etat: 'connexion', occupe: false, d: null, err: this.state.etat === 'pret' ? 'Votre session a pris fin : reconnectez-vous.' : '' });
    this.setState({ err: (e && e.message) || 'Une erreur est survenue.', msg: '', occupe: false });
  };
  App.prototype.charger = function () {
    var self = this;
    if (!J) return this.setState({ etat: 'connexion', err: 'Page incomplète : rechargez-la.' });
    return J.espace().then(function (d) { self.setState({ etat: 'pret', d: d, occupe: false }); }).catch(function (e) { self.echec(e); });
  };
  App.prototype.action = function (promesse, msg, apres) {
    var self = this;
    this.setState({ occupe: true, err: '', msg: '' });
    return promesse.then(function (d) {
      self.setState({ etat: 'pret', d: d, occupe: false, msg: msg || '' });
      if (apres) apres(d);
    }).catch(function (e) { self.echec(e); });
  };

  App.prototype.connecter = function (e) {
    e.preventDefault();
    var self = this, s = this.state;
    if (!s.identifiant.trim() || !s.mdp) return this.setState({ err: 'Saisissez votre identifiant et votre mot de passe.' });
    this.setState({ occupe: true, err: '' });
    J.connexion(s.identifiant.trim().toLowerCase(), s.mdp).then(function () {
      self.setState({ mdp: '' });
      return self.charger();
    }).catch(function (er) {
      self.setState({ occupe: false, mdp: '', err: er && er.status === 401 ? 'Identifiant ou mot de passe incorrect.' : (er && er.message) || 'Connexion impossible.' });
    });
  };
  App.prototype.deconnecter = function () {
    var self = this;
    J.deconnexion().catch(function () {}).then(function () { self.setState({ etat: 'connexion', d: null, msg: 'Vous êtes déconnecté.', err: '' }); });
  };
  App.prototype.terminer = function (c) {
    this.action(J.statut(c.id, 'termine'), c.raison_sociale + ' est terminée. Voici l’entreprise suivante.');
  };
  App.prototype.reprendre = function (c) { this.action(J.statut(c.id, 'en_cours'), c.raison_sociale + ' est de nouveau en cours.'); };
  App.prototype.rendre = function (c) {
    if (!window.confirm('Rendre ' + c.raison_sociale + ' ? Elle redevient libre pour les autres collaborateurs.')) return;
    this.action(J.rendre(c.id), c.raison_sociale + ' est de nouveau libre.');
  };
  App.prototype.prendre = function (c, puisOuvrir) {
    this.action(J.prendre(c.id), c.raison_sociale + ' est ajoutée à votre portefeuille.', puisOuvrir ? function () { ouvrir(c.id); } : null);
  };

  App.prototype.carte = function (c, principale) {
    var self = this, s = this.state;
    return h('div', { class: 'cj-carte ' + c.statut, key: c.id },
      h('div', { class: 'cj-info' }, h('b', null, c.raison_sociale), ' ', h('span', { class: 'cj-st ' + c.statut }, ST[c.statut] || c.statut),
        c.venu ? h('span', { class: 'cj-st termine', style: 'margin-left:6px' }, 'Venu à la JPO') : null,
        h('span', { class: 'note' }, [c.numero ? 'N° ' + c.numero : '', c.telephone || '', c.secteur || '', c.jour_prevu ? 'Prévu le ' + c.jour_prevu : '']
          .filter(Boolean).join(' · ') || ' '),
        c.attribue_par_moi ? h('span', { class: 'note' }, 'Prise par vous') : null),
      h('span', { class: 'cj-actions' },
        h('button', { type: 'button', class: principale ? 'btn btn-p' : 'btn btn-p btn-sm', disabled: s.occupe, onClick: function () { ouvrir(c.id); } },
          c.statut === 'termine' ? 'Revoir le check-up' : 'Ouvrir le check-up'),
        c.statut !== 'termine' ? h('button', { type: 'button', class: principale ? 'btn btn-a' : 'btn btn-a btn-sm', disabled: s.occupe, onClick: function () { self.terminer(c); } },
          'Terminé, entreprise suivante') : h('button', { type: 'button', class: 'btn btn-g btn-sm', disabled: s.occupe, onClick: function () { self.reprendre(c); } }, 'Reprendre'),
        c.attribue_par_moi && c.statut !== 'termine' ? h('button', { type: 'button', class: 'btn btn-g btn-sm', disabled: s.occupe, onClick: function () { self.rendre(c); } }, 'Rendre') : null));
  };

  App.prototype.renderEspace = function () {
    var self = this, s = this.state, d = s.d, mes = d.entreprises || [], n = d.compte || {};
    var ouvertes = mes.filter(function (c) { return c.statut !== 'termine'; });
    var termines = mes.filter(function (c) { return c.statut === 'termine'; });
    var suivante = ouvertes[0], q = norm(s.q);
    var libres = (d.libres || []).filter(function (c) { return !q || norm([c.raison_sociale, c.collaborateur].join(' ')).indexOf(q) >= 0; });
    return h('div', null,
      h('div', { class: 'pf-top' }, h('h1', null, 'Bonjour ' + d.collaborateur.nom),
        h('span', { class: 'muted', style: 'font-size:13px' }, (n.en_cours || 0) + ' en cours · ' + (n.a_faire || 0) + ' à faire · ' + (n.termine || 0) + ' terminée(s)'),
        h('button', { type: 'button', class: 'btn btn-g btn-sm', onClick: function () { self.deconnecter(); } }, 'Se déconnecter')),
      s.err ? h('div', { class: 'pf-erreur', role: 'alert' }, s.err) : null,
      s.msg ? h('div', { class: 'pf-info', role: 'status' }, s.msg) : null,
      suivante ? h('div', { class: 'cj-suivant' }, h('h2', { style: 'margin:0 0 10px;font-size:17px' }, suivante.statut === 'en_cours' ? 'À reprendre' : 'Entreprise suivante'),
        this.carte(suivante, true))
        : h('div', { class: 'cj-suivant' }, h('h2', { style: 'margin:0 0 6px;font-size:17px' }, mes.length ? 'Toutes vos entreprises sont terminées' : 'Aucune entreprise attribuée pour l’instant'),
          h('p', { class: 'muted', style: 'margin:0' }, 'Prenez une entreprise libre ci-dessous, ou demandez au super admin de vous en attribuer.')),
      ouvertes.length > 1 ? [h('h2', { class: 'cj-sous' }, 'Mes entreprises à traiter (' + ouvertes.length + ')'), ouvertes.slice(1).map(function (c) { return self.carte(c); })] : null,
      termines.length ? [h('h2', { class: 'cj-sous' }, 'Terminées (' + termines.length + ') ',
        h('button', { type: 'button', class: 'btn btn-g btn-sm', onClick: function () { self.setState({ voirTermines: !s.voirTermines }); } }, s.voirTermines ? 'Masquer' : 'Afficher')),
        s.voirTermines ? termines.map(function (c) { return self.carte(c); }) : null] : null,
      h('h2', { class: 'cj-sous' }, 'Prendre une entreprise libre (' + (d.libres || []).length + ')'),
      h('div', { class: 'pf-filtres' }, h('input', { class: 'in', type: 'search', placeholder: 'Rechercher une entreprise libre…', value: s.q, 'aria-label': 'Rechercher une entreprise libre',
        onInput: function (e) { self.setState({ q: e.target.value }); } })),
      libres.slice(0, 40).map(function (c) {
        return h('div', { class: 'cj-carte', key: c.id },
          h('div', { class: 'cj-info' }, h('b', null, c.raison_sociale), c.venu ? h('span', { class: 'cj-st termine', style: 'margin-left:6px' }, 'Venu à la JPO') : null,
            h('span', { class: 'note' }, [c.collaborateur ? 'Colonne collaborateur : ' + c.collaborateur : '', c.jour_prevu ? 'Prévu le ' + c.jour_prevu : ''].filter(Boolean).join(' · ') || ' ')),
          h('span', { class: 'cj-actions' },
            h('button', { type: 'button', class: 'btn btn-g btn-sm', disabled: s.occupe, onClick: function () { self.prendre(c); } }, 'Prendre'),
            h('button', { type: 'button', class: 'btn btn-p btn-sm', disabled: s.occupe, onClick: function () { self.prendre(c, true); } }, 'Prendre et ouvrir')));
      }),
      libres.length > 40 ? h('p', { class: 'muted' }, (libres.length - 40) + ' autres : précisez la recherche.') : null,
      !libres.length ? h('p', { class: 'muted' }, q ? 'Aucune entreprise libre ne correspond.' : 'Aucune entreprise libre.') : null);
  };

  App.prototype.renderConnexion = function () {
    var self = this, s = this.state;
    return h('form', { class: 'card pf-sec', style: 'max-width:460px;margin:40px auto', onSubmit: function (e) { self.connecter(e); } },
      h('h2', null, 'Espace collaborateur'),
      h('p', { class: 'muted', style: 'font-size:13px;margin-top:-6px' }, 'Identifiant et mot de passe remis par le super admin du cabinet.'),
      s.err ? h('div', { class: 'pf-erreur', role: 'alert' }, s.err) : null,
      s.msg ? h('div', { class: 'pf-info', role: 'status' }, s.msg) : null,
      h('div', { class: 'cj-ligne', style: 'flex-direction:column;align-items:stretch' },
        h('label', null, 'Identifiant', h('input', { class: 'in', value: s.identifiant, autocomplete: 'username', autocapitalize: 'none', spellcheck: false,
          onInput: function (e) { self.setState({ identifiant: e.target.value }); } })),
        h('label', null, 'Mot de passe', h('input', { class: 'in', type: 'password', value: s.mdp, autocomplete: 'current-password',
          onInput: function (e) { self.setState({ mdp: e.target.value }); } })),
        h('button', { type: 'submit', class: 'btn btn-p', disabled: s.occupe }, s.occupe ? 'Connexion…' : 'Se connecter')),
      h('p', { class: 'muted', style: 'font-size:12px;margin:14px 0 0' }, 'Conseiller ou super admin ? ', h('a', { href: 'conseiller.html' }, 'Connexion conseiller')));
  };

  App.prototype.render = function () {
    var s = this.state, corps;
    var onglets = s.etat === 'pret' ? [{ href: 'espace-collaborateur.html', texte: 'Mon espace', on: true }, { href: 'portefeuille.html', texte: 'Mes entreprises (liste)' }]
      : [{ href: 'espace-collaborateur.html', texte: 'Espace collaborateur', on: true }];
    if (s.etat === 'chargement') corps = s.err ? h('div', { class: 'pf-erreur', role: 'alert' }, s.err) : h('p', { class: 'muted' }, 'Chargement…');
    else if (s.etat === 'connexion') corps = this.renderConnexion();
    else corps = this.renderEspace();
    return h('div', null, window.JPO_ENTETE(h, onglets), h('main', { class: 'pf' }, corps));
  };

  P.render(h(App), document.getElementById('app'));
})();
