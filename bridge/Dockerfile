# SPDX-License-Identifier: Apache-2.0
# Builds the Zenoh to SOME/IP bridge without any prebuilt third-party binary in the source
# folder: vsomeip is built from its public source and zenoh-c comes from its official release.
# Context: the bridge source folder WITHOUT third_party/zenoh/lib and third_party/vsomeip/lib.
#   docker build -t zenoh-someip-bridge:latest -f <this file> <bridge source folder>
FROM ubuntu:22.04
ENV DEBIAN_FRONTEND=noninteractive TZ=UTC
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential cmake g++ git ca-certificates curl unzip iproute2 \
        libboost-system-dev libboost-thread-dev libboost-log-dev libboost-filesystem-dev libboost-dev \
    && rm -rf /var/lib/apt/lists/*

# vsomeip 3.6.1 (MPL-2.0), from the public source.
ARG VSOMEIP_TAG=3.6.1
RUN git clone --depth 1 --branch "$VSOMEIP_TAG" https://github.com/COVESA/vsomeip /tmp/vsomeip \
    && git -C /tmp/vsomeip rev-parse HEAD > /opt/vsomeip.revision \
    && cmake -S /tmp/vsomeip -B /tmp/vsomeip/build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/opt/vsomeip \
    && cmake --build /tmp/vsomeip/build -j"$(nproc)" --target install \
    && cp /tmp/vsomeip/LICENSE /opt/vsomeip/LICENSE && rm -rf /tmp/vsomeip

# zenoh-c 1.7.2, the official release archive, checked against its checksum.
ARG ZENOHC_URL=https://github.com/eclipse-zenoh/zenoh-c/releases/download/1.7.2/zenoh-c-1.7.2-x86_64-unknown-linux-gnu-standalone.zip
ARG ZENOHC_SHA256=6ef75d92a95ae3c2aaf3c1b854734014f7fce9f566ee2cbf514ce8704e3cac84
RUN curl -sSL -o /tmp/zc.zip "$ZENOHC_URL" && echo "$ZENOHC_SHA256  /tmp/zc.zip" | sha256sum -c - \
    && mkdir -p /opt/zenohc && unzip -q /tmp/zc.zip -d /opt/zenohc && rm /tmp/zc.zip

WORKDIR /opt/bridge
COPY . /opt/bridge
# The C headers must be those of the library: the official build has other features switched on
# than the headers kept in the source folder, and the sizes of its types differ.
RUN test ! -e third_party/zenoh/lib && test ! -e third_party/vsomeip/lib \
    && mkdir -p third_party/zenoh/lib third_party/vsomeip/lib \
    && cp /opt/zenohc/lib/libzenohc.so third_party/zenoh/lib/ \
    && cp /opt/zenohc/include/*.h third_party/zenoh/include/ \
    && cp -a /opt/vsomeip/lib/libvsomeip3*.so* third_party/vsomeip/lib/ \
    && cmake -S . -B build -DCMAKE_BUILD_TYPE=RelWithDebInfo && cmake --build build -j"$(nproc)"
CMD ["/bin/bash"]
