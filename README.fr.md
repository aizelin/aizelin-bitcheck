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

```mermaid
flowchart LR
  V[Verilog] --> Y[Yosys]
  Y --> N[Netlist JSON]
  N --> P[nextpnr, ecppack<br/>non crus]
  P --> F[Flux .bit]
  P -. placement seul .-> C
  F --> C[bitcheck<br/>relit et reconstruit le circuit]
  D[Base Trellis] --> C
  N --> C
  C --> A[ACCEPTÉ]
  C --> R[refusé]
```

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

LUT4, retenue (CCU2C), PFUMX/L6MUX21, bascules et leurs signaux de contrôle, RAM distribuée, BRAM (réglages, broches, contenu initial), multiplieurs MULT18X18D combinatoires, broches (site, sens, standard), routage et horloge globale, absence de court-circuit, CRC et IDCODE quand le flux les porte. Tout réglage à 1 du flux doit avoir servi, être inerte, ou figurer dans `bitcheck/base_um5g85f.txt` (bits que la base ne décrit pas).

## Hypothèses (de confiance)

- base Trellis, netlist Yosys, code du contrôleur, puce ;
- une entrée non routée vaut 1 ; une attache « 0 » sur un fil CLK ou LSR est vue comme 1 ; le bit d'adresse écrit p d'une RAM distribuée va à l'entrée D, B, C, A de la LUT. Les deux dernières sont déduites des flux produits, pas d'une documentation ;
- réglages inertes : tables et entrées de LUT jamais lues, tranches sans consommateur, sortie F non lue, attache d'une entrée de bloc non lue, horloge diffusée vers un quadrant vide.

## Limites

- un flux sans commande IDCODE ou sans contrôle CRC n'est pas refusé pour cela ;
- DSP : seul `MULT18X18D` combinatoire est pris en charge ;
- non pris en charge (refus) : PLL, IOLOGIC, SERDES, broches bidirectionnelles ;
- ni temps, ni électrique ; registre de contrôle et USERCODE non vérifiés ;
- l'égalité netlist = Verilog n'est pas traitée ;
- un fil à la fois muxé et câblé par défaut depuis une autre tuile n'est pas signalé.

## Mesures

Les trois exemples sont acceptés, les fautes injectées par `tests/negatifs.py` sont toutes refusées. Pour les mutations d'un bit, une partie des mutants est acceptée : ce sont des réglages jugés sans effet par les règles d'inertie, qui ne sont pas prouvées. Chiffres et méthode : [docs/mesures.md](docs/mesures.md).

## Sources

Formats d'après le projet Trellis (prjtrellis, ISC) ; aucun code tiers n'est copié. La base de données (prjtrellis-db, CC0) n'est pas incluse : elle vient de l'installation locale.

## Contribuer, citer

Un flux accepté à tort, un circuit refusé sans raison ? Ouvrez une [issue](https://github.com/aizelin/aizelin-bitcheck/issues/new/choose), en français ou en anglais. Voir aussi [CONTRIBUTING.md](CONTRIBUTING.md) et [SECURITY.md](SECURITY.md). Pour citer ce travail : [CITATION.cff](CITATION.cff).

## Projets liés

Fait partie d'[Aizelin](https://github.com/aizelin/aizelin), un ordinateur RISC-V formellement vérifié. Voir aussi [nextpnr-ecp5-equiv](https://github.com/aizelin/nextpnr-ecp5-equiv).

## Licence

[Apache License 2.0](LICENSE) : usage libre, y compris commercial ; licence de brevets comprise. Voir [NOTICE](NOTICE).
