<!--
*******************************************************************************
Copyright (c) 2026 Contributors to the Eclipse Foundation

See the NOTICE file(s) distributed with this work for additional
information regarding copyright ownership.

This program and the accompanying materials are made available under the
terms of the Apache License Version 2.0 which is available at
https://www.apache.org/licenses/LICENSE-2.0

SPDX-License-Identifier: Apache-2.0
*******************************************************************************
-->

# Cruise Control Demo

## Overview

This demo connects a simulated vehicle to a cruise-control ECU using SCORE
`mw::com`, `gatewayd`, and `someipd`. The ECU receives vehicle state and driver
commands, runs a PID controller while cruise control is engaged, then publishes
the target speed and requested acceleration.

## Architecture

```text
Car Simulation (vSomeIP)
        | SOME/IP input events
        v
gatewayd <-> someipd
        | SCORE mw::com services over shared memory
        v
Cruise Control ECU
        | target speed and throttle events via gatewayd/someipd
        +------------------------------------------> Car Simulation
```

Compose runs `gatewayd` and `someipd` in the `someipd` container and provides a
separate `client` container for the simulator. Start the simulator and ECU
manually after Compose is ready.

## Getting Started

### Build the Targets

Generate the binary gateway config from
[`gateway_mw_someip_config.json`](tests/integration/gateway_mw_someip_config.json):

```sh
bazel build //tests/integration:cruise_control_someip_config
```

The generated file is `bazel-bin/tests/integration/cruise_control_someip_config.bin`.
The daemon targets also depend on it. Build all runtime binaries with:

```sh
bazel build \
    //tests/integration/gatewayd \
    //tests/integration/someipd \
    //score/cruise_control:cruise_control_main \
    //tests/integration/car_simulation:car_simulation
```

Run the cruise-control unit tests with:

```sh
bazel test //score/cruise_control:cruise_control_unit_tests
```

### Config Files

- `gateway_mw_someip_config.json` is the checked-in gateway mapping; Bazel turns it into the binary config above.
- [`mw_com_config.json`](score/cruise_control/config/mw_com_config.json) configures the SCORE input/output services and is copied by the Compose entrypoint for both daemons.
- [`vsomeip.json`](tests/integration/vsomeip.json) configures the someipd-facing vSomeIP service.
- [`vsomeip_car_simulation.json`](tests/integration/car_simulation/config/vsomeip_car_simulation.json) configures the simulator's vSomeIP service.
- [`logging.json`](score/cruise_control/config/logging.json) configures cruise-control logging.

SCORE service IDs are 8000 (input) and 8001 (output), with instances `cc/input` and `cc/output`. The gateway maps them to SOME/IP IDs `0x1234` and `0x0BB8`.

Inputs are simulation time (`sim_clock_sts`), ego speed (`ego_velocity_sts`), driver speed delta (`ego_delta_speed_sts`), and cruise-control engagement (`vcu_cc_engage_sts`). Outputs are target speed (`adas_cc_target_speed_sts`) and acceleration request (`adas_throttle_req`).

The controller runs every 50 ms with gains $K_p=0.25$, $K_i=0.03$, and $K_d=0.12$. Acceleration is clamped to -3 through 2 m/s^2. Engagement initializes the target to current speed; while engaged, delta commands are clamped to +/-20 km/h and target speed to 0 through 1000 km/h. Status summaries are logged every 500 ms, while delta commands and engage-state changes are logged immediately.

### Build and Start Docker Compose

Build the container images:

```sh
cd
```

Start the containers:

```sh
docker compose --project-directory tests/integration/docker_setup up
```

The containers use fixed addresses `192.168.87.2` (`someipd`) and
`192.168.87.3` (`client`). To inspect SOME/IP traffic, capture on `any` with
the Wireshark filter:

```text
ip.addr == 192.168.87.2 || ip.addr == 192.168.87.3
```

### Run the Demo

In a second terminal, start the car simulator in the client container:

```sh
docker exec -it --env \
    VSOMEIP_CONFIGURATION=/home/source/tests/integration/car_simulation/config/vsomeip_car_simulation.json \
    docker_setup-client-1 \
    /home/source/bazel-bin/tests/integration/car_simulation/car_simulation
```

Then start cruise control in the someipd container:

```sh
docker exec -it --env \
    MW_LOG_CONFIG_FILE=/home/source/score/cruise_control/config/logging.json \
    docker_setup-someipd-1 \
    /home/source/bazel-bin/score/cruise_control/cruise_control_main \
    --service_instance_manifest /home/source/score/cruise_control/config/mw_com_config.json
```

### Stop the Demo

Stop and remove the containers and network with:

```sh
docker compose --project-directory tests/integration/docker_setup down
```
