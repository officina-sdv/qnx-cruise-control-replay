// SPDX-License-Identifier: Apache-2.0
#include <cstdlib>
#include <iostream>
#include "mapping.hpp"
#include "zenoh_bridge.hpp"
#include "someip_bridge.hpp"
#include "router.hpp"
#include "timestamp_utils.hpp"
#include "../third_party/moodycamel/blockingconcurrentqueue.h"

int main() {
  try {
    // Load mappings
    Mapping map = load_mapping("../config/mapping.json");

    auto q = std::make_shared<moodycamel::BlockingConcurrentQueue<GatewayMessage>>(65536); // capacity

    // Start bridges
    std::cout << log_prefix()
              << "STARTING ZENOH BRIDGE" << std::endl;
    auto zb = std::make_unique<ZenohBridge>();
    zb->start_subscriptions(map.z2s, q);
    
    std::cout << log_prefix()
              << "STARTING SOMEIP BRIDGE" << std::endl;
    auto sb = std::make_unique<SomeipBridge>();
    sb->start(map.s2z, map.z2s, q);  // pass both routes

    // Start router
    Router router(std::move(zb), std::move(sb), q);
    router.start();

    std::cout << log_prefix()
              << "Gateway running. Press Ctrl+C to exit.\n";
    for (;;) std::this_thread::sleep_for(std::chrono::seconds(1));
   
  } catch (const std::exception& e) {
    std::cerr << log_prefix()
              << "Error: " << e.what() << "\n";
    return 1;
  }
}
