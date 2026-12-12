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

#ifndef SCORE_CRUISE_CONTROL_SIGNAL_LOSS_GUARD_H_
#define SCORE_CRUISE_CONTROL_SIGNAL_LOSS_GUARD_H_

#include <cmath>
#include <cstdint>

namespace score::cruise_control {

/// Functional reaction of cruise control to a lost vehicle-speed signal.
///
/// The diagnostics stack reports the condition as DTC `CC.LostCommunication`;
/// the application cannot read that DTC back, so it evaluates the same
/// condition locally with the same threshold (signal budget + failed debounce).
///
/// - Cruise active (or requested by the VCU) and signal lost: a cancel is
///   latched. The application stops its control outputs and requests the VCU
///   to disengage.
/// - Cruise inactive and not requested: nothing happens; only the DTC is set.
/// - The latch is released once the VCU reports disengaged. Engagement then
///   needs a new driver request and is refused while the signal is still lost.
///
/// Pure logic without middleware dependencies; not thread-safe, so it is owned
/// by the control loop.
// req-Id: comp_req__cruise_control__cancel_on_sig_loss
// req-Id: comp_req__cruise_control__idle_no_reaction
// req-Id: comp_req__cruise_control__rearm_after_cancel
class SignalLossGuard {
   public:
    /// `threshold_ns == 0` means the deployment did not declare the signal contract;
    /// the guard then fails closed and treats the signal as lost.
    explicit SignalLossGuard(std::uint64_t threshold_ns) : threshold_ns_(threshold_ns) {}

    bool IsConfigured() const { return threshold_ns_ > 0U; }

    /// `last_accepted_ns == 0` means no speed sample has been accepted yet.
    bool IsSignalLost(std::uint64_t last_accepted_ns, std::uint64_t now_ns) const {
        if (!IsConfigured() || last_accepted_ns == 0U) {
            return true;
        }
        return now_ns > last_accepted_ns && now_ns - last_accepted_ns >= threshold_ns_;
    }

    /// Evaluates one control cycle and returns true while a cancel is latched.
    bool Update(bool cc_active, bool engage_requested, std::uint64_t last_accepted_ns, std::uint64_t now_ns) {
        if (cancel_latched_) {
            if (!engage_requested) {
                cancel_latched_ = false;
            }
        } else if ((cc_active || engage_requested) && IsSignalLost(last_accepted_ns, now_ns)) {
            cancel_latched_ = true;
        }
        return cancel_latched_;
    }

    bool IsCancelLatched() const { return cancel_latched_; }
    std::uint64_t ThresholdNs() const { return threshold_ns_; }

   private:
    std::uint64_t threshold_ns_;
    bool cancel_latched_{false};
};

/// Plausibility of a decoded vehicle speed sample (fault model MF_01_05).
///
/// A sample is accepted only if it is finite, within the physical range and,
/// relative to the previously accepted sample, does not change faster than any
/// vehicle can. A rejected sample is treated like a lost one: it does not refresh
/// the accepted timestamp, so both the functional reaction and the DTC see it.
/// Corruption inside the plausible envelope needs end-to-end protection.
// req-Id: comp_req__cruise_control__speed_plausible
inline bool IsPlausibleSpeed(float speed_kmh, float previous_kmh, std::uint64_t previous_accepted_ns,
                             std::uint64_t now_ns) {
    constexpr float kMaxAbsSpeedKmh = 300.0F;
    constexpr double kMaxRateKmhPerS = 100.0;  // ~28 m/s^2, beyond any vehicle
    if (!std::isfinite(speed_kmh) || std::fabs(speed_kmh) > kMaxAbsSpeedKmh) {
        return false;
    }
    if (previous_accepted_ns == 0U || now_ns <= previous_accepted_ns) {
        return true;
    }
    const double elapsed_s = static_cast<double>(now_ns - previous_accepted_ns) * 1e-9;
    const double delta_kmh = std::fabs(static_cast<double>(speed_kmh) - static_cast<double>(previous_kmh));
    return delta_kmh <= kMaxRateKmhPerS * elapsed_s + 1.0;  // +1 km/h quantisation slack
}

}  // namespace score::cruise_control

#endif  // SCORE_CRUISE_CONTROL_SIGNAL_LOSS_GUARD_H_
