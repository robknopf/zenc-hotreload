# Zen C hot reload: the layout manifest (task 6 design)

Status: built (tasks 7, 11b, 13, 36), and grown past this design. The design below is
draft 2 as reviewed; what zc emits now (format 5, `src/codegen/codegen_main.c`,
`emit_reload_manifest`) differs:

- **Globals and functions are in it after all.** "Left out on purpose" below was undone:
  task 10 kept each global as its own storage rather than one struct, so the manifest
  lists every global (`ZcMfGlobal`: name, C type, size, address, initial value as text and
  as bytes, flags: 1 `@reset_on_reload`, 2 a vtable), and 11b and 13 needed every function
  (`ZcMfFunc`: name, return type, parameter types, address) to find the host's state type
  and to decide which stubs follow.
- **Fields have `bits`** (bit-fields), and types a fifth kind, vector types (kinds: 1 struct,
  2 union, 3 enum, 4 sum enum, 5 vector).
- **Lambdas** are a second table, `_zc_manifest_lambdas()` (`ZcMfLambda`: C name, where
  it goes, what it takes and captures, a hash of its C), for 21.
- **No host manifest and no text dump**, still. Checking the host against the module
  (task 8) isn't built.

HOT_RELOAD.md's "How it works" describes the manifest as it is.

The manifest is what the compiler writes about a module's types so that a reload host
can tell what a new version changed (task 9), and from that reset or carry over state
(task 11). What a reload does with it today: [HOT_RELOAD.md](../../HOT_RELOAD.md).

Draft 1 also described globals and functions, and a manifest for the host. Those are
cut or deferred; "Left out on purpose" below says why.

## Decisions

### 1. It is data inside the module, measured by the C compiler

`zc` doesn't know the C layout of anything. Sizes, alignment and offsets depend on the C
compiler and target ABI, on `@packed` and `@align`, and on C types Zen C can't see
(a C library's `vec3_t`). So the manifest is emitted as C: constant tables whose
numbers are `sizeof`, `_Alignof` and `offsetof` expressions. Whichever compiler builds
the module fills them in, and they are right by construction.

Alternatives considered:

- **A file beside the module (JSON, say).** `zc` would have to compute layouts itself or
  run the C compiler a second time, and the file can get out of step with the code.
- **Debug info.** tcc's differs between 0.9.27 and 0.9.28, it's awkward to read from
  code compiled in memory, and it ties the feature to one C compiler.
- **Existing reflection.** Zen C has none to build on (checked in the compiler and
  `std/`).

A module exports one function:

```c
const ZcManifest *_zc_manifest(void);
```

It's a function, not a variable, so a host finds it the same way as the other entry
points (`symbol("_zc_manifest")`, like `_zc_module_init`).

### 2. It is emitted with `--reload` only

Without `--reload` the output is byte-identical to today's, the same check as for tasks
4 and 5. Release builds never carry a manifest. `--reload` with `--misra` is an error for
now (`std/reload.zc` doesn't support MISRA either).

### 3. What it describes: types, and nothing else yet

Every struct and enum the module defines, after generic instantiation. Not only those
reachable from the state: a small game has about 30 types, so a few KB of constant
data, and that avoids a reachability pass.

```c
typedef struct {                  /* a struct field */
    const char *name;             /* "pos" */
    const char *type;             /* C spelling: "Vec2", "State*", "char[16]" */
    unsigned    offset, size;
} ZcMfField;

typedef struct {                  /* an enum variant */
    const char *name;             /* "Run" */
    long long   value;            /* its tag: 1 (explicit values are kept: A = 5, B = 6) */
    const char *payload;          /* sum types: "float", "Tuple__float__float"; else NULL */
} ZcMfVariant;

typedef struct {
    const char *c_name;           /* identity: "Box__int32_t" */
    const char *zc_name;          /* for messages: "Box<int>" */
    unsigned    kind;             /* struct, union, enum, sum enum (tag + union) */
    unsigned    size, align;
    unsigned    nfields;   const ZcMfField   *fields;
    unsigned    nvariants; const ZcMfVariant *variants;
} ZcMfType;

typedef struct {
    unsigned    format;           /* 1; bumped when these structs change */
    const char *zc_version;       /* "v0.4.4-706-g0d398fc4" */
    unsigned    ntypes;  const ZcMfType *types;
} ZcManifest;
```

Notes on the choices:

- **Types are named by their C name.** It's unique: generic instances are already
  mangled (`Box__int32_t`), and it's what the C uses. The Zen C spelling is kept only for
  messages ("Box<int>: field n moved from 4 to 8").
- **A field's type is a name, not a nested description.** Two types match when their
  size, alignment and fields (name, offset, size, type name) are equal, and each field
  type that is itself in the manifest matches too. A name not in the manifest, such as a
  primitive, a pointer or a C type like `wgf_vec3_t`, is compared by name and size.
- **Enums record values, not positions.** Variant name to tag value is what carrying an
  enum by name would need. Sum enums also record each variant's payload type; the tag
  and union are already a struct in the C.
- **`format` lets it grow.** Function signatures (task 8) and vtable names (task 13) can
  be added as new tables when those tasks need them.

### 4. Lifetime: the Reloader keeps a copy

The manifest lives in the module's memory, so it goes when the module is deleted
(`keep_old(false)`). When a version loads, the `Reloader` makes one heap copy of its
manifest. The copy is what the next version is compared with. Old versions kept loaded
don't need it, but it's one code path either way.

`std/reload.zc` gets the `ZcManifest` declarations, plus:

- `manifest()`: the current version's manifest;
- `previous_manifest()`: the copy from the version before it;
- a function that walks both and lists what differs.

That function is task 9.

## What the manifest is for

### Detect, report, reset (first)

On reload, the `Reloader` compares the two manifests and prints what changed: structs
whose layout changed, enums whose values moved, types added or removed. The host names
the type of its state (`code.state_type("GameState")`). If that type, or any type it
contains by value, changed, the host is told, and resets the state (frees it and runs
the module's init again) instead of reading old bytes as the new layout.

That's the safe floor, and it's what most hot reload systems stop at.

### Carrying state across (later, and limited)

Field-by-field copying works for data stored by value: the state struct, structs nested
in it, fixed arrays, and enums (by variant name). It can't fix data behind a pointer.
If `Rock` changes and the state holds a `Vec<Rock>`, the manifest gives the pointer's
type but not how many rocks are behind it. So it would be:

- by-value data: carried over automatically, with a printed list of what was reset;
- anything behind a pointer whose type changed: reported, then reset, or handed to a
  function the module provides to convert it.

Whether to build this is decided after using detect, report and reset for a while. The
manifest above already carries what it needs.

## Left out on purpose

- **A globals table.** Task 10 moves the module's mutable globals, the compiler's own
  included, into one struct the host owns. That struct is then an ordinary type in the
  manifest: its fields give each global's name, type and offset. No second mechanism.
- **Function signatures.** Only task 8 (checking the host against the module) needs
  them, and that check isn't designed yet. A game's host typically sees the module through
  `void*` and four entry points, so the check may be as small as "these names exist".
- **A manifest for the host (`--manifest`).** Same reason: wait for task 8.
- **Vtable names.** Task 13 decides whether trait objects follow new code. If they do,
  a table of vtable names is added then.
- **A text dump (`zc manifest file.zc`).** Useful for debugging; not needed yet.

## Where it goes in the compiler

- **Placement:** emitted after `_zc_module_init`/`_zc_module_fini`, in
  `codegen_main.c`, under the same `reload_mode` check.
- **Types:** from the list the struct and enum definitions are emitted from
  (`codegen_decl_struct.c`, `codegen_decl_emit.c`), so the manifest covers exactly what
  is emitted. A type under `@cfg` gets the same `#if` around its entry.

## Tests

- **CLI:** `--reload` output for a module that has a struct, a generic instance, a plain
  enum with explicit values, a sum enum, a packed struct and a field of a C type.
  Checked by compiling it and printing the tables, so the offsets come from the C
  compiler.
- **Unchanged without the flag:** byte-identical output on every `.zc` under `tests/`
  and `std/`, normal and `--misra`.
- **Reload harness:** a case whose host prints what changed between steps. The existing
  `struct_field_inserted` and `enum_variant_inserted` cases flip from "known not to
  work" to passing once the host resets state on a reported change.

## Open questions

1. **Same-named structs under different `@cfg`.** Only one is compiled, so the manifest
   has one entry. (You said earlier to leave this case alone.)
2. **What "reset" means for a host.** The draft says free the state and run the module's
   init again. A game could do that today. A host might instead want to keep running
   the old version until told to restart; that can be a `Reloader` option later.
