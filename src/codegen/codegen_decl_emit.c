// SPDX-License-Identifier: MIT

#include "../ast/ast.h"
#include "../constants.h"
#include "../parser/parser.h"
#include "../zprep.h"
#include "codegen.h"
#include "compat.h"
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../platform/misra.h"
#include "codegen_internal.h"
#include "analysis/drop_traits.h"

// --reload: the type of a global whose storage a reload host keeps, or NULL for one the module
// keeps itself (a constant, a thread-local, or one whose type C cannot spell, which only the C
// compiler infers). Such a global is defined when the host compiles the module with
// ZC_RELOAD_OWN_GLOBALS, and declared extern otherwise: the host then points it at the storage
// of the version that defined it, so its value outlives the code.
Type *reload_global_c_type(ParserContext *ctx, ASTNode *node)
{
    if (!ctx->config->reload_mode || ctx->config->use_cpp || node->kind != NODE_VAR_DECL ||
        node->var_decl.is_thread_local || !node->var_decl.name)
    {
        return NULL;
    }
    if (has_c_spelling(node->type_info))
    {
        return node->type_info;
    }
    ASTNode *init = node->var_decl.init_expr;
    return init && has_c_spelling(init->type_info) ? init->type_info : NULL;
}

// --reload: reload_global_c_type in C (`int32_t`), for the manifest; NULL as there.
char *reload_global_type(ParserContext *ctx, ASTNode *node)
{
    Type *t = reload_global_c_type(ctx, node);
    return t ? c_type_spelling(ctx, t) : NULL;
}

int global_has_drop_flag(ParserContext *ctx, ASTNode *node)
{
    if (node->kind != NODE_VAR_DECL)
    {
        return 0;
    }
    Type *t = node->type_info            ? node->type_info
              : node->var_decl.init_expr ? node->var_decl.init_expr->type_info
                                         : NULL;
    return t && type_needs_drop(ctx, t);
}

// Writes the global `let` or `def` `node`: its definition, or, with `as_extern`, the `extern`
// declaration the header of a split C gives the other units.
static void emit_global(ParserContext *ctx, ASTNode *node, int as_extern)
{
    if (node->cfg_condition)
    {
        EMIT(ctx, "#if %s\n", node->cfg_condition);
    }
    Type *host_kept = as_extern ? NULL : reload_global_c_type(ctx, node);
    if (host_kept)
    {
        EMIT(ctx, "#ifdef ZC_RELOAD_OWN_GLOBALS\n");
        emit_source_mapping_duplicate(ctx, node); // an error in its value names it
    }
    // `static` replaces ZC_GLOBAL, which is already `static` with ZC_STATIC_PLUGIN. A global a
    // reload host keeps is never `static`: the host finds it by its name.
    if (as_extern)
    {
        EMIT(ctx, "extern ");
    }
    else if (node->var_decl.is_static && !cg_is_split(ctx) && !host_kept)
    {
        EMIT(ctx, "static ");
    }
    else
    {
        EMIT(ctx, "ZC_GLOBAL ");
    }
    if (node->var_decl.is_thread_local)
    {
        EMIT(ctx, "_Thread_local ");
    }
    char *declared = node_c_type(ctx, node);
    if (node->kind == NODE_CONST)
    {
        // A `def` is const. The type it is written with may say so already: a value that
        // names another `def` (`LATE * 2`) has that `def`'s const type, and C++ rejects
        // `const const`. A pointer's const is its target's, not the `def`'s.
        Type *written = declared                   ? node->type_info
                        : node->var_decl.init_expr ? node->var_decl.init_expr->type_info
                                                   : NULL;
        int already_const = written && written->is_const && written->kind != TYPE_POINTER;
        EMIT(ctx, "__attribute__((unused)) %s", already_const ? "" : "const ");
    }
    if (declared)
    {
        emit_var_decl_type(ctx, node->type_info, variable_c_name(node));
    }
    else
    {
        char *inferred = NULL;
        if (node->var_decl.init_expr)
        {
            inferred = node_c_type(ctx, node->var_decl.init_expr);
        }

        if (inferred)
        {
            emit_var_decl_type(ctx, node->var_decl.init_expr->type_info, variable_c_name(node));
        }
        else if (as_extern && node->var_decl.init_expr)
        {
            // An `extern` cannot be `__auto_type`: the type of its value, without its value.
            EMIT(ctx, "__typeof__((");
            codegen_expression(ctx, node->var_decl.init_expr);
            EMIT(ctx, ")) %s", c_name(ctx, variable_c_name(node)));
        }
        else
        {
            emit_auto_declaration(ctx, node->var_decl.init_expr,
                                  c_name(ctx, variable_c_name(node)));
        }
        if (inferred)
        {
            zfree(inferred);
        }
    }
    // A `def` of an integer type is its value: the C does not depend on the order of the
    // constants it names (`def M = N * 2;` before `def N = 4;`).
    ZenSymbol *constant =
        node->kind == NODE_CONST ? find_symbol_entry(ctx, variable_c_name(node)) : NULL;
    // The type the C declares it with: the written one, or its value's.
    Type *c_type = declared                   ? node->type_info
                   : node->var_decl.init_expr ? node->var_decl.init_expr->type_info
                                              : NULL;
    if (as_extern)
    {
        // The header declares it; its module's unit gives the value.
    }
    else if (constant && constant->is_def && constant->is_const_value && c_type &&
             is_integer_type(c_type) && !is_boolean_type(c_type))
    {
        long long value = constant->const_int_val;
        if (value < 0 && is_unsigned_type(c_type))
        {
            EMIT(ctx, " = %lluULL", (unsigned long long)value); // Above LLONG_MAX.
        }
        else if (value == LLONG_MIN)
        {
            EMIT(ctx, " = (-9223372036854775807LL - 1)"); // No literal is LLONG_MIN.
        }
        else
        {
            EMIT(ctx, " = %lld", value);
        }
    }
    else if (node->var_decl.init_expr)
    {
        EMIT(ctx, " = ");
        char *tname =
            declared
                ? declared
                : (node->var_decl.init_expr ? node_c_type(ctx, node->var_decl.init_expr) : NULL);
        Type *init_type = declared ? node->type_info : node->var_decl.init_expr->type_info;
        if (ctx->config->use_cpp && tname && init_type &&
            (get_inner_type(init_type)->kind == TYPE_POINTER || is_enum_type(ctx, init_type)))
        {
            EMIT(ctx, "(%s)(", tname);
            emit_initializer(ctx, node->var_decl.init_expr);
            EMIT(ctx, ")");
        }
        else
        {
            emit_initializer(ctx, node->var_decl.init_expr);
        }
        if (tname)
        {
            zfree(tname);
        }
    }
    else
    {
        // A global without a value is zeroed explicitly. Without an initializer it is a
        // tentative definition, which some C compilers emit as a common symbol, with an
        // alignment the linker derives from its size (Apple's clang and ld).
        const char *zero = zero_initializer(ctx, node->type_info);
        EMIT(ctx, " = %s", zero ? zero : (ctx->config->use_cpp ? "{}" : "{0}"));
    }
    EMIT(ctx, ";\n");
    if (host_kept)
    {
        EMIT(ctx, "#else\nextern ");
        emit_var_decl_type(ctx, host_kept, variable_c_name(node));
        EMIT(ctx, ";\n#endif\n");
    }
    // Assigning to a global with a drop flag drops the old value. A reload host keeps the flag with
    // the global.
    if (global_has_drop_flag(ctx, node))
    {
        const char *flag = variable_c_name(node);
        if (as_extern)
        {
            EMIT(ctx, "extern int __z_drop_flag_%s;\n", flag);
        }
        else if (host_kept)
        {
            EMIT(ctx, "#ifdef ZC_RELOAD_OWN_GLOBALS\n");
            EMIT(ctx, "int __z_drop_flag_%s = %d;\n", flag, node->var_decl.init_expr ? 1 : 0);
            EMIT(ctx, "#else\nextern int __z_drop_flag_%s;\n#endif\n", flag);
        }
        else
        {
            EMIT(ctx, "int __z_drop_flag_%s = %d;\n", flag, node->var_decl.init_expr ? 1 : 0);
        }
    }
    if (node->cfg_condition)
    {
        EMIT(ctx, "#endif\n");
    }
}

// --reload: a function's `static` locals keep their values across reloads too. Each one's
// storage is a host-kept global (like reload_global_type's), `_zs_<function>_<name>`, and
// inside the function its name means that global from its declaration to the end of its
// block. One whose C type isn't written out stays a C static, which a reload starts again.

static Type *reload_static_type(ASTNode *decl)
{
    if (has_c_spelling(decl->type_info))
    {
        return decl->type_info;
    }
    ASTNode *init = decl->var_decl.init_expr;
    return init && has_c_spelling(init->type_info) ? init->type_info : NULL;
}

// The entry of the lambda `lambda` in reload_lambdas, made if `make`.
struct ReloadLambda *reload_lambda(ParserContext *ctx, ASTNode *lambda, int make)
{
    for (int i = 0; i < ctx->cg.reload_lambda_count; i++)
    {
        if (ctx->cg.reload_lambdas[i].node == lambda)
        {
            return &ctx->cg.reload_lambdas[i];
        }
    }
    if (!make)
    {
        return NULL;
    }
    ctx->cg.reload_lambdas =
        xrealloc(ctx->cg.reload_lambdas,
                 sizeof(*ctx->cg.reload_lambdas) * (size_t)(ctx->cg.reload_lambda_count + 1));
    struct ReloadLambda *l = &ctx->cg.reload_lambdas[ctx->cg.reload_lambda_count++];
    memset(l, 0, sizeof(*l));
    l->node = lambda;
    l->c_name = lambda_c_name(ctx, lambda);
    return l;
}

// A place's path (`state.cb`, `hits[]`, `on_hit`) into buf, for naming a lambda by where it
// goes; 0 if it isn't a plain path.
static int reload_path(ASTNode *node, char *buf, size_t size, int depth)
{
    if (!node || depth > 32)
    {
        return 0;
    }
    size_t used = strlen(buf);
    switch (node->kind)
    {
    case NODE_EXPR_VAR:
        if (!node->var_ref.name)
        {
            return 0;
        }
        snprintf(buf + used, size - used, "%s", node->var_ref.name);
        return 1;
    case NODE_EXPR_MEMBER:
        if (!node->member.field || !reload_path(node->member.target, buf, size, depth + 1))
        {
            return 0;
        }
        used = strlen(buf);
        snprintf(buf + used, size - used, ".%s", node->member.field);
        return 1;
    case NODE_EXPR_INDEX:
        if (!reload_path(node->index.array, buf, size, depth + 1))
        {
            return 0;
        }
        used = strlen(buf);
        snprintf(buf + used, size - used, "[]");
        return 1;
    default:
        return 0;
    }
}

// A lambda's key: `fn#=where` when it goes somewhere nameable (where: a variable, a place
// assigned, `callee(n)` for a call's argument n, `Type{field}`, `return`), with `~2`, `~3`
// for the next ones going to the same place; else `fn#n`, which of the function's lambdas it
// is in source order. The Reloader follows a closure to the lambda with its key, its
// signature the same, when its body changed (std/reload.zc's zr_lambda_match): where a
// lambda goes says which it is better than how many come before it.
static void reload_lambda_key(ParserContext *ctx, ASTNode *lambda, const char *fname,
                              const char *where, int *nlambda)
{
    if (!lambda || lambda->kind != NODE_LAMBDA)
    {
        return;
    }
    struct ReloadLambda *l = reload_lambda(ctx, lambda, 1);
    if (l->key)
    {
        return;
    }
    size_t len = strlen(fname) + (where ? strlen(where) : 0) + 32;
    l->key = xmalloc(len);
    if (!where)
    {
        snprintf(l->key, len, "%s#%d", fname, (*nlambda)++);
        return;
    }
    snprintf(l->key, len, "%s#=%s", fname, where);
    for (int n = 2;; n++)
    {
        int taken = 0;
        for (int i = 0; i < ctx->cg.reload_lambda_count && !taken; i++)
        {
            struct ReloadLambda *o = &ctx->cg.reload_lambdas[i];
            taken = o != l && o->key && strcmp(o->key, l->key) == 0;
        }
        if (!taken)
        {
            break;
        }
        snprintf(l->key, len, "%s#=%s~%d", fname, where, n);
    }
}

// Names the lambdas `node` puts somewhere (its direct children), before the walk reaches
// them and numbers the rest.
static void reload_lambda_places(ParserContext *ctx, ASTNode *node, const char *fname, int *nlambda)
{
    char where[256];
    where[0] = 0;
    switch (node->kind)
    {
    case NODE_VAR_DECL:
        if (node->var_decl.init_expr && node->var_decl.name)
        {
            reload_lambda_key(ctx, node->var_decl.init_expr, fname, node->var_decl.name, nlambda);
        }
        break;
    case NODE_EXPR_BINARY:
        if (node->binary.op == OP_ASSIGN && reload_path(node->binary.left, where, sizeof(where), 0))
        {
            reload_lambda_key(ctx, node->binary.right, fname, where, nlambda);
        }
        break;
    case NODE_RETURN:
        reload_lambda_key(ctx, node->ret.value, fname, "return", nlambda);
        break;
    case NODE_EXPR_CALL:
        if (reload_path(node->call.callee, where, sizeof(where), 0))
        {
            size_t base = strlen(where);
            int n = 0;
            for (ASTNode *a = node->call.args; a; a = a->next, n++)
            {
                snprintf(where + base, sizeof(where) - base, "(%d)", n);
                reload_lambda_key(ctx, a, fname, where, nlambda);
            }
        }
        break;
    case NODE_EXPR_STRUCT_INIT:
        for (ASTNode *f = node->struct_init.fields; f; f = f->next)
        {
            if (f->kind == NODE_VAR_DECL && f->var_decl.name && node->struct_init.struct_name)
            {
                snprintf(where, sizeof(where), "%s{%s}", node->struct_init.struct_name,
                         f->var_decl.name);
                reload_lambda_key(ctx, f->var_decl.init_expr, fname, where, nlambda);
            }
        }
        break;
    default:
        break;
    }
}

// --reload: a `@thread_local` static, emitted as storage per thread that the host keeps by
// its key (std/reload.zc's zr_tls_get): tcc compiles a thread-local for a program's own
// thread-local block, which a module loaded later can't have. From here on its name means
// this thread's (reload_local_declared). Each version finds the host's storage once (its
// own _zt_h_N), and a thread's is made, with the initial value, when it first uses it.
// 0 if it can't be (no C type to give it): then it's emitted as before.
int emit_reload_tls(ParserContext *ctx, ASTNode *node)
{
    if (!ctx->config->reload_mode || ctx->config->use_cpp || !node->var_decl.is_thread_local ||
        !node->var_decl.name)
    {
        return 0;
    }
    Type *type = reload_static_type(node);
    if (!type)
    {
        return 0;
    }
    const char *key = reload_tls_key(ctx, node);
    char global_key[256];
    if (!key)
    {
        snprintf(global_key, sizeof(global_key), "#%s", node->var_decl.name); // (at file scope)
        key = global_key;
    }
    // (and its type, which says when a kept value is no longer one of it)
    char *type_name = type_to_c_string(type, 0);
    int id = ctx->cg.reload_tls_emitted++;
    char tname[48], buf[768];
    snprintf(tname, sizeof(tname), "_zt_t_%d", id);
    EMIT(ctx, "/* @thread_local %s: per thread, kept by the reload host as \"%s\" */ typedef ",
         node->var_decl.name, key);
    emit_var_decl_type(ctx, type, tname);
    EMIT(ctx, "; ");
    const char *init = "0";
    char init_ref[48];
    if (node->var_decl.init_expr)
    {
        EMIT(ctx, "static const %s _zt_i_%d = ", tname, id);
        emit_initializer(ctx, node->var_decl.init_expr);
        EMIT(ctx, "; ");
        snprintf(init_ref, sizeof(init_ref), "&_zt_i_%d", id);
        init = init_ref;
    }
    EMIT(ctx, "static void *_zt_h_%d;\n", id);
    snprintf(buf, sizeof(buf), "(*(%s *)zr_tls_get(&_zt_h_%d, \"%s:%s\", sizeof(%s), %s))", tname,
             id, key, type_name, tname, init);
    zfree(type_name);
    reload_local_declared(ctx, node->var_decl.name, xstrdup(buf));
    return 1;
}

// A `@thread_local` static's key (struct ReloadTls), or NULL if the walk didn't name it.
const char *reload_tls_key(ParserContext *ctx, ASTNode *decl)
{
    for (int i = 0; i < ctx->cg.reload_tls_count; i++)
    {
        if (ctx->cg.reload_tls[i].decl == decl)
        {
            return ctx->cg.reload_tls[i].key;
        }
    }
    return NULL;
}

static void reload_collect_in(ParserContext *ctx, ASTNode *node, const char *fname, const char *cfg,
                              int depth, int *nlambda)
{
    if (!node || depth > 4096)
    {
        return;
    }
    reload_lambda_places(ctx, node, fname, nlambda);
    if (node->kind == NODE_LAMBDA)
    {
        // Going nowhere nameable: which of the function's lambdas it is.
        reload_lambda_key(ctx, node, fname, NULL, nlambda);
    }
    if (node->kind == NODE_VAR_DECL && node->var_decl.is_thread_local && node->var_decl.name &&
        !reload_tls_key(ctx, node))
    {
        // Its key, `function#name` (`~2` for a second of the name in the function).
        size_t len = strlen(fname) + strlen(node->var_decl.name) + 24;
        char *key = xmalloc(len);
        snprintf(key, len, "%s#%s", fname, node->var_decl.name);
        for (int n = 2;; n++)
        {
            int taken = 0;
            for (int i = 0; i < ctx->cg.reload_tls_count && !taken; i++)
            {
                taken = strcmp(ctx->cg.reload_tls[i].key, key) == 0;
            }
            if (!taken)
            {
                break;
            }
            snprintf(key, len, "%s#%s~%d", fname, node->var_decl.name, n);
        }
        ctx->cg.reload_tls =
            xrealloc(ctx->cg.reload_tls,
                     sizeof(*ctx->cg.reload_tls) * (size_t)(ctx->cg.reload_tls_count + 1));
        ctx->cg.reload_tls[ctx->cg.reload_tls_count].decl = node;
        ctx->cg.reload_tls[ctx->cg.reload_tls_count].key = key;
        ctx->cg.reload_tls_count++;
    }
    if (node->kind == NODE_VAR_DECL && node->var_decl.is_static &&
        !node->var_decl.is_thread_local && node->var_decl.name && !reload_static_name(ctx, node))
    {
        Type *type = reload_static_type(node);
        if (type)
        {
            // A second static of the same name in the function gets a number.
            size_t len = strlen(fname) + strlen(node->var_decl.name) + 24;
            char *c_name = xmalloc(len);
            snprintf(c_name, len, "_zs_%s_%s", fname, node->var_decl.name);
            for (int n = 2;; n++)
            {
                int taken = 0;
                for (int i = 0; i < ctx->cg.reload_static_count && !taken; i++)
                {
                    taken = strcmp(ctx->cg.reload_statics[i].c_name, c_name) == 0;
                }
                if (!taken)
                {
                    break;
                }
                snprintf(c_name, len, "_zs_%s_%s_%d", fname, node->var_decl.name, n);
            }
            ctx->cg.reload_statics =
                xrealloc(ctx->cg.reload_statics, sizeof(*ctx->cg.reload_statics) *
                                                     (size_t)(ctx->cg.reload_static_count + 1));
            struct ReloadStatic *s = &ctx->cg.reload_statics[ctx->cg.reload_static_count++];
            s->decl = node;
            s->c_name = c_name;
            s->type = type;
            s->cfg = cfg;
        }
    }
    ASTChildren children = ast_children(node);
    for (int i = 0; i < children.count; i++)
    {
        for (ASTNode *c = *children.slots[i]; c; c = c->next)
        {
            reload_collect_in(ctx, c, fname, cfg, depth + 1, nlambda);
        }
    }
}

void reload_collect_statics(ParserContext *ctx, ASTNode *globals, ASTNode *funcs)
{
    if (!ctx->config->reload_mode || ctx->config->use_cpp)
    {
        return;
    }
    // (The lambdas in the globals' values: a closure is followed from there as well.)
    for (ASTNode *g = globals; g; g = g->next)
    {
        if (g->kind == NODE_VAR_DECL && g->var_decl.init_expr)
        {
            int nlambda = 0;
            reload_lambda_places(ctx, g, variable_c_name(g), &nlambda);
            reload_collect_in(ctx, g->var_decl.init_expr, variable_c_name(g), g->cfg_condition, 0,
                              &nlambda);
        }
    }
    for (ASTNode *f = funcs; f; f = f->next)
    {
        if (f->kind == NODE_FUNCTION && f->func.body && !f->func.generic_params)
        {
            int nlambda = 0;
            reload_collect_in(ctx, f->func.body, func_c_name(ctx, f, NULL), f->cfg_condition, 0,
                              &nlambda);
        }
    }
}

void emit_reload_statics(ParserContext *ctx)
{
    for (int i = 0; i < ctx->cg.reload_static_count; i++)
    {
        struct ReloadStatic *s = &ctx->cg.reload_statics[i];
        if (s->cfg)
        {
            EMIT(ctx, "#if %s\n", s->cfg);
        }
        EMIT(ctx, "#ifdef ZC_RELOAD_OWN_GLOBALS\n");
        emit_source_mapping_duplicate(ctx, s->decl);
        EMIT(ctx, "ZC_GLOBAL ");
        emit_var_decl_type(ctx, s->type, s->c_name);
        if (s->decl->var_decl.init_expr)
        {
            EMIT(ctx, " = ");
            emit_initializer(ctx, s->decl->var_decl.init_expr);
        }
        EMIT(ctx, ";\n#else\nextern ");
        emit_var_decl_type(ctx, s->type, s->c_name);
        EMIT(ctx, ";\n#endif\n");
        if (s->cfg)
        {
            EMIT(ctx, "#endif\n");
        }
    }
    // (Of the globals before them too: emit_global.)
    if (ctx->config->reload_mode)
    {
        emit_generated_mapping(ctx);
    }
}

const char *reload_static_name(ParserContext *ctx, ASTNode *decl)
{
    for (int i = 0; i < ctx->cg.reload_static_count; i++)
    {
        if (ctx->cg.reload_statics[i].decl == decl)
        {
            return ctx->cg.reload_statics[i].c_name;
        }
    }
    return NULL;
}

void reload_block_enter(ParserContext *ctx)
{
    ctx->cg.block_depth++;
}

void reload_block_leave(ParserContext *ctx)
{
    while (ctx->cg.reload_rename_count > 0 &&
           ctx->cg.reload_renames[ctx->cg.reload_rename_count - 1].depth >= ctx->cg.block_depth)
    {
        ctx->cg.reload_rename_count--;
    }
    ctx->cg.block_depth--;
}

// A local named `name` from here to the end of the block: a static's storage (`c_name`), or
// another local, which hides one of the same name.
void reload_local_declared(ParserContext *ctx, const char *name, const char *c_name)
{
    if (!c_name && reload_rename(ctx, name) == NULL)
    {
        return; // nothing to hide
    }
    if (ctx->cg.reload_rename_count >= 64)
    {
        return;
    }
    ctx->cg.reload_renames[ctx->cg.reload_rename_count].name = name;
    ctx->cg.reload_renames[ctx->cg.reload_rename_count].c_name = c_name;
    ctx->cg.reload_renames[ctx->cg.reload_rename_count].depth = ctx->cg.block_depth;
    ctx->cg.reload_rename_count++;
}

const char *reload_rename(ParserContext *ctx, const char *name)
{
    for (int i = ctx->cg.reload_rename_count - 1; i >= 0; i--)
    {
        if (strcmp(ctx->cg.reload_renames[i].name, name) == 0)
        {
            return ctx->cg.reload_renames[i].c_name;
        }
    }
    return NULL;
}

static void emit_globals_internal(ParserContext *ctx, ASTNode *node, VisitedModules **visited,
                                  int depth)
{
    if (depth > 1024)
    {
        zfatal("Infinite recursion detected in emit_globals (ctx, circular imports?)");
    }
    while (node)
    {
        if (node->kind == NODE_IMPORT)
        {
            if (!is_module_visited(*visited, node->import_stmt.path))
            {
                mark_module_visited(visited, node->import_stmt.path);
                emit_globals_internal(ctx, node->import_stmt.module_root, visited, depth + 1);
            }
            node = node->next;
            continue;
        }
        if (node->kind == NODE_VAR_DECL || node->kind == NODE_CONST)
        {
            // Split, the definition goes to its module's unit and the header declares it. A
            // `static` one too: the instances of its module's generics are in other units.
            if (cg_is_split(ctx))
            {
                cg_use_prototypes(ctx, module_unit(ctx, node->token.file));
                emit_global(ctx, node, 1);
                cg_use_unit(ctx, module_unit(ctx, node->token.file));
            }
            emit_global(ctx, node, 0);
            cg_use_header(ctx);
        }
        node = node->next;
    }
}

void emit_globals(ParserContext *ctx, ASTNode *node, VisitedModules **visited)
{
    ctx->cg.current_func_ret_type_info = NULL;
    ctx->cg.current_lambda = NULL;
    if (visited)
    {
        emit_globals_internal(ctx, node, visited, 0);
    }
    else
    {
        VisitedModules *local_visited = NULL;
        emit_globals_internal(ctx, node, &local_visited, 0);
        free_visited_modules(local_visited);
    }
}

// Emit function prototypes. `emitted` holds the C name and @cfg condition of each one emitted.
static void emit_protos_internal(ParserContext *ctx, ASTNode *node, VisitedModules **visited,
                                 zmap_FileSet *emitted, int depth)
{
    if (depth > 1024)
    {
        zfatal("Infinite recursion detected in emit_protos (ctx, circular imports?)");
    }
    ASTNode *f = node;
    while (f)
    {
        if (f->kind == NODE_IMPORT)
        {
            if (!is_module_visited(*visited, f->import_stmt.path))
            {
                mark_module_visited(visited, f->import_stmt.path);
                emit_protos_internal(ctx, f->import_stmt.module_root, visited, emitted, depth + 1);
            }
            f = f->next;
            continue;
        }

        // Split, each prototype goes to the header of its unit.
        if (f->kind == NODE_FUNCTION || f->kind == NODE_IMPL || f->kind == NODE_IMPL_TRAIT)
        {
            cg_use_prototypes(ctx, declaration_unit(ctx, f));
        }

        if (f->kind == NODE_FUNCTION)
        {
            if (function_c_name(f) && !f->func.body)
            {
                if (strncmp(function_c_name(f), "_z_", 3) == 0)
                {
                    f = f->next;
                    continue;
                }
                // The preamble's headers declare it already: another prototype could clash.
                if (is_preamble_c_function(ctx, function_c_name(f)))
                {
                    f = f->next;
                    continue;
                }
            }

            if (f->cfg_condition)
            {
                EMIT(ctx, "#if %s\n", f->cfg_condition);
            }
            if (function_c_name(f))
            {
                if (name_set_add(emitted, function_c_name(f), f->cfg_condition))
                {
                    if (ctx->config->use_cpp && f->func.is_extern)
                    {
                        EMIT(ctx, "extern \"C\" ");
                    }
                    prototype_span_begin(ctx, f, NULL);
                    emit_func_signature(ctx, f, NULL);
                    EMIT(ctx, ";\n");
                    prototype_span_end(ctx);
                }
            }
            if (f->cfg_condition)
            {
                EMIT(ctx, "#endif\n");
            }
        }
        else if (f->kind == NODE_IMPL)
        {
            // An impl of a template is emitted with each instance.
            if (impl_on_template(ctx, f))
            {
                f = f->next;
                continue;
            }
            if (f->cfg_condition)
            {
                EMIT(ctx, "#if %s\n", f->cfg_condition);
            }
            ASTNode *m = f->impl.methods;
            while (m)
            {
                if (m->func.generic_param_count > 0)
                {
                    m = m->next;
                    continue;
                }
                if (m->cfg_condition)
                {
                    EMIT(ctx, "#if %s\n", m->cfg_condition);
                }
                prototype_span_begin(ctx, m, function_c_name(m));
                emit_func_signature(ctx, m, function_c_name(m));
                EMIT(ctx, ";\n");
                prototype_span_end(ctx);
                if (m->cfg_condition)
                {
                    EMIT(ctx, "#endif\n");
                }
                m = m->next;
            }
            if (f->cfg_condition)
            {
                EMIT(ctx, "#endif\n");
            }
        }
        else if (f->kind == NODE_IMPL_TRAIT)
        {
            if (impl_on_template(ctx, f))
            {
                f = f->next;
                continue;
            }

            if (f->cfg_condition)
            {
                EMIT(ctx, "#if %s\n", f->cfg_condition);
            }
            ASTNode *m = f->impl_trait.methods;
            while (m)
            {
                if (m->func.generic_param_count > 0)
                {
                    m = m->next;
                    continue;
                }
                if (m->cfg_condition)
                {
                    EMIT(ctx, "#if %s\n", m->cfg_condition);
                }
                prototype_span_begin(ctx, m, NULL);
                emit_func_signature(ctx, m, NULL);
                EMIT(ctx, ";\n");
                prototype_span_end(ctx);
                if (m->cfg_condition)
                {
                    EMIT(ctx, "#endif\n");
                }
                m = m->next;
            }
            if (f->cfg_condition)
            {
                EMIT(ctx, "#endif\n");
            }
        }
        else if (f->kind == NODE_ROOT)
        {
            emit_protos_internal(ctx, f->root.children, visited, emitted, depth + 1);
        }
        f = f->next;
    }
}

void emit_protos(ParserContext *ctx, ASTNode *node, VisitedModules **visited)
{
    zmap_FileSet emitted = {0};
    if (visited)
    {
        emit_protos_internal(ctx, node, visited, &emitted, 0);
    }
    else
    {
        VisitedModules *local_visited = NULL;
        emit_protos_internal(ctx, node, &local_visited, &emitted, 0);
    }
    cg_use_header(ctx);
}

// Emit VTable instances for trait implementations.
void emit_impl_vtables(ParserContext *ctx)
{
    StructRef *ref = ctx->parsed_impls_list;
    struct
    {
        char *trait;
        char *strct;
    } *emitted = NULL;
    int count = 0;
    int capacity = 0;

    while (ref)
    {
        ASTNode *node = ref->node;
        if (node && node->kind == NODE_IMPL_TRAIT)
        {
            char *trait = node->impl_trait.trait_name;

            // Filter generic traits (VTables for them are not emitted): the trait the
            // typechecker resolved (impl_trait.trait).
            ASTNode *trait_def = node->impl_trait.trait;
            int is_generic_trait = trait_def && trait_def->trait.generic_param_count > 0;
            if (is_generic_trait)
            {
                ref = ref->next;
                continue;
            }

            char *strct = type_impl_name(node->impl_trait.target);

            if (impl_on_template(ctx, node))
            {
                ref = ref->next;
                continue;
            }

            // Check duplication
            int dup = 0;
            for (int i = 0; i < count; i++)
            {
                if (strcmp(emitted[i].trait, trait) == 0 && strcmp(emitted[i].strct, strct) == 0)
                {
                    dup = 1;
                    break;
                }
            }
            if (dup)
            {
                ref = ref->next;
                continue;
            }

            if (count >= capacity)
            {
                capacity = capacity ? capacity * 2 : 64;
                emitted = xrealloc(emitted, sizeof(*emitted) * (size_t)capacity);
            }

            emitted[count].trait = trait;
            emitted[count].strct = strct;
            count++;

            if (0 == strcmp(trait, "Copy") || 0 == strcmp(trait, "Eq") ||
                0 == strcmp(trait, "Drop") || 0 == strcmp(trait, "Clone") ||
                0 == strcmp(trait, "Iterable"))
            {
                // Marker trait or statically-dispatched trait, no runtime vtable needed
                ref = ref->next;
                continue;
            }

            // Split, its impl's unit defines it and the header declares it.
            if (cg_is_split(ctx))
            {
                cg_use_prototypes(ctx, declaration_unit(ctx, node));
                EMIT(ctx, "extern %s_VTable %s;\n", trait, mangle_vtable_symbol(strct, trait));
                cg_use_unit(ctx, declaration_unit(ctx, node));
            }
            // --reload: the vtable's storage is the host's, like a global's
            // (reload_global_type), and a constant copy holds this version's functions, which
            // the host copies into it on every reload. A trait object made by any version
            // then calls the newest code.
            char *vtable = mangle_vtable_symbol(strct, trait);
            int host_kept = ctx->config->reload_mode && !ctx->config->use_cpp;
            if (host_kept)
            {
                EMIT(ctx, "#ifdef ZC_RELOAD_OWN_GLOBALS\n");
            }
            for (int copy = 0; copy < (host_kept ? 2 : 1); copy++)
            {
                if (copy == 1)
                {
                    EMIT(ctx, "#else\nextern %s_VTable %s;\n#endif\n", trait, vtable);
                    EMIT(ctx, "static const %s_VTable _zc_mf_init_%s = {", trait, vtable);
                    ctx->cg.reload_vtables =
                        xrealloc(ctx->cg.reload_vtables,
                                 sizeof(char *) * (size_t)(ctx->cg.reload_vtable_count + 2));
                    ctx->cg.reload_vtables[ctx->cg.reload_vtable_count++] = xstrdup(trait);
                    ctx->cg.reload_vtables[ctx->cg.reload_vtable_count++] = xstrdup(vtable);
                }
                else
                {
                    EMIT(ctx, "%s_VTable %s = {", trait, vtable);
                }

                ASTNode *m = node->impl_trait.methods;
                while (m)
                {
                    const char *method = m->func.is_method ? m->func.name : NULL;
                    EMIT(ctx, ".%s = (__typeof__(((%s_VTable*)0)->%s))%s", method, trait, method,
                         function_c_name(m));
                    if (m->next)
                    {
                        EMIT(ctx, ", ");
                    }
                    m = m->next;
                }
                EMIT(ctx, "};\n");
            }
            cg_use_header(ctx);
        }
        ref = ref->next;
    }
}

// Emit test functions and runner. Returns number of tests emitted.
int emit_tests_and_runner(ParserContext *ctx, ASTNode *node)
{
    ASTNode *cur = node;
    int test_count = 0;
    cg_use_unit(ctx, program_unit(ctx));
    while (cur)
    {
        if (cur->kind == NODE_TEST)
        {
            if (cur->cfg_condition)
            {
                EMIT(ctx, "#if %s\n", cur->cfg_condition);
            }
            EMIT(ctx, "static int %s() {\n", test_c_name(ctx, cur));
            EMIT(ctx, "fprintf(stderr, \"  TEST: %%s ... \", \"%s\");\n", cur->test_stmt.name);
            EMIT(ctx, "int _zc_before = _zc_test_failures;\n");
            int saved = ctx->cg.defer_count;
            Type *saved_ret = ctx->cg.current_func_ret_type_info;
            ctx->cg.current_func_ret_type_info = type_new(TYPE_VOID);
            codegen_walker(ctx, cur->test_stmt.body);
            ctx->cg.current_func_ret_type_info = saved_ret;
            // Run defers
            emit_defers_down_to(ctx, saved);
            ctx->cg.defer_count = saved;
            EMIT(ctx, "if (_zc_before == _zc_test_failures) { fprintf(stderr, \"OK\\n\"); } "
                      "else { fprintf(stderr, \"FAIL\\n\"); }\n");
            EMIT(ctx, "return _zc_test_failures - _zc_before;\n");
            EMIT(ctx, "}\n");
            if (cur->cfg_condition)
            {
                EMIT(ctx, "#endif\n");
            }
            test_count++;
        }
        cur = cur->next;
    }
    if (test_count > 0)
    {
        EMIT(ctx, "\nint _z_run_tests() {\n");
        emitter_indent(&ctx->cg.emitter);
        EMIT(ctx, "int _zc_total = 0;\n");
        EMIT(ctx, "_zc_in_test = 1;\n");
        cur = node;
        while (cur)
        {
            if (cur->kind == NODE_TEST)
            {
                if (cur->cfg_condition)
                {
                    EMIT(ctx, "#if %s\n", cur->cfg_condition);
                }
                EMIT(ctx, "_zc_total += %s();\n", test_c_name(ctx, cur));
                if (cur->cfg_condition)
                {
                    EMIT(ctx, "#endif\n");
                }
            }
            cur = cur->next;
        }
        EMIT(ctx, "_zc_in_test = 0;\n");
        EMIT(ctx, "fprintf(stderr, \"\\n%%d test(s) failed\\n\", _zc_total);\n");
        EMIT(ctx, "return _zc_total;\n");
        emitter_dedent(&ctx->cg.emitter);
        EMIT(ctx, "}\n\n");
    }
    cg_use_header(ctx);
    return test_count;
}

// Emit type definitions-
void print_type_defs(ParserContext *ctx, ASTNode *nodes)
{
    if (!ctx->config->is_freestanding && !ctx->config->misra_mode)
    {
        EMIT(ctx, "typedef char* string;\n");

        EMIT(ctx, "typedef struct { void **data; int len; int cap; } Vec;\n");
        EMIT(ctx, "#define Vec_new() (Vec){.data=0, .len=0, .cap=0}\n");

        if (ctx->config->use_cpp)
        {
            EMIT(ctx, "static __attribute__((unused)) void _z_vec_push(Vec *v, void *item) { "
                      "if(v->len >= v->cap) { v->cap "
                      "= v->cap?v->cap*2:8; v->data = static_cast<void**>(realloc(v->data, "
                      "(size_t)v->cap "
                      "* sizeof(void*))); } v->data[v->len++] = item; }\n");
            EMIT(ctx,
                 "static inline __attribute__((unused)) Vec _z_make_vec(int count, ...) { Vec v = "
                 "{0}; v.cap = (count > 8 ? "
                 "count : 8); v.data = static_cast<void**>(malloc((size_t)v.cap * sizeof(void*))); "
                 "v.len = "
                 "0; va_list args; va_start(args, count); for(int i=0; i<count; i++) { "
                 "v.data[v.len++] = va_arg(args, void*); } va_end(args); return v; }\n");
        }
        else
        {
            EMIT(ctx, "static __attribute__((unused)) void _z_vec_push(Vec *v, void *item) { "
                      "if(v->len >= v->cap) { v->cap "
                      "= v->cap?v->cap*2:8; v->data = z_realloc(v->data, (size_t)v->cap * "
                      "sizeof(void*)); "
                      "} v->data[v->len++] = item; }\n");
            EMIT(ctx,
                 "static inline __attribute__((unused)) Vec _z_make_vec(int count, ...) { Vec "
                 "v = {0}; v.cap = (count "
                 "> 8 ? count : 8); v.data = z_malloc((size_t)v.cap * sizeof(void*)); v.len = 0; "
                 "va_list args; va_start(args, count); for(int i=0; i<count; i++) { "
                 "v.data[v.len++] = va_arg(args, void*); } va_end(args); return v; }\n");
        }
        EMIT(ctx, "#define Vec_push(v, i) _z_vec_push(&(v), (void*)(uintptr_t)(i))\n");
        // Each a[i] calls _z_check_bounds where it is written, so the macro gives
        // __FILE__ and __LINE__ of that Zen C line (from the #line directives).
        EMIT(ctx, "static inline long _z_check_bounds_at(long index, long limit, const char *file, "
                  "int line) { if(index < 0 || index >= limit) { fprintf(stderr, \"%%s:%%d: Index "
                  "out of bounds: %%ld (limit %%ld)\\n\", file, line, index, limit); exit(1); } "
                  "return index; }\n"
                  "#define _z_check_bounds(index, limit) _z_check_bounds_at((index), (limit), "
                  "__FILE__, __LINE__)\n");
    }
    else
    {
        EMIT(ctx, "static inline long _z_check_bounds(long index, long limit) { if((index < 0) || "
                  "(index >= limit)) { __builtin_trap(); } return index; }\n");
    }

    ASTNode *local = nodes;
    while (local)
    {
        if (local->kind == NODE_STRUCT && !local->strct.is_template)
        {
            if (local->type_info && local->type_info->kind == TYPE_VECTOR)
            {
                // For vectors, we emit a custom typedef in emit_struct_defs.
                // Standard 'typedef struct Name Name' would conflict.
            }
            else if (declared_type_c_name(local) && !local->strct.crepr_c_type)
            {
                const char *final_name =
                    local->link_name ? local->link_name : declared_type_c_name(local);
                const char *keyword = local->strct.is_union ? "union" : "struct";
                EMIT(ctx, "typedef %s %s %s;\n", keyword, final_name, final_name);
            }
        }
        if (local->kind == NODE_ENUM && !local->enm.is_template && declared_type_c_name(local))
        {
            const char *final_name =
                local->link_name ? local->link_name : declared_type_c_name(local);

            // Only forward-declare as struct if it's an ADT-style enum (has payloads)
            int has_payload = 0;
            ASTNode *v = local->enm.variants;
            while (v)
            {
                if (v->variant.payload)
                {
                    has_payload = 1;
                    break;
                }
                v = v->next;
            }

            if (has_payload)
            {
                EMIT(ctx, "typedef struct %s %s;\n", final_name, final_name);
            }
            else
            {
                emit_simple_enum(ctx, local);
            }
        }

        local = local->next;
    }
    EMIT(ctx, "\n");

    // Tuple structs (`Tuple__...`) are part of the topologically sorted list:
    // their forward typedef comes from the loop above and their body from
    // emit_struct_defs, after the types they contain.

    // End of type definitions
}
