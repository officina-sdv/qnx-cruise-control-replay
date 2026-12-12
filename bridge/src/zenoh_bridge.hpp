// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <zenoh.hxx>     // zenoh C++ API (header-only)  [2](https://zenoh-cpp.readthedocs.io/en/stable/pubsub.html)
#include <vector>
#include <string>
#include <variant>
#include "mapping.hpp"
#include "payload/payload_codec.h"
#include "../third_party/moodycamel/blockingconcurrentqueue.h"

// Unified messages for the router

using GatewayMessage = std::variant<Z2SMessage, S2ZMessage>;


class ZenohBridge {
public:
  ZenohBridge();
  void start_subscriptions(const std::vector<Z2SRoute>& routes,
                             std::shared_ptr<moodycamel::BlockingConcurrentQueue<GatewayMessage>> q);
  // S2Z: the zenoh bridge owns the Zenoh-side signal — it converts raw SOME/IP
  // bytes (someip_type) to zenoh_type per the mapping, then publishes. Same type
  // -> zero-copy move of the raw bytes into Zenoh::Bytes; different type -> the
  // converted bytes (<=8 typed / <=32 ASCII) are copied into a buffer and moved
  // into Zenoh::Bytes. Never throws; conversion errors are logged and dropped.
  void publish(const std::string& key, std::vector<uint8_t>&& bytes,
               SignalType someip_type, SignalType zenoh_type, float scale,
               ByteOrder byte_order);
  ::zenoh::Config loadConfigFromFile();
private:
  std::unique_ptr<::zenoh::Session> mSession;
    std::shared_ptr<moodycamel::BlockingConcurrentQueue<GatewayMessage>> queue;
  std::vector<::zenoh::Subscriber<void>> subs_;
};