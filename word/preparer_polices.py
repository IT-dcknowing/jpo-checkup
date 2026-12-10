#!/usr/bin/env python3
"""
preparer_polices.py — fabrique les polices TTF statiques du rapport Word (dossier word/fonts/).

À relancer seulement si l'on change de police ou de graisse. Source : les woff2 du front (checkup360-front/.../assets/fonts, sous-ensemble
« latin », licence SIL OFL 1.1). Word et LibreOffice n'embarquent que des TTF statiques, une graisse par famille : les polices variables
(Sora, Plus Jakarta Sans, JetBrains Mono, Caveat) sont donc instanciées à la graisse voulue puis renommées (« Sora ExtraBold »…).
Les polices déjà statiques (Mrs Saint Delafield, Poppins Black) sont seulement converties, noms inchangés.

    python word/preparer_polices.py            (nécessite : pip install fonttools brotli)
"""
from pathlib import Path

from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

RACINE = Path(__file__).resolve().parent.parent
SOURCE = RACINE / "checkup360-front" / "checkup360-front" / "assets" / "fonts"
SORTIE = Path(__file__).resolve().parent / "fonts"

# (fichier woff2, graisse ou None si police déjà statique, nom de famille du TTF produit, nom du fichier)
POLICES = [
    ("Sora-normal-46cba0e3-latin.woff2", 800, "Sora ExtraBold", "Sora-ExtraBold.ttf"),
    ("PlusJakartaSans-normal-d4d84dd1-latin.woff2", 400, "Plus Jakarta Sans", "PlusJakartaSans-Regular.ttf"),
    ("PlusJakartaSans-normal-d4d84dd1-latin.woff2", 700, "Plus Jakarta Sans Bold", "PlusJakartaSans-Bold.ttf"),
    ("JetBrainsMono-normal-0a7197f9-latin.woff2", 400, "JetBrains Mono", "JetBrainsMono-Regular.ttf"),
    ("JetBrainsMono-normal-0a7197f9-latin.woff2", 700, "JetBrains Mono Bold", "JetBrainsMono-Bold.ttf"),
    ("Caveat-normal-706a1c41-latin.woff2", 600, "Caveat SemiBold", "Caveat-SemiBold.ttf"),
    ("Caveat-normal-706a1c41-latin.woff2", 700, "Caveat Bold", "Caveat-Bold.ttf"),
    ("MrsSaintDelafield-normal-b5b8ee5c-latin.woff2", None, None, "MrsSaintDelafield-Regular.ttf"),
    ("Poppins-normal-df089f64-latin.woff2", None, None, "Poppins-Black.ttf"),
]


def renommer(police: TTFont, famille: str) -> None:
    """Famille = nom donné, style « Regular » : Word et LibreOffice retrouvent la police par ce nom, sans fausse graisse."""
    ps = famille.replace(" ", "")
    noms = police["name"]
    for nom_id, valeur in ((1, famille), (2, "Regular"), (3, f"{ps};preparer_polices"), (4, famille), (6, ps)):
        noms.setName(valeur, nom_id, 3, 1, 0x409)
        noms.setName(valeur, nom_id, 1, 0, 0)
    noms.names = [n for n in noms.names if n.nameID not in (16, 17, 21, 22, 25)]
    if "STAT" in police:  # reste des axes de la police variable ; LibreOffice refuse alors les graisses 600 et 800 embarquées
        del police["STAT"]
    police["OS/2"].usWeightClass = 400
    police["OS/2"].fsSelection = (police["OS/2"].fsSelection & ~0b100001) | 0b1000000  # ni gras ni italique : style Regular
    police["head"].macStyle = 0


def fabriquer() -> None:
    SORTIE.mkdir(exist_ok=True)
    for source, graisse, famille, fichier in POLICES:
        police = TTFont(SOURCE / source)
        if graisse is not None:
            police = instancer.instantiateVariableFont(police, {"wght": graisse})
            renommer(police, famille)
        police.flavor = None  # TTF, pas woff2
        police.save(SORTIE / fichier)
        print(fichier, (SORTIE / fichier).stat().st_size // 1024, "Ko")


if __name__ == "__main__":
    fabriquer()
