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

Architecture
############

.. comp_arc_sta:: Signal-loss reaction and diagnostics — static view
   :id: comp_arc_sta__cruise_control__signal_loss
   :security: NO
   :safety: QM
   :status: valid
   :version: 1
   :belongs_to: comp__cruise_control

   Requirement coverage is traced on the dynamic view below: the docs-as-code rule
   ``tool_req__docs_arch_link_qm_to_safety_req`` currently rejects any ``fulfils``
   link from a QM static view.

   Two independent paths evaluate the same speed-signal contract. The functional
   path (left) owns the safe reaction; the diagnostics path (right) owns the evidence.
   The diagnostics path is optional to the function: if it is absent, slow or
   restarted, the cancel still happens.

   .. uml::

      @startuml
      skinparam componentStyle rectangle
      package "cruise_control (S-CORE app)" {
        [CruiseControlInputHandler] as IN
        [SignalLossGuard] as G
        [CruiseControl control loop\n50 ms] as CL
        [DiagnosticPublisher] as P
      }
      package "cruise-control-diag (app-owned)" {
        [cruise_control_diag\nTimeBased debounce] as CD
      }
      package "Eclipse inc_diagnostics (platform)" {
        [sovd_adapter] as SA
      }
      interface "cc/input (mw::com)" as I
      interface "cc/output (mw::com)\nadas_cc_cancel_req" as O
      interface "observation datagram\n(UDS, non-blocking)" as U
      interface "SOVD :7691\nCC.LostCommunication" as S
      I --> IN
      IN --> CL : snapshot + received/accepted stamps
      CL --> G : evaluate each cycle
      CL --> O
      CL --> P
      P ..> U
      U ..> CD
      CD --> SA
      SA --> S
      note bottom of G : threshold = CRUISE_SIGNAL_BUDGET_MS\n+ CRUISE_DEBOUNCE_FAILED_MS
      @enduml

.. comp_arc_dyn:: Speed signal lost while cruise control is engaged
   :id: comp_arc_dyn__cruise_control__signal_loss
   :security: NO
   :safety: QM
   :status: valid
   :version: 1
   :belongs_to: comp__cruise_control
   :fulfils: comp_req__cruise_control__accel_limits, comp_req__cruise_control__cancel_on_sig_loss, comp_req__cruise_control__idle_no_reaction, comp_req__cruise_control__vcu_disengage_req, comp_req__cruise_control__rearm_after_cancel, comp_req__cruise_control__report_speed_obs, comp_req__cruise_control__shared_contract, comp_req__cruise_control__speed_plausible

   .. uml::

      @startuml
      participant "Vehicle / bridge" as V
      participant "cruise_control" as CC
      participant "VCU" as VCU
      participant "cruise-control-diag" as GW
      V -> CC : ego_velocity_sts (stops)
      loop every 50 ms
        CC -> GW : observation (accepted age grows)
      end
      note over GW : age > budget: prefailed\n+ debounce: failed / confirmed (DTC set)
      note over CC : age >= budget + debounce:\nSignalLossGuard latches cancel
      CC -> CC : disengage, stop target speed / throttle
      loop until vcu_cc_engage_sts == false
        CC -> VCU : adas_cc_cancel_req = true
      end
      VCU -> CC : vcu_cc_engage_sts = false
      CC -> VCU : adas_cc_cancel_req = false
      note over VCU : driver must re-arm;\nrefused while the signal is lost
      @enduml
