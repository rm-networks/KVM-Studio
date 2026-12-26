/* What libtpms takes for granted and the C library of Windows does not have. */
#ifndef COMPAT_H
#define COMPAT_H
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#define __USE_MINGW_ANSI_STDIO 1
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <io.h>

#define index(text, c) strchr(text, c)
#define strndup compat_strndup

static inline __attribute__((unused)) char *compat_strndup(const char *text, size_t most)
{
    size_t size = strnlen(text, most);
    char *copy = malloc(size + 1);

    if (copy) {
        memcpy(copy, text, size);
        copy[size] = 0;
    }
    return copy;
}

static inline __attribute__((unused)) int vdprintf(int fd, const char *format, va_list args)
{
    char text[1024];
    int size = vsnprintf(text, sizeof(text), format, args);

    if (size >= (int)sizeof(text)) {
        size = sizeof(text) - 1;
    }
    return size > 0 ? _write(fd, text, size) : size;
}

static inline __attribute__((unused)) int dprintf(int fd, const char *format, ...)
{
    va_list args;
    int size;

    va_start(args, format);
    size = vdprintf(fd, format, args);
    va_end(args);
    return size;
}
#endif
