#!/usr/bin/env node
/*
 * md_vers_word.js — Markdown balisé → rapport Word (.docx) « Le Dossier sur mesure » (6 pages A4, une section par page)
 * Check-up 360 · Journées Portes Ouvertes DC-KNOWING
 *
 * Usage : node md_vers_word.js rapport.md rapport.docx
 * Mise en page : charte.js (couleurs, polices) · dessins.js (fond, jauges, tampon) · blocs.js · tableaux.js.
 * Syntaxe : voir GUIDE_MARKDOWN.txt. Tout le texte reste du vrai texte Word ; seuls le fond de page et les jauges sont des images.
 */
const fs = require("fs");
const path = require("path");
const JSZip = require("jszip");
const {
  Document, Packer, Paragraph, TextRun, Header, Footer, ImageRun, AlignmentType, LevelFormat, PageNumber, SectionType, VerticalAlign,
  HorizontalPositionRelativeFrom, VerticalPositionRelativeFrom, TextWrappingType, LineRuleType,
} = require("docx");
const D = require("./dessins");
const { px, hp, C, F, POLICES, PAGE_W, PAGE_H, MARGE_G, MARGE_D, LARGEUR, REPLI, polices } = require("./charte");
const { runs, par, texte, espace, imgPar, cell, ligne, tbl, kv, bd } = require("./base");
const B = require("./blocs");
const T = require("./tableaux");

const ICI = __dirname;
const H3 = (t) => par(runs(t, { f: "monoB", size: 10, sp: 1.8, caps: true }), { lh: 14, av: 12, ap: 8, kn: true });
const H2 = (t) => par(runs(t, { f: "sora", size: 18 }), { lh: 24, av: 12, ap: 8, kn: true });
const puce = (t) => new Paragraph({ numbering: { reference: "puces", level: 0 }, children: runs(t), spacing: { after: px(4), line: px(19), lineRule: LineRuleType.EXACT } });

// ------------------------------------------------------------------ analyse du Markdown
const nouvellePage = () => ({ children: [], pied: "", pagination: "Page" });

function optionsTableau(texteOpt) {
  const o = { petit: false };
  for (const morceau of texteOpt.split(";").map((s) => s.trim()).filter(Boolean)) {
    const m = /^(\w+)\s*:\s*(.*)$/.exec(morceau);
    if (!m) { o[morceau] = true; continue; }
    const liste = m[2].split(",").map((x) => parseFloat(x)).filter((x) => x > 0);
    o[m[1]] = m[1] === "boite" ? m[2] : liste;
  }
  return o;
}

function enteteDepuisTitre(titre, surtitre, premier, L, i) {
  const h = { titre, surtitre, premier };
  const m = /^Mesure (\d+) · (.+)$/.exec(titre);
  let suivant = i;
  if (m) {
    const n = m[1].padStart(2, "0");
    h.pastille = n; h.plein = n !== "03"; h.titre = m[2]; h.surtitre = `Mesure ${n}`;
    let j = i; while (j < L.length && !L[j].trim()) j++;
    const b = /^\*\*(.+?)\*\*\s*—\s*(.+)$/.exec(L[j] || "");
    if (b) { h.surtitre = `Mesure ${n} · ${b[1].replace(/\s*\/\s*100/, "/100")}`; h.script = b[2]; suivant = j + 1; }
  } else {
    const a = /^Annexe · (.+)$/.exec(titre);
    if (a) { h.surtitre = "Annexe"; h.titre = B.lib(a[1]); }
    const v = h.titre.indexOf(", ");
    if (v > 0) { h.script = h.titre.slice(v + 2); h.titre = h.titre.slice(0, v); }
  }
  return { h, suivant };
}

function bloc(genre, corps, meta) {
  const numero = String(meta.reference || "").split("-").pop();
  if (genre[0] === "scores") return B.echelle(corps);
  if (genre[0] === "jauges") return B.jauges(corps);
  if (genre[0] === "chiffres") return B.chiffres(corps);
  if (genre[0] === "cartes") return T.cartes(corps);
  if (genre[0] === "decision") return B.decision(corps.some((l) => l.startsWith("coupon:")) ? corps : [...corps, `coupon: BON POUR ACCORD | N° ${numero}`]);
  if (genre[0] === "graphique" && genre[1] === "repartition") return B.repartition(corps);
  return corps.map((l) => texte(l)); // bloc inconnu : son texte reste visible plutôt que de disparaître
}

function lire(md) {
  let meta = {};
  md = md.replace(/\r/g, "");
  const fm = md.match(/^---\n([\s\S]*?)\n---\n/);
  if (fm) { meta = kv(fm[1].split("\n")); md = md.slice(fm[0].length); }
  const L = md.split("\n");
  const pages = [nouvellePage()];
  let page = pages[0], i = 0, listeNum = 0, surtitre = "", opt = {}, tampon = "", tmp = [];
  const flush = () => { if (tmp.length) { page.children.push(texte(tmp.join(" "), tampon === "centre" ? { p: { al: AlignmentType.CENTER } } : {})); tmp = []; tampon = ""; } };
  const suivante = (k) => { while (k < L.length && !L[k].trim()) k++; return k; };
  while (i < L.length) {
    const l = L[i];
    if (/^```/.test(l)) {
      flush();
      const genre = l.slice(3).trim().split(/\s+/), corps = []; i++;
      while (i < L.length && !/^```/.test(L[i])) { if (L[i].trim()) corps.push(L[i].trim()); i++; }
      i++; page.children.push(...bloc(genre, corps, meta)); continue;
    }
    if (l.trim() === "===PAGE===") { flush(); pages.push((page = nouvellePage())); surtitre = ""; i++; continue; }
    if (/^# /.test(l)) {
      flush();
      const { h, suivant } = enteteDepuisTitre(l.slice(2).trim(), surtitre, pages.length === 1, L, i + 1);
      page.children.push(...B.entete(h)); surtitre = ""; i = suivant; continue;
    }
    if (/^## /.test(l)) {
      flush();
      const t = l.slice(3).trim();
      if (/^Vous repartez avec$/i.test(t)) {
        const items = []; let k = suivante(i + 1);
        while (k < L.length && /^- /.test(L[k])) { items.push(L[k].slice(2)); k++; }
        page.children.push(...T.repartez(t, items, meta.reference)); i = k; continue;
      }
      page.children.push(H2(t)); i++; continue;
    }
    if (/^### /.test(l)) { flush(); page.children.push(H3(l.slice(4))); i++; continue; }
    if (/^> \[!/.test(l)) {
      flush();
      const m = l.match(/^> \[!(\w+)\]\s*(.*)$/), corps = []; i++;
      while (i < L.length && /^>/.test(L[i])) { corps.push(L[i].replace(/^>\s?/, "")); i++; }
      page.children.push(...T.encadre(m[1], m[2], corps)); continue;
    }
    if (/^\|/.test(l)) {
      flush();
      const t = []; while (i < L.length && /^\|/.test(L[i])) { t.push(L[i]); i++; }
      if (opt.grille) { // le paragraphe qui suit la grille devient sa dernière case
        const k = suivante(i), note = [];
        let q = k; while (q < L.length && L[q].trim() && !/^(#|\||```|>|<!--|- |===)/.test(L[q])) { note.push(L[q].trim()); q++; }
        if (note.length) { opt.note = note.join(" "); i = q; }
      }
      page.children.push(...T.tableau(t, opt)); opt = {}; continue;
    }
    if (/^- /.test(l)) { flush(); page.children.push(puce(l.slice(2))); i++; continue; }
    if (/^\d+\. /.test(l)) {
      flush();
      if (!(i > 0 && /^\d+\. /.test(L[i - 1]))) listeNum++;
      page.children.push(new Paragraph({ numbering: { reference: "num", level: 0, instance: listeNum }, children: runs(l.replace(/^\d+\. /, "")), spacing: { after: px(4), line: px(19), lineRule: LineRuleType.EXACT } }));
      i++; continue;
    }
    if (!l.trim()) { flush(); i++; continue; }
    if (/^<!-- mention -->/.test(l)) {
      flush(); i++; const b = [];
      while (i < L.length && L[i].trim()) { b.push(L[i].trim()); i++; }
      page.children.push(par(runs(b.join(" "), { f: "jak", size: 10.5, color: C.slate }), { lh: 13, av: 0, ap: 4 })); continue;
    }
    const d = /^<!--\s*(surtitre|pied|pagination|table)\s*:(.*?)-->/.exec(l);
    if (d) {
      const v = d[2].trim();
      if (d[1] === "table") opt = optionsTableau(v);
      else if (d[1] === "surtitre") surtitre = v;
      else if (d[1] === "pied") page.pied = v;
      else page.pagination = v;
      i++; continue;
    }
    if (/^<!-- centre -->/.test(l)) { flush(); tampon = "centre"; i++; continue; }
    if (/^<!--/.test(l)) { while (i < L.length && !/-->/.test(L[i])) i++; i++; continue; } // autres commentaires : ignorés
    tmp.push(l.trim()); i++;
  }
  flush();
  return { meta, pages };
}

// ------------------------------------------------------------------ en-tête, pied de page et fond
function fondDePage(fond) {
  return new Paragraph({ spacing: { before: 0, after: 0, line: 20, lineRule: LineRuleType.EXACT }, children: [new ImageRun({
    type: "png", data: fond.data, transformation: { width: PAGE_W / 15, height: PAGE_H / 15 }, altText: { name: "Fond", title: "Fond", description: "Papier millimétré et mètre ruban" },
    floating: { horizontalPosition: { relative: HorizontalPositionRelativeFrom.PAGE, offset: 0 }, verticalPosition: { relative: VerticalPositionRelativeFrom.PAGE, offset: 0 },
      behindDocument: true, allowOverlap: true, layoutInCell: true, wrap: { type: TextWrappingType.NONE } },
  })] });
}

function enteteDePage(premier, meta, fond, logo) {
  const h = premier ? 34 : 28, wLogo = Math.round(h * 636 / 204);
  const droite = premier
    ? [par(runs("Journées Portes Ouvertes · 16–18 déc. 2026", { f: "mono", size: 10, sp: 1.5, caps: true, color: C.gris }), { lh: 16, al: AlignmentType.RIGHT }),
      par(runs(`Réf. ${meta.reference || ""} · Confidentiel`, { f: "mono", size: 10, sp: 1.5, caps: true, color: C.gris }), { lh: 16, al: AlignmentType.RIGHT })]
    : [par(runs(`${meta.entreprise || ""} · Réf. ${meta.reference || ""}`, { f: "mono", size: 11, sp: 1.7, caps: true, color: C.gris }), { lh: 16, al: AlignmentType.RIGHT })];
  const wDroite = px(premier ? 330 : 450);
  const image = imgPar({ data: logo, width: wLogo, height: h });
  return new Header({ children: [fondDePage(fond), tbl([ligne([cell([image], LARGEUR - wDroite, { va: VerticalAlign.TOP }), cell(droite, wDroite, { va: VerticalAlign.TOP })])], [LARGEUR - wDroite, wDroite]), espace(1)] });
}

function piedDePage(page) {
  const filet = { top: bd(1.5) };
  const wG = px(250), wD = LARGEUR - wG;
  const lignesPied = page.pied ? [par(runs(page.pied, { f: "mono", size: 9.5, sp: 0.3, color: C.gris }), { lh: 14, al: AlignmentType.RIGHT, st: "Pied" })] : [];
  const pagination = par([...runs(`${page.pagination} `, { f: "mono", size: 9.5, sp: 0.3, color: C.gris }),
    new TextRun({ children: [PageNumber.CURRENT], font: F.mono, size: hp(9.5), color: C.gris, characterSpacing: 5 }),
    ...runs(" / ", { f: "mono", size: 9.5, sp: 0.3, color: C.gris }),
    new TextRun({ children: [PageNumber.TOTAL_PAGES], font: F.mono, size: hp(9.5), color: C.gris, characterSpacing: 5 })], { lh: 14, al: AlignmentType.RIGHT, st: "Pied" });
  const gauche = par(runs("The bespoke partner", { f: "script", size: 28 }), { lh: 30 });
  return new Footer({ children: [tbl([ligne([cell([gauche], wG, { borders: filet, m: [8, 0, 0, 0], va: VerticalAlign.BOTTOM }), cell([...lignesPied, pagination], wD, { borders: filet, m: [8, 0, 0, 0] })])], [wG, wD]), espace(1)] });
}

// ------------------------------------------------------------------ document
/** Retire l'intervalle qui suit le dernier bloc d'une page (il pourrait pousser une page blanche) ; un tableau final garde le paragraphe de fin de section. */
function sansEspaceFinal(enfants) {
  const reste = [...enfants];
  while (reste.length && reste[reste.length - 1].estEspace) reste.pop();
  return reste.length ? reste : [espace(1)];
}

/** Markdown balisé (texte) → document Word (Buffer). Utilisé par la CLI et par la fonction Vercel api/docx.js. */
async function convertir(markdown) {
  const { meta, pages } = lire(markdown);
  const fond = D.fond();
  const logo = fs.readFileSync(path.join(ICI, "logo_rapport.png"));
  const sections = pages.map((p, i) => ({
    properties: { type: i ? SectionType.NEXT_PAGE : undefined, page: { size: { width: PAGE_W, height: PAGE_H }, margin: { top: px(i ? 72 : 79), bottom: px(84), left: MARGE_G, right: MARGE_D, header: px(30), footer: px(26) } } },
    ...(i < 2 ? { headers: { default: enteteDePage(i === 0, meta, fond, logo) } } : {}), // les pages suivantes reprennent l'en-tête de la page 2
    footers: { default: piedDePage(p) }, children: sansEspaceFinal(p.children),
  }));
  const doc = new Document({
    creator: "DC-KNOWING", title: `Diagnostic financier — ${meta.entreprise || ""}`, fonts: polices(),
    styles: { default: { document: { run: { font: F.jak, size: hp(13), language: { value: "fr-FR" } }, paragraph: { spacing: { before: 0, after: 0, line: 20, lineRule: LineRuleType.EXACT } } } },
      paragraphStyles: [{ id: "Pied", name: "Pied de page", basedOn: "Normal", run: { font: F.mono, size: hp(9.5), color: C.gris, characterSpacing: 5 } }] },
    numbering: { config: [
      { reference: "puces", levels: [{ level: 0, format: LevelFormat.BULLET, text: "•", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 360, hanging: 260 } }, run: { color: C.brun, bold: true } } }] },
      { reference: "num", levels: [{ level: 0, format: LevelFormat.DECIMAL, text: "%1.", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 360, hanging: 300 } }, run: { bold: true } } }] },
    ] },
    sections,
  });
  return apresTraitement(await Packer.toBuffer(doc));
}

/** Retouches du paquet : polices embarquées conservées à l'enregistrement dans Word, police de repli Arial, sans entrées de dossier. */
async function apresTraitement(tampon) {
  const zip = await JSZip.loadAsync(tampon);
  const familles = Object.fromEntries(Object.values(POLICES).map((p) => [p.nom, p.famille]));
  const sortie = new JSZip();
  for (const nom of Object.keys(zip.files)) {
    const f = zip.files[nom];
    if (f.dir) continue;
    let contenu = await f.async("nodebuffer");
    if (nom === "word/settings.xml") {
      const s = contenu.toString("utf8");
      contenu = Buffer.from(/<w:displayBackgroundShape\/>/.test(s) ? s.replace("<w:displayBackgroundShape/>", "<w:displayBackgroundShape/><w:embedTrueTypeFonts/>") : s.replace(/(<w:settings[^>]*>)/, "$1<w:embedTrueTypeFonts/>"), "utf8");
    } else if (nom === "word/fontTable.xml") {
      const s = contenu.toString("utf8").replace(/<w:font w:name="([^"]+)">(<w:family w:val="auto"\/>)?/g, (m, n) => `<w:font w:name="${n}"><w:altName w:val="${REPLI}"/><w:family w:val="${familles[n] || "auto"}"/>`);
      contenu = Buffer.from(s, "utf8");
    }
    sortie.file(nom, contenu, { createFolders: false });
  }
  return sortie.generateAsync({ type: "nodebuffer", compression: "DEFLATE", compressionOptions: { level: 9 } });
}

async function main(src, dst) {
  fs.writeFileSync(dst, await convertir(fs.readFileSync(src, "utf8")));
  console.log("OK", dst);
}

module.exports = { convertir };
if (require.main === module) main(process.argv[2], process.argv[3]).catch((e) => { console.error(e); process.exit(1); });
