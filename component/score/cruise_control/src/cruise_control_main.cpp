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

#include <csignal>
#include <cstdlib>
#include <iostream>
#include <memory>

#include "score/cruise_control/src/cruise_control.h"
#include "score/mw/com/runtime.h"

namespace {

score::cruise_control::CruiseControl* cruise_control = nullptr;

void SignalHandler(int signal) {
    (void)signal;
    if (cruise_control != nullptr) {
        cruise_control->Stop();
    }
}

}  // namespace

int main(int argc, const char* argv[]) {
    score::mw::com::runtime::InitializeRuntime(argc, argv);
    auto app = std::make_unique<score::cruise_control::CruiseControl>();
    cruise_control = app.get();
    std::signal(SIGINT, SignalHandler);
    std::signal(SIGTERM, SignalHandler);

    if (!app->Initialize()) {
        std::cerr << "Failed to initialize cruise control" << std::endl;
        return EXIT_FAILURE;
    }
    app->Run();
    app->Stop();
    return EXIT_SUCCESS;
}
