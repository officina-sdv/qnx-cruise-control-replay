// SPDX-License-Identifier: Apache-2.0
// tools/zenoh_pub.cpp
#include <zenoh.hxx>
#include <iostream>
#include <string>
#include <thread>
#include <chrono>
#include <csignal>
#include <vector>
#include <atomic>
#include <map>
#include "../src/mapping.hpp"  // Reuse existing mapping parser

namespace {
std::atomic<bool> running{true};

void signal_handler(int signal) {
    std::cout << "[zpub] Caught signal " << signal << ", exiting..." << std::endl;
    running = false;
}
}

class ConfigurableZenohPublisher {
public:
    ConfigurableZenohPublisher(const Mapping& mapping) 
        : mapping_(mapping) {}

    bool init() {
        try {
            auto cfg = zenoh::Config::create_default();
            session_ = std::make_unique<zenoh::Session>(zenoh::Session::open(std::move(cfg)));
            std::cout << "[zpub] Zenoh session opened" << std::endl;
            return true;
        } catch (const std::exception& e) {
            std::cerr << "[zpub] Failed to open Zenoh session: " << e.what() << std::endl;
            return false;
        }
    }

    void start_publishers() {
        std::cout << "[zpub] Starting publishers for " << mapping_.z2s.size() 
                  << " Zenoh keys" << std::endl;

        for (const auto& route : mapping_.z2s) {
            publisher_threads_.emplace_back([this, route]() {
                publish_loop(route);
            });
            
            std::cout << "[zpub] Publisher started for: " << route.zenoh_key << std::endl;
        }
    }

    void wait_for_shutdown() {
        for (auto& thread : publisher_threads_) {
            if (thread.joinable()) {
                thread.join();
            }
        }
        std::cout << "[zpub] All publishers stopped" << std::endl;
    }

private:
    void publish_loop(const Z2SRoute& route) {
        uint32_t counter = 0;
        
        // Extract a short name from the zenoh_key for the payload prefix
        std::string prefix = route.zenoh_key;
        size_t last_slash = prefix.find_last_of('/');
        if (last_slash != std::string::npos) {
            prefix = prefix.substr(last_slash + 1);
        }
        
        std::cout << "[zpub] Publishing to '" << route.zenoh_key 
                  << "' every 1s (prefix: " << prefix << ")" << std::endl;

        while (running.load()) {
            try {
                // Create payload with counter
                std::string value = prefix + ":" + std::to_string(counter++);
                
                // Create put options with origin marker
                zenoh::Session::PutOptions opts;
                opts.attachment = zenoh::Bytes("{\"origin\":\"zpub\"}");
                
                // Publish the value
                session_->put(zenoh::KeyExpr(route.zenoh_key), 
                             zenoh::Bytes(value), 
                             std::move(opts));
                
                std::cout << "[zpub] → " << route.zenoh_key << ": " << value << std::endl;
                
                // Sleep for 1 second or until shutdown
                for (int i = 0; i < 10 && running.load(); ++i) {
                    std::this_thread::sleep_for(std::chrono::milliseconds(100));
                }
            } catch (const std::exception& e) {
                std::cerr << "[zpub] Error publishing to " << route.zenoh_key 
                          << ": " << e.what() << std::endl;
            }
        }
        
        std::cout << "[zpub] Publisher stopped for: " << route.zenoh_key << std::endl;
    }

    Mapping mapping_;
    std::unique_ptr<zenoh::Session> session_;
    std::vector<std::thread> publisher_threads_;
};

int main(int argc, char** argv) {
    // Set up signal handler
    std::signal(SIGINT, signal_handler);
    std::signal(SIGTERM, signal_handler);
    std::signal(SIGHUP, signal_handler);
    
    std::cout << "[zpub] Starting Zenoh publisher..." << std::endl;
    
    try {
        // Load mapping configuration
        std::string config_path = (argc > 1) ? argv[1] : "../config/mapping.json";
        std::cout << "[zpub] Loading mapping from: " << config_path << std::endl;
        
        Mapping mapping = load_mapping(config_path);
        
        if (mapping.z2s.empty()) {
            std::cerr << "[zpub] No zenoh_to_someip routes found in configuration" << std::endl;
            return 1;
        }
        
        std::cout << "[zpub] Configuration loaded:" << std::endl;
        std::cout << "  Zenoh keys to publish: " << mapping.z2s.size() << std::endl;
        for (const auto& route : mapping.z2s) {
            std::cout << "    - " << route.zenoh_key << std::endl;
        }
        
        // Create and run publisher
        ConfigurableZenohPublisher publisher(mapping);
        
        if (!publisher.init()) {
            return 1;
        }
        
        publisher.start_publishers();
        publisher.wait_for_shutdown();
        
        std::cout << "[zpub] Clean shutdown complete" << std::endl;
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "[zpub] Error: " << e.what() << std::endl;
        return 1;
    }
}
