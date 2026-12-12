load("@rules_cc//cc:cc_binary.bzl", "cc_binary")
load("@rules_cc//cc:cc_library.bzl", "cc_library")
load("@rules_cc//cc:cc_test.bzl", "cc_test")
load("@score_baselibs//score/language/safecpp:toolchain_features.bzl", "COMPILER_WARNING_FEATURES")
load("@score_docs_as_code//:docs.bzl", "docs_bundle")

cc_library(
    name = "cruise_control_types",
    srcs = ["src/cruise_control_types.cpp"],
    hdrs = ["src/cruise_control_types.h"],
    features = COMPILER_WARNING_FEATURES,
    visibility = ["//visibility:public"],
    deps = [
        "@score_communication//score/mw/com",
        "@score_someip_gateway//score/serializer:pre_serialized_data",
    ],
)

cc_library(
    name = "cruise_control",
    srcs = ["src/cruise_control.cpp"],
    hdrs = [
        "src/cruise_control.h",
        "src/diagnostic_publisher.h",
        "src/signal_loss_guard.h",
    ],
    features = COMPILER_WARNING_FEATURES,
    visibility = ["//visibility:public"],
    deps = [
        ":cruise_control_types",
        "@score_baselibs//score/language/futurecpp",
        "@score_baselibs//score/mw/log",
        "@score_communication//score/mw/com",
    ],
)

cc_binary(
    name = "cruise_control_main",
    srcs = ["src/cruise_control_main.cpp"],
    args = [
        "-service_instance_manifest",
        "$(rootpath config/mw_com_config.json)",
    ],
    data = [
        "config/logging.json",
        "config/mw_com_config.json",
    ],
    visibility = ["//visibility:public"],
    deps = [
        ":cruise_control",
        "@score_communication//score/mw/com",
    ],
)

cc_test(
    name = "cruise_control_unit_tests",
    size = "small",
    srcs = ["tests/cruise_control_test.cpp"],
    deps = [
        ":cruise_control",
        "@googletest//:gtest_main",
    ],
)

docs_bundle(
    name = "docs",
    code_targets = [
        ":cruise_control",
        ":cruise_control_types",
    ],
    source_dir = "docs",
    visibility = ["//visibility:public"],
)

filegroup(
    name = "mw_com_config",
    srcs = ["config/mw_com_config.json"],
    visibility = ["//visibility:public"],
)
