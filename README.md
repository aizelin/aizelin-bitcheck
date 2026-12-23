# aizelin-bitcheck

[Français](README.fr.md) · **English**

Independent checker for an ECP5 (LFE5UM5G-85F) configuration bitstream: it parses the `.bit`
file, rebuilds the circuit from the Trellis database and compares it with the Yosys netlist.
Neither `nextpnr`, `ecppack` nor `ecpunpack` is trusted.

Status: **prototype**, validated on three small designs (`examples/`). Not yet run on a processor.

## Usage

    python3 -m bitcheck.check bitstream.bit netlist.json routed.json pins.lpf [--db <Trellis db>]
    tests/run.sh        # builds the examples, checks them, negative test, mutations

`netlist.json`: `synth_ecp5 -json`. `routed.json`: `nextpnr-ecp5 --write`; only the placement
(cell -> site) is read from it, and a wrong placement can only cause a rejection.
Python 3 with no third-party package; tested with Yosys 0.33, nextpnr 0.6, Trellis 1.4.

## Checked
LUT4, carry (CCU2C), PFUMX/L6MUX21, flip-flops and their control signals, distributed RAM,
block RAM (settings, pins, initial contents), combinational MULT18X18D multipliers, I/O pins (site, direction, standard), routing and
global clock, no short circuit, CRC and IDCODE when the bitstream carries them. Every set configuration bit must have been used,
be inert, or be listed in `bitcheck/base_um5g85f.txt` (bits the database does not describe).

## Trusted assumptions
- Trellis database, Yosys netlist, checker code, the device;
- an unrouted input reads 1; a "0" tie on a CLK or LSR wire is seen as 1; distributed RAM write
  address bit p drives LUT input D, B, C, A. The last two are inferred from the bitstreams the
  flow produces, not from documentation;
- inert settings: LUT tables and inputs never read, slices with no consumer, unread F output,
  tie-off of an unread hard-block input, clock spread to an empty quadrant.

## Limits
- a bitstream with no IDCODE command or no CRC check is not rejected for that reason;
- DSP: only the combinational `MULT18X18D` is supported;
- not supported (rejected): PLL, IOLOGIC, SERDES, bidirectional pins;
- no timing, no electrical checks; control register and USERCODE not checked;
- netlist = Verilog is out of scope;
- a wire both multiplexed and default-connected from another tile is not reported.

## Measurements
See [docs/mesures.en.md](docs/mesures.en.md).

## Sources
Formats follow the Trellis project (prjtrellis, ISC); no third-party code is copied. The
database (prjtrellis-db, CC0) is not included: it comes from the local installation.

## License
[Apache License 2.0](LICENSE): free use, commercial included; patent grant included.
