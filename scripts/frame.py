#!/usr/bin/env python3
"""
frame.py — an ABI/stack-frame arithmetic tool for hand-compiling to ARM64 (AArch64).

Purpose: patch the LLM's weak spot. Hand-compilation rarely fails on the *algorithm*;
it fails on stack-frame bookkeeping — total frame size, field offsets, and 16-byte
alignment. This tool makes that part authoritative instead of intuited.

The AArch64 / Apple convention this assumes:
  - Stack grows downward; sp must stay 16-byte aligned.
  - The saved {x29,x30} pair sits at the BOTTOM of the frame ([sp,#0..15]) after
    `stp x29, x30, [sp, #-FRAME]!`, so everything else must live ABOVE it.
  - `int` = 4 bytes, pointers/x-regs = 8 bytes.

Subcommands
-----------
plan     Lay out a whole frame from a JSON spec. Returns total frame size (16-aligned)
         + byte offset of every field. THE main entry point. Targets the exact bug
         class we hit (array overlapping the saved register pair).

offset   One field's element offset:  base + index*elem_size.  e.g. a[k+1].
alignup  Round a size up to an alignment (default 16).
checkaln Given a sequence of sp adjustments (stp/sub/push), report sp alignment at the
         end and flag any point that violates 16-byte alignment (e.g. before a `bl`).

All output is JSON on stdout. Examples at the bottom (run with no args).
"""

import sys
import json


def align_up(n, a=16):
    if a <= 0 or (a & (a - 1)) != 0:
        raise ValueError(f"alignment must be a positive power of two, got {a}")
    return (n + a - 1) & ~(a - 1)


def plan(spec):
    """
    spec = {
      "save_pair": true,              # reserve 16 bytes at offset 0 for {x29,x30}
      "align": 16,                    # frame alignment (default 16)
      "fields": [                     # laid out IN ORDER, above the saved pair
        {"name": "a", "elem_size": 4, "count": 6},   # array of 6 ints  -> 24 bytes
        {"name": "n", "size": 4},                    # scalar           ->  4 bytes
        {"name": "tmp", "size": 4}
      ]
    }
    Each field is placed at its natural alignment (size or elem_size, capped at 8).
    Returns total (16-aligned) frame size and the byte offset of every field.
    """
    align = spec.get("align", 16)
    cursor = 16 if spec.get("save_pair", True) else 0
    saved_pair_offset = 0 if spec.get("save_pair", True) else None

    layout = []
    for f in spec.get("fields", []):
        name = f["name"]
        if "elem_size" in f:
            elem = f["elem_size"]
            count = f.get("count", 1)
            size = elem * count
            natural = min(elem, 8)
        else:
            size = f["size"]
            natural = min(size, 8)
        # align this field to its natural alignment
        cursor = align_up(cursor, natural if natural in (1, 2, 4, 8) else 8)
        layout.append({
            "name": name,
            "offset": cursor,
            "size": size,
            **({"elem_size": f["elem_size"], "count": f.get("count", 1)} if "elem_size" in f else {}),
        })
        cursor += size

    raw = cursor
    total = align_up(raw, align)
    result = {
        "frame_size": total,
        "raw_bytes_used": raw,
        "padding": total - raw,
        "alignment_ok": total % align == 0,
        "save_pair_offset": saved_pair_offset,
        "fields": layout,
        "prologue_hint": f"stp x29, x30, [sp, #-{total}]!   ; mov x29, sp",
        "epilogue_hint": f"ldp x29, x30, [sp], #{total}     ; ret",
    }
    # Sanity guard for the bug we actually hit: nothing should overlap the saved pair.
    if saved_pair_offset is not None:
        for fld in layout:
            if fld["offset"] < 16:
                result.setdefault("warnings", []).append(
                    f"field '{fld['name']}' at offset {fld['offset']} OVERLAPS the saved x29/x30 pair ([0..15])"
                )
    return result


def offset(base, index, elem_size):
    return {"offset": base + index * elem_size,
            "formula": f"{base} + {index}*{elem_size}"}


def check_alignment(ops, start_mod=8):
    """
    ops: list of integer sp deltas in program order, e.g. a `stp ...,[sp,#-48]!` is -48,
    a `sub sp,sp,#16` is -16. start_mod is sp mod 16 at function entry: on AArch64,
    sp is 16-aligned at entry, but immediately after the caller's `bl` the return
    address is in lr (NOT on the stack), so at entry sp % 16 == 0. Use start_mod=0.
    (start_mod=8 models an x86-style post-call stack; for ARM64 pass 0.)
    Returns sp%16 after each op and flags any op that lands on a non-16-aligned sp.
    """
    trace = []
    cur = start_mod % 16
    for i, d in enumerate(ops):
        cur = (cur + d) % 16
        trace.append({"after_op": i, "delta": d, "sp_mod_16": cur,
                      "aligned": cur == 0})
    return {"final_sp_mod_16": cur, "final_aligned": cur == 0, "trace": trace}


USAGE = """frame.py — ARM64 stack-frame arithmetic tool

  frame.py plan      '<json-spec>'      Lay out a full frame (main entry point)
  frame.py offset    BASE INDEX ELEM    base + index*elem_size  (e.g. a[k+1])
  frame.py alignup   N [ALIGN=16]       round N up to alignment
  frame.py checkaln  '<json: [deltas]>' sp-alignment trace through sp adjustments

Examples
  frame.py plan '{"save_pair":true,"fields":[{"name":"a","elem_size":4,"count":6},{"name":"n","size":4}]}'
  frame.py offset 16 5 4
  frame.py alignup 52
  frame.py checkaln '[-48]'            # ARM64: start aligned, stp[sp,#-48]! -> still aligned
"""


def main(argv):
    if len(argv) < 2:
        print(USAGE)
        return 0
    cmd = argv[1]
    try:
        if cmd == "plan":
            print(json.dumps(plan(json.loads(argv[2])), indent=2))
        elif cmd == "offset":
            base, index, elem = int(argv[2]), int(argv[3]), int(argv[4])
            print(json.dumps(offset(base, index, elem), indent=2))
        elif cmd == "alignup":
            n = int(argv[2])
            a = int(argv[3]) if len(argv) > 3 else 16
            print(json.dumps({"result": align_up(n, a), "input": n, "align": a}, indent=2))
        elif cmd == "checkaln":
            ops = json.loads(argv[2])
            print(json.dumps(check_alignment(ops, start_mod=0), indent=2))
        else:
            print(USAGE)
            return 2
    except (IndexError, ValueError, KeyError) as e:
        print(json.dumps({"error": str(e)}), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
