/*
 * What Windows shows as the application: its name, its icon and its version, where
 * python.exe would say "Python". It loads the Python beside it and hands it the same
 * command line, so it takes the arguments python.exe takes.
 */
#include <windows.h>
#include <stdlib.h>
#include "names.h"

typedef int (*Main)(int, wchar_t **);

static int run(void)
{
    wchar_t path[32768];
    DWORD length = GetModuleFileNameW(NULL, path, ARRAYSIZE(path));
    HMODULE python = NULL;
    Main start = NULL;

    while (length > 0 && path[length - 1] != L'\\')
        length--;
    if (length + ARRAYSIZE(PYTHON_DLL) <= ARRAYSIZE(path)) {
        wcscpy(path + length, PYTHON_DLL);
        /* By its whole path: a library of that name found elsewhere is not it. */
        python = LoadLibraryExW(path, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
    }
    if (python != NULL)
        start = (Main)(void *)GetProcAddress(python, "Py_Main");
    if (start == NULL) {
        MessageBoxW(NULL, PYTHON_DLL L" is missing: install the application again.", APP_NAME,
                    MB_ICONERROR | MB_OK);
        return 1;
    }
    return start(__argc, __wargv);
}

#ifdef CONSOLE
int wmain(void)
{
    return run();
}
#else
int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR command, int show)
{
    (void)instance, (void)previous, (void)command, (void)show;
    return run();
}
#endif
