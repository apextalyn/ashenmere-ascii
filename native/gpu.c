// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later
// Private D3D11 compute device. Calls on one handle are serialized by the owner.
#define COBJMACROS
#define INITGUID
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <dxgi1_6.h>
#include <d3d11_3.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "shaders.h"

#define CHECK(call) do { HRESULT hr_ = (call); if (FAILED(hr_)) return hr_; } while (0)
#define RELEASE(p) do { if (p) (p)->lpVtbl->Release(p); } while (0)
#define RESOURCE(b) ((ID3D11Resource *)(b)->buffer)
#define READ D3D11_BIND_SHADER_RESOURCE
#define WRITE D3D11_BIND_UNORDERED_ACCESS

// Borrowed only for gpu_render. ID 255 suppresses a cell, retaining its straight
// RGB for unscaled transparent output. A null LUT triplet selects transparency.
typedef struct {
    uint32_t cols, rows, cw, ch, dw, dh, glyphs, background;
    const uint32_t *cells; // glyph | (R << 8) | (G << 16) | (B << 24)
    const uint8_t *masks;
    const uint8_t *blend[3];
    const int32_t *fx, *fy;
    uint32_t nx, ny;
} GpuFrame;

typedef struct {
    ID3D11Buffer *buffer;
    ID3D11ShaderResourceView *srv;
    ID3D11UnorderedAccessView *uav;
    void *snapshot;
    UINT bytes;
} Buffer;

typedef struct {
    HMODULE dxgi, d3d;
    ID3D11Device *device;
    ID3D11DeviceContext3 *ctx;
    HANDLE complete;
    ID3D11ComputeShader *raster, *horizontal, *vertical, *rgb24;
    Buffer grid, cells, masks, blend[3], fx, fy, work[2], staging;
} Gpu;

static void clear(Buffer *b)
{
    RELEASE(b->uav);
    RELEASE(b->srv);
    RELEASE(b->buffer);
    free(b->snapshot);
    *b = (Buffer){0};
}

void gpu_close(void *handle)
{
    Gpu *g = handle;
    if (!g) return;
    if (g->ctx) ID3D11DeviceContext3_ClearState(g->ctx);
    clear(&g->grid);
    clear(&g->cells);
    clear(&g->masks);
    for (int i = 0; i < 3; ++i) clear(&g->blend[i]);
    clear(&g->fx);
    clear(&g->fy);
    clear(&g->work[0]);
    clear(&g->work[1]);
    clear(&g->staging);
    RELEASE(g->rgb24);
    RELEASE(g->vertical);
    RELEASE(g->horizontal);
    RELEASE(g->raster);
    RELEASE(g->ctx);
    RELEASE(g->device);
    if (g->complete) CloseHandle(g->complete);
    if (g->d3d) FreeLibrary(g->d3d);
    if (g->dxgi) FreeLibrary(g->dxgi);
    free(g);
}

static HRESULT adapter_device(Gpu *g, IDXGIFactory1 *factory, PFN_D3D11_CREATE_DEVICE create,
                              char *name, size_t cap)
{
    IDXGIFactory6 *preferred = NULL;
    IDXGIFactory1_QueryInterface(factory, &IID_IDXGIFactory6, (void **)&preferred);
    const D3D_FEATURE_LEVEL level = D3D_FEATURE_LEVEL_11_0;
    HRESULT result = DXGI_ERROR_UNSUPPORTED;
    for (UINT i = 0; ; ++i) {
        IDXGIAdapter1 *a = NULL;
        HRESULT hr = preferred ?
            IDXGIFactory6_EnumAdapterByGpuPreference(preferred, i,
                DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE, &IID_IDXGIAdapter1, (void **)&a) :
            IDXGIFactory1_EnumAdapters1(factory, i, &a);
        if (FAILED(hr)) break;
        DXGI_ADAPTER_DESC1 desc;
        if (SUCCEEDED(IDXGIAdapter1_GetDesc1(a, &desc)) &&
            !(desc.Flags & (DXGI_ADAPTER_FLAG_SOFTWARE | DXGI_ADAPTER_FLAG_REMOTE))) {
            ID3D11DeviceContext *ctx = NULL;
            result = create((IDXGIAdapter *)a, D3D_DRIVER_TYPE_UNKNOWN, NULL, 0,
                            &level, 1, D3D11_SDK_VERSION, &g->device, NULL, &ctx);
            if (SUCCEEDED(result)) {
                result = ID3D11DeviceContext_QueryInterface(ctx, &IID_ID3D11DeviceContext3,
                                                          (void **)&g->ctx);
                ID3D11DeviceContext_Release(ctx);
                if (FAILED(result)) {
                    ID3D11Device_Release(g->device);
                    g->device = NULL;
                } else if (name && cap) {
                    char utf8[512] = {0};
                    WideCharToMultiByte(CP_UTF8, 0, desc.Description, -1,
                                        utf8, sizeof(utf8), NULL, NULL);
                    snprintf(name, cap, "%s", utf8);
                }
            }
        }
        IDXGIAdapter1_Release(a);
        if (SUCCEEDED(result)) break;
    }
    RELEASE(preferred);
    return result;
}

static HRESULT initialize(Gpu *g, char *name, size_t cap)
{
    g->dxgi = LoadLibraryExW(L"dxgi.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
    g->d3d = LoadLibraryExW(L"d3d11.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!g->dxgi || !g->d3d) return HRESULT_FROM_WIN32(ERROR_MOD_NOT_FOUND);
    __typeof__(&CreateDXGIFactory1) factory_fn = (void *)GetProcAddress(g->dxgi, "CreateDXGIFactory1");
    PFN_D3D11_CREATE_DEVICE create = (void *)GetProcAddress(g->d3d, "D3D11CreateDevice");
    if (!factory_fn || !create) return HRESULT_FROM_WIN32(ERROR_PROC_NOT_FOUND);

    IDXGIFactory1 *factory = NULL;
    CHECK(factory_fn(&IID_IDXGIFactory1, (void **)&factory));
    HRESULT hr = adapter_device(g, factory, create, name, cap);
    IDXGIFactory1_Release(factory);
    if (FAILED(hr)) return hr;

    g->complete = CreateEventW(NULL, FALSE, FALSE, NULL);
    if (!g->complete) return HRESULT_FROM_WIN32(GetLastError());
#define SHADER(pass) CHECK(ID3D11Device_CreateComputeShader( \
    g->device, cs_##pass, sizeof(cs_##pass), NULL, &g->pass))
    SHADER(raster);
    SHADER(horizontal);
    SHADER(vertical);
    SHADER(rgb24);
#undef SHADER
    return S_OK;
}

void *gpu_open(char *adapter, size_t adapter_cap, char *error, size_t cap)
{
    Gpu *g = calloc(1, sizeof(*g));
    HRESULT hr = g ? initialize(g, adapter, adapter_cap) : E_OUTOFMEMORY;
    if (FAILED(hr)) {
        if (error && cap) snprintf(error, cap, "D3D11 hardware unavailable (0x%08lx).",
                                   (unsigned long)hr);
        gpu_close(g);
        return NULL;
    }
    return g;
}

// The format and bind flags of each slot are fixed. Reuse resources at steady
// state and grow scratch buffers only when a larger surface is needed.
static HRESULT storage(Gpu *g, Buffer *b, UINT bytes, DXGI_FORMAT fmt, UINT flags)
{
    if (b->bytes == bytes || (b->bytes > bytes && (!flags || (flags & WRITE)))) return S_OK;
    clear(b);
    D3D11_BUFFER_DESC desc = {
        .ByteWidth = bytes,
        .Usage = flags ? D3D11_USAGE_DEFAULT : D3D11_USAGE_STAGING,
        .BindFlags = flags,
        .CPUAccessFlags = flags ? 0 : D3D11_CPU_ACCESS_READ,
    };
    CHECK(ID3D11Device_CreateBuffer(g->device, &desc, NULL, &b->buffer));
    if (flags & READ) {
        D3D11_SHADER_RESOURCE_VIEW_DESC view = {
            .Format = fmt,
            .ViewDimension = D3D11_SRV_DIMENSION_BUFFER,
            .Buffer.NumElements = fmt == DXGI_FORMAT_R8_UINT ? bytes : bytes / 4,
        };
        CHECK(ID3D11Device_CreateShaderResourceView(g->device, RESOURCE(b), &view, &b->srv));
    }
    if (flags & WRITE) {
        D3D11_UNORDERED_ACCESS_VIEW_DESC view = {
            .Format = fmt,
            .ViewDimension = D3D11_UAV_DIMENSION_BUFFER,
            .Buffer.NumElements = bytes / 4,
        };
        CHECK(ID3D11Device_CreateUnorderedAccessView(g->device, RESOURCE(b), &view, &b->uav));
    }
    b->bytes = bytes;
    return S_OK;
}

static HRESULT upload(Gpu *g, Buffer *b, const void *data, UINT bytes, DXGI_FORMAT fmt)
{
    CHECK(storage(g, b, bytes, fmt, fmt == DXGI_FORMAT_UNKNOWN ? D3D11_BIND_CONSTANT_BUFFER : READ));
    if (b != &g->cells && b != &g->grid) {
        if (b->snapshot && !memcmp(data, b->snapshot, bytes)) return S_OK;
        if (!b->snapshot) b->snapshot = malloc(bytes);
        if (!b->snapshot) return E_OUTOFMEMORY;
        memcpy(b->snapshot, data, bytes);
    }
    ID3D11DeviceContext3_UpdateSubresource(g->ctx, RESOURCE(b), 0, NULL, data, 0, 0);
    return S_OK;
}

// Each filter header addresses one in-bounds run of pixels and its Q22 taps.
static int axis_ok(const int32_t *p, UINT n, UINT src, UINT dst)
{
    if (src == dst) return !n;
    if (!p || dst > src || n < 3 * dst || n > 6 * src + 6 * dst) return 0;
    for (UINT i = 0; i < dst; ++i, p += 3) {
        UINT first = p[0], count = p[1], offset = p[2];
        if (!count || first >= src || count > src - first ||
            offset < 3 * dst || offset >= n || count > n - offset) return 0;
    }
    return 1;
}

static HRESULT prepare(Gpu *g, const GpuFrame *f)
{
    if (!f->cells || !f->masks || !f->cols || !f->rows || !f->cw || !f->ch ||
        f->cols > 400 || f->rows > 12500 || f->cw > 4096 || f->ch > 4096 ||
        f->cols * f->rows > 250000 || !f->glyphs || f->glyphs > 128 ||
        !f->dw || !f->dh || f->dw > 4096 || f->dh > 4096 ||
        f->dw * f->dh > 8847360) return E_INVALIDARG;
    UINT w = f->cw * f->cols, h = f->ch * f->rows;
    if ((uint64_t)w * h > 12000000 || (uint64_t)f->glyphs * f->cw * f->ch > (1u << 27) ||
        !axis_ok(f->fx, f->nx, w, f->dw) || !axis_ok(f->fy, f->ny, h, f->dh)) return E_INVALIDARG;

    UINT transparent = !f->blend[0];
    const uint32_t grid[8] = {f->cols, f->rows, f->cw, f->ch, f->dw, f->dh,
                              f->background, transparent};
    CHECK(upload(g, &g->grid, grid, sizeof(grid), DXGI_FORMAT_UNKNOWN));
    CHECK(upload(g, &g->cells, f->cells, 4 * f->cols * f->rows, DXGI_FORMAT_R32_UINT));
    CHECK(upload(g, &g->masks, f->masks, f->glyphs * f->cw * f->ch, DXGI_FORMAT_R8_UINT));
    for (int i = 0; i < 3; ++i) {
        if ((f->blend[i] == NULL) != transparent) return E_INVALIDARG;
        if (!transparent) CHECK(upload(g, &g->blend[i], f->blend[i], 65536, DXGI_FORMAT_R8_UINT));
    }
    if (f->nx) CHECK(upload(g, &g->fx, f->fx, 4 * f->nx, DXGI_FORMAT_R32_SINT));
    if (f->ny) CHECK(upload(g, &g->fy, f->fy, 4 * f->ny, DXGI_FORMAT_R32_SINT));
    CHECK(storage(g, &g->work[0], 4 * w * h, DXGI_FORMAT_R32_UINT, READ | WRITE));
    if (f->nx || f->ny || !transparent)
        CHECK(storage(g, &g->work[1], 4 * f->dw * h, DXGI_FORMAT_R32_UINT, READ | WRITE));
    UINT bytes = (3 + transparent) * f->dw * f->dh;
    return storage(g, &g->staging, (bytes + 3) & ~3u, DXGI_FORMAT_UNKNOWN, 0);
}

static void dispatch(Gpu *g, ID3D11ComputeShader *shader, Buffer *in, Buffer *out,
                     Buffer *filter, UINT x, UINT y)
{
    ID3D11DeviceContext3 *ctx = g->ctx;
    ID3D11ShaderResourceView *views[] = {
        in->srv, g->masks.srv, g->blend[0].srv, g->blend[1].srv, g->blend[2].srv,
        filter ? filter->srv : NULL,
    };
    ID3D11UnorderedAccessView *none = NULL;
    ID3D11DeviceContext3_CSSetShader(ctx, shader, NULL, 0);
    ID3D11DeviceContext3_CSSetShaderResources(ctx, 0, 6, views);
    ID3D11DeviceContext3_CSSetUnorderedAccessViews(ctx, 0, 1, &out->uav, NULL);
    ID3D11DeviceContext3_Dispatch(ctx, x, y, 1);
    ID3D11DeviceContext3_CSSetUnorderedAccessViews(ctx, 0, 1, &none, NULL);
}

static HRESULT render(Gpu *g, const GpuFrame *f, uint8_t *dest)
{
    CHECK(prepare(g, f));
    UINT w = f->cw * f->cols, h = f->ch * f->rows, n = f->dw * f->dh;
    ID3D11DeviceContext3 *ctx = g->ctx;
    ID3D11DeviceContext3_CSSetConstantBuffers(ctx, 0, 1, &g->grid.buffer);
    Buffer *work = g->work;
    unsigned i = 0;
    dispatch(g, g->raster, &g->cells, work, NULL, (w + 31) / 32, (h + 7) / 8);
    if (f->nx) {
        dispatch(g, g->horizontal, work, work + 1, &g->fx, (f->dw + 31) / 32, (h + 7) / 8);
        i = 1;
    }
    if (f->ny) {
        dispatch(g, g->vertical, &work[i], &work[i ^ 1], &g->fy,
                 (f->dw + 31) / 32, (f->dh + 7) / 8);
        i ^= 1;
    }
    UINT bytes = 4 * n;
    if (f->blend[0]) {
        dispatch(g, g->rgb24, &work[i], &work[i ^ 1], NULL, (n + 1023) / 1024, 1);
        i ^= 1;
        bytes = 3 * n;
    }

    // One contiguous staging copy. Flush1 signals an auto-reset event, so the
    // worker neither spins on the driver nor waits indefinitely for readback.
    D3D11_BOX box = {0, 0, 0, (bytes + 3) & ~3u, 1, 1};
    ID3D11DeviceContext3_CopySubresourceRegion(ctx, RESOURCE(&g->staging), 0, 0, 0, 0,
                                               RESOURCE(&work[i]), 0, &box);
    ULONGLONG start = GetTickCount64();
    ID3D11DeviceContext3_Flush1(ctx, D3D11_CONTEXT_TYPE_ALL, g->complete);
    DWORD wait = WaitForSingleObject(g->complete, 1500);
    if (wait != WAIT_OBJECT_0)
        return HRESULT_FROM_WIN32(wait == WAIT_TIMEOUT ? ERROR_TIMEOUT : GetLastError());
    D3D11_MAPPED_SUBRESOURCE mapped;
    // Some drivers return STILL_DRAWING on the first nonblocking Map even
    // after the event. Give the staging transfer the remaining time budget.
    for (unsigned attempt = 0; ; ++attempt) {
        HRESULT hr = ID3D11DeviceContext3_Map(ctx, RESOURCE(&g->staging), 0, D3D11_MAP_READ,
                                             D3D11_MAP_FLAG_DO_NOT_WAIT, &mapped);
        if (SUCCEEDED(hr)) break;
        if (hr != DXGI_ERROR_WAS_STILL_DRAWING) return hr;
        if (GetTickCount64() - start >= 1500) return HRESULT_FROM_WIN32(ERROR_TIMEOUT);
        Sleep(attempt < 32 ? 0 : 1);
    }
    memcpy(dest, mapped.pData, bytes);
    ID3D11DeviceContext3_Unmap(ctx, RESOURCE(&g->staging), 0);
    return S_OK;
}

int gpu_render(void *handle, const GpuFrame *f, uint8_t *out, char *error, size_t cap)
{
    Gpu *g = handle;
    HRESULT hr = g && f && out ? render(g, f, out) : E_INVALIDARG;
    if (g) {
        HRESULT removed = ID3D11Device_GetDeviceRemovedReason(g->device);
        if (FAILED(removed)) hr = removed;
    }
    if (SUCCEEDED(hr)) return 1;
    if (error && cap) snprintf(error, cap, "D3D11 rendering failed (0x%08lx).", (unsigned long)hr);
    return 0;
}
