/*
 * blocs.js — blocs du rapport tels que les dessinent les maquettes : en-tête de page, échelle des trois mesures (couture),
 * jauges « mètre ruban », ruban de 100 F, chiffres clés, décision, « Vous repartez avec ».
 */
const { AlignmentType, TabStopType, VerticalAlign, HeightRule, BorderStyle } = require("docx");
const D = require("./dessins");
const { px, C, F, LARGEUR, LARGEUR_PX } = require("./charte");
const { bd, boite, runs, symbole, par, espace, imgRun, imgPar, cell, ligne, tbl, kv, nb, frn, sansGras } = require("./base");

const lib = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const MESURE_SOUS = { Performance: "ce que l'activité rapporte", "Conformité": "vos obligations légales" };
const CUSTO = { f: "mono", size: 10, sp: 1.8, caps: true, run: { bold: undefined } }; // étiquette : mono capitales espacées
const etiquette = (txt, o = {}) => par(runs(txt, { ...CUSTO, f: "monoB", color: o.color || C.ink }), { lh: 14, ap: o.ap === undefined ? 6 : o.ap, kn: true, ...o.p });

// ------------------------------------------------------------------ en-tête de page (surtitre, titre, sous-titre manuscrit)
/** h = { surtitre, titre, script, pastille ("01"…), plein, premier }. */
function entete(h) {
  if (h.premier) {
    return [
      par(runs(h.surtitre || "", { f: "monoB", size: 11, sp: 2, caps: true }), { lh: 14, ap: 4, kn: true }),
      par(runs(h.titre, { f: "sora", size: 54, sp: -1.6 }), { lh: 56, kn: true }),
      par(runs(h.script || "", { f: "script", size: 46, color: C.brun }), { lh: 38, ind: { left: px(120) }, ap: 6 }),
    ];
  }
  const wPast = h.pastille ? px(72) : 0;
  const largeurSurtitre = D.mesurer(String(h.surtitre || "").toUpperCase(), F.monoB, 11, 2) + 10;
  const wTitre = Math.min(Math.ceil(Math.max(D.mesurer(h.titre, F.sora, 40, -1.2) + 30, largeurSurtitre)), LARGEUR_PX - (h.pastille ? 72 : 0) - 110);
  const gauche = [
    par(runs(h.surtitre || "", { f: "monoB", size: 11, sp: 2, caps: true }), { lh: 14, ap: 3, kn: true }),
    par(runs(h.titre, { f: "sora", size: 40, sp: -1.2 }), { lh: 44 }),
  ];
  const wScript = LARGEUR - wPast - px(wTitre);
  const cellules = [];
  if (h.pastille) cellules.push(cell([imgPar(D.pastilleGrande(h.pastille, h.plein))], wPast, { va: VerticalAlign.CENTER }));
  cellules.push(cell(gauche, px(wTitre), { va: VerticalAlign.CENTER }));
  cellules.push(cell(h.script ? [par(runs(h.script, { f: "script", size: 34, color: C.brun }), { lh: 38, al: AlignmentType.RIGHT })] : [], wScript, { va: VerticalAlign.BOTTOM }));
  return [tbl([ligne(cellules)], [...(h.pastille ? [wPast] : []), px(wTitre), wScript]), espace(14)];
}

// ------------------------------------------------------------------ les trois mesures reliées par une couture (page 1)
/** Lignes « nom | score | note | phrase | sous-titre | gauge ». Score numérique : « 50 /100 » ; verdict : le mot et, à droite, « n/4 ». */
function echelle(lignes) {
  const items = lignes.map((l) => { const [nom, score, note, phrase, sous, gauge] = l.split("|").map((s) => s.trim()); return { nom, score, note, phrase, sous, gauge }; });
  const wC = px(36), wT = LARGEUR - wC, wTexte = LARGEUR_PX - 36 - 14;
  const lignesTable = [];
  items.forEach((it, i) => {
    const dernier = i === items.length - 1;
    const numerique = /^\d+$/.test(it.score);
    const gauge = numerique ? it.score : it.gauge;
    const pos = /^\d+\/\d+$/.test(gauge || "") ? (parseFloat(gauge.split("/")[0]) / parseFloat(gauge.split("/")[1])) * 100 : nb(gauge);
    const droite = numerique ? [...runs(it.score, { f: "monoB", size: 22 }), ...runs("/100", { f: "mono", size: 13, color: C.slate })]
      : /^\d+\/\d+$/.test(gauge || "") ? [...runs(gauge.split("/")[0], { f: "monoB", size: 22 }), ...runs(`/${gauge.split("/")[1]}`, { f: "mono", size: 13, color: C.slate })]
        : runs(it.score, { f: "monoB", size: 16 });
    const sous = it.sous || MESURE_SOUS[it.nom] || "";
    const nl = D.lignes(sansGras(it.phrase), F.cav, 21, wTexte - 8);
    const hauteur = 28 + 2 + 31 + 4 + 25 * nl + 2;
    const textes = [
      par([...runs(it.nom, { f: "sora", size: 20 }), ...runs(sous ? ` — ${sous}` : "", { f: "jak", size: 13, color: C.slate }), ...runs("\t"), ...droite],
        { lh: 28, ap: 2, kn: true, tabs: [{ type: TabStopType.RIGHT, position: wT - px(14) }] }),
      imgPar(D.jaugeRuban(pos, wTexte), { ap: 2, kn: true }),
      par(runs(it.phrase, { f: "cav", size: 21, color: C.brun }), { lh: 25, ap: 2 }),
    ];
    lignesTable.push(ligne([cell([imgPar(D.couture(String(i + 1).padStart(2, "0"), !dernier, hauteur, dernier ? 36 : hauteur))], wC), cell(textes, wT, { m: [0, 0, 0, 14] })],
      { height: { value: px(hauteur), rule: HeightRule.ATLEAST } }));
    if (!dernier) {
      lignesTable.push(ligne([cell([imgPar(D.couture(null, false, 16))], wC),
        cell([par([symbole("↓", 12, C.slate), ...runs(" conditionne", { f: "cavS", size: 16, color: C.slate })], { lh: 18, ind: { left: -px(15) } })], wT, { m: [0, 0, 0, 14] })],
      { height: { value: px(16), rule: HeightRule.ATLEAST } }));
    }
  });
  return [tbl(lignesTable, [wC, wT]), espace(6)];
}

// ------------------------------------------------------------------ jauges des mesures (page 2)
/** Lignes « libellé | valeur affichée | position de la valeur (%) | position du repère (%) | détail ». */
function jauges(lignes) {
  const items = lignes.map((l) => { const [lab, val, pv, pr, det] = l.split("|").map((s) => s.trim()); return { lab, val, pv: nb(pv), pr: nb(pr), det }; });
  const gap = 22, wCol = Math.floor((LARGEUR_PX - gap) / 2);
  const cellule = (it) => it ? cell([
    par([...runs(it.lab, { f: "jakB", size: 13 }), ...runs("\t"), ...runs(it.val, { f: "monoB", size: 13 })], { lh: 18, ap: 1, kn: true, tabs: [{ type: TabStopType.RIGHT, position: px(wCol) }] }),
    imgPar(D.jaugeMesure(it.pv, it.pr, wCol), { kn: true }),
    par(runs(it.det || "", { f: "jak", size: 11, color: C.slate }), { lh: 15, ap: 13 }),
  ], px(wCol)) : cell([], px(wCol));
  const rows = [];
  for (let i = 0; i < items.length; i += 2) rows.push(ligne([cellule(items[i]), cell([], px(gap)), cellule(items[i + 1])]));
  return [tbl(rows, [px(wCol), px(gap), px(wCol)]), espace(4)];
}

// ------------------------------------------------------------------ ruban de 100 F (page 2)
function repartition(corps) {
  const titre = (corps.find((b) => b.startsWith("titre:")) || "").slice(6).trim();
  const note = (corps.find((b) => b.startsWith("note:")) || "").slice(5).trim();
  const items = corps.filter((b) => !/^(titre|note):/.test(b)).map((l) => {
    const [lab, val, col] = l.split("|").map((s) => s.trim()); return { lab, val: nb(val), col: (col || "#525252").replace("#", "") };
  });
  const W = Math.floor(LARGEUR_PX - 34);
  const segments = items.map((it, i) => ({ valeur: it.val, couleur: it.col,
    texte: `${frn(it.val)} F${i === 0 ? ` · ${it.lab.replace(/^Achats de /i, "").toLowerCase()}` : ""}`, court: `${frn(it.val)} F` }));
  const legende = items.flatMap((it, i) => runs(`${frn(it.val)} F ${it.lab.charAt(0).toLowerCase()}${it.lab.slice(1)}`.replace(/ /g, "\u00A0") + (i < items.length - 1 ? "     " : ""),
    { f: "jak", size: 11.5, color: i === items.length - 1 ? C.ink : C.slate, run: i === items.length - 1 ? { bold: true } : {} }));
  const contenu = [
    ...(titre ? [par(runs(titre, { f: "sora", size: 15 }), { lh: 20, ap: 10, kn: true })] : []),
    imgPar(D.barreRuban(segments, W), { ap: 8, kn: true }),
    par(legende, { lh: 16, ap: note ? 6 : 0, kn: !!note }),
    ...(note ? [par(runs(note, { f: "cav", size: 21, color: C.brun }), { lh: 26 })] : []),
  ];
  return [tbl([ligne([cell(contenu, LARGEUR, { fill: "FFFFFF", borders: boite(), m: [14, 16, 12, 16] })])], [LARGEUR]), espace(14)];
}

// ------------------------------------------------------------------ chiffres clés (cartes noires, chiffres or)
function chiffres(lignes) {
  const items = lignes.map((l) => { const i = l.indexOf("|"); return [l.slice(0, i).trim(), l.slice(i + 1).trim()]; });
  const gap = 12, w = Math.floor((LARGEUR - px(gap) * (items.length - 1)) / items.length);
  const cellules = [], largeurs = [];
  items.forEach(([valeur, txt], i) => {
    if (i) { cellules.push(cell([], px(gap))); largeurs.push(px(gap)); }
    cellules.push(cell([par(runs(valeur, { f: "monoB", size: 26, color: C.or }), { lh: 32, ap: 4, kn: true }), par(runs(txt, { f: "jak", size: 13, color: "FFFFFF" }), { lh: 18 })],
      w, { fill: C.ink, m: [16, 18, 16, 18] }));
    largeurs.push(w);
  });
  return [tbl([ligne(cellules)], largeurs), espace(10)];
}

// ------------------------------------------------------------------ décision du dirigeant
/** cases: a | b | c ; champs: Date | Nom… ; coupon: BON POUR ACCORD | N° 0042 (la case dorée de droite). */
function decision(lignes) {
  const o = kv(lignes);
  const liste = (k) => (o[k] || "").split("|").map((x) => x.trim()).filter(Boolean);
  const cases = liste("cases"), champs = liste("champs"), coupon = liste("coupon");
  const wCoupon = coupon.length ? px(140) : 0, wMain = LARGEUR - wCoupon;
  const nCol = Math.max(champs.length, 1);
  const widths = nCol === 2 ? [px(190), wMain - px(190)] : Array.from({ length: nCol }, () => Math.floor(wMain / nCol));
  const cellCases = cell([
    par(runs("Votre décision", { f: "monoB", size: 10, sp: 1.8, caps: true }), { lh: 14, ap: 8 }),
    par(cases.flatMap((c) => [symbole("□", 12), ...runs(` ${c}`, { f: "jakB", size: 13 }), ...runs("          ")]), { lh: 18 }),
  ], wMain, { span: nCol, m: [12, 16, 6, 16] });
  const cellChamps = champs.map((c, j) => cell([
    par([], { lh: 28, border: { bottom: { style: BorderStyle.SINGLE, size: 6, color: C.ink, space: 1 } } }),
    par(runs(c, { f: "jak", size: 11.5, color: C.slate }), { lh: 15 }),
  ], widths[j], { m: [0, j === nCol - 1 ? 16 : 8, 8, j === 0 ? 16 : 8] }));
  const droit = coupon.length ? cell([par(runs(coupon[0], { f: "sora", size: 14 }), { lh: 17, al: AlignmentType.CENTER, ap: 4 }),
    par(runs(coupon[1] || "", { f: "monoB", size: 9.5, sp: 1.2 }), { lh: 12, al: AlignmentType.CENTER })], wCoupon,
  { fill: C.or, va: VerticalAlign.CENTER, borders: { left: bd(2, C.ink, BorderStyle.DASHED) }, m: [10, 8, 10, 8], rowSpan: champs.length ? 2 : 1 }) : null;
  const rows = [ligne([cellCases, ...(droit ? [droit] : [])]), ...(champs.length ? [ligne(cellChamps)] : [])];
  return [tbl(rows, coupon.length ? [...widths, wCoupon] : widths, boite()), espace(10)];
}

module.exports = { entete, etiquette, echelle, jauges, repartition, chiffres, decision, lib };
