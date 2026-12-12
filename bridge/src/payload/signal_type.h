// SPDX-License-Identifier: Apache-2.0
// signal_type.h — the set of payload types the bridge can convert between.
//
// Each route in config/mapping.json declares two of these: `someip_type` and
// `zenoh_type`. The bridge converts a message from the source network's type to
// the destination network's type. Same type on both sides -> zero-copy
// passthrough; different types -> decode to a no-alloc DecodedValue and
// re-encode (see convert.h).
//
// Design notes (cpp-expert doctrine):
//  - Scoped enum (`enum class`) so enumerators do not implicitly convert to int
//    (ISO C++ [dcl.enum]; AUTOSAR A7-x). Underlying type fixed to uint8_t so the
//    type tag is one byte and cheap to carry through the message queue.
//  - `parse_signal_type` is constexpr + noexcept and runs ONLY at config load
//    time; the hot path carries the resolved enum, never the string.
//  - Fixed-width wire types (<cstdint>, ISO [cstdint.syn]) are the right types
//    for a big-endian SOME/IP wire.
#pragma once

#include <cstddef>
#include <cstdint>
#include <string_view>

enum class SignalType : std::uint8_t {
    Str,                       // variable-length bytes / ASCII string (passthrough)
    U8, U16, U32, U64,         // unsigned fixed-width integers
    I16, I32, I64,             // signed fixed-width integers (no int8: use U8/Str)
    F32, F64,                  // IEEE-754 float / double
    Bool,                      // single byte 0/1
};

// Resolve a mapping string to a SignalType at config load time.
// Unknown / empty -> Str (passthrough); the loader logs a warning so typos
// are visible. Never throws.
constexpr SignalType parse_signal_type(std::string_view s) noexcept {
    if (s == "str"    || s == "string")  return SignalType::Str;
    if (s == "uint8"  || s == "u8")      return SignalType::U8;
    if (s == "uint16" || s == "u16")     return SignalType::U16;
    if (s == "uint32" || s == "u32")     return SignalType::U32;
    if (s == "uint64" || s == "u64")     return SignalType::U64;
    if (s == "int16"  || s == "i16")     return SignalType::I16;
    if (s == "int32"  || s == "i32")     return SignalType::I32;
    if (s == "int64"  || s == "i64")     return SignalType::I64;
    if (s == "float"  || s == "f32" || s == "float32")  return SignalType::F32;
    if (s == "double" || s == "f64" || s == "float64")  return SignalType::F64;
    if (s == "bool")                      return SignalType::Bool;
    return SignalType::Str;
}

// Human-readable name for logs. Exhaustive switch (no default needed; the enum
// is closed).
constexpr const char* signal_type_name(SignalType t) noexcept {
    switch (t) {
        case SignalType::Str:  return "string";
        case SignalType::U8:   return "uint8";
        case SignalType::U16:   return "uint16";
        case SignalType::U32:   return "uint32";
        case SignalType::U64:   return "uint64";
        case SignalType::I16:   return "int16";
        case SignalType::I32:   return "int32";
        case SignalType::I64:   return "int64";
        case SignalType::F32:   return "float32";
        case SignalType::F64:   return "float64";
        case SignalType::Bool:  return "bool";
    }
    return "unknown";
}

constexpr bool is_string_type(SignalType t) noexcept  { return t == SignalType::Str; }
constexpr bool is_bool_type(SignalType t) noexcept    { return t == SignalType::Bool; }
constexpr bool is_float_type(SignalType t) noexcept {
    return t == SignalType::F32 || t == SignalType::F64;
}
constexpr bool is_uint_type(SignalType t) noexcept {
    return t == SignalType::U8 || t == SignalType::U16 ||
           t == SignalType::U32 || t == SignalType::U64;
}
constexpr bool is_int_type(SignalType t) noexcept {
    return t == SignalType::I16 || t == SignalType::I32 || t == SignalType::I64;
}
constexpr bool is_integer_type(SignalType t) noexcept { return is_uint_type(t) || is_int_type(t); }

// Fixed wire size in bytes for a typed signal. Str is variable-length -> 0.
constexpr std::size_t wire_size(SignalType t) noexcept {
    switch (t) {
        case SignalType::U8:
        case SignalType::Bool:  return 1;
        case SignalType::I16:
        case SignalType::U16:   return 2;
        case SignalType::I32:
        case SignalType::U32:
        case SignalType::F32:   return 4;
        case SignalType::I64:
        case SignalType::U64:
        case SignalType::F64:   return 8;
        case SignalType::Str:   return 0;
    }
    return 0;
}