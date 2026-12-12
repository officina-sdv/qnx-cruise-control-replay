# bridge

The bridge between Zenoh and SOME/IP. During a replay it carries the recorded inputs from the adapter (Zenoh) to the component's stack in the QNX guest (SOME/IP), and the outputs back.

It comes from the X-Verse project, unchanged except for what `NOTICE` at the top of the repository lists. Its commit is in `SOURCE_REVISION`.

| File or folder | What it is |
|---|---|
| `Dockerfile` | **Use this one.** Builds the bridge with vsomeip 3.6.1 from its public source and zenoh-c 1.7.2 from its official release. `make setup` runs it |
| `src/`, `config/`, `tests/`, `tools/`, `CMakeLists.txt` | The bridge itself |
| `third_party/` | Headers of the libraries it uses, with their licence texts |
| `THIRD_PARTY_NOTICES.md` | Each third-party part, its version, its licence and where the text is |
| `docs/`, `scripts/`, `docker/Dockerfile`, `tests/README.md` | The bridge's own material. It describes the original workflow with prebuilt libraries that are **not** in this repository; nothing here uses it |

```sh
docker build -t zenoh-someip-bridge:latest -f bridge/Dockerfile bridge
docker run --rm zenoh-someip-bridge:latest ctest --test-dir build --output-on-failure    # 2 of 2 pass
```

Licence: Apache-2.0 (`LICENSE` in this folder).
