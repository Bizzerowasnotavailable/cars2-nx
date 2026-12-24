/**
 * @file    gpu/d3d/hooks/draw.cpp
 * @brief   Draw, clear and resolve entry points, and the shader setters.
 *
 * The draws replace N&B's D3D entirely: the originals would flush the device's
 * dirty state into GPU packets, including binding shaders by reading their
 * microcode, which renderer-owned shader objects do not carry. Clear, Resolve
 * and tiling queue their host work and do the device work of N&B's D3D
 * natively (d3d_native.h): dirty masks, the tiling state, fences on the
 * destination.
 *
 * The host work runs on the render thread (queued.h); a device recording a
 * command buffer records its draws, clears and resolves (command_buffers.h)
 * instead. Neither takes State().mutex here.
 */
#include <algorithm>
#include <bit>
#include <cmath>
#include <cstring>
#include <mutex>
#include <unordered_map>
#include <vector>

#include <rex/cvar.h>
#include <rex/hook.h>

#include "renut_engine/gpu/banjo_renut_select.h"
#include <rex/types.h>

#include "renut_engine/gpu/guest/command_buffers.h"
#include "renut_engine/gpu/d3d/d3d.h"
#include "renut_engine/gpu/d3d/d3d_native.h"
#include "renut_engine/gpu/render/draw.h"
#include "renut_engine/gpu/guest/guest_memory.h"
#include "renut_engine/gpu/guest/guest_records.h"
#include "renut_engine/gpu/guest/resources.h"
#include "renut_engine/gpu/guest/stream_sizes.h"
#include "renut_engine/gpu/log.h"
#include "renut_engine/gpu/backend/queued.h"
#include "renut_engine/gpu/backend/render_thread.h"
#include "renut_engine/gpu/render/surfaces.h"
#include "renut_engine/gpu/render/textures.h"  // port 618: NoteResolvedTextureVa
#include "renut_engine/gpu/backend/video.h"
#include "profiler/profiler.h"  // katamari-nx: the frame boundary at Present
#include <atomic>
#include <rex/cvar.h>

// deadpool-nx (2026-11-17, its checkpoint 8c90b5ca): D3DDevice_DrawIndexedVerticesUP below.
// Port 441 (Theft4-NX's R3: one inline draw's vertices fit in 1 MiB in GTA IV, whose guest physical memory is short).
REXCVAR_DEFINE_INT32(renut_vertices_scratch_mb, 4, "Renut",
                     "The guest scratch Begin*Vertices hands out, per device, in MiB: 1 to 16 (a draw larger than it is "
                     "refused, as before at 4). A port short of guest physical memory can take 1. 4: as before")
    .range(1, 16)
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);
REXCVAR_DEFINE_BOOL(deadpool_up_min_vertex, true, "Banjo/Enhancements",
                    "deadpool-nx (exact for legal indices): DrawIndexedVerticesUP copies the NumVertices vertices from "
                    "MinVertexIndex on (the base vertex -MinVertexIndex), not MinVertexIndex + NumVertices from vertex 0, "
                    "and a draw with no vertex or no index is not queued. false: as before")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);

using namespace renut::gpu;

// A float argument also takes the GPR (or stack) slot of its position, which
// the marshaling does not skip: the u32 after each double in the hooks'
// parameters stands in for it.

namespace {

constexpr u32 kE_OUTOFMEMORY = 0x8007000Eu;
// D3DVIEWPORT9 {0, 0, 0xFFFF, 0xFFFF, 0.0, 1.0} in N&B's data (unk_82001744):
// the whole surface.
constexpr u32 kFullViewport = 0x82002A1C;  // katamari-nx: 0x82001744->0x820FAEB4
// D3DRS_HIZWRITEENABLE's index in the render state table.
constexpr u32 kRenderStateHiZWriteEnable = 97;

// Guest memory Begin*Vertices hands out; the game writes one draw's vertices
// into it before its next D3D call. One per device, as devices record on
// different threads.
// Port 441 (2026-11-30; Theft4-NX's R3, renut_vertices_scratch_mb): 4 MiB by default, as before; read once.
std::atomic<u32> g_vertices_scratch_size{0};  // port 455: as RingSinkSize (every BeginVertices reads it)
u32 VerticesScratchSize() {
  u32 size = g_vertices_scratch_size.load(std::memory_order_relaxed);
  if (!size) [[unlikely]] {
    size = u32(std::clamp(int(REXCVAR_GET(renut_vertices_scratch_mb)), 1, 16)) << 20;
    g_vertices_scratch_size.store(size, std::memory_order_relaxed);
  }
  return size;
}
std::mutex g_vertices_scratch_mutex;  // devices call from their own threads
std::unordered_map<u32, u32> g_vertices_scratch;

u32 VerticesScratch(u32 device) {
  // blur-nx (2026-11-17, the 24-hour run): a device's scratch never changes once made (the map is never erased), so
  // the thread's last answers are kept and a Begin*Vertices draw takes the lock only for a device new to its thread.
  thread_local u32 t_device[4], t_scratch[4];
  const u32 slot = (device * 2654435761u) >> 30;
  if (t_device[slot] == device && t_scratch[slot])
    return t_scratch[slot];
  std::lock_guard lock(g_vertices_scratch_mutex);
  u32 &scratch = g_vertices_scratch[device];
  if (!scratch)
    scratch = records::AllocPhysicalBlock(VerticesScratchSize());
  t_device[slot] = device;
  t_scratch[slot] = scratch;
  return scratch;
}

bool Active() {
  auto &s = State();
  // pgr4-nx (2026-12-10, the game thread's host code): relaxed, was acquire (at every draw hook; an acquire load holds
  // every later load back until it completes): the flag only decides whether the draw is queued, and nothing read after
  // it depends on the store that set it.
  return s.host_ready && !s.shutting_down.load(std::memory_order_relaxed);
}

void StoreU32(u32 va, u32 value) {
  if (auto *p = GuestPtr<be_u32>(va))
    *p = value;
}

u32 LoadU32(u32 va) {
  const auto *p = GuestPtr<const be_u32>(va);
  return p ? u32(*p) : 0;
}

// Cars 2's D3D writes shader float constants straight into the GPU ring through 0x827DFF00
// (a SET_SHADER_CONSTANTS packet, type 0x2D00): it returns the packet payload pointer and the
// caller copies the constants there. Renut reads constants from the device's m_Constants, so
// remember each packet and copy its payload into the device at the next D3D hook.
struct PendingConstPacket {
  u32 device;
  u32 payload;
  u32 bank;
  u32 arg5;
  u32 count;
};
std::mutex g_const_packets_mutex;
std::vector<PendingConstPacket> g_const_packets;

void DrainConstPackets() {
  std::vector<PendingConstPacket> take;
  {
    std::lock_guard lock(g_const_packets_mutex);
    if (g_const_packets.empty())
      return;
    take.swap(g_const_packets);
  }
  for (const PendingConstPacket &p : take) {
    auto *device = GuestPtr<d3d::Device>(p.device);
    const u8 *src = GuestPtr<const u8>(p.payload);
    if (!device || !src)
      continue;
    const bool pixel = p.bank != 0;
    if (p.arg5 >= 256u)
      continue;
    const u32 start = p.arg5;
    u32 count = std::min(p.count, 256u - start);
    if (!count)
      continue;
    auto *registers = pixel ? device->m_Constants.PixelShaderF : device->m_Constants.VertexShaderF;
    std::memcpy(registers[start], src, size_t(count) * 16u);
    uint64_t mask = 0;
    for (u32 group = start >> 2; group <= (start + count - 1) >> 2; ++group)
      mask |= uint64_t(1) << (63 - group);
    device->m_Pending[pixel ? 1 : 0] = uint64_t(device->m_Pending[pixel ? 1 : 0]) | mask;
  }
}

bool ReadRect(u32 va, ClearRect &rect) {
  const auto *p = GuestPtr<const be_u32>(va);
  if (!p)
    return false;
  rect = {i32(u32(p[0])), i32(u32(p[1])), i32(u32(p[2])), i32(u32(p[3]))};
  return true;
}

bool ReadVector4(u32 va, float out[4]) {
  const auto *p = GuestPtr<const be_u32>(va);
  if (!p)
    return false;
  for (int i = 0; i < 4; ++i) {
    const u32 bits = p[i];
    std::memcpy(&out[i], &bits, 4);
  }
  return true;
}

// void D3DDevice_DrawVertices(D3DDevice*, D3DPRIMITIVETYPE, UINT StartVertex,
//                             UINT VertexCount) [0x821FB880]
void D3DDevice_DrawVertices_hook(u32 device, u32 primitive, u32 start_vertex, u32 vertex_count) {
  DrainConstPackets();
  static u32 logged_dv = 0;
  if (logged_dv < 4 && Active()) {
    ++logged_dv;
    RGPU_INFO("DrawVertices dev={:08X} prim={} start={} count={} vs={:08X} ps={:08X}", device, primitive, start_vertex, vertex_count,
              LoadU32(device + d3d::kDeviceOffsetVertexShader), LoadU32(device + d3d::kDeviceOffsetPixelShader));
  }
  if (!Active())
    return;
  DrawCall call;
  call.primitive = primitive;
  call.start_vertex = start_vertex;
  call.count = vertex_count;
  if (IsRecordingCommandBuffer(device))
    RecordDraw(device, call, 0, 0);
  else
    QueueDraw(device, call, 0, 0);
}

// void D3DDevice_DrawIndexedVertices(D3DDevice*, D3DPRIMITIVETYPE, INT BaseVertexIndex,
//                                    UINT StartIndex, UINT IndexCount) [0x8263F358]
void D3DDevice_DrawIndexedVertices_hook(u32 device, u32 primitive, u32 base_vertex,
                                        u32 start_index, u32 index_count) {
  DrainConstPackets();
  static u32 logged_di = 0;
  if (logged_di < 4 && Active()) {
    ++logged_di;
    RGPU_INFO("DrawIndexedVertices dev={:08X} prim={} base={} start={} count={} vs={:08X} ps={:08X}", device, primitive, base_vertex,
              start_index, index_count, LoadU32(device + d3d::kDeviceOffsetVertexShader),
              LoadU32(device + d3d::kDeviceOffsetPixelShader));
  }
  if (!Active())
    return;
  DrawCall call;
  call.primitive = primitive;
  call.indexed = true;
  call.base_vertex = i32(base_vertex);
  call.start_index = start_index;
  call.count = index_count;
  if (IsRecordingCommandBuffer(device))
    RecordDraw(device, call, 0, 0);
  else
    QueueDraw(device, call, 0, 0);
}

// void D3DDevice_DrawIndexedTessellatedVertices(D3DDevice*, D3DTESSPRIMITIVETYPE,
//     INT BaseVertexIndex, UINT StartIndex, UINT IndexCount) [0x821FF958]
// Replaced like the other draws: the original's state flush binds the shader
// from its microcode, and bugchecks (0xF5) on a tessellation shader without
// the tessellation state the original SetVertexShader keeps. The draw is
// tessellated on the host (DrawCall::tessellation).
void D3DDevice_DrawIndexedTessellatedVertices_hook(u32 device, u32 primitive, u32 base_vertex,
                                                   u32 start_index, u32 index_count) {
  if (!Active())
    return;
  DrawCall call;
  call.primitive = primitive;
  call.tessellation = true;
  call.indexed = true;
  call.base_vertex = i32(base_vertex);
  call.start_index = start_index;
  call.count = index_count;
  if (IsRecordingCommandBuffer(device))
    RecordDraw(device, call, 0, 0);
  else
    QueueDraw(device, call, 0, 0);
}

// void D3DDevice_DrawVerticesUP(D3DDevice*, D3DPRIMITIVETYPE, UINT VertexCount,
//                               const void *pVertexStreamZeroData, UINT Stride) [0x821FD698]
void D3DDevice_DrawVerticesUP_hook(u32 device, u32 primitive, u32 vertex_count, u32 data,
                                   u32 stride) {
  DrainConstPackets();
  static u32 logged_up = 0;
  if (logged_up < 4 && Active()) {
    ++logged_up;
    RGPU_INFO("DrawVerticesUP dev={:08X} prim={} count={} stride={} vs={:08X} ps={:08X}", device, primitive, vertex_count, stride,
              LoadU32(device + d3d::kDeviceOffsetVertexShader), LoadU32(device + d3d::kDeviceOffsetPixelShader));
  }
  if (!Active() || !data)
    return;
  DrawCall call;
  call.primitive = primitive;
  call.count = vertex_count;
  call.up_vertices = GuestPtr<const u8>(data);
  call.up_stride = stride;
  call.up_vertex_count = vertex_count;
  if (IsRecordingCommandBuffer(device))
    RecordDraw(device, call, vertex_count * stride, 0);
  else
    QueueDraw(device, call, vertex_count * stride, 0);
}

// void D3DDevice_DrawIndexedVerticesUP(D3DDevice*, D3DPRIMITIVETYPE, UINT MinVertexIndex,
//     UINT NumVertices, UINT IndexCount, const void *pIndexData, D3DFORMAT IndexDataFormat,
//     const void *pVertexStreamZeroData, UINT VertexStreamZeroStride) [0x8263F2B8]
void D3DDevice_DrawIndexedVerticesUP_hook(u32 device, u32 primitive, u32 min_vertex,
                                          u32 num_vertices, u32 index_count, u32 index_data,
                                          u32 index_format, u32 vertex_data, u32 stride) {
  if (!Active() || !index_data || !vertex_data)
    return;
  // deadpool-nx (deadpool_up_min_vertex): the vertices the indices can name only (D3D: MinVertexIndex <= every index <
  // MinVertexIndex + NumVertices); BindStreams reads from base vertex + the lowest index, the same vertex as before.
  static const bool up_min_vertex = REXCVAR_GET(deadpool_up_min_vertex);
  if (up_min_vertex && (!num_vertices || !index_count))
    return;
  DrawCall call;
  call.primitive = primitive;
  call.indexed = true;
  if (up_min_vertex)
    call.base_vertex = -i32(min_vertex);
  call.count = index_count;
  call.up_indices = GuestPtr<const u8>(index_data);
  call.up_indices_32 = (index_format & 4) != 0;  // D3DFMT_INDEX32
  call.up_vertices = GuestPtr<const u8>(up_min_vertex ? vertex_data + min_vertex * stride : vertex_data);
  call.up_stride = stride;
  call.up_vertex_count = up_min_vertex ? num_vertices : min_vertex + num_vertices;
  const u32 vertex_bytes = call.up_vertex_count * stride;
  const u32 index_bytes = index_count * (call.up_indices_32 ? 4 : 2);
  if (IsRecordingCommandBuffer(device))
    RecordDraw(device, call, vertex_bytes, index_bytes);
  else
    QueueDraw(device, call, vertex_bytes, index_bytes);
}

// void *D3DDevice_BeginVertices(D3DDevice*, D3DPRIMITIVETYPE, UINT VertexCount,
//                               UINT VertexStreamZeroStride) [0x821FBD30]
// Callers write the vertices, then end inline by restoring m_pRing from the
// device, so the draw's state is captured now and its vertices copied at the
// device's next hook (FlushDeferredVertices).
u32 D3DDevice_BeginVertices_hook(u32 device, u32 primitive, u32 vertex_count, u32 stride) {
  DrainConstPackets();
  static u32 logged_bv = 0;
  if (logged_bv < 12 && Active()) {
    ++logged_bv;
    RGPU_INFO("BeginVertices dev={:08X} prim={} count={} stride={} vs={:08X} ps={:08X} decl={:08X} devdecl={:08X} declwords={:08X},{:08X},{:08X}", device, primitive, vertex_count, stride,
              LoadU32(device + d3d::kDeviceOffsetVertexShader), LoadU32(device + d3d::kDeviceOffsetPixelShader),
              LoadU32(device + d3d::kDeviceOffsetVertexDeclaration), device + 0x3098u,
              LoadU32(device + 0x3098u + 52u), LoadU32(device + 0x3098u + 56u), LoadU32(device + 0x3098u + 60u));
  }
  const u64 bytes = u64(vertex_count) * stride;
  if (!bytes || bytes > VerticesScratchSize())
    return 0;
  // The inline end: m_pRing = [device + kDeviceOffsetVerticesRingEnd].
  StoreU32(device + d3d::kDeviceOffsetVerticesRingEnd,
           LoadU32(device + u32(offsetof(d3d::Device, m_pRing))));

  const u32 scratch = VerticesScratch(device);
  if (!scratch)
    return 0;
  DrawCall call;
  call.primitive = primitive;
  call.count = vertex_count;
  call.up_vertices = GuestPtr<const u8>(scratch);
  call.up_stride = stride;
  call.up_vertex_count = vertex_count;
  // Either way the device's previous Begin*Vertices data leaves the scratch
  // before the game writes this draw's over it.
  if (IsRecordingCommandBuffer(device))
    RecordDeferredDraw(device, call, call.up_vertices, u32(bytes));
  else if (Active())
    QueueDeferredDraw(device, call, call.up_vertices, u32(bytes));
  else
    FlushDeferredVertices(device);
  return scratch;
}

// A clear: the renderer's, recorded or queued, then N&B's device work.
// whole_target: BeginTiling's, of one tile's worth of EDRAM, which on the
// host is the whole tiled target.
void Clear(u32 device, u32 flags, const ClearRect *rect, const float color[4], float z,
           u32 stencil, bool whole_target) {
  const ClearRect *host_rect = whole_target ? nullptr : rect;
  if (IsRecordingCommandBuffer(device))
    RecordClear(device, flags, host_rect, color, z, stencil);
  else if (Active())
    QueueClear(device, flags, host_rect, color, z, stencil);
  const native::Rect native_rect = rect ? native::Rect{rect->x1, rect->y1, rect->x2, rect->y2}
                                        : native::Rect{};
  native::Clear(native::DeviceAt(device), flags, rect ? &native_rect : nullptr);
}

// A resolve: the renderer's copy (and clear), then N&B's device work.
void Resolve(u32 device, u32 flags, const ClearRect *rect, u32 dest_texture, i32 dest_x,
             i32 dest_y, u32 dest_level, u32 dest_slice, u32 color_va, float clear_z,
             u32 clear_stencil, u32 parameters) {
  float color[4] = {0, 0, 0, 0};
  const bool has_color = color_va && ReadVector4(color_va, color);
  // Port 618 (f3-nx v1.0.1, f3_resolve_lock_readback): the destination noted here, on the game's thread, when the resolve
  // is issued: the render thread's note comes after the work queued before it, so a lock right after the resolve found
  // the texture not noted yet (three saves of four in F3NX's logs). Nothing while the key is off.
  if (dest_texture && dest_level == 0 && dest_slice == 0)
    NoteResolvedTextureVa(dest_texture);
  if (IsRecordingCommandBuffer(device)) {
    RecordResolve(device, flags, rect, dest_texture, dest_x, dest_y, dest_level, dest_slice,
                  has_color ? color : nullptr, clear_z, clear_stencil);
  } else if (Active()) {
    QueueResolve(device, flags, rect, dest_texture, dest_x, dest_y, dest_level, dest_slice,
                 has_color ? color : nullptr, clear_z, clear_stencil);
  }
  native::Resolve(native::DeviceAt(device), flags, dest_texture, clear_z, clear_stencil,
                  parameters);
}

// void D3DDevice_ClearF(D3DDevice*, DWORD Flags, const D3DRECT *pRect,
//                       const D3DVECTOR4 *pColor, float Z, DWORD Stencil) [0x8224F110]
// Z takes r7's slot, so Stencil arrives in r8.
void D3DDevice_ClearF_hook(u32 device, u32 flags, u32 rect_va, u32 color_va, double z,
                           u32 /*z_slot*/, u32 stencil) {
  ClearRect rect;
  const bool has_rect = rect_va && ReadRect(rect_va, rect);
  float color[4] = {0, 0, 0, 0};  // unk_82001160 without one
  if (color_va)
    ReadVector4(color_va, color);
  Clear(device, flags, has_rect ? &rect : nullptr, color, float(z), stencil, false);
}

// void D3DDevice_Clear(D3DDevice*, DWORD Count, const D3DRECT *pRects, DWORD Flags,
//     D3DCOLOR Color, float Z, DWORD Stencil) [0x8224F238]: ClearF with the
// color as a vector (XMLoadColor: each byte as 1 + b / 2^23, scaled by
// 2^23 / 255 and offset), per rect. Z takes r8's slot.
void D3DDevice_Clear_hook(u32 device, u32 count, u32 rects_va, u32 flags, u32 color_argb,
                          double z, u32 /*z_slot*/, u32 stencil) {
  const float scale = std::bit_cast<float>(0x47008081u);  // aG, unk_82001150
  auto channel = [scale](u32 byte) {
    return std::fmaf(std::bit_cast<float>(0x3F800000u | (byte & 0xFF)), scale, -scale);
  };
  const float color[4] = {channel(color_argb >> 16), channel(color_argb >> 8),
                          channel(color_argb), channel(color_argb >> 24)};
  if (!rects_va) {
    Clear(device, flags, nullptr, color, float(z), stencil, false);
    return;
  }
  for (u32 i = 0; i < count; ++i) {
    ClearRect rect;
    if (ReadRect(rects_va + i * 16, rect))
      Clear(device, flags, &rect, color, float(z), stencil, false);
  }
}

// void D3DDevice_Resolve(D3DDevice*, DWORD Flags, const D3DRECT *pSourceRect,
//     D3DBaseTexture *pDestTexture, const D3DPOINT *pDestPoint, UINT DestLevel,
//     UINT DestSliceOrFace, const D3DVECTOR4 *pClearColor, float ClearZ,
//     DWORD ClearStencil, const D3DRESOLVE_PARAMETERS *pParameters) [0x821FC7A0]
// ClearZ is in f1 and takes the first stack slot; ClearStencil and pParameters
// are in the two after it.
void D3DDevice_Resolve_hook(u32 device, u32 flags, u32 rect_va, u32 dest_texture, u32 point_va,
                            u32 dest_level, u32 dest_slice, u32 color_va, double clear_z,
                            u32 /*z_slot*/, u32 clear_stencil, u32 parameters) {
  ClearRect rect;
  const bool has_rect = rect_va && ReadRect(rect_va, rect);
  i32 dest_x = 0, dest_y = 0;
  if (const auto *p = GuestPtr<const be_u32>(point_va)) {
    dest_x = i32(u32(p[0]));
    dest_y = i32(u32(p[1]));
  }
  Resolve(device, flags, has_rect ? &rect : nullptr, dest_texture, dest_x, dest_y, dest_level,
          dest_slice, color_va, float(clear_z), clear_stencil, parameters);
}

// void D3DDevice_BeginTiling(D3DDevice*, DWORD Count, const D3DRECT *pTileRects,
//     const D3DVECTOR4 *pClearColor) [0x82215510]: TU3's build dropped the
// arguments BeginTiling never used (Flags, ClearZ, ClearStencil).
// The surfaces bound from here to EndTiling are backed by targets covering
// every tile (SetTilingExtentLocked). N&B's BeginTiling clears with Z 0.0 and
// stencil 0, unless the device records a one-pass Z pass (Flags3 0x20); its
// ring segment for the tiles is left out.
// katamari-nx (2026-10-30): XDK 2.0.5632's BeginTiling keeps the full public form, BeginTiling(Flags, Count,
// pTileRects, pClearColor, ClearZ, ClearStencil) (sub_824EFBC8: r4 Flags, r5 Count, r6 rects, r7 colour, f1 Z,
// r9 stencil). It clears with ClearZ / ClearStencil and keeps them at +0x3390 / +0x3394 for EndTiling (stfs f31 /
// stw r24 there), stores Flags at +0x337C, sets Flags3 0x20 (and 0x10 with Flags bit 2) when Flags has bit 1, and
// skips its first clear when Flags has bit 0 or Flags3 has 0x20. KatamariBeginTiling passes those through; N&B's
// update form (no Flags, Z 0.0, stencil 0) is the call with flags 0 and the default clear values.
static void BeginTilingImpl(u32 device, u32 count, u32 rects_va, u32 color_va, u32 flags, float clear_z,
                            u32 clear_stencil);
void D3DDevice_BeginTiling_hook(u32 device, u32 count, u32 rects_va, u32 color_va) {
  BeginTilingImpl(device, count, rects_va, color_va, 0, 0.0f, 0);
}
static void BeginTilingImpl(u32 device, u32 count, u32 rects_va, u32 color_va, u32 flags, float clear_z,
                            u32 clear_stencil) {
  native::Device d = native::DeviceAt(device);
  if (!d)
    return;
  if (flags & 2) {
    d.SetB(native::off::Flags3, d.B(native::off::Flags3) | 0x20 | ((flags & 4) ? 0x10 : 0));
  }
  std::vector<ClearRect> tiles;
  for (u32 i = 0; i < count; ++i) {
    ClearRect rect;
    if (!ReadRect(rects_va + i * 16, rect))
      break;
    tiles.push_back(rect);
  }
  count = u32(tiles.size());
  if (!IsRecordingCommandBuffer(device)) {
    FlushDeferredVertices(device);
    u32 width = 0, height = 0;
    for (const ClearRect &rect : tiles) {
      width = std::max(width, u32(rect.x2));
      height = std::max(height, u32(rect.y2));
    }
    render_thread::Queue([tiles, width, height] {
      SetTilingExtentLocked(width, height);
      SetTilesLocked(tiles.data(), u32(tiles.size()));
    });
  }

  d.SetW(native::off::TileCount, count);
  u32 extent_x = 0, extent_y = 0;
  for (u32 i = 0; i < count; ++i) {
    const ClearRect &rect = tiles[i];
    extent_x = std::max(extent_x, u32(rect.x2));
    extent_y = std::max(extent_y, u32(rect.y2));
    d.SetW(native::off::TileRects + i * 16, u32(rect.x1));
    d.SetW(native::off::TileRects + i * 16 + 4, u32(rect.y1));
    d.SetW(native::off::TileRects + i * 16 + 8, u32(rect.x2));
    d.SetW(native::off::TileRects + i * 16 + 12, u32(rect.y2));
    d.SetW(native::off::TileOrigins + i * 8, u32(rect.x1) & ~31u);
    d.SetW(native::off::TileOrigins + i * 8 + 4, u32(rect.y1) & ~31u);
  }
  d.SetW(native::off::TilingExtent, extent_x);
  d.SetW(native::off::TilingExtent + 4, extent_y);
  d.SetW(0x337C, flags);  // katamari-nx: 0x338C->0x337C; XDK 2.0.5632 keeps Flags there (N&B's update: 0)

  if (!(flags & 1) && !(d.B(native::off::Flags3) & 0x20)) {
    // The largest tile, from its origin: its clear covers a tile of EDRAM.
    u32 width = 0, height = 0;
    for (u32 i = 0; i < count; ++i) {
      width = std::max(width, u32(tiles[i].x2) - d.W(native::off::TileOrigins + i * 8));
      height = std::max(height, u32(tiles[i].y2) - d.W(native::off::TileOrigins + i * 8 + 4));
    }
    // The viewport (x, y, width, height, min z, max z) and scissor rect, for
    // after the clear.
    float viewport[6];
    for (u32 i = 0; i < 6; ++i)
      viewport[i] = d.F(d3d::kDeviceOffsetViewport + i * 4);  // dmc_devil-nx: d3d.h's (katamari-nx: 0x3170->0x3160)
    i32 scissor[4];
    for (u32 i = 0; i < 4; ++i)
      scissor[i] = i32(d.W(native::off::ScissorRect + i * 4));
    native::SetViewport(d, kFullViewport);
    native::SetScissorRect(d, 0, 0, 0xFFFF, 0xFFFF);  // dword_82001190
    const ClearRect rect{0, 0, i32(width), i32(height)};
    float color[4] = {0, 0, 0, 0};
    if (color_va)
      ReadVector4(color_va, color);
    Clear(device, 0x3F, &rect, color, clear_z, clear_stencil, true);
    native::SetViewport(d, viewport[0], viewport[1], viewport[2], viewport[3], viewport[4],
                        viewport[5]);
    native::SetScissorRect(d, scissor[0], scissor[1], scissor[2], scissor[3]);
  }
  if (const auto *color = color_va ? GuestPtr<const u8>(color_va) : nullptr)
    std::memcpy(d.bytes + 0x3380, color, 16);  // katamari-nx: 0x3390->0x3380
  else
    std::memset(d.bytes + 0x3380, 0, 16);  // katamari-nx: 0x3390->0x3380
  d.SetF(0x3390, clear_z);  // flt_82000D18 (katamari-nx: 0x33A0->0x3390; XDK 2.0.5632: the ClearZ argument)
  d.SetW(0x3394, clear_stencil);  // katamari-nx: 0x33A4->0x3394; XDK 2.0.5632: the ClearStencil argument

  const u32 target = d.W(native::off::RenderTargets);
  d.SetW(0x31AC, target ? target : d.W(native::off::DepthStencil));  // katamari-nx: 0x31BC->0x31AC
  for (u32 i = 0; i < 5; ++i)  // the 4 targets, then depth
    d.SetW(native::off::TilingSurfaces + i * 4, d.W(native::off::RenderTargets + i * 4));
  d.SetW(0x31A8, 2);  // katamari-nx: 0x31B8->0x31A8
  d.SetB(native::off::Flags, d.B(native::off::Flags) | 0x20);
  d.SetW(native::off::PredicationSet, 0);
  native::UpdateTilePredicated(d);
  d.SetW(native::off::RunPredicationState, 0);
  d.SetW(native::off::Predication, ~0u);
  d.SetW(native::off::TilePredication, 0);
  d.SetW(native::off::RunPredication, 0);
  // The tiles' commands go into a ring segment of their own from a KickOff.
  native::KickOff(device);
  native::SetViewport(d, kFullViewport);
  native::ResetAllState(d);
}

// HRESULT D3DDevice_EndTiling(D3DDevice*, D3DBaseTexture *pDestTexture,
//     const D3DVECTOR4 *pClearColor) [0x821B17C0]: TU3's build dropped the
// arguments EndTiling never used (ResolveFlags, pResolveRects, ClearZ,
// ClearStencil, pParameters).
// N&B's EndTiling resolves each tile's rect (flags 0x300: color and depth
// cleared) with BeginTiling's clear values, the last one with pClearColor,
// Z 1.0 and stencil 0. The host resolve reads each rect from the full-size
// target. Left out: the tiles' ring segment, D3D's WorkerDpc callback that
// replays it per tile, and its fence's packets.
// katamari-nx (2026-10-30): XDK 2.0.5632's EndTiling keeps the full form, EndTiling(ResolveFlags, pResolveRects,
// pDestTexture, pClearColor, ClearZ, ClearStencil, pParameters) (sub_824F0150: r4, r5, r6, r7, f1, r9, r10). Every
// tile but the last resolves with ResolveFlags | 0x100 when a colour target is bound (+0x3090) | 0x200 when a depth
// surface is (+0x30A0), BeginTiling's clear values (+0x3380 colour, +0x3390 Z, +0x3394 stencil) and no parameters;
// the last with ResolveFlags, the caller's colour, Z, stencil and parameters. The dest point is each tile's origin
// in both. (N&B's update dropped these arguments: always 0x300, then Z 1.0, stencil 0.) The game passes no
// pResolveRects (all three calls at 0x8272F2E0..0x8272F384): a non-null one is logged and the tiles used.
static u32 EndTilingImpl(u32 device, bool katamari, u32 resolve_flags, u32 rects_va, u32 dest_texture, u32 color_va,
                         float clear_z, u32 clear_stencil, u32 params);
u32 D3DDevice_EndTiling_hook(u32 device, u32 dest_texture, u32 color_va) {
  return EndTilingImpl(device, false, 0x300, 0, dest_texture, color_va, 1.0f, 0, 0);
}
static u32 EndTilingImpl(u32 device, bool katamari, u32 resolve_flags, u32 rects_va, u32 dest_texture, u32 color_va,
                         float clear_z, u32 clear_stencil, u32 params) {
  native::Device d = native::DeviceAt(device);
  if (!d)
    return 0;
  if (rects_va) {
    static bool once = false;
    if (!once) {
      once = true;
      RGPU_WARN("[katamari] EndTiling with pResolveRects 0x{:08X}: resolving the tiles' rects instead", rects_va);
    }
  }
  const u32 count = d.W(native::off::TileCount);
  if (dest_texture) {
    for (u32 i = 0; i < count; ++i) {
      const u32 tile = native::off::TileRects + i * 16;
      ClearRect rect{i32(d.W(tile)), i32(d.W(tile + 4)), i32(d.W(tile + 8)), i32(d.W(tile + 12))};
      // A tile at the surface's edge resolves to a multiple of 8.
      const u32 surface = d.W(0x31AC);  // katamari-nx: 0x31BC->0x31AC
      const auto *s = surface ? GuestPtr<const be_u32>(surface) : nullptr;
      const u32 size = s ? u32(s[9]) : 0;
      if (u32(rect.x2) == (size >> 18) + 1)
        rect.x2 = i32((u32(rect.x2) + 7) & ~7u);
      if (u32(rect.y2) == native::Extract(size, 3, 15) + 1)
        rect.y2 = i32((u32(rect.y2) + 7) & ~7u);
      native::SetPredication(d, 3u << (i * 2));
      native::SetRenderState(d, kRenderStateHiZWriteEnable,
                             (d.B(native::off::Flags3) & 0x20) ? 0 : 2);
      const i32 dest_x = i32(d.W(tile)), dest_y = i32(d.W(tile + 4));
      if (i + 1 < count) {
        u32 flags = resolve_flags;
        if (katamari) {
          if (d.W(native::off::RenderTargets))
            flags |= 0x100;
          if (d.W(native::off::DepthStencil))
            flags |= 0x200;
        }
        Resolve(device, flags, &rect, dest_texture, dest_x, dest_y, 0, 0, device + 0x3380,  // katamari-nx: 0x3390->0x3380
                d.F(0x3390), d.W(0x3394), 0);  // katamari-nx: 0x33A0->0x3390, 0x33A4->0x3394
      } else {
        Resolve(device, resolve_flags, &rect, dest_texture, dest_x, dest_y, 0, 0, color_va,
                clear_z /*N&B: flt_82000C1C*/, clear_stencil, params);
      }
    }
  }
  native::SetPredication(d, 0);
  native::SetRenderState(d, kRenderStateHiZWriteEnable, 2);
  if (count != 1) {
    // Around the WorkerDpc callback.
    native::SetPredication(d, 0x80000000u);
    native::SetPredication(d, 0);
  }
  native::KickOff(device);

  d.SetB(native::off::Flags3, d.B(native::off::Flags3) & 0xCF);
  d.SetB(native::off::Flags, d.B(native::off::Flags) & 0xDF);
  d.SetW(0x31AC, 0);  // katamari-nx: 0x31BC->0x31AC
  d.SetW(native::off::PredicationSet, 0);
  native::UpdateTilePredicated(d);
  d.SetW(native::off::RunPredicationState, 0);
  d.SetW(native::off::Predication, ~0u);
  d.SetW(native::off::TilePredication, 0);
  d.SetW(native::off::RunPredication, 0);
  // sub_821DF678: the segment's fence, unless the device's command memory ran
  // out (EndCommandBuffer marks a device so until the next Begin).
  const bool out_of_memory = (d.B(native::off::Flags1) & 0x20) != 0;
  if (out_of_memory) {
    d.SetB(native::off::Flags1, d.B(native::off::Flags1) & 0xDF);
    native::RewindRing(d);
  } else {
    native::SetFence(device);
  }
  native::SetViewport(d, kFullViewport);

  if (!IsRecordingCommandBuffer(device)) {
    render_thread::Queue([] {
      SetTilingExtentLocked(0, 0);
      SetTilesLocked(nullptr, 0);
    });
  }
  if (out_of_memory) {
    native::ResetAllState(d);
    return kE_OUTOFMEMORY;
  }
  return 0;
}

// void D3DDevice_BeginExport(D3DDevice*, DWORD Index, D3DResource*, DWORD Flags)
// [0x82237FE8]. The renderer finds a draw's memexport streams in its shaders.
void D3DDevice_BeginExport_hook(u32 device, u32 index, u32 resource, u32 flags) {
  native::BeginExport(native::DeviceAt(device), index, resource, flags);
}

// void D3DDevice_EndExport(D3DDevice*, DWORD Index, D3DResource*, DWORD Flags)
// [0x82237D80]: the resource is busy until the current fence, which completes
// once the render thread has written the stream's results.
void D3DDevice_EndExport_hook(u32 device, u32 index, u32 resource, u32 flags) {
  native::EndExport(native::DeviceAt(device), index, resource, flags);
}

// void D3DDevice_Present(D3DDevice*) [0x826352B8]: the automatic back buffer
// resolved into the automatic front buffer, then Swap. N&B creates its device
// without an automatic front buffer, so its callers (XUI, the threaded movie
// player) have nothing to resolve to.
void D3DDevice_Present_hook(u32 device) {
  native::Device d = native::DeviceAt(device);
  if (!d)
    return;
  FlushDeferredVertices(device);
  float viewport[6];
  for (u32 i = 0; i < 6; ++i)
    viewport[i] = d.F(d3d::kDeviceOffsetViewport + i * 4);  // dmc_devil-nx: d3d.h's (katamari-nx: 0x3170->0x3160)
  i32 scissor[4];
  for (u32 i = 0; i < 4; ++i)
    scissor[i] = i32(d.W(native::off::ScissorRect + i * 4));
  native::SetRenderTarget(d, 0, d.W(native::off::AutoBackBuffer));
  // SynchronizeToPresentationInterval (0x82258778): its swap callback and wait
  // go into the ring; the swap is pending.
  native::SetPredication(d, 0);
  d.SetB(native::off::Flags1, d.B(native::off::Flags1) | d3d::kSwapFlagPending);
  const u32 front_buffer = d.W(native::off::AutoFrontBuffer);
  if (front_buffer)
    Resolve(device, 0, nullptr, front_buffer, 0, 0, 0, 0, 0, 1.0f, 0, 0);
  native::KickOff(device);
  native::SetViewport(d, viewport[0], viewport[1], viewport[2], viewport[3], viewport[4],
                      viewport[5]);
  native::SetScissorRect(d, scissor[0], scissor[1], scissor[2], scissor[3]);
  native::Swap(device, front_buffer, device + 0x3530);  // katamari-nx: 0x3548->0x3530
  // katamari-nx: one game frame ends at Present (N&B's ended at its appMainDraw hook, renut_engine/FPS.cpp): frame
  // time, the Switch profiler's frame marks, the stall watchdog. blur-nx (2026-11-17): g_banjo_game_frames is counted
  // in the Swap hook (device.cpp) that native::Swap above runs: Blur swaps without Present.
  banjo::profiler::FrameBoundary();
}

// void D3DDevice_SetVertexShader(D3DDevice*, D3DVertexShader*) [0x821F90D8]
void D3DDevice_SetVertexShader_hook(u32 device, u32 shader) {
  DrainConstPackets();
  static u32 logged = 0;
  if (logged < 60) {
    ++logged;
    RGPU_INFO("SetVertexShader dev={:08X} shader={:08X}", device, shader);
  }
  native::SetVertexShader(native::DeviceAt(device), shader);
}

// void D3DDevice_SetPixelShader(D3DDevice*, D3DPixelShader*) [0x821F58A8]
void D3DDevice_SetPixelShader_hook(u32 device, u32 shader) {
  DrainConstPackets();
  static u32 logged = 0;
  if (logged < 60) {
    ++logged;
    RGPU_INFO("SetPixelShader dev={:08X} shader={:08X}", device, shader);
  }
  native::SetPixelShader(native::DeviceAt(device), shader);
}

// Cars 2's own fast shader-pair setter (0x827E0368), called by the game's shader bind helper
// 0x8235A808 with a vertex and a pixel shader object: it writes the shader and literal-constant
// packets straight into the device ring, without storing the shaders in the device's
// SetVertexShader/SetPixelShader slots. Renut reads the bound shaders from those slots at every
// draw, so keep them in step here; the ring packets are not needed (the renderer replaces the
// draw calls that would consume them).
void FastShaderPair_hook(u32 device, u32 vertex_shader, u32 pixel_shader, u32, u32, u32, u32, u32) {
  DrainConstPackets();
  native::SetVertexShader(native::DeviceAt(device), vertex_shader);
  native::SetPixelShader(native::DeviceAt(device), pixel_shader);
}

} // namespace

BANJO_RENUT_HOOK(sub_827E11F8, D3DDevice_DrawVertices_hook);  // D3DDevice_DrawVertices  // katamari-nx: N&B sub_821FB880, signature 0.90 (next 0.77)  // cars2: 824D9D08->827E11F8
BANJO_RENUT_HOOK(sub_827E1610, D3DDevice_DrawIndexedVertices_hook);  // D3DDevice_DrawIndexedVertices  // katamari-nx: N&B sub_8263F358, signature 0.87 (next 0.78)  // cars2: 824DA0F0->827E1610
BANJO_RENUT_UNHOOKED_HOOK(sub_824DA9C0, D3DDevice_DrawIndexedTessellatedVertices_hook);  // D3DDevice_DrawIndexedTessellatedVertices  // katamari-nx: N&B sub_821FF958, signature 0.86 (next 0.65)  // cars2: not hooked
BANJO_RENUT_HOOK(sub_827E0BD0, D3DDevice_DrawVerticesUP_hook);  // D3DDevice_DrawVerticesUP  // katamari-nx: N&B sub_821FD698, D3DDevice_DrawVerticesUP: BeginVertices-style reserve, reads VerticesRingEnd +13428 (N&B +13444) and the flags +10940; sig 0.69/0.55  // cars2: 824D9758->827E0BD0
BANJO_RENUT_UNHOOKED_HOOK(sub_8263F2B8, D3DDevice_DrawIndexedVerticesUP_hook);  // D3DDevice_DrawIndexedVerticesUP  // katamari-nx: not hooked (D3DDevice_DrawIndexedVerticesUP: no counterpart found (sig 0.32))
BANJO_RENUT_HOOK_RAW(sub_827E0710) {  // D3DDevice_BeginVertices
  ctx.r3.u64 = D3DDevice_BeginVertices_hook(ctx.r3.u32, ctx.r4.u32, ctx.r5.u32, ctx.r6.u32);
}
BANJO_RENUT_HOOK_RAW(sub_827DFF00) {  // Cars 2 ring SET_SHADER_CONSTANTS packet helper
  const u32 device = ctx.r3.u32, bank = ctx.r4.u32, arg5 = ctx.r5.u32, count = ctx.r6.u32;
  ::banjo::renut_gpu::PreservedNonVolatiles banjo_keep_(ctx);
  __imp__sub_827DFF00(ctx, base);
  const u32 payload = ctx.r3.u32;
  {
    std::lock_guard lock(g_const_packets_mutex);
    g_const_packets.push_back({device, payload, bank, arg5, count});
  }
}
// Cars 2's fast texture bind (0x8232DFA8): it merges the texture header's fetch constant with a
// 6-word sampler override, writes the result into the render context, and pushes a ring
// SET_CONSTANT packet (0x827E0108). It never calls D3DDevice_SetTexture, so Renut's device
// fetch constant and texture pointer keep their old values unless we copy the words here.
BANJO_RENUT_HOOK_RAW(sub_8232DFA8) {
  const u32 slot = ctx.r3.u32;
  const u32 override_va = ctx.r4.u32;
  const u32 texture = ctx.r5.u32;
  ::banjo::renut_gpu::PreservedNonVolatiles banjo_keep_(ctx);
  __imp__sub_8232DFA8(ctx, base);
  const u32 thread0 = LoadU32(ctx.r13.u32);
  const u32 gctx = thread0 ? LoadU32(thread0 + 0xA0) : 0;
  const u32 device_va = gctx ? LoadU32(gctx + 0x50) : 0;
  if (slot >= d3d::kTextureFetchSlots || !device_va || !gctx)
    return;
  u32 words[6];
  for (u32 i = 0; i < 6; ++i)
    words[i] = texture ? LoadU32(gctx + 396u + i * 4u) : 0u;
  // 0x827E0108 converts the CPU base and mip addresses to GPU addresses when it writes the
  // ring packet; the device's fetch slot must hold the same converted words.
  words[1] = native::GpuAddress(words[1]);
  words[5] = native::GpuAddress(words[5]);
  native::Device dev = native::DeviceAt(device_va);
  if (!dev)
    return;
  for (u32 i = 0; i < 6; ++i)
    dev.SetW(native::off::TextureFetch + slot * 24u + i * 4u, words[i]);
  dev.SetW(native::off::Textures + slot * 4u, texture);
  dev.Dirty(3, uint64_t(1) << (31u - slot));
}
// Cars 2's stream fetch packet helper (0x827DFF88): writes a ring SET_CONSTANT packet (type 0x2D00)
// with the vertex fetch constants (address, size; two words each) of up to three streams from
// stream r4, read from up to three D3DVertexBuffer headers (Format at +0x18). The game never calls
// D3DDevice_SetStreamSource, so the device's vertex fetch constants keep their reset value and the
// 3D draws read no vertex data. Mirror the six words of the packet into the device's constants and
// the stream sources. The strides come from the shader's own bind (D3DVertexShader_Bind at 0x827F5B48);
// only a shader without one takes them from the device's declaration here (its packed vertex).
//
// The headers are two permanent ones in the render context (+420, +452): the game writes only the address
// into them, and their size stays 64 MB - 4 for every stream. With that size every stream reached over
// every memexport window (a wait for the GPU in the middle of each title frame) and over pages written
// all the time (no stream kept as a whole buffer). The mesh records know the real size (guest/stream_sizes.h).
namespace {
// The table of guest/stream_sizes.h: an address (high half) and its bytes in one 64-bit word a slot, never torn.
constexpr u32 kStreamSizeSlots = 1u << 14;
constexpr u32 kStreamSizeProbes = 8;
std::atomic<uint64_t> g_stream_sizes[kStreamSizeSlots];

inline u32 StreamSizeHome(u32 address) { return (address * 2654435761u) >> 18; }
}  // namespace

namespace renut::gpu {
void NoteStreamSize(u32 address, u32 bytes) {
  if (!address || !bytes || bytes > 0x3FFFFFCu)
    return;
  const uint64_t entry = uint64_t(address) << 32 | bytes;
  const u32 home = StreamSizeHome(address);
  for (u32 i = 0; i < kStreamSizeProbes; ++i) {
    auto &slot = g_stream_sizes[(home + i) & (kStreamSizeSlots - 1)];
    const uint64_t e = slot.load(std::memory_order_relaxed);
    if (e == entry)
      return;
    if (!e || u32(e >> 32) == address) {
      slot.store(entry, std::memory_order_relaxed);
      return;
    }
  }
  g_stream_sizes[home].store(entry, std::memory_order_relaxed);
}

u32 StreamSize(u32 address) {
  const u32 home = StreamSizeHome(address);
  for (u32 i = 0; i < kStreamSizeProbes; ++i) {
    const uint64_t e = g_stream_sizes[(home + i) & (kStreamSizeSlots - 1)].load(std::memory_order_relaxed);
    if (!e)
      return 0;
    if (u32(e >> 32) == address)
      return u32(e);
  }
  return 0;
}
}  // namespace renut::gpu

namespace {
u32 DeclElementBytes(u32 type) {
  switch (type & 0x3Fu) {  // Xenos vertex format (render/vertex_format.cpp GetFormatInfo)
  case 6: case 7: case 16: case 17: case 25: case 31: case 33: case 36:
    return 4;
  case 26: case 32: case 34: case 37:
    return 8;
  case 57:
    return 12;
  case 35: case 38:
    return 16;
  default:
    return 0;
  }
}
}  // namespace
BANJO_RENUT_HOOK_RAW(sub_827DFF88) {
  const u32 device_va = ctx.r3.u32;
  const u32 stream = ctx.r4.u32;
  const u32 vbs[3] = {ctx.r5.u32, ctx.r7.u32, ctx.r9.u32};
  ::banjo::renut_gpu::PreservedNonVolatiles banjo_keep_(ctx);
  __imp__sub_827DFF88(ctx, base);
  // The ring as the call left it, at the last of the four words that close the packet: the call may have moved to a new
  // ring segment before it wrote (0x827E56B0), so the words are found from their end.
  const u32 ring = device_va ? LoadU32(device_va + native::off::Ring) : 0;
  if (!ring || stream >= 16)
    return;
  native::Device dev = native::DeviceAt(device_va);
  if (!dev)
    return;
  u32 words[6];
  for (u32 i = 0; i < 6; ++i)
    words[i] = LoadU32(ring - 36u + i * 4u);
  const u32 first = ((95u - stream) / 3u) * 3u;
  for (u32 j = 0; j < 3; ++j) {
    const u32 index = first + j;
    if (index < d3d::kFirstVertexFetchIndex || index > 95)
      continue;
    const u32 slot = index - d3d::kFirstVertexFetchIndex;
    u32 size_word = words[j * 2 + 1];
    if (const u32 bytes = StreamSize(words[j * 2] & ~3u))
      size_word = (size_word & ~0x3FFFFFCu) | (bytes & 0x3FFFFFCu);
    dev.SetW(native::off::VertexFetch + slot * 8u, words[j * 2]);
    dev.SetW(native::off::VertexFetch + slot * 8u + 4u, size_word);
    dev.Dirty(3, uint64_t(1) << (31u - index / 3u));
  }
  // Stream sources: GetStreamSource reads the vertex buffer header's CPU base and size from them.
  for (u32 j = 0; j < 3; ++j) {
    const u32 s = stream + j;
    if (s < 16 && vbs[j])
      dev.SetW(native::off::StreamSources + s * 4u, vbs[j]);
  }
  // Stream strides, for a shader without a bind of its own (sub_8235A808 leaves its declaration on the device):
  // from the declaration's elements per stream (packed vertex).
  const u32 decl_va = dev.W(d3d::kDeviceOffsetVertexDeclaration);
  const auto *decl = FindRecord<VertexDeclarationRecord>(decl_va, RecordKind::VertexDeclaration);
  for (u32 j = 0; j < 3; ++j) {
    const u32 s = stream + j;
    if (s >= 16)
      continue;
    u32 stride = 0;
    if (decl) {
      stride = decl->layout.streams[s].guest_vertex_bytes;
      if (!stride) {
        for (const GuestVertexElement &e : decl->elements) {
          if (u32(e.Stream) != s)
            continue;
          const u32 bytes = DeclElementBytes(u32(e.Type));
          if (bytes)
            stride = std::max(stride, u32(e.Offset) + bytes);
        }
      }
    }
    if (!vbs[j])
      continue;
    if (stride && stride <= 1020 && (stride & 3u) == 0) {
      dev.SetB(native::off::StreamStrides + s, u8(stride / 4u));
      dev.Dirty(2, 0x80000);
    }
  }
}
// Cars 2 (2026-12-24): the mesh record builder (0x82349D08, r3 the mesh). The record it returns (mesh + 128) has the
// address of up to two vertex streams (+4, +8) with their strides (+16, +18, halfwords), and the source stream of a
// skinned mesh's memexport pass (+52, stride +56, vertices +64). Each stream's data block ([mesh + 260][i]) has its
// vertex count at +20 (the game's own size of a block, 0x8233C648, is that times the stride).
BANJO_RENUT_HOOK_RAW(sub_82349D08) {
  const u32 mesh = ctx.r3.u32;
  ::banjo::renut_gpu::PreservedNonVolatiles banjo_keep_(ctx);
  __imp__sub_82349D08(ctx, base);
  const u32 record = ctx.r3.u32;
  if (!mesh || !record)
    return;
  const u32 streams = std::min((LoadU32(mesh + 232u) >> 24) & 0x7Fu, 2u);
  const u32 blocks = LoadU32(mesh + 260u);
  const u32 strides = LoadU32(record + 16u);
  for (u32 i = 0; i < streams && blocks; ++i) {
    const u32 block = LoadU32(blocks + i * 4u), address = LoadU32(record + 4u + i * 4u);
    if (block && address)
      NoteStreamSize(d3d::CpuToGpuAddress(address), LoadU32(block + 20u) * (i ? strides & 0xFFFFu : strides >> 16));
  }
  if (const u32 source = LoadU32(mesh + 284u) ? LoadU32(record + 52u) : 0)
    NoteStreamSize(d3d::CpuToGpuAddress(source), LoadU32(record + 64u) * (LoadU32(record + 56u) >> 16));
}
// asura-nx: HRESULT D3DDevice_BeginIndexedVertices(D3DDevice*, D3DPRIMITIVETYPE, INT BaseVertexIndex, UINT NumVertices,
//     UINT IndexCount, D3DFORMAT IndexDataFormat, UINT VertexStreamZeroStride, void **ppIndexData, void **ppVertexData):
// r3-r10 and the ninth argument at sp+84. The vertices and the indices go to the device's scratch (indices after the
// vertices, 16-byte aligned) and the draw is deferred like BeginVertices'; the inline end is EndIndexedVertices.
// Katamari's XDK: not found here. A port binds it at its address with BANJO_RENUT_HOOK_RAW (asura-nx: sub_82999080).
// (Unlike BeginVertices, asura-nx's form does not record into a command buffer being recorded.)
// deadpool-nx (8c90b5ca): its BeginIndexedVertices recorded a draw inside a command buffer being recorded, as
// BeginVertices does here (RecordDeferredDraw, its indices copied at the device's next hooked call with its vertices).
REXCVAR_DEFINE_BOOL(deadpool_begin_indexed_record, true, "Banjo/Enhancements",
                    "deadpool-nx: a BeginIndexedVertices draw (a port that binds the hook) made while the device records "
                    "a command buffer goes into that buffer, as BeginVertices' does. false: queued at once, as "
                    "asura-nx's form (and the console never) does")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);
BANJO_RENUT_UNHOOKED_HOOK_RAW(sub_BeginIndexedVertices) {
  const u32 device = ctx.r3.u32;
  const u32 primitive = ctx.r4.u32;
  const i32 base_vertex = i32(ctx.r5.u32);
  const u32 num_vertices = ctx.r6.u32;
  const u32 index_count = ctx.r7.u32;
  const u32 index_format = ctx.r8.u32;
  const u32 stride = ctx.r9.u32;
  const u32 pp_index_data = ctx.r10.u32;
  const u32 pp_vertex_data = LoadU32(ctx.r1.u32 + 84u);
  const bool indices_32 = (index_format & 4u) != 0;  // D3DFMT_INDEX32
  const u64 vert_bytes = u64(num_vertices) * stride;
  const u64 idx_bytes = u64(index_count) * (indices_32 ? 4u : 2u);
  const u64 vert_aligned = (vert_bytes + 15ull) & ~15ull;
  const u64 idx_padded = (idx_bytes + 3ull) & ~3ull;
  if (!vert_bytes || !idx_bytes || vert_aligned + idx_padded > VerticesScratchSize()) {
    if (pp_index_data)
      StoreU32(pp_index_data, 0);
    if (pp_vertex_data)
      StoreU32(pp_vertex_data, 0);
    ctx.r3.u64 = kE_OUTOFMEMORY;
    return;
  }
  const u32 scratch = VerticesScratch(device);
  if (!scratch) {
    if (pp_index_data)
      StoreU32(pp_index_data, 0);
    if (pp_vertex_data)
      StoreU32(pp_vertex_data, 0);
    ctx.r3.u64 = kE_OUTOFMEMORY;
    return;
  }
  StoreU32(device + d3d::kDeviceOffsetVerticesRingEnd,
           LoadU32(device + u32(offsetof(d3d::Device, m_pRing))));
  const u32 vert_scratch = scratch;
  const u32 idx_scratch = scratch + u32(vert_aligned);
  if (pp_index_data)
    StoreU32(pp_index_data, idx_scratch);
  if (pp_vertex_data)
    StoreU32(pp_vertex_data, vert_scratch);
  DrawCall call;
  call.primitive = primitive;
  call.indexed = true;
  call.base_vertex = base_vertex;
  call.count = index_count;
  call.up_vertices = GuestPtr<const u8>(vert_scratch);
  call.up_stride = stride;
  call.up_vertex_count = num_vertices;
  call.up_indices = GuestPtr<const u8>(idx_scratch);
  call.up_indices_32 = indices_32;
  static const bool record = REXCVAR_GET(deadpool_begin_indexed_record);
  if (record && IsRecordingCommandBuffer(device))
    RecordDeferredDraw(device, call, call.up_vertices, u32(vert_bytes), call.up_indices, u32(idx_bytes));
  else if (Active())
    QueueDeferredDraw(device, call, call.up_vertices, u32(vert_bytes), call.up_indices, u32(idx_bytes));
  else
    FlushDeferredVertices(device);
  ctx.r3.u64 = 0;
}
BANJO_RENUT_HOOK(sub_827F89D0, D3DDevice_ClearF_hook);  // D3DDevice_ClearF  // katamari-nx: N&B sub_8224F110, D3DDevice_ClearF: sig 0.71/0.40; reads the targets +12432.. and tiling surfaces +12720.. as N&B +12448 / +12736  // cars2: 824F3248->827F89D0
BANJO_RENUT_HOOK(sub_827F8B08, D3DDevice_Clear_hook);  // D3DDevice_Clear  // katamari-nx: N&B sub_8224F238, signature 0.84 (next 0.36)  // cars2: 824F3370->827F8B08
BANJO_RENUT_HOOK(sub_827F7840, D3DDevice_Resolve_hook);  // D3DDevice_Resolve  // katamari-nx: N&B sub_821FC7A0, signature 0.78 (next 0.33)  // cars2: 824F12B8->827F7840
BANJO_RENUT_UNHOOKED_HOOK_SHARED(sub_82246798, D3DDevice_BeginTiling_hook);  // D3DDevice_BeginTiling: N&B's update form, see below
BANJO_RENUT_UNHOOKED_HOOK(sub_821E17C0, D3DDevice_EndTiling_hook);  // D3DDevice_EndTiling: N&B's update form, see below
// katamari-nx (2026-10-30): XDK 2.0.5632's BeginTiling (sub_824EFBC8: it stores the count at TileCount +0x31C4 and
// the targets at TilingSurfaces +0x31B0, where the zones put N&B's fields; the game calls it at 0x8271E62C) and
// EndTiling (sub_824F0150: sig 0.66/0.36, resolves through Resolve sub_824F12B8; called at 0x8272F2E0..0x8272F384),
// with their full arguments read from the registers (the float argument takes r8's place: ClearStencil is r9).
BANJO_RENUT_HOOK_RAW(sub_827F8EB8) {  // cars2: 824EFBC8->827F8EB8
  BeginTilingImpl(ctx.r3.u32, ctx.r5.u32, ctx.r6.u32, ctx.r7.u32, ctx.r4.u32, float(ctx.f1.f64), ctx.r9.u32);
}
BANJO_RENUT_HOOK_RAW(sub_827F9520) {  // cars2: 824F0150->827F9520
  ctx.r3.u64 = EndTilingImpl(ctx.r3.u32, true, ctx.r4.u32, ctx.r5.u32, ctx.r6.u32, ctx.r7.u32, float(ctx.f1.f64),
                             ctx.r9.u32, ctx.r10.u32);
}
BANJO_RENUT_UNHOOKED_HOOK_SHARED(sub_82237FE8, D3DDevice_BeginExport_hook);  // D3DDevice_BeginExport  // katamari-nx: not hooked (D3DDevice_BeginExport: XDK 2.0.5632 has no memexport functions (as feedingfrenzy2-nx found for 6534))
BANJO_RENUT_UNHOOKED_HOOK_SHARED(sub_82237D80, D3DDevice_EndExport_hook);  // D3DDevice_EndExport  // katamari-nx: not hooked (D3DDevice_EndExport: as above)
BANJO_RENUT_UNHOOKED_HOOK(sub_824E9428, D3DDevice_Present_hook);  // D3DDevice_Present  // katamari-nx: N&B sub_826352B8, D3DDevice_Present: SynchronizeToPresentationInterval sub_824E89E8, Resolve sub_824F12B8, KickOff sub_824E0298, then Swap sub_824E8E90; sig 0.43/0.26  // cars2: not hooked
BANJO_RENUT_HOOK_RAW(sub_8235A808) {  // Cars 2 game shader-bind helper (handle in r3)
  // The cached shader-state entry (0x8235A568) holds the vertex shader at +8 and the declaration it was bound to at
  // +12. Its fast shader-pair setter never writes the device's declaration slot; the game's slow path beside it sets
  // no declaration (0x827E7E68 with 0), so the draw fetches as the shader was bound (D3DVertexShader_Bind: declaration
  // and strides). The same here; a shader without a recorded bind gets the entry's declaration.
  {
    const u32 handle = ctx.r3.u32 & 0xFFFFu;
    const u32 thread0 = LoadU32(ctx.r13.u32);
    const u32 gctx = thread0 ? LoadU32(thread0 + 0xA0) : 0;
    const u32 dev_va = gctx ? LoadU32(gctx + 0x50) : 0;
    const u32 gbase = LoadU32(0x82CAC844);
    const u32 entry = gbase ? gbase + 0x14F6C + handle * 20 : 0;
    const u32 decl = entry ? LoadU32(entry + 12) : 0;
    if (dev_va && decl)
      native::SetVertexDeclaration(native::DeviceAt(dev_va), LastBindingOf(LoadU32(entry + 8)) ? 0u : decl);
  }
  ::banjo::renut_gpu::PreservedNonVolatiles banjo_keep_(ctx);
  __imp__sub_8235A808(ctx, base);
}
BANJO_RENUT_HOOK(sub_827E0368, FastShaderPair_hook);  // Cars 2 fast shader-pair setter (called by 0x8235A808)
BANJO_RENUT_HOOK(sub_827E7C98, D3DDevice_SetVertexShader_hook);  // D3DDevice_SetVertexShader  // katamari-nx: N&B sub_821F90D8, signature 0.87 (next 0.75)  // cars2: 824D4930->827E7C98
BANJO_RENUT_HOOK(sub_827E7AD8, D3DDevice_SetPixelShader_hook);  // D3DDevice_SetPixelShader  // katamari-nx: N&B sub_821F58A8, signature 0.85 (next 0.73)  // cars2: 824D4630->827E7AD8
