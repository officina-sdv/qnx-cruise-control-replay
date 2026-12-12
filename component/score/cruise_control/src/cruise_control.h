/********************************************************************************
 * Copyright (c) 2026 Contributors to the Eclipse Foundation
 *
 * See the NOTICE file(s) distributed with this work for additional
 * information regarding copyright ownership.
 *
 * This program and the accompanying materials are made available under the
 * terms of the Apache License Version 2.0 which is available at
 * https://www.apache.org/licenses/LICENSE-2.0
 *
 * SPDX-License-Identifier: Apache-2.0
 ********************************************************************************/

#ifndef SCORE_CRUISE_CONTROL_CRUISE_CONTROL_H_
#define SCORE_CRUISE_CONTROL_CRUISE_CONTROL_H_

#include <atomic>
#include <chrono>
#include <cstdint>
#include <functional>
#include <memory>
#include <mutex>
#include <string>
#include <thread>

#include "score/cruise_control/src/cruise_control_types.h"
#include "score/cruise_control/src/diagnostic_publisher.h"
#include "score/cruise_control/src/signal_loss_guard.h"
#include "score/mw/com/runtime.h"

namespace score::cruise_control {

class PIDController {
   public:
    PIDController(double kp, double ki, double kd, double accel_max, double accel_min)
        : kp_(kp), ki_(ki), kd_(kd), accel_max_(accel_max), accel_min_(accel_min) {}

    void Reset();
    double Compute(double current_velocity_kmh, double target_velocity_kmh, std::int64_t current_time_ns);

   private:
    double ComputeDeltaTime(std::int64_t current_time_ns);
    double ClampAcceleration(double accel) const;

    static constexpr double kDefaultDtS = 0.02;
    static constexpr double kNsToSec = 1e-9;
    double kp_;
    double ki_;
    double kd_;
    double accel_max_;
    double accel_min_;
    double integral_error_{0.0};
    double last_error_{0.0};
    std::int64_t last_time_ns_{0};
};

class CruiseControlInputHandler {
   public:
    struct InputState {
        float timestamp_ms{0.0F};
        float ego_velocity_kmh{0.0F};
        float delta_speed_kmh{0.0F};
        bool cc_engage_requested{false};
        std::uint64_t speed_received_ns{0};  ///< CLOCK_MONOTONIC of the last speed sample
        std::uint64_t speed_accepted_ns{0};  ///< ... of the last speed sample that decoded
    };

    using InputCallback = std::function<void(const InputState&)>;

    explicit CruiseControlInputHandler(const score::mw::com::InstanceSpecifier& spec);
    bool Initialize();
    void Cleanup();
    void RegisterInputCallback(InputCallback callback);

   private:
    score::mw::com::InstanceSpecifier spec_;
    score::cpp::optional<cc_types::CruiseControlInputProxy> input_proxy_;
    std::mutex input_state_mutex_;
    InputState current_input_;
    InputCallback input_callback_;
    std::chrono::steady_clock::time_point last_input_log_time_{};
    bool has_logged_input_summary_{false};

    bool SetupInputHandlers();
    void NotifyInputChange();
    void UnsubscribeAll();

    static constexpr int kSubscribeDepth = 1;
    static constexpr int kGetSamplesMax = 1;

    template <typename EventType, typename ExtractorFunc>
    bool SetupInputHandler(EventType& event, std::size_t event_index, ExtractorFunc extractor) {
        auto* event_ptr = &event;
        const auto handler_result = event.SetReceiveHandler([this, event_ptr, extractor]() {
            const auto samples_result = event_ptr->GetNewSamples(
            [this, extractor](const auto& sample) {
                    InputState input;
                    bool should_log_summary = false;
                    const auto now = std::chrono::steady_clock::now();
                    {
                        std::lock_guard<std::mutex> lock(input_state_mutex_);
                        extractor(sample);
                        input = current_input_;
                        if (!has_logged_input_summary_ || now - last_input_log_time_ >= std::chrono::milliseconds(500)) {
                            last_input_log_time_ = now;
                            has_logged_input_summary_ = true;
                            should_log_summary = true;
                        }
                    }
                    if (should_log_summary) {
                        score::mw::log::LogInfo("CRUI")
                            << "Input status: timestamp=" << input.timestamp_ms << " ms, ego_velocity="
                            << input.ego_velocity_kmh << " km/h, delta_speed=" << input.delta_speed_kmh
                            << " km/h, engage=" << static_cast<unsigned int>(input.cc_engage_requested);
                    }
                    if (input.delta_speed_kmh != 0.0F) {
                        score::mw::log::LogInfo("CRUI")
                            << "Received ego_delta_speed_sts command: " << input.delta_speed_kmh << " km/h";
                    }
                    NotifyInputChange();
                },
                kGetSamplesMax);
            if (!samples_result.has_value()) {
                score::mw::log::LogError("CRUI")
                    << "GetNewSamples failed for CruiseControlInput event: "
                    << samples_result.error().Message();
            }
        });
        if (!handler_result.has_value()) {
            score::mw::log::LogError("CRUI")
                << "Failed to set receive handler for CruiseControlInput event index " << event_index
                << ": " << handler_result.error().Message();
            return false;
        }
        const auto subscribe_result = event.Subscribe(kSubscribeDepth);
        if (!subscribe_result.has_value()) {
            score::mw::log::LogError("CRUI")
                << "Failed to subscribe to CruiseControlInput event index " << event_index << ": "
                << subscribe_result.error().Message();
            return false;
        }
        score::mw::log::LogInfo("CRUI") << "Subscribed to CruiseControlInput event index " << event_index;
        return true;
    }
};

class CruiseControlOutputHandler {
   public:
    explicit CruiseControlOutputHandler(const score::mw::com::InstanceSpecifier& spec);
    bool Initialize();
    void Cleanup();
    bool SendTargetSpeed(float target_speed_kmh);
    bool SendThrottleRequest(float throttle_mps2);
    bool SendCancelRequest(bool cancel);

   private:
    score::mw::com::InstanceSpecifier spec_;
    score::cpp::optional<cc_types::CruiseControlOutputSkeleton> output_skeleton_;
    std::atomic<bool> target_speed_failure_logged_{false};
    std::atomic<bool> throttle_request_failure_logged_{false};
    std::atomic<bool> cancel_request_failure_logged_{false};

    template <typename EventType, typename Func>
    bool SendOutputSignal(EventType& event, std::size_t event_index, std::atomic<bool>& failure_logged, Func func) {
        if (!output_skeleton_.has_value()) {
            if (!failure_logged.exchange(true)) {
                score::mw::log::LogError("CRUI")
                    << "CruiseControlOutput skeleton unavailable for event index " << event_index;
            }
            return false;
        }
        auto result = event.Allocate();
        if (!result.has_value()) {
            if (!failure_logged.exchange(true)) {
                score::mw::log::LogError("CRUI") << "Allocate failed for CruiseControlOutput event index "
                                                  << event_index << ": " << result.error().Message();
            }
            return false;
        }
        auto msg = std::move(result).value();
        func(msg);
        const auto send_result = event.Send(std::move(msg));
        if (!send_result.has_value()) {
            if (!failure_logged.exchange(true)) {
                score::mw::log::LogError("CRUI") << "Send failed for CruiseControlOutput event index "
                                                  << event_index << ": " << send_result.error().Message();
            }
            return false;
        }
        return true;
    }
};

class CruiseControl {
   public:
    CruiseControl();
    ~CruiseControl();

    bool Initialize();
    void Run();
    void Stop();
    void UpdateState(const CruiseControlInputHandler::InputState& input);

   private:
    std::unique_ptr<CruiseControlInputHandler> input_handler_;
    std::unique_ptr<CruiseControlOutputHandler> output_handler_;
    DiagnosticPublisher diagnostic_publisher_;
    PIDController pid_controller_{kController_kP, kController_kI, kController_kD, kAccelMax, kAccelMin};
    std::atomic<bool> stop_requested_{false};
    std::atomic<double> target_speed_kmh_{0.0};
    std::atomic<bool> initialized_{false};
    std::atomic<bool> cc_enabled_{false};
    // Mirrors signal_loss_guard_'s latch for the input thread (UpdateState).
    std::atomic<bool> cc_cancel_latched_{false};

    static constexpr double kController_kP = 0.25;
    static constexpr double kController_kI = 0.03;
    static constexpr double kController_kD = 0.12;
    static constexpr double kAccelMax = 2.0;
    static constexpr double kAccelMin = -3.0;
    static constexpr int kControlPeriodMs = 50;
    static constexpr const char* kInputInstancePath = "cc/input";
    static constexpr const char* kOutputInstancePath = "cc/output";
    static constexpr double kKmhToMs = 1.0 / 3.6;
    static constexpr double kMsToNs = 1e6;
    static constexpr double kTargetSpeedMin = 0.0;
    static constexpr double kTargetSpeedMax = 1000.0;
    // Speed-signal contract, declared once by the deployment (entrypoint.sh) and read by
    // both this app and the diagnostics gateway: max accepted age of the speed signal
    // plus the TimeBased failed debounce, i.e. the moment DTC `CC.LostCommunication` is
    // confirmed. Not declared -> 0 -> cruise control unavailable (fail closed).
    static std::uint64_t SignalLossThresholdFromEnv();

    void OnInputReceived(const CruiseControlInputHandler::InputState& input);
    void ControlLoop();
    void StartControlThread();
    void StopControlThread();
    bool IsInitialized() const;
    void SuperviseSpeedSignal(const CruiseControlInputHandler::InputState& snapshot, std::uint64_t now_ns);
    void Disengage();

    // Owned by the control loop; only the immutable threshold is read elsewhere.
    SignalLossGuard signal_loss_guard_{SignalLossThresholdFromEnv()};
    std::mutex input_mutex_;
    std::mutex controller_mutex_;
    CruiseControlInputHandler::InputState input_snapshot_;
    std::chrono::steady_clock::time_point last_input_time_;
    std::thread control_thread_;
    std::atomic<bool> control_thread_running_{false};
};

}  // namespace score::cruise_control

#endif  // SCORE_CRUISE_CONTROL_CRUISE_CONTROL_H_
