# Third-party code used by the bridge

Read in the files themselves, at the bridge commit named in `SOURCE_REVISION`.

| Component | Version | How it is used | Licence | Where its licence text is |
|---|---|---|---|---|
| nlohmann/json | 3.12.0 | Header kept in the source: `third_party/nlohmann/json.hpp` | MIT | [`third_party/nlohmann/LICENSE.MIT`](third_party/nlohmann/LICENSE.MIT), from `github.com/nlohmann/json` |
| moodycamel ConcurrentQueue | not stated in the files | Headers kept in the source: `third_party/moodycamel/` | Simplified BSD, or Boost Software License 1.0; the semaphore part under zlib | The BSD text at the top of `concurrentqueue.h`; the zlib text in `lightweightsemaphore.h`. It is used here under the Simplified BSD licence |
| vsomeip | 3.6.1 | Headers kept in the source: `third_party/vsomeip/include`; libraries built from the public source by `Dockerfile` | MPL-2.0 | [`third_party/vsomeip/LICENSE`](third_party/vsomeip/LICENSE), from `github.com/COVESA/vsomeip` at tag 3.6.1; also at `/opt/vsomeip/LICENSE` in the image |
| zenoh-c | 1.7.2 | Library and C headers from the official release, fetched by `Dockerfile` | Apache-2.0 or EPL-2.0 | [`third_party/zenoh/LICENSE`](third_party/zenoh/LICENSE), both texts, from `github.com/eclipse-zenoh/zenoh-c` |
| zenoh-cpp | not stated in the files | Headers kept in the source: `third_party/zenoh/include/zenoh.hxx`, `third_party/zenoh/include/zenoh/` | Apache-2.0 or EPL-2.0 | The same file |
| Boost | the version of Ubuntu 22.04 | Installed in the image from the distribution | Boost Software License 1.0 | In the distribution packages |

The bridge's own files are under Apache-2.0 ([`LICENSE`](LICENSE)).

The prebuilt libraries that the original bridge carries in `third_party/zenoh/lib` and `third_party/vsomeip/lib` are not in this repository. `docs/`, `scripts/`, `tests/README.md` and `docker/Dockerfile` are the bridge's own material and describe its original workflow with those libraries; this repository uses only `Dockerfile`.
