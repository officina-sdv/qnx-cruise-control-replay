// SPDX-License-Identifier: Apache-2.0
#include "zenoh_bridge.hpp"
#include <iostream>
#include <cstdlib>
#include "timestamp_utils.hpp"

ZenohBridge::ZenohBridge() {
    
}

void ZenohBridge::start_subscriptions(
    const std::vector<Z2SRoute>& routes,
    std::shared_ptr<moodycamel::BlockingConcurrentQueue<GatewayMessage>> q) {

  using namespace zenoh;

  try {
    auto config = ::zenoh::Config::create_default();

    // Zenoh mode + connect endpoint are configurable via env so the bridge can
    // target a local router in tests. Defaults preserve the production target.
    const char* mode = std::getenv("ZENOH_MODE");
    const char* ep   = std::getenv("ZENOH_CONNECT");

    // Set zenoh mode config
    config.insert_json5("mode", mode ? (std::string("\"") + mode + "\"") : "\"client\"");

    // Set zenoh endpoint config
    const std::string endpoint = ep ? ep : "tcp/127.0.0.1:7447";
    config.insert_json5("connect/endpoints", "[\"" + endpoint + "\"]");

    mSession = std::make_unique<::zenoh::Session>(
        ::zenoh::Session::open(std::move(config))
    );

    for (const auto& r : routes) {

        Z2SRoute route_copy = r;
        
        ::zenoh::KeyExpr key_Expr = ::zenoh::KeyExpr(r.zenoh_key);
        auto subscriber = mSession->declare_subscriber(
            key_Expr,
            [q, route_copy](const ::zenoh::Sample& s) {
                std::cout << log_prefix()
                          << "[Zenoh] Received message: " << route_copy.zenoh_key << ": " << s.get_payload().as_string() << std::endl;
                auto att = s.get_attachment();
                std::cout << log_prefix()
                          << "checking attachment " << std::endl;
                if (att.has_value()) {
                    std::string att_str = att.value().get().as_string();
                    if (att_str.find("\"origin\":\"gateway\"") != std::string::npos) {
                        return; // drop own messages to avoid echoing ourselves
                    }
                }

                Z2SMessage msg;
                msg.zenoh_key = route_copy.zenoh_key;
                msg.service_id = route_copy.service_id;
                msg.instance_id = route_copy.instance_id;
                msg.event_id = route_copy.event_id;
                msg.zenoh_type  = route_copy.zenoh_type;
                msg.someip_type = route_copy.someip_type;
                msg.scale       = route_copy.scale;
                msg.byte_order  = route_copy.byte_order;
                msg.payload = s.get_payload().as_vector();
                std::cout << log_prefix()
                          << "[Zenoh] queueing "<< route_copy.zenoh_key << std::endl;
                q->enqueue(GatewayMessage{std::move(msg)});
            },
            []() {
                std::cout << log_prefix()
                          << "drop callback called" << std::endl;
            });
            
        subs_.push_back(std::move(subscriber));
        
        std::cout << log_prefix()
                  << "Subscribed to Zenoh key: " << r.zenoh_key << std::endl;
    }
     
  } catch (const std::exception& e) {
    std::cerr << log_prefix()
              << "[Zenoh] Failed to initialize Zenoh or create subscriptions: " << e.what() << std::endl;
    throw; // Re-throw to let the caller handle it
  }

  std::cout << log_prefix()
            << "[Zenoh] Zenoh subscriptions started successfully" << std::endl;
}

void ZenohBridge::publish(const std::string& key, std::vector<uint8_t>&& bytes,
                           SignalType someip_type, SignalType zenoh_type, float scale,
                           ByteOrder byte_order) {
  using namespace zenoh;

  try {
    Session::PutOptions opts;
    opts.attachment = Bytes("{\"origin\":\"gateway\"}");

    // The zenoh bridge owns the Zenoh-side signal: convert someip_type -> zenoh_type.
    // Same type -> zero-copy move of the raw SOME/IP bytes into Zenoh::Bytes.
    // Different type -> decode/re-encode into the thread-local scratch, copy the
    // small result into a buffer, and move that into Zenoh::Bytes (one bounded
    // alloc of <=8 typed / <=32 ASCII bytes for cross-type S2Z).
    if (someip_type == zenoh_type) {
      mSession->put(KeyExpr(key), Bytes(std::move(bytes)), std::move(opts));
      return;
    }

    ByteView src(bytes.data(), bytes.size());
    ConvertResult res = convert_payload(src, someip_type, zenoh_type, scale, byte_order);
    if (res.err != ConvertErr::Ok) {
      std::cerr << log_prefix()
                << "[Zenoh] S2Z conversion error for [" << key << "] "
                << signal_type_name(someip_type) << " -> "
                << signal_type_name(zenoh_type) << ", dropping\n";
      return;
    }

    std::vector<uint8_t> out(res.bytes.data, res.bytes.data + res.bytes.size);
    mSession->put(KeyExpr(key), Bytes(std::move(out)), std::move(opts));
  } catch (const std::exception& e) {
    std::cerr << log_prefix()
              << "[Zenoh] Failed to publish to " << key << ": " << e.what() << std::endl;
  }
}
