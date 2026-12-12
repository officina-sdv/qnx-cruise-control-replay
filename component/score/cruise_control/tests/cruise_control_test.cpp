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

#include <gtest/gtest.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include <array>
#include <cstdlib>
#include <limits>
#include <string>

namespace {
using score::cruise_control::DiagnosticPublisher;
using score::cruise_control::IsPlausibleSpeed;
using score::cruise_control::PIDController;
using score::cruise_control::SignalLossGuard;
using score::cruise_control::SpeedObservation;

constexpr std::uint64_t kThresholdNs = 1'100'000'000ULL;
constexpr std::uint64_t kAcceptedNs = 10'000'000'000ULL;
constexpr std::uint64_t kFreshNs = kAcceptedNs + 50'000'000ULL;
constexpr std::uint64_t kLostNs = kAcceptedNs + kThresholdNs;

void Verifies(const char* requirements) {
    ::testing::Test::RecordProperty("PartiallyVerifies", requirements);
    ::testing::Test::RecordProperty("TestType", "requirements-based");
    ::testing::Test::RecordProperty("DerivationTechnique", "requirements-analysis");
}
}  // namespace

TEST(PIDControllerTest, ClampsAccelerationToConfiguredLimits) {
    Verifies("comp_req__cruise_control__accel_limits");
    PIDController controller{10.0, 0.0, 0.0, 2.0, -3.0};

    EXPECT_DOUBLE_EQ(controller.Compute(0.0, 10.0, 1'000'000'000), 2.0);
    controller.Reset();
    EXPECT_DOUBLE_EQ(controller.Compute(10.0, 0.0, 1'000'000'000), -3.0);
}

TEST(PIDControllerTest, ProducesZeroAccelerationAtTarget) {
    Verifies("comp_req__cruise_control__accel_limits");
    PIDController controller{0.25, 0.03, 0.12, 2.0, -3.0};

    EXPECT_DOUBLE_EQ(controller.Compute(12.0, 12.0, 1'000'000'000), 0.0);
}

TEST(PIDControllerTest, ResetClearsAccumulatedIntegralError) {
    Verifies("comp_req__cruise_control__accel_limits");
    PIDController controller{0.0, 1.0, 0.0, 100.0, -100.0};

    EXPECT_GT(controller.Compute(0.0, 10.0, 1'000'000'000), 0.0);
    controller.Reset();
    EXPECT_DOUBLE_EQ(controller.Compute(10.0, 10.0, 1'000'000'000), 0.0);
}


TEST(SignalLossGuardTest, SignalIsLostWithoutAnyAcceptedSample) {
    Verifies("comp_req__cruise_control__cancel_on_sig_loss");
    const SignalLossGuard guard{kThresholdNs};

    EXPECT_TRUE(guard.IsSignalLost(0U, kFreshNs));
}

TEST(SignalLossGuardTest, SignalIsLostOnceAgeReachesThreshold) {
    Verifies("comp_req__cruise_control__cancel_on_sig_loss");
    ::testing::Test::RecordProperty("DerivationTechnique", "boundary-values");
    const SignalLossGuard guard{kThresholdNs};

    EXPECT_FALSE(guard.IsSignalLost(kAcceptedNs, kLostNs - 1U));
    EXPECT_TRUE(guard.IsSignalLost(kAcceptedNs, kLostNs));
}

TEST(SignalLossGuardTest, CancelsActiveCruiseOnSignalLoss) {
    Verifies("comp_req__cruise_control__cancel_on_sig_loss");
    SignalLossGuard guard{kThresholdNs};

    EXPECT_FALSE(guard.Update(true, true, kAcceptedNs, kFreshNs));
    EXPECT_TRUE(guard.Update(true, true, kAcceptedNs, kLostNs));
}

TEST(SignalLossGuardTest, DoesNothingWhenCruiseIsDisabled) {
    Verifies("comp_req__cruise_control__idle_no_reaction");
    SignalLossGuard guard{kThresholdNs};

    EXPECT_FALSE(guard.Update(false, false, kAcceptedNs, kLostNs));
    EXPECT_FALSE(guard.IsCancelLatched());
}

TEST(SignalLossGuardTest, CancelStaysLatchedUntilVcuDisengagesEvenIfSignalRecovers) {
    Verifies("comp_req__cruise_control__vcu_disengage_req, comp_req__cruise_control__rearm_after_cancel");
    SignalLossGuard guard{kThresholdNs};
    ASSERT_TRUE(guard.Update(true, true, kAcceptedNs, kLostNs));

    const std::uint64_t recovered_ns = kLostNs + 10'000'000ULL;
    EXPECT_TRUE(guard.Update(false, true, recovered_ns, recovered_ns));
    EXPECT_FALSE(guard.Update(false, false, recovered_ns, recovered_ns));
}

TEST(SignalLossGuardTest, CancelsReArmRequestWhileSignalIsStillLost) {
    Verifies("comp_req__cruise_control__rearm_after_cancel");
    SignalLossGuard guard{kThresholdNs};
    ASSERT_TRUE(guard.Update(true, true, kAcceptedNs, kLostNs));
    ASSERT_FALSE(guard.Update(false, false, kAcceptedNs, kLostNs));

    EXPECT_TRUE(guard.Update(false, true, kAcceptedNs, kLostNs + 1U));
}

TEST(SignalLossGuardTest, FailsClosedWithoutDeclaredContract) {
    Verifies("comp_req__cruise_control__shared_contract");
    SignalLossGuard guard{0U};

    EXPECT_FALSE(guard.IsConfigured());
    EXPECT_TRUE(guard.IsSignalLost(kAcceptedNs, kFreshNs));
    EXPECT_TRUE(guard.Update(false, true, kAcceptedNs, kFreshNs));
}

TEST(SpeedPlausibilityTest, AcceptsPhysicalSpeedChanges) {
    Verifies("comp_req__cruise_control__speed_plausible");

    EXPECT_TRUE(IsPlausibleSpeed(50.0F, 0.0F, 0U, kFreshNs));
    EXPECT_TRUE(IsPlausibleSpeed(52.0F, 50.0F, kAcceptedNs, kAcceptedNs + 50'000'000ULL));
    EXPECT_TRUE(IsPlausibleSpeed(-5.0F, -4.0F, kAcceptedNs, kAcceptedNs + 50'000'000ULL));
}

TEST(SpeedPlausibilityTest, RejectsNonFiniteOutOfRangeAndJumps) {
    Verifies("comp_req__cruise_control__speed_plausible");
    ::testing::Test::RecordProperty("DerivationTechnique", "boundary-values");

    EXPECT_FALSE(IsPlausibleSpeed(std::numeric_limits<float>::quiet_NaN(), 50.0F, 0U, kFreshNs));
    EXPECT_FALSE(IsPlausibleSpeed(std::numeric_limits<float>::infinity(), 50.0F, 0U, kFreshNs));
    EXPECT_FALSE(IsPlausibleSpeed(300.5F, 50.0F, 0U, kFreshNs));
    EXPECT_TRUE(IsPlausibleSpeed(300.0F, 300.0F, 0U, kFreshNs));
    // 50 ms after 50 km/h: at most 5 km/h + 1 km/h slack.
    EXPECT_TRUE(IsPlausibleSpeed(56.0F, 50.0F, kAcceptedNs, kAcceptedNs + 50'000'000ULL));
    EXPECT_FALSE(IsPlausibleSpeed(56.5F, 50.0F, kAcceptedNs, kAcceptedNs + 50'000'000ULL));
}

class DiagnosticPublisherTest : public ::testing::Test {
   protected:
    void SetUp() override {
        path_ = "/tmp/cc_diag_publisher_test_" + std::to_string(getpid()) + ".sock";
        (void)unlink(path_.c_str());
        receiver_ = socket(AF_UNIX, SOCK_DGRAM, 0);
        ASSERT_GE(receiver_, 0);
        sockaddr_un address{};
        address.sun_family = AF_UNIX;
        path_.copy(address.sun_path, sizeof(address.sun_path) - 1U);
        ASSERT_EQ(bind(receiver_, reinterpret_cast<const sockaddr*>(&address), sizeof(address)), 0);
        ASSERT_EQ(setenv("SCORE_DIAGNOSTIC_SOCKET", path_.c_str(), 1), 0);
        ASSERT_EQ(setenv("SCORE_BUILD_IDENTITY", "sha256:test", 1), 0);
    }
    void TearDown() override {
        (void)unsetenv("SCORE_DIAGNOSTIC_SOCKET");
        (void)close(receiver_);
        (void)unlink(path_.c_str());
    }
    std::string Receive() {
        std::array<char, 4096> buffer{};
        const ssize_t size = recv(receiver_, buffer.data(), buffer.size(), MSG_DONTWAIT);
        return size > 0 ? std::string(buffer.data(), static_cast<std::size_t>(size)) : std::string{};
    }

    std::string path_;
    int receiver_{-1};
};

TEST_F(DiagnosticPublisherTest, EmitsTheObservationContractOfTheDiagnosticsGateway) {
    Verifies("comp_req__cruise_control__report_speed_obs");
    DiagnosticPublisher publisher;

    publisher.Emit(SpeedObservation{200U, 100U, 54.5, 60.0, true});
    const std::string datagram = Receive();

    EXPECT_EQ(datagram.rfind("{\"schema_version\":1,\"source_instance\":\"cruise-control\"", 0), 0U);
    EXPECT_NE(datagram.find("\"clock_domain\":\"linux-clock-monotonic\""), std::string::npos);
    EXPECT_NE(datagram.find("\"received_at_monotonic_ns\":200,\"last_accepted_at_monotonic_ns\":100"),
              std::string::npos);
    EXPECT_NE(datagram.find("\"vehicle_speed\":54.500000,\"target_speed\":60.000000,\"cc_state\":\"engaged\""),
              std::string::npos);
    EXPECT_NE(datagram.find("\"software_identity\":\"sha256:test\""), std::string::npos);
    EXPECT_EQ(datagram.back(), '}');
}

TEST_F(DiagnosticPublisherTest, ReportsNullSpeedBeforeAnySampleWasAccepted) {
    Verifies("comp_req__cruise_control__report_speed_obs");
    DiagnosticPublisher publisher;

    publisher.Emit(SpeedObservation{0U, 0U, 54.5, 0.0, false});
    const std::string datagram = Receive();

    EXPECT_NE(datagram.find("\"received_at_monotonic_ns\":null,\"last_accepted_at_monotonic_ns\":null"),
              std::string::npos);
    EXPECT_NE(datagram.find("\"vehicle_speed\":null"), std::string::npos);
    EXPECT_NE(datagram.find("\"cc_state\":\"disengaged\""), std::string::npos);
}

TEST_F(DiagnosticPublisherTest, StaysSilentWhenNoSocketIsConfigured) {
    Verifies("comp_req__cruise_control__report_speed_obs");
    ASSERT_EQ(unsetenv("SCORE_DIAGNOSTIC_SOCKET"), 0);
    DiagnosticPublisher publisher;

    publisher.Emit(SpeedObservation{200U, 100U, 54.5, 60.0, true});

    EXPECT_TRUE(Receive().empty());
}
