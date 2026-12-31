// SPDX-License-Identifier: MIT

// Structs with reserved room (`@reserve_for_reload(N)`), with --reload. A version that nothing
// was added to:
//
//     struct Foe { int hp; Vec2 pos; _Alignas(8) char _z_reserved[32]; };
//
// and one that has fields the running version's `--layout` doesn't, or has in its room:
//
//     struct _z_room_Foe { int gold; };
//     enum { _z_used_Foe = (int)(offsetof(struct _z_room_Foe, gold) + sizeof(...gold)) };
//     struct Foe { int hp; Vec2 pos;
//         struct { _Alignas(...) int gold; char _z_rest[32 - _z_used_Foe]; }; };
//
// zc knows no sizes: the C compiler works out what the room has left. What the layout file says
// only chooses the order and the gaps of members that are all declared with the types of the
// source, so a file that is wrong moves fields, which the host sees in the manifest, but never
// makes the C wrong.
//
// The layout file is text, one item per line, blank lines and lines starting with `#` aside:
//
//     zc-layout 1
//     struct <size> <align> <C name>
//     field <offset> <size> <name> <C type>
//     gap <offset> <size>
//     room <offset> <size>
//     field ...
//     end
//
// The items of a struct are in memory order. Those before `room` are its own fields; `room` is
// where its reserved room starts and how big it is, used or not; those after it are in the room,
// which starts at the first of them if that is later (it is aligned more than the room was).
// A `gap` is where a field was removed. Numbers are decimal bytes, offsets are from the start of
// the struct, names and types are as in the manifest (`?` for a type it doesn't know), and a
// type is the rest of its line. What the room has left is what follows its last item.

#include "codegen_reserved.h"
#include "codegen.h"
#include "../ast/primitives.h"
#include "../constants.h"
#include "../utils/depfile.h"
#include "codegen_internal.h"
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// The room is aligned to this, so a field of any ordinary type starts at its first byte.
#define ROOM_ALIGN 8U
// No offset or size in a layout file is bigger: sums of two fit in an unsigned.
#define LAYOUT_MAX (1U << 30)

// A field of the running version, or a gap (`name` is NULL).
typedef struct
{
    const char *name;
    const char *type;
    unsigned offset;
    unsigned size;
} LayoutItem;

typedef struct ReservedLayout
{
    const char *c_name;
    unsigned size;
    unsigned align;
    LayoutItem *items;
    int count;
    int own_count; ///< The items before the room; -1 until `room` is read.
    unsigned room_offset;
    unsigned room_size;
    struct ReservedLayout *next;
} ReservedLayout;

// A member of the C struct: a field, or a gap (`field` is NULL).
typedef struct
{
    ASTNode *field;
    unsigned offset; ///< Of a gap.
    unsigned size;
    unsigned align;
} Member;

struct ReservedPlan
{
    const char *c_name;
    unsigned room; ///< The bytes reserved.
    unsigned room_align;
    Member *members;
    int count;
    int own_count;     ///< The members before the room.
    int is_full;       ///< The fields in the room take all of it: nothing is left to declare.
    int is_as_running; ///< Laid out as `--layout` says, not afresh.
};

// ----
// Reading the file

// The next word of the line `*p`, which is cut there, or NULL at its end.
static char *next_word(char **p)
{
    char *start = *p;
    while (*start == ' ')
    {
        start++;
    }
    if (!*start)
    {
        *p = start;
        return NULL;
    }
    char *end = start;
    while (*end && *end != ' ')
    {
        end++;
    }
    if (*end)
    {
        *end++ = 0;
    }
    *p = end;
    return start;
}

static int next_number(char **p, unsigned *out)
{
    const char *word = next_word(p);
    unsigned value = 0;
    if (!word)
    {
        return 0;
    }
    for (; *word; word++)
    {
        if (*word < '0' || *word > '9')
        {
            return 0;
        }
        value = value * 10 + (unsigned)(*word - '0');
        if (value > LAYOUT_MAX)
        {
            return 0;
        }
    }
    *out = value;
    return 1;
}

static int is_power_of_two(unsigned n)
{
    return n != 0 && (n & (n - 1)) == 0;
}

static unsigned item_end(const LayoutItem *item)
{
    return item->offset + item->size;
}

// Reads the rest of a `field` or `gap` line into `s`. Returns what is wrong with it, or NULL.
static const char *read_item(ReservedLayout *s, char *rest, int is_field)
{
    LayoutItem item = {0};
    if (!next_number(&rest, &item.offset) || !next_number(&rest, &item.size))
    {
        return "expected an offset and a size";
    }
    if (is_field)
    {
        item.name = next_word(&rest);
        while (*rest == ' ')
        {
            rest++;
        }
        item.type = rest;
        if (!item.name || !*item.type)
        {
            return "expected the field's name and type";
        }
        for (int i = 0; i < s->count; i++)
        {
            if (s->items[i].name && strcmp(s->items[i].name, item.name) == 0)
            {
                return "the struct has this field twice";
            }
        }
    }
    else if (item.size == 0 || next_word(&rest))
    {
        return "expected a gap's offset and size";
    }
    unsigned from = s->count > 0 ? item_end(&s->items[s->count - 1]) : 0;
    if (s->own_count >= 0 && from < s->room_offset)
    {
        from = s->room_offset;
    }
    if (item.offset < from)
    {
        return "it starts before the end of the item above";
    }
    if (s->own_count == s->count)
    {
        // The room starts with its first item, which may have moved it: a field aligned more than
        // the room was.
        if (item.offset % ROOM_ALIGN)
        {
            return "the first item of a room is at a multiple of 8";
        }
        s->room_offset = item.offset;
    }
    s->items = xrealloc(s->items, sizeof(LayoutItem) * (size_t)(s->count + 1));
    s->items[s->count++] = item;
    return NULL;
}

static const char *read_room(ReservedLayout *s, char *rest)
{
    if (s->own_count >= 0)
    {
        return "the struct has two rooms";
    }
    if (!next_number(&rest, &s->room_offset) || !next_number(&rest, &s->room_size) ||
        next_word(&rest))
    {
        return "expected the room's offset and size";
    }
    if (s->room_size == 0 || s->room_size % ROOM_ALIGN || s->room_offset % ROOM_ALIGN)
    {
        return "a room's offset and size are multiples of 8";
    }
    if (s->count > 0 && s->room_offset < item_end(&s->items[s->count - 1]))
    {
        return "it starts before the end of the item above";
    }
    s->own_count = s->count;
    return NULL;
}

// What is wrong with a struct whose `end` was read, or NULL.
static const char *check_struct(const ReservedLayout *s)
{
    if (s->own_count < 0)
    {
        return "the struct has no room";
    }
    // (The items of a room may go past its end, into the padding that the struct's alignment
    // puts there.)
    if (s->count > 0 && item_end(&s->items[s->count - 1]) > s->size)
    {
        return "an item goes past the end of the struct";
    }
    return s->size < s->room_offset + s->room_size ? "the struct ends before its room does" : NULL;
}

static const char *read_struct(ReservedLayout **list, ReservedLayout **open, char *rest)
{
    ReservedLayout *s = xcalloc(1, sizeof(ReservedLayout));
    s->own_count = -1;
    if (!next_number(&rest, &s->size) || !next_number(&rest, &s->align) ||
        !(s->c_name = next_word(&rest)) || next_word(&rest))
    {
        return "expected the struct's size, alignment and C name";
    }
    if (!is_power_of_two(s->align) || s->align < ROOM_ALIGN)
    {
        return "a struct with a room is aligned to a power of two, 8 or more";
    }
    for (const ReservedLayout *other = *list; other; other = other->next)
    {
        if (strcmp(other->c_name, s->c_name) == 0)
        {
            return "the file has this struct twice";
        }
    }
    s->next = *list;
    *list = s;
    *open = s;
    return NULL;
}

// Reads one line. `*open` is the struct being read, NULL between two.
static const char *read_line(ReservedLayout **list, ReservedLayout **open, char *line)
{
    char *rest = line;
    const char *word = next_word(&rest);
    if (!word || word[0] == '#')
    {
        return NULL;
    }
    if (strcmp(word, "struct") == 0)
    {
        return *open ? "the struct above has no 'end'" : read_struct(list, open, rest);
    }
    if (!*open)
    {
        return "expected 'struct'";
    }
    if (strcmp(word, "field") == 0 || strcmp(word, "gap") == 0)
    {
        return read_item(*open, rest, word[0] == 'f');
    }
    if (strcmp(word, "room") == 0)
    {
        return read_room(*open, rest);
    }
    if (strcmp(word, "end") == 0)
    {
        const char *wrong = check_struct(*open);
        *open = NULL;
        return wrong;
    }
    return "expected 'field', 'gap', 'room' or 'end'";
}

// The whole text of `path`, or NULL when it can't be read or holds a zero byte.
static char *read_layout_text(const char *path)
{
    FILE *f = fopen(path, "rb");
    if (!f)
    {
        return NULL;
    }
    size_t len = 0;
    size_t cap = 4096;
    char *text = xmalloc(cap);
    size_t n;
    while ((n = fread(text + len, 1, cap - len - 1, f)) > 0)
    {
        len += n;
        if (cap - len < 2)
        {
            cap *= 2;
            text = xrealloc(text, cap);
        }
    }
    int failed = ferror(f);
    fclose(f);
    text[len] = 0;
    return failed || strlen(text) != len ? NULL : text;
}

// The structs of the `--layout` file. One that is missing, or wrong anywhere, is ignored whole,
// with a warning: every struct is then laid out as the source has it.
static ReservedLayout *read_layouts(const char *path)
{
    char *text = read_layout_text(path);
    if (!text)
    {
        zwarn("--layout: cannot read '%s'; structs with reserved room are laid out afresh", path);
        return NULL;
    }
    ReservedLayout *list = NULL;
    ReservedLayout *open = NULL;
    const char *wrong = NULL;
    int number = 0;
    int has_header = 0;
    for (char *line = text; line && !wrong;)
    {
        char *end = strchr(line, '\n');
        char *next = end ? end + 1 : NULL;
        if (!end)
        {
            end = line + strlen(line);
        }
        if (end > line && end[-1] == '\r')
        {
            end--;
        }
        *end = 0;
        number++;
        if (has_header)
        {
            wrong = read_line(&list, &open, line);
        }
        else
        {
            has_header = 1;
            wrong = strcmp(line, "zc-layout 1") == 0 ? NULL : "expected 'zc-layout 1'";
        }
        line = next;
    }
    if (!wrong && open)
    {
        wrong = "the last struct has no 'end'";
    }
    if (wrong)
    {
        zwarn("--layout: %s:%d: %s; the file is ignored, and structs with reserved room are laid "
              "out afresh",
              path, number, wrong);
        return NULL;
    }
    return list;
}

static const ReservedLayout *find_layout(ParserContext *ctx, const char *c_name)
{
    if (!ctx->config->layout_file)
    {
        return NULL;
    }
    if (!ctx->cg.reserved_layouts_read)
    {
        ctx->cg.reserved_layouts_read = 1;
        depfile_note(ctx->config, ctx->config->layout_file);
        ctx->cg.reserved_layouts = read_layouts(ctx->config->layout_file);
    }
    for (const ReservedLayout *s = ctx->cg.reserved_layouts; s; s = s->next)
    {
        if (strcmp(s->c_name, c_name) == 0)
        {
            return s;
        }
    }
    return NULL;
}

// ----
// Placing the fields

// The fields of the source, and which item of the layout each one is.
typedef struct
{
    ASTNode *node;
    const char *type;
    int item; ///< -1: the layout doesn't have it.
} SourceField;

static int item_is_taken(const SourceField *fields, int count, int item)
{
    for (int i = 0; i < count; i++)
    {
        if (fields[i].item == item)
        {
            return 1;
        }
    }
    return 0;
}

// Gives each field the item of its name. Returns 0 when one of them has another type now: the
// objects are moved for that whatever the layout, so it had better be a fresh one.
static int match_by_name(SourceField *fields, int count, const ReservedLayout *layout)
{
    for (int i = 0; i < count; i++)
    {
        for (int j = 0; j < layout->count; j++)
        {
            const LayoutItem *item = &layout->items[j];
            if (!item->name || strcmp(item->name, fields[i].node->field.name) != 0)
            {
                continue;
            }
            if (strcmp(item->type, fields[i].type) != 0)
            {
                return 0;
            }
            fields[i].item = j;
        }
    }
    return 1;
}

// A field renamed stays where it was. It is one when a single field of its type is new and a
// single item of that type is gone: the rule by which the host carries its value
// (std/reload.zc's zr_field_twin).
static void match_renamed(SourceField *fields, int count, const ReservedLayout *layout)
{
    int *renamed_to = count ? xmalloc(sizeof(int) * (size_t)count) : NULL;
    for (int i = 0; i < count; i++)
    {
        int added = 0;
        for (int k = 0; k < count; k++)
        {
            added += fields[k].item < 0 && strcmp(fields[k].type, fields[i].type) == 0;
        }
        int gone = 0;
        renamed_to[i] = -1;
        for (int j = 0; j < layout->count; j++)
        {
            if (layout->items[j].name && strcmp(layout->items[j].type, fields[i].type) == 0 &&
                !item_is_taken(fields, count, j))
            {
                gone++;
                renamed_to[i] = j;
            }
        }
        if (fields[i].item >= 0 || added != 1 || gone != 1)
        {
            renamed_to[i] = -1;
        }
    }
    for (int i = 0; i < count; i++)
    {
        if (renamed_to[i] >= 0)
        {
            fields[i].item = renamed_to[i];
        }
    }
    zfree(renamed_to);
}

// The size of a type every C compiler zc writes for agrees on, or 0. Its alignment is
// *align. Only used to tell that a room is exactly full: a wrong answer would change the size of
// the struct, which the host sees.
static unsigned known_size(Type *type, unsigned *align)
{
    Type *t = resolve_alias(type);
    if (!t || t->c_typedef_name)
    {
        return 0;
    }
    if (t->kind == TYPE_ARRAY)
    {
        unsigned element = t->array_size > 0 ? known_size(t->inner, align) : 0;
        unsigned count = (unsigned)t->array_size;
        return element && count <= LAYOUT_MAX / element ? element * count : 0;
    }
    unsigned size = 0;
    if (t->kind == TYPE_POINTER || t->kind == TYPE_STRING)
    {
        size = (unsigned)sizeof(void *);
    }
    else if (t->kind == TYPE_BOOL)
    {
        size = 1;
    }
    else if (t->kind == TYPE_F32 || t->kind == TYPE_F64)
    {
        size = t->kind == TYPE_F32 ? 4 : 8;
    }
    else if (integer_kind(t->kind))
    {
        size = (unsigned)integer_kind(t->kind)->width / 8;
    }
    *align = size;
    return size;
}

static void add_member(ReservedPlan *plan, Member member)
{
    plan->members = xrealloc(plan->members, sizeof(Member) * (size_t)(plan->count + 1));
    plan->members[plan->count++] = member;
}

static unsigned lowest_bit(unsigned n)
{
    return n & (~n + 1U);
}

// The biggest alignment, up to the struct's, that something at `offset` can have.
static unsigned alignment_at(const ReservedLayout *layout, unsigned offset)
{
    unsigned bit = lowest_bit(offset);
    return bit && bit < layout->align ? bit : layout->align;
}

// The bytes the field of `item` had. Its type may be gone, so they are chars, aligned as much as
// where they are allows: that puts them there whatever padding came before, and keeps the
// alignment the field gave the struct.
static Member gap_member(const ReservedLayout *layout, const LayoutItem *item, int in_room)
{
    unsigned align = alignment_at(layout, item->offset);
    if (in_room)
    {
        unsigned in_room_align = alignment_at(layout, item->offset - layout->room_offset);
        align = in_room_align < align ? in_room_align : align;
    }
    return (Member){.offset = item->offset, .size = item->size, .align = align};
}

// The members of `layout` in its order, then the fields it doesn't have, in the source's.
static void place_as_running(ReservedPlan *plan, const SourceField *fields, int count,
                             const ReservedLayout *layout)
{
    plan->room_align = alignment_at(layout, layout->room_offset);
    unsigned used = 0; // of the room, while every size is known
    for (int j = 0; j < layout->count; j++)
    {
        const LayoutItem *item = &layout->items[j];
        int in_room = j >= layout->own_count;
        const SourceField *kept = NULL;
        for (int i = 0; i < count && !kept; i++)
        {
            kept = fields[i].item == j ? &fields[i] : NULL;
        }
        if (kept)
        {
            add_member(plan, (Member){.field = kept->node});
        }
        else if (item->size > 0)
        {
            add_member(plan, gap_member(layout, item, in_room));
        }
        if (in_room)
        {
            used = item_end(item) - layout->room_offset;
        }
        else
        {
            plan->own_count = plan->count;
        }
    }
    int sizes_known = 1;
    for (int i = 0; i < count; i++)
    {
        if (fields[i].item >= 0)
        {
            continue;
        }
        add_member(plan, (Member){.field = fields[i].node});
        unsigned align = 1;
        unsigned size = known_size(fields[i].node->type_info, &align);
        if (!size || used > plan->room || size > plan->room)
        {
            sizes_known = 0;
            continue;
        }
        used = (used + align - 1) / align * align + size;
    }
    plan->is_full = sizes_known && used == plan->room;
}

ReservedPlan *reserved_plan(ParserContext *ctx, ASTNode *node, const char *c_name)
{
    if (!node->strct.reserved_room || !ctx->config->reload_mode || ctx->config->use_cpp || !c_name)
    {
        return NULL;
    }
    ReservedPlan *plan = xcalloc(1, sizeof(ReservedPlan));
    plan->c_name = c_name;
    // C pads the struct to its alignment, at least the room's, so the bytes that make up a
    // multiple of it are there anyway.
    plan->room = ((unsigned)node->strct.reserved_room + ROOM_ALIGN - 1) / ROOM_ALIGN * ROOM_ALIGN;
    plan->room_align = ROOM_ALIGN;

    int count = 0;
    SourceField *fields = NULL;
    for (ASTNode *f = node->strct.fields; f; f = f->next)
    {
        if (f->kind != NODE_FIELD)
        {
            continue;
        }
        const char *type = manifest_type_spelling(ctx, f->type_info);
        fields = xrealloc(fields, sizeof(SourceField) * (size_t)(count + 1));
        fields[count++] = (SourceField){.node = f, .type = type ? type : "?", .item = -1};
    }
    const ReservedLayout *layout = find_layout(ctx, c_name);
    if (layout && layout->room_size == plan->room && match_by_name(fields, count, layout))
    {
        match_renamed(fields, count, layout);
        plan->is_as_running = 1;
        place_as_running(plan, fields, count, layout);
    }
    else
    {
        for (int i = 0; i < count; i++)
        {
            add_member(plan, (Member){.field = fields[i].node});
        }
        plan->own_count = plan->count;
    }
    zfree(fields);
    return plan;
}

// ----
// Writing the C

static void emit_plan_member(ParserContext *ctx, const Member *member)
{
    if (member->field)
    {
        // The fields of the room are written twice: the C compiler should name the field's line
        // both times.
        emit_source_mapping_duplicate(ctx, member->field);
        codegen_node_single(ctx, member->field);
        return;
    }
    EMIT(ctx, "char _z_gap%u[%u];\n", member->offset, member->size);
}

static void emit_plan_members(ParserContext *ctx, const Member *members, int count,
                              int room_align_given)
{
    for (int i = 0; i < count; i++)
    {
        // (the room's own alignment, at its first member, is at least the gap's: tcc takes the
        // last of two)
        if (!members[i].field && members[i].align > 1 && !(i == 0 && room_align_given))
        {
            EMIT(ctx, "_Alignas(%u) ", members[i].align);
        }
        emit_plan_member(ctx, &members[i]);
    }
}

// The name of a member in C; a gap's is written to `gap`.
static const char *member_c_name(ParserContext *ctx, const Member *member, char *gap, size_t size)
{
    if (member->field)
    {
        return c_name(ctx, member->field->field.name);
    }
    snprintf(gap, size, "_z_gap%u", member->offset);
    return gap;
}

void emit_reserved_measure(ParserContext *ctx, const ReservedPlan *plan)
{
    if (plan->count == plan->own_count)
    {
        return;
    }
    EMIT(ctx, "struct _z_room_%s {\n", plan->c_name);
    emitter_indent(&ctx->cg.emitter);
    emit_plan_members(ctx, plan->members + plan->own_count, plan->count - plan->own_count, 0);
    emitter_dedent(&ctx->cg.emitter);
    EMIT(ctx, "};\n");

    char gap[32];
    const char *name = member_c_name(ctx, &plan->members[plan->count - 1], gap, sizeof(gap));
    EMIT(ctx,
         "enum { _z_used_%s = (int)(offsetof(struct _z_room_%s, %s) + "
         "sizeof(((struct _z_room_%s *)0)->%s)) };\n",
         plan->c_name, plan->c_name, name, plan->c_name, name);
}

void emit_reserved_members(ParserContext *ctx, const ReservedPlan *plan)
{
    if (plan->own_count == 0)
    {
        // As in any struct without fields: it stays when the first one is added, in the room.
        EMIT(ctx, "char _placeholder;\n");
    }
    emit_plan_members(ctx, plan->members, plan->own_count, 0);
    if (plan->count == plan->own_count)
    {
        EMIT(ctx, "_Alignas(%u) char _z_reserved[%u];\n", plan->room_align, plan->room);
        return;
    }
    EMIT(ctx, "struct {\n");
    emitter_indent(&ctx->cg.emitter);
    // C has no alignment smaller than the type's own, which a field's may be bigger than.
    EMIT(ctx,
         "_Alignas(__alignof__(struct _z_room_%s) > %u ? __alignof__(struct _z_room_%s) : %u)\n",
         plan->c_name, plan->room_align, plan->c_name, plan->room_align);
    emit_plan_members(ctx, plan->members + plan->own_count, plan->count - plan->own_count, 1);
    if (!plan->is_full)
    {
        // A member so that initializing the struct zeroes it. C has no array of 0 elements: a
        // room that the C compiler alone finds full, or too small, makes the struct bigger.
        EMIT(ctx, "char _z_rest[_z_used_%s < %u ? %u - _z_used_%s : 1];\n", plan->c_name,
             plan->room, plan->room, plan->c_name);
    }
    emitter_dedent(&ctx->cg.emitter);
    EMIT(ctx, "};\n");
}

void emit_reserved_room(ParserContext *ctx, const ReservedPlan *plan)
{
    char gap[32];
    int is_used = plan->count > plan->own_count;
    const char *first = is_used
                            ? member_c_name(ctx, &plan->members[plan->own_count], gap, sizeof(gap))
                            : "_z_reserved";
    EMIT(ctx, "    {\"%s\", offsetof(%s, %s), %u, ", plan->c_name, plan->c_name, first, plan->room);
    if (is_used)
    {
        EMIT(ctx, "_z_used_%s", plan->c_name);
    }
    else
    {
        EMIT(ctx, "0");
    }
    EMIT(ctx, ", %d},\n", plan->is_as_running);
}
