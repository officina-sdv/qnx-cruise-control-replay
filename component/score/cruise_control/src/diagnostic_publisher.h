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

#ifndef SCORE_CRUISE_CONTROL_DIAGNOSTIC_PUBLISHER_H_
#define SCORE_CRUISE_CONTROL_DIAGNOSTIC_PUBLISHER_H_

#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <cinttypes>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <string>

namespace score::cruise_control {

/// CLOCK_MONOTONIC in nanoseconds; the clock domain shared with the diagnostics gateway.
inline std::uint64_t MonotonicNs() noexcept {
    timespec time{};
    if (clock_gettime(CLOCK_MONOTONIC, &time) != 0) {
        return 0U;
    }
    return static_cast<std::uint64_t>(time.tv_sec) * 1'000'000'000U + static_cast<std::uint64_t>(time.tv_nsec);
}

/// One receiver observation of the vehicle speed signal, taken per control cycle.
struct SpeedObservation {
    std::uint64_t received_ns{0U};  ///< last sample received (0: none yet)
    std::uint64_t accepted_ns{0U};  ///< last sample decoded and accepted (0: none yet)
    double vehicle_speed_kmh{0.0};
    double target_speed_kmh{0.0};
    bool cc_engaged{false};
};

/// Non-blocking emitter of speed-signal observations to the diagnostics stack.
///
/// The application only reports what it observed; debouncing, DTC qualification
/// (`CC.LostCommunication`) and SOVD serving are done by the diagnostics gateway.
/// Disabled unless `SCORE_DIAGNOSTIC_SOCKET` is set. All allocation happens at
/// construction; `Emit()` formats into a fixed buffer, never blocks and never
/// throws, so the observation channel cannot interfere with the control loop.
class DiagnosticPublisher {
   public:
    DiagnosticPublisher() {
        const char* path = std::getenv("SCORE_DIAGNOSTIC_SOCKET");
        if (path == nullptr || *path == '\0' || std::char_traits<char>::length(path) >= sizeof(address_.sun_path)) {
            return;
        }
        address_.sun_family = AF_UNIX;
        std::copy(path, path + std::char_traits<char>::length(path), address_.sun_path);

        std::string boot_id;
        std::ifstream boot("/proc/sys/kernel/random/boot_id");
        std::getline(boot, boot_id);
        const std::string session = std::to_string(getpid()) + ":" + std::to_string(MonotonicNs());
        const char* identity = std::getenv("SCORE_BUILD_IDENTITY");
        const std::string software_identity =
            (identity != nullptr && *identity != '\0') ? std::string(identity).substr(0U, 1024U) : "unknown";

        prefix_ = "{\"schema_version\":1,\"source_instance\":\"cruise-control\",\"source_session\":" + Quote(session) +
                  ",\"boot_id\":" + Quote(boot_id) + ",\"clock_domain\":\"linux-clock-monotonic\",";
        suffix_ = ",\"software_identity\":" + Quote(software_identity) +
                  ",\"sample_id\":null,\"integrity_result\":\"not_available\","
                  "\"acceptance_kind\":\"decoded_by_consumer\"}";
        if (prefix_.size() + suffix_.size() + kMaxBodySize > buffer_.size()) {
            return;  // identity too long for one datagram: stay disabled
        }
        fd_ = socket(AF_UNIX, SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    }
    ~DiagnosticPublisher() {
        if (fd_ >= 0) {
            close(fd_);
        }
    }
    DiagnosticPublisher(const DiagnosticPublisher&) = delete;
    DiagnosticPublisher& operator=(const DiagnosticPublisher&) = delete;
    DiagnosticPublisher(DiagnosticPublisher&&) = delete;
    DiagnosticPublisher& operator=(DiagnosticPublisher&&) = delete;

    void Emit(const SpeedObservation& observation) noexcept {
        if (fd_ < 0) {
            return;
        }
        std::array<char, kFieldSize> received{};
        std::array<char, kFieldSize> accepted{};
        std::array<char, kFieldSize> speed{};
        std::array<char, kFieldSize> target{};
        FormatStamp(received, observation.received_ns);
        FormatStamp(accepted, observation.accepted_ns);
        FormatNumber(speed, observation.accepted_ns != 0U ? observation.vehicle_speed_kmh : NAN);
        FormatNumber(target, observation.target_speed_kmh);

        std::size_t length = prefix_.copy(buffer_.data(), prefix_.size());
        const int body = std::snprintf(buffer_.data() + length, kMaxBodySize,
                                       "\"observed_at_monotonic_ns\":%" PRIu64
                                       ",\"received_at_monotonic_ns\":%s"
                                       ",\"last_accepted_at_monotonic_ns\":%s"
                                       ",\"vehicle_speed\":%s,\"target_speed\":%s,\"cc_state\":\"%s\"",
                                       MonotonicNs(), received.data(), accepted.data(), speed.data(), target.data(),
                                       observation.cc_engaged ? "engaged" : "disengaged");
        if (body < 0 || static_cast<std::size_t>(body) >= kMaxBodySize) {
            return;
        }
        length += static_cast<std::size_t>(body);
        length += suffix_.copy(buffer_.data() + length, suffix_.size());
        (void)sendto(fd_, buffer_.data(), length, MSG_DONTWAIT | MSG_NOSIGNAL,
                     reinterpret_cast<const sockaddr*>(&address_), sizeof(address_));
    }

   private:
    static constexpr std::size_t kMaxBodySize = 512U;
    static constexpr std::size_t kFieldSize = 64U;

    static std::string Quote(const std::string& value) {
        std::string out = "\"";
        for (const unsigned char character : value) {
            if (character == '"' || character == '\\') {
                out += '\\';
            }
            out += (character < 32U) ? '?' : static_cast<char>(character);
        }
        return out + "\"";
    }
    static void FormatStamp(std::array<char, kFieldSize>& out, std::uint64_t value) noexcept {
        if (value == 0U) {
            (void)std::snprintf(out.data(), out.size(), "null");
        } else {
            (void)std::snprintf(out.data(), out.size(), "%" PRIu64, value);
        }
    }
    static void FormatNumber(std::array<char, kFieldSize>& out, double value) noexcept {
        if (std::isfinite(value)) {
            (void)std::snprintf(out.data(), out.size(), "%f", value);
        } else {
            (void)std::snprintf(out.data(), out.size(), "null");
        }
    }

    int fd_{-1};
    sockaddr_un address_{};
    std::string prefix_;
    std::string suffix_;
    std::array<char, 4096> buffer_{};
};

}  // namespace score::cruise_control

#endif  // SCORE_CRUISE_CONTROL_DIAGNOSTIC_PUBLISHER_H_
