// SPDX-License-Identifier: Apache-2.0
// byte_view.h — a non-owning view over raw payload bytes.
//
// C++17 substitute for std::span<const uint8_t>: a trivial, noexcept-constructed
// {pointer, size} pair. The bridge passes ByteViews around the hot path instead
// of copying std::vector<uint8_t>. The caller guarantees the referent outlives
// the view (ISO span/string_view non-ownership contract; [span.overview],
// [string.view]).
#pragma once

#include <cstddef>
#include <cstdint>

struct ByteView {
    const std::uint8_t* data{nullptr};
    std::size_t size{0};

    constexpr ByteView() noexcept = default;
    constexpr ByteView(const std::uint8_t* d, std::size_t s) noexcept
        : data(d), size(s) {}

    constexpr const std::uint8_t* begin() const noexcept { return data; }
    constexpr const std::uint8_t* end()   const noexcept { return data + size; }
    constexpr bool empty() const noexcept { return size == 0; }
};