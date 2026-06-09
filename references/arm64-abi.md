# ARM64 / Apple Mach-O ABI — worked patterns for hand-compiling C

Reference for the `llmc` skill. These are the patterns that have actually compiled and
run correctly on Apple Silicon (M2, arm64, macOS). When unsure, copy the relevant
skeleton and adapt it, and verify frame numbers with `scripts/frame.py`.

## Contents
1. Registers and calling convention
2. Function prologue/epilogue (leaf vs non-leaf)
3. Stack frames and the #1 crash (overlapping the saved pair)
4. Arrays and indexed access
5. Calling printf (the variadic-on-stack quirk)
6. Calls inside loops (callee-saved registers)
7. Recursion
8. Multiple files (linking translation units)
9. Assembling and linking

---

## 1. Registers and calling convention

- Integer/pointer args: `x0–x7` (use the `w` view `w0–w7` for 32-bit `int`). Return in `x0`/`w0`.
- `x0–x18` are **caller-saved** (any `bl` may destroy them).
- `x19–x28` are **callee-saved** (if you write them, save+restore them).
- `x29` = frame pointer, `x30` = link register (`lr`, holds the return address), `sp` = stack pointer.
- `sp` must be 16-byte aligned at every `bl` and on function entry.

## 2. Prologue / epilogue

**Leaf** function (calls nothing) that needs no locals — no frame at all:
```asm
        .globl  _add
        .p2align 2
_add:                       // int add(int a, int b)
        add     w0, w0, w1  // args already in w0,w1; result in w0
        ret                 // returns via lr
```

**Non-leaf** (calls something, including itself) — must save `lr`:
```asm
_f:
        stp     x29, x30, [sp, #-FRAME]!   // save fp/lr, allocate FRAME bytes
        mov     x29, sp
        // ... body ...
        ldp     x29, x30, [sp], #FRAME     // restore fp/lr, free frame
        ret
```
Get `FRAME` from `frame.py plan` — it is always a multiple of 16.

## 3. Stack frames and the #1 crash

The saved `{x29,x30}` pair lives at the **bottom** of the frame, `[sp,#0..15]`, after the
`stp ...[sp,#-FRAME]!`. **Everything else must live above it** (offset ≥ 16). Placing an
array or local at `[sp,#0]` overwrites the saved frame pointer / return address; the
`ldp`+`ret` then jumps to garbage → **Bus error (SIGBUS, exit 138)**. This is the most
common hand-compilation bug and the reason `frame.py` exists.

```bash
# Frame holding the saved pair + a 6-int array + one scalar:
python3 scripts/frame.py plan '{"save_pair":true,"fields":[{"name":"a","elem_size":4,"count":6},{"name":"n","size":4}]}'
# -> frame_size 48; a at offset 16; n at offset 40; warns if anything would hit [0..15]
```
Then in code: `add x9, sp, #16` gives `&a[0]`. Keep that base in a register.

## 4. Arrays and indexed access

`int` is 4 bytes. With the array base in `x9` and index in `w12`:
```asm
        ldr     w14, [x9, w12, sxtw #2]   // w14 = a[j]     (offset = j*4)
        add     w16, w12, #1
        ldr     w15, [x9, w16, sxtw #2]   // w15 = a[j+1]
        str     w15, [x9, w12, sxtw #2]   // a[j] = w15
```
`sxtw` sign-extends the 32-bit index to 64 bits; `#2` scales by `1<<2 = 4`.

## 5. Calling printf — the variadic-on-stack quirk

Apple ARM64 does NOT pass variadic args in registers. The format string (fixed) goes in
`x0`; every variadic argument goes on the **stack** starting at `[sp,#0]` at the call.
A natural mistake is `mov w1, w0` (AAPCS64 register style) — it compiles and links but
prints garbage. Correct pattern for `printf("%d\n", value)`:

```asm
        sub     sp, sp, #16              // 16-aligned outgoing-arg area
        str     w8, [sp, #0]             // variadic arg 'value' -> [sp,#0]
        adrp    x0, l_.fmt@PAGE          // fmt -> x0 (fixed arg, register)
        add     x0, x0, l_.fmt@PAGEOFF
        bl      _printf
        add     sp, sp, #16              // release the area

        .section __TEXT,__cstring,cstring_literals
l_.fmt:
        .asciz  "%d\n"
```
Verify `sp` stays 16-aligned through the `sub`: `python3 scripts/frame.py checkaln '[-16]'`.

## 6. Calls inside loops — callee-saved registers

`printf` (any `bl`) clobbers `x0–x18`. If your loop counter or array base lives there, it
is destroyed on the first iteration. Put survivors in callee-saved `x19–x28`, saved once
in the prologue:

```asm
        stp     x29, x30, [sp, #-FRAME]!
        mov     x29, sp
        stp     x19, x20, [sp, #16]       // save callee-saved we will use
        stp     x21, x22, [sp, #32]
        add     x19, sp, #48              // x19 = array base (survives every printf)
        mov     w20, #0                   // w20 = loop counter (survives)
        // ... loop body may freely call printf; x19/w20 are safe ...
        ldp     x21, x22, [sp, #32]       // restore in epilogue
        ldp     x19, x20, [sp, #16]
        ldp     x29, x30, [sp], #FRAME
        ret
```
Save callee regs in pairs (`stp`) to keep 16-byte stack discipline; pad with an unused
register if you have an odd count. Let `frame.py plan` size the whole thing.

## 7. Recursion

Each call is non-leaf, so each saves its own `lr` — N nested calls keep N return addresses
live. The argument must survive the recursive `bl`, so hold it in a callee-saved register.
Factorial:
```asm
_fact:                                  // int fact(int n), n in w0
        stp     x29, x30, [sp, #-32]!   // this frame's saved lr
        mov     x29, sp
        stp     x19, x20, [sp, #16]     // preserve caller's x19
        mov     w19, w0                 // n in callee-saved x19 (survives recursion)
        cmp     w19, #1
        b.gt    1f
        mov     w0, #1                  // base case
        b       2f
1:      sub     w0, w19, #1
        bl      _fact                   // w0 = fact(n-1); x19 (n) survives
        mul     w0, w19, w0             // n * fact(n-1)
2:      ldp     x19, x20, [sp, #16]
        ldp     x29, x30, [sp], #32
        ret
```

## 8. Multiple files (translation units)

Each `.c` becomes its own `.s`, compiled independently — exactly like separate `.o` files
in a normal build. A function defined in one and called from another just needs:
- the **definition** side: `.globl _square` and the label `_square:` in `math.s`;
- the **call** side: just `bl _square` in `main.s` — the linker resolves it.

No headers or declarations are needed in assembly; symbol names (with the leading `_`) are
the contract. Link them together in one `clang` invocation (see §9).

## 9. Assembling and linking

`clang` here is used **only** as assembler + linker for your hand-written `.s` (it runs
`as`/`ld` and adds the Mach-O `_main` entry stub and libc). Never `clang -S`/`-c` the `.c`.

```bash
# single file
clang -arch arm64 -o prog prog.s

# multiple files — list every .s; linker resolves cross-file symbols; libc auto-links
clang -arch arm64 -o prog main.s math.s

# run
./prog; echo "exit=$?"
```
A clean build + correct runtime output is the ground truth that your hand-compilation was
right. Trust the run, not the look of the assembly.
