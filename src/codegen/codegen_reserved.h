// SPDX-License-Identifier: MIT
#ifndef ZC_CODEGEN_RESERVED_H
#define ZC_CODEGEN_RESERVED_H

#include "../parser/parser.h"

/**
 * @file codegen_reserved.h
 * @brief The C of a struct with reserved room (`@reserve_for_reload(N)`, with --reload): its
 *        fields, then N bytes that a later version's added fields go in, so that it keeps its
 *        size and its fields their places. `--layout` tells where the running version has them.
 */

/** @brief How the C of one struct with reserved room lays it out. */
typedef struct ReservedPlan ReservedPlan;

/**
 * @brief The plan for the struct `node`, whose C name is `c_name`, or NULL when it has no
 *        reserved room here: no attribute, no --reload, or C++ output.
 */
ReservedPlan *reserved_plan(ParserContext *ctx, ASTNode *node, const char *c_name);

/**
 * @brief Writes what goes before the struct: when it has fields in its room, a struct of those
 *        alone, from which the C compiler works out how much of the room they take.
 */
void emit_reserved_measure(ParserContext *ctx, const ReservedPlan *plan);

/** @brief Writes the struct's members, in memory order: fields, gaps and the room. */
void emit_reserved_members(ParserContext *ctx, const ReservedPlan *plan);

/** @brief Writes the struct's entry in the manifest's table of rooms (ZcMfRoom). */
void emit_reserved_room(ParserContext *ctx, const ReservedPlan *plan);

#endif
