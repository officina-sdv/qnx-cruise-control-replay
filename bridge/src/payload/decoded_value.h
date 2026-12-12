// SPDX-License-Identifier: Apache-2.0
// decoded_value.h — no-allocation intermediate for source->dest conversion.
//
// `decode()` turns source bytes (per the source SignalType) into a DecodedValue;
// `encode()` turns a DecodedValue into destination bytes (per the dst
// SignalType). The intermediate is a small tagged union held by value — never
// allocates. String sources are stored as a borrowed std::string_view (zero
// copy until a typed destination forces a parse).
//
// Scalar categories hold their widest representation so a uint8/int64/float can
// all round-trip through one value:
//   - unsigned integers -> UInt (uint64)
//   - signed integers   -> SInt (int64)
//   - floats            -> Float (double; F32 widened losslessly)
//   - bool              -> Bool
//   - string source     -> StrView (borrow)
#pragma once

#include <cstdint>
#include <string_view>

struct DecodedValue {
    enum class Kind : std::uint8_t {
        None,
        Bool,
        UInt,    // unsigned integer (any width)
        SInt,    // signed integer (any width)
        Float,   // floating point (F32 widened to double)
        StrView, // borrowed source string (no allocation)
    };

    Kind kind{Kind::None};
    bool b{false};
    std::uint64_t u{0};
    std::int64_t i{0};
    double f{0.0};
    std::string_view sv{};

    static DecodedValue of_bool(bool x) noexcept {
        DecodedValue v; v.kind = Kind::Bool; v.b = x; return v;
    }
    static DecodedValue of_uint(std::uint64_t x) noexcept {
        DecodedValue v; v.kind = Kind::UInt; v.u = x; return v;
    }
    static DecodedValue of_sint(std::int64_t x) noexcept {
        DecodedValue v; v.kind = Kind::SInt; v.i = x; return v;
    }
    static DecodedValue of_float(double x) noexcept {
        DecodedValue v; v.kind = Kind::Float; v.f = x; return v;
    }
    static DecodedValue of_str(std::string_view x) noexcept {
        DecodedValue v; v.kind = Kind::StrView; v.sv = x; return v;
    }
};