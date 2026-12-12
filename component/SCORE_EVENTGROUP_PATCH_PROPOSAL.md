# Proposal: fix the SOME/IP eventgroup TODO inside S-Core (keep the bridge at its delivered config) (2026-10-01)

## Motivation

Deployed today, the Zenoh⇄SOME/IP bridge works with the S-Core vECU only after
its delivered `config/mapping.json` is modified (the five
`zenoh_to_someip` entries get `event_group: 1 → <event_id>`). The root cause is
**not** the bridge: it is an acknowledged but unimplemented feature in the
S-Core middleware — the remote-subscription side of `someipd` **hardcodes the
subscription eventgroup to the event id** and explicitly marks it as a TODO:

`score/someipd/impl/remote_network_service.cpp` (in the module
`score_someip_gateway`, currently pinned to
`eclipse-score/inc_someip_gateway@f8a196c3b16d5172d898394ab99b0ed81346d63d`):

```cpp
// TODO: Do Eventgroup handling. Currently just create one group per event with the same ID.
std::set<vsomeip::eventgroup_t> groups{vsomeip_event_id};
vsomeip_app_->request_event(service_id, instance_id, vsomeip_event_id, groups);
vsomeip_app_->subscribe(service_id, instance_id, vsomeip_event_id,
                        service_type_config_->service_version_major());
```

The same module's *offer* side (`routing.cpp`, `Routing::SetupOfferings`)
already behaves the "right" way — it reads the eventgroups from the compiled
SOME/IP config and only falls back to `event_id` when none are configured:

```cpp
auto const* eventgroup_ids = event->eventgroup_ids();
// Treat empty vector the same as absent: fall back to event_id as eventgroup.
if (eventgroup_ids != nullptr && !eventgroup_ids->empty()) {
    for (auto group_id : *eventgroup_ids) { groups.insert(group_id); }
} else {
    groups.insert(event->event_id());
}
```

That asymmetry (subscribe side unaware of config, offer side aware) is exactly
why the delivered bridge (which declares `event_group: 1`) works for
SOME/IP→Zenoh (score **offers** 3000 with `eventgroup_ids: [1]`) but silently
drops Zenoh→SOME/IP (score **subscribes** 4660 with `group = event_id = 30500…`,
the bridge master rejects a subscription for an unoffered eventgroup).

**This proposal removes the bridge change entirely**: the bridge stays 100 % at
its delivered configuration, and S-Core subscribes with the eventgroups that
come from its own SOME/IP config — set to `1` to match the delivered bridge.
The deviation then lives in exactly one repo (this one), which is where
development happens.

> Note on "why patch at all": upstream `main` HEAD **is** the pinned commit
> `f8a196c` — the TODO is unfixed everywhere upstream. Either we patch it
> locally (below), or we contribute a PR upstream and later bump the pin.

## How to apply (TL;DR) — complete batch, all steps included here

The batch consists of exactly three artifacts, all committed on this branch:

1. `third_party/someipd-eventgroup-subscribe.patch` — the middleware patch
   (Step 1; verified to apply to the pinned-commit tarball).
2. `MODULE.bazel` — same commit, switched `git_override` → `archive_override`
   carrying the patch (Step 2). Commit the regenerated `MODULE.bazel.lock`
   together with it: `git checkout` will NOT bring the lock back for a
   non-existent remote state; regenerate & recommit by simply rebuilding.
3. `tests/integration/gateway_mw_someip_config.json` — eventgroups for the
   4660 events set to the peer's value (`[1]` for the delivered bridge,
   Step 3 variant (b); `[30500…]` keeps the bridge's new per-event values).

Apply = have 1–3 in the tree → `./make.sh` → restart containers → fingerprint
(Step 4). Roll back = restore 2–3 to `git HEAD` (the patch file itself can
stay; it only takes effect via the `archive_override`) → `./make.sh` again.

## Design principles of the patch

- Mirror `Routing::SetupOfferings` (the offer side) so both directions use the
  same source of truth: **`eventgroup_ids` from the compiled config**,
  falling back to group-per-event (= event id) when not configured. The
  fallback guarantees no behavior change for any service that does not declare
  `eventgroup_ids` — this is currently every service in the vECU except what we
  choose below.
- Subscribe **each** configured eventgroup (the offer side offers each of
  them), keeping semantic parity between directions.
- No ABI/API changes, no changes to any other file in the module.

## Step 1 — the patch file

The batch is already prepared: `third_party/someipd-eventgroup-subscribe.patch`
exists in this repo (the repo already uses the same mechanism for
`third_party/vsomeip-no-werror.patch`). Its content is below — it was
generated with a real `diff -u` against the pristine pinned-commit source, so
the hunk header/offsets differ slightly from the originally hand-drafted
version (`@@ -157,11 +157,23 @@` instead of `-159,10`):

```diff
--- a/score/someipd/impl/remote_network_service.cpp
+++ b/score/someipd/impl/remote_network_service.cpp
@@ -157,11 +157,23 @@
                 }
             });

-        // TODO: Do Eventgroup handling. Currently just create one group per event with the same ID.
-        std::set<vsomeip::eventgroup_t> groups{vsomeip_event_id};
+        // Subscribe using the eventgroups configured for the event (eventgroup_ids),
+        // falling back to one group per event with the event id when not configured.
+        // Mirrors Routing::SetupOfferings, which likewise uses eventgroup_ids for offers.
+        std::set<vsomeip::eventgroup_t> groups;
+        auto const* const eventgroup_ids = event_config->eventgroup_ids();
+        if (eventgroup_ids != nullptr && !eventgroup_ids->empty()) {
+            for (auto group_id : *eventgroup_ids) {
+                groups.insert(group_id);
+            }
+        } else {
+            groups.insert(vsomeip_event_id);
+        }
         vsomeip_app_->request_event(service_id, instance_id, vsomeip_event_id, groups);
-        vsomeip_app_->subscribe(service_id, instance_id, vsomeip_event_id,
-                                service_type_config_->service_version_major());
+        for (const auto eventgroup_id : groups) {
+            vsomeip_app_->subscribe(service_id, instance_id, eventgroup_id,
+                                    service_type_config_->service_version_major());
+        }
     }
 }
```

The hunk was generated against the exact pinned-commit content (`diff -u` of a
pristine tarball vs. the patch-substituted file) and was **re-verified in this
session**: it applies cleanly (`patch -p1`) to a freshly downloaded pristine
tarball of `f8a196c` and produces the expected code. Re-run any time by the
recipe in the verification section at the end of this document, or directly:

```bash
curl -fsSL https://github.com/eclipse-score/inc_someip_gateway/archive/f8a196c3b16d5172d898394ab99b0ed81346d63d.tar.gz -o /tmp/gw.tgz
rm -rf /tmp/verify_gw && mkdir /tmp/verify_gw && tar -xzf /tmp/gw.tgz -C /tmp/verify_gw
cd /tmp/verify_gw/inc_someip_gateway-f8a196c3b16d5172d898394ab99b0ed81346d63d
patch -p1 --dry-run < <repo>/third_party/someipd-eventgroup-subscribe.patch
```

## Step 2 — pin the commit *and* apply the patch (MODULE.bazel)

Problem to know about: in bzlmod, a `git_override` **cannot** carry patches,
and a dependency can be overridden by only one directive. So the pin switches
from `git_override` to `archive_override`, which pins the very same commit
(GitHub tarball, integrity-checked) and applies our patch(es). Both mechanisms
pin the identical source code; only the fetch method changes, and the build
stays fully reproducible on any machine.

In the root `MODULE.bazel`:

```python
# Runtime gateway daemons used by the cruise-control deployment.
# archive_override (instead of git_override) so the local patch below stays in
# this repo — it makes someipd subscribe remote events with the eventgroups
# from the SOME/IP config (third_party/someipd-eventgroup-subscribe.patch).
archive_override(
    module_name = "score_someip_gateway",
    urls = ["https://github.com/eclipse-score/inc_someip_gateway/archive/f8a196c3b16d5172d898394ab99b0ed81346d63d.tar.gz"],
    integrity = "sha256-5mtEhG/v8+8uaAOnPFMAIHqd/RSt9n+OKx7+I+tjPaE=",
    strip_prefix = "inc_someip_gateway-f8a196c3b16d5172d898394ab99b0ed81346d63d",
    patches = ["//:third_party/someipd-eventgroup-subscribe.patch"],
    patch_strip = 1,
)
```

(`bazel_dep(name = "score_someip_gateway", version = "0.0.0")` — the line above
it — stays exactly as it is.) The `integrity` value above is the sha256 of that
commit's tarball; recompute it after any commit bump:

```bash
HEX=$(curl -fsSL <url> | sha256sum | cut -d' ' -f1)
python3 -c "import base64,binascii; print(base64.b64encode(binascii.unhexlify('$HEX')).decode())"
# → integrity = "sha256-<base64>"
```

Side effects of the override switch:

- `MODULE.bazel.lock` regenerates (the lock records `archive_override` instead
  of `git_override`); commit the updated lock together with the MODULE.bazel
  change so everyone resolves identically.
- `git_override` needs a `git` clone; `archive_override` fetches a single tar
  ball — on network-restricted machines the cache volume
  (`eclipse-s-core-bazel-cache`) serves it the same way as before.

## Step 3 — the config that makes the fix effective

With the patch in place, the subscription eventgroup now comes from the config,
so set it to the peer's value. Two deployment variants to be aware of in this
session's history: **(a)** the bridge branch currently landed changes `Z2S
event_group` to **event_id** (30500…30503) — which matches the json's
*delivered* per-event `eventgroup_ids: [30500…30503]`, so activating the batch
now changes absolutely nothing in the handshake (same group values, both
variants verified separately); **(b)** if the bridge is later **reverted to its
delivered** mapping (shared group 1), set the json's
`eventgroup_ids` for each 4660 event to `[1]` — then the delivered bridge
needs no modification at all:

**Variant (b) change** (`tests/integration/gateway_mw_someip_config.json`,
service 4660 `CruiseControlInput`): each of the four events changes from its
per-event group to the (delivered) bridge's shared group id:

```jsonc
   "event_name": "sim_clock_sts",   "event_id": 30500, "eventgroup_ids": [30500] → [1]
   "event_name": "ego_velocity_sts","event_id": 30501, "eventgroup_ids": [30501] → [1]
   "event_name": "ego_delta_speed_sts","event_id": 30502, "eventgroup_ids": [30502] → [1]
   "event_name": "vcu_cc_engage_sts","event_id": 30503, "eventgroup_ids": [30503] → [1]
```

And `deployment/xverse/docker_setup/vsomeip.json` needs **no change** — the
delivered file (only service 3000 declared) is sufficient: the master stub's
`is_offered_remote` filter was initially suspected of blocking the bridge's
provider registrations, but once the major version matches the Z2S path was
re-verified working with no 4660 entry at all (see `ZENOH_SOMEIP_BRIDGE_FIX.md`).
`CruiseControlInput.service_version_major` stays `0` (the bridge's offer
major); `CruiseControlOutput` (3000) needs no change — its `eventgroup_ids:
[1]` already matches the bridge, and with the patch this statement now also
becomes true for the *subscribe* direction, not only the offer direction.

## Step 4 — build and verify

Same flow as the delivered fix, no extra steps:

```bash
cd autoverse/vecu/s-core && source prepare.sh && ./make.sh
# or minimally in the devcontainer:
devcontainer exec bash -lc 'cd cc_s-core && bazel build \
  //tests/integration:cruise_control_someip_config \
  //tests/integration/gatewayd //tests/integration/someipd'
docker compose -f cc_s-core/deployment/xverse/docker_setup/docker-compose.yaml up -d
./scripts/ctl.sh start   # bridge repo — container bridge-e2e, delivered config
```

Verification fingerprint (score container logs, must contain all of; the
subscribed GROUP ID depends on which eventgroup_ids the json carries):

```
OFFER(0101):      [1234.0001:0.0] (true)                          # bridge offer, major 0
SUBSCRIBE(0100):  [1234.0001.<GROUP>:ffff:0]                      # major 0 ✓
SUBSCRIBE ACK(0101): [1234.0001.<GROUP>.ffff] …                    # re-dispatched ✓
```

`<GROUP>` = `0001` with the delivered bridge + `eventgroup_ids: [1]`
(variant (b), the actual fingerprint observed on 2026-10-02), or
`7724 … 7727` with per-event groups (variant (a) / delivered json).

and **no** `placeholder event` / `Didnt insert client` warnings. End-to-end
check: publish `vehicle/status/clock_status = 999.0` (plus velocity/engage) on
Zenoh → `/dev/shm/cruisecontrol_CruiseControlInput_4660` md5 must change and
`cruise_control_main` must log `Control status: timestamp=999000 … engage= …`,
then *"Cruise control engaged by input"*.

Mechanism validation already performed during investigation: a like-for-like
experiment with the stock vsomeip stack showed that a consumer subscribing
*group = event id* while the provider's events are in another group never
delivers (placeholder + rejection, exactly the live fingerprint), while
subscribing a group the provider declared delivers — i.e. this patch changes
the subscribe group to a value the provider's group actually matches.

## Why this is "more professional", and the trade-offs

- The bridge container remains a **delivered, audited artifact** — nothing to
  re-integrate when it gets upgraded.
- The deviation lives in the repo that is actively developed, expressed with
  bzlmod's sanctioned patch mechanism (already in use in this repo for
  vsomeip).
- **But**: it is still a deviation from unmodified upstream sources — which is
  why the recommended end-state is to upstream the fix:
  1. Open a PR against `eclipse-score/inc_someip_gateway` (the patch above,
     described as "implement the eventgroup TODO by reading `eventgroup_ids`,
     mirroring `Routing::SetupOfferings`"). The repo's own later commit
     `d5b300b` ("Fix Subscription Major Version Issue", not yet pinned here)
     shows upstream is actively iterating on this area, and our patch should be
     re-based on top of it when submitting.
  2. Once merged, delete the patch file and the `archive_override`, restore the
     plain `git_override` at the new commit, and delete the
     `eventgroup_ids: [1]` overrides if upstream picks the fallback semantics
     differently.

## Rollback

Restore `MODULE.bazel` to the plain `git_override` block (the committed state)
and the `eventgroup_ids` in `gateway_mw_someip_config.json` to the committed
values, then rebuild — the patch file itself can stay in `third_party/`; it
only takes effect while the `archive_override` references it. After rollback
the system is the bridge-side variant: the bridge's Z2S `event_group = event_id`
mapping is then REQUIRED (`ZENOH_SOMEIP_BRIDGE_FIX.md` describes that
variant), and subscriptions go back to group = event id (fingerprint
`.7724 …` groups).

## Risks / caveats

- Any future bump of the pinned commit must keep the patch applying (`patch -p1
  --dry-run` in CI, or just build — patch failures are loud at build time, so a
  stale patch fails fast, silently breaking nothing).
- The subscription logic is per-event; if a future S-Core service needs one
  event in two eventgroups, configure both in the json — the patch already
  subscribes every configured group.
- This doc and the batch (`third_party/someipd-eventgroup-subscribe.patch`)
  describe the variant **not currently deployed** — `MODULE.bazel` stays at the
  plain `git_override` in the committed state; the deployed, verified state is
  the bridge-side `event_group` change documented in
  `ZENOH_SOMEIP_BRIDGE_FIX.md`. To activate: apply the Step-2
  `archive_override` → rebuild → same fingerprint verification.
- **2026-10-02 follow-up:** the batch WAS activated and verified end-to-end as
  a local, uncommitted experiment: bridge mapping.json textually reverted to
  the delivered eventgroups, json `eventgroup_ids` → `[1]` (variant (b)),
  `MODULE.bazel` switched to the `archive_override`, full `./make.sh` rebuild
  — handshake `SUBSCRIBE(0100): [1234.0001.0001:ffff:0]` (group 1 read from
  the config by the patched someipd, major 0), no placeholder warnings, 999-test
  delivered (shm md5 change, `engage= 1`, *Cruise control engaged by input*).
  Both variants are proven; keep only one per deployment.
- Compatibility note: with the bridge branch's Z2S `event_group = event_id`,
  activating the patch yields the **identical** subscribe groups (the json's
  delivered `eventgroup_ids` are the per-event ids), so the batch is
  e2e-neutral today and only becomes behaviorally relevant if the bridge
  reverts to the delivered shared group 1 (Step 3, variant (b)).