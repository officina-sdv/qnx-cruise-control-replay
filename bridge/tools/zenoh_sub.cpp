// SPDX-License-Identifier: Apache-2.0
// tools/zenoh_sub.cpp
#include <zenoh.hxx>
#include <iostream>
#include <iomanip>
#include <vector>
#include <algorithm>
#include <thread>
#include <chrono>
#include <csignal>
#include <atomic>
#include <memory>
#include "../src/mapping.hpp"  // Reuse existing mapping parser

namespace {
std::atomic<bool> running{true};

void signal_handler(int signal) {
    std::cout << "[zsub] Caught signal " << signal << ", exiting..." << std::endl;
    running = false;
}

void handle_sample(const S2ZRoute& route, const zenoh::Sample& sample) {
    // Get payload as string
    std::string payload_str = sample.get_payload().as_string();
    
    // Get payload as bytes for hex dump
    auto bytes = sample.get_payload().as_vector();
    
    std::cout << "[zsub] ← " << route.zenoh_key 
              << " (event 0x" << std::hex << route.event_id << std::dec << ")" 
              << std::endl;
    std::cout << "[zsub]   Message: " << payload_str << std::endl;
    std::cout << "[zsub]   Hex (" << bytes.size() << " bytes): ";
    
    for (std::size_t i = 0; i < bytes.size() && i < 64; ++i) {
        std::cout << std::hex << std::setw(2) << std::setfill('0')
                  << static_cast<unsigned>(bytes[i]) << " ";
    }
    std::cout << std::dec << std::endl;
    
    // Check for attachment/metadata
    auto attachment = sample.get_attachment();
    if (attachment.has_value()) {
        std::cout << "[zsub]   Attachment present" << std::endl;
    }
}
}

int main(int argc, char** argv) {
    // Set up signal handlers
    std::signal(SIGINT, signal_handler);
    std::signal(SIGTERM, signal_handler);
    std::signal(SIGHUP, signal_handler);
    
    std::cout << "[zsub] Starting Zenoh subscriber..." << std::endl;
    
    try {
        // Load mapping configuration
        std::string config_path = (argc > 1) ? argv[1] : "../config/mapping.json";
        std::cout << "[zsub] Loading mapping from: " << config_path << std::endl;
        
        Mapping mapping = load_mapping(config_path);
        
        if (mapping.s2z.empty()) {
            std::cerr << "[zsub] No someip_to_zenoh routes found in configuration" << std::endl;
            return 1;
        }
        
        std::cout << "[zsub] Configuration loaded:" << std::endl;
        std::cout << "  Zenoh keys to subscribe: " << mapping.s2z.size() << std::endl;
        for (const auto& route : mapping.s2z) {
            std::cout << "    - " << route.zenoh_key 
                      << " (event 0x" << std::hex << route.event_id << std::dec << ")" 
                      << std::endl;
        }
        
        // Open Zenoh session
        auto cfg = zenoh::Config::create_default();
        auto session = zenoh::Session::open(std::move(cfg));
        std::cout << "[zsub] Zenoh session opened" << std::endl;
        
        // Create subscribers for all routes
        std::cout << "[zsub] Starting subscribers for " << mapping.s2z.size() 
                  << " Zenoh keys" << std::endl;
        
        // Store subscribers to keep them alive
        std::vector<zenoh::Subscriber<void>> subscribers;
        
        for (const auto& route : mapping.s2z) {
            try {
                auto subscriber = session.declare_subscriber(
                    zenoh::KeyExpr(route.zenoh_key),
                    [route](const zenoh::Sample& sample) {
                        handle_sample(route, sample);
                    },
                    []() {
                        std::cout << "[zsub] Drop callback called" << std::endl;
                    }
                );
                
                subscribers.push_back(std::move(subscriber));
                std::cout << "[zsub] Subscribed to: " << route.zenoh_key << std::endl;
            } catch (const std::exception& e) {
                std::cerr << "[zsub] Failed to subscribe to " << route.zenoh_key 
                          << ": " << e.what() << std::endl;
            }
        }
        
        // Wait for messages
        std::cout << "[zsub] Waiting for messages (Ctrl+C to exit)..." << std::endl;
        while (running.load()) {
            std::this_thread::sleep_for(std::chrono::seconds(1));
        }
        
        std::cout << "[zsub] Clean shutdown complete" << std::endl;
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "[zsub] Error: " << e.what() << std::endl;
        return 1;
    }
}
