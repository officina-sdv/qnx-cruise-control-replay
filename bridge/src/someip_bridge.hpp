// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <vsomeip/vsomeip.hpp>
#include <vector>
#include <string>
#include <variant>
#include <mutex>
#include <atomic>
#include <cstdint>
#include "mapping.hpp"
#include "payload/payload_codec.h"
#include "../third_party/moodycamel/blockingconcurrentqueue.h"


struct Z2SMessage;
struct S2ZMessage;

using GatewayMessage = std::variant<Z2SMessage, S2ZMessage>;

class SomeipBridge {
public:
  SomeipBridge();
  ~SomeipBridge();

  bool init();
  void start(const std::vector<S2ZRoute>& s2z_routes,
            const std::vector<Z2SRoute>& z2s_routes,
            std::shared_ptr<moodycamel::BlockingConcurrentQueue<GatewayMessage>> q);
  // z2S: convert `data` (zenoh_type) to someip_type and notify the SOME/IP event.
  // Same type -> the buffer is moved into the reused payload (zero copy);
  // different type -> decoded/re-encoded into a thread-local scratch (<=8 or <=32 B)
  // and copied into the reused payload. `byte_order` selects how typed scalars
  // (>=2 bytes) are encoded (native host/LE default; big-endian if configured).
  // `data` is consumed (moved-from) on the same-type path. Never throws; errors
  // are logged and the message is dropped.
  void publish(uint16_t service_id, uint16_t instance_id, uint16_t event_id,
               std::vector<uint8_t>&& data, SignalType zenoh_type,
               SignalType someip_type, float scale, ByteOrder byte_order,
               const std::string& zenoh_key);
  
private:
  void on_message(const std::shared_ptr<vsomeip::message>& message);
  void on_event(const std::shared_ptr<vsomeip::message>& message);
  void on_availability(vsomeip::service_t service_id, vsomeip::instance_t instance_id, bool is_available);
  // Helper: publish a float32 SOME/IP event
  void NotifyFloatEvent(uint16_t service_id,
                        uint16_t instance_id,
                        uint16_t event_id,
                        float value);
  // Helper: schedule the reset pulse (send 0 later)
  void ScheduleDeltaReset(uint16_t service_id,
                          uint16_t instance_id,
                          uint16_t event_id,
                          std::uint64_t generation);
  // --- delta_speed pulse/de-dup state ---
  std::mutex delta_mutex_;
  float last_delta_sent_{0.0f};
  bool delta_waiting_for_reset_{false};
  std::uint64_t delta_generation_{0};
  static constexpr int kDeltaResetDelayMs = 100;
  
  std::shared_ptr<vsomeip::application> app_;
  // One payload object created at init and reused for every z2S notify (no
  // create_payload() per message). Only the router thread calls publish, so
  // reuse is single-threaded and safe.
  std::shared_ptr<vsomeip::payload> payload_out_;
  std::shared_ptr<moodycamel::BlockingConcurrentQueue<GatewayMessage>> queue;
  bool initialized_{false};
  std::vector<S2ZRoute> routes_;
  std::thread someip_thread_;
};