// SPDX-License-Identifier: Apache-2.0
#include "router.hpp"
#include <thread>
#include <variant>
#include <type_traits>
#include <iostream>
#include "timestamp_utils.hpp"

void Router::start() {
    if (!queue || !zenoh_bridge || !someip_bridge) {
        std::cerr << log_prefix()
                  << "[Router] One or more components are null" << std::endl;
        return;
    }
    
    std::thread([this] {
        try {
            while (true) {
                GatewayMessage msg;

                // Blocks until a message is available
                queue->wait_dequeue(msg);
                std::cout << log_prefix()
                          << "[Router] received message from queue " << std::endl;
                
                std::visit([this](auto&& m) {
                    using T = std::decay_t<decltype(m)>;

                    if constexpr (std::is_same_v<T, Z2SMessage>) {
                        // Zenoh -> SOME/IP (payload converted by the engine)
                        std::cout << log_prefix()
                                  << "[Router] Forwarding Zenoh " << m.zenoh_key  << " -> SOME/IP" << std::endl;
                        someip_bridge->publish(m.service_id, m.instance_id, m.event_id,
                                               std::move(m.payload), m.zenoh_type,
                                               m.someip_type, m.scale, m.byte_order, m.zenoh_key);
                    } else if constexpr (std::is_same_v<T, S2ZMessage>) {
                        // SOME/IP -> Zenoh: raw SOME/IP bytes; the zenoh bridge owns the
                        // conversion someip_type -> zenoh_type.
                        std::cout << log_prefix()
                                  << "[Router] Forwarding SOME/IP -> Zenoh " << m.zenoh_key << std::endl;
                        zenoh_bridge->publish(m.zenoh_key, std::move(m.payload),
                                              m.someip_type, m.zenoh_type, m.scale,
                                              m.byte_order);
                    } else {
                        static_assert(!sizeof(T*), "Unhandled variant alternative in GatewayMessage");
                    }
                }, msg);
            }
        } catch (const std::exception& e) {
            std::cerr << log_prefix()
                      << "[Router] thread exception: " << e.what() << std::endl;
        }
    }).detach();
    
    std::cout << log_prefix()
              << "[Router] router started" << std::endl;
}
