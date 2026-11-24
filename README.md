# RISC-V Reference

A fast, searchable, static reference for the RISC-V instruction set, CSRs and
extensions — a RISC-V counterpart to [Jon's Arm Reference](https://arm.jonpalmisc.com/).

Every page is generated from the machine-readable
[RISC-V Unified Database](https://github.com/riscv/riscv-unified-db) (UDB),
vendored here as a pinned git submodule.

## What's in it

| Section | Contents |
|---|---|
| Instructions | 1,397 pages, grouped like the Arm site's Base / SIMD / SVE / SME split: Base & Integer, Bit-Manipulation & Scalar Crypto, Floating-Point, Compressed, Vector, Privileged & Debug |
| Registers | 417 CSR pages, grouped by privilege mode (U / S / VS / M / D), with field tables |
| Extensions | 186 extension pages listing their instructions and CSRs |
| Decoder | Paste a 16/32-bit hex word → matching instruction(s) with decoded operands |

Each instruction page has a bit-field encoding diagram, match/mask, assembly
syntax, operand notes (sign-extension, scaling, reserved values), pseudoinstructions,
execution modes, the IDL operation, and a link back to the source YAML.

Search is plain JavaScript over a prebuilt index (no WebAssembly), so it works
offline, from `file://`, and with Lockdown Mode enabled. Press `/` to focus it.

## Build

```sh
git clone --recurse-submodules <this repo>
pip install pyyaml
make            # writes ./site
make serve      # http://localhost:8000
```

Update the data: `make update-udb && make`.

## Layout

```
generator/build.py      the generator (Python + PyYAML)
generator/static/       CSS, search and decoder JS
third_party/riscv-unified-db   data source (submodule, pinned)
site/                   generated output (committed so it can be browsed directly)
```

## Licensing

Generator code: MIT (see `LICENSE`). The generated content is derived from UDB,
which is licensed under BSD-3-Clause-Clear, CC-BY-4.0 and others (see
`third_party/riscv-unified-db/REUSE.toml`). This is a community resource; the
ratified specifications at <https://docs.riscv.org/> are authoritative.
