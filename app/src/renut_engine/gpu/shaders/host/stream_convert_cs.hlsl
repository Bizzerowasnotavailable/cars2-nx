// Builds a host vertex stream on the GPU from a memexport window, so a draw
// can read what an earlier draw exported without the CPU waiting for it (see
// ConvertExportedStreamsLocked in draw.cpp). Writes what ConvertVertices
// (vertex_format.cpp) writes: each element either its words endian-swapped
// (Copy32) or decoded and swizzled to four floats (ExpandFloat). One thread
// per element of a vertex.
//   set 0 : RWByteAddressBuffer[3] (u0, space0): the slots' export buffers,
//           then the current slot's stream buffer
//   push  : StreamConvertPush       (b0, space1)
// Must match BuildStreamConvertPipeline in video.cpp and StreamConvertPush in
// video.h.

#include "deko3d.hlsli"  // banjo-nx: BANJO_UDIV (the deko3d renderer)
struct StreamConvertPush
{
    uint source;           // g_Buffers index of the export buffer
    uint sourceOffset;     // bytes, of vertex 0
    uint destOffset;       // bytes, in the stream buffer
    uint vertices;
    uint guestStrideWords;
    uint hostStrideWords;
    uint elementCount;     // up to 8
    uint pad;
    // Two words per element (StreamConvertElement in draw.cpp):
    //   x: guest offset (words) 0-7, host offset (words) 8-15, endian 16-17,
    //      expand 18, words copied 19-21
    //   y: its type as bound: format 0-5, signed 8, integer 9, swizzles 10-21
    uint4 elements[4];
};

#ifdef __spirv__
[[vk::push_constant]] ConstantBuffer<StreamConvertPush> g_Push;
#else
ConstantBuffer<StreamConvertPush> g_Push : register(b0, space1);
#endif

RWByteAddressBuffer g_Buffers[3] : register(u0, space0);

static const uint kStreamBuffer = 2;

// Cars 2 (2026-12-24): the two export buffers by constant indices. With the push's own index, Eden cannot tie the address to a
// buffer: it read the stream buffer instead, so no converted vertex was right there.
uint LoadSource(uint address)
{
    uint value;
    [branch] if (g_Push.source == 0)
        value = g_Buffers[0].Load(address);
    else
        value = g_Buffers[1].Load(address);
    return value;
}

// SwapDword in vertex_format.cpp, for four words: 1 8in16, 2 8in32 (8in16, then the halves exchanged), 3 16in32.
uint4 SwapWords(uint4 value, uint endian)
{
    const uint4 bytes = ((value & 0x00FF00FFu) << 8) | ((value >> 8) & 0x00FF00FFu);
    const uint4 v = select((endian - 1u < 2u).xxxx, bytes, value);
    return select((endian >= 2u).xxxx, (v << 16) | (v >> 16), v);
}

// Four packed shift counts of 5 bits.
uint4 Shifts(uint packed)
{
    return (packed >> uint4(0, 5, 10, 15)) & 31u;
}
#define SHIFTS(x, y, z, w) ((x) | ((y) << 5) | ((z) << 10) | ((w) << 15))

[numthreads(64, 1, 1)]
void main(uint3 id : SV_DispatchThreadID)
{
    const uint count = g_Push.elementCount;
    if (count == 0 || id.x >= g_Push.vertices * count)
        return;
    // banjo-nx (deko3d): exact on Maxwell, which has no integer divide (deko3d.hlsli)
    const uint vertex = BANJO_UDIV(id.x, count);
    const uint element = id.x - vertex * count;
    const uint4 pair = g_Push.elements[element >> 1];
    const uint layout = (element & 1) ? pair.z : pair.x;
    const uint type = (element & 1) ? pair.w : pair.y;

    const uint guestOffset = layout & 0xFF;
    const uint hostOffset = (layout >> 8) & 0xFF;
    const uint endian = (layout >> 16) & 3;
    const uint src = g_Push.sourceOffset + (vertex * g_Push.guestStrideWords + guestOffset) * 4;
    const uint dst = g_Push.destOffset + (vertex * g_Push.hostStrideWords + hostOffset) * 4;

    if (!((layout >> 18) & 1))
    {
        // Copy32: the words endian-swapped (the halves too when the endian
        // mode says so).
        const uint words = (layout >> 19) & 7;
        for (uint i = 0; i < words; ++i)
            g_Buffers[kStreamBuffer].Store(dst + i * 4, SwapWords(LoadSource(src + i * 4).xxxx, endian).x);
        return;
    }

    // ExpandFloat (ExpandElement, DecodeComponent in vertex_format.cpp): components before the swizzle, then the swizzle
    // constants 0 and 1. Cars 2 (2026-12-24): one decoder for the four components, its shifts and scales chosen by the
    // format, in place of a switch that wrote it out 25 times (400 KB of SPIR-V in Eden, over a minute and a half in AMD's
    // compiler). The same values.
    const uint format = type & 0x3F;
    const bool isSigned = ((type >> 8) & 1) != 0;
    const bool isInteger = ((type >> 9) & 1) != 0;
    // Bit f (f - 32 from 32 on) of a mask is format f: 6 8_8_8_8, 7 2_10_10_10, 16 10_11_11, 17 11_11_10, 25 16_16,
    // 26 16_16_16_16, 31 16_16_FLOAT, 32 16_16_16_16_FLOAT, 33 32, 34 32_32, 35 32_32_32_32, 36 32_FLOAT, 37 32_32_FLOAT,
    // 38 32_32_32_32_FLOAT, 57 32_32_32_FLOAT.
    const uint bit = 1u << (format & 31u);
    const bool high = format >= 32u;
    // The words past the first: 26, 32, 34, 37 two; 57 three; 35, 38 four.
    const bool3 more = (select(high.xxx, uint3(0x0200006Du, 0x02000048u, 0x00000048u),
                               uint3(0x04000000u, 0u, 0u)) & bit) != 0u;
    uint4 w = uint4(LoadSource(src), 0, 0, 0);
    [branch] if (more.x)
    {
        w.y = LoadSource(src + 4);
        [branch] if (more.y)
        {
            w.z = LoadSource(src + 8);
            [branch] if (more.z)
                w.w = LoadSource(src + 12);
        }
    }
    w = SwapWords(w, endian);

    // Each component's word, moved up to its top bit and back down to its width.
    const bool whole = format >= 33u;                     // a component a word
    const bool halves2 = (format == 26u) | (format == 32u);  // two words of two halves
    const uint4 s = select(whole.xxxx, w, select(halves2.xxxx, w.xxyy, w.xxxx));
    uint up = SHIFTS(16, 0, 16, 0), down = SHIFTS(16, 16, 16, 16);
    up = select(format == 6u, SHIFTS(24, 16, 8, 0), up);
    down = select(format == 6u, SHIFTS(24, 24, 24, 24), down);
    up = select(format == 7u, SHIFTS(22, 12, 2, 0), up);
    down = select(format == 7u, SHIFTS(22, 22, 22, 30), down);
    up = select(format == 16u, SHIFTS(21, 10, 0, 0), up);
    down = select(format == 16u, SHIFTS(21, 21, 22, 0), down);
    up = select(format == 17u, SHIFTS(22, 11, 0, 0), up);
    down = select(format == 17u, SHIFTS(22, 21, 21, 0), down);
    up = select(whole, 0u, up);
    down = select(whole, 0u, down);
    const uint4 down4 = Shifts(down);
    const uint4 top = s << Shifts(up);
    const uint4 raw = top >> down4;
    float4 v = select(isSigned.xxxx, float4(int4(top) >> down4), float4(raw));
    // Normalised: over the largest value of the width (as the constant 1 / it: what uam makes of a division by one).
    float4 scale = select(isSigned, 1.0f / 2147483647.0f, 1.0f / 4294967295.0f).xxxx;                       // 32
    scale = select(down4 == 16u, select(isSigned, 1.0f / 32767.0f, 1.0f / 65535.0f).xxxx, scale);
    scale = select(down4 == 21u, select(isSigned, 1.0f / 1023.0f, 1.0f / 2047.0f).xxxx, scale);            // 11
    scale = select(down4 == 22u, select(isSigned, 1.0f / 511.0f, 1.0f / 1023.0f).xxxx, scale);             // 10
    scale = select(down4 == 24u, select(isSigned, 1.0f / 127.0f, 1.0f / 255.0f).xxxx, scale);              // 8
    scale = select(down4 == 30u, select(isSigned, 1.0f, 1.0f / 3.0f).xxxx, scale);                         // 2
    const float4 normal = v * scale;
    v = select(isInteger.xxxx, v, select(isSigned.xxxx, max(normal, -1.0f), normal));
    // The float formats: the halves widened, the words as they are.
    uint4 c = asuint(v);
    c = select(((format == 31u) | (format == 32u)).xxxx, asuint(f16tof32(raw)), c);
    c = select((format >= 36u).xxxx, s, c);
    // The components the format has; the others 0, 0, 0 and 1.
    const uint4 present = select(high.xxxx, uint4(0x0200007Fu, 0x0200006Du, 0x02000049u, 0x00000049u),
                                 uint4(0x860300C0u, 0x860300C0u, 0x040300C0u, 0x040000C0u)) & bit;
    c = select(present != 0u, c, uint4(0, 0, 0, asuint(1.0f)));

    const uint4 pick = (type >> uint4(10, 13, 16, 19)) & 7;  // 0-3 the components, 5: 1; 4 and the rest read 0
    uint4 result = select(pick == 5u, asuint(1.0f).xxxx, uint4(0, 0, 0, 0));
    result = select(pick == 3u, c.wwww, result);
    result = select(pick == 2u, c.zzzz, result);
    result = select(pick == 1u, c.yyyy, result);
    result = select(pick == 0u, c.xxxx, result);
    g_Buffers[kStreamBuffer].Store4(dst, result);
}
