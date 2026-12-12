# Zenoh ⇄ SOME/IP bridge ↔ S-Core vECU: root cause & fix (2026-10-01)

> **Update 2026-10-14 — X-Verse SOME/IP topology changed.** The bridge, S-CORE and the
> Adaptive AUTOSAR ECU no longer share the host `/tmp` as one vsomeip domain. Each is its
> own SOME/IP ECU on the Docker network `xverse-someip` (172.31.42.0/24): bridge
> 172.31.42.2, S-CORE 172.31.42.3, Adaptive AUTOSAR ECU 172.31.42.10; they find each other
> with SOME/IP-SD (224.0.0.1:30490). The `/tmp`-based description below is historical. Current
> description: `autoverse/external_hackathon_ecus/adaptive_autosar/KNOWLEDGE_TRANSFER.md`
> (section "SOME/IP network").


Symptom: the zenoh↔SOME/IP bridge container (`bridge-e2e`, repo
`autoverse/bridges/someip/zenoh-someip-bridge`) publishes values on the Zenoh keys
mapped to SOME/IP service 4660 / instance 1 — e.g. `vehicle/status/clock_status`,
`vehicle/status/velocity_status`, `vcu/control/cc_engage_sts` — the bridge showed
its SOME/IP side working ("Notified event …"), but the S-Core vECU container
(`docker_setup-adas_score-1`, this repo: someipd.exe / gatewayd / cruise_control)
never received them, silently.

Status after the final fix: **both directions verified end-to-end** (fresh
repos, clean rebuild, bridge config at its delivered state apart from the
`event_group` alignment below).
Zenoh → bridge → vsomeip master (someipd.exe) → gatewayd → LoLa shm →
`cruise_control_main`: *"Cruise control engaged by input"*, `timestamp=999000 ms,
ego_velocity=55.0, engage=1, target_speed=55.0 (sent=True)` from published test
values; `/dev/shm/cruisecontrol_CruiseControlInput_4660` md5 changed as expected.
Reverse: CRUI output events 0x7788 (30600) / 0x7789 (30601) stream from the
bridge back onto Zenoh.

## Topology (as deployed)

- Both containers bind-mount the host's `/tmp`, so their vsomeip instances form
  **one vsomeip domain** over the UDS root socket `/tmp/vsomeip-0`.
- Whichever container starts first becomes the **routing master** ("Host");
  the other becomes a proxy client. With the score container started first,
  `someipd.exe` is the master (client 0x0100) and the bridge joins as proxy
  0x0101. Reverse the start order and the roles swap — both orders work once
  the config below is in place, but the log lines move between the containers.
- gatewayd ⇄ someipd via LoLA IPC; cruise_control ⇄ gatewayd via LoLA shared
  memory (`/dev/shm/cruisecontrol_CruiseControl{Input_4660,Output_3000}`),
  whose md5 is a convenient delivery oracle.

## Root cause (three mismatches, all silent)

### 1. Major-version mismatch of service 4660 (decisive for Z2S)

`someipd` subscribes each remote (Zenoh→SOME/IP) event at boot — *before* the
external provider appears — with the major taken from the compiled config:

```cpp
vsomeip_app_->subscribe(service_id, instance_id, vsomeip_event_id,
                        service_type_config_->service_version_major());
```

The delivered config had `CruiseControlInput.service_version_major: 1`, while
the bridge offers 4660 with vsomeip's default major (**0**). vsomeip's master
re-dispatches boot-time pending subscriptions on an offer **only on exact major
match** (`routing_manager_impl.cpp`, `pending_subscriptions_` loop
`ps.major_ == _major`). With `1 != 0` the subscriptions were never dispatched
towards the bridge — no error logged. Fingerprint seen in the master log:

```
SUBSCRIBE(0100):  [1234.0001.7724:ffff:1]   <- someipd subscribes major 1
OFFER(0101):      [1234.0001:0.0] (true)    <- bridge offers major 0 → no re-dispatch
```

### 2. Eventgroup mismatch (Z2S direction)

The same `someipd` code also hardcodes the subscription eventgroup:

```cpp
// TODO: Do Eventgroup handling. Currently just create one group per event with the same ID.
std::set<vsomeip::eventgroup_t> groups{vsomeip_event_id};
```

i.e. the consumer's eventgroup convention is **group id = event id**
(30500…30503). The delivered bridge put all Z2S events in **eventgroup 1**
(`mapping.json`). Consequence seen live in the routing master:

```
routing_manager_base::insert_subscription(0100): [1234.0001.7724.ffff] received
  subscription for unknown (unrequested / unoffered) eventgroup. Creating
  placeholder event holding subscription until event is requested/offered.
add_subscriber: Didnt insert client 0100 to eventgroup 0x1234.1.7724
```

→ the subscription is parked on a placeholder, the real (offered) event never
gets the subscriber, and notifications drop forever.

The S2Z direction does **not** have this problem: someipd's *offer* side
(`routing.cpp` `Routing::SetupOfferings`) reads `eventgroup_ids` from the
config — the score config declares `eventgroup_ids: [1]` for the two 3000
events, matching the bridge's delivered `event_group: 1` subscription. That is
why S2Z always worked unmodified.

### 3. Provider-event registrations dropped by the master's stub filter (investigated — turned out not blocking)

The S-Core vsomeip fork's master silently discards a proxy client's
`is_provided=true` event registrations for a service that has no ports
configured (`routing_manager_stub.cpp:563`, `is_offered_remote` filter).
Service 4660 was not declared in `vsomeip.json` at all, so the bridge's
provider registrations were dropped — this *looked* like a third drop point.
However, once the major version matches (fix #1) the Z2S path works **without
any 4660 entry in `vsomeip.json`** (re-verified live: subscriptions forwarded +
ACKed, shm md5 changed). The earlier no-entry failures were entirely masked by
the major mismatch: the master-side events 7724–7727 exist because someipd's
own `request_event` creates them, and the fanout targets someipd itself — no
config-declared event objects are needed. (An interim attempt even declared
4660 with only `{ "service": "0x1234", "instance": "0x1", "unreliable": 30500 }`
— also redundant, removed again.)

Fork config-parser gotcha: `unreliable` must be the *plain* form
(`"unreliable": 30500`); the object form (`{"port": X}`) silently parses to no
port (`ILLEGAL_PORT`). The delivered 3000 entry uses the object form for
`reliable` (fine) — keep `unreliable` plain where a port is needed.

## The fix (score side, config-only; a single line)

`tests/integration/gateway_mw_someip_config.json` —
`CruiseControlInput.service_version_major: 1 → 0` to match the bridge's
default-major offer. Nothing else in the score repo changes: `vsomeip.json`
stays at its delivered state (the 4660 entry turned out unnecessary — see the
note on the stub filter below, which was masked by the major mismatch and
does not block anything once the major matches). The new entrypoint (commit
`f279de3`) exports `VSOMEIP_CONFIGURATION` and copies the delivered
`vsomeip.json` into `/tmp/score-xverse/` at container start.

## The fix (bridge side, delivered repo, 5 lines)

`zenoh-someip-bridge/config/mapping.json` — in the `zenoh_to_someip` section
only, `event_group` was aligned from `1` to the peer consumer's convention
(grand id = event id, since S-Core's someipd cannot express anything else):

```
vehicle/status/clock_status      event_group 1 → 30500
vehicle/status/velocity_status   event_group 1 → 30501
vehicle/control/delta_speed      event_group 1 → 30502
vcu/control/cc_engage_sts        event_group 1 → 30503
adas/radar_sensor/…_distance     event_group 1 → 30504
```

The `someip_to_zenoh` section keeps the delivered `event_group: 1` — that
matches the score's `eventgroup_ids: [1]` for service 3000. **Plus one more
S2Z change** found with the full carla stack (score computed
`throttle=2.0 (sent=True)`, but the car coasted to a stop): events 30600
(`target_speed`) and 30601 (`thruttle_req`) had `zenoh_type: "float32"` =
raw-binary passthrough, while every consumer of these keys parses payloads
as **utf-8 text** (`float(payload)` in `vcu_zenoh` `_parse_value` and the
carla `virtual_vehicle`; the simulink PID also published strings). Changed to
`zenoh_type: "string"` for both — verified: VCU then publishes
`vcu/control/throttle_cmd ≈ 0.72` while cruise control is engaged. The
pre-existing S2Z `zenoh_type` values in the fetched HEAD were simply wrong
for this ecosystem.

Rationale for putting the eventgroup choice on the bridge: in SOME/IP-SD an
eventgroup is what a consumer subscribes to, and both conventions (one group
per event vs. one shared group) are standard; the deciding factor is the peer
that cannot be reconfigured. Here the consumer (S-Core someipd) hardcodes
group = event id (unfixed TODO upstream), so the bridge — the configurable
integration point — follows the peer's convention. Group ids stay unique per
event, which is also the more common default.

## Verified handshake (fresh repos, clean build)

```
OFFER(0101):    [1234.0001:0.0] (true)                       <- bridge offers, major 0
SUBSCRIBE(0100): [1234.0001.7724:ffff:0], .7725, .7726, .7727 <- someipd, major 0  ✓
SUBSCRIBE ACK(0101): [1234.0001.7724.ffff] …                 <- forwarded & accepted ✓
SUBSCRIBE(0101): [0bb8.0001.0001:ffff:0] accepted            <- S2Z group 1 ✓
```

Then the 999.0/55.0/engage test published on Zenoh reached CRUI (shm md5
frozen→changed, *"Cruise control engaged by input"*, `timestamp=999000 ms`).

## Build/run on a fresh machine

1. Build (team flow): `cd autoverse/vecu/s-core && source prepare.sh && ./make.sh`
   — or minimally, in the devcontainer:
   `cd cc_s-core && bazel build //tests/integration:cruise_control_someip_config
   //tests/integration/gatewayd //tests/integration/someipd`
   The `.bin` is compiled from `gateway_mw_someip_config.json` by
   `generate_someip_config_bin` (tests/integration/BUILD.bazel) — the major fix
   is in the compiled artifact automatically; no binary patching anywhere.
2. Start the score container: `docker compose -f
   deployment/xverse/docker_setup/docker-compose.yaml up -d` (entrypoint copies
   the regenerated `.bin` + `vsomeip.json` into `/tmp/score-xverse/`).
3. Start the bridge: `scripts/ctl.sh start` in the bridge repo (container
   `bridge-e2e`, mounts the repo `config/` dir).
4. Sanity fingerprint in the score container logs must show
   `SUBSCRIBE(0100): [1234.0001.772X:ffff:0]` (major **0**),
   `OFFER(0101): [1234.0001:0.0]`, then four
   `SUBSCRIBE ACK(0101): [1234.0001.7724.ffff]`-style lines and no
   "unknown eventgroup" placeholder warnings.
5. Test publish: `python3 /tmp/test_publish_999.py` (or any Zenoh publisher) —
   expect `/dev/shm/cruisecontrol_CruiseControlInput_4660` md5 change and CRUI
   "Control status: timestamp=999000 …" logs.

## Remaining notes

- The eventgroup hardcode in `someipd` is an upstream `TODO`
  (`remote_network_service.cpp`); a PR implementing it (mirror the offer side's
  `eventgroup_ids` handling) would make the score config the single source of
  truth again. A candidate patch was prepared and discarded here at the user's
  request — the bridge mapping.json alignment was chosen instead.
- The bridge currently hardcodes vsomeip default major (0) for offers; if the
  score config moves back to major 1 (e.g. to match a real external VCU ECU),
  the bridge needs a code change to offer major 1 as well.
- `adas/radar_sensor/near_obstacle_distance` (event 30504) is offered/subscribed
  by the bridge but is not part of the vECU's SOME/IP config, so nothing
  consumes it (no score-side subscriber exists).
- Pre-existing, unrelated mapping.json diffs (S2Z `zenoh_type: float32 →
  string` etc.) come with the fetched bridge HEAD and were left as-is.
- Baselines/backups: git HEAD of both repos is the "before" state; the
  delivered bridge mapping.json copy is `/tmp/mapping.json.fetched-orig`.

## Diffs (final state)

### Score repo — `tests/integration/gateway_mw_someip_config.json`

```diff
@@ -3,7 +3,7 @@
     {
       "service_type_name": "/cruisecontrol/CruiseControlInput",
       "service_id": 4660,
-      "service_version_major": 1,
+      "service_version_major": 0,
       "service_version_minor": 0,
```

No other score-repo file changes. `deployment/xverse/docker_setup/vsomeip.json`
 stays delivered as-fetched (only service 3000 declared); two interim
variants were tested and removed: the full 4660 declaration (events +
eventgroups) and then its minimal form (`{ "service": "0x1234",
"instance": "0x1", "unreliable": 30500 }`). Two facts from that testing worth
keeping: **(a)** vsomeip's config parser reads numeric values as hex, so a
bare `1234` means 4660 — use the explicit string form `"0x1234"` if such an
entry ever needs to be (re)declared; **(b)** the `is_offered_remote` filter
(drop point 3) does not actually block this integration once the major
matches, so the entry is not required.

### Bridge repo — `zenoh-someip-bridge/config/mapping.json`

```diff
@@ zenoh_to_someip (5 entries) @@
-      "event_group": 1,
+      "event_group": 30500,   (…30501, 30502, 30503, 30504 respectively)
       "event_id": 30500 …,
```

(the `someip_to_zenoh` entries keep the delivered `event_group: 1`)