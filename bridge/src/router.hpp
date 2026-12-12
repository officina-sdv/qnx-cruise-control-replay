// SPDX-License-Identifier: Apache-2.0
// router.hpp
#pragma once
#include "zenoh_bridge.hpp"
#include "someip_bridge.hpp"
#include "../third_party/moodycamel/blockingconcurrentqueue.h"

class Router {
public:
  Router(std::unique_ptr<ZenohBridge>zb, std::unique_ptr<SomeipBridge>sb, 
         std::shared_ptr<moodycamel::BlockingConcurrentQueue<GatewayMessage>>q)
    : zenoh_bridge(std::move(zb)), someip_bridge(std::move(sb)), queue(q) {}
  
  void start();
  
private:
  std::unique_ptr<ZenohBridge> zenoh_bridge;
  std::unique_ptr<SomeipBridge> someip_bridge;
  std::shared_ptr<moodycamel::BlockingConcurrentQueue<GatewayMessage>> queue;
};