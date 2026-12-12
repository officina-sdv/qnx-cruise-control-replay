// SPDX-License-Identifier: Apache-2.0
#include "someip_bridge.hpp"

#include <map>
#include <iostream>
#include <set>
#include <cstdint>

#include <cstring>
#include <string>
#include <sstream>

#include <thread>
#include <chrono>

#include <cctype>
#include <cmath>
#include <cstring>
#include <string>
#include "timestamp_utils.hpp"

static bool looksLikeTextNumber(const uint8_t* data, std::size_t size) {
    if (!data || size == 0) return false;

    for (std::size_t i = 0; i < size; ++i) {
        unsigned char c = static_cast<unsigned char>(data[i]);

        if (std::isspace(c)) continue;

        if (std::isdigit(c) ||
            c == '+' || c == '-' ||
            c == '.' || c == 'e' || c == 'E' ||
            c == '"' || c == '\'') {
            continue;
        }

        return false;
    }
    return true;
}

static bool zenohPayloadToFloat32(const uint8_t* data,
                                  std::size_t size,
                                  float& out)
{
    if (!data || size == 0) {
        return false;
    }

    // 1) Prefer text parsing if payload looks textual
    if (looksLikeTextNumber(data, size)) {
        try {
            std::string s(reinterpret_cast<const char*>(data), size);

            // trim quotes
            if (!s.empty() && (s.front() == '"' || s.front() == '\'')) s.erase(0, 1);
            if (!s.empty() && (s.back()  == '"' || s.back()  == '\'')) s.pop_back();

            out = std::stof(s);
            return std::isfinite(out);
        } catch (...) {
            // fall through
        }
    }

    // 2) Otherwise, accept raw float32 binary
    if (size == sizeof(float)) {
        std::memcpy(&out, data, sizeof(float));
        return std::isfinite(out);
    }

    return false;
}


static const char* convert_err_name(ConvertErr e) {
    switch (e) {
        case ConvertErr::Ok:             return "ok";
        case ConvertErr::ParseError:     return "parse-error";
        case ConvertErr::RangeError:     return "range-error";
        case ConvertErr::TrailingChars:   return "trailing-chars";
        case ConvertErr::SrcSizeMismatch: return "src-size-mismatch";
        case ConvertErr::Truncation:     return "truncation";
        case ConvertErr::BadBoolToken:   return "bad-bool-token";
    }
    return "unknown";
}


SomeipBridge::SomeipBridge() : initialized_(false) {
}

SomeipBridge::~SomeipBridge() {
    if (app_ && initialized_) {
        app_->stop();
        if (someip_thread_.joinable()) {
            someip_thread_.join();
        }
    }
}

bool SomeipBridge::init() {
    // Default: the X-Verse network configuration (own routing manager on
    // 172.31.42.2). Local test setups select another one, e.g.
    // VSOMEIP_CONFIGURATION=../config/vsomeip.gateway-local.json.
    setenv("VSOMEIP_CONFIGURATION", "../config/vsomeip.gateway.json", 0);

    // Create SOME/IP application
    app_ = vsomeip::runtime::get()->create_application("gateway");
    if (!app_->init()) {
        std::cerr << log_prefix()
                  << "Failed to initialize SOME/IP application" << std::endl;
        std::cerr.flush();
        return false;
    }

    // One payload, reused for every z2S notify (no create_payload() per message).
    payload_out_ = vsomeip::runtime::get()->create_payload();

    initialized_ = true;
    return true;
}

void SomeipBridge::start(const std::vector<S2ZRoute>& s2z_routes,
                         const std::vector<Z2SRoute>& z2s_routes,
                         std::shared_ptr<moodycamel::BlockingConcurrentQueue<GatewayMessage>> q) {
    if (!initialized_) {
        if (!init()) {
            std::cerr << log_prefix()
                      << "Failed to initialize SOME/IP bridge" << std::endl;
            std::cerr.flush();
            return;
        }
    }
    
    std::cout << log_prefix()
              << "Setting up SOME/IP bridge..." << std::endl;
    std::cout.flush();
    
    queue = q;
    routes_ = s2z_routes;

    // ========== SETUP FOR S2Z (SOME/IP → Zenoh) ==========
    std::set<std::pair<uint16_t, uint16_t>> s2z_registered_services;
    
    for (const auto& route : s2z_routes) {
        std::cout << log_prefix()
                  << "Setting up S2Z route: service=0x" << std::hex << route.service_id << std::dec << " (" << route.service_id << ")"
                  << " instance=0x" << std::hex << route.instance_id << std::dec << " (" << route.instance_id << ")"
                  << " event=0x" << std::hex << route.event_id << std::dec << " (" << route.event_id << ")"
                  << " → zenoh_key=" << route.zenoh_key << std::dec << std::endl;
        std::cout.flush();

        // Register event handler
        app_->register_message_handler(
            route.service_id, route.instance_id, route.event_id,
            [this, route](const std::shared_ptr<vsomeip::message>& response) {
                auto payload = response->get_payload();
                auto data = payload->get_data();
                auto size = payload->get_length();

                std::cout << log_prefix()
                          << "[Gateway] Received event 0x" << std::hex << response->get_method()
                          << std::dec << " (" << response->get_method() << ") with " << size << " bytes";

                if (size == 0) {
                    std::cout << log_prefix()
                              << " [Gateway] empty payload" << std::endl;
                    std::cout.flush();
                    return;
                }

                // S2Z: the SOME/IP bridge forwards the RAW SOME/IP bytes (in someip_type).
                // The Zenoh-side conversion (someip_type -> zenoh_type) is owned by the
                // zenoh bridge, not here. The route's types/scale ride the message so the
                // router/zenoh side never re-looks-up the route on the hot path.
                S2ZMessage msg;
                msg.service_id  = response->get_service();
                msg.instance_id = response->get_instance();
                msg.event_id    = response->get_method();
                msg.zenoh_key   = route.zenoh_key;
                msg.someip_type = route.someip_type;
                msg.zenoh_type  = route.zenoh_type;
                msg.scale       = route.scale;
                msg.byte_order  = route.byte_order;
                msg.payload.assign(data, data + size);

                std::cout << log_prefix()
                          << " -> enqueue raw someip bytes (" << size << "B) ["
                          << route.zenoh_key << "] " << signal_type_name(route.someip_type)
                          << " -> " << signal_type_name(route.zenoh_type) << std::endl;

                queue->enqueue(GatewayMessage{std::move(msg)});
                std::cout.flush();
            }
        );

        // Request event
        std::set<vsomeip::eventgroup_t> groups{route.event_group_id};
        app_->request_event(
            route.service_id, route.instance_id, route.event_id, groups,
            vsomeip::event_type_e::ET_EVENT, 
            vsomeip::reliability_type_e::RT_UNRELIABLE
        );
        
        std::cout << log_prefix()
                  << "Requested event 0x" << std::hex << route.event_id << std::dec << " (" << route.event_id << ")" << std::endl;
        
        // Register availability handler ONCE per service/instance
        auto service_key = std::make_pair(route.service_id, route.instance_id);
        if (s2z_registered_services.insert(service_key).second) {
            app_->register_availability_handler(
                route.service_id, route.instance_id,
                [this, s2z_routes](vsomeip::service_t _service, vsomeip::instance_t _instance, bool _is_available) {
                    std::cout << log_prefix()
                              << "[Gateway] S2Z Service 0x" << std::hex << _service << std::dec << " (" << _service << ")" << "." << _instance
                              << " is " << (_is_available ? "available" : "not available") << std::dec << std::endl;
                    std::cout.flush();

                    if (_is_available) {
                        // Find and subscribe to all eventgroups for this service/instance,
                        // with the route's interface major version (a remote provider
                        // rejects a subscription with another major).
                        std::map<vsomeip::eventgroup_t, vsomeip::major_version_t> all_eventgroups;
                        for (const auto& r : s2z_routes) {
                            if (r.service_id == _service && r.instance_id == _instance) {
                                all_eventgroups.emplace(r.event_group_id, r.major);
                            }
                        }

                        // Subscribe to each unique eventgroup ONCE
                        for (const auto& [eg, major] : all_eventgroups) {
                            app_->subscribe(_service, _instance, eg, major);
                            std::cout << log_prefix()
                                      << "[Gateway] Subscribed to S2Z eventgroup 0x" << std::hex << eg << std::dec << " (" << eg << ")"
                                      << " major " << static_cast<unsigned>(major) << std::endl;
                            std::cout.flush();
                        }
                    }
                }
            );
            
            app_->request_service(route.service_id, route.instance_id);
        }
    }

    // ========== SETUP FOR Z2S (Zenoh → SOME/IP) ==========
    std::set<std::pair<uint16_t, uint16_t>> z2s_offered_services;
    
    for (const auto& route : z2s_routes) {
        std::cout << log_prefix()
                  << "[Gateway] Setting up Z2S route: zenoh_key=" << route.zenoh_key
                  << " → service=0x" << std::hex << route.service_id << std::dec << " (" << route.service_id << ")"
                  << " instance=0x" << std::hex << route.instance_id << std::dec << " (" << route.instance_id << ")"
                  << " event=0x" << std::hex << route.event_id << std::dec << " (" << route.event_id << ")" << std::endl;
        
        // Offer service ONCE per service/instance
        auto service_key = std::make_pair(route.service_id, route.instance_id);
        if (z2s_offered_services.insert(service_key).second) {
            app_->offer_service(route.service_id, route.instance_id, route.major, vsomeip::DEFAULT_MINOR);
            std::cout << log_prefix()
                      << "[Gateway] Offering Z2S service 0x" << std::hex << route.service_id << std::dec << " (" << route.service_id << ")"
                      << " instance 0x" << std::hex  << route.instance_id << std::dec <<  " (" << route.instance_id << ")"
                      << " major " << static_cast<unsigned>(route.major) << std::endl;
        }
        
        // Offer event
        std::set<vsomeip::eventgroup_t> groups{route.event_group_id};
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
        
        std::cout << log_prefix()
                  << "[Gateway] Offering Z2S event 0x" << std::hex << route.event_id << std::dec << " (" << route.event_id << ")"
                  << std::dec << " for: " << route.zenoh_key << std::endl;
    }

    std::cout << log_prefix()
              << "SOME/IP bridge started" << std::endl;
    std::cout.flush();
    
    someip_thread_ = std::thread([this]() {
        std::cout << log_prefix()
                  << "SOME/IP thread started" << std::endl;
        std::cout.flush();
        app_->start();
        std::cout << log_prefix()
                  << "SOME/IP thread ended" << std::endl;
        std::cout.flush();
    });
}

void SomeipBridge::publish(uint16_t service_id, uint16_t instance_id, uint16_t event_id,
                           std::vector<uint8_t>&& data, SignalType zenoh_type,
                           SignalType someip_type, float scale, ByteOrder byte_order,
                           const std::string& zenoh_key) {
    if (!app_ || !initialized_ || !payload_out_) {
        std::cerr << log_prefix()
                  << "SOME/IP not initialized" << std::endl;
        std::cerr.flush();
        return;
    }

    // --- Retained special-case: delta_speed owns its float parse, de-dup, and
    //     reset pulse. Stateful business logic kept out of the generic engine.
    if (zenoh_key == "vehicle/control/delta_speed") {
        float delta_speed = 0.0f;
        if (!zenohPayloadToFloat32(data.data(), data.size(), delta_speed)) {
            std::cerr << log_prefix()
                      << "[Gateway] Invalid delta_speed payload, dropping\n";
            return;
        }

        std::cout << log_prefix()
                  << "[Gateway] Incoming delta_speed from Zenoh = "
                  << delta_speed << " km/h" << std::endl;

        if (delta_speed == 0.0f) {
            std::cout << log_prefix()
                      << "[Gateway] Source delta_speed=0 ignored (bridge owns reset pulse)"
                      << std::endl;
            return;
        }

        std::uint64_t my_generation = 0;
        bool drop_duplicate = false;

        {
            std::lock_guard<std::mutex> lk(delta_mutex_);

            if (delta_waiting_for_reset_ && delta_speed == last_delta_sent_) {
                drop_duplicate = true;
            } else {
                last_delta_sent_ = delta_speed;
                delta_waiting_for_reset_ = true;
                my_generation = ++delta_generation_;
            }
        }

        if (drop_duplicate) {
            std::cout << log_prefix()
                      << "[Gateway] Duplicate delta_speed dropped: "
                      << delta_speed << std::endl;
            return;
        }

        NotifyFloatEvent(service_id, instance_id, event_id, delta_speed);
        ScheduleDeltaReset(service_id, instance_id, event_id, my_generation);

        return;  // IMPORTANT: do not fall through to the generic path
    }

    // --- Config-driven conversion for every other route.
    //     Same type on both networks -> zero-copy: move the buffer into the reused
    //     payload (no byte copy). Different type -> decode/re-encode into the
    //     thread-local scratch and copy the small result into the reused payload.
    if (zenoh_type == someip_type) {
        payload_out_->set_data(std::move(data));
    } else {
        ByteView src(data.data(), data.size());
        ConvertResult res = convert_payload(src, zenoh_type, someip_type, scale, byte_order);
        if (res.err != ConvertErr::Ok) {
            std::cerr << log_prefix()
                      << "[Gateway] Conversion error (" << convert_err_name(res.err)
                      << ") for [" << zenoh_key << "] "
                      << signal_type_name(zenoh_type) << " -> "
                      << signal_type_name(someip_type) << ", dropping\n";
            std::cerr.flush();
            return;
        }
        // Copy the converted bytes (<=8 typed / <=32 ASCII) into the reused payload.
        payload_out_->set_data(res.bytes.data, res.bytes.size);
    }

    app_->notify(service_id, instance_id, event_id, payload_out_);

    std::cout << log_prefix()
              << "[Gateway] Notified event 0x" << std::hex << event_id << std::dec
              << " (" << event_id << ") on service 0x" << std::hex << service_id << std::dec
              << " (" << service_id << ") instance 0x" << std::hex << instance_id << std::dec
              << " (" << instance_id << ") [" << zenoh_key << "] "
              << signal_type_name(zenoh_type) << " -> " << signal_type_name(someip_type)
              << " " << payload_out_->get_length() << "B" << std::endl;
    std::cout.flush();
}

void SomeipBridge::NotifyFloatEvent(uint16_t service_id,
                                    uint16_t instance_id,
                                    uint16_t event_id,
                                    float value) {
    if (!app_ || !initialized_) {
        return;
    }

    std::vector<uint8_t> payload(sizeof(float));
    std::memcpy(payload.data(), &value, sizeof(float));

    auto p = vsomeip::runtime::get()->create_payload();
    p->set_data(payload.data(), payload.size());
    app_->notify(service_id, instance_id, event_id, p);

    std::cout << log_prefix()
              << "[Gateway] NotifyFloatEvent service=0x" << std::hex << service_id
              << " instance=0x" << instance_id
              << " event=0x" << event_id
              << std::dec << " value=" << value << std::endl;
}

void SomeipBridge::ScheduleDeltaReset(uint16_t service_id,
                                      uint16_t instance_id,
                                      uint16_t event_id,
                                      std::uint64_t generation) {
    std::thread([this, service_id, instance_id, event_id, generation]() {
        std::this_thread::sleep_for(std::chrono::milliseconds(kDeltaResetDelayMs));

        bool should_send_reset = false;

        {
            std::lock_guard<std::mutex> lk(delta_mutex_);

            // Ignore stale reset threads
            if (generation != delta_generation_) {
                return;
            }

            delta_waiting_for_reset_ = false;
            last_delta_sent_ = 0.0f;
            should_send_reset = true;
        }

        if (should_send_reset) {
            NotifyFloatEvent(service_id, instance_id, event_id, 0.0f);
            std::cout << log_prefix()
                      << "[Gateway] delta_speed reset pulse sent (0.0)" << std::endl;
        }
    }).detach();
}
