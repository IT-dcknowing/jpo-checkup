/*
 * charte.js — charte graphique du rapport « Le Dossier sur mesure » (maquettes 05_maquettes) : couleurs, polices, unités.
 * Les maquettes sont en pixels CSS (page A4 de 794 × 1123 px) : 1 px = 15 DXA = 1,5 demi-point de police.
 */
const fs = require("fs");
const path = require("path");

const px = (n) => Math.round(n * 15); // px CSS → DXA (vingtièmes de point)
const hp = (n) => Math.round(n * 1.5); // taille de police en px CSS → demi-points Word
const EMU = 9525; // 1 px = 9525 EMU

const C = {
  ink: "000000", slate: "525252", gris: "3D3D3D", or: "FFD700", orPale: "FFF3A3", creme: "FEF9E7", brun: "785C03", blanc: "FFFFFF",
  papier: "F3EED4", papierFin: "FAF7EA", trait: "000000",
};

// Page A4 : ruban de 26 px à gauche, contenu à 44 px du ruban et à 46 px du bord droit.
const PAGE_W = 11906, PAGE_H = 16838;
const MARGE_G = px(70), MARGE_D = px(46);
const LARGEUR = PAGE_W - MARGE_G - MARGE_D; // 10166 DXA ≈ 678 px
const LARGEUR_PX = LARGEUR / 15;

// Polices : une famille Word par graisse (Word n'embarque qu'une graisse par famille). Fichiers dans word/fonts/ (licence OFL).
const POLICES = {
  sora: { nom: "Sora ExtraBold", fichier: "Sora-ExtraBold.ttf", famille: "swiss" },
  jak: { nom: "Plus Jakarta Sans", fichier: "PlusJakartaSans-Regular.ttf", famille: "swiss" },
  jakB: { nom: "Plus Jakarta Sans Bold", fichier: "PlusJakartaSans-Bold.ttf", famille: "swiss" },
  mono: { nom: "JetBrains Mono", fichier: "JetBrainsMono-Regular.ttf", famille: "modern" },
  monoB: { nom: "JetBrains Mono Bold", fichier: "JetBrainsMono-Bold.ttf", famille: "modern" },
  cavS: { nom: "Caveat SemiBold", fichier: "Caveat-SemiBold.ttf", famille: "script" },
  cav: { nom: "Caveat Bold", fichier: "Caveat-Bold.ttf", famille: "script" },
  script: { nom: "Mrs Saint Delafield", fichier: "MrsSaintDelafield-Regular.ttf", famille: "script" },
  pop: { nom: "Poppins Black", fichier: "Poppins-Black.ttf", famille: "swiss" },
};
const DOSSIER_POLICES = path.join(__dirname, "fonts");
const REPLI = "Arial"; // police de repli lisible si une police embarquée n'est pas chargée (Word l'utilise via w:altName)
const F = Object.fromEntries(Object.entries(POLICES).map(([k, v]) => [k, v.nom]));
const GRAS = { jak: "jakB", mono: "monoB", cavS: "cav" }; // variante grasse d'une famille

function fichiersPolices() {
  const fichiers = Object.values(POLICES).map((p) => path.join(DOSSIER_POLICES, p.fichier));
  const repli = path.join(DOSSIER_POLICES, "LiberationSans-Regular.ttf"); // glyphes absents (≥, ✓…) dans les images
  return [...fichiers, ...(fs.existsSync(repli) ? [repli] : [])].filter(fs.existsSync);
}

/** Polices à embarquer dans le .docx (option `fonts` de docx). */
function polices() {
  return Object.values(POLICES).map((p) => ({ name: p.nom, data: fs.readFileSync(path.join(DOSSIER_POLICES, p.fichier)) }));
}

module.exports = { px, hp, EMU, C, PAGE_W, PAGE_H, MARGE_G, MARGE_D, LARGEUR, LARGEUR_PX, POLICES, F, GRAS, REPLI, fichiersPolices, polices };
