// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <string>
#include <cstdint>

int64_t epoch_seconds();
int64_t epoch_milliseconds();
int64_t epoch_microseconds();
std::string human_readable(const std::string& fmt = "%Y-%m-%d %H:%M:%S");
std::string human_readable_ms();
std::string human_readable_us();

/// Returns "YYYY-MM-DD HH:MM:SS.uuuuuu <epoch_us> " prefix for logs
inline std::string log_prefix() {
    return human_readable_us() + " " + std::to_string(epoch_microseconds()) + " ";
}
