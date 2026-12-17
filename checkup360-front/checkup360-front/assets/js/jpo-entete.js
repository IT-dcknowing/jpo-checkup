/*!
 * jpo-entete.js — en-tête commun aux pages du Parcours JPO ajoutées pour les collaborateurs
 * (collaborateurs.html et espace-collaborateur.html). La route standard n'est pas concernée.
 */
(function () {
  'use strict';
  window.JPO_ENTETE = function (h, onglets) {
    return h('header', { class: 'pf-entete no-print' },
      h('a', { href: 'portefeuille.html', class: 'pf-logo', 'aria-label': 'Parcours JPO' },
        h('img', { src: 'assets/img/logo-dc-knowing.png', alt: 'DC-KNOWING — The bespoke partner', style: 'height:34px;width:auto;display:block' }),
        h('span', { 'aria-hidden': 'true', style: 'width:1px;height:40px;background:#E0E0E0' }),
        h('span', { class: 'lockup' },
          h('span', { class: 'script', style: 'font-size:28px;margin-bottom:-10px;position:relative;z-index:1' }, 'Journées'),
          h('span', { class: 'wm', style: 'font-size:15px' }, 'PORTES OUVERTES'))),
      h('nav', { class: 'pf-onglets', 'aria-label': 'Parcours JPO' }, (onglets || []).map(function (o) {
        return h('a', { class: 'tab' + (o.on ? ' on' : ''), href: o.href, 'aria-current': o.on ? 'page' : null }, o.texte);
      })));
  };
  window.JPO_STATUTS = { a_faire: 'À faire', en_cours: 'En cours', termine: 'Terminé' };
})();
