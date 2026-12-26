// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later
// Build-only DXBC compiler. The portable editor never loads a shader compiler.
#define COBJMACROS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <d3dcompiler.h>
#include <stdio.h>

static int emit(FILE *out, __typeof__(&D3DCompileFromFile) compile,
                const wchar_t *path, const char *entry)
{
    ID3DBlob *code = NULL, *diagnostic = NULL;
    UINT flags = D3DCOMPILE_ENABLE_STRICTNESS | D3DCOMPILE_OPTIMIZATION_LEVEL3 |
                 D3DCOMPILE_WARNINGS_ARE_ERRORS;
    HRESULT hr = compile(path, NULL, NULL, entry, "cs_5_0", flags, 0, &code, &diagnostic);
    if (diagnostic) {
        fwrite(ID3D10Blob_GetBufferPointer(diagnostic), 1,
               ID3D10Blob_GetBufferSize(diagnostic), stderr);
        ID3D10Blob_Release(diagnostic);
    }
    if (FAILED(hr)) {
        fprintf(stderr, "Could not compile %s (0x%08lx).\n", entry, (unsigned long)hr);
        return 0;
    }
    const unsigned char *data = ID3D10Blob_GetBufferPointer(code);
    fprintf(out, "static const unsigned char cs_%s[] = {", entry);
    for (size_t i = 0; i < ID3D10Blob_GetBufferSize(code); ++i) {
        if (i % 16 == 0) fputc('\n', out);
        fprintf(out, "0x%02x,", data[i]);
    }
    fputs("\n};\n", out);
    ID3D10Blob_Release(code);
    return !ferror(out);
}

int wmain(int argc, wchar_t **argv)
{
    if (argc != 3) {
        fputs("Usage: shader.exe SOURCE.hlsl OUTPUT.h\n", stderr);
        return 1;
    }
    HMODULE dll = LoadLibraryExW(L"d3dcompiler_47.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
    __typeof__(&D3DCompileFromFile) compile =
        dll ? (void *)GetProcAddress(dll, "D3DCompileFromFile") : NULL;
    if (!compile) {
        fputs("System d3dcompiler_47.dll is required at build time.\n", stderr);
        return 1;
    }
    FILE *out = _wfopen(argv[2], L"wb");
    if (!out) {
        perror("Could not write shader header");
        return 1;
    }
    int ok = emit(out, compile, argv[1], "raster") &&
             emit(out, compile, argv[1], "horizontal") &&
             emit(out, compile, argv[1], "vertical") &&
             emit(out, compile, argv[1], "rgb24");
    FreeLibrary(dll);
    return fclose(out) || !ok;
}
