// SPDX-License-Identifier: Apache-2.0
// test_convert.cpp — self-contained unit tests for the payload conversion engine.
//
// No external test framework, no zenoh/vsomeip. A tiny ASSERT-* harness counts
// failures and returns non-zero from main() on any failure. Registered with
// CTest via add_test in the top-level CMakeLists.
//
// The engine supports TWO byte orders for typed scalars (>=2 bytes), both always
// compiled in and selectable per route via ByteOrder:
//   - ByteOrder::Native    (host, little-endian on x86_64) — the DEFAULT, matches
//                           the original bridge's memcpy(&value).
//   - ByteOrder::BigEndian (network byte order, proper SOME/IP) — selectable when
//                           an ECU expects big-endian scalars.
// Strings and same-type passthrough are byte-order-independent. This file asserts
// BOTH orders so a regression in either is caught.
//
// Build: see tests/README.md (links only src/payload/*.cpp).
#include "../../src/payload/payload_codec.h"
#include "../../src/payload/signal_type.h"

#include <cstdint>
#include <cstring>
#include <iostream>
#include <string>
#include <string_view>
#include <vector>

namespace {

int g_failures = 0;
int g_checks = 0;

#define CHECK(cond)                                                     \
    do {                                                                \
        ++g_checks;                                                     \
        if (!(cond)) {                                                  \
            ++g_failures;                                               \
            std::cerr << "FAIL " << __FILE__ << ':' << __LINE__          \
                      << "  " #cond "\n";                              \
        }                                                               \
    } while (0)

#define CHECK_EQ(a, b)                                                  \
    do {                                                                \
        ++g_checks;                                                     \
        if (!((a) == (b))) {                                            \
            ++g_failures;                                               \
            std::cerr << "FAIL " << __FILE__ << ':' << __LINE__          \
                      << "  " #a " != " #b "\n";                        \
        }                                                               \
    } while (0)

using Bytes = std::vector<std::uint8_t>;

ByteView view(const Bytes& b) noexcept {
    return ByteView(b.data(), b.size());
}

Bytes to_bytes(std::string_view s) noexcept {
    return Bytes(s.begin(), s.end());
}

std::string to_string(const ByteView& bv) noexcept {
    return std::string(reinterpret_cast<const char*>(bv.data), bv.size);
}

const char* err_name(ConvertErr e) {
    switch (e) {
        case ConvertErr::Ok: return "Ok";
        case ConvertErr::ParseError: return "ParseError";
        case ConvertErr::RangeError: return "RangeError";
        case ConvertErr::TrailingChars: return "TrailingChars";
        case ConvertErr::SrcSizeMismatch: return "SrcSizeMismatch";
        case ConvertErr::Truncation: return "Truncation";
        case ConvertErr::BadBoolToken: return "BadBoolToken";
    }
    return "?";
}

// ---- parse_signal_type ----
void test_parse_signal_type() {
    CHECK_EQ(parse_signal_type("string"),  SignalType::Str);
    CHECK_EQ(parse_signal_type("str"),     SignalType::Str);
    CHECK_EQ(parse_signal_type("uint8"),   SignalType::U8);
    CHECK_EQ(parse_signal_type("u8"),      SignalType::U8);
    CHECK_EQ(parse_signal_type("uint16"),  SignalType::U16);
    CHECK_EQ(parse_signal_type("uint32"),  SignalType::U32);
    CHECK_EQ(parse_signal_type("uint64"),  SignalType::U64);
    CHECK_EQ(parse_signal_type("int16"),   SignalType::I16);
    CHECK_EQ(parse_signal_type("int32"),   SignalType::I32);
    CHECK_EQ(parse_signal_type("int64"),   SignalType::I64);
    CHECK_EQ(parse_signal_type("float"),   SignalType::F32);
    CHECK_EQ(parse_signal_type("f32"),     SignalType::F32);
    CHECK_EQ(parse_signal_type("double"),  SignalType::F64);
    CHECK_EQ(parse_signal_type("bool"),    SignalType::Bool);
    // unknown -> Str (passthrough), never throws
    CHECK_EQ(parse_signal_type(""),        SignalType::Str);
    CHECK_EQ(parse_signal_type("nonsense"),SignalType::Str);
}

// ---- same-type zero-copy borrow (byte-order-independent: raw bytes untouched) ----
void test_same_type_passthrough() {
    for (auto t : {SignalType::Str, SignalType::U8, SignalType::U16,
                   SignalType::U32, SignalType::U64, SignalType::I16,
                   SignalType::I32, SignalType::I64, SignalType::F32,
                   SignalType::F64, SignalType::Bool}) {
        Bytes src = {0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08};
        // passthrough is identical under either byte order
        for (auto o : {ByteOrder::Native, ByteOrder::BigEndian}) {
            auto r = convert_payload(view(src), t, t, 1.0f, o);
            CHECK_EQ(r.err, ConvertErr::Ok);
            // same-type borrows the source pointer (zero copy)
            CHECK(r.bytes.data == src.data());
            CHECK_EQ(r.bytes.size, src.size());
        }
    }
}

// ---- z2S conversions: string -> typed scalar ----
// Single-byte types (U8, Bool) are byte-order-independent.
void test_string_to_uint8() {
    Bytes src = to_bytes("32");
    for (auto o : {ByteOrder::Native, ByteOrder::BigEndian}) {
        auto r = convert_payload(view(src), SignalType::Str, SignalType::U8, 1.0f, o);
        CHECK_EQ(r.err, ConvertErr::Ok);
        CHECK_EQ(r.bytes.size, std::size_t(1));
        CHECK_EQ(r.bytes.data[0], std::uint8_t(0x20));  // 32 == 0x20
    }
}

void test_string_to_uint8_quoted() {
    Bytes src = to_bytes("  \"32\"  ");
    auto r = convert_payload(view(src), SignalType::Str, SignalType::U8, 1.0f, ByteOrder::Native);
    CHECK_EQ(r.err, ConvertErr::Ok);
    CHECK_EQ(r.bytes.data[0], std::uint8_t(0x20));
}

// int32 "-123456" = 0xFFFE1DC0. Native LE: C0 1D FE FF.  Big-endian: FF FE 1D C0.
void test_string_to_int32_native() {
    Bytes src = to_bytes("-123456");
    auto r = convert_payload(view(src), SignalType::Str, SignalType::I32, 1.0f, ByteOrder::Native);
    CHECK_EQ(r.err, ConvertErr::Ok);
    CHECK_EQ(r.bytes.size, std::size_t(4));
    CHECK_EQ(r.bytes.data[0], std::uint8_t(0xC0));
    CHECK_EQ(r.bytes.data[1], std::uint8_t(0x1D));
    CHECK_EQ(r.bytes.data[2], std::uint8_t(0xFE));
    CHECK_EQ(r.bytes.data[3], std::uint8_t(0xFF));
}
void test_string_to_int32_big() {
    Bytes src = to_bytes("-123456");
    auto r = convert_payload(view(src), SignalType::Str, SignalType::I32, 1.0f, ByteOrder::BigEndian);
    CHECK_EQ(r.err, ConvertErr::Ok);
    CHECK_EQ(r.bytes.size, std::size_t(4));
    CHECK_EQ(r.bytes.data[0], std::uint8_t(0xFF));
    CHECK_EQ(r.bytes.data[1], std::uint8_t(0xFE));
    CHECK_EQ(r.bytes.data[2], std::uint8_t(0x1D));
    CHECK_EQ(r.bytes.data[3], std::uint8_t(0xC0));
}

// float32 12.5f = 0x41480000. Native LE: 00 00 48 41.  Big-endian: 41 48 00 00.
void test_string_to_float32_native() {
    Bytes src = to_bytes("12.5");
    auto r = convert_payload(view(src), SignalType::Str, SignalType::F32, 1.0f, ByteOrder::Native);
    CHECK_EQ(r.err, ConvertErr::Ok);
    CHECK_EQ(r.bytes.size, std::size_t(4));
    CHECK_EQ(r.bytes.data[0], std::uint8_t(0x00));
    CHECK_EQ(r.bytes.data[1], std::uint8_t(0x00));
    CHECK_EQ(r.bytes.data[2], std::uint8_t(0x48));
    CHECK_EQ(r.bytes.data[3], std::uint8_t(0x41));
}
void test_string_to_float32_big() {
    Bytes src = to_bytes("12.5");
    auto r = convert_payload(view(src), SignalType::Str, SignalType::F32, 1.0f, ByteOrder::BigEndian);
    CHECK_EQ(r.err, ConvertErr::Ok);
    CHECK_EQ(r.bytes.size, std::size_t(4));
    CHECK_EQ(r.bytes.data[0], std::uint8_t(0x41));
    CHECK_EQ(r.bytes.data[1], std::uint8_t(0x48));
    CHECK_EQ(r.bytes.data[2], std::uint8_t(0x00));
    CHECK_EQ(r.bytes.data[3], std::uint8_t(0x00));
}

void test_string_to_bool() {
    for (const char* tok : {"true", "TRUE", "True", "1", "on", "yes", "ON"}) {
        Bytes src = to_bytes(tok);
        auto r = convert_payload(view(src), SignalType::Str, SignalType::Bool, 1.0f, ByteOrder::Native);
        CHECK_EQ(r.err, ConvertErr::Ok);
        CHECK_EQ(r.bytes.size, std::size_t(1));
        CHECK_EQ(r.bytes.data[0], std::uint8_t(1));
    }
    for (const char* tok : {"false", "FALSE", "0", "off", "no", "OFF"}) {
        Bytes src = to_bytes(tok);
        auto r = convert_payload(view(src), SignalType::Str, SignalType::Bool, 1.0f, ByteOrder::Native);
        CHECK_EQ(r.err, ConvertErr::Ok);
        CHECK_EQ(r.bytes.size, std::size_t(1));
        CHECK_EQ(r.bytes.data[0], std::uint8_t(0));
    }
}

// ---- scale on float ----
// clock_status: "2.0" s -> ms via scale=1000 -> 2000.0f = 0x44FA0000.
// Native LE: 00 00 FA 44.  Big-endian: 44 FA 00 00.
void test_scale_float32_native() {
    Bytes src = to_bytes("2.0");
    auto r = convert_payload(view(src), SignalType::Str, SignalType::F32, 1000.0f, ByteOrder::Native);
    CHECK_EQ(r.err, ConvertErr::Ok);
    CHECK_EQ(r.bytes.size, std::size_t(4));
    CHECK_EQ(r.bytes.data[0], std::uint8_t(0x00));
    CHECK_EQ(r.bytes.data[1], std::uint8_t(0x00));
    CHECK_EQ(r.bytes.data[2], std::uint8_t(0xFA));
    CHECK_EQ(r.bytes.data[3], std::uint8_t(0x44));
}
void test_scale_float32_big() {
    Bytes src = to_bytes("2.0");
    auto r = convert_payload(view(src), SignalType::Str, SignalType::F32, 1000.0f, ByteOrder::BigEndian);
    CHECK_EQ(r.err, ConvertErr::Ok);
    CHECK_EQ(r.bytes.size, std::size_t(4));
    CHECK_EQ(r.bytes.data[0], std::uint8_t(0x44));
    CHECK_EQ(r.bytes.data[1], std::uint8_t(0xFA));
    CHECK_EQ(r.bytes.data[2], std::uint8_t(0x00));
    CHECK_EQ(r.bytes.data[3], std::uint8_t(0x00));
}

// ---- S2Z conversions (typed -> string) ----
// Source float32 bytes must be interpreted in the SAME order the route uses.
void test_float32_to_string_native() {
    Bytes src = {0x00, 0x00, 0x48, 0x41};  // 12.5f in native LE
    auto r = convert_payload(view(src), SignalType::F32, SignalType::Str, 1.0f, ByteOrder::Native);
    CHECK_EQ(r.err, ConvertErr::Ok);
    CHECK_EQ(to_string(r.bytes), std::string("12.5"));
}
void test_float32_to_string_big() {
    Bytes src = {0x41, 0x48, 0x00, 0x00};  // 12.5f in big-endian
    auto r = convert_payload(view(src), SignalType::F32, SignalType::Str, 1.0f, ByteOrder::BigEndian);
    CHECK_EQ(r.err, ConvertErr::Ok);
    CHECK_EQ(to_string(r.bytes), std::string("12.5"));
}

void test_uint8_to_string() {
    Bytes src = {0x20};  // 32
    auto r = convert_payload(view(src), SignalType::U8, SignalType::Str, 1.0f, ByteOrder::Native);
    CHECK_EQ(r.err, ConvertErr::Ok);
    CHECK_EQ(to_string(r.bytes), std::string("32"));
}

void test_bool_to_string() {
    Bytes src = {0x01};
    auto r = convert_payload(view(src), SignalType::Bool, SignalType::Str, 1.0f, ByteOrder::Native);
    CHECK_EQ(r.err, ConvertErr::Ok);
    CHECK_EQ(to_string(r.bytes), std::string("true"));
    Bytes src0 = {0x00};
    auto r0 = convert_payload(view(src0), SignalType::Bool, SignalType::Str, 1.0f, ByteOrder::Native);
    CHECK_EQ(r0.err, ConvertErr::Ok);
    CHECK_EQ(to_string(r0.bytes), std::string("false"));
}

void test_float64_passthrough() {
    // same-type float64 borrow (byte-order-independent)
    Bytes src = {0x40, 0x09, 0x21, 0xFB, 0x54, 0x44, 0x2D, 0x18};  // pi (BE layout)
    for (auto o : {ByteOrder::Native, ByteOrder::BigEndian}) {
        auto r = convert_payload(view(src), SignalType::F64, SignalType::F64, 1.0f, o);
        CHECK_EQ(r.err, ConvertErr::Ok);
        CHECK(r.bytes.data == src.data());
        CHECK_EQ(r.bytes.size, std::size_t(8));
    }
}

// ---- round trip string -> f32 -> string (order-agnostic: src is string) ----
void test_round_trip_float() {
    Bytes src = to_bytes("3.14");
    auto r1 = convert_payload(view(src), SignalType::Str, SignalType::F32, 1.0f, ByteOrder::Native);
    CHECK_EQ(r1.err, ConvertErr::Ok);
    CHECK_EQ(r1.bytes.size, std::size_t(4));
    auto r2 = convert_payload(r1.bytes, SignalType::F32, SignalType::Str, 1.0f, ByteOrder::Native);
    CHECK_EQ(r2.err, ConvertErr::Ok);
    // f32(3.14) round-trips to a string starting with "3.14"
    std::string s = to_string(r2.bytes);
    CHECK(s.rfind("3.14", 0) == 0);
}

// ---- error cases ----
void test_range_error() {
    Bytes src = to_bytes("999");
    auto r = convert_payload(view(src), SignalType::Str, SignalType::U8, 1.0f, ByteOrder::Native);
    CHECK_EQ(r.err, ConvertErr::RangeError);
}

void test_trailing_chars() {
    Bytes src = to_bytes("32x");
    auto r = convert_payload(view(src), SignalType::Str, SignalType::U8, 1.0f, ByteOrder::Native);
    CHECK_EQ(r.err, ConvertErr::TrailingChars);
}

void test_parse_error() {
    Bytes src = to_bytes("abc");
    auto r = convert_payload(view(src), SignalType::Str, SignalType::U8, 1.0f, ByteOrder::Native);
    CHECK_EQ(r.err, ConvertErr::ParseError);
}

void test_bad_bool_token() {
    Bytes src = to_bytes("maybe");
    auto r = convert_payload(view(src), SignalType::Str, SignalType::Bool, 1.0f, ByteOrder::Native);
    CHECK_EQ(r.err, ConvertErr::BadBoolToken);
}

void test_src_size_mismatch() {
    // U16 expects 2 bytes; feed 1
    Bytes src = {0x01};
    auto r = convert_payload(view(src), SignalType::U16, SignalType::Str, 1.0f, ByteOrder::Native);
    CHECK_EQ(r.err, ConvertErr::SrcSizeMismatch);
}

// ---- typed wire order, both byte orders ----
// uint32 16909060 = 0x01020304. Native LE: 04 03 02 01.  Big-endian: 01 02 03 04.
void test_uint32_native() {
    Bytes src = to_bytes("16909060");
    auto r = convert_payload(view(src), SignalType::Str, SignalType::U32, 1.0f, ByteOrder::Native);
    CHECK_EQ(r.err, ConvertErr::Ok);
    CHECK_EQ(r.bytes.size, std::size_t(4));
    CHECK_EQ(r.bytes.data[0], std::uint8_t(0x04));
    CHECK_EQ(r.bytes.data[1], std::uint8_t(0x03));
    CHECK_EQ(r.bytes.data[2], std::uint8_t(0x02));
    CHECK_EQ(r.bytes.data[3], std::uint8_t(0x01));
}
void test_uint32_big() {
    Bytes src = to_bytes("16909060");
    auto r = convert_payload(view(src), SignalType::Str, SignalType::U32, 1.0f, ByteOrder::BigEndian);
    CHECK_EQ(r.err, ConvertErr::Ok);
    CHECK_EQ(r.bytes.size, std::size_t(4));
    CHECK_EQ(r.bytes.data[0], std::uint8_t(0x01));
    CHECK_EQ(r.bytes.data[1], std::uint8_t(0x02));
    CHECK_EQ(r.bytes.data[2], std::uint8_t(0x03));
    CHECK_EQ(r.bytes.data[3], std::uint8_t(0x04));
}

// uint16 4660 = 0x1234. Native LE: 34 12.  Big-endian: 12 34.
void test_uint16_native() {
    Bytes src = to_bytes("4660");
    auto r = convert_payload(view(src), SignalType::Str, SignalType::U16, 1.0f, ByteOrder::Native);
    CHECK_EQ(r.err, ConvertErr::Ok);
    CHECK_EQ(r.bytes.size, std::size_t(2));
    CHECK_EQ(r.bytes.data[0], std::uint8_t(0x34));
    CHECK_EQ(r.bytes.data[1], std::uint8_t(0x12));
}
void test_uint16_big() {
    Bytes src = to_bytes("4660");
    auto r = convert_payload(view(src), SignalType::Str, SignalType::U16, 1.0f, ByteOrder::BigEndian);
    CHECK_EQ(r.err, ConvertErr::Ok);
    CHECK_EQ(r.bytes.size, std::size_t(2));
    CHECK_EQ(r.bytes.data[0], std::uint8_t(0x12));
    CHECK_EQ(r.bytes.data[1], std::uint8_t(0x34));
}

// ---- thread-local scratch reuse: a second conversion overwrites the first ----
void test_scratch_reuse() {
    Bytes src = to_bytes("12.5");
    auto r1 = convert_payload(view(src), SignalType::Str, SignalType::F32, 1.0f, ByteOrder::Native);
    CHECK_EQ(r1.err, ConvertErr::Ok);
    // r1 borrows the thread-local scratch. A second cross-type call mutates it.
    Bytes src2 = to_bytes("99");
    auto r2 = convert_payload(view(src2), SignalType::Str, SignalType::U8, 1.0f, ByteOrder::Native);
    CHECK_EQ(r2.err, ConvertErr::Ok);
    CHECK_EQ(r2.bytes.data[0], std::uint8_t(0x63));  // 99
    // The contract: callers must consume r1 before a second call. Documented.
    (void)r1;
}

}  // namespace

int main() {
    test_parse_signal_type();
    test_same_type_passthrough();
    test_string_to_uint8();
    test_string_to_uint8_quoted();
    test_string_to_int32_native();
    test_string_to_int32_big();
    test_string_to_float32_native();
    test_string_to_float32_big();
    test_string_to_bool();
    test_scale_float32_native();
    test_scale_float32_big();
    test_float32_to_string_native();
    test_float32_to_string_big();
    test_uint8_to_string();
    test_bool_to_string();
    test_float64_passthrough();
    test_round_trip_float();
    test_range_error();
    test_trailing_chars();
    test_parse_error();
    test_bad_bool_token();
    test_src_size_mismatch();
    test_uint32_native();
    test_uint32_big();
    test_uint16_native();
    test_uint16_big();
    test_scratch_reuse();

    std::cout << "checks=" << g_checks << " failures=" << g_failures << "\n";
    return g_failures == 0 ? 0 : 1;
}