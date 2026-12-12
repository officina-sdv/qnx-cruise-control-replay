# About this folder

This is the cruise-control component as it came from the X-Verse simulation project, at the commit in [`SOURCE_REVISION`](SOURCE_REVISION). It is published here unchanged, except for what [`../NOTICE`](../NOTICE) lists. **Its own `README.md` describes the original project's way of working (Docker Compose, its own paths), not this repository's.** To build and run it here, follow [`../docs/getting-started.md`](../docs/getting-started.md).

The repository of the original project is not public, so the commit named in `SOURCE_REVISION` cannot be opened by a reader; the files in this folder are that commit's files.

| Used by this repository | For what |
|---|---|
| `score/cruise_control/` | The component itself: `cruise_control_main` is built from it for Linux and for QNX 8.0 (`../qnx/build.sh`), and its unit tests run in that build |
| `tests/integration/` | The gateway (`gatewayd`), the SOME/IP daemon (`someipd`) and the SOME/IP configuration that the build makes |
| `deployment/xverse/docker_setup/vsomeip.json` | The SOME/IP settings; the QNX image gets a copy with the guest's address |
| `score/cruise_control/config/` | Logging and communication settings copied into the QNX image |
| `MODULE.bazel`, `MODULE.bazel.lock`, `score.bazelrc`, `BUILD`, `project_config.bzl`, `third_party/` | The build description. `../qnx/cruise-control-build.patch` changes only files of this kind |
| `LICENSE`, `LICENSES/`, `NOTICE`, `REUSE.toml` | The licences of the component |

| Not used here | What it is |
|---|---|
| `README.md`, `docs/`, `CONTRIBUTION.md` | The original project's own guides |
| `SCORE_EVENTGROUP_PATCH_PROPOSAL.md`, `ZENOH_SOMEIP_BRIDGE_FIX.md` | Notes of the original project; they name files of that project that are not published |
| The rest of `deployment/` | The original Docker Compose setup |
