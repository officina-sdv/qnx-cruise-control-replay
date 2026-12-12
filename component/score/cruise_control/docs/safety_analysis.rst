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

Safety Analysis
###############

Fault and failure-initiator IDs are taken from the S-CORE guidelines
:need:`gd_guidl__fault_models` and :need:`gd_guidl__dfa_failure_initiators`.
The component is QM in this integration; the analysis records the argument a
safety-relevant variant would build on.

FMEA
====

.. comp_saf_fmea:: Vehicle speed message not received
   :id: comp_saf_fmea__cruise_control__speed_lost
   :violates: comp_arc_dyn__cruise_control__signal_loss
   :fault_id: MF_01_01
   :failure_effect: Cruise control keeps requesting acceleration on a stale speed value; the vehicle speed is no longer controlled.
   :mitigated_by: comp_req__cruise_control__cancel_on_sig_loss, comp_req__cruise_control__vcu_disengage_req
   :sufficient: yes
   :status: valid
   :version: 1

   Detected locally by ``SignalLossGuard`` within budget + debounce (1.1 s;
   1.08 s measured end-to-end). The control outputs stop and the VCU is asked to
   hand control back to the driver. Reported in parallel as DTC
   ``CC.LostCommunication`` by the diagnostics gateway.

.. comp_saf_fmea:: Vehicle speed message corrupted
   :id: comp_saf_fmea__cruise_control__speed_corrupt
   :violates: comp_arc_dyn__cruise_control__signal_loss
   :fault_id: MF_01_05
   :failure_effect: A corrupted speed value would be used for control.
   :mitigated_by: comp_req__cruise_control__speed_plausible, comp_req__cruise_control__cancel_on_sig_loss
   :sufficient: no
   :status: valid
   :version: 1

   A payload of the wrong size, a non-finite value, a value out of the physical
   range or a physically impossible jump is not accepted, so it ages the signal
   exactly like a lost message (cancel + DTC). Corruption that stays inside the
   plausible envelope is not detected: the transport carries no E2E protection
   (``integrity_result: not_available``). A safety-relevant variant needs E2E
   protection (CRC + counter) on ``ego_velocity_sts`` from the sender.

.. comp_saf_fmea:: Cancel request not delivered to the VCU
   :id: comp_saf_fmea__cruise_control__cancel_lost
   :violates: comp_arc_dyn__cruise_control__signal_loss
   :fault_id: MF_01_06
   :failure_effect: The VCU stays engaged and holds the last throttle request.
   :mitigated_by: comp_req__cruise_control__vcu_disengage_req
   :sufficient: yes
   :status: valid
   :version: 1

   The request is repeated every 50 ms until the VCU reports disengaged, so a
   lost sample on the lossy SOME/IP/zenoh path is recovered on the next cycle.

DFA
===

.. comp_saf_dfa:: Diagnostics channel blocks the control loop
   :id: comp_saf_dfa__cruise_control__diag_blocking
   :violates: comp_arc_sta__cruise_control__signal_loss
   :failure_id: CO_01_07
   :failure_effect: A stalled or absent diagnostics gateway delays the control loop and its signal-loss reaction.
   :mitigated_by: comp_req__cruise_control__report_speed_obs
   :sufficient: yes
   :status: valid
   :version: 1

   The observation is sent with ``MSG_DONTWAIT`` on a non-blocking datagram
   socket; a full or missing receiver drops the datagram. The functional reaction
   never waits on, or reads from, the diagnostics stack.

.. comp_saf_dfa:: Shared signal-loss configuration
   :id: comp_saf_dfa__cruise_control__shared_config
   :violates: comp_arc_sta__cruise_control__signal_loss
   :failure_id: SR_01_07
   :failure_effect: Diverging thresholds would let the functional cancel and the DTC disagree.
   :mitigated_by: comp_req__cruise_control__shared_contract
   :sufficient: yes
   :status: valid
   :version: 1

   Both consumers read one deployment declaration (``entrypoint.sh``); the app
   logs its effective threshold at start-up. A wrong value affects both
   consumers the same way, so they never contradict each other.

.. comp_saf_dfa:: Observation work in the control cycle
   :id: comp_saf_dfa__cruise_control__exec_time
   :violates: comp_arc_sta__cruise_control__signal_loss
   :failure_id: SR_01_09
   :failure_effect: Unbounded formatting or allocation in the 50 ms cycle delays control.
   :mitigated_by: comp_req__cruise_control__report_speed_obs
   :sufficient: yes
   :status: valid
   :version: 1

   ``DiagnosticPublisher`` allocates only at construction; ``Emit()`` formats
   into a fixed buffer with bounded ``snprintf`` and is ``noexcept``.
