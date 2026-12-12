#include "car_simulation.h"

#include <chrono>
#include <iostream>
#include <set>
#include <thread>

static constexpr char kLogContext[] = "SimCar";

// Helper to build payloads from scalars (native endianness)
template <typename T>
static std::shared_ptr<vsomeip::payload> make_payload(const T &value) {
    auto p = vsomeip::runtime::get()->create_payload();
    p->set_data(reinterpret_cast<const vsomeip::byte_t*>(&value), sizeof(T));
    return p;
}

CarSimulation::CarSimulation()
    : app_(vsomeip::runtime::get()->create_application("car_simulation")) {}

CarSimulation::~CarSimulation() {
    Stop();
}

bool CarSimulation::Init() {
    if (!app_) {
        std::cerr << kLogContext << ": Failed to create vsomeip application" << std::endl;
        return false;
    }
    if (!app_->init()) {
        std::cerr << kLogContext << ": Failed to initialize vsomeip application" << std::endl;
        return false;
    }

    app_->register_state_handler([this](vsomeip::state_type_e state) { on_state(state); });

    // ---------------- Offer CAR SIM service with individual events ----------------
    {
        app_->offer_event(CAR_SIM_SERVICE_ID, CAR_SIM_INSTANCE_ID, CAR_SIM_SIM_CLOCK_STS_EVENT_ID,
                          {CAR_SIM_SIM_CLOCK_STS_EVENTGROUP_ID});
        app_->offer_event(CAR_SIM_SERVICE_ID, CAR_SIM_INSTANCE_ID, CAR_SIM_EGO_VELOCITY_STS_EVENT_ID,
                          {CAR_SIM_EGO_VELOCITY_STS_EVENTGROUP_ID});
        app_->offer_event(CAR_SIM_SERVICE_ID, CAR_SIM_INSTANCE_ID, CAR_SIM_DELTA_SPEED_STS_EVENT_ID,
                          {CAR_SIM_DELTA_SPEED_STS_EVENTGROUP_ID});
        app_->offer_event(CAR_SIM_SERVICE_ID, CAR_SIM_INSTANCE_ID, CAR_SIM_VCU_CC_ENGAGE_STS_EVENT_ID,
                          {CAR_SIM_VCU_CC_ENGAGE_STS_EVENTGROUP_ID});
        // vcu_cc_disengage_req no longer exists - engage flag carries both states
        app_->offer_service(CAR_SIM_SERVICE_ID, CAR_SIM_INSTANCE_ID,
                    SOMEIP_INTERFACE_VERSION_MAJOR, SOMEIP_INTERFACE_VERSION_MINOR);
    }

    // ---------------- Subscribe to CC service events individually ----------------
    {
        // Per-event handlers
        app_->register_message_handler(
            CC_SERVICE_ID, CC_INSTANCE_ID, CC_ADAS_CC_TARGET_SPEED_STS_EVENT_ID,
            [this](const std::shared_ptr<vsomeip::message>& msg) { on_cc_target_speed_sts(msg); });

        app_->register_message_handler(
            CC_SERVICE_ID, CC_INSTANCE_ID, CC_ADAS_THROTTLE_REQ_EVENT_ID,
            [this](const std::shared_ptr<vsomeip::message>& msg) { on_cc_throttle_req(msg); });

        // Request service & subscribe each event
        app_->request_service(CC_SERVICE_ID, CC_INSTANCE_ID, SOMEIP_INTERFACE_VERSION_MAJOR);
        std::set<vsomeip::eventgroup_t> out_groups{CC_EVENTGROUP_ID};

        app_->request_event(CC_SERVICE_ID, CC_INSTANCE_ID,
                            CC_ADAS_CC_TARGET_SPEED_STS_EVENT_ID, out_groups, vsomeip::event_type_e::ET_EVENT);
        app_->request_event(CC_SERVICE_ID, CC_INSTANCE_ID,
                            CC_ADAS_THROTTLE_REQ_EVENT_ID, out_groups, vsomeip::event_type_e::ET_EVENT);

        app_->subscribe(CC_SERVICE_ID, CC_INSTANCE_ID, CC_EVENTGROUP_ID, SOMEIP_INTERFACE_VERSION_MAJOR);
    }

    app_->start();

    std::cout << kLogContext << ": SOME/IP services configured" << std::endl;
    std::cout << kLogContext << ": Offering CAR_SIM (SvcID: 0x" << std::hex << CAR_SIM_SERVICE_ID << std::dec << ")" << std::endl;
    std::cout << kLogContext << ": Subscribing to CC (SvcID: 0x" << std::hex << CC_SERVICE_ID << std::dec << ")" << std::endl;

    return true;
}

void CarSimulation::on_state(vsomeip::state_type_e state) {
    if (state == vsomeip::state_type_e::ST_REGISTERED) {
        std::cout << kLogContext << ": Application registered and ready" << std::endl;
        Run();
    }
}

// -------------------- CC handlers (subscription) --------------------

void CarSimulation::on_cc_target_speed_sts(const std::shared_ptr<vsomeip::message>& msg) {
    auto p = msg->get_payload();
    if (!p || p->get_length() < sizeof(float)) {
        std::cerr << kLogContext << ": ADAS_CC_TARGET_SPEED_STS invalid payload" << std::endl;
        return;
    }
    const float target_speed_kmh = *(reinterpret_cast<const float*>(p->get_data()));
    last_target_speed_kmh_.store(target_speed_kmh);
    received_target_speed_.store(true);
    received_target_speed_count_.fetch_add(1, std::memory_order_relaxed);
}

void CarSimulation::on_cc_throttle_req(const std::shared_ptr<vsomeip::message>& msg) {
    auto p = msg->get_payload();
    if (!p || p->get_length() < sizeof(float)) {
        std::cerr << kLogContext << ": ADAS_THROTTLE_REQ invalid payload" << std::endl;
        return;
    }
    const float throttle_request_mps2 = *(reinterpret_cast<const float*>(p->get_data()));
    current_accel_mps2_.store(throttle_request_mps2);
    received_throttle_request_.store(true);
    received_throttle_request_count_.fetch_add(1, std::memory_order_relaxed);
}

// -------------------- CAR SIM publishers (provider) --------------------

void CarSimulation::publish_car_sim_clock(float timestamp_ms) {
    auto payload = make_payload<float>(timestamp_ms);
    app_->notify(CAR_SIM_SERVICE_ID, CAR_SIM_INSTANCE_ID, CAR_SIM_SIM_CLOCK_STS_EVENT_ID, payload);
}

void CarSimulation::publish_car_sim_ego_velocity(float speed_kmh) {
    auto payload = make_payload<float>(speed_kmh);
    app_->notify(CAR_SIM_SERVICE_ID, CAR_SIM_INSTANCE_ID, CAR_SIM_EGO_VELOCITY_STS_EVENT_ID, payload);
}

void CarSimulation::publish_car_sim_delta_speed(float delta_speed_kmh) {
    auto payload = make_payload<float>(delta_speed_kmh);
    app_->notify(CAR_SIM_SERVICE_ID, CAR_SIM_INSTANCE_ID, CAR_SIM_DELTA_SPEED_STS_EVENT_ID, payload);
}

void CarSimulation::publish_car_sim_vcu_cc_engage_sts(uint8_t engaged) {
    auto payload = make_payload<uint8_t>(engaged);
    app_->notify(CAR_SIM_SERVICE_ID, CAR_SIM_INSTANCE_ID, CAR_SIM_VCU_CC_ENGAGE_STS_EVENT_ID, payload);
    static int last_logged_state = -1;
    if (last_logged_state != static_cast<int>(engaged)) {
        last_logged_state = static_cast<int>(engaged);
        std::cout << kLogContext << ": Published vcu_cc_engage_sts: " << last_logged_state << std::endl;
    }
}

void CarSimulation::Run() {
    stop_requested_ = false;

    std::cout << kLogContext << ": Car simulation started (50 ms cycle)" << std::endl;

    // --- Simulation configuration ---
    const double cycle_time_sec = 0.05;     // 50 ms
    const double kReachTolKmh   = 0.5;      // tolerance to consider "reached target"
    const float kDeltaSpeedKmh = 5.0f;     // how much each "press" changes the target speed
    const int    kPlusPresses   = 6;        // "press +kDeltaSpeedKmh many times": set how many
    const int    kMinusPresses  = 4;        // press -kDeltaSpeedKmh four times
    const double kReachingTargetTimeout = 30.0;     // seconds to wait max for reaching target
    const double kReachingPhaseOneTimeout = 10.0;     // seconds to wait max for reaching end of phase one

    double velocity_mps = 0.0;
    auto   last_time    = std::chrono::steady_clock::now();

    // Scenario phase control
    enum class Phase { Start, PlusPhase, MinusPhase, Done };
    Phase phase = Phase::Start;

    int plus_remaining  = kPlusPresses;
    int minus_remaining = kMinusPresses;

    float delta_kmh = 0.0f;

    // Track when we started waiting for current target to be reached
    auto wait_start = std::chrono::steady_clock::now();
    auto last_status_log = wait_start;

    // If last_target_speed_kmh_ not available, fall back to "commanded_target_kmh_"
    float commanded_target_kmh = current_speed_kmh_;

    // Helper lambdas
    auto reached_target = [&](double speed_kmh, double target_kmh) -> bool {
        return std::fabs(speed_kmh - target_kmh) <= kReachTolKmh;
    };
    auto elapsed_sec = [&](const auto& t0) -> double {
        return std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    };

    while (!stop_requested_.load()) {
        auto now = std::chrono::steady_clock::now();

        double dt = std::chrono::duration<double>(now - last_time).count();
        last_time = now;
        if (dt <= 0.0 || dt > 0.5) dt = cycle_time_sec; // clamp

        velocity_mps += static_cast<double>(current_accel_mps2_.load()) * dt;
        if (velocity_mps < 0.0) velocity_mps = 0.0;

        current_speed_kmh_ = static_cast<float>(velocity_mps * 3.6f);

        // --- SCENARIO STATE MACHINE -----------------------------------------
        // Use CC-reported target if you have a subscriber, otherwise our commanded one.
        const float target_kmh =
            (last_target_speed_kmh_.load() > 0.0f)
                ? last_target_speed_kmh_.load()
                : commanded_target_kmh;

        switch (phase) {
            case Phase::Start: {
                // Engage once
                publish_car_sim_vcu_cc_engage_sts(1);
                //wait_start = now;
                if (elapsed_sec(wait_start) > kReachingPhaseOneTimeout) {
                    phase = Phase::PlusPhase;
                    wait_start = now;
                }
                break;
            }

            case Phase::PlusPhase: {
                // If we still have +5 presses to do:
                if (plus_remaining > 0) {
                    // Wait until the vehicle speed reaches the current target,
                    // then issue the next +5
                    if (reached_target(current_speed_kmh_, target_kmh) ||
                        elapsed_sec(wait_start) > kReachingTargetTimeout) {
                        delta_kmh = +kDeltaSpeedKmh;                 // one press
                        commanded_target_kmh += kDeltaSpeedKmh;      // track expected target if no CC status
                        --plus_remaining;
                        wait_start = now;                  // reset timeout for next wait
                        std::cout << kLogContext << ": Driver pressed +5 (remaining: "
                                  << plus_remaining << ")\n";
                    }
                } else {
                    // Done with plus phase, move to minus phase
                    phase = Phase::MinusPhase;
                    wait_start = now;
                }
                break;
            }

            case Phase::MinusPhase: {
                if (minus_remaining > 0) {
                    // Wait until vehicle reaches current target, then issue -5
                    if (reached_target(current_speed_kmh_, target_kmh) ||
                        elapsed_sec(wait_start) > kReachingTargetTimeout) {
                        delta_kmh = -kDeltaSpeedKmh;
                        commanded_target_kmh -= kDeltaSpeedKmh;
                        --minus_remaining;
                        wait_start = now;
                        std::cout << kLogContext << ": Driver pressed -5 (remaining: "
                                  << minus_remaining << ")\n";
                    }
                } else {
                    phase = Phase::Done;
                    std::cout << kLogContext << ": Scenario complete.\n";
                }
                break;
            }

            case Phase::Done: {
                // Disengage at the end
                publish_car_sim_vcu_cc_engage_sts(0);
                std::cout << kLogContext << ": Disengaging cruise control.\n";
                scenario_complete_.store(true);
                std::cout << kLogContext << ": E2E outputs observed: target_speed="
                          << received_target_speed_.load() << ", throttle_request="
                          << received_throttle_request_.load() << std::endl;
                return; // end simulation
            }
        }

        const float ts_ms =
            static_cast<float>(
                std::chrono::duration_cast<std::chrono::nanoseconds>(now.time_since_epoch()).count()
            ) / 1'000'000.0f;

        publish_car_sim_clock(ts_ms);
        publish_car_sim_ego_velocity(current_speed_kmh_);
        publish_car_sim_delta_speed(delta_kmh);

        if (now - last_status_log >= std::chrono::milliseconds(500)) {
            last_status_log = now;
            std::cout << kLogContext << ": 500ms status: phase=" << static_cast<int>(phase)
                      << ", sent sim_clock=" << ts_ms << " ms, ego_velocity=" << current_speed_kmh_
                      << " km/h, delta_speed=" << delta_kmh << " km/h, received target_speed="
                      << last_target_speed_kmh_.load() << " km/h ("
                      << received_target_speed_count_.load(std::memory_order_relaxed)
                      << " samples), throttle=" << current_accel_mps2_.load() << " m/s^2 ("
                      << received_throttle_request_count_.load(std::memory_order_relaxed) << " samples)"
                      << std::endl;
        }
        // Reset one delta so it applies only this cycle
        delta_kmh = 0.0f;
        std::this_thread::sleep_for(std::chrono::milliseconds(
            static_cast<int>(cycle_time_sec * 1000)));
    }
}

void CarSimulation::Stop() {
    stop_requested_.store(true);

    if (app_) {
        // Unsubscribe from CC OUTPUT and stop
        app_->unsubscribe(CC_SERVICE_ID, CC_INSTANCE_ID, CC_EVENTGROUP_ID);
        app_->stop();
    }

    std::cout << kLogContext << ": Stop() called" << std::endl;
}

bool CarSimulation::IsScenarioComplete() const {
    return scenario_complete_.load();
}

bool CarSimulation::DidScenarioPass() const {
    return scenario_complete_.load() && received_target_speed_.load() && received_throttle_request_.load();
}
