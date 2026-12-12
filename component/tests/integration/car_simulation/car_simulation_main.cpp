#include <csignal>
#include <iostream>
#include <atomic>
#include <chrono>
#include <thread>

#include "car_simulation.h"

static constexpr char kLogContext[] = "SimCar";

static std::atomic<bool> g_shutdown_requested{false};

void signal_handler(int signal) {
    (void)signal;
    g_shutdown_requested.store(true);
}

int main(int argc, const char* argv[]) {
    (void)argc;
    (void)argv;

    try {
        CarSimulation car_sim;
        std::signal(SIGINT, signal_handler);
        std::signal(SIGTERM, signal_handler);

        if (!car_sim.Init()) {
            std::cerr << kLogContext << ": Failed to initialize car simulation" << std::endl;
            return EXIT_FAILURE;
        }

        while (!g_shutdown_requested.load() && !car_sim.IsScenarioComplete()) {
            std::this_thread::sleep_for(std::chrono::milliseconds(100));
        }
        car_sim.Stop();
        return g_shutdown_requested.load() || car_sim.DidScenarioPass() ? EXIT_SUCCESS : EXIT_FAILURE;
    } catch (const std::exception& e) {
        std::cerr << kLogContext << ": Exception: " << e.what() << std::endl;
        return EXIT_FAILURE;
    }
}
