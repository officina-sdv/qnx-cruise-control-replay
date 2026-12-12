# Zenoh-SOME/IP Gateway Architecture Documentation

## Overview

The Zenoh-SOME/IP Gateway is a **bidirectional protocol bridge** that enables seamless communication between Zenoh (pub/sub messaging) and SOME/IP (automotive middleware). All components are **configuration-driven** through a single `mapping.json` file, supporting **any combination** of SOME/IP parameters (service_id, instance_id, event_group, event_id).

---

## Architecture Diagram

```
┌────────────────────────────────────────────────────────────────────────┐
│                         Zenoh Network (Pub/Sub)                        │
│                                                                        │
│  ┌───────────────┐                                    ┌──────────────┐ │
│  │  zenoh_pub    │ ──────────────────────────────────▶│  zenoh_sub  │  |
│  │               │   vehicle/status/velocity_status   │              │ │
│  │ (Publisher)   │   vehicle/status/braking_status    │ (Subscriber) │ │
│  │               │   vehicle/status/clock_status      │              │ │
│  └───────────────┘                                    └──────────────┘ │
│                                                                        │
│                                                                        │
│                                                                        │
└─────────▲──────────────────────────────────────────────────────────────┘
          │                                                    
          │                                                    
          │   Publishes & Receives                             
          │                                                    
┌─────────|──────────────────────────────────────────────────────────────┐
│         │                  Gateway (Bridge)                            │
│         ▼                                                              │
│  ┌──────────────┐          ┌────────┐       ┌──────────────┐           │
│  │ Zenoh Bridge │◀───────▶│ Router │◀────▶│ SOME/IP      │           │
│  │              │          │ (Queue)│       │ Bridge       │           │
│  └──────────────┘          └────────┘       └──────────────┘           │
│                                                  ▲                     │
│                                                  │                     | 
│                                                  │                     |
│                                                  │                     │
└──────────────────────────────────────────────────|─────────────────────┘
                                                   │ Provides & Consumes Services
┌──────────────────────────────────────────────────▼────────────────────┐
│                         SOME/IP Network                               │
│                                                                       │
│                                                                       │
│  ┌─────────────────────────────────────────────────────────────┐      │
│  │              someip_test_service                            │      │
│  │                                                             │      │
│  │  Z2S Direction (Consumer):                                  │      │
│  │  ┌────────────────────────────────────────────────┐         │      │
│  │  │ Subscribes to Gateway's Services:              │         │      │
│  │  │ • 4660/1 event 30580 ← velocity_status         │         │      │
│  │  │ • 4662/2 event 30582 ← braking_status          │         │      │
│  │  │ • 4664/4 event 30584 ← clock_status            │         │      │
│  │  └────────────────────────────────────────────────┘         │      │
│  │                                                             │      │
│  │  S2Z Direction (Provider):                                  │      │
│  │  ┌────────────────────────────────────────────────┐         │      │
│  │  │ Offers Services & Publishes Events:            │         │      │
│  │  │ • 4661/1 event 30581 → temperature/t1          │         │      │
│  │  │ • 4663/3 event 30583 → temperature/t2          │         │      │
│  │  │ • 4665/5 event 30585 → temperature/t3          │         │      │
│  │  └────────────────────────────────────────────────┘         │      │
│  └─────────────────────────────────────────────────────────────┘      │
│                                                                       │
└───────────────────────────────────────────────────────────────────────┘
```

---

## Data Flow Diagrams

### Z2S Flow (Zenoh → SOME/IP)

```
┌──────────────┐
│  zenoh_pub   │
│              │
│ Publishes:   │
│ velocity:42  │
└──────┬───────┘
       │
       │ ① Zenoh Pub/Sub
       ▼
┌──────────────────────────────────────┐
│  Gateway (Zenoh Bridge)              │
│                                      │
│  • Subscribes to Zenoh keys          │
│  • Receives: "velocity_status:42"    │
│  • Enqueues Z2SMessage               │
└──────┬───────────────────────────────┘
       │
       │ ② Internal Queue
       ▼
┌──────────────────────────────────────┐
│  Gateway (Router)                    │
│                                      │
│  • Dequeues message                  │
│  • Routes to SOME/IP Bridge          │
└──────┬───────────────────────────────┘
       │
       │ ③ Forward to SOME/IP
       ▼
┌──────────────────────────────────────┐
│  Gateway (SOME/IP Bridge)            │
│                                      │
│  • Acts as SERVICE PROVIDER          │
│  • Offers service 4660/1             │
│  • Notifies event 30580              │
│  • Payload: "velocity_status:42"     │
└──────┬───────────────────────────────┘
       │
       │ ④ SOME/IP Event Notification
       ▼
┌──────────────────────────────────────┐
│  someip_test_service                 │
│                                      │
│  • Acts as CONSUMER                  │
│  • Subscribed to service 4660/1      │
│  • Receives event 30580              │
│  • Displays: "velocity_status:42"    │
└──────────────────────────────────────┘
```

### S2Z Flow (SOME/IP → Zenoh)

```
┌──────────────────────────────────────┐
│  someip_test_service                 │
│                                      │
│  • Acts as SERVICE PROVIDER          │
│  • Offers service 4661/1             │
│  • Notifies event 30581              │
│  • Payload: "t1:27"                  │
└──────┬───────────────────────────────┘
       │
       │ ① SOME/IP Event Notification
       ▼
┌──────────────────────────────────────┐
│  Gateway (SOME/IP Bridge)            │
│                                      │
│  • Acts as CONSUMER                  │
│  • Subscribed to service 4661/1      │
│  • Receives event 30581              │
│  • Enqueues S2ZMessage               │
└──────┬───────────────────────────────┘
       │
       │ ② Internal Queue
       ▼
┌──────────────────────────────────────┐
│  Gateway (Router)                    │
│                                      │
│  • Dequeues message                  │
│  • Routes to Zenoh Bridge            │
└──────┬───────────────────────────────┘
       │
       │ ③ Forward to Zenoh
       ▼
┌──────────────────────────────────────┐
│  Gateway (Zenoh Bridge)              │
│                                      │
│  • Publishes to Zenoh                │
│  • Key: "vehicle/temperature/t1"     │
│  • Payload: "t1:27"                  │
└──────┬───────────────────────────────┘
       │
       │ ④ Zenoh Pub/Sub
       ▼
┌──────────────┐
│  zenoh_sub   │
│              │
│ Receives:    │
│ t1:27        │
└──────────────┘
```

---

## Configuration-Driven Architecture

### Single Source of Truth: `mapping.json`

All applications read from the **same configuration file**, ensuring consistency across the system:

```json
{
  "zenoh_to_someip": [
    {
      "zenoh_key": "vehicle/status/velocity_status",
      "service_id": 4660,
      "instance_id": 1,
      "event_group": 1,
      "event_id": 30580
    }
  ],
  "someip_to_zenoh": [
    {
      "service_id": 4661,
      "instance_id": 1,
      "event_group": 1,
      "event_id": 30581,
      "zenoh_key": "vehicle/temperature/t1"
    }
  ]
}
```

### Configuration Flow

```
┌─────────────────────┐
│   mapping.json      │
│                     │
│ • zenoh_to_someip   │
│ • someip_to_zenoh   │
└──────────┬──────────┘
           │
           │ Loaded at startup
           │
     ┌─────┴─────┬─────────┬──────────────┐
     │           │         │              │
     ▼           ▼         ▼              ▼
┌─────────┐ ┌─────────┐ ┌──────┐ ┌──────────────┐
│ Gateway │ │zenoh_pub│ │zenoh_│ │someip_test_  │
│         │ │         │ │ sub  │ │   service    │
└─────────┘ └─────────┘ └──────┘ └──────────────┘

All apps dynamically configure based on mapping.json
```

---

## SOME/IP Parameter Flexibility

### Supported Parameter Combinations

The system supports **ANY combination** of SOME/IP parameters:

| Parameter      | Type     | Range           | Purpose                          |
|----------------|----------|-----------------|----------------------------------|
| `service_id`   | uint16_t | 0x0000-0xFFFF   | Identifies the service           |
| `instance_id`  | uint16_t | 0x0000-0xFFFF   | Identifies service instance      |
| `event_group`  | uint16_t | 0x0000-0xFFFF   | Groups related events            |
| `event_id`     | uint16_t | 0x0000-0xFFFF   | Identifies specific event/method |

### Example Configurations

#### Configuration 1: Same Service, Different Events
```json
{
  "zenoh_to_someip": [
    {"service_id": 4660, "instance_id": 1, "event_group": 1, "event_id": 30580},
    {"service_id": 4660, "instance_id": 1, "event_group": 1, "event_id": 30582},
    {"service_id": 4660, "instance_id": 1, "event_group": 1, "event_id": 30584}
  ]
}
```
✅ **Works!** Multiple events on same service/instance/eventgroup

#### Configuration 2: Different Services
```json
{
  "zenoh_to_someip": [
    {"service_id": 4660, "instance_id": 1, "event_group": 1, "event_id": 30580},
    {"service_id": 4662, "instance_id": 2, "event_group": 2, "event_id": 30582},
    {"service_id": 4664, "instance_id": 4, "event_group": 4, "event_id": 30584}
  ]
}
```
✅ **Works!** Completely different service/instance/eventgroup combinations

#### Configuration 3: Same Service, Different Instances
```json
{
  "zenoh_to_someip": [
    {"service_id": 4660, "instance_id": 1, "event_group": 1, "event_id": 30580},
    {"service_id": 4660, "instance_id": 2, "event_group": 1, "event_id": 30580},
    {"service_id": 4660, "instance_id": 3, "event_group": 1, "event_id": 30580}
  ]
}
```
✅ **Works!** Same service with multiple instances

---

## Component Roles & Responsibilities

### Gateway (Bridge Application)

**Role:** Bidirectional protocol translator

**Z2S Direction (Zenoh → SOME/IP):**
- Acts as **SOME/IP Service Provider**
- Subscribes to Zenoh keys
- Offers SOME/IP services
- Publishes SOME/IP events

**S2Z Direction (SOME/IP → Zenoh):**
- Acts as **SOME/IP Consumer**
- Subscribes to SOME/IP events
- Publishes to Zenoh keys

**Configuration:**
- Reads both `zenoh_to_someip` and `someip_to_zenoh` routes
- Dynamically creates subscriptions and offerings

### zenoh_pub (Test Tool)

**Role:** Zenoh data publisher

**Behavior:**
- Reads `zenoh_to_someip` routes from mapping.json
- Creates publisher threads for each Zenoh key
- Publishes test data with incrementing counters
- Supports custom config path via CLI

**Example:**
```bash
./zenoh_pub                           # Uses ../config/mapping.json
./zenoh_pub /path/to/custom/mapping.json
```

### zenoh_sub (Test Tool)

**Role:** Zenoh data subscriber

**Behavior:**
- Reads `someip_to_zenoh` routes from mapping.json
- Subscribes to all configured Zenoh keys
- Displays received messages with hex dump
- Supports custom config path via CLI

**Example:**
```bash
./zenoh_sub                           # Uses ../config/mapping.json
./zenoh_sub /path/to/custom/mapping.json
```

### someip_test_service (Test Tool)

**Role:** SOME/IP service provider and consumer

**Z2S Direction (Consumer):**
- Reads `zenoh_to_someip` routes
- Requests and subscribes to gateway's services
- Receives events from gateway
- Displays received data

**S2Z Direction (Provider):**
- Reads `someip_to_zenoh` routes
- Offers SOME/IP services
- Publishes events with test data
- Creates notifier threads for each event

**Example:**
```bash
./someip_test_service                 # Uses ../config/mapping.json
./someip_test_service /path/to/custom/mapping.json
```

---

## Key Architectural Insights

### 1. Gateway as Protocol Translator

The gateway is **not a passive forwarder** - it actively participates in both protocols:

```
Zenoh Side:          Gateway:              SOME/IP Side:
┌──────────┐        ┌─────────┐           ┌──────────────┐
│Publisher │───────▶│Consumer │           │              │
└──────────┘        │Provider │──────────▶│Consumer      │
                    └─────────┘           └──────────────┘
                         │
                         │
┌──────────┐        ┌─────────┐           ┌──────────────┐
│Subscriber│◀───────│Publisher│           │              │
└──────────┘        │Consumer │◀──────────│Provider      │
                    └─────────┘           └──────────────┘
```

### 2. Service Ownership

**Z2S (Zenoh → SOME/IP):**
- Gateway **owns** the external data
- Gateway is the **authoritative source** for SOME/IP consumers
- someip_test_service is just a **consumer** of this external data

**S2Z (SOME/IP → Zenoh):**
- someip_test_service **owns** the internal data
- someip_test_service is the **authoritative source**
- Gateway is just a **consumer** forwarding to Zenoh

### 3. No Service ID Conflicts

Each direction uses **different service IDs**:

```
Z2S Services (Gateway provides):
• 4660, 4662, 4664

S2Z Services (someip_test_service provides):
• 4661, 4663, 4665

No overlap = No conflicts ✅
```

---

## Configuration Best Practices

### 1. Service ID Separation

**⚠️ CRITICAL**

**You MUST use different service IDs (or at minimum different instance IDs) for Z2S and S2Z directions.**

Using the same service_id for both directions causes conflicts because:
- Gateway acts as PROVIDER for Z2S services
- Gateway acts as CONSUMER for S2Z services
- SOME/IP does not allow the same application to be both provider and consumer of the same service

**Recommended ranges:**
- Z2S services: 4660-4669
- S2Z services: 4670-4679

```json
{
  "zenoh_to_someip": [
    {"service_id": 4660, ...},  // Range: 4660-4669
    {"service_id": 4661, ...}
  ],
  "someip_to_zenoh": [
    {"service_id": 4670, ...},  // Range: 4670-4679
    {"service_id": 4671, ...}
  ]
}
```

**⚠️ NOTE ⚠️**: In this first version we can simplify and only use two different service_ids, being one for all the zenoh_to_someip routes and other for someip_to_zenoh routes, for instance:

```
Service 4660 (Z2S):
├── Gateway (provider) ✅
└── someip_test_service (consumer) ✅

Service 4661 (S2Z):
├── someip_test_service (provider) ✅
└── Gateway (consumer) ✅
```

### 2. Zenoh Key Naming

**Recommended:** Use hierarchical, descriptive names

```
vehicle/domain/subsystem/specific
```

**Examples:**
```
vehicle/status/velocity_status
vehicle/sensors/temperature/cabin
vehicle/powertrain/rpm
vehicle/chassis/suspension/height
```

### 3. Event ID Organization

**Recommended:** Group related events

```json
{
  "service_id": 4660,
  "instance_id": 1,
  "event_group": 1,
  "event_id": 30580  // Base ID
}
```

Related events: 30580, 30581, 30582, etc.

---

## Testing & Validation

### Complete System Test

**Terminal 1: Start Gateway**
```bash
cd build
./gateway
```

**Terminal 2: Start SOME/IP Service**
```bash
cd build
./someip_test_service
```

**Terminal 3: Start Zenoh Publisher**
```bash
cd build
./zenoh_pub
```

**Terminal 4: Start Zenoh Subscriber**
```bash
cd build
./zenoh_sub
```

### Expected Behavior

**Z2S Flow:**
```
zenoh_pub → Gateway → someip_test_service
[zpub] → vehicle/status/velocity_status: velocity_status:42
[Gateway] Notified event 0x7774 on service 0x1234.0x1
[svc] ← Received event 0x7774 (from Zenoh: vehicle/status/velocity_status)
[svc]   Data: 'velocity_status:42'
```

**S2Z Flow:**
```
someip_test_service → Gateway → zenoh_sub
[svc] → Notifying event 0x7775 with: 't1:27'
[Gateway] Received event 0x7775 with 4 bytes: 't1:27' → vehicle/temperature/t1
[zsub] ← vehicle/temperature/t1 (event 0x7775)
[zsub]   Message: t1:27
```

---

## Troubleshooting

### Issue: "Service not available"

**Cause:** Service ID conflict or missing service offering

**Solution:** Ensure:
- Gateway offers Z2S services (4660, 4662, 4664)
- someip_test_service offers S2Z services (4661, 4663, 4665)
- someip_test_service does NOT offer Z2S services

### Issue: Messages stop after initial burst

**Cause:** Service deregistration due to conflicts

**Solution:** Check for duplicate service offerings in logs

### Issue: No messages received on Zenoh

**Cause:** Zenoh key mismatch or attachment filtering

**Solution:** Verify:
- Zenoh keys match in mapping.json
- Gateway sets `origin:gateway` attachment
- Subscribers don't filter gateway messages

---

## Summary

The Zenoh-SOME/IP Gateway provides:

✅ **Bidirectional** protocol translation  
✅ **Configuration-driven** architecture  
✅ **Flexible** SOME/IP parameter support  
✅ **Scalable** to any number of routes  
✅ **Maintainable** through single config file  
✅ **Testable** with included test tools  

All components work together seamlessly through the `mapping.json` configuration, supporting any valid combination of SOME/IP parameters (service_id, instance_id, event_group, event_id).