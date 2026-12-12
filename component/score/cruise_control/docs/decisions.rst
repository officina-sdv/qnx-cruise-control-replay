..
   # *******************************************************************************
   # Copyright (c) 2026 Contributors to the Eclipse Foundation
   #
   # See the NOTICE file(s) distributed with this work for additional
   # information regarding copyright ownership.
   #
   # This program and the accompanying materials are made available under the
   # terms of the Apache License Version 2.0 which is available at
   # https://www.apache.org/licenses/LICENSE-2.0
   #
   # SPDX-License-Identifier: Apache-2.0
   # *******************************************************************************

Decision Records
################

.. dec_rec:: The application reacts; diagnostics only report
   :id: dec_rec__cruise_control__app_local_reaction
   :status: accepted
   :version: 1
   :context: A lost speed signal must both cancel cruise control and set DTC CC.LostCommunication. The DTC could drive the cancel (inhibition through diagnostics), or the application could react itself.
   :decision: The application evaluates the condition itself (SignalLossGuard) with the same threshold as the DTC; the diagnostics gateway only debounces, qualifies and serves the DTC.
   :consequences: The safety reaction does not depend on a QM, asynchronous diagnostics stack (freedom from interference); the DTC is still set if the application dies. The threshold must be shared (comp_req__cruise_control__shared_contract).
   :affects: comp__cruise_control

.. dec_rec:: Observation link as a non-blocking datagram
   :id: dec_rec__cruise_control__observation_link
   :status: accepted
   :version: 1
   :context: The observations cross from the C++ application to the Rust diagnostics server built on Eclipse inc_diagnostics. The S-CORE IPC standard is mw::com (LoLa) and its Rust API is score_com (communication d609be9). Verified 2026-10-07 in the inc_diagnostics workspace: score_com generates crates for QNX targets that only the S-CORE rules_rust fork (0.68.x-score) declares, while opensovd_core requires rules_rust 0.70.0. With the fork forced, score_com builds but the opensovd_core crate_universe extension fails; with 0.70.0, score_com fails. No published rules_rust version satisfies both.
   :decision: Until a rules_rust version serves both (an S-CORE fork >= 0.70 or QNX triples upstream), the link is a versioned JSON datagram on a Unix socket (schema_version, boot_id, monotonic clock domain, ordering), validated by the diagnostics server and sent non-blocking by the application.
   :consequences: No back-pressure on the control loop and no toolchain coupling. Migration target: an observation event on mw::com consumed via score_com as soon as the toolchains align; the JSON contract maps 1:1 to a repr(C) event type.
   :affects: comp__cruise_control

.. dec_rec:: Application-owned diagnostic server
   :id: dec_rec__cruise_control__app_diag_server
   :status: accepted
   :version: 1
   :context: diag_api resources reach SOVD through the platform sovd_adapter and the opensovd server. Placing the cruise-control diagnostic unit inside the platform opensovd-gateway binary would couple platform and application.
   :decision: The unit is a separate package on top of the public platform API (inc_diagnostics score/examples/cruise_control_diag): library cruise_control_diag plus the binary cruise-control-diag, which composes it with sovd_adapter and the opensovd server. The platform gateway and sovd_adapter stay unchanged.
   :consequences: The platform carries no application knowledge; the upstream sovd_adapter contribution stays generic. The TimeBased debounce exists in this package and in the HVAC example; a shared diag::dtc debounce in diag_api is the upstream follow-up.
   :affects: comp__cruise_control

.. dec_rec:: DTC served as a data resource
   :id: dec_rec__cruise_control__dtc_as_data
   :status: accepted
   :version: 1
   :context: ISO 17978 SOVD exposes DTCs in a faults collection. opensovd-core 0.1.1 provides only DataProvider and DiscoveryProvider; the server has no faults routes.
   :decision: CC.LostCommunication is served as the diag_api data resource cc_lost_communication (status, test_failed, confirmed), not through a non-standard faults route.
   :consequences: Standard SOVD data access works today. Migration target: a FaultProvider in opensovd-core (separate Eclipse OpenSOVD contribution) and a matching adapter; the DTC status model already carries the needed fields.
   :affects: comp__cruise_control
