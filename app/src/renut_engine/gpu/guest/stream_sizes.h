/**
 * @file    gpu/guest/stream_sizes.h
 * @brief   Cars 2: the size of each vertex buffer the game draws from, by its GPU address.
 *
 * The game never tells D3D how large a vertex buffer is. It draws with two permanent buffer headers whose size stays
 * 64 MB - 4 (0x8232DF38), and it declares the memexport window of a skinned mesh as its index count times the stride
 * (0x82349D08), several times the buffer. Taken as they are, those sizes make streams and windows reach over memory
 * that is not theirs, and every such overlap is a wait for the GPU or a copy not kept. The mesh records know the real
 * sizes: hooks/draw.cpp notes them here as the game builds the records, and the stream hook and the renderer's memexport
 * windows are cut to them.
 */
#pragma once

#include <rex/types.h>

namespace renut::gpu {

/// The bytes of the vertex buffer at 'gpu_address'. Any thread, no lock.
void NoteStreamSize(u32 gpu_address, u32 bytes);

/// Those bytes, or 0 for an address no mesh record named (the size the game gave stands).
u32 StreamSize(u32 gpu_address);

} // namespace renut::gpu
