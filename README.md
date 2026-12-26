<div align="center">

# aizelin-bitcheck

[Français](README.fr.md) · **English**

**Does the file loaded into the FPGA match the intended circuit?**<br/>
An independent checker reads an ECP5 bitstream back, rebuilds the circuit and compares it with the Yosys netlist.

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
![status: prototype](https://img.shields.io/badge/status-prototype-c2410c)
![device: LFE5UM5G-85F](https://img.shields.io/badge/device-LFE5UM5G--85F-283272)
![Python: 3, no third-party package](https://img.shields.io/badge/Python-3%2C%20no%20third--party%20package-283272)

[At a glance](#at-a-glance) · [How it works](#how-it-works) · [Usage](#usage) · [Checked](#checked) · [Assumptions](#trusted-assumptions) · [Limits](#limits) · [Measurements](#measurements)

</div>

---

> [!IMPORTANT]
> **A tested prototype, with no formal proof.** It is validated on the five small designs in `examples/`; a single processor bitstream has been accepted.

## At a glance

| | |
|---|---|
| **What it is** | A Python tool that accepts or rejects a `.bit` file by comparing it with the Yosys netlist |
| **What you no longer have to trust** | `nextpnr`, `ecppack` and `ecpunpack` |
| **What is still trusted** | The Trellis database, the Yosys netlist, the checker code and the device |
| **Supported device** | ECP5 LFE5UM5G-85F |

## How it works

<p align="center">
  <img alt="Yosys produces a netlist, nextpnr and ecppack, which are not trusted, produce the .bit file; bitcheck decodes that file with the Trellis database, rebuilds the circuit and accepts or rejects it against the netlist" src="docs/img/how-it-works.en.svg" width="640">
</p>

Only the placement (cell -> site) is taken from `nextpnr`, and a wrong placement can only cause a rejection.

## Usage

```sh
python3 -m bitcheck.check bitstream.bit netlist.json routed.json pins.lpf [--db <Trellis db>]
tests/run.sh   # builds the examples, checks them, negative test, mutations
```

| File | Produced by |
|---|---|
| `netlist.json` | `synth_ecp5 -json` (Yosys) |
| `routed.json` | `nextpnr-ecp5 --write` |

Tested with Yosys 0.33, nextpnr 0.6 and Trellis 1.4. Output on the `dsp` example (messages are in French; `ACCEPTÉ` means accepted):

```text
ACCEPTÉ : 69 CCU2C, 8 L6MUX21, 51 LUT4, 5 MULT18X18D, 25 PFUMX, 154 TRELLIS_FF ; 5 ports ; 417 réglages inertes
```

## Checked
LUT4, carry (CCU2C), PFUMX/L6MUX21, flip-flops and their control signals, distributed RAM,
block RAM (settings, pins, initial contents), I/O pins (site, direction, standard), routing and
global clock, no short circuit, no constant tie-off on a wire routed to a hard-block input.
PFUMX and L6MUX21 outputs are cut points: the site is deduced from the cells feeding the
multiplexer, then the bitstream multiplexer is compared with the cell. A setting spread over
several tiles is reassembled, and rejected if the tiles are incompatible. Every set configuration bit must have been used, be inert, or be
listed in `bitcheck/base_um5g85f.txt` (bits the database does not describe).

Required, otherwise rejected:
- the IDCODE (`VERIFY_ID`) before any write, and a checked CRC covering every write
  (dictionary, frames, EBR memories);
- a write of all 2048 words of each block RAM in use;
- in the bank of each output, the voltage (`BANK.VCCIO`) of the output's standard, in every bank
  tile that sets it;
- cells whose every parameter and port is handled: netlist inversions (`CLKMUX`, `LSRMUX`,
  `CEMUX`, `WCKMUX`, `WREMUX`, block RAM `*MUX`) are applied to the expected signal;
  asynchronous load (`LSRMODE=PRLD`) and any unknown parameter are rejected.

## Trusted assumptions
- Trellis database, Yosys netlist, checker code, the device;
- an unrouted input reads 1; a "0" tie on a CLK or LSR wire is seen as 1; distributed RAM write
  address bit p drives LUT input D, B, C, A. The last two are inferred from the bitstreams the
  flow produces, not from documentation;
- `PDPW16KD.DATA_WIDTH_R` is a second name for the bits of `DP16KD.DATA_WIDTH_B` (same tile,
  same bits according to the Trellis database);
- the database shares one bit between a pin's `BASE_TYPE` and `PULLMODE`, and the bitstream gives it
  the `PULLMODE` value: the other bits of the type are then admitted, if all are present and the
  pin is a checked one;
- ecppack writes a pin's type into two tiles (one only when the other has no bit set): each must
  hold all of its bits, except the one `PULLMODE` sets to 0;
- ecppack writes `BANK.VCCIO` only in banks that hold an output (observed with nextpnr 0.6 and
  Trellis 1.4);
- `SRMODE` left out by the netlist means `LSR_OVER_CE`, the default of the Yosys model;
- inert settings: LUT tables and inputs never read, slices with no consumer, unread F output,
  tie-off of an unread hard-block input, clock spread to an empty quadrant.

## Limits
- an LVCMOS33 output on the bottom edge (bank 8) is wrongly rejected: the database decodes its
  bits as `BIDIR_LVCMOS18`;
- bank voltage: only a design whose constraints are all LVCMOS33 or LVTTL33 may have a voltage
  written (a written 2.5 V or 1.8 V is rejected even when requested: an
  LVCMOS25 or LVCMOS18 output is always rejected). In the database, 1.2 V,
  1.5 V and "none" share one encoding outside bank 8: the bitstream does not tell them apart. A
  bank with no output carries no voltage in the bitstream, nothing is checked there. The voltage
  the board actually applies to a bank is not in the bitstream;
- an output with a standard other than LVCMOS and LVTTL33 is rejected;
- constraints: only the forms `LOCATE COMP x SITE y;` and `IOBUF PORT x ...;` are read, with `#`
  and `//` comments; `FREQUENCY`, `BLOCK` and `SYSCONFIG` are ignored; any other statement, and any
  pin attribute other than `IO_TYPE` set to a value that is not admitted, is rejected. Pin
  attributes set in the Verilog are not read;
- a single processor bitstream has been accepted, and the negative tests are run on the examples only;
- a compared function has at most 16 variables, beyond that it is rejected; a PFUMX or L6MUX21
  whose site cannot be deduced is not a cut point;
- DSP: combinational `MULT18X18D` only (MULT9, ALU54, internal registers rejected);
- not supported (rejected): PLL, IOLOGIC, SERDES, bidirectional pins;
- a block RAM pin that the netlist leaves unconnected and no parameter fixes is not
  constrained; cell attributes are not read;
- mutations (`tests/mutate.py`) measure a detection rate, with no failure threshold except for DSP
  tiles, block RAM contents and tie-offs of routed wires (every mutant there must be rejected);
- a "0" tie on a wire nothing reads is accepted everywhere, even when that wire leads to a pin
  the netlist leaves unconnected in a block in use;
- no timing, no electrical checks; control register and USERCODE not checked;
- netlist = Verilog is out of scope;
- a wire both multiplexed and default-connected from another tile is not reported.

## Measurements

The five examples are accepted, and every fault injected by `tests/negatifs.py` is rejected. For single-bit mutations, part of the mutants are accepted: settings judged to have no effect by the inertness rules, which are not proved. Figures and method: [docs/mesures.en.md](docs/mesures.en.md).

## Sources

Formats follow the Trellis project (prjtrellis, ISC); no third-party code is copied. The database (prjtrellis-db, CC0) is not included: it comes from the local installation.

## Contributing, citing

A bitstream accepted by mistake, or a circuit rejected for no reason? Open an [issue](https://github.com/aizelin/aizelin-bitcheck/issues/new/choose), in English or French. See also [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). To cite this work, use [CITATION.cff](CITATION.cff).

## Related projects

Part of [Aizelin](https://github.com/aizelin/aizelin), a formally verified RISC-V computer. See also [nextpnr-ecp5-equiv](https://github.com/aizelin/nextpnr-ecp5-equiv).

## License

[Apache License 2.0](LICENSE): free use, commercial included; patent grant included. See [NOTICE](NOTICE).
