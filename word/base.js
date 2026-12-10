/*
 * base.js — briques communes du rapport : texte en ligne, paragraphes à interligne exact, cellules, tableaux, images.
 * Les polices de la charte n'ont pas toutes les mêmes métriques sous Word et sous LibreOffice : le texte dessiné par les maquettes
 * (titres, étiquettes, jauges) utilise donc un interligne EXACT, exprimé en px CSS comme les maquettes.
 */
const {
  Paragraph, TextRun, Table, TableRow, TableCell, ImageRun, WidthType, BorderStyle, ShadingType, LineRuleType, TableLayoutType,
} = require("docx");
const { px, hp, C, F, GRAS } = require("./charte");

const bd = (largeurPx, couleur = C.ink, style = BorderStyle.SINGLE) => ({ style, size: Math.max(2, Math.round(largeurPx * 6)), color: couleur });
const AUCUN = { style: BorderStyle.NONE, size: 0, color: "FFFFFF" };
const SANS_BORDURE = { top: AUCUN, bottom: AUCUN, left: AUCUN, right: AUCUN };
const boite = (b = bd(1.5)) => ({ top: b, bottom: b, left: b, right: b });
const SYMBOLES = "Segoe UI Symbol"; // ✓ ✗ □ ↓ ≥ : absents des polices de la charte, Word les prend dans une police de symboles

/** Texte en ligne : **gras** autorisé (variante grasse de la famille). o = { f, size (px), color, sp (px), caps, run }. */
function runs(txt, o = {}) {
  const base = o.f || "jak";
  const sortie = [];
  for (const p of String(txt).split(/(\*\*[^*]+\*\*)/g)) {
    if (!p) continue;
    const gras = p.length > 4 && p.startsWith("**") && p.endsWith("**");
    const cle = gras && GRAS[base] ? GRAS[base] : base;
    sortie.push(new TextRun({
      text: gras ? p.slice(2, -2) : p, font: F[cle], size: hp(o.size || 13), color: o.color || C.ink,
      bold: gras && !GRAS[base] && !["sora", "pop", "script"].includes(base) ? true : undefined,
      allCaps: o.caps || undefined, characterSpacing: o.sp ? Math.round(o.sp * 15) : undefined, ...(o.run || {}),
    }));
  }
  return sortie;
}
/** Un symbole (✓ ✗ ~ □ ↓) dans une police de symboles. */
const symbole = (txt, taille = 13, couleur = C.ink) => new TextRun({ text: txt, font: SYMBOLES, size: hp(taille), color: couleur, bold: true });

/** Paragraphe à interligne exact. o = { lh, av, ap (px), al, ind, kn, kl, tabs, border }. */
const par = (children, o = {}) => new Paragraph({
  children, alignment: o.al, indent: o.ind, keepNext: o.kn, keepLines: o.kl === undefined ? true : o.kl, tabStops: o.tabs, border: o.border, style: o.st,
  spacing: { before: px(o.av || 0), after: px(o.ap || 0), line: px(o.lh || 18), lineRule: LineRuleType.EXACT },
});
/** Texte courant (une ligne de Markdown). */
const texte = (txt, o = {}) => par(runs(txt, o), { lh: o.lh || 19, ap: o.ap === undefined ? 8 : o.ap, ...o.p });
/** Intervalle vertical entre deux blocs (paragraphe vide à interligne exact) ; marqué pour être retiré en fin de page. */
const espace = (hauteurPx) => Object.assign(new Paragraph({ children: [], spacing: { before: 0, after: 0, line: Math.max(px(hauteurPx), 20), lineRule: LineRuleType.EXACT } }), { estEspace: true });

/** Image (objet de dessins.js) en ligne. */
const imgRun = (img, extra = {}) => new ImageRun({ type: "png", data: img.data, transformation: { width: img.width, height: img.height }, ...extra });
/** Paragraphe d'une image : interligne simple et marque de paragraphe minuscule (un interligne exact rogne l'image sous LibreOffice). */
const imgPar = (img, o = {}) => new Paragraph({
  children: [imgRun(img)], alignment: o.al, indent: o.ind, keepNext: o.kn, keepLines: true, run: { size: 2 },
  spacing: { before: px(o.av || 0), after: px(o.ap || 0), line: 240, lineRule: LineRuleType.AUTO },
});

/** Cellule. o = { fill, borders, m: [haut, droite, bas, gauche] (px), va, span, rowSpan }. */
function cell(children, w, o = {}) {
  const m = o.m || [0, 0, 0, 0];
  return new TableCell({
    children: children.length ? children : [par([], { lh: 4 })], width: { size: w, type: WidthType.DXA },
    borders: o.borders, margins: { top: px(m[0]), right: px(m[1]), bottom: px(m[2]), left: px(m[3]) },
    shading: o.fill ? { type: ShadingType.CLEAR, fill: o.fill, color: "auto" } : undefined,
    verticalAlign: o.va, columnSpan: o.span, rowSpan: o.rowSpan,
  });
}
const ligne = (cells, o = {}) => new TableRow({ children: cells, cantSplit: true, ...o });
function tbl(rows, widths, borders = {}) {
  return new Table({
    width: { size: widths.reduce((a, b) => a + b, 0), type: WidthType.DXA }, columnWidths: widths, layout: TableLayoutType.FIXED, rows,
    borders: { top: AUCUN, bottom: AUCUN, left: AUCUN, right: AUCUN, insideHorizontal: AUCUN, insideVertical: AUCUN, ...borders },
  });
}

/** « k: valeur » → { k: valeur }. */
function kv(lignes) { const o = {}; for (const l of lignes) { const i = l.indexOf(":"); if (i > 0) o[l.slice(0, i).trim()] = l.slice(i + 1).trim(); } return o; }
const nb = (s) => (s === undefined || s === "" || s === null ? null : parseFloat(String(s).replace(",", ".").replace(/[^0-9.\-]/g, "")));
const frn = (x) => String(Math.round(x * 10) / 10).replace(".", ",");
const sansGras = (s) => String(s).replace(/\*\*/g, "");

module.exports = { bd, AUCUN, SANS_BORDURE, boite, SYMBOLES, runs, symbole, par, texte, espace, imgRun, imgPar, cell, ligne, tbl, kv, nb, frn, sansGras };
