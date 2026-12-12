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

#include "score/cruise_control/src/cruise_control.h"

#include <algorithm>
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <thread>
#include <utility>

#include "score/mw/log/logging.h"

namespace {

constexpr char kLogContext[] = "CRUI";

template <typename Value, std::size_t MaxMessageSize>
bool ReadRawSample(const score::someip_gateway::serializer::PreSerializedData<MaxMessageSize>& sample,
                   Value& value) {
    if (sample.size != sizeof(Value)) {
        score::mw::log::LogError(kLogContext) << "Unexpected CruiseControlInput payload size";
        return false;
    }
    std::memcpy(&value, sample.data, sizeof(Value));
    return true;
}

template <std::size_t MaxMessageSize, typename Value>
void WriteRawSample(score::someip_gateway::serializer::PreSerializedData<MaxMessageSize>& sample,
                    const Value& value) {
    static_assert(sizeof(Value) <= MaxMessageSize);
    sample.size = sizeof(Value);
    std::memcpy(sample.data, &value, sizeof(Value));
}

}  // namespace

namespace score::cruise_control {

void PIDController::Reset() {
    integral_error_ = 0.0;
    last_error_ = 0.0;
    last_time_ns_ = 0;
}

// req-Id: comp_req__cruise_control__accel_limits
double PIDController::Compute(double current_velocity, double target_velocity, std::int64_t current_time_ns) {
    const double delta_time_s = ComputeDeltaTime(current_time_ns);
    const double error = target_velocity - current_velocity;
    integral_error_ += error * delta_time_s;
    const double derivative = delta_time_s > 0.0 ? (error - last_error_) / delta_time_s : 0.0;
    last_error_ = error;
    return ClampAcceleration(kp_ * error + ki_ * integral_error_ + kd_ * derivative);
}

double PIDController::ComputeDeltaTime(std::int64_t current_time_ns) {
    if (last_time_ns_ == 0) {
        last_time_ns_ = current_time_ns;
        return kDefaultDtS;
    }
    const auto elapsed_ns = current_time_ns - last_time_ns_;
    last_time_ns_ = current_time_ns;
    const double elapsed_s = static_cast<double>(elapsed_ns) * kNsToSec;
    return elapsed_s > 0.0 && elapsed_s <= 1.0 ? elapsed_s : kDefaultDtS;
}

double PIDController::ClampAcceleration(double accel) const {
    return std::clamp(accel, accel_min_, accel_max_);
}

CruiseControlInputHandler::CruiseControlInputHandler(const score::mw::com::InstanceSpecifier& spec) : spec_(spec) {}

bool CruiseControlInputHandler::Initialize() {
    if (!SetupInputHandlers()) {
        score::mw::log::LogError(kLogContext) << "Failed to set up input handlers";
        std::cerr << "[CRUI] Failed to set up input handlers" << std::endl;
        return false;
    }
    score::mw::log::LogInfo(kLogContext) << "Input handler initialized";
    return true;
}

bool CruiseControlInputHandler::SetupInputHandlers() {
    score::mw::log::LogInfo(kLogContext) << "Searching for CruiseControlInput service";
    std::cerr << "[CRUI] Finding CruiseControlInput service" << std::endl;
    auto handles = cc_types::CruiseControlInputProxy::FindService(spec_);
    std::cerr << "[CRUI] Initial FindService returned" << std::endl;
    for (int attempt = 0; ( !handles.has_value() || handles->empty()) && attempt < 60; ++attempt) {
        std::this_thread::sleep_for(std::chrono::milliseconds(500));
        handles = cc_types::CruiseControlInputProxy::FindService(spec_);
    }
    if (!handles.has_value() || handles->empty()) {
        score::mw::log::LogError(kLogContext) << "CruiseControlInput service was not discovered";
        std::cerr << "[CRUI] CruiseControlInput service was not discovered" << std::endl;
        return false;
    }

    score::mw::log::LogInfo(kLogContext) << "CruiseControlInput service discovered; creating proxy";
    std::cerr << "[CRUI] Creating CruiseControlInput proxy" << std::endl;
    auto proxy_result = cc_types::CruiseControlInputProxy::Create(handles->front());
    std::cerr << "[CRUI] CruiseControlInput proxy creation returned" << std::endl;
    if (!proxy_result.has_value()) {
        score::mw::log::LogError(kLogContext) << "Failed to create input proxy";
        std::cerr << "[CRUI] Failed to create input proxy" << std::endl;
        return false;
    }
    input_proxy_ = std::move(proxy_result.value());
    score::mw::log::LogInfo(kLogContext) << "CruiseControlInput proxy created";

    if (!SetupInputHandler(input_proxy_->sim_clock_sts_, 0U, [this](const auto& sample) {
            ReadRawSample(*sample, current_input_.timestamp_ms);
        }) ||
        !SetupInputHandler(input_proxy_->ego_velocity_sts_, 1U, [this](const auto& sample) {
            // Receiver observation for the diagnostics stack: when the speed signal last
            // arrived and when it last decoded (runs under the input state lock).
            // req-Id: comp_req__cruise_control__report_speed_obs
            const std::uint64_t now_ns = MonotonicNs();
            current_input_.speed_received_ns = now_ns;
            float speed_kmh = 0.0F;
            if (ReadRawSample(*sample, speed_kmh) &&
                IsPlausibleSpeed(speed_kmh, current_input_.ego_velocity_kmh, current_input_.speed_accepted_ns,
                                 now_ns)) {
                current_input_.ego_velocity_kmh = speed_kmh;
                current_input_.speed_accepted_ns = now_ns;
            }
        }) ||
        !SetupInputHandler(input_proxy_->ego_delta_speed_sts_, 2U, [this](const auto& sample) {
            ReadRawSample(*sample, current_input_.delta_speed_kmh);
        }) ||
        !SetupInputHandler(input_proxy_->vcu_cc_engage_sts_, 3U, [this](const auto& sample) {
            ReadRawSample(*sample, current_input_.cc_engage_requested);
        })) {
        score::mw::log::LogError(kLogContext) << "Failed to register or subscribe to an input event";
        std::cerr << "[CRUI] Failed to register or subscribe to an input event" << std::endl;
        UnsubscribeAll();
        return false;
    }
    score::mw::log::LogInfo(kLogContext) << "Subscribed to all CruiseControlInput events";
    return true;
}

void CruiseControlInputHandler::UnsubscribeAll() {
    if (!input_proxy_) {
        return;
    }
    input_proxy_->sim_clock_sts_.Unsubscribe();
    input_proxy_->ego_velocity_sts_.Unsubscribe();
    input_proxy_->ego_delta_speed_sts_.Unsubscribe();
    input_proxy_->vcu_cc_engage_sts_.Unsubscribe();
}

void CruiseControlInputHandler::Cleanup() {
    UnsubscribeAll();
    input_proxy_.reset();
}

void CruiseControlInputHandler::RegisterInputCallback(InputCallback callback) {
    input_callback_ = std::move(callback);
}

void CruiseControlInputHandler::NotifyInputChange() {
    InputState input;
    {
        std::lock_guard<std::mutex> lock(input_state_mutex_);
        input = current_input_;
    }
    if (input_callback_) {
        input_callback_(input);
    }
}

CruiseControlOutputHandler::CruiseControlOutputHandler(const score::mw::com::InstanceSpecifier& spec) : spec_(spec) {}

bool CruiseControlOutputHandler::Initialize() {
    score::mw::log::LogInfo(kLogContext) << "Creating CruiseControlOutput skeleton";
    auto skeleton_result = cc_types::CruiseControlOutputSkeleton::Create(spec_);
    if (!skeleton_result.has_value()) {
        score::mw::log::LogError(kLogContext) << "Failed to create output skeleton: " << skeleton_result.error();
        return false;
    }
    output_skeleton_ = std::move(skeleton_result.value());
    score::mw::log::LogInfo(kLogContext) << "Offering CruiseControlOutput service";
    if (!output_skeleton_->OfferService().has_value()) {
        score::mw::log::LogError(kLogContext) << "Failed to offer output service";
        output_skeleton_.reset();
        return false;
    }
    score::mw::log::LogInfo(kLogContext) << "CruiseControlOutput service offered";
    return true;
}

void CruiseControlOutputHandler::Cleanup() {
    if (output_skeleton_) {
        output_skeleton_->StopOfferService();
        output_skeleton_.reset();
    }
}

bool CruiseControlOutputHandler::SendTargetSpeed(float target_speed_kmh) {
    if (!output_skeleton_) {
        return false;
    }
    const bool sent = SendOutputSignal(output_skeleton_->adas_cc_target_speed_sts_, 0U,
                                       target_speed_failure_logged_,
                                       [target_speed_kmh](auto& msg) { WriteRawSample(*msg, target_speed_kmh); });
    return sent;
}

bool CruiseControlOutputHandler::SendThrottleRequest(float throttle_mps2) {
    if (!output_skeleton_) {
        return false;
    }
    const bool sent = SendOutputSignal(output_skeleton_->adas_throttle_req_, 1U, throttle_request_failure_logged_,
                                       [throttle_mps2](auto& msg) { WriteRawSample(*msg, throttle_mps2); });
    return sent;
}

bool CruiseControlOutputHandler::SendCancelRequest(bool cancel) {
    if (!output_skeleton_) {
        return false;
    }
    return SendOutputSignal(output_skeleton_->adas_cc_cancel_req_, 2U, cancel_request_failure_logged_,
                            [cancel](auto& msg) { WriteRawSample(*msg, cancel); });
}

CruiseControl::CruiseControl() = default;

CruiseControl::~CruiseControl() {
    Stop();
}

bool CruiseControl::Initialize() {
    score::mw::log::LogInfo(kLogContext) << "Initializing CruiseControl services";
    auto input_spec = score::mw::com::InstanceSpecifier::Create(std::string{kInputInstancePath});
    auto output_spec = score::mw::com::InstanceSpecifier::Create(std::string{kOutputInstancePath});
    if (!input_spec.has_value() || !output_spec.has_value()) {
        score::mw::log::LogError(kLogContext) << "Failed to create service instance specifiers";
        std::cerr << "[CRUI] Failed to create service instance specifiers" << std::endl;
        return false;
    }

    input_handler_ = std::make_unique<CruiseControlInputHandler>(input_spec.value());
    output_handler_ = std::make_unique<CruiseControlOutputHandler>(output_spec.value());
    input_handler_->RegisterInputCallback([this](const auto& input) { OnInputReceived(input); });

    if (!output_handler_->Initialize()) {
        std::cerr << "[CRUI] Output handler initialization failed" << std::endl;
        return false;
    }
    if (!input_handler_->Initialize()) {
        std::cerr << "[CRUI] Input handler initialization failed" << std::endl;
        output_handler_->Cleanup();
        return false;
    }

    if (signal_loss_guard_.IsConfigured()) {
        score::mw::log::LogInfo(kLogContext)
            << "Speed-signal loss threshold: " << signal_loss_guard_.ThresholdNs() / std::uint64_t{1'000'000U}
            << " ms (CRUISE_SIGNAL_BUDGET_MS + CRUISE_DEBOUNCE_FAILED_MS)";
    } else {
        score::mw::log::LogError(kLogContext)
            << "Speed-signal contract not declared (CRUISE_SIGNAL_BUDGET_MS, CRUISE_DEBOUNCE_FAILED_MS): "
               "cruise control unavailable";
    }
    initialized_.store(true);
    StartControlThread();
    score::mw::log::LogInfo(kLogContext) << "Cruise control initialized";
    return true;
}

void CruiseControl::UpdateState(const CruiseControlInputHandler::InputState& input) {
    const bool was_enabled = cc_enabled_.load();
    // No engagement on a lost speed signal or while a signal-loss cancel is pending;
    // the control loop then requests the VCU to disengage.
    const bool engagement_blocked =
        cc_cancel_latched_.load() ||
        signal_loss_guard_.IsSignalLost(input.speed_accepted_ns, MonotonicNs());
    if (!was_enabled && input.cc_engage_requested && !engagement_blocked) {
        score::mw::log::LogInfo(kLogContext) << "Cruise control engaged by input";
        target_speed_kmh_.store(std::clamp(static_cast<double>(input.ego_velocity_kmh), kTargetSpeedMin, kTargetSpeedMax));
        {
            std::lock_guard<std::mutex> lock(controller_mutex_);
            pid_controller_.Reset();
        }
        cc_enabled_.store(true);
    } else if (was_enabled && !input.cc_engage_requested) {
        score::mw::log::LogInfo(kLogContext) << "Cruise control disengaged by input";
        Disengage();
    }

    if (cc_enabled_.load() && input.delta_speed_kmh != 0.0F) {
        const double delta = std::clamp(static_cast<double>(input.delta_speed_kmh), -20.0, 20.0);
        const double current_target = target_speed_kmh_.load();
        target_speed_kmh_.store(std::clamp(current_target + delta, kTargetSpeedMin, kTargetSpeedMax));
    }
}

void CruiseControl::OnInputReceived(const CruiseControlInputHandler::InputState& input) {
    if (!IsInitialized()) {
        return;
    }
    {
        std::lock_guard<std::mutex> lock(input_mutex_);
        input_snapshot_ = input;
        last_input_time_ = std::chrono::steady_clock::now();
    }
    UpdateState(input);
}

void CruiseControl::Disengage() {
    cc_enabled_.store(false);
    target_speed_kmh_.store(0.0);
    std::lock_guard<std::mutex> lock(controller_mutex_);
    pid_controller_.Reset();
}

// req-Id: comp_req__cruise_control__shared_contract
std::uint64_t CruiseControl::SignalLossThresholdFromEnv() {
    // No local defaults: the contract is declared by the deployment (entrypoint.sh)
    // for this app and the diagnostics gateway alike. Missing or invalid -> 0, which
    // makes SignalLossGuard fail closed (cruise control unavailable).
    const auto read_ms = [](const char* name) -> long {
        const char* raw = std::getenv(name);
        if (raw == nullptr) {
            return 0;
        }
        char* end = nullptr;
        const long value = std::strtol(raw, &end, 10);
        return (end != raw && *end == '\0' && value > 0) ? value : 0;
    };
    const long budget_ms = read_ms("CRUISE_SIGNAL_BUDGET_MS");
    const long debounce_ms = read_ms("CRUISE_DEBOUNCE_FAILED_MS");
    if (budget_ms == 0 || debounce_ms == 0) {
        return 0U;
    }
    return static_cast<std::uint64_t>(budget_ms + debounce_ms) * std::uint64_t{1'000'000U};
}

// req-Id: comp_req__cruise_control__cancel_on_sig_loss
// req-Id: comp_req__cruise_control__vcu_disengage_req
void CruiseControl::SuperviseSpeedSignal(const CruiseControlInputHandler::InputState& snapshot,
                                         std::uint64_t now_ns) {
    const bool was_latched = signal_loss_guard_.IsCancelLatched();
    const bool latched = signal_loss_guard_.Update(cc_enabled_.load(), snapshot.cc_engage_requested,
                                                   snapshot.speed_accepted_ns, now_ns);
    cc_cancel_latched_.store(latched);

    if (latched && !was_latched) {
        constexpr std::uint64_t kNsPerMs = 1'000'000U;
        const std::uint64_t age_ms =
            snapshot.speed_accepted_ns == 0U ? 0U : (now_ns - snapshot.speed_accepted_ns) / kNsPerMs;
        const std::uint64_t threshold_ms = signal_loss_guard_.ThresholdNs() / kNsPerMs;
        score::mw::log::LogWarn(kLogContext)
            << "Cruise control cancelled: vehicle speed signal lost (age=" << age_ms
            << " ms, threshold=" << threshold_ms
            << " ms; DTC CC.LostCommunication). Requesting VCU disengage";
    } else if (!latched && was_latched) {
        score::mw::log::LogInfo(kLogContext) << "VCU disengaged after signal-loss cancel; driver may re-arm";
        (void)output_handler_->SendCancelRequest(false);
    }

    if (latched) {
        if (cc_enabled_.load()) {
            Disengage();
        }
        // Repeated every cycle until the VCU reports disengaged (lossy transport).
        (void)output_handler_->SendCancelRequest(true);
    }
}

void CruiseControl::StartControlThread() {
    control_thread_running_.store(true);
    control_thread_ = std::thread(&CruiseControl::ControlLoop, this);
}

void CruiseControl::StopControlThread() {
    control_thread_running_.store(false);
    if (control_thread_.joinable()) {
        control_thread_.join();
    }
}

void CruiseControl::ControlLoop() {
    const auto period = std::chrono::milliseconds(kControlPeriodMs);
    std::size_t control_loop_iteration = 0;
    while (control_thread_running_.load()) {
        ++control_loop_iteration;
        CruiseControlInputHandler::InputState snapshot;
        {
            std::lock_guard<std::mutex> lock(input_mutex_);
            snapshot = input_snapshot_;
        }

        SuperviseSpeedSignal(snapshot, MonotonicNs());

        if (cc_enabled_.load()) {
            const double target_speed = target_speed_kmh_.load();
            const double current_velocity = static_cast<double>(snapshot.ego_velocity_kmh) * kKmhToMs;
            const double target_velocity = target_speed * kKmhToMs;
            const auto timestamp_ns = static_cast<std::int64_t>(snapshot.timestamp_ms * kMsToNs);
            double accel = 0.0;
            {
                std::lock_guard<std::mutex> lock(controller_mutex_);
                accel = pid_controller_.Compute(current_velocity, target_velocity, timestamp_ns);
            }
            const bool target_speed_sent = output_handler_->SendTargetSpeed(static_cast<float>(target_speed));
            const bool throttle_request_sent = output_handler_->SendThrottleRequest(static_cast<float>(accel));
            if (control_loop_iteration % 10 == 0) {
                score::mw::log::LogInfo(kLogContext)
                    << "Control status: timestamp=" << snapshot.timestamp_ms << " ms, ego_velocity="
                    << snapshot.ego_velocity_kmh << " km/h, delta_speed=" << snapshot.delta_speed_kmh
                    << " km/h, engage=" << static_cast<unsigned int>(snapshot.cc_engage_requested)
                    << ", target_speed=" << target_speed << " km/h (sent=" << target_speed_sent
                    << "), throttle=" << accel << " m/s^2 (sent=" << throttle_request_sent << ")";
            }
            static std::atomic<bool> output_failure_logged{false};
            if (!target_speed_sent || !throttle_request_sent) {
                if (!output_failure_logged.exchange(true)) {
                    score::mw::log::LogError(kLogContext) << "Failed to send CruiseControlOutput samples";
                }
            }
        }
        diagnostic_publisher_.Emit({snapshot.speed_received_ns, snapshot.speed_accepted_ns,
                                    static_cast<double>(snapshot.ego_velocity_kmh), target_speed_kmh_.load(),
                                    cc_enabled_.load()});
        std::this_thread::sleep_for(period);
    }
}

void CruiseControl::Run() {
    stop_requested_.store(false);
    while (!stop_requested_.load()) {
        std::this_thread::sleep_for(std::chrono::milliseconds(100));
    }
}

void CruiseControl::Stop() {
    stop_requested_.store(true);
    StopControlThread();
    initialized_.store(false);
    if (input_handler_) {
        input_handler_->Cleanup();
    }
    if (output_handler_) {
        output_handler_->Cleanup();
    }
}

bool CruiseControl::IsInitialized() const {
    return initialized_.load();
}

}  // namespace score::cruise_control
