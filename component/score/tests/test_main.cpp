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

TEST(CruiseControlFeatureTest, PidControllerRespectsAccelerationLimits) {
    PIDController controller{10.0, 0.0, 0.0, 2.0, -3.0};

    EXPECT_DOUBLE_EQ(controller.Compute(0.0, 10.0, 1'000'000'000), 2.0);
    EXPECT_DOUBLE_EQ(controller.Compute(10.0, 0.0, 1'050'000'000), -3.0);
}
