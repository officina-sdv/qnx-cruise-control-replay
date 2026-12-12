# SPDX-License-Identifier: Apache-2.0
cmake_minimum_required(VERSION 3.16)
project(gateway CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

set(ZENOH_INCLUDE_DIR "${CMAKE_SOURCE_DIR}/third_party/zenoh/include")
set(ZENOH_LIBRARY "${CMAKE_SOURCE_DIR}/third_party/zenoh/lib/libzenohc.so")
set(CMAKE_EXE_LINKER_FLAGS "${CMAKE_EXE_LINKER_FLAGS} -Wl,--no-as-needed -lc -lpthread")
set(VSOMEIP_INCLUDE_DIR "${CMAKE_SOURCE_DIR}/third_party/vsomeip/include")
set(VSOMEIP_LIB_DIR "${CMAKE_SOURCE_DIR}/third_party/vsomeip/lib")

# Create an imported target for Zenoh
add_library(zenohc SHARED IMPORTED)
set_target_properties(zenohc PROPERTIES
    IMPORTED_LOCATION "${ZENOH_LIBRARY}"
    INTERFACE_INCLUDE_DIRECTORIES "${ZENOH_INCLUDE_DIR}"
)

add_library(vsomeip3 SHARED IMPORTED)
set_target_properties(vsomeip3 PROPERTIES
    IMPORTED_LOCATION "${VSOMEIP_LIB_DIR}/libvsomeip3.so"
    INTERFACE_INCLUDE_DIRECTORIES "${VSOMEIP_INCLUDE_DIR}"
)

add_library(vsomeip3-sd SHARED IMPORTED)
set_target_properties(vsomeip3-sd PROPERTIES
    IMPORTED_LOCATION "${VSOMEIP_LIB_DIR}/libvsomeip3-sd.so"
    INTERFACE_INCLUDE_DIRECTORIES "${VSOMEIP_INCLUDE_DIR}"
)

add_library(vsomeip3-cfg SHARED IMPORTED)
set_target_properties(vsomeip3-cfg PROPERTIES
    IMPORTED_LOCATION "${VSOMEIP_LIB_DIR}/libvsomeip3-cfg.so"
    INTERFACE_INCLUDE_DIRECTORIES "${VSOMEIP_INCLUDE_DIR}"
)

add_executable(gateway
    src/main.cpp
    src/mapping.cpp
    src/payload/convert.cpp
    src/payload/payload_codec.cpp
    src/router.cpp
    src/zenoh_bridge.cpp
    src/someip_bridge.cpp
    src/timestamp_utils.cpp
)

find_library(LIBDL_PATH dl REQUIRED)
find_library(LIBM_PATH m REQUIRED)
find_library(LIBRT_PATH rt REQUIRED)
find_library(LIBC_PATH c REQUIRED)
find_library(LIBPTHREAD_PATH pthread REQUIRED)

target_link_libraries(gateway
    PRIVATE
        zenohc
        vsomeip3
        vsomeip3-sd
        vsomeip3-cfg
        ${LIBPTHREAD_PATH}
        ${LIBC_PATH}
        ${LIBDL_PATH}
        ${LIBM_PATH}
        ${LIBRT_PATH}
)

target_include_directories(gateway PRIVATE
    ${ZENOH_INCLUDE_DIR}
    ${VSOMEIP_INCLUDE_DIR}
)

target_compile_definitions(gateway PRIVATE
    ZENOHCXX_ZENOHC
)

target_compile_options(gateway PRIVATE
    -fexceptions
    -frtti
)


# ====== Test tools ======
add_executable(zenoh_pub tools/zenoh_pub.cpp src/mapping.cpp src/timestamp_utils.cpp)
target_include_directories(zenoh_pub PRIVATE 
    ${ZENOH_INCLUDE_DIR}
    ${CMAKE_SOURCE_DIR}/src
    ${CMAKE_SOURCE_DIR}/third_party
)
target_link_libraries(zenoh_pub PRIVATE zenohc pthread dl m)
target_compile_definitions(zenoh_pub PRIVATE
    ZENOHCXX_ZENOHC
)
target_compile_options(zenoh_pub PRIVATE
    -fexceptions
    -frtti
)

add_executable(zenoh_sub tools/zenoh_sub.cpp src/mapping.cpp src/timestamp_utils.cpp)
target_include_directories(zenoh_sub PRIVATE 
    ${ZENOH_INCLUDE_DIR}
    ${CMAKE_SOURCE_DIR}/src
    ${CMAKE_SOURCE_DIR}/third_party
)
target_link_libraries(zenoh_sub PRIVATE zenohc pthread dl m)
target_compile_definitions(zenoh_sub PRIVATE
    ZENOHCXX_ZENOHC
)
target_compile_options(zenoh_sub PRIVATE
    -fexceptions
    -frtti
)

add_executable(someip_test_service tools/someip_test_service.cpp src/mapping.cpp src/timestamp_utils.cpp)
target_include_directories(someip_test_service PRIVATE 
    ${VSOMEIP_INCLUDE_DIR}
    ${CMAKE_SOURCE_DIR}/src
    ${CMAKE_SOURCE_DIR}/third_party
)
target_link_libraries(someip_test_service PRIVATE vsomeip3 vsomeip3-sd vsomeip3-cfg pthread dl)

# Set RPATH options
set(CMAKE_SKIP_INSTALL_RPATH FALSE)
enable_testing()

# ====== Unit test: payload conversion engine (no zenoh/vsomeip deps) ======
add_executable(test_convert
    tests/payload/test_convert.cpp
    src/payload/convert.cpp
    src/payload/payload_codec.cpp
)
target_include_directories(test_convert PRIVATE
    ${CMAKE_SOURCE_DIR}/src
    ${CMAKE_SOURCE_DIR}/src/payload
)
target_compile_options(test_convert PRIVATE -fno-exceptions)
add_test(NAME payload_convert COMMAND test_convert)

# ====== Integration test: real config/mapping.json + engine per route ======
add_executable(test_mapping_flow
    tests/payload/test_mapping_flow.cpp
    src/mapping.cpp
    src/payload/convert.cpp
    src/payload/payload_codec.cpp
    src/timestamp_utils.cpp
)
target_include_directories(test_mapping_flow PRIVATE
    ${CMAKE_SOURCE_DIR}/src
    ${CMAKE_SOURCE_DIR}/src/payload
    ${CMAKE_SOURCE_DIR}/third_party
)
# test_mapping_flow needs the config on disk; ctest runs from the build dir.
add_test(NAME mapping_flow COMMAND test_mapping_flow ../config/mapping.json)
set(CMAKE_INSTALL_RPATH_USE_LINK_PATH TRUE)
set(CMAKE_BUILD_WITH_INSTALL_RPATH TRUE)
set(CMAKE_EXE_LINKER_FLAGS "${CMAKE_EXE_LINKER_FLAGS} -Wl,--disable-new-dtags")

# Set RPATH to find the libraries at runtime
set_target_properties(gateway PROPERTIES
    INSTALL_RPATH "$ORIGIN/../third_party/zenoh/lib:$ORIGIN/../third_party/vsomeip/lib"
    BUILD_RPATH "$ORIGIN/../third_party/zenoh/lib:$ORIGIN/../third_party/vsomeip/lib"
    SKIP_BUILD_RPATH FALSE
)

set_target_properties(zenoh_pub zenoh_sub PROPERTIES
    INSTALL_RPATH "$ORIGIN/../third_party/zenoh/lib"
    BUILD_RPATH "$ORIGIN/../third_party/zenoh/lib"
)

set_target_properties(someip_test_service PROPERTIES
    INSTALL_RPATH "$ORIGIN/../third_party/vsomeip/lib"
    BUILD_RPATH "$ORIGIN/../third_party/vsomeip/lib"
)

# Add post-build check for RPATH
add_custom_command(TARGET gateway POST_BUILD
    COMMAND echo "Checking RPATH for gateway:"
    COMMAND readelf -d $<TARGET_FILE:gateway> | grep RPATH
)

message(STATUS "ZENOH_INCLUDE_DIR: ${ZENOH_INCLUDE_DIR}")
message(STATUS "ZENOH_LIBRARY: ${ZENOH_LIBRARY}")
message(STATUS "VSOMEIP_INCLUDE_DIR: ${VSOMEIP_INCLUDE_DIR}")
message(STATUS "VSOMEIP_LIB_DIR: ${VSOMEIP_LIB_DIR}")
message(STATUS "LIBC_PATH: ${LIBC_PATH}")
message(STATUS "LIBPTHREAD_PATH: ${LIBPTHREAD_PATH}")