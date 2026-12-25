# Mesures

**Français** · [English](mesures.en.md)

Flot : Yosys 0.33, nextpnr 0.6, ecppack 1.4, puce LFE5UM5G-85F. Commande : `tests/run.sh`.

## Designs

| design | cellules | vérification |
|---|---|---|
| `counter` | 8 LUT4, 14 CCU2C, 28 FF, 9 broches | acceptée, 30 s, 0,8 Go |
| `mem` | 42 LUT4, 15 PFUMX, 8 L6MUX21, 11 CCU2C, 19 FF, 1 DPR16X4, 1 DP16KD, 12 broches | acceptée, 34 s, 0,8 Go |
| `dsp` | 51 LUT4, 25 PFUMX, 8 L6MUX21, 69 CCU2C, 154 FF, 5 MULT18X18D | acceptée, 0,8 Go |
| `wide` | 375 LUT4, 152 PFUMX, 64 L6MUX21, 264 FF, 6 DP16KD | acceptée, 0,8 Go |
| `widths` | 73 LUT4, 17 PFUMX, 2 L6MUX21, 66 FF, 4 DP16KD (lecture en 9, 4, 2 et 1 bits), 15 broches | acceptée, 18 s, 0,8 Go |

L'essentiel du temps est le chargement de la base ; il dépend peu de la taille du design.

## Test différentiel contre ecpunpack
`counter` : 977 réglages sur 977 identiques. `mem` : 1688 sur 1689 (une entrée de repli
`EBR2.MODE _NONE_`, seul écart que le script admet) ; contenu BRAM identique, flux compressé ou
non. `dsp` : 4583 sur 4583. `wide` : 6750 sur 6750. Un mot réparti sur deux tuiles est comparé avec la convention
d'ecpunpack (un bit absent d'une tuile y prend sa valeur par défaut).

## Contrôles négatifs
`tests/flux.py`, tous refusés : `VERIFY_ID` absent, tardif ou à IDCODE faux, écriture (trames,
dictionnaire, EBR) sans CRC, `RESET_CRC` avant le CRC, octet altéré.

`tests/negatifs.py`, tous refusés : table de LUT modifiée, valeur de remise à zéro, données de
bascules échangées, broches échangées, placements échangés, contenu de la BRAM et de la RAM
distribuée, bloc de BRAM écrit en partie, inversions déclarées par la netlist que le flux ne fait
pas (`LSRMUX`, `WCKMUX`, `WREMUX`, `*MUX` de la BRAM), `LSRMODE=PRLD`, paramètres inconnus, flux
écrivant la RAM distribuée sur le mauvais front, attache à 0 ajoutée sur une entrée routée de BRAM
ou de multiplieur, `GSR`, `CEMUX`, `SD`, `LSRMODE` ou `REGSET` changé sur une bascule utilisée,
sélection ou entrées d'un PFUMX ou d'un L6MUX21 changées, sélection d'un PFUMX forcée dans le flux, `WRITEMODE_A` faux (flux ou netlist) sur un
bloc dont les deux bits sont dans deux tuiles, bit de sélection PDPW16KD ajouté à un bloc DP16KD, `DATA_WIDTH_B` faux (flux ou netlist, chaque largeur),
bit retiré du type d'une broche de sortie, ou ajouté sur une tuile sans broche, type d'une broche (sortie ou entrée) effacé d'une seule de ses tuiles,
tuile de broche vidée, `F3B3` ou `F1B8` seul effacé, `SRMODE` omis par la netlist et `ASYNC` dans le flux,
tension des banques à sorties effacée, ou remplacée par 2V5 ou 1V8 (banque par banque, puis toutes).
Admis : les cinq mêmes réglages, ou une table de LUT, changés dans une tranche vide. Accepté : ce dernier flux avec la netlist
correspondante.

Sans le refus d'une attache sur une entrée routée, `tests/negatifs.py` accepte un flux faux (`mem`).
Sans la recomposition des réglages à zéro sur plusieurs tuiles, les points de coupure ou le second
nom `PDPW16KD.DATA_WIDTH_R`, le flux correct de `wide` est refusé.

## Mutations du flux (`tests/mutate.py`, un bit par essai, 300 essais par campagne, graine 1)

| campagne | `counter` | `mem` | `dsp` |
|---|---|---|---|
| bit à 1 mis à 0 | 46,0 % | 65,0 % | 81,7 % |
| bit à 0 mis à 1, tuile occupée | 99,7 % | 94,3 % | 97,0 % |
| bit quelconque de la puce | 88,7 % | 87,0 % | 87,7 % |
| bit de contenu BRAM | sans objet | 100 % | sans objet |
| tuile DSP, bit effacé ou ajouté | sans objet | sans objet | 100 % (600) |
| attache d'une entrée de bloc routée | 100 % (8) | 100 % (19) | 100 % (173) |

Avec la version précédente du contrôleur et 500 essais, bit quelconque sur `dsp` : 63 mutants
acceptés, relevés un par un (`--detail`). 59 règlent une tranche sans cellule (45 tables de LUT, 11 réglages de bascule ou de tranche, 3 choix de sortie F)
et 4 attachent à 0 une entrée d'un bloc sans cellule. D'après la base, aucun ne mène à une cellule
placée ni à un arc actif. Sans le refus d'une attache sur un fil routé, aucun des 192 mutants de la
dernière ligne sur `mem` et `dsp` n'était détecté.

Les mutants acceptés, classés par le script :

- bit effacé : réglage jamais lu (attaches de blocs inutilisés, logique morte, broches
  inutilisées), case de table de LUT inatteignable car une entrée est constante, bit fixe du
  gabarit, ou `CLAMP` d'une broche (retour à la valeur par défaut, admise : attribut électrique
  non fixé par les contraintes) ;
- bit ajouté : réglage créé mais jamais lu (surtout des tables de LUT de tranches vides ;
  aussi bascules inutilisées, attaches, horloge vers un quadrant vide).

Le taux mesure les bits, pas les fautes : un mutant accepté est attendu sans effet sur le
circuit, ce qui repose sur les règles d'inertie (non prouvées).

## Bitstream d'un processeur
Un flux accepté, sur un seul design : le processeur Aizelin. Design : 33864 LUT4, 11205 PFUMX, 6492 L6MUX21, 3530 CCU2C,
3009 FF, 40 DP16KD, 10 MULT18X18D.

- Une version antérieure l'a refusé : 23 refus `WRITEMODE_A` (erreur du contrôleur) et 4585 refus
  « fonction trop large » (limite du contrôleur).
- Avec cette version, les comparaisons de toutes les cellules (dont les 4585) et des broches passent
  sans refus ; les 17697 multiplexeurs sont tous des points de coupure.
- Passage complet, clôture comprise : ACCEPTÉ, 24348 réglages inertes, 50 s, 1,84 Go.
- Les contre-épreuves (bits et netlists modifiés) ne sont pas jouées sur ce design, seulement sur les
  exemples.
