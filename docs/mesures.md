# Mesures

**Français** · [English](mesures.en.md)

Flot : Yosys 0.33, nextpnr 0.6, ecppack 1.4, puce LFE5UM5G-85F. Commande : `tests/run.sh`.

## Designs

| design | cellules | vérification |
|---|---|---|
| `counter` | 8 LUT4, 14 CCU2C, 28 FF, 9 broches | acceptée, 30 s, 0,8 Go |
| `mem` | 42 LUT4, 15 PFUMX, 8 L6MUX21, 11 CCU2C, 19 FF, 1 DPR16X4, 1 DP16KD, 12 broches | acceptée, 34 s, 0,8 Go |
| `dsp` | 51 LUT4, 25 PFUMX, 8 L6MUX21, 69 CCU2C, 154 FF, 5 MULT18X18D | acceptée |

L'essentiel du temps est le chargement de la base ; il dépend peu de la taille du design.

## Test différentiel contre ecpunpack
`counter` : 977 réglages sur 977 identiques. `mem` : 1688 sur 1689 (une entrée de repli
`EBR2.MODE _NONE_`) ; contenu BRAM identique, flux compressé ou non.
`dsp` : 4583 réglages sur 4583 identiques.

## Contrôles négatifs (`tests/negatifs.py`)
Tous refusés : table de LUT modifiée, valeur de remise à zéro, données de bascules échangées,
broches échangées, placements échangés, un bit du contenu de la BRAM, contenu de la RAM
distribuée.

## Mutations du flux (`tests/mutate.py`, un bit par essai, 500 essais par campagne, graine 1)

| campagne | `counter` | `mem` |
|---|---|---|
| bit à 1 mis à 0 | 44,0 % | 68,6 % |
| bit à 0 mis à 1, tuile occupée | 98,4 % | 94,6 % |
| bit quelconque de la puce | 88,4 % | 87,6 % |
| bit de contenu BRAM | sans objet | 100 % |

Les mutants acceptés, classés par le script :

- bit effacé : réglage jamais lu (attaches de blocs inutilisés, logique morte, broches
  inutilisées), case de table de LUT inatteignable car une entrée est constante, bit fixe du
  gabarit, ou `CLAMP` d'une broche (retour à la valeur par défaut, admise : attribut électrique
  non fixé par les contraintes) ;
- bit ajouté : réglage créé sans consommateur (surtout des tables de LUT de tranches vides ;
  aussi bascules inutilisées, attaches, horloge vers un quadrant vide).

Le taux mesure les bits, pas les fautes : un mutant accepté est attendu sans effet sur le
circuit, ce qui repose sur les règles d'inertie (non prouvées).
