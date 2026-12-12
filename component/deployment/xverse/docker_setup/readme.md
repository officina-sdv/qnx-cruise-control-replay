# X-Verse Docker setup

From the `cc_s-core` workspace root, build the runtime targets before starting
the container:

```sh
bazel build \
    //tests/integration/gatewayd \
    //tests/integration/someipd \
    //score/cruise_control:cruise_control_main
```

Build and start the container from the same workspace root:

```sh
docker compose --project-directory deployment/xverse/docker_setup build
docker compose --project-directory deployment/xverse/docker_setup up
```

The container starts `gatewayd`, `someipd`, and the cruise-control application.
Its daemon binaries and generated gateway configuration come from the
`//tests/integration` targets; the application manifest and logging configuration
come from `score/cruise_control/config`.

This deployment intentionally uses host networking and shares `/tmp` with the
host so `someipd` can communicate with the host-side Zenoh-SOME/IP bridge over
the vSomeIP local socket. It keeps its X-Verse-specific vSomeIP configuration
in `vsomeip.json`; the separate macvlan network and simulator config in
`tests/integration/docker_setup` are for the integration test setup.

`vsomeip-local.json`, `vsomeip-router.json`, and
`score_no_console_logging.json` are not consumed by this Compose entrypoint.
