// SPDX-License-Identifier: MIT
#include "../parser/parser.h"
#include "../codegen/codegen.h"
#include "../utils/emitter.h"
#include "../ast/ast.h"
#include "../utils/format_expr.h"

// What `emit` writes for `node`, as a string.
static char *format_as_c(struct ParserContext *ctx, struct ASTNode *node,
                         void (*emit)(struct ParserContext *, struct ASTNode *))
{
    if (!ctx || !node)
    {
        return NULL;
    }

    if (!emitter_push_buffer(&ctx->cg.emitter))
    {
        return NULL;
    }
    emit(ctx, node);
    char *result = emitter_take_string(&ctx->cg.emitter);
    emitter_pop(&ctx->cg.emitter);
    // Copy to arena so callers don't need system heap management
    char *arena_copy = result ? xstrdup(result) : NULL;
    zfree(result);
    return arena_copy;
}

char *format_expression_as_c(struct ParserContext *ctx, struct ASTNode *node)
{
    return format_as_c(ctx, node, codegen_expression);
}

char *format_initializer_as_c(struct ParserContext *ctx, struct ASTNode *node)
{
    return format_as_c(ctx, node, emit_initializer);
}
