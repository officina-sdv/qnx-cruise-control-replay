// SPDX-License-Identifier: Apache-2.0
// convert.cpp — payload conversion engine implementation.
//
// C++17, noexcept, no per-message allocation. Typed scalars are read/written in
// the route's configured byte order (ByteOrder): Native (host, little-endian on
// x86_64 — the DEFAULT, matching the original bridge's memcpy(&value) so ECUs
// receive the exact same bytes) or BigEndian (network byte order, proper SOME/IP;
// selectable per route). Both orders are always compiled in. Strings and
// same-type passthrough are untouched by byte order. See convert.h `ByteOrder`
// and docs/payload-typing-design.md "Byte order". Parsing uses std::from_chars
// (locale-independent, "Throws: Nothing." ISO [charconv.from.chars]); formatting
// uses std::to_chars. No std::string / std::stof / new / malloc on the hot path.
#include "convert.h"

#include <charconv>      // std::from_chars / std::to_chars (ISO [charconv])
#include <cmath>         // std::isfinite
#include <cstring>       // std::memcpy
#include <limits>        // std::numeric_limits
#include <system_error>  // std::errc

namespace {

// ---- whitespace + single-quote-layer trim, allocation-free ----
// Matches the previous zenohPayloadTo* helpers: skip surrounding whitespace and
// one layer of " or ' quotes. Adjusts the view in place; never allocates.
void trim_token(std::string_view& s) noexcept {
    while (!s.empty() &&
           (s.front() == ' ' || s.front() == '\t' || s.front() == '\n' ||
            s.front() == '\r')) {
        s.remove_prefix(1);
    }
    while (!s.empty() &&
           (s.back() == ' ' || s.back() == '\t' || s.back() == '\n' ||
            s.back() == '\r')) {
        s.remove_suffix(1);
    }
    if (s.size() >= 2 &&
        ((s.front() == '"' && s.back() == '"') ||
         (s.front() == '\'' && s.back() == '\''))) {
        s.remove_prefix(1);
        s.remove_suffix(1);
    }
}

bool ieq(std::string_view a, std::string_view b) noexcept {
    if (a.size() != b.size()) return false;
    for (std::size_t i = 0; i < a.size(); ++i) {
        char ca = a[i], cb = b[i];
        if (ca >= 'A' && ca <= 'Z') ca = static_cast<char>(ca - 'A' + 'a');
        if (cb >= 'A' && cb <= 'Z') cb = static_cast<char>(cb - 'A' + 'a');
        if (ca != cb) return false;
    }
    return true;
}

// ---- byte-order read/write helpers ----
//
// Two orders are always compiled in so the bridge can handle either without a
// code change — the per-route `byte_order` config selects which is used (see
// convert.h `ByteOrder` and docs/payload-typing-design.md "Byte order"):
//
//   * Native     — host byte order via std::memcpy (little-endian on x86_64).
//                  This is the DEFAULT and matches the original bridge's
//                  memcpy(&value), so external ECUs receive the exact same bytes.
//   * BigEndian  — network byte order via manual shifts (no htonl; C++17-safe,
//                  no std::bit_cast). Proper SOME/IP wire order; selectable when
//                  an ECU expects big-endian scalars.
//
// Aliasing via std::memcpy is well-defined (ISO [basic.lval]); signed values are
// reinterpreted through their unsigned bit pattern (two's complement).
template <typename T>
void put_native(std::uint8_t* out, T value) noexcept {
    using U = std::make_unsigned_t<T>;
    U u = static_cast<U>(value);  // two's-complement bit pattern; safe for signed
    std::memcpy(out, &u, sizeof(U));
}

template <typename T>
T get_native(const std::uint8_t* in) noexcept {
    using U = std::make_unsigned_t<T>;
    U u = 0;
    std::memcpy(&u, in, sizeof(U));
    return static_cast<T>(u);
}

// Big-endian (network byte order): most-significant byte first, via shifts.
// C++17-safe — no std::bit_cast / std::byteswap (C++23) and no POSIX htonl.
template <typename T>
void put_be(std::uint8_t* out, T value) noexcept {
    using U = std::make_unsigned_t<T>;
    U u = static_cast<U>(value);
    for (std::size_t i = 0; i < sizeof(U); ++i) {
        out[i] = static_cast<std::uint8_t>((u >> (8 * (sizeof(U) - 1 - i))) & 0xffu);
    }
}

template <typename T>
T get_be(const std::uint8_t* in) noexcept {
    using U = std::make_unsigned_t<T>;
    U u = 0;
    for (std::size_t i = 0; i < sizeof(U); ++i) {
        u = static_cast<U>((u << 8) | in[i]);
    }
    return static_cast<T>(u);
}

// Dispatch a typed scalar read/write by the route's ByteOrder. Branching at the
// call site (not a template parameter) keeps byte order a runtime config value
// and avoids instantiating two copies of every encode/decode case.
template <typename T>
void put_order(ByteOrder o, std::uint8_t* out, T value) noexcept {
    if (o == ByteOrder::BigEndian) put_be<T>(out, value);
    else                           put_native<T>(out, value);
}
template <typename T>
T get_order(ByteOrder o, const std::uint8_t* in) noexcept {
    return (o == ByteOrder::BigEndian) ? get_be<T>(in) : get_native<T>(in);
}

// float <-> bits without UB: std::memcpy (C++17-safe; no std::bit_cast).
std::uint32_t f32_to_bits(float f) noexcept {
    std::uint32_t bits = 0;
    std::memcpy(&bits, &f, sizeof(bits));
    return bits;
}
std::uint64_t f64_to_bits(double d) noexcept {
    std::uint64_t bits = 0;
    std::memcpy(&bits, &d, sizeof(bits));
    return bits;
}

// ---- integer range helpers (narrow a wide value into a fixed dest type) ----
template <typename T>
constexpr bool fits_uint(std::uint64_t u) noexcept {
    return u <= static_cast<std::uint64_t>(std::numeric_limits<T>::max());
}
template <typename T>
constexpr bool fits_sint(std::int64_t i) noexcept {
    return i >= static_cast<std::int64_t>(std::numeric_limits<T>::min()) &&
           i <= static_cast<std::int64_t>(std::numeric_limits<T>::max());
}

// Parse a trimmed string into an integer of the EXACT destination width so
// from_chars gives the range check for free (ISO [charconv.from.chars]:
// errc::result_out_of_range when the value is not representable).
template <typename T>
ConvertErr parse_int_str(std::string_view s, T& out) noexcept {
    auto r = std::from_chars(s.data(), s.data() + s.size(), out);
    if (r.ec == std::errc::result_out_of_range) return ConvertErr::RangeError;
    if (r.ec != std::errc{}) return ConvertErr::ParseError;
    if (r.ptr != s.data() + s.size()) return ConvertErr::TrailingChars;
    return ConvertErr::Ok;
}

// Parse a trimmed string into a float/double of the EXACT destination width.
template <typename T>
ConvertErr parse_float_str(std::string_view s, T& out) noexcept {
    auto r = std::from_chars(s.data(), s.data() + s.size(), out);
    if (r.ec == std::errc::result_out_of_range) return ConvertErr::RangeError;
    if (r.ec != std::errc{}) return ConvertErr::ParseError;
    if (r.ptr != s.data() + s.size()) return ConvertErr::TrailingChars;
    return ConvertErr::Ok;
}

// ---- bool string parse: true/false/1/0/on/off/yes/no (case-insensitive) ----
ConvertErr parse_bool_str(std::string_view s, bool& out) noexcept {
    trim_token(s);
    if (ieq(s, "true") || s == "1" || ieq(s, "on") || ieq(s, "yes")) { out = true;  return ConvertErr::Ok; }
    if (ieq(s, "false") || s == "0" || ieq(s, "off") || ieq(s, "no"))  { out = false; return ConvertErr::Ok; }
    // Allow a bare integer 0/1 as well.
    std::int64_t n = 0;
    if (parse_int_str(s, n) == ConvertErr::Ok) {
        if (n == 0) { out = false; return ConvertErr::Ok; }
        if (n == 1) { out = true;  return ConvertErr::Ok; }
        return ConvertErr::RangeError;
    }
    return ConvertErr::BadBoolToken;
}

// ---- scalar -> string format into scratch via std::to_chars ----
ConvertResult format_str(const DecodedValue& v, std::uint8_t* scratch,
                         std::size_t scratch_size) noexcept {
    ConvertResult res;
    if (scratch_size < kMaxStringChars) { res.err = ConvertErr::Truncation; return res; }
    char* buf = reinterpret_cast<char*>(scratch);
    char* end = buf + scratch_size;
    char* cur = buf;
    if (v.kind == DecodedValue::Kind::Bool) {
        const char* lit = v.b ? "true" : "false";
        while (*lit && cur < end) *cur++ = *lit++;
    } else if (v.kind == DecodedValue::Kind::UInt) {
        auto r = std::to_chars(cur, end, v.u);
        cur = r.ptr;
        if (r.ec != std::errc{}) { res.err = ConvertErr::Truncation; return res; }
    } else if (v.kind == DecodedValue::Kind::SInt) {
        auto r = std::to_chars(cur, end, v.i);
        cur = r.ptr;
        if (r.ec != std::errc{}) { res.err = ConvertErr::Truncation; return res; }
    } else if (v.kind == DecodedValue::Kind::Float) {
        auto r = std::to_chars(cur, end, v.f);  // general format
        cur = r.ptr;
        if (r.ec != std::errc{}) { res.err = ConvertErr::Truncation; return res; }
    } else {
        res.err = ConvertErr::ParseError;
        return res;
    }
    res.bytes = ByteView(scratch, static_cast<std::size_t>(cur - buf));
    return res;
}

// Encode a scalar/bool/string value as a typed (non-string) dst into scratch.
// Handles both scalar-source and string-source (StrView) values. `order`
// selects the byte order of the written typed scalar (>=2 bytes; U8/Bool are a
// single byte so order is irrelevant).
ConvertResult encode_typed(const DecodedValue& v, SignalType dst_type,
                           std::uint8_t* scratch, std::size_t scratch_size,
                           float scale, ByteOrder order) noexcept {
    ConvertResult res;
    const std::size_t need = wire_size(dst_type);
    if (need == 0 || scratch_size < need) { res.err = ConvertErr::Truncation; return res; }

    const bool from_str = (v.kind == DecodedValue::Kind::StrView);

    switch (dst_type) {
        case SignalType::Bool: {
            bool b = false;
            if (from_str) {
                res.err = parse_bool_str(v.sv, b); if (res.err != ConvertErr::Ok) return res;
            } else if (v.kind == DecodedValue::Kind::Bool) {
                b = v.b;
            } else if (v.kind == DecodedValue::Kind::UInt) {
                b = (v.u != 0);
            } else if (v.kind == DecodedValue::Kind::SInt) {
                b = (v.i != 0);
            } else if (v.kind == DecodedValue::Kind::Float) {
                b = (v.f != 0.0);
            }
            scratch[0] = b ? 1u : 0u;
            res.bytes = ByteView(scratch, 1u);
            return res;
        }
        case SignalType::U8: {
            if (from_str) {
                std::uint8_t x = 0;
                std::string_view s = v.sv; trim_token(s);
                res.err = parse_int_str(s, x); if (res.err != ConvertErr::Ok) return res;
                put_order<std::uint8_t>(order, scratch, x);
            } else {
                std::uint64_t x = 0;
                if (v.kind == DecodedValue::Kind::UInt) x = v.u;
                else if (v.kind == DecodedValue::Kind::SInt) { if (v.i < 0) { res.err = ConvertErr::RangeError; return res; } x = static_cast<std::uint64_t>(v.i); }
                else if (v.kind == DecodedValue::Kind::Bool) x = v.b ? 1 : 0;
                else if (v.kind == DecodedValue::Kind::Float) { if (v.f < 0.0) { res.err = ConvertErr::RangeError; return res; } x = static_cast<std::uint64_t>(v.f); }
                if (!fits_uint<std::uint8_t>(x)) { res.err = ConvertErr::RangeError; return res; }
                put_order<std::uint8_t>(order, scratch, static_cast<std::uint8_t>(x));
            }
            res.bytes = ByteView(scratch, 1u); return res;
        }
        case SignalType::U16: {
            if (from_str) { std::uint16_t x=0; std::string_view s=v.sv; trim_token(s); res.err=parse_int_str(s,x); if(res.err!=ConvertErr::Ok) return res; put_order<std::uint16_t>(order, scratch,x); }
            else { std::uint64_t x=0; if(v.kind==DecodedValue::Kind::UInt) x=v.u; else if(v.kind==DecodedValue::Kind::SInt){if(v.i<0){res.err=ConvertErr::RangeError;return res;} x=static_cast<std::uint64_t>(v.i);} else if(v.kind==DecodedValue::Kind::Bool) x=v.b?1:0; else if(v.kind==DecodedValue::Kind::Float){if(v.f<0.0){res.err=ConvertErr::RangeError;return res;} x=static_cast<std::uint64_t>(v.f);} if(!fits_uint<std::uint16_t>(x)){res.err=ConvertErr::RangeError;return res;} put_order<std::uint16_t>(order, scratch,static_cast<std::uint16_t>(x)); }
            res.bytes = ByteView(scratch, 2u); return res;
        }
        case SignalType::U32: {
            if (from_str) { std::uint32_t x=0; std::string_view s=v.sv; trim_token(s); res.err=parse_int_str(s,x); if(res.err!=ConvertErr::Ok) return res; put_order<std::uint32_t>(order, scratch,x); }
            else { std::uint64_t x=0; if(v.kind==DecodedValue::Kind::UInt) x=v.u; else if(v.kind==DecodedValue::Kind::SInt){if(v.i<0){res.err=ConvertErr::RangeError;return res;} x=static_cast<std::uint64_t>(v.i);} else if(v.kind==DecodedValue::Kind::Bool) x=v.b?1:0; else if(v.kind==DecodedValue::Kind::Float){if(v.f<0.0){res.err=ConvertErr::RangeError;return res;} x=static_cast<std::uint64_t>(v.f);} if(!fits_uint<std::uint32_t>(x)){res.err=ConvertErr::RangeError;return res;} put_order<std::uint32_t>(order, scratch,static_cast<std::uint32_t>(x)); }
            res.bytes = ByteView(scratch, 4u); return res;
        }
        case SignalType::U64: {
            if (from_str) { std::uint64_t x=0; std::string_view s=v.sv; trim_token(s); res.err=parse_int_str(s,x); if(res.err!=ConvertErr::Ok) return res; put_order<std::uint64_t>(order, scratch,x); }
            else { std::uint64_t x=0; if(v.kind==DecodedValue::Kind::UInt) x=v.u; else if(v.kind==DecodedValue::Kind::SInt){if(v.i<0){res.err=ConvertErr::RangeError;return res;} x=static_cast<std::uint64_t>(v.i);} else if(v.kind==DecodedValue::Kind::Bool) x=v.b?1:0; else if(v.kind==DecodedValue::Kind::Float){if(v.f<0.0){res.err=ConvertErr::RangeError;return res;} x=static_cast<std::uint64_t>(v.f);} put_order<std::uint64_t>(order, scratch,x); }
            res.bytes = ByteView(scratch, 8u); return res;
        }
        case SignalType::I16: {
            if (from_str) { std::int16_t x=0; std::string_view s=v.sv; trim_token(s); res.err=parse_int_str(s,x); if(res.err!=ConvertErr::Ok) return res; put_order<std::int16_t>(order, scratch,x); }
            else { std::int64_t x=0; if(v.kind==DecodedValue::Kind::SInt) x=v.i; else if(v.kind==DecodedValue::Kind::UInt) x=static_cast<std::int64_t>(v.u); else if(v.kind==DecodedValue::Kind::Bool) x=v.b?1:0; else if(v.kind==DecodedValue::Kind::Float) x=static_cast<std::int64_t>(v.f); if(!fits_sint<std::int16_t>(x)){res.err=ConvertErr::RangeError;return res;} put_order<std::int16_t>(order, scratch,static_cast<std::int16_t>(x)); }
            res.bytes = ByteView(scratch, 2u); return res;
        }
        case SignalType::I32: {
            if (from_str) { std::int32_t x=0; std::string_view s=v.sv; trim_token(s); res.err=parse_int_str(s,x); if(res.err!=ConvertErr::Ok) return res; put_order<std::int32_t>(order, scratch,x); }
            else { std::int64_t x=0; if(v.kind==DecodedValue::Kind::SInt) x=v.i; else if(v.kind==DecodedValue::Kind::UInt) x=static_cast<std::int64_t>(v.u); else if(v.kind==DecodedValue::Kind::Bool) x=v.b?1:0; else if(v.kind==DecodedValue::Kind::Float) x=static_cast<std::int64_t>(v.f); if(!fits_sint<std::int32_t>(x)){res.err=ConvertErr::RangeError;return res;} put_order<std::int32_t>(order, scratch,static_cast<std::int32_t>(x)); }
            res.bytes = ByteView(scratch, 4u); return res;
        }
        case SignalType::I64: {
            if (from_str) { std::int64_t x=0; std::string_view s=v.sv; trim_token(s); res.err=parse_int_str(s,x); if(res.err!=ConvertErr::Ok) return res; put_order<std::int64_t>(order, scratch,x); }
            else { std::int64_t x=0; if(v.kind==DecodedValue::Kind::SInt) x=v.i; else if(v.kind==DecodedValue::Kind::UInt) x=static_cast<std::int64_t>(v.u); else if(v.kind==DecodedValue::Kind::Bool) x=v.b?1:0; else if(v.kind==DecodedValue::Kind::Float) x=static_cast<std::int64_t>(v.f); put_order<std::int64_t>(order, scratch,x); }
            res.bytes = ByteView(scratch, 8u); return res;
        }
        case SignalType::F32: {
            double d = 0.0;
            if (from_str) { float x=0; std::string_view s=v.sv; trim_token(s); res.err=parse_float_str(s,x); if(res.err!=ConvertErr::Ok) return res; d = static_cast<double>(x); }
            else if (v.kind == DecodedValue::Kind::Float) d = v.f;
            else if (v.kind == DecodedValue::Kind::UInt) d = static_cast<double>(v.u);
            else if (v.kind == DecodedValue::Kind::SInt) d = static_cast<double>(v.i);
            else if (v.kind == DecodedValue::Kind::Bool) d = v.b ? 1.0 : 0.0;
            d *= static_cast<double>(scale);
            if (!std::isfinite(d)) { res.err = ConvertErr::RangeError; return res; }
            put_order<std::uint32_t>(order, scratch, f32_to_bits(static_cast<float>(d)));
            res.bytes = ByteView(scratch, 4u); return res;
        }
        case SignalType::F64: {
            double d = 0.0;
            if (from_str) { double x=0; std::string_view s=v.sv; trim_token(s); res.err=parse_float_str(s,x); if(res.err!=ConvertErr::Ok) return res; d = x; }
            else if (v.kind == DecodedValue::Kind::Float) d = v.f;
            else if (v.kind == DecodedValue::Kind::UInt) d = static_cast<double>(v.u);
            else if (v.kind == DecodedValue::Kind::SInt) d = static_cast<double>(v.i);
            else if (v.kind == DecodedValue::Kind::Bool) d = v.b ? 1.0 : 0.0;
            d *= static_cast<double>(scale);
            if (!std::isfinite(d)) { res.err = ConvertErr::RangeError; return res; }
            put_order<std::uint64_t>(order, scratch, f64_to_bits(d));
            res.bytes = ByteView(scratch, 8u); return res;
        }
        case SignalType::Str:
            // String destination: handled by the caller (format_str / borrow).
            res.err = ConvertErr::Ok;
            return res;
    }
    res.err = ConvertErr::ParseError;
    return res;
}

}  // namespace

ConvertErr decode(ByteView src, SignalType src_type, DecodedValue& out,
                 ByteOrder order) noexcept {
    switch (src_type) {
        case SignalType::Str:
            out = DecodedValue::of_str(
                std::string_view(reinterpret_cast<const char*>(src.data), src.size));
            return ConvertErr::Ok;
        case SignalType::Bool:
            if (src.size != 1) return ConvertErr::SrcSizeMismatch;
            out = DecodedValue::of_bool(src.data[0] != 0);
            return ConvertErr::Ok;
        case SignalType::U8:   if (src.size != 1) return ConvertErr::SrcSizeMismatch; out = DecodedValue::of_uint(get_order<std::uint8_t>(order, src.data));  return ConvertErr::Ok;
        case SignalType::U16:  if (src.size != 2) return ConvertErr::SrcSizeMismatch; out = DecodedValue::of_uint(get_order<std::uint16_t>(order, src.data)); return ConvertErr::Ok;
        case SignalType::U32:  if (src.size != 4) return ConvertErr::SrcSizeMismatch; out = DecodedValue::of_uint(get_order<std::uint32_t>(order, src.data)); return ConvertErr::Ok;
        case SignalType::U64:  if (src.size != 8) return ConvertErr::SrcSizeMismatch; out = DecodedValue::of_uint(get_order<std::uint64_t>(order, src.data)); return ConvertErr::Ok;
        case SignalType::I16:  if (src.size != 2) return ConvertErr::SrcSizeMismatch; out = DecodedValue::of_sint(get_order<std::int16_t>(order, src.data));  return ConvertErr::Ok;
        case SignalType::I32:  if (src.size != 4) return ConvertErr::SrcSizeMismatch; out = DecodedValue::of_sint(get_order<std::int32_t>(order, src.data));  return ConvertErr::Ok;
        case SignalType::I64:  if (src.size != 8) return ConvertErr::SrcSizeMismatch; out = DecodedValue::of_sint(get_order<std::int64_t>(order, src.data));  return ConvertErr::Ok;
        case SignalType::F32: {
            if (src.size != 4) return ConvertErr::SrcSizeMismatch;
            std::uint32_t bits = get_order<std::uint32_t>(order, src.data);
            float f = 0.0f; std::memcpy(&f, &bits, sizeof(f));
            out = DecodedValue::of_float(static_cast<double>(f));
            return ConvertErr::Ok;
        }
        case SignalType::F64: {
            if (src.size != 8) return ConvertErr::SrcSizeMismatch;
            std::uint64_t bits = get_order<std::uint64_t>(order, src.data);
            double d = 0.0; std::memcpy(&d, &bits, sizeof(d));
            out = DecodedValue::of_float(d);
            return ConvertErr::Ok;
        }
    }
    return ConvertErr::ParseError;
}

ConvertResult encode(const DecodedValue& v, SignalType dst_type,
                    std::uint8_t* scratch, std::size_t scratch_size,
                    float scale, ByteOrder order) noexcept {
    if (dst_type == SignalType::Str) {
        if (v.kind == DecodedValue::Kind::StrView) {
            // string -> string: borrow the source view directly (zero copy).
            // Byte order is irrelevant for strings.
            ConvertResult res;
            res.bytes = ByteView(reinterpret_cast<const std::uint8_t*>(v.sv.data()),
                                 v.sv.size());
            return res;
        }
        return format_str(v, scratch, scratch_size);
    }
    return encode_typed(v, dst_type, scratch, scratch_size, scale, order);
}

ConvertResult convert(ByteView src, SignalType src_type, SignalType dst_type,
                      std::uint8_t* scratch, std::size_t scratch_size,
                      float scale, ByteOrder order) noexcept {
    ConvertResult res;
    // Same type on both networks -> copy and send (zero-copy borrow of src).
    // Byte order is irrelevant: the raw bytes are forwarded untouched.
    if (src_type == dst_type) {
        res.bytes = src;
        return res;
    }
    DecodedValue v;
    ConvertErr de = decode(src, src_type, v, order);
    if (de != ConvertErr::Ok) { res.err = de; return res; }
    // Apply scale to a float source value before encoding to a non-float dest is
    // not meaningful; scale is applied in encode() only for float destinations.
    return encode(v, dst_type, scratch, scratch_size, scale, order);
}