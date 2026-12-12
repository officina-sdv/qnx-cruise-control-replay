Cruise Control
##############

The cruise-control application consumes simulated vehicle speed, driver speed
adjustments, a simulation timestamp, and an engagement request. When engaged,
it publishes a bounded acceleration request and the active target speed.

The application uses SCORE ``mw::com`` interfaces. In the integration setup,
``cc_s-core`` and ``someipd`` bridge those local services to the
SOME/IP car simulator in ``tests/integration``.

Service inputs are ``sim_clock_sts``, ``ego_velocity_sts``,
``ego_delta_speed_sts``, and ``vcu_cc_engage_sts`` on ``cc/input``. Outputs are
``adas_cc_target_speed_sts``, ``adas_throttle_req``, and ``adas_cc_cancel_req``
on ``cc/output``.

Reaction to a lost speed signal
*******************************

The diagnostics stack qualifies DTC ``CC.LostCommunication`` when no valid
``ego_velocity_sts`` sample has been accepted for the signal budget plus the
failed debounce (defaults 1000 ms + 100 ms, ``CRUISE_SIGNAL_BUDGET_MS`` and
``CRUISE_DEBOUNCE_FAILED_MS``). The application evaluates the same condition
in ``SignalLossGuard`` on every 50 ms control cycle:

- Cruise active (or engaged by the VCU) when the signal is lost: the
  application disengages, stops sending ``adas_cc_target_speed_sts`` and
  ``adas_throttle_req``, and sends ``adas_cc_cancel_req = true`` every cycle
  until ``vcu_cc_engage_sts`` reports disengaged.
- Cruise inactive: nothing changes; only the DTC is reported.
- After the cancel, the driver has to re-arm. A re-arm is refused (and
  cancelled again) while the speed signal is still lost.

Build and run the application with:

.. code-block:: sh

   bazel build //score/cruise_control:cruise_control_main
   bazel run //score/cruise_control:cruise_control_main

Traceability (S-CORE docs-as-code): requirements, architecture views, safety
analysis and decision records of the signal-loss reaction.

.. toctree::
   :maxdepth: 1

   requirements
   architecture
   safety_analysis
   decisions

The manual distributed test setup is documented in
the `Cruise Control section of the repository README <../../../README.md#cruise-control>`_.
