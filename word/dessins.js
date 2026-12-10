/*
 * dessins.js — décors et jauges du rapport, dessinés en SVG puis convertis en PNG (resvg). Seuls les décors et les jauges sont des
 * images : tout le texte du rapport reste du vrai texte Word. Dimensions en px CSS (page A4 de 794 × 1123 px, comme les maquettes).
 */
const { Resvg } = require("@resvg/resvg-js");
const { C, F, fichiersPolices } = require("./charte");

const ECHELLE = 3; // définition des PNG : 3 pixels par px CSS (impression nette)
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const f1 = (n) => Math.round(n * 100) / 100;
const hex = (c) => (String(c).startsWith("#") ? c : `#${c}`);
const borne = (x, a = 0, b = 100) => Math.min(Math.max(x, a), b);

const FONT_OPT = () => ({ fontFiles: fichiersPolices(), loadSystemFonts: false, defaultFontFamily: F.jak });

/** SVG → { data (PNG), width, height } ; la taille d'affichage est celle du viewBox (px CSS). */
function image(svg, echelle = ECHELLE) {
  const m = svg.match(/viewBox="0 0 ([\d.]+) ([\d.]+)"/);
  const w = parseFloat(m[1]), h = parseFloat(m[2]);
  const data = new Resvg(svg, { fitTo: { mode: "width", value: Math.round(w * echelle) }, font: FONT_OPT() }).render().asPng();
  return { data, width: w, height: h };
}

const svgOuvre = (w, h) => `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">`;

// ------------------------------------------------------------------ mesure de texte (pour prévoir les retours à la ligne)
const _mesures = new Map();
/** Largeur (px) d'un texte dans une famille de police, mesurée avec les polices du rapport. */
function mesurer(texte, famille, taille, interlettre = 0) {
  const cle = `${famille}|${taille}|${interlettre}|${texte}`;
  if (_mesures.has(cle)) return _mesures.get(cle);
  const svg = `${svgOuvre(3000, 200)}<text x="0" y="120" font-family="${esc(famille)}" font-size="${taille}" letter-spacing="${interlettre}">${esc(texte)}</text></svg>`;
  let largeur;
  try { largeur = new Resvg(svg, { font: FONT_OPT() }).getBBox().width; } catch (e) { largeur = NaN; }
  if (!(largeur > 0)) largeur = String(texte).length * taille * 0.55;
  _mesures.set(cle, largeur);
  return largeur;
}

/** Nombre de lignes qu'occupe un texte dans une largeur donnée (césure aux espaces, comme Word). */
function lignes(texte, famille, taille, largeur, interlettre = 0) {
  const espace = mesurer("a a", famille, taille, interlettre) - mesurer("aa", famille, taille, interlettre);
  let n = 1, x = 0;
  for (const mot of String(texte).split(/\s+/).filter(Boolean)) {
    const w = mesurer(mot, famille, taille, interlettre);
    if (x > 0 && x + espace + w > largeur) { n++; x = w; } else x += (x > 0 ? espace : 0) + w;
  }
  return n;
}

// ------------------------------------------------------------------ fond de page : papier millimétré + mètre ruban en marge
function fond() {
  const W = 794, H = 1123;
  const trame = (pas, couleur) => {
    let d = "";
    for (let x = 0; x < W; x += pas) d += `M${x + 0.5} 0V${H}`;
    for (let y = 0; y < H; y += pas) d += `M0 ${y + 0.5}H${W}`;
    return `<path d="${d}" stroke="${hex(couleur)}" stroke-width="1" fill="none" shape-rendering="crispEdges"/>`;
  };
  let longs = "", courts = "";
  for (let y = 0; y < H; y += 48) longs += `<rect x="0" y="${y}" width="26" height="1.5"/>`;
  for (let y = 0; y < H; y += 9.6) courts += `<rect x="15.6" y="${f1(y)}" width="10.4" height="1"/>`;
  return image(`${svgOuvre(W, H)}<rect width="${W}" height="${H}" fill="#fff"/>${trame(12, C.papierFin)}${trame(96, C.papier)}`
    + `<rect width="26" height="${H}" fill="${hex(C.or)}"/><g fill="#000">${longs}${courts}</g><rect x="26" width="1.5" height="${H}" fill="#000"/></svg>`, 2);
}

// ------------------------------------------------------------------ pastilles numérotées et couture
function pastilleSvg(cx, cy, r, num, plein, taille) {
  const fond = plein ? "#000" : hex(C.or), texte = plein ? hex(C.or) : "#000", trait = plein ? "" : ` stroke="#000" stroke-width="2"`;
  return `<circle cx="${cx}" cy="${cy}" r="${plein ? r : r - 1}" fill="${fond}"${trait}/>`
    + `<text x="${cx}" y="${cy + taille * 0.35}" text-anchor="middle" font-family="${F.monoB}" font-size="${taille}" fill="${texte}">${esc(num)}</text>`;
}

/** Bande verticale de la couture : pastille de 36 px en haut (num null : filet seul), filet pointillé jusqu'à `bas`. */
function couture(num, plein, hauteur, bas = hauteur) {
  const filet = bas > 18 ? `<line x1="18" y1="${num === null ? 0 : 18}" x2="18" y2="${bas}" stroke="#000" stroke-width="2" stroke-dasharray="6 4"/>` : "";
  return image(`${svgOuvre(36, hauteur)}${filet}${num === null ? "" : pastilleSvg(18, 18, 18, num, plein, 13)}</svg>`);
}

/** Pastille de 58 px des pages de mesure. */
function pastilleGrande(num, plein) {
  return image(`${svgOuvre(58, 58)}${pastilleSvg(29, 29, 29, num, plein, 20)}</svg>`);
}

// ------------------------------------------------------------------ jauges
/** Mètre ruban (page 1) : barre or graduée, curseur noir sur la valeur (pos en % ou null). */
function jaugeRuban(pos, W = 626) {
  let ticks = "";
  for (let i = 1; i < 50; i++) ticks += i % 5 ? `<rect x="${f1(W * i / 50 - 0.5)}" y="9" width="1" height="${22 * 0.4}"/>` : `<rect x="${f1(W * i / 10 - 5 * 0.3)}" y="9" width="1.5" height="22"/>`;
  const curseur = pos === null || pos === undefined ? ""
    : `<polygon points="${f1(W * borne(pos) / 100 - 7)},0 ${f1(W * borne(pos) / 100 + 7)},0 ${f1(W * borne(pos) / 100)},10" fill="#000"/>`;
  return image(`${svgOuvre(W, 31)}<rect x="0.75" y="9.75" width="${W - 1.5}" height="20.5" fill="${hex(C.or)}"/><g fill="#000">${ticks}</g>`
    + `<rect x="0.75" y="9.75" width="${W - 1.5}" height="20.5" fill="none" stroke="#000" stroke-width="1.5"/>${curseur}</svg>`);
}

/** Jauge d'une mesure (page 2) : barre graduée, repère du cabinet en or, valeur marquée par un triangle noir. */
function jaugeMesure(posValeur, posRepere, W = 328) {
  const x0 = 1, wi = W - 2, haut = 10;
  let ticks = "";
  for (let i = 1; i < 10; i++) ticks += `<rect x="${f1(x0 + wi * i / 10)}" y="${haut}" width="1" height="${14 * 0.45}"/>`;
  const repere = posRepere === null || posRepere === undefined ? ""
    : `<rect x="${f1(x0 + wi * borne(posRepere) / 100 - 0.5)}" y="${haut - 3.5}" width="4" height="23" fill="${hex(C.or)}" stroke="#000" stroke-width="1"/>`;
  const valeur = posValeur === null || posValeur === undefined ? ""
    : `<polygon points="${f1(x0 + wi * borne(posValeur) / 100 - 5)},${haut - 9} ${f1(x0 + wi * borne(posValeur) / 100 + 5)},${haut - 9} ${f1(x0 + wi * borne(posValeur) / 100)},${haut - 2}" fill="#000"/>`;
  return image(`${svgOuvre(W, 30)}<rect x="0.5" y="${haut - 0.5}" width="${W - 1}" height="15" fill="${hex(C.orPale)}" stroke="#000" stroke-width="1"/>`
    + `<g fill="#000">${ticks}</g>${repere}${valeur}</svg>`);
}

/** Ruban de 100 F : barre empilée (segments { texte, valeur, couleur, libelle }) ; le texte est affiché si le segment est assez large. */
function barreRuban(segments, W = 650) {
  const total = segments.reduce((a, s) => a + s.valeur, 0) || 1;
  const wi = W - 3;
  let x = 1.5, corps = "";
  segments.forEach((s, i) => {
    const w = (wi * s.valeur) / total;
    const sombre = ["000000", "525252"].includes(String(s.couleur).replace("#", "").toUpperCase());
    corps += `<rect x="${f1(x)}" y="1.5" width="${f1(w)}" height="40" fill="${hex(s.couleur)}"/>`;
    if (i > 0) corps += `<rect x="${f1(x)}" y="1.5" width="1.5" height="40" fill="${i === segments.length - 1 ? "#000" : "#fff"}"/>`;
    const texte = s.texte && s.texte.length * 6.6 + 16 <= w ? s.texte : s.court && s.court.length * 6.6 + 8 <= w ? s.court : "";
    if (texte) {
      const centre = i > 0;
      corps += `<text x="${f1(centre ? x + w / 2 : x + 8)}" y="26" text-anchor="${centre ? "middle" : "start"}" font-family="${F.monoB}" font-size="11" fill="${sombre ? "#fff" : "#000"}">${esc(texte)}</text>`;
    }
    x += w;
  });
  return image(`${svgOuvre(W, 43)}${corps}<rect x="0.75" y="0.75" width="${W - 1.5}" height="41.5" fill="none" stroke="#000" stroke-width="1.5"/></svg>`);
}

// ------------------------------------------------------------------ tampon du verdict
/** Mise en lignes du mot du verdict : une ligne si elle tient en 15 px au moins, sinon deux lignes équilibrées (« PAS ENCORE / BANCABLE »). */
function melangerMot(mot, dispo) {
  let taille = 25;
  while (taille > 15 && mesurer(mot, F.pop, taille) > dispo) taille -= 1;
  const mots = mot.split(" ");
  if (mesurer(mot, F.pop, taille) <= dispo || mots.length < 2) {
    while (taille > 12 && mesurer(mot, F.pop, taille) > dispo) taille -= 1;
    return { lignes: [mot], taille };
  }
  const coupes = mots.slice(1).map((_, k) => [mots.slice(0, k + 1).join(" "), mots.slice(k + 1).join(" ")]);
  const largeurMax = (c) => Math.max(...c.map((t) => mesurer(t, F.pop, 20)));
  const lignes = coupes.reduce((a, b) => (largeurMax(b) < largeurMax(a) ? b : a));
  taille = 22;
  while (taille > 12 && Math.max(...lignes.map((t) => mesurer(t, F.pop, taille))) > dispo) taille -= 1;
  return { lignes, taille };
}

/** Tampon incliné : cadre à double filet, mot du verdict en Poppins noir, qualificatif en capitales espacées. */
function tampon(titre, sous, largeur = 170) {
  const qual = String(sous || "").toUpperCase();
  const { lignes: mots, taille } = melangerMot(String(titre).toUpperCase(), largeur - 2 * 8 - 10);
  const hMot = mots.length === 1 ? taille : taille * 1.9; // deux lignes serrées
  const h = 10 + hMot + (qual ? 5 + 1.5 + 5 + 12 : 0) + 10 + 6; // marges, mot, filet et qualificatif, double bordure
  const W = Math.ceil(largeur + h * 0.2 + 14), H = Math.ceil(largeur * 0.16 + h + 14);
  const x = (W - largeur) / 2, y = (H - h) / 2;
  const ligne = qual ? `<line x1="${x + 11}" y1="${y + 3 + 10 + hMot + 5}" x2="${x + largeur - 11}" y2="${y + 3 + 10 + hMot + 5}" stroke="#000" stroke-width="1.5"/>`
    + `<text x="${W / 2}" y="${y + 3 + 10 + hMot + 5 + 1.5 + 5 + 9.5}" text-anchor="middle" font-family="${F.monoB}" font-size="10" letter-spacing="1.6" fill="#000">${esc(qual)}</text>` : "";
  const texteMot = mots.map((t, i) => `<text x="${W / 2}" y="${y + 3 + 10 + taille * 0.78 + i * taille * 0.92}" text-anchor="middle" font-family="${F.pop}" font-size="${taille}" fill="#000">${esc(t)}</text>`).join("");
  return image(`${svgOuvre(W, H)}<g transform="rotate(-9 ${W / 2} ${H / 2})"><rect x="${x}" y="${y}" width="${largeur}" height="${h}" fill="#fff" fill-opacity="0.78"/>`
    + `<rect x="${x + 0.75}" y="${y + 0.75}" width="${largeur - 1.5}" height="${h - 1.5}" fill="none" stroke="#000" stroke-width="1"/>`
    + `<rect x="${x + 3.75}" y="${y + 3.75}" width="${largeur - 7.5}" height="${h - 7.5}" fill="none" stroke="#000" stroke-width="1"/>`
    + `${texteMot}${ligne}</g></svg>`);
}

// ------------------------------------------------------------------ icône
/** Ampoule de l'éclairage de l'expert (icône de la maquette, 18 px). */
function ampoule() {
  return image(`${svgOuvre(18, 18)}<g transform="scale(0.75)" fill="none" stroke="#000" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">`
    + `<path d="M9 18h6"/><path d="M10 22h4"/><path d="M12 2a7 7 0 0 0-4 12.7c.6.5 1 1.2 1 2V17h6v-.3c0-.8.4-1.5 1-2A7 7 0 0 0 12 2z"/></g></svg>`);
}

module.exports = { image, mesurer, lignes, fond, couture, pastilleGrande, jaugeRuban, jaugeMesure, barreRuban, tampon, ampoule };
