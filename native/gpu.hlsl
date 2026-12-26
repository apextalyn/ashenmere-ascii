// SPDX-FileCopyrightText: 2026 apextalyn
// SPDX-License-Identifier: GPL-3.0-or-later

// All passes use exact byte samples. No normalized textures, native samplers
// or hardware color conversion intervene between the CPU LUT and the file.
cbuffer Grid : register(b0)
{
    uint columns, rows, cell_width, cell_height;
    uint output_width, output_height, background, transparent;
};

Buffer<uint> source : register(t0); // packed cells, then packed RGBA pixels
Buffer<uint> masks : register(t1);
Buffer<uint> red : register(t2);
Buffer<uint> green : register(t3);
Buffer<uint> blue : register(t4);
Buffer<int> filters : register(t5);
RWBuffer<uint> target : register(u0);

uint4 unpack(uint pixel)
{
    return (pixel >> uint4(0, 8, 16, 24)) & 255;
}

uint pack(uint4 color)
{
    return color.r | (color.g << 8) | (color.b << 16) | (color.a << 24);
}

[numthreads(32, 8, 1)]
void raster(uint3 pos : SV_DispatchThreadID)
{
    uint width = columns * cell_width, height = rows * cell_height;
    if (pos.x >= width || pos.y >= height) return;
    uint cell = source[pos.y / cell_height * columns + pos.x / cell_width];
    uint glyph = cell & 255;
    uint3 ink = unpack(cell).gba;
    uint index = pos.y * width + pos.x;
    uint alpha = 0;
    if (glyph != 255) {
        uint tile_row = glyph * cell_height + pos.y % cell_height;
        alpha = masks[tile_row * cell_width + pos.x % cell_width];
    }
    if (transparent) {
        // Preserve the straight RGB of fully transparent pixels at native size.
        if (width != output_width || height != output_height)
            ink = (ink * alpha + 127) / 255;
        target[index] = pack(uint4(ink, alpha));
    } else {
        uint3 offset = (ink << 8) + alpha;
        target[index] = glyph == 255 ? background :
            (red[offset.r] | (green[offset.g] << 8) | (blue[offset.b] << 16));
    }
}

// Q22 Lanczos-3, including the CPU's half-up rounding and clamp after EACH axis.
// Each output coordinate has a (first sample, tap count, weight offset) header.
uint filter_pixel(uint coord, uint start, uint step, bool last_axis)
{
    uint sample_index = start + (uint)filters[3 * coord] * step;
    uint count = (uint)filters[3 * coord + 1];
    uint offset = (uint)filters[3 * coord + 2];
    int4 sum = 1 << 21;
    [loop] for (uint i = 0; i < count; ++i) {
        sum += int4(unpack(source[sample_index])) * filters[offset + i];
        sample_index += step;
    }
    uint4 color = (uint4)clamp(sum >> 22, 0, 255);
    if (last_axis && transparent && color.a != 0)
        color.rgb = min(color.rgb * 255 / color.a, 255u);
    return pack(color);
}

[numthreads(32, 8, 1)]
void horizontal(uint3 pos : SV_DispatchThreadID)
{
    uint height = rows * cell_height;
    if (pos.x >= output_width || pos.y >= height) return;
    target[pos.y * output_width + pos.x] =
        filter_pixel(pos.x, pos.y * columns * cell_width, 1, output_height == height);
}

[numthreads(32, 8, 1)]
void vertical(uint3 pos : SV_DispatchThreadID)
{
    if (pos.x >= output_width || pos.y >= output_height) return;
    target[pos.y * output_width + pos.x] = filter_pixel(pos.y, pos.x, output_width, true);
}

// One thread packs four pixels to three little-endian words, crossing row
// boundaries deliberately. Only the very last word may have padding.
[numthreads(256, 1, 1)]
void rgb24(uint3 pos : SV_DispatchThreadID)
{
    uint i = pos.x * 4, j = pos.x * 3;
    uint count = output_width * output_height;
    if (i >= count) return;
    uint a = source[i] & 0x00ffffff;
    uint b = i + 1 < count ? source[i + 1] & 0x00ffffff : 0;
    uint c = i + 2 < count ? source[i + 2] & 0x00ffffff : 0;
    uint d = i + 3 < count ? source[i + 3] & 0x00ffffff : 0;
    target[j] = a | (b << 24);
    if (i + 1 < count) target[j + 1] = (b >> 8) | (c << 16);
    if (i + 2 < count) target[j + 2] = (c >> 16) | (d << 8);
}
