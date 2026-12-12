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

Requirements
############

.. feat:: ADAS Cruise Control
   :id: feat__cruise_control
   :security: NO
   :safety: QM
   :status: valid
   :version: 1

   Keeps the vehicle at a driver-selected speed by requesting acceleration from
   the VCU, and reacts safely to a lost vehicle speed signal.

.. comp:: Cruise Control Application
   :id: comp__cruise_control
   :security: NO
   :safety: QM
   :status: valid
   :version: 1
   :belongs_to: feat__cruise_control

   The ``cruise_control`` application (``//score/cruise_control:cruise_control``).

Control
=======

.. comp_req:: Bounded acceleration request
   :id: comp_req__cruise_control__accel_limits
   :reqtype: Functional
   :security: NO
   :safety: QM
   :status: valid
   :version: 1
   :satisfied_by: comp__cruise_control

   While engaged, the component shall compute ``adas_throttle_req`` with a PID
   controller on the target speed error and clamp it to [-3.0, 2.0] m/s². A
   (re-)engagement shall start the controller without accumulated state.

Signal-loss reaction
====================

.. comp_req:: Cancel cruise control on a lost speed signal
   :id: comp_req__cruise_control__cancel_on_sig_loss
   :reqtype: Functional
   :security: NO
   :safety: QM
   :status: valid
   :version: 1
   :satisfied_by: comp__cruise_control

   While cruise control is engaged, the component shall disengage and stop sending
   ``adas_cc_target_speed_sts`` and ``adas_throttle_req`` when no ``ego_velocity_sts``
   sample has been accepted for ``CRUISE_SIGNAL_BUDGET_MS + CRUISE_DEBOUNCE_FAILED_MS``
   (default 1100 ms). A sample that does not decode counts as not accepted.

.. comp_req:: No reaction while cruise control is off
   :id: comp_req__cruise_control__idle_no_reaction
   :reqtype: Functional
   :security: NO
   :safety: QM
   :status: valid
   :version: 1
   :satisfied_by: comp__cruise_control

   While cruise control is neither engaged nor requested by the VCU, a lost speed
   signal shall not change the component's outputs. The condition is only reported
   to diagnostics (:need:`comp_req__cruise_control__report_speed_obs`).

.. comp_req:: Request the VCU to disengage
   :id: comp_req__cruise_control__vcu_disengage_req
   :reqtype: Interface
   :security: NO
   :safety: QM
   :status: valid
   :version: 1
   :satisfied_by: comp__cruise_control

   After a signal-loss cancel, the component shall send ``adas_cc_cancel_req = true``
   on ``cc/output`` every control cycle (50 ms) until ``vcu_cc_engage_sts`` reports
   disengaged, then send ``false`` once. The VCU remains the owner of the engage state.

.. comp_req:: Re-arm only by the driver and with a valid signal
   :id: comp_req__cruise_control__rearm_after_cancel
   :reqtype: Functional
   :security: NO
   :safety: QM
   :status: valid
   :version: 1
   :satisfied_by: comp__cruise_control

   After a signal-loss cancel, the component shall engage again only on a new
   driver engage request, and shall refuse (and cancel) an engage request while
   the speed signal is still lost.

Diagnostics
===========

.. comp_req:: Report speed-signal observations
   :id: comp_req__cruise_control__report_speed_obs
   :reqtype: Interface
   :security: NO
   :safety: QM
   :status: valid
   :version: 1
   :satisfied_by: comp__cruise_control

   Every control cycle, the component shall report when the speed signal was last
   received and last accepted to the diagnostics stack (``SCORE_DIAGNOSTIC_SOCKET``),
   without blocking, allocating or throwing in the control loop. Debouncing, DTC
   ``CC.LostCommunication`` qualification and SOVD serving are not part of this
   component.

.. comp_req:: One speed-signal contract for reaction and DTC
   :id: comp_req__cruise_control__shared_contract
   :reqtype: Non-Functional
   :security: NO
   :safety: QM
   :status: valid
   :version: 1
   :satisfied_by: comp__cruise_control

   The signal-loss threshold shall be taken only from the deployment's declaration
   (``CRUISE_SIGNAL_BUDGET_MS``, ``CRUISE_DEBOUNCE_FAILED_MS``), the same values the
   diagnostics gateway uses, so the functional cancel coincides with the DTC
   confirmation. The component has no local defaults: if the contract is missing or
   invalid it shall not engage (fail closed) and log an error; otherwise it shall log
   the effective threshold at start-up.

.. comp_req:: Accept only plausible speed samples
   :id: comp_req__cruise_control__speed_plausible
   :reqtype: Functional
   :security: NO
   :safety: QM
   :status: valid
   :version: 1
   :satisfied_by: comp__cruise_control

   A decoded ``ego_velocity_sts`` sample shall be accepted only if it is finite,
   ``|v| <= 300 km/h``, and changes from the previously accepted sample by at most
   100 km/h per second (+1 km/h). A rejected sample shall be handled like a lost one
   (no refresh of the accepted timestamp), so the cancel and the DTC both apply.
