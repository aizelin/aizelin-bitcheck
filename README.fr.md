<div align="center">

# aizelin-bitcheck

**Français** · [English](README.md)

**Le fichier chargé dans le FPGA correspond-il au circuit voulu ?**<br/>
Un contrôleur indépendant relit un flux ECP5, reconstruit le circuit et le compare à la netlist Yosys.

[![Licence : Apache-2.0](https://img.shields.io/badge/licence-Apache--2.0-blue)](LICENSE)
![état: prototype](https://img.shields.io/badge/%C3%A9tat-prototype-c2410c)
![puce: LFE5UM5G-85F](https://img.shields.io/badge/puce-LFE5UM5G--85F-283272)
![Python: 3, sans paquet tiers](https://img.shields.io/badge/Python-3%2C%20sans%20paquet%20tiers-283272)

[En bref](#en-bref) · [Principe](#principe) · [Usage](#usage) · [Vérifié](#ce-qui-est-vérifié) · [Hypothèses](#hypothèses-de-confiance) · [Limites](#limites) · [Mesures](#mesures)

</div>

---

> [!IMPORTANT]
> **Prototype testé, sans preuve formelle.** Il est validé sur les trois petits circuits de `examples/`, pas encore sur un processeur.

## En bref

| | |
|---|---|
| **Ce que c'est** | Un outil en Python qui accepte ou refuse un fichier `.bit` en le comparant à la netlist de Yosys |
| **À qui il évite de faire confiance** | `nextpnr`, `ecppack` et `ecpunpack` |
| **Ce qui reste de confiance** | La base Trellis, la netlist Yosys, le code du contrôleur et la puce |
| **Puce prise en charge** | ECP5 LFE5UM5G-85F |

## Principe

<p align="center">
  <img alt="Yosys produit une netlist, nextpnr et ecppack, non fiables, produisent le fichier .bit ; bitcheck décode ce fichier avec la base Trellis, reconstruit le circuit et l'accepte ou le rejette face à la netlist" src="docs/img/how-it-works.fr.svg" width="640">
</p>

Seul le placement (cellule -> site) est pris à `nextpnr`, et un placement faux ne peut que faire refuser.

## Usage

```sh
python3 -m bitcheck.check flux.bit netlist.json routed.json broches.lpf [--db <base Trellis>]
tests/run.sh   # construit les exemples, vérifie, contrôle négatif, mutations
```

| Fichier | Produit par |
|---|---|
| `netlist.json` | `synth_ecp5 -json` (Yosys) |
| `routed.json` | `nextpnr-ecp5 --write` |

Testé avec Yosys 0.33, nextpnr 0.6 et Trellis 1.4. Sortie sur l'exemple `dsp` :

```text
ACCEPTÉ : 69 CCU2C, 8 L6MUX21, 51 LUT4, 5 MULT18X18D, 25 PFUMX, 154 TRELLIS_FF ; 5 ports ; 417 réglages inertes
```

## Ce qui est vérifié
LUT4, retenue (CCU2C), PFUMX/L6MUX21, bascules et leurs signaux de contrôle, RAM distribuée,
BRAM (réglages, broches, contenu initial), broches (site, sens, standard), routage et horloge
globale, absence de court-circuit, absence d'attache constante sur un fil routé vers une entrée
de bloc. Les sorties de PFUMX et L6MUX21 sont des points de coupure : le site est déduit des
cellules qui alimentent le multiplexeur, puis le multiplexeur du flux est comparé à la cellule.
Un réglage réparti sur plusieurs tuiles est recomposé, et refusé si les tuiles sont
incompatibles. Tout réglage à 1 du flux doit avoir servi, être inerte, ou
figurer dans `bitcheck/base_um5g85f.txt` (bits que la base ne décrit pas).

Exigés, sinon refus :
- l'IDCODE (`VERIFY_ID`) avant toute écriture, et un CRC contrôlé couvrant chaque écriture
  (dictionnaire, trames, mémoires EBR) ;
- l'écriture des 2048 mots de chaque bloc de BRAM utilisé ;
- dans la banque de chaque sortie, la tension (`BANK.VCCIO`) du standard de la sortie, dans chaque
  tuile de banque qui la règle ;
- des cellules dont chaque paramètre et chaque port est traité : les inversions de la netlist
  (`CLKMUX`, `LSRMUX`, `CEMUX`, `WCKMUX`, `WREMUX`, `*MUX` de la BRAM) sont appliquées au signal
  attendu ; le chargement asynchrone (`LSRMODE=PRLD`) et tout paramètre inconnu sont refusés.

## Hypothèses (de confiance)
- base Trellis, netlist Yosys, code du contrôleur, puce ;
- une entrée non routée vaut 1 ; une attache « 0 » sur un fil CLK ou LSR est vue comme 1 ;
  le bit d'adresse écrit p d'une RAM distribuée va à l'entrée D, B, C, A de la LUT.
  Les deux dernières sont déduites des flux produits, pas d'une documentation ;
- `PDPW16KD.DATA_WIDTH_R` est un second nom des bits de `DP16KD.DATA_WIDTH_B` (même tuile,
  mêmes bits d'après la base Trellis) ;
- la base partage un bit entre `BASE_TYPE` et `PULLMODE` d'une broche, et le flux le met à la
  valeur de `PULLMODE` : les autres bits du type sont alors admis, s'ils y sont tous et si la
  broche est vérifiée ;
- ecppack écrit le type d'une broche dans deux tuiles (une seule quand l'autre n'a aucun bit à 1) :
  chacune doit porter tous ses bits, hors celui que `PULLMODE` met à 0 ;
- ecppack n'écrit `BANK.VCCIO` que dans les banques qui portent une sortie (observé avec
  nextpnr 0.6 et Trellis 1.4) ;
- `SRMODE` omis par la netlist vaut `LSR_OVER_CE`, défaut du modèle Yosys ;
- réglages inertes : tables et entrées de LUT jamais lues, tranches sans consommateur,
  sortie F non lue, attache d'une entrée de bloc non lue, horloge diffusée vers un quadrant vide.

## Limites
- une sortie LVCMOS33 du bord bas (banque 8) est refusée à tort : la base décode ses bits en
  `BIDIR_LVCMOS18` ;
- tension de banque : seul un design dont toutes les contraintes sont en LVCMOS33 ou LVTTL33 peut
  avoir une tension écrite (2,5 V et 1,8 V écrites sont refusées même demandées : une
  sortie LVCMOS25 ou LVCMOS18 est toujours refusée). Dans la base,
  1,2 V, 1,5 V et « aucune » ont le même codage hors banque 8 : le flux ne les distingue pas. Une
  banque sans sortie ne porte aucune tension dans le flux, rien n'y est vérifié. La tension
  réellement appliquée à la banque par la carte n'est pas dans le flux ;
- une sortie d'un autre standard que LVCMOS et LVTTL33 est refusée ;
- contraintes : seules les formes `LOCATE COMP x SITE y;` et `IOBUF PORT x ...;` sont lues, avec
  les commentaires `#` et `//` ; `FREQUENCY`, `BLOCK` et `SYSCONFIG` sont ignorées ; toute autre
  instruction, et tout attribut de broche autre que `IO_TYPE` à une valeur non admise, est refusé.
  Les attributs de broche posés dans le Verilog ne sont pas lus ;
- un seul flux de processeur a été accepté, et les contre-épreuves ne sont jouées que sur les exemples ;
- une fonction comparée a au plus 16 variables, au-delà elle est refusée ; un PFUMX ou L6MUX21
  dont le site ne se déduit pas n'est pas un point de coupure ;
- DSP : seul `MULT18X18D` combinatoire (MULT9, ALU54, registres internes refusés) ;
- non pris en charge (refus) : PLL, IOLOGIC, SERDES, broches bidirectionnelles ;
- une broche de BRAM que la netlist ne connecte pas et qu'aucun paramètre ne fixe n'est pas
  contrainte ; les attributs des cellules ne sont pas lus ;
- les mutations (`tests/mutate.py`) mesurent un taux de détection, sans seuil d'échec sauf pour
  les tuiles DSP, le contenu des BRAM et les attaches de fils routés (tout mutant doit y être
  refusé) ;
- une attache à 0 sur un fil que rien ne lit est admise partout, même si ce fil mène à une broche
  laissée libre par la netlist dans un bloc utilisé ;
- ni temps, ni électrique ; registre de contrôle et USERCODE non vérifiés ;
- l'égalité netlist = Verilog n'est pas traitée ;
- un fil à la fois muxé et câblé par défaut depuis une autre tuile n'est pas signalé.

## Mesures

Les cinq exemples sont acceptés et toute faute injectée par `tests/negatifs.py` est refusée. Pour les mutations d'un bit, une partie des mutants est acceptée : des réglages jugés sans effet par les règles d'inertie, qui ne sont pas prouvées. Chiffres et méthode : [docs/mesures.md](docs/mesures.md).

## Sources

Formats d'après le projet Trellis (prjtrellis, ISC) ; aucun code tiers n'est copié. La base de données (prjtrellis-db, CC0) n'est pas incluse : elle vient de l'installation locale.

## Contribuer, citer

Un flux accepté à tort, un circuit refusé sans raison ? Ouvrez une [issue](https://github.com/aizelin/aizelin-bitcheck/issues/new/choose), en français ou en anglais. Voir aussi [CONTRIBUTING.md](CONTRIBUTING.md) et [SECURITY.md](SECURITY.md). Pour citer ce travail : [CITATION.cff](CITATION.cff).

## Projets liés

Fait partie d'[Aizelin](https://github.com/aizelin/aizelin), un ordinateur RISC-V formellement vérifié. Voir aussi [nextpnr-ecp5-equiv](https://github.com/aizelin/nextpnr-ecp5-equiv).

## Licence

[Apache License 2.0](LICENSE) : usage libre, y compris commercial ; licence de brevets comprise. Voir [NOTICE](NOTICE).
