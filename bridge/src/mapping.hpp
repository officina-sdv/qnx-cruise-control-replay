// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <string>
#include <vector>
#include <cstdint>
#include "payload/signal_type.h"
#include "payload/convert.h"  // ByteOrder

// A route carries TWO signal types — one per network — so the bridge can convert
// a message from the source network's type to the destination network's type.
// Same type on both sides -> zero-copy passthrough; different types -> convert
// (see src/payload/convert.h). `scale` multiplies float values (e.g. clock_status
// s -> ms, scale=1000); 1.0 when unused. `byte_order` selects how typed scalars
// (>=2 bytes) are read/written on this route — Native (host/LE, the default,
// matching the original bridge) or BigEndian (network byte order, proper SOME/IP).
// Orthogonal to the types: strings and same-type passthrough ignore it.
// `major` is the SOME/IP interface major version the route offers (Z2S) or
// subscribes to (S2Z); 0 (vsomeip DEFAULT_MAJOR) when the route omits it.
// Over the network the provider rejects a subscription with another major.
struct Z2SRoute {
  std::string zenoh_key;
  uint16_t service_id;
  uint16_t instance_id;
  uint16_t event_group_id;
  uint16_t event_id;
  SignalType zenoh_type{SignalType::Str};
  SignalType someip_type{SignalType::Str};
  float scale{1.0f};
  ByteOrder byte_order{ByteOrder::Native};
  uint8_t major{0};
};

struct S2ZRoute {
  uint16_t service_id;
  uint16_t instance_id;
  uint16_t event_group_id;
  uint16_t event_id;
  std::string zenoh_key;
  SignalType someip_type{SignalType::Str};
  SignalType zenoh_type{SignalType::Str};
  float scale{1.0f};
  ByteOrder byte_order{ByteOrder::Native};
  uint8_t major{0};
};

struct Mapping {
  std::vector<Z2SRoute> z2s;
  std::vector<S2ZRoute> s2z;
};


// Messages ride the lock-free queue. They mirror the route's type/scale/order so
// the router/SOME/IP-send side never re-looks-up the route on the hot path.
struct Z2SMessage {
  std::string   zenoh_key;
  uint16_t      service_id, instance_id, event_id;
  SignalType    zenoh_type{SignalType::Str};
  SignalType    someip_type{SignalType::Str};
  float         scale{1.0f};
  ByteOrder     byte_order{ByteOrder::Native};
  std::vector<uint8_t> payload;
};


struct S2ZMessage {
  uint16_t service_id, instance_id, event_id;
  std::string zenoh_key;
  SignalType    someip_type{SignalType::Str};
  SignalType    zenoh_type{SignalType::Str};
  float         scale{1.0f};
  ByteOrder     byte_order{ByteOrder::Native};
  std::vector<uint8_t> payload;
};




Mapping load_mapping(const std::string& file);