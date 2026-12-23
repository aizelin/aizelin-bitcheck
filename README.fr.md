# aizelin-bitcheck

**Français** · [English](README.md)

Contrôleur indépendant d'un flux de configuration ECP5 (LFE5UM5G-85F) : il relit le `.bit`,
reconstruit le circuit avec la base de données Trellis et le compare à la netlist Yosys.
Ni `nextpnr`, ni `ecppack`, ni `ecpunpack` ne sont crus.

État : **prototype**, validé sur trois petits designs (`examples/`). Pas encore passé sur un
processeur.

## Usage

    python3 -m bitcheck.check flux.bit netlist.json routed.json broches.lpf [--db <base Trellis>]
    tests/run.sh        # construit les exemples, vérifie, contrôle négatif, mutations

`netlist.json` : `synth_ecp5 -json`. `routed.json` : `nextpnr-ecp5 --write` ; seul le placement
(cellule -> site) en est lu, et un placement faux ne peut que faire refuser.
Python 3 sans paquet tiers ; testé avec Yosys 0.33, nextpnr 0.6, Trellis 1.4.

## Ce qui est vérifié
LUT4, retenue (CCU2C), PFUMX/L6MUX21, bascules et leurs signaux de contrôle, RAM distribuée,
BRAM (réglages, broches, contenu initial), multiplieurs MULT18X18D combinatoires, broches (site, sens, standard), routage et horloge
globale, absence de court-circuit, CRC et IDCODE quand le flux les porte. Tout réglage à 1 du flux doit avoir servi,
être inerte, ou figurer dans `bitcheck/base_um5g85f.txt` (bits que la base ne décrit pas).

## Hypothèses (de confiance)
- base Trellis, netlist Yosys, code du contrôleur, puce ;
- une entrée non routée vaut 1 ; une attache « 0 » sur un fil CLK ou LSR est vue comme 1 ;
  le bit d'adresse écrit p d'une RAM distribuée va à l'entrée D, B, C, A de la LUT.
  Les deux dernières sont déduites des flux produits, pas d'une documentation ;
- réglages inertes : tables et entrées de LUT jamais lues, tranches sans consommateur,
  sortie F non lue, attache d'une entrée de bloc non lue, horloge diffusée vers un quadrant vide.

## Limites
- un flux sans commande IDCODE ou sans contrôle CRC n'est pas refusé pour cela ;
- DSP : seul `MULT18X18D` combinatoire est pris en charge ;
- non pris en charge (refus) : PLL, IOLOGIC, SERDES, broches bidirectionnelles ;
- ni temps, ni électrique ; registre de contrôle et USERCODE non vérifiés ;
- l'égalité netlist = Verilog n'est pas traitée ;
- un fil à la fois muxé et câblé par défaut depuis une autre tuile n'est pas signalé.

## Mesures
Voir [docs/mesures.md](docs/mesures.md).

## Sources
Formats d'après le projet Trellis (prjtrellis, ISC) ; aucun code tiers n'est copié. La base de
données (prjtrellis-db, CC0) n'est pas incluse : elle vient de l'installation locale.

## Licence
[Apache License 2.0](LICENSE) : usage libre, y compris commercial ; licence de brevets incluse.
