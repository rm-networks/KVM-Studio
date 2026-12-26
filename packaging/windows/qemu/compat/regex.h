/* The three functions of POSIX that libtpms uses, over those of GLib. */
#ifndef COMPAT_REGEX_H
#define COMPAT_REGEX_H
#include <glib.h>

#define REG_EXTENDED 1
#define REG_NOSUB 2
#define REG_NOMATCH 1

typedef struct { GRegex *compiled; } regex_t;
typedef struct { int rm_so, rm_eo; } regmatch_t;

static inline int regcomp(regex_t *r, const char *pattern, int flags)
{
    (void)flags;
    r->compiled = g_regex_new(pattern, G_REGEX_DOTALL | G_REGEX_RAW |
                              G_REGEX_DOLLAR_ENDONLY, 0, NULL);
    return r->compiled ? 0 : 2;
}

static inline int regexec(const regex_t *r, const char *text, size_t count,
                          regmatch_t *match, int flags)
{
    GMatchInfo *info = NULL;
    gboolean found = g_regex_match(r->compiled, text, 0, &info);
    size_t i;

    (void)flags;
    for (i = 0; found && i < count; i++) {
        match[i].rm_so = match[i].rm_eo = -1;
        g_match_info_fetch_pos(info, i, &match[i].rm_so, &match[i].rm_eo);
    }
    g_match_info_free(info);
    return found ? 0 : REG_NOMATCH;
}

static inline void regfree(regex_t *r)
{
    g_regex_unref(r->compiled);
}
#endif
