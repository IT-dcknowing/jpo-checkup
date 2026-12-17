/*!
 * api-collaborateurs.js — Parcours JPO : comptes des collaborateurs du cabinet et attribution des entreprises.
 * Fichier séparé d'api.js pour ne pas toucher à la route standard. Expose window.CheckupAPI.jpo.
 * Les sessions passent par des cookies HttpOnly posés par le serveur (illisibles ici) ; l'en-tête X-Checkup protège
 * les écritures contre les requêtes d'un autre site. Aucun mot de passe n'est gardé dans le navigateur.
 */
(function () {
  'use strict';
  var cfg = Object.assign({ apiBase: '/api', mock: true }, window.CHECKUP_CONFIG || {});

  function req(method, path, body) {
    var headers = { Accept: 'application/json', 'X-Checkup': '1' };
    if (body !== undefined && body !== null) headers['Content-Type'] = 'application/json';
    return fetch(cfg.apiBase + path, { method: method, headers: headers, credentials: 'same-origin',
      body: body !== undefined && body !== null ? JSON.stringify(body) : undefined })
      .catch(function () { var e = new Error('Connexion impossible. Vérifiez votre accès à Internet.'); e.status = 0; throw e; })
      .then(function (r) {
        return r.text().then(function (txt) {
          var data = {};
          try { data = txt ? JSON.parse(txt) : {}; } catch (e) { data = { detail: txt }; }
          if (!r.ok) {
            var det = data && data.detail;
            var msg = typeof det === 'string' ? det : (det && typeof det === 'object' && !Array.isArray(det) && det.message) || '';
            if (Array.isArray(det)) msg = 'Données invalides : vérifiez les champs.';
            var err = new Error(msg || (r.status === 401 ? 'Connexion requise.' : 'Erreur ' + r.status)); err.status = r.status; err.data = data; throw err;
          }
          return data;
        });
      });
  }
  function enc(x) { return encodeURIComponent(x); }

  var jpo = {
    demo: !!cfg.mock,
    /* Super admin (compte conseiller) */
    collaborateurs: function () { return req('GET', '/admin/jpo/collaborateurs'); },
    motDePasse: function () { return req('GET', '/admin/jpo/mot-de-passe'); },
    creer: function (body) { return req('POST', '/admin/jpo/collaborateurs', body); },
    modifier: function (id, body) { return req('PATCH', '/admin/jpo/collaborateurs/' + enc(id), body); },
    supprimer: function (id) { return req('DELETE', '/admin/jpo/collaborateurs/' + enc(id)); },
    attribuer: function (ids, collaborateurId) { return req('POST', '/admin/jpo/attributions', { portefeuille_ids: ids, collaborateur_id: collaborateurId || null }); },
    preRemplir: function () { return req('POST', '/admin/jpo/attributions/pre-remplir', {}); },
    /* Collaborateur */
    connexion: function (identifiant, motDePasse) { return req('POST', '/admin/jpo/connexion', { identifiant: identifiant, mot_de_passe: motDePasse }); },
    deconnexion: function () { return req('POST', '/admin/jpo/deconnexion', {}); },
    espace: function () { return req('GET', '/admin/jpo/espace'); },
    prendre: function (id) { return req('POST', '/admin/jpo/espace/prendre', { portefeuille_id: id }); },
    statut: function (id, statut) { return req('POST', '/admin/jpo/espace/' + enc(id) + '/statut', { statut: statut }); },
    rendre: function (id) { return req('POST', '/admin/jpo/espace/' + enc(id) + '/rendre', {}); }
  };

  window.CheckupAPI = window.CheckupAPI || {};
  window.CheckupAPI.jpo = jpo;
})();
