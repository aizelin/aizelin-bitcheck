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
> **A tested prototype, with no formal proof.** It is validated on the three small designs in `examples/`, not yet on a processor.

## At a glance

| | |
|---|---|
| **What it is** | A Python tool that accepts or rejects a `.bit` file by comparing it with the Yosys netlist |
| **What you no longer have to trust** | `nextpnr`, `ecppack` and `ecpunpack` |
| **What is still trusted** | The Trellis database, the Yosys netlist, the checker code and the device |
| **Supported device** | ECP5 LFE5UM5G-85F |

## How it works

```mermaid
flowchart LR
  V[Verilog] --> Y[Yosys]
  Y --> N[JSON netlist]
  N --> P[nextpnr, ecppack<br/>not trusted]
  P --> F[.bit bitstream]
  P -. placement only .-> C
  F --> C[bitcheck<br/>reads back and rebuilds the circuit]
  D[Trellis database] --> C
  N --> C
  C --> A[accepted]
  C --> R[rejected]
```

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

LUT4, carry (CCU2C), PFUMX/L6MUX21, flip-flops and their control signals, distributed RAM, block RAM (settings, pins, initial contents), combinational MULT18X18D multipliers, I/O pins (site, direction, standard), routing and global clock, no short circuit, CRC and IDCODE when the bitstream carries them. Every set configuration bit must have been used, be inert, or be listed in `bitcheck/base_um5g85f.txt` (bits the database does not describe).

## Trusted assumptions

- Trellis database, Yosys netlist, checker code, the device;
- an unrouted input reads 1; a "0" tie on a CLK or LSR wire is seen as 1; distributed RAM write address bit p drives LUT input D, B, C, A. The last two are inferred from the bitstreams the flow produces, not from documentation;
- inert settings: LUT tables and inputs never read, slices with no consumer, unread F output, tie-off of an unread hard-block input, clock spread to an empty quadrant.

## Limits

- a bitstream with no IDCODE command or no CRC check is not rejected for that reason;
- DSP: only the combinational `MULT18X18D` is supported;
- not supported (rejected): PLL, IOLOGIC, SERDES, bidirectional pins;
- no timing, no electrical checks; control register and USERCODE not checked;
- netlist = Verilog is out of scope;
- a wire both multiplexed and default-connected from another tile is not reported.

## Measurements

The three examples are accepted, and every fault injected by `tests/negatifs.py` is rejected. For single-bit mutations, part of the mutants are accepted: settings judged to have no effect by the inertness rules, which are not proved. Figures and method: [docs/mesures.en.md](docs/mesures.en.md).

## Sources

Formats follow the Trellis project (prjtrellis, ISC); no third-party code is copied. The database (prjtrellis-db, CC0) is not included: it comes from the local installation.

## Contributing, citing

A bitstream accepted by mistake, or a circuit rejected for no reason? Open an [issue](https://github.com/aizelin/aizelin-bitcheck/issues/new/choose), in English or French. See also [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). To cite this work, use [CITATION.cff](CITATION.cff).

## Related projects

Part of [Aizelin](https://github.com/aizelin/aizelin), a formally verified RISC-V computer. See also [nextpnr-ecp5-equiv](https://github.com/aizelin/nextpnr-ecp5-equiv).

## License

[Apache License 2.0](LICENSE): free use, commercial included; patent grant included. See [NOTICE](NOTICE).
