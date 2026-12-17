/*!
 * formulaire-k.js — définitions du formulaire Check-up 360 partagées entre le site visiteur (app-visiteur.js)
 * et l'espace conseillers (app-conseiller.js, écran « Compléter le dossier ») : libellés, valeurs envoyées, postes de saisie.
 * Les valeurs doivent rester celles que valide le backend (backend/app/schemas.py).
 */
window.CheckupFormulaire = {
      SECTEURS: ['Commerce et distribution', 'BTP et immobilier', 'Industrie et transformation', 'Services aux entreprises', 'Transport et logistique', 'Agriculture et agro-industrie', 'Hôtellerie et restauration', 'Santé (hors pharmacie)', 'Éducation et formation', 'Télécoms et TIC', 'Banque', 'Assurance', 'Pharmacie', 'Station-service (carburant)', 'Compagnie aérienne', 'Concessionnaire eau, électricité ou téléphone', 'Autre'],
      EXEMPT: ['Banque', 'Assurance', 'Pharmacie', 'Station-service (carburant)', 'Compagnie aérienne', 'Concessionnaire eau, électricité ou téléphone'],
      /* Question d'entrée. Adhérent du centre de gestion = ACTUEL, client du cabinet = REACTIVER (spec §4.4 : l'enquête de satisfaction vise ces deux types) */
      TYPE: [['PROSPECT', 'Nouveau visiteur'], ['ACTUEL', 'Adhérent du centre de gestion'], ['REACTIVER', 'Client du cabinet']],
      CA_TR: [['MOINS_50', 'Moins de 50 M F'], ['50_200', '50 à 200 M F'], ['200_500', '200 à 500 M F'], ['PLUS_500', 'Plus de 500 M F']],
      FORME: [['EI', 'Entreprise individuelle'], ['SARL', 'SARL'], ['SA_SAS', 'SA / SAS'], ['AUTRE', 'Autre']],
      FACT: [['MOINS_50', 'Moins de 50'], ['50_200', '50 à 200'], ['PLUS_200', 'Plus de 200']],
      ACT: [['etablissements', 'Plusieurs établissements'], ['detail', 'Vente au détail'], ['expatries', 'Salariés expatriés'], ['classee', 'Installation classée'], ['marches', 'Marchés publics'], ['import_export', 'Import ou export'], ['tva_exoneree', 'Exonéré de TVA']],
      REGIME: [['TEE', 'TEE'], ['RME', 'Microentreprise (RME)'], ['REEL_SIMPLIFIE', 'Réel simplifié'], ['REEL_NORMAL', 'Réel normal'], ['NE_SAIT_PAS', 'Je ne sais pas']],
      /* Réponses par famille de questions : [valeur envoyée, libellé]. Aucune couleur pendant la saisie (décision du 9 décembre 2026). */
      CHOIX: {
        STAT: [['A_JOUR', 'À jour'], ['EN_RETARD', 'En retard'], ['NE_SAIT_PAS', 'Je ne sais pas']],
        FNE: [['ACTIVE', 'Activée'], ['NON_ACTIVE', 'Pas encore'], ['NE_SAIT_PAS', 'Je ne sais pas']],
        FAIT: [['FAIT', 'Fait'], ['PAS_FAIT', 'Pas fait'], ['NE_SAIT_PAS', 'Je ne sais pas']],
        CONCERNE: [['FAIT', 'Fait'], ['PAS_FAIT', 'Pas fait'], ['PAS_CONCERNE', 'Pas concerné']]
      },
      /* Blocs d'obligations : [code envoyé, question, famille de réponses, effectif minimum]. `si` : condition d'affichage. */
      OBL_BLOCS: [
        { t: 'Impôts et organismes sociaux', rows: [['dgi', 'Déclarations d’impôts', 'STAT'], ['cnps', 'CNPS', 'STAT'], ['cmu', 'CMU', 'STAT'], ['fne', 'Facture électronique (FNE)', 'FNE']] },
        { t: 'Inspection du travail · si vous avez des salariés', si: 'salaries', rows: [['it_contrats', 'Contrats de travail écrits et déclarés', 'FAIT'], ['it_registre', 'Registre de l’employeur tenu à jour', 'FAIT'], ['it_visite_medicale', 'Visite médicale annuelle des salariés', 'FAIT'], ['it_reglement', 'Règlement intérieur déposé (dès 10 salariés)', 'FAIT', 10], ['it_delegues', 'Délégués du personnel élus (dès 11 salariés)', 'FAIT', 11]] },
        { t: 'Mairie de votre commune', rows: [['mairie_taxes', 'Taxes communales de l’année payées (salubrité, occupation du domaine public)', 'FAIT'], ['mairie_enseigne', 'Enseigne ou panneau déclaré à la mairie', 'FAIT']] },
        { t: 'Tribunal de commerce · greffe', rows: [['greffe_rccm', 'Registre du commerce (RCCM) à jour', 'CONCERNE'], ['greffe_be', 'Registre des bénéficiaires effectifs à jour', 'CONCERNE'], ['greffe_ag', 'Assemblée annuelle tenue et procès-verbal déposé', 'CONCERNE'], ['greffe_etats', 'États financiers déposés au greffe', 'CONCERNE']] },
        { t: 'Ministère du Commerce', rows: [['commerce_prix', 'Prix affichés (vente au détail)', 'CONCERNE'], ['commerce_metrologie', 'Balances et instruments de mesure vérifiés (vignette)', 'CONCERNE']] },
        { t: 'Ministère de l’Industrie et des PME · si vous êtes concerné', rows: [['pme_agrement', 'Attestation ou agrément PME à jour (loi n° 2014-140)', 'CONCERNE'], ['industrie_autorisation', 'Autorisation d’exploitation industrielle à jour (activité industrielle)', 'CONCERNE']] },
        { t: 'CIAPOL · environnement (installation classée : usine, dépôt, atelier…)', si: 'classee', rows: [['ciapol_installation', 'Installation déclarée ou autorisée', 'CONCERNE'], ['ciapol_redevance', 'Redevance environnementale de l’année payée', 'CONCERNE']] },
        { t: 'Douanes · si vous importez ou exportez', si: 'import_export', rows: [['douane_code', 'Code importateur ou exportateur à jour', 'CONCERNE'], ['douane_dedouanements', 'Dédouanements réglés, sans dossier en suspens', 'CONCERNE']] },
        { t: 'ARTCI · données personnelles (fichiers clients, salariés, vidéosurveillance)', rows: [['artci_declaration', 'Traitement des données déclaré à l’ARTCI', 'CONCERNE']] }
      ],
      BESOIN: [['NON', 'Non'], ['TRESORERIE', 'Trésorerie'], ['EQUIPEMENT', 'Équipement'], ['MARCHE', 'Marché ou commande'], ['AUTRE', 'Autre']],
      OUI_NON: [['NON', 'Non'], ['OUI', 'Oui']],
      CAP: [['vendre_plus', 'Vendre plus'], ['gagner_plus', 'Gagner plus'], ['mise_en_regle', 'Me mettre en règle'], ['financement', 'Obtenir un financement'], ['ouvrir_investir', 'Ouvrir ou investir'], ['recruter', 'Recruter'], ['organisation', 'Mieux m’organiser']],
      /* Saisie manuelle : [poste envoyé, libellé], regroupés comme les champs du moteur de calcul (spec « Saisie manuelle des chiffres ») */
      CHIFFRES: [
        { t: 'Votre activité', rows: [['CA', 'Chiffre d’affaires (ventes)'], ['ACH', 'Achats de marchandises et de matières'], ['PER', 'Salaires et charges sociales'], ['AUT', 'Autres charges (loyer, transport, services…)'], ['DOT', 'Amortissements'], ['FIN', 'Intérêts et frais bancaires'], ['IMP', 'Impôt sur le résultat']] },
        { t: 'Ce que l’entreprise possède', rows: [['IMM', 'Immobilisations (matériel, véhicules, locaux)'], ['STK', 'Stocks'], ['CLI', 'Factures clients non encore payées'], ['TRA', 'Caisse et banque']] },
        { t: 'Ce que l’entreprise doit', rows: [['CAP', 'Capitaux propres (capital et bénéfices gardés)'], ['EMP', 'Emprunts bancaires'], ['FOU', 'Factures fournisseurs non encore payées'], ['FIS', 'Impôts et taxes restant dus (dettes fiscales)'], ['SOC', 'Salaires et cotisations sociales restant dus (dettes sociales)'], ['ASS', 'Sommes dues aux associés (comptes courants)'], ['AUD', 'Autres dettes'], ['DEC', 'Découvert bancaire']] }
      ],
      ACTIF: ['IMM', 'STK', 'CLI', 'TRA'], PASSIF: ['CAP', 'EMP', 'FOU', 'FIS', 'DEC'], PASSIF_PLUS: ['SOC', 'ASS', 'AUD'], /* dettes d’exploitation facultatives : comptées pour 0 si elles sont vides */
      /* Avis des clients actuels et attentes des nouveaux visiteurs (spec « Enquête de satisfaction ») */
      POINTS: [['reactivite', 'Réactivité'], ['echeances', 'Respect des échéances'], ['conseils', 'Qualité des conseils'], ['disponibilite', 'Disponibilité de l’interlocuteur'], ['honoraires', 'Clarté des honoraires'], ['flow', 'Applications Flow'], ['autre', 'Autre']],
      ATTENTES: [['comptabilite', 'Tenue de la comptabilité'], ['declarations', 'Déclarations fiscales et sociales'], ['paie', 'Paie'], ['conseil', 'Conseil et pilotage'], ['financement', 'Accès au financement'], ['juridique', 'Juridique'], ['outils_numeriques', 'Outils numériques'], ['interlocuteur', 'Disponibilité d’un interlocuteur'], ['prix', 'Prix maîtrisé']],
      COMPTABLE: [['aucun', 'Non'], ['interne', 'Comptable interne'], ['autre_cabinet', 'Autre cabinet']]
};

/* Montants facultatifs saisis en F CFA (chiffre d'affaires exact, honoraire actuel) : entier de `maxChiffres` chiffres au plus, séparateurs de milliers
   affichés pendant la frappe. Les bornes sont celles du serveur (backend/app/schemas.py) ; vide ou 0 = pas de valeur ; jamais parmi les éléments manquants. */
(function () {
  function grouper(chiffres) { return String(chiffres || '').replace(/\B(?=(\d{3})+(?!\d))/g, ' '); }
  function montant(cfg) {
    var o = {
      LIBELLE: cfg.libelle, AIDE: cfg.aide, MAX: cfg.max, MAX_CHIFFRES: String(cfg.max).length,
      MSG_CHIFFRES: 'Chiffres seulement : saisissez le montant sans lettre, virgule ni signe.',
      MSG_LONGUEUR: String(cfg.max).length + ' chiffres au plus.',
      MSG_MAX: 'Montant trop élevé : ' + grouper(cfg.max) + ' F au plus.',
      /* Texte saisi ou collé -> { chiffres, erreur }. `chiffres` : suite de chiffres sans zéro de tête ('' si vide ou nul), ou null si le montant dépasse
         le maximum (l'appelant garde alors l'ancienne valeur). Tolère espaces (dont insécables), séparateurs de milliers par points ou virgules,
         centimes d'un tableur (« 125000000,00 ») ; tout autre caractère est retiré avec un message. */
      lire: function (brut) {
        var erreur = '';
        var t = String(brut == null ? '' : brut).replace(/[\s\u00A0\u202F\u2009\u200B]/g, '');
        var centimes = /^([\d.,]*\d)[.,]\d{1,2}$/.exec(t);
        if (centimes) t = centimes[1];
        if (/\D/.test(t)) {
          if (/^\d{1,3}([.,]\d{3})+$/.test(t)) t = t.replace(/[.,]/g, '');
          else { t = t.replace(/\D/g, ''); erreur = o.MSG_CHIFFRES; }
        }
        t = t.replace(/^0+/, '');
        if (t.length > o.MAX_CHIFFRES) { t = t.slice(0, o.MAX_CHIFFRES); erreur = o.MSG_LONGUEUR; }
        if (t !== '' && Number(t) > o.MAX) return { chiffres: null, erreur: o.MSG_MAX };
        return { chiffres: t, erreur: erreur };
      },
      /* '125000000' -> '125 000 000' (espaces ordinaires : la valeur affichée se relit telle quelle) */
      grouper: grouper,
      /* Texte affiché ou saisi -> entier, ou null si vide */
      nombre: function (texte) {
        var t = String(texte == null ? '' : texte).replace(/\D/g, '');
        return t === '' || Number(t) === 0 ? null : Number(t);
      },
      /* Position du curseur après le n-ième chiffre d'un texte groupé (le curseur ne saute pas pendant la mise en forme) */
      curseur: function (texte, nbChiffres) {
        if (nbChiffres <= 0) return 0;
        for (var i = 0, vus = 0; i < texte.length; i++) { if (/\d/.test(texte[i]) && ++vus === nbChiffres) return i + 1; }
        return texte.length;
      },
      /* Le champ <input> vient de changer : { texte } à ranger dans l'état (l'ancienne valeur `avant` si le montant dépasse le maximum), { erreur } à afficher
         ('' si rien), et { apres } à appeler une fois la page redessinée pour remettre le curseur à sa place. */
      saisie: function (el, avant) {
        var brut = el.value, pos = el.selectionStart == null ? brut.length : el.selectionStart;
        var nb = brut.slice(0, pos).replace(/\D/g, '').length, r = o.lire(brut), texte = r.chiffres === null ? (avant || '') : grouper(r.chiffres);
        return { texte: texte, erreur: r.erreur, apres: function () {
          try {
            if (el.value !== texte) el.value = texte;
            if (document.activeElement === el) { var p = r.chiffres === null ? texte.length : o.curseur(texte, nb); el.setSelectionRange(p, p); }
          } catch (x) { /* champ retiré de la page entre-temps */ }
        } };
      }
    };
    return o;
  }
  var K = window.CheckupFormulaire;
  /* Chiffre d'affaires exact de l'an dernier (`ca_exact`, entier de 1 à 10^13) */
  K.CA_EXACT = montant({ libelle: 'Chiffre d’affaires exact de l’an dernier (F CFA)', aide: 'Facultatif. Si vous déposez votre bilan, nous le lisons dedans.', max: 10000000000000 });
  /* Honoraire que le client paie aujourd'hui au cabinet (`honoraire_actuel` = { montant, periode }, F CFA HT, montant de 1 à 10^11, `M` par mois ou `A` par an ;
     période absente = `M`, convention du portefeuille). Demandé seulement aux anciens clients côté visiteur, modifiable pour tout dossier côté conseiller. */
  K.HONORAIRE_ACTUEL = montant({ libelle: 'Honoraire que vous payez aujourd’hui au cabinet (F CFA HT)', aide: 'Facultatif. Il nous aide à vérifier votre honoraire 2027.', max: 100000000000 });
  K.HONORAIRE_ACTUEL.PERIODES = [['M', 'par mois'], ['A', 'par an']];
  K.HONORAIRE_ACTUEL.LIBELLE_PERIODE = 'Période de l’honoraire actuel';
  /* Texte du montant + période choisie -> { montant, periode } ou null si le montant est vide (rien à envoyer, ou null pour effacer) */
  K.HONORAIRE_ACTUEL.valeur = function (texte, periode) { var m = K.HONORAIRE_ACTUEL.nombre(texte); return m == null ? null : { montant: m, periode: periode === 'A' ? 'A' : 'M' }; };
  /* Types de client qui ont déjà un honoraire au cabinet */
  K.ANCIENS_CLIENTS = ['ACTUEL', 'REACTIVER'];
})();
