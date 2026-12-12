// SPDX-License-Identifier: Apache-2.0
// tools/someip_test_service.cpp
#include <vsomeip/vsomeip.hpp>
#include <iostream>
#include <memory>
#include <set>
#include <thread>
#include <atomic>
#include <vector>
#include <chrono>
#include <csignal>
#include <cstdint>
#include <condition_variable>
#include <map>
#include <vsomeip/internal/logger.hpp>
#include "../src/mapping.hpp"

namespace {
std::atomic<bool> running{true};
std::condition_variable shutdown_condition;
std::mutex shutdown_mutex;

void signal_handler(int signal) {
    VSOMEIP_ERROR << "[svc] Caught signal " << signal << ", exiting..." << std::endl;
    running.store(false);
    
    // Notify any waiting threads
    shutdown_condition.notify_all();
}
}

class ConfigurableSomeipService {
public:
    ConfigurableSomeipService(const Mapping& mapping) 
        : mapping_(mapping) {}

    bool init() {
        setenv("VSOMEIP_CONFIGURATION", "../config/vsomeip.service.json", 1);
        
        app_ = vsomeip::runtime::get()->create_application("someipd");
        if (!app_->init()) {
            std::cerr << "[svc] vsomeip init failed\n";
            return false;
        }
        
        std::cout << "[svc] SOME/IP application initialized" << std::endl;
        return true;
    }

    void setup_receivers() {
        // Track eventgroups and services to avoid duplicates
        std::set<std::tuple<uint16_t, uint16_t, uint16_t>> z2s_eventgroups;
        std::set<std::pair<uint16_t, uint16_t>> registered_services;

        // Process all Z2S routes: register handlers, request events, and setup availability handlers
        for (const auto& route : mapping_.z2s) {
            // Register message handler for receiving events from gateway
            app_->register_message_handler(
                route.service_id, 
                route.instance_id, 
                route.event_id,
                [route](const std::shared_ptr<vsomeip::message>& req) {
                    auto p = req->get_payload();
                    auto len = p ? p->get_length() : 0u;
                    auto data = p ? p->get_data() : nullptr;

                    std::cout << "[svc] ← Received event 0x" << std::hex << req->get_method() << std::dec << " (" << req->get_method() << ")"
                            << std::dec << " (from Zenoh: " << route.zenoh_key << ")"
                            << " len=" << len << std::endl;
                    
                    if (len > 0) {
                        std::string str_data(reinterpret_cast<const char*>(data), len);
                        std::cout << "[svc]   Data: '" << str_data << "'" << std::endl;
                    }
                }
            );
            
            std::cout << "[svc] Registered receiver for event 0x" << std::hex 
                    << route.event_id << std::dec << "(" << route.event_id << ")"
                    << " ← " << route.zenoh_key << std::endl;

            // Request event from gateway
            std::set<vsomeip::eventgroup_t> groups{route.event_group_id};
            app_->request_event(
                route.service_id, route.instance_id, route.event_id, groups,
                vsomeip::event_type_e::ET_EVENT,
                vsomeip::reliability_type_e::RT_UNRELIABLE
            );
            
            z2s_eventgroups.insert({route.service_id, route.instance_id, route.event_group_id});

            // Register availability handler ONCE per service/instance
            auto service_key = std::make_pair(route.service_id, route.instance_id);
            if (registered_services.insert(service_key).second) {
                app_->register_availability_handler(
                    route.service_id, route.instance_id,
                    [this, z2s_eventgroups](vsomeip::service_t _service, vsomeip::instance_t _instance, bool _is_available) {
                        std::cout << "[svc] Gateway service 0x" << std::hex << _service << "." << _instance
                                << " is " << (_is_available ? "available" : "not available") << std::dec << std::endl;
                        
                        if (_is_available) {
                            // Subscribe to all eventgroups for this service/instance
                            for (const auto& [sid, iid, eg] : z2s_eventgroups) {
                                if (sid == _service && iid == _instance) {
                                    app_->subscribe(_service, _instance, eg, vsomeip::DEFAULT_MAJOR);
                                    std::cout << "[svc] Subscribed to gateway eventgroup 0x" << std::hex << eg << std::dec << " (" << eg << ")" << std::endl;
                                }
                            }
                        }
                    }
                );
                
                app_->request_service(route.service_id, route.instance_id);
            }
        }
    }

    void setup_publishers() {
        // Track offered services to avoid duplicates
        std::set<std::pair<uint16_t, uint16_t>> offered_services;

        // Process all S2Z routes: offer services and events
        for (const auto& route : mapping_.s2z) {
            // Offer service ONCE per service/instance
            auto service_key = std::make_pair(route.service_id, route.instance_id);
            if (offered_services.insert(service_key).second) {
                app_->offer_service(route.service_id, route.instance_id);
                std::cout << "[svc] Service offered: 0x" << std::hex 
                          << route.service_id << ".0x" << route.instance_id << std::dec << std::endl;
            }

            // Offer event for publishing to gateway
            std::set<vsomeip::eventgroup_t> groups{
                static_cast<vsomeip::eventgroup_t>(route.event_group_id)
            };
            
            app_->offer_event(
                route.service_id, 
                route.instance_id, 
                route.event_id, 
                groups,
                vsomeip::event_type_e::ET_EVENT,
                std::chrono::milliseconds::zero(),
                false, true, nullptr,
                vsomeip::reliability_type_e::RT_UNRELIABLE
            );

            // Send initial notification to gateway.
            // For typed scalar routes (e.g. uint8 ADAS distance zone), publish the
            // right-width bytes so the gateway's decoder accepts them; otherwise
            // fall back to the legacy "zenoh_key:initial" string payload.
            auto initial_p = vsomeip::runtime::get()->create_payload();
            if (route.someip_type == SignalType::U8) {
                vsomeip::byte_t byte0 = 0;
                initial_p->set_data(&byte0, 1);
            } else {
                std::string initial_payload = route.zenoh_key + ":initial";
                initial_p->set_data(
                    reinterpret_cast<const vsomeip::byte_t*>(initial_payload.data()),
                    initial_payload.size()
                );
            }
            app_->notify(route.service_id, route.instance_id, route.event_id, initial_p);
            
            std::cout << "[svc] Offering event 0x" << std::hex << route.event_id 
                      << std::dec << " (" << route.event_id << ")" << " → " << route.zenoh_key << std::endl;
        }
    }

    void start_notifiers() {
        // Create a dedicated notifier thread for each event we publish
        for (const auto& route : mapping_.s2z) {
            notifier_threads_.emplace_back([this, route]() {
                float counter = 0.0f;
                std::uint8_t zone = 0;  // ADAS distance zone 0..3, cycled for uint8 routes

                std::cout << "[svc] Notifier started for event 0x" << std::hex
                          << route.event_id << std::dec << " (" << route.event_id << ")"
                          << " → " << route.zenoh_key << std::endl;

                while (running.load()) {
                    try {
                        auto p = vsomeip::runtime::get()->create_payload();

                        if (route.someip_type == SignalType::U8) {
                            // Typed scalar route: publish a 1-byte uint8 zone 0..3,
                            // cycling 0->1->2->3->0 every period. The gateway decodes
                            // uint8 and re-encodes to a string ("0".."3") for Zenoh.
                            vsomeip::byte_t byte = zone;
                            p->set_data(&byte, 1);
                            std::cout << "[svc] → Notifying event 0x" << std::hex
                                      << route.event_id << std::dec << " (" << route.event_id << ")"
                                      << " uint8 zone=" << static_cast<int>(zone)
                                      << " → " << route.zenoh_key << std::endl;
                            zone = static_cast<std::uint8_t>((zone + 1) % 4);
                        } else {
                            // Legacy string payload: "prefix:counter"
                            std::string prefix = route.zenoh_key;
                            size_t last_slash = prefix.find_last_of('/');
                            if (last_slash != std::string::npos) {
                                prefix = prefix.substr(last_slash + 1);
                            }
                            std::string payload = prefix + ":" + std::to_string(counter++);
                            p->set_data(
                                reinterpret_cast<const vsomeip::byte_t*>(payload.data()),
                                payload.size()
                            );
                            std::cout << "[svc] → Notifying event 0x" << std::hex
                                      << route.event_id << std::dec << " (" << route.event_id << ")"
                                      << " with: '" << payload << "'" << std::endl;
                        }

                        app_->notify(route.service_id, route.instance_id, route.event_id, p);
                        
                        // Wait 2 seconds or until shutdown signal
                        std::unique_lock<std::mutex> lock(shutdown_mutex);
                        shutdown_condition.wait_for(lock, std::chrono::seconds(2), 
                                                   []{ return !running.load(); });
                    } catch (const std::exception& e) {
                        std::cerr << "[svc] Error in notifier: " << e.what() << std::endl;
                    }
                }
                
                std::cout << "[svc] Notifier stopped for event 0x" << std::hex 
                          << route.event_id << std::dec << " (" << route.event_id << ")" << std::endl;
            });
        }
    }

    void run() {
        // Start SOME/IP runtime in separate thread
        runtime_thread_ = std::thread([this]() {
            std::cout << "[svc] Starting SOME/IP runtime" << std::endl;
            app_->start();
            std::cout << "[svc] SOME/IP runtime stopped" << std::endl;
        });
        
        std::cout << "[svc] Running. Press Ctrl+C to exit.\n";
        
        // Wait for shutdown signal
        std::unique_lock<std::mutex> lock(shutdown_mutex);
        shutdown_condition.wait(lock, []{ return !running.load(); });
    }

    void shutdown() {
        std::cout << "[svc] Shutting down..." << std::endl;
        
        app_->stop();
        
        // Wait for runtime thread to finish
        if (runtime_thread_.joinable()) {
            runtime_thread_.join();
        }
        
        // Wait for all notifier threads to finish
        for (auto& thread : notifier_threads_) {
            if (thread.joinable()) {
                thread.join();
            }
        }
        
        std::cout << "[svc] Clean shutdown complete" << std::endl;
    }

private:
    Mapping mapping_;
    std::shared_ptr<vsomeip::application> app_;
    std::thread runtime_thread_;
    std::vector<std::thread> notifier_threads_;
};

int main(int argc, char* argv[]) {
    // Register signal handlers for graceful shutdown
    std::signal(SIGINT, signal_handler);
    std::signal(SIGTERM, signal_handler);
    std::signal(SIGHUP, signal_handler);
    
    std::cout << "Starting service..." << std::endl;
    
    try {
        // Load mapping configuration from JSON file
        std::string config_path = (argc > 1) ? argv[1] : "../config/mapping.json";
        std::cout << "[svc] Loading mapping from: " << config_path << std::endl;
        
        Mapping mapping = load_mapping(config_path);
        
        std::cout << "[svc] Configuration loaded:" << std::endl;
        std::cout << "  Events to receive (zenoh_to_someip): " << mapping.z2s.size() << std::endl;
        std::cout << "  Events to publish (someip_to_zenoh): " << mapping.s2z.size() << std::endl;
        
        // Create and run SOME/IP service
        ConfigurableSomeipService service(mapping);
        
        if (!service.init()) {
            return 1;
        }
        
        service.setup_receivers();
        service.setup_publishers();
        service.start_notifiers();
        service.run();
        service.shutdown();
        
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "[svc] Error: " << e.what() << std::endl;
        return 1;
    }
}
