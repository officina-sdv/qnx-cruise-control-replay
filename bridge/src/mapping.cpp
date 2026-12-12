// SPDX-License-Identifier: Apache-2.0
#include "mapping.hpp"
#include <fstream>
#include <iostream>
#include <stdexcept>
#include "../third_party/nlohmann/json.hpp"
#include "timestamp_utils.hpp"

using json = nlohmann::json;

// Resolve a per-route type string with a safe default. Unknown strings log a
// warning and fall back to Str (passthrough) so a typo never crashes config
// load. Never throws.
static SignalType load_type(const json& e, const std::string& primary_key,
                            const std::string& alias_key) {
  SignalType t = SignalType::Str;
  std::string raw;
  if (e.contains(primary_key) && e[primary_key].is_string()) {
    raw = e[primary_key].get<std::string>();
  } else if (e.contains(alias_key) && e[alias_key].is_string()) {
    // Backward-compat: a bare "type" key aliases someip_type (z2s) / zenoh_type (s2z).
    raw = e[alias_key].get<std::string>();
  }
  if (!raw.empty()) {
    t = parse_signal_type(raw);
    if (t == SignalType::Str && raw != "str" && raw != "string") {
      std::cerr << log_prefix()
                << "[Mapping] Unknown type '" << raw << "' for '" << primary_key
                << "', defaulting to string (passthrough)\n";
    }
  }
  return t;
}

static float load_scale(const json& e) {
  if (e.contains("scale") && e["scale"].is_number()) {
    return e["scale"].get<float>();
  }
  return 1.0f;
}

// Resolve a per-route byte order. Accepted values (case-insensitive):
//   "native" / "le" / "little" / "little-endian" -> ByteOrder::Native  (default)
//   "big" / "be" / "big-endian" / "network"      -> ByteOrder::BigEndian
// Native matches the original bridge's memcpy(&value) on x86_64 (little-endian),
// so external ECUs receive the exact same bytes by default. Unknown / missing ->
// Native with a warning. Byte order only affects typed scalars >= 2 bytes;
// strings and same-type passthrough are untouched. Never throws.
static ByteOrder load_byte_order(const json& e) {
  if (!e.contains("byte_order") || !e["byte_order"].is_string()) {
    return ByteOrder::Native;
  }
  std::string raw = e["byte_order"].get<std::string>();
  // lowercase compare
  std::string s = raw;
  for (auto& c : s) {
    if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
  }
  if (s == "native" || s == "le" || s == "little" || s == "little-endian") {
    return ByteOrder::Native;
  }
  if (s == "big" || s == "be" || s == "big-endian" || s == "network") {
    return ByteOrder::BigEndian;
  }
  std::cerr << log_prefix()
            << "[Mapping] Unknown byte_order '" << raw
            << "', defaulting to native\n";
  return ByteOrder::Native;
}

// SOME/IP interface major version of a route; 0 (vsomeip DEFAULT_MAJOR) when absent.
static uint8_t load_major(const json& e) {
  if (!e.contains("major")) return 0;
  const auto v = e.at("major").get<unsigned>();
  if (v > 0xFE) throw std::runtime_error("[Mapping] major must be 0..254, got " + std::to_string(v));
  return static_cast<uint8_t>(v);
}

Mapping load_mapping(const std::string& file) {
  std::ifstream f(file);
  if (!f.is_open()) throw std::runtime_error("Cannot open mapping file: " + file);

  json j; f >> j;
  Mapping m;

  for (auto& e : j["zenoh_to_someip"]) {
    Z2SRoute r;
    r.zenoh_key  = e.at("zenoh_key").get<std::string>();
    r.service_id = e.at("service_id").get<uint16_t>();
    r.instance_id= e.at("instance_id").get<uint16_t>();
    r.event_group_id= e.at("event_group").get<uint16_t>();
    r.event_id   = e.at("event_id").get<uint16_t>();
    r.zenoh_type  = load_type(e, "zenoh_type",  "type");
    r.someip_type = load_type(e, "someip_type", "type");
    r.scale       = load_scale(e);
    r.byte_order  = load_byte_order(e);
    r.major       = load_major(e);
    m.z2s.push_back(r);
  }
  for (auto& e : j["someip_to_zenoh"]) {
    S2ZRoute r;
    r.service_id = e.at("service_id").get<uint16_t>();
    r.instance_id= e.at("instance_id").get<uint16_t>();
    r.event_id   = e.at("event_id").get<uint16_t>();
    r.event_group_id= e.at("event_group").get<uint16_t>();
    r.zenoh_key  = e.at("zenoh_key").get<std::string>();
    r.someip_type = load_type(e, "someip_type", "type");
    r.zenoh_type  = load_type(e, "zenoh_type",  "type");
    r.scale       = load_scale(e);
    r.byte_order  = load_byte_order(e);
    r.major       = load_major(e);
    m.s2z.push_back(r);
  }
  return m;
}
