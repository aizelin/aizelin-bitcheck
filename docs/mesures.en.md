# Measurements

[Français](mesures.md) · **English**

Flow: Yosys 0.33, nextpnr 0.6, ecppack 1.4, device LFE5UM5G-85F. Command: `tests/run.sh`.

## Designs

| design | cells | check |
|---|---|---|
| `counter` | 8 LUT4, 14 CCU2C, 28 FF, 9 pins | accepted, 30 s, 0.8 GB |
| `mem` | 42 LUT4, 15 PFUMX, 8 L6MUX21, 11 CCU2C, 19 FF, 1 DPR16X4, 1 DP16KD, 12 pins | accepted, 34 s, 0.8 GB |
| `dsp` | 51 LUT4, 25 PFUMX, 8 L6MUX21, 69 CCU2C, 154 FF, 5 MULT18X18D | accepted, 0.8 GB |
| `wide` | 375 LUT4, 152 PFUMX, 64 L6MUX21, 264 FF, 6 DP16KD | accepted, 0.8 GB |
| `widths` | 73 LUT4, 17 PFUMX, 2 L6MUX21, 66 FF, 4 DP16KD (9, 4, 2 and 1-bit reads), 15 pins | accepted, 18 s, 0.8 GB |

Most of the time is spent loading the database; it depends little on the design size.

## Differential test against ecpunpack
`counter`: 977 settings out of 977 identical. `mem`: 1688 out of 1689 (one fallback entry
`EBR2.MODE _NONE_`, the only difference the script accepts); identical block RAM contents,
compressed or uncompressed bitstream. `dsp`: 4583 out of 4583. `wide`: 6750 out of 6750. A word split over two tiles is
compared using the convention of ecpunpack (a bit absent from a tile takes its default value).

## Negative controls
`tests/flux.py`, all rejected: `VERIFY_ID` absent, late or with a wrong IDCODE, write (frames,
dictionary, EBR) without CRC, `RESET_CRC` before the CRC, altered byte.

`tests/negatifs.py`, all rejected: modified LUT table, reset value, swapped flip-flop data,
swapped pins, swapped placements, block RAM and distributed RAM contents, partly written block
RAM, inversions declared by the netlist that the bitstream does not make (`LSRMUX`, `WCKMUX`,
`WREMUX`, block RAM `*MUX`), `LSRMODE=PRLD`, unknown parameters, bitstream writing distributed RAM
on the wrong edge, "0" tie added on a routed block RAM or multiplier input, `GSR`, `CEMUX`, `SD`,
`LSRMODE` or `REGSET` changed on a used flip-flop, select or inputs of a PFUMX or L6MUX21 changed,
select of a PFUMX forced in the bitstream, wrong `WRITEMODE_A` (bitstream or netlist) on a block
whose two bits are in two tiles, PDPW16KD selection bit added to a DP16KD block, wrong
`DATA_WIDTH_B` (bitstream or netlist, each width), bit removed from the type of an output pin, or added
to a tile without a pin, type of a pin (output or input) erased from just one of its
tiles, pin tile cleared, `F3B3` or `F1B8` alone erased, `SRMODE` left out by the netlist with `ASYNC` in the bitstream,
voltage of the banks with outputs erased, or replaced with 2V5 or 1V8 (bank by bank, then all).
Accepted: the same five flip-flop settings, or a LUT table, changed in an empty slice. Accepted:
the wrong-edge bitstream with the matching netlist.

Without the refusal of a tie on a routed input, `tests/negatifs.py` accepts a wrong bitstream
(`mem`). Without the reassembly of settings at zero over several tiles, the cut points or the second
name `PDPW16KD.DATA_WIDTH_R`, the correct bitstream of `wide` is rejected.

## Bitstream mutations (`tests/mutate.py`, one bit per trial)

300 trials per campaign, seed 1:

| campaign | `counter` | `mem` | `dsp` |
|---|---|---|---|
| bit at 1 cleared | 46.0 % | 65.0 % | 81.7 % |
| bit at 0 set, occupied tile | 99.7 % | 94.3 % | 97.0 % |
| any bit of the device | 88.7 % | 87.0 % | 87.7 % |
| block RAM content bit | n/a | 100 % | n/a |
| DSP tile, bit cleared or added | n/a | n/a | 100 % (600) |
| tie on a routed block input | 100 % (8) | 100 % (19) | 100 % (173) |

With the previous version of the checker and 500 trials, any bit on `dsp`: 63 accepted
mutants, listed one by one (`--detail`). 59 set a slice with no cell
(45 LUT tables, 11 flip-flop or slice settings, 3 F output selections) and 4 tie to 0 an input of
a block with no cell. According to the database, none leads to a placed cell or an active arc.
Without the refusal of a tie on a routed wire, none of the 192 mutants of the last row on
`mem` and `dsp` was detected.

Accepted mutants, as classified by the script:

- bit cleared: setting never read (ties of unused blocks, dead logic, unused pins), LUT table
  entry unreachable because an input is constant, fixed bit of the template, or `CLAMP` of a pin
  (back to the default value, accepted: electrical attribute not fixed by the constraints);
- bit set: setting created but never read (mostly LUT tables of empty slices; also unused
  flip-flops, ties, clock to an empty quadrant).

The rate measures bits, not faults: an accepted mutant is expected to have no effect on the
circuit, which relies on the inertness rules (not proved).

## Bitstream of a processor
One bitstream accepted, for a single design: the Aizelin processor. Design: 33864 LUT4, 11205 PFUMX, 6492 L6MUX21, 3530 CCU2C, 3009 FF,
40 DP16KD, 10 MULT18X18D.

- An earlier version rejected it: 23 `WRITEMODE_A` refusals (checker error) and 4585 "function too
  wide" refusals (checker limit).
- With this version, the comparisons of all cells (including those 4585) and of the pins pass with no
  refusal; all 17697 multiplexers are cut points.
- Full run, closing check included: ACCEPTED, 24348 inert settings, 50 s, 1.84 GB.
- The negative tests (modified bits and netlists) are not run on this design, only on the examples.
