/*
 * tableaux.js — tableaux et cartes du rapport : tableau noir à en-tête or, fiche de l'entreprise, grille des obligations,
 * liste des points de la banque, boîte à cocher, cartes (blanche, crème, noire) et « Vous repartez avec ».
 */
const { AlignmentType, TabStopType, VerticalAlign, BorderStyle, SectionType } = require("docx");
const D = require("./dessins");
const { px, C, LARGEUR } = require("./charte");
const { bd, boite, runs, symbole, par, espace, imgRun, imgPar, cell, ligne, tbl, kv, sansGras } = require("./base");

const POINTILLE = bd(1, C.ink, BorderStyle.DASHED);
const MARQUES = { vert: "✓", rouge: "✗", orange: "~", gris: "~" };
const PILULES = { vert: { fill: "FFFFFF", mot: "Bon" }, orange: { fill: C.orPale, mot: "À surveiller" }, rouge: { fill: C.or, mot: "À corriger" }, gris: { fill: "E6E6E6", mot: "Non évalué" } };
const statut = (c) => { const m = /^\{(vert|orange|rouge|gris)\}\s*(.*)$/.exec(c || ""); return m ? { st: m[1], txt: m[2] } : { st: null, txt: c || "" }; };
const lignesDuTableau = (lignes) => lignes.filter((l) => !/^\|\s*:?-{2,}/.test(l)).map((l) => l.replace(/^\||\|$/g, "").split("|").map((s) => s.trim()));
const repartir = (n, total) => Array.from({ length: n }, (_, i) => Math.floor(total / n) + (i === n - 1 ? total - Math.floor(total / n) * n : 0));

// ------------------------------------------------------------------ tableau noir à en-tête or (planning, retouches, annexe)
function tableau(lignes, opt = {}) {
  let rows = lignesDuTableau(lignes);
  const sansEntete = rows[0].every((c) => !c); // « | | | » : liste sans en-tête (cases à cocher)
  if (sansEntete) return boiteACocher(rows.slice(1), opt);
  if (opt.fiche) return fiche(rows);
  if (opt.grille) return grille(rows.slice(1), opt.note);
  if (opt.points) return points(rows.slice(1));
  const n = rows[0].length, petit = !!opt.petit, t = petit ? 11 : 12.5, lh = petit ? 14 : 17, mv = petit ? 3 : 8, mh = petit ? 7 : 10;
  const largeurs = opt.largeurs && opt.largeurs.length === n ? opt.largeurs : Array.from({ length: n }, (_, j) => Math.min(Math.max(...rows.map((r) => (r[j] || "").length), 8), 60));
  const somme = largeurs.reduce((a, b) => a + b, 0);
  const widths = largeurs.map((p) => Math.floor((LARGEUR * p) / somme));
  widths[n - 1] += LARGEUR - widths.reduce((a, b) => a + b, 0);
  const a = (j, liste) => (liste || []).includes(j + 1);
  const trs = rows.map((r, i) => {
    const titre = /^\{titre\}\s*(.*)$/.exec(r[0] || "");
    if (titre) return ligne([cell([par(runs(titre[1], { f: "monoB", size: 10, sp: 1.8, caps: true, color: C.or }), { lh: 14, kn: true })], LARGEUR, { span: n, fill: C.ink, m: [6, 10, 6, 10] })]);
    const entete = i === 0, dernier = i === rows.length - 1, suite = !dernier && rows.length <= 16;
    return ligne(r.map((c, j) => {
      const { st, txt } = statut(c);
      const droite = a(j, opt.droite) ? { al: AlignmentType.RIGHT } : {};
      const contenu = entete ? runs(txt, { f: "monoB", size: 9.5, sp: 1.4, caps: true, color: C.or })
        : st ? runs(` ${txt} `, { f: "jakB", size: 11, run: { border: { style: BorderStyle.SINGLE, size: 6, color: C.ink, space: 0 }, shading: { type: "clear", fill: PILULES[st].fill, color: "auto" } } })
          : runs(txt, { f: a(j, opt.mono) ? (a(j, opt.gras) ? "monoB" : "mono") : (a(j, opt.gras) ? "jakB" : "jak"), size: a(j, opt.mono) ? t - 1 : t, color: a(j, opt.mono) && !a(j, opt.gras) ? C.gris : C.ink });
      return cell([par(contenu, { lh: entete ? 13 : lh, kn: suite, ...droite })], widths[j], {
        fill: entete ? C.ink : "FFFFFF", m: [entete ? 7 : mv, mh, entete ? 7 : mv, mh], va: VerticalAlign.CENTER,
        borders: entete || dernier ? {} : { bottom: POINTILLE },
      });
    }), { tableHeader: entete });
  });
  return [tbl(trs, widths, boite()), espace(petit ? 8 : 12)];
}

// ------------------------------------------------------------------ fiche de l'entreprise (page 1) : 3 colonnes, filets pointillés
function fiche(rows) {
  const [etiquettes, valeurs] = rows;
  const w = repartir(3, LARGEUR);
  const cases = etiquettes.map((e, i) => [e, valeurs[i] || ""]);
  while (cases.length % 3) cases.push(["", ""]);
  const trs = [];
  for (let i = 0; i < cases.length; i += 3) {
    trs.push(ligne(cases.slice(i, i + 3).map(([e, v], j) => cell([
      par(runs(e, { f: "mono", size: 9, sp: 1.4, caps: true, color: C.slate }), { lh: 12, ap: 3, kn: true }), par(runs(v, { f: "jakB", size: 14 }), { lh: 19 }),
    ], w[j], { fill: "FFFFFF", m: [7, 14, 7, 14], borders: { ...(j < 2 ? { right: POINTILLE } : {}), ...(i + 3 < cases.length ? { bottom: POINTILLE } : {}) } }))));
  }
  return [tbl(trs, w, boite()), espace(14)];
}

// ------------------------------------------------------------------ grille des obligations (page 3) : 4 colonnes, case dorée si à régler
function grille(rows, note) {
  const w = repartir(4, LARGEUR);
  const cases = rows.map(([nom, sit]) => { const { st, txt } = statut(sit); return { nom, st, txt }; });
  const nCases = cases.length;
  const reste = (4 - (nCases % 4)) % 4;
  const noteSeule = Boolean(note) && reste < 2; // une seule case libre : la note aurait 7 lignes ; elle prend toute la largeur, sur sa ligne
  const vides = noteSeule ? reste : 0, n = nCases + vides;
  const lignesGrille = Math.ceil((n + (noteSeule ? 4 : 0)) / 4) || 1;
  const trs = [];
  for (let r = 0; r < lignesGrille; r++) {
    const cellules = [];
    for (let j = 0; j < 4; j++) {
      const idx = r * 4 + j, derniere = r === lignesGrille - 1;
      const bords = { ...(j < 3 ? { right: POINTILLE } : {}), ...(!derniere ? { bottom: POINTILLE } : {}) };
      if (idx < nCases) {
        const c = cases[idx];
        const [mot, ...detail] = c.txt.split(" · ");
        cellules.push(cell([par(runs(c.nom, { f: "jak", size: 10.5, color: C.slate }), { lh: 13, ap: 1, kn: true }),
          par([symbole(MARQUES[c.st] || "~", 12.5), ...runs(` ${mot}`, { f: "jakB", size: 12.5 })], { lh: 16, kn: detail.length > 0 }),
          ...(detail.length ? [par(runs(detail.join(" · "), { f: "jak", size: 10.5, color: c.st === "rouge" ? C.ink : C.slate }), { lh: 13 })] : [])],
        w[j], { fill: c.st === "rouge" ? C.or : "FFFFFF", m: [6, 10, 6, 10], borders: bords, va: VerticalAlign.CENTER }));
      } else if (note && idx === n) {
        const libres = lignesGrille * 4 - n;
        cellules.push(cell([par(runs(note, { f: "cavS", size: 15, color: C.brun }), { lh: 20 })], w.slice(j, j + libres).reduce((a, b) => a + b, 0),
          { fill: "FFFFFF", m: [5, 12, 5, 12], span: libres, va: VerticalAlign.CENTER, borders: bords }));
        break;
      } else if (idx < n || !note) cellules.push(cell([], w[j], { fill: "FFFFFF", m: [9, 10, 9, 10], borders: bords }));
    }
    trs.push(ligne(cellules));
  }
  return [tbl(trs, w, boite()), espace(14)];
}

// ------------------------------------------------------------------ points de la banque (page 4) : ✓ ✗ ~, ligne dorée si à suivre
function points(rows) {
  const w = [px(44), LARGEUR - px(44)];
  const trs = rows.map(([sit, txt], i) => {
    const { st } = statut(sit);
    const fill = st === "orange" ? C.or : "FFFFFF", bords = i < rows.length - 1 ? { bottom: POINTILLE } : {};
    return ligne([cell([par([symbole(MARQUES[st] || "~", 15)], { lh: 18, al: AlignmentType.CENTER })], w[0], { fill, m: [11, 0, 11, 6], borders: bords, va: VerticalAlign.CENTER }),
      cell([par(runs(txt, { f: "jak", size: 13 }), { lh: 18 })], w[1], { fill, m: [11, 14, 11, 4], borders: bords, va: VerticalAlign.CENTER })]);
  });
  return [tbl(trs, w, boite()), espace(14)];
}

// ------------------------------------------------------------------ boîte à cocher (pièces à réunir) : « <!-- table: boite: Titre -->  | | | »
function boiteACocher(rows, opt) {
  const n = rows[0].length, w = repartir(n, LARGEUR);
  const trs = [];
  if (opt.boite) trs.push(ligne([cell([par(runs(opt.boite, { f: "monoB", size: 10, sp: 1.8, caps: true }), { lh: 14, ap: 4, kn: true })], LARGEUR, { span: n, fill: "FFFFFF", m: [12, 16, 0, 16] })]));
  rows.forEach((r, i) => trs.push(ligne(r.map((c, j) => cell([par(c ? [symbole("□", 11), ...runs(` ${c.replace(/^□\s*/, "")}`, { f: "jak", size: 12.5 })] : [], { lh: 20 })],
    w[j], { fill: "FFFFFF", m: [i === 0 && !opt.boite ? 12 : 1, 16, i === rows.length - 1 ? 12 : 1, 16] })))));
  return [tbl(trs, w, boite()), espace(10)];
}

// ------------------------------------------------------------------ cartes
const STYLES = {
  noir: { fill: C.ink, txt: "FFFFFF", lab: C.or, main: C.orPale, note: C.orPale, grand: C.or, petit: "FFFFFF", cadre: false },
  creme: { fill: C.creme, txt: C.ink, lab: C.ink, main: C.ink, note: C.brun, grand: C.ink, petit: C.slate, cadre: true },
  blanc: { fill: "FFFFFF", txt: C.ink, lab: C.ink, main: C.brun, note: C.brun, grand: C.ink, petit: C.slate, cadre: true },
  or: { fill: C.or, txt: C.ink, lab: C.ink, main: C.ink, note: C.ink, grand: C.ink, petit: C.ink, cadre: false },
  nu: { fill: undefined, txt: C.ink, lab: C.ink, main: C.brun, note: C.brun, grand: C.ink, petit: C.slate, cadre: false },
};

/** Contenu d'une carte : paires [clé, valeur] dans l'ordre du Markdown. */
function contenuCarte(paires, st, wInterieur) {
  const centre = st === STYLES.nu ? { al: AlignmentType.CENTER } : {};
  const taille = parseFloat((paires.find(([k]) => k === "taille") || [0, 20])[1]);
  const icone = paires.some(([k, v]) => k === "icone" && v);
  const out = [];
  for (const [k, v] of paires) {
    if (k === "etiquette") out.push(par([...(icone ? [imgRun(D.ampoule()), ...runs("  ")] : []), ...runs(v, { f: "monoB", size: 10, sp: 1.8, caps: true, color: st.lab })], { lh: icone ? 20 : 15, ap: 6, kn: true }));
    else if (k === "titre") out.push(par(runs(v, { f: "sora", size: taille, color: st.txt }), { lh: Math.round(taille * 1.25), ap: 5, kn: true, ...centre }));
    else if (k === "texte") out.push(par(runs(v, { f: "jak", size: 13, color: st.txt }), { lh: 18, ap: 5, ...centre }));
    else if (k === "main") out.push(par(runs(v, { f: "cavS", size: 21, color: st.main }), { lh: 26, ap: 3, ...centre }));
    else if (k === "grand") out.push(par(runs(v, { f: "monoB", size: 34, color: st.grand }), { lh: 42, ap: 4, kn: true, ...centre }));
    else if (k === "note") out.push(par(runs(v, { f: "cav", size: 16, color: st.note }), { lh: 22, ap: 3, ...centre }));
    else if (k === "petit") out.push(par(runs(v, { f: "jak", size: 10.5, color: st.petit }), { lh: 14, ap: 4, ...centre }));
    else if (k === "signature") out.push(par(runs(v, { f: "script", size: 30, color: C.gris }), { lh: 32, al: AlignmentType.RIGHT }));
    else if (k === "tampon") { const [a, b] = v.split("|").map((x) => x.trim()); out.push(imgPar(D.tampon(a, b, 150), { al: AlignmentType.CENTER, ap: 4 })); }
    else if (k === "ligne" || k === "total") {
      const [lab, val] = v.split("|").map((x) => x.trim()), total = k === "total";
      const [, principal, ref] = /^(.*?)(\s\([^()]*\))?$/.exec(lab); // « Libellé (référence du texte) » : la référence en petit
      out.push(par([...runs(principal, { f: total ? "jakB" : "jak", size: total ? 14 : 12.5, color: st.txt }), ...(ref ? runs(ref, { f: "jak", size: 10.5, color: st.petit }) : []),
        ...runs("\t"), ...runs(val || "", { f: total ? "monoB" : "mono", size: total ? 14 : 12, color: st.txt })],
        { lh: total ? 22 : 19, av: total ? 6 : 0, ap: total ? 4 : 2, tabs: [{ type: TabStopType.RIGHT, position: wInterieur }], ...(total ? { border: { top: { style: BorderStyle.SINGLE, size: 9, color: C.ink, space: 6 } } } : {}) }));
    }
  }
  return out;
}

/** Corps d'un bloc ```cartes : sous-blocs séparés par « --- » ; globaux : largeurs: 60,40 ; disposition: uni (une seule boîte à filet pointillé). */
function cartes(corps) {
  const blocs = [[]], glob = {};
  for (const l of corps) {
    if (l === "---") { blocs.push([]); continue; }
    const g = /^(largeurs|disposition)\s*:\s*(.*)$/.exec(l);
    if (g) { glob[g[1]] = g[2]; continue; }
    const i = l.indexOf(":");
    if (i > 0) blocs[blocs.length - 1].push([l.slice(0, i).trim(), l.slice(i + 1).trim()]);
  }
  const uni = glob.disposition === "uni", gap = uni ? 0 : px(14);
  const parts = (glob.largeurs || "").split(",").map(parseFloat).filter((x) => x > 0);
  const pct = parts.length === blocs.length ? parts : blocs.map(() => 100 / blocs.length);
  const utile = LARGEUR - gap * (blocs.length - 1), tot = pct.reduce((a, b) => a + b, 0);
  const w = pct.map((p) => Math.floor((utile * p) / tot));
  w[w.length - 1] += utile - w.reduce((a, b) => a + b, 0);
  const cellules = [], largeurs = [];
  blocs.forEach((paires, i) => {
    if (i && gap) { cellules.push(cell([], gap)); largeurs.push(gap); }
    const st = STYLES[(paires.find(([k]) => k === "style") || [0, "blanc"])[1]] || STYLES.blanc;
    const marge = [12, 16, 10, 16];
    const bords = uni ? (i < blocs.length - 1 ? { right: POINTILLE } : {}) : st.cadre ? boite() : {};
    cellules.push(cell(contenuCarte(paires, st, w[i] - px(marge[1] + marge[3])), w[i], { fill: st.fill, m: st === STYLES.nu ? [0, 4, 0, 4] : marge, borders: bords, va: st === STYLES.nu ? VerticalAlign.CENTER : undefined }));
    largeurs.push(w[i]);
  });
  return [tbl([ligne(cellules)], largeurs, uni ? boite() : {}), espace(14)];
}

// ------------------------------------------------------------------ encadrés > [!TYPE] Titre
/** INFO : bandeau crème avec l'étiquette à gauche ; AVIS : boîte de l'expert (+ signature et tampon) ; autres : boîte crème. */
function encadre(type, titre, lignes) {
  const m = lignes.map((l) => /^(tampon|signature):\s*(.*)$/.exec(l));
  const texte = lignes.filter((l, i) => !m[i] && l.trim());
  if (type === "INFO") {
    const wE = px(178), wT = LARGEUR - wE;
    return [tbl([ligne([cell([par(runs(titre, { f: "monoB", size: 10, sp: 1.8, caps: true }), { lh: 15 })], wE, { fill: C.creme, m: [12, 8, 12, 16], va: VerticalAlign.CENTER }),
      cell(texte.map((t) => par(runs(t, { f: "jak", size: 13 }), { lh: 18, ap: 2 })), wT, { fill: C.creme, m: [12, 16, 12, 4], va: VerticalAlign.CENTER })])], [wE, wT], boite()), espace(14)];
  }
  const extra = Object.fromEntries(m.filter(Boolean).map((x) => [x[1], x[2]]));
  const gauche = [["style", "creme"], ["etiquette", titre], ...(type === "AVIS" ? [["icone", "ampoule"]] : []),
    ...texte.map((t) => [type === "AVIS" ? "main" : "texte", t]), ...(extra.signature ? [["signature", extra.signature]] : [])];
  const droite = extra.tampon ? [["style", "nu"], ["tampon", extra.tampon]] : null;
  return cartesDepuis(droite ? [gauche, droite] : [gauche], droite ? [70, 30] : [100]);
}
function cartesDepuis(blocsPaires, pcts) {
  const corps = [`largeurs: ${pcts.join(",")}`];
  blocsPaires.forEach((b, i) => { if (i) corps.push("---"); b.forEach(([k, v]) => corps.push(`${k}: ${v}`)); });
  return cartes(corps);
}

// ------------------------------------------------------------------ « Vous repartez avec » : trois colonnes et le coupon doré
function repartez(titre, items, reference) {
  const wCoupon = px(92), wMain = LARGEUR - wCoupon, w = repartir(3, wMain);
  const numero = String(reference || "").split("-").pop();
  const cols = items.slice(0, 3).map((it, j) => { const m = /^\*\*(.+?)\*\*\s*:?\s*(.*)$/.exec(it); return cell([par(runs(m ? m[1] : it, { f: "jakB", size: 13 }), { lh: 17, ap: 2, kn: true }),
    par(runs(m ? m[2] : "", { f: "jak", size: 12, color: C.gris }), { lh: 16 })], w[j], { m: [0, j < 2 ? 10 : 16, 10, j === 0 ? 16 : 0] }); });
  const coupon = cell([par(runs("Coupon", { f: "monoB", size: 9, sp: 1.8, caps: true }), { lh: 12, al: AlignmentType.CENTER, ap: 3 }),
    par(runs(`N° ${numero}`, { f: "monoB", size: 10, sp: 1.2 }), { lh: 13, al: AlignmentType.CENTER })], wCoupon,
  { fill: C.or, va: VerticalAlign.CENTER, borders: { left: bd(2, C.ink, BorderStyle.DASHED) }, m: [8, 6, 8, 6], rowSpan: 2 });
  const rows = [ligne([cell([par(runs(titre, { f: "monoB", size: 10, sp: 1.8, caps: true }), { lh: 14, ap: 4, kn: true })], wMain, { span: 3, m: [12, 16, 0, 16] }), coupon]), ligne(cols)];
  return [tbl(rows, [...w, wCoupon], boite()), espace(6)];
}

module.exports = { tableau, cartes, encadre, repartez };
