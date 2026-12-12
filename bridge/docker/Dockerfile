# Dockerfile — Ubuntu x86_64 build/run + test environment for the zenoh-someip-bridge.
#
# The bridge targets Ubuntu (Linux / glibc / libstdc++). All third-party libs
# (zenoh-c, vsomeip) are vendored as prebuilt Linux x86-64 .so under third_party/.
# Run `git lfs pull` at the repo root on the host first so libzenohc.so is the
# real ELF (it is an LFS-tracked file), otherwise the image build fails at link.
#
# Build:  docker build -t zenoh-someip-bridge -f docker/Dockerfile .
# Unit:   docker run --rm zenoh-someip-bridge ctest --test-dir build --output-on-failure
# Shell:  docker run --rm -it --network host zenoh-someip-bridge
FROM --platform=linux/amd64 ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive
ENV TZ=UTC

# Toolchain + runtime libs (vsomeip links boost). iproute2: the entrypoint adds
# the SOME/IP-SD multicast route that vsomeip needs to start service discovery.
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        cmake \
        g++ \
        git \
        ca-certificates \
        libboost-system-dev \
        libboost-thread-dev \
        libboost-log-dev \
        libboost-dev \
        iproute2 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/bridge
COPY . /opt/bridge

# Configure + build (gateway + test tools + unit test). enable_testing() +
# add_test are declared in CMakeLists so `ctest` finds the payload unit test.
RUN cmake -S . -B build -DCMAKE_BUILD_TYPE=RelWithDebInfo \
    && cmake --build build -j"$(nproc)"

CMD ["/bin/bash"]