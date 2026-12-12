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

#ifndef SCORE_CRUISE_CONTROL_CRUISE_CONTROL_TYPES_H_
#define SCORE_CRUISE_CONTROL_CRUISE_CONTROL_TYPES_H_

#include "score/mw/com/types.h"
#include "score/serializer/pre_serialized_data.h"

namespace cc_types {

using SimClockSts = score::someip_gateway::serializer::PreSerializedData<sizeof(float)>;
using EgoVelocitySts = score::someip_gateway::serializer::PreSerializedData<sizeof(float)>;
using EgoDeltaSpeedSts = score::someip_gateway::serializer::PreSerializedData<sizeof(float)>;
using VcuCcEngageSts = score::someip_gateway::serializer::PreSerializedData<sizeof(bool)>;
using AdasCcTargetSpeedSts = score::someip_gateway::serializer::PreSerializedData<sizeof(float)>;
using AdasThrottleReq = score::someip_gateway::serializer::PreSerializedData<sizeof(float)>;
using AdasCcCancelReq = score::someip_gateway::serializer::PreSerializedData<sizeof(bool)>;

template <typename Trait>
class CruiseControlInputInterface : public Trait::Base {
   public:
    using Trait::Base::Base;

    typename Trait::template Event<SimClockSts> sim_clock_sts_{*this, "sim_clock_sts"};
    typename Trait::template Event<EgoVelocitySts> ego_velocity_sts_{*this, "ego_velocity_sts"};
    typename Trait::template Event<EgoDeltaSpeedSts> ego_delta_speed_sts_{*this, "ego_delta_speed_sts"};
    typename Trait::template Event<VcuCcEngageSts> vcu_cc_engage_sts_{*this, "vcu_cc_engage_sts"};
};

template <typename Trait>
class CruiseControlOutputInterface : public Trait::Base {
   public:
    using Trait::Base::Base;

    typename Trait::template Event<AdasCcTargetSpeedSts> adas_cc_target_speed_sts_{*this, "adas_cc_target_speed_sts"};
    typename Trait::template Event<AdasThrottleReq> adas_throttle_req_{*this, "adas_throttle_req"};
    typename Trait::template Event<AdasCcCancelReq> adas_cc_cancel_req_{*this, "adas_cc_cancel_req"};
};

using CruiseControlInputProxy = score::mw::com::AsProxy<CruiseControlInputInterface>;
using CruiseControlInputSkeleton = score::mw::com::AsSkeleton<CruiseControlInputInterface>;
using CruiseControlOutputProxy = score::mw::com::AsProxy<CruiseControlOutputInterface>;
using CruiseControlOutputSkeleton = score::mw::com::AsSkeleton<CruiseControlOutputInterface>;

}  // namespace cc_types

#endif  // SCORE_CRUISE_CONTROL_CRUISE_CONTROL_TYPES_H_
