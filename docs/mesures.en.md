# Measurements

[Français](mesures.md) · **English**

Flow: Yosys 0.33, nextpnr 0.6, ecppack 1.4, LFE5UM5G-85F device. Command: `tests/run.sh`.

## Designs

| design | cells | check |
|---|---|---|
| `counter` | 8 LUT4, 14 CCU2C, 28 FF, 9 pins | accepted, 30 s, 0.8 GB |
| `mem` | 42 LUT4, 15 PFUMX, 8 L6MUX21, 11 CCU2C, 19 FF, 1 DPR16X4, 1 DP16KD, 12 pins | accepted, 34 s, 0.8 GB |
| `dsp` | 51 LUT4, 25 PFUMX, 8 L6MUX21, 69 CCU2C, 154 FF, 5 MULT18X18D | accepted |

Most of the time goes into loading the database; it depends little on the size of the design.

## Differential test against ecpunpack
`counter`: 977 settings out of 977 identical. `mem`: 1688 out of 1689 (one fallback entry,
`EBR2.MODE _NONE_`); identical BRAM contents, with or without bitstream compression.
`dsp`: 4583 settings out of 4583 identical.

## Negative checks (`tests/negatifs.py`)
All rejected: modified LUT table, reset value, swapped flip-flop data, swapped pins, swapped
placements, one bit of the BRAM contents, distributed RAM contents.

## Bitstream mutations (`tests/mutate.py`, one bit per trial, 500 trials per campaign, seed 1)

Share of mutants rejected:

| campaign | `counter` | `mem` |
|---|---|---|
| 1 bit set to 0 | 44.0% | 68.6% |
| 0 bit set to 1, occupied tile | 98.4% | 94.6% |
| any bit of the device | 88.4% | 87.6% |
| BRAM content bit | not applicable | 100% |

The accepted mutants, as classified by the script:

- cleared bit: setting never read (tie-offs of unused blocks, dead logic, unused pins), LUT table
  entry unreachable because an input is constant, fixed bit of the template, or `CLAMP` of a pin
  (back to the default value, allowed: an electrical attribute the constraints do not set);
- added bit: setting created with no consumer (mostly LUT tables of empty slices; also unused
  flip-flops, tie-offs, clock towards an empty quadrant).

The rate measures bits, not faults: an accepted mutant is expected to have no effect on the
circuit, which rests on the inertness rules (not proved).
