// SPDX-License-Identifier: Apache-2.0
// payload_codec.cpp — thread-local scratch + facade over convert().
#include "payload_codec.h"

#include <array>
#include <cstdint>

namespace {

// One scratch buffer per thread. Allocated once on first use, reused for every
// subsequent conversion on that thread. No per-message allocation.
thread_local std::array<std::uint8_t, kPayloadScratchBytes> g_scratch{};

}  // namespace

std::uint8_t* payload_scratch() noexcept {
    return g_scratch.data();
}

ConvertResult convert_payload(ByteView src, SignalType src_type, SignalType dst_type,
                             float scale, ByteOrder order) noexcept {
    return convert(src, src_type, dst_type, g_scratch.data(), g_scratch.size(), scale, order);
}