// Fiche d'invitation au Check-up 360 (prospects hors cabinet) : champs à remplir, total des abonnements, impression.
// Page statique : rien n'est envoyé ni enregistré. Les prix 2027 des applications ne sont pas fixés : saisie libre.
(function () {
  'use strict';
  var APPS = [
    ['comptaflow', 'ComptaFlow', 'Comptabilité à jour en ligne, états financiers et accès direct à vos comptes.'],
    ['sellflow', 'SellFlow', 'Ventes, achats, stock et factures normalisées DGI (FNE).'],
    ['rhflow', 'RH Flow', 'Paie automatique et déclarations sociales (CNPS, ITS).'],
    ['legalflow', 'LegalFlow', 'Vie juridique de la société : statuts, assemblées, registres, échéances.'],
    ['taskflow', 'TaskFlow', 'Suivi des tâches et des échéances, partagé avec votre équipe et le cabinet.'],
    ['autre', 'Autre', '']
  ];

  function el(tag, attrs, enfants) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
    (enfants || []).forEach(function (e) { n.appendChild(typeof e === 'string' ? document.createTextNode(e) : e); });
    return n;
  }
  function nombre(v) {
    v = String(v || '').replace(/[\s\u00a0\u202f]/g, '').replace(',', '.');
    var n = Number(v);
    return v !== '' && isFinite(n) && n >= 0 ? n : null;
  }
  function fmt(n) { return Math.round(n).toLocaleString('fr-FR'); }

  var corps = document.getElementById('inv-apps');
  APPS.forEach(function (a) {
    var desc = a[0] === 'autre'
      ? el('input', { class: 'inv-autre', 'aria-label': 'Autre application ou service', maxlength: '60', placeholder: 'Autre application ou service' })
      : document.createTextNode(a[2]);
    corps.appendChild(el('tr', { 'data-app': a[0] }, [
      el('td', { class: 'c' }, [el('input', { type: 'checkbox', 'aria-label': 'Retenir ' + a[1] })]),
      el('td', { class: 'p' }, [el('span', { class: 'pill pill-' + a[0] }, [a[1]])]),
      el('td', { class: 'd' }, [desc]),
      el('td', { class: 'm' }, [el('label', { class: 'inv-prix' }, [
        el('input', { inputmode: 'numeric', 'aria-label': 'Prix mensuel ' + a[1], maxlength: '12' }), el('span', {}, ['F CFA / mois'])])])
    ]));
  });

  var total = document.getElementById('inv-total');
  function majTotal() {
    var t = 0, vu = false;
    Array.prototype.forEach.call(corps.querySelectorAll('tr'), function (tr) {
      var coche = tr.querySelector('input[type=checkbox]').checked, p = nombre(tr.querySelector('.inv-prix input').value);
      if (coche && p !== null) { t += p; vu = true; }
    });
    total.textContent = vu ? fmt(t) + ' F CFA / mois' : 'F CFA / mois';
  }
  corps.addEventListener('input', majTotal);
  corps.addEventListener('change', majTotal);

  document.getElementById('inv-imprimer').addEventListener('click', function () { window.print(); });
  document.getElementById('inv-vider').addEventListener('click', function () {
    Array.prototype.forEach.call(document.querySelectorAll('#fiche input'), function (i) {
      if (i.type === 'checkbox') i.checked = false; else i.value = '';
    });
    majTotal();
  });
})();
