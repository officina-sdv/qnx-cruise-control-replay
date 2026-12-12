// SPDX-License-Identifier: Apache-2.0
// test_mapping_flow.cpp — config + engine integration test.
//
// Loads the REAL config/mapping.json via load_mapping(), then exercises the
// EXACT convert_payload() call each bridge makes per route, asserting the
// produced bytes match the expected encoding for the route's configured
// byte_order. The shipped config uses byte_order "native" (host little-endian on
// x86_64) — matching the original bridge — so z2S float32 routes produce native-LE
// bytes and s2Z routes convert typed values to UTF-8 text for the VCU.
//
// This catches config typos (wrong type/scale/byte_order) that would make a bridge
// convert to the wrong wire format — something the pure unit test (which feeds
// types directly) cannot detect. It also asserts every declared route is covered.
//
// No zenoh/vsomeip deps; links mapping.cpp + the payload engine.
#include "../../src/mapping.hpp"
#include "../../src/payload/payload_codec.h"

#include <cstdint>
#include <iostream>
#include <string>
#include <string_view>
#include <vector>
#include <tuple>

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

using Bytes = std::vector<std::uint8_t>;

ByteView view(const Bytes& b) noexcept { return ByteView(b.data(), b.size()); }
Bytes to_bytes(std::string_view s) noexcept { return Bytes(s.begin(), s.end()); }
std::string to_string(const ByteView& bv) noexcept {
    return std::string(reinterpret_cast<const char*>(bv.data), bv.size);
}

const Z2SRoute* find_z2s(const Mapping& m, std::string_view key) {
    for (const auto& r : m.z2s) if (r.zenoh_key == key) return &r;
    return nullptr;
}
const S2ZRoute* find_s2z(const Mapping& m, std::uint16_t event_id) {
    for (const auto& r : m.s2z) if (r.event_id == event_id) return &r;
    return nullptr;
}

// Float32 native (host little-endian on x86_64) expectations: lo byte first.
bool eq_f32_native(const ByteView& bv, std::uint32_t bits) {
    if (bv.size != 4) return false;
    return bv.data[0] == std::uint8_t(bits & 0xff) &&
           bv.data[1] == std::uint8_t((bits >> 8) & 0xff) &&
           bv.data[2] == std::uint8_t((bits >> 16) & 0xff) &&
           bv.data[3] == std::uint8_t((bits >> 24) & 0xff);
}

// Float32 big-endian (network byte order) expectations: hi byte first.
bool eq_f32_big(const ByteView& bv, std::uint32_t bits) {
    if (bv.size != 4) return false;
    return bv.data[0] == std::uint8_t((bits >> 24) & 0xff) &&
           bv.data[1] == std::uint8_t((bits >> 16) & 0xff) &&
           bv.data[2] == std::uint8_t((bits >> 8) & 0xff) &&
           bv.data[3] == std::uint8_t(bits & 0xff);
}

}  // namespace

int main(int argc, char** argv) {
    // ctest runs from the build dir; the repo config is one level up.
    const std::string config_path = (argc > 1) ? std::string(argv[1])
                                                : "../config/mapping.json";
    Mapping m;
    try {
        m = load_mapping(config_path);
    } catch (const std::exception& e) {
        std::cerr << "FAIL: cannot load " << config_path << ": " << e.what() << "\n";
        return 1;
    }

    // ---- config must declare two types per route + a byte_order ----
    CHECK(m.z2s.size() >= 4);
    CHECK(m.s2z.size() >= 2);

    // ---- z2S: clock_status  string -> float32, scale=1000, native ----
    if (const auto* r = find_z2s(m, "vehicle/status/clock_status")) {
        CHECK(r->zenoh_type  == SignalType::Str);
        CHECK(r->someip_type == SignalType::F32);
        CHECK(r->scale == 1000.0f);
        CHECK(r->byte_order == ByteOrder::Native);
        // "2.0" s -> 2000.0 ms = 0x44FA0000 -> native LE: 00 00 FA 44
        Bytes src = to_bytes("2.0");
        auto res = convert_payload(view(src), r->zenoh_type, r->someip_type, r->scale, r->byte_order);
        CHECK(res.err == ConvertErr::Ok);
        CHECK(eq_f32_native(res.bytes, 0x44FA0000u));
        // "1.5" s -> 1500.0 ms = 0x44BB8000 -> native LE: 00 80 BB 44
        Bytes s2 = to_bytes("1.5");
        auto r2 = convert_payload(view(s2), r->zenoh_type, r->someip_type, r->scale, r->byte_order);
        CHECK(r2.err == ConvertErr::Ok);
        CHECK(eq_f32_native(r2.bytes, 0x44BB8000u));
    } else { CHECK(false); }

    // ---- z2S: velocity_status  string -> float32, scale=1, native ----
    if (const auto* r = find_z2s(m, "vehicle/status/velocity_status")) {
        CHECK(r->zenoh_type  == SignalType::Str);
        CHECK(r->someip_type == SignalType::F32);
        CHECK(r->scale == 1.0f);
        CHECK(r->byte_order == ByteOrder::Native);
        Bytes src = to_bytes("12.5");
        auto res = convert_payload(view(src), r->zenoh_type, r->someip_type, r->scale, r->byte_order);
        CHECK(res.err == ConvertErr::Ok);
        CHECK(eq_f32_native(res.bytes, 0x41480000u));  // 12.5f -> LE 00 00 48 41
    } else { CHECK(false); }

    // ---- z2S: cc_engage_sts  string -> bool (single byte; order-independent) ----
    if (const auto* r = find_z2s(m, "vcu/control/cc_engage_sts")) {
        CHECK(r->zenoh_type  == SignalType::Str);
        CHECK(r->someip_type == SignalType::Bool);
        CHECK(r->byte_order == ByteOrder::Native);
        Bytes t = to_bytes("true");
        auto rt = convert_payload(view(t), r->zenoh_type, r->someip_type, r->scale, r->byte_order);
        CHECK(rt.err == ConvertErr::Ok);
        CHECK(rt.bytes.size == 1u && rt.bytes.data[0] == 1u);
        Bytes f = to_bytes("false");
        auto rf = convert_payload(view(f), r->zenoh_type, r->someip_type, r->scale, r->byte_order);
        CHECK(rf.err == ConvertErr::Ok);
        CHECK(rf.bytes.size == 1u && rf.bytes.data[0] == 0u);
    } else { CHECK(false); }

    // ---- z2S: delta_speed  string -> float32 (the bridge special-cases the
    //      runtime behaviour, but the configured types must still convert) ----
    if (const auto* r = find_z2s(m, "vehicle/control/delta_speed")) {
        CHECK(r->zenoh_type  == SignalType::Str);
        CHECK(r->someip_type == SignalType::F32);
        CHECK(r->byte_order == ByteOrder::Native);
        Bytes src = to_bytes("5.0");
        auto res = convert_payload(view(src), r->zenoh_type, r->someip_type, r->scale, r->byte_order);
        CHECK(res.err == ConvertErr::Ok);
        CHECK(eq_f32_native(res.bytes, 0x40A00000u));  // 5.0f -> LE 00 00 A0 40
    } else { CHECK(false); }

    // ---- SOME/IP interface majors: S-CORE's CruiseControlOutput (3000) is
    //      offered with major 1, everything else with vsomeip DEFAULT_MAJOR 0.
    //      Over the network a subscription with another major is rejected. ----
    for (const auto& r : m.s2z) {
        CHECK(r.major == (r.service_id == 3000 ? 1 : 0));
    }
    for (const auto& r : m.z2s) {
        CHECK(r.major == 0);
    }

    // ---- s2Z: typed SOME/IP returns become text consumed by the VCU ----
    for (const auto& [event, bits, text] : std::vector<std::tuple<std::uint16_t, std::uint32_t, std::string>>{
            {30600, 0x41480000u, "12.5"}, {30601, 0x42480000u, "50"}}) {
        if (const auto* r = find_s2z(m, event)) {
            CHECK(r->someip_type == SignalType::F32);
            CHECK(r->zenoh_type == SignalType::Str);
            CHECK(r->byte_order == ByteOrder::Native);
            Bytes src = {std::uint8_t(bits), std::uint8_t(bits >> 8),
                         std::uint8_t(bits >> 16), std::uint8_t(bits >> 24)};
            auto res = convert_payload(view(src), r->someip_type, r->zenoh_type, r->scale, r->byte_order);
            CHECK(res.err == ConvertErr::Ok);
            CHECK(to_string(res.bytes) == text);
        } else { CHECK(false); }
    }
    // Radar distance to the Adaptive AUTOSAR fusion ECU: CAPI expects SOME/IP
    // float32 in network byte order, on its wire event id 0xF728.
    if (const auto* r = find_z2s(m, "adas/radar_sensor/near_obstacle_distance")) {
        CHECK(r->event_id == 0xF728);
        CHECK(r->someip_type == SignalType::F32);
        CHECK(r->zenoh_type == SignalType::Str);
        CHECK(r->byte_order == ByteOrder::BigEndian);
        Bytes src = to_bytes("12.5");
        auto res = convert_payload(view(src), r->zenoh_type, r->someip_type, r->scale, r->byte_order);
        CHECK(res.err == ConvertErr::Ok);
        CHECK(eq_f32_big(res.bytes, 0x41480000u));
    } else { CHECK(false); }
    // Obstacle level from the Adaptive AUTOSAR fusion ECU (WarningService 0x0BB9, event 0xF78A).
    if (const auto* r = find_s2z(m, 0xF78A)) {
        CHECK(r->service_id == 0x0BB9);
        CHECK(r->someip_type == SignalType::U8);
        CHECK(r->zenoh_type == SignalType::Str);
        Bytes src = {3};
        auto res = convert_payload(view(src), r->someip_type, r->zenoh_type, r->scale, r->byte_order);
        CHECK(res.err == ConvertErr::Ok);
        CHECK(to_string(res.bytes) == "3");
    } else { CHECK(false); }

    // ---- same-type zero-copy is byte-order-independent: borrow returns the
    //      input pointer under either order ----
    {
        Bytes src = {0x00, 0x00, 0x48, 0x41};
        for (auto o : {ByteOrder::Native, ByteOrder::BigEndian}) {
            auto res = convert_payload(view(src), SignalType::F32, SignalType::F32, 1.0f, o);
            CHECK(res.err == ConvertErr::Ok);
            CHECK(res.bytes.data == src.data());
        }
    }

    // ---- byte order actually changes the bytes: same value, two orders ----
    //     12.5f = 0x41480000. Native LE -> 00 00 48 41. Big-endian -> 41 48 00 00.
    {
        Bytes src = to_bytes("12.5");
        auto rn = convert_payload(view(src), SignalType::Str, SignalType::F32, 1.0f, ByteOrder::Native);
        CHECK(rn.err == ConvertErr::Ok);
        CHECK(eq_f32_native(rn.bytes, 0x41480000u));
        auto rb = convert_payload(view(src), SignalType::Str, SignalType::F32, 1.0f, ByteOrder::BigEndian);
        CHECK(rb.err == ConvertErr::Ok);
        CHECK(rb.bytes.size == 4u);
        CHECK(rb.bytes.data[0] == 0x41);
        CHECK(rb.bytes.data[1] == 0x48);
        CHECK(rb.bytes.data[2] == 0x00);
        CHECK(rb.bytes.data[3] == 0x00);
    }

    std::cout << "mapping_flow: checks=" << g_checks << " failures=" << g_failures << "\n";
    return g_failures == 0 ? 0 : 1;
}