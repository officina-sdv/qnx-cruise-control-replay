# Recording, capture and comparison formats

**Status:** version 1, accepted 2026-12-06 by the people responsible for the simulation side and for the target side. A change needs both of them and makes a new version.

A cruise-control component runs twice with the same inputs: once as the **reference** and once as the **candidate**. In the project these formats were written for, the reference runs on Linux and the candidate on QNX. The formats do not depend on that: every capture says where it ran. Three files connect the parts.

| File | Written by | Read by | Content |
|---|---|---|---|
| **Input recording** | Recorder, on the simulation side | Replayer, result view, and the comparator when it is given | The four input signals of one simulation run |
| **Output capture** | Capture tool | Comparator, result view | The three output signals of one component run, with the build and the target |
| **Comparison result** | Comparator | Result view, and whoever keeps the evidence | The verdict, with the files, revisions and criteria it rests on |

A **result view** is any page or tool that shows a run to a person.

The outputs are captured for comparison only. They never drive the vehicle.

Every number in the [samples](samples/README.md), and every zero in the criteria example of [5.2](#52-criteria), only shows the form. None is a proposed criterion or a result of a real run. This document sets no limit: every limit is an input.

## 1. Terms

| Term | Meaning |
|---|---|
| Signal | One named stream of values, for example `vehicle_speed` |
| Sample | One value of one signal at one time |
| Simulation run | One execution of the simulation. It produces one input recording |
| Component run | One execution of the component, from its start. It produces one output capture |
| Timeline | The time axis of an input recording, in nanoseconds from time zero |
| Time zero | In a simulation run: the moment the recorder started. In a replay: a moment the replayer chooses once the component is ready. Every `t_ns` in every file counts from time zero |
| Live | The component received its inputs straight from the simulation, in the simulation run that was recorded. The component run is then part of that simulation run and carries its identifier |
| Replay | The component received its inputs from a replayer that read an input recording. The component run is a run of its own |
| Bus | The place where the simulation publishes the inputs and where consumers read the outputs. Values travel there as text |
| Transport | Everything between the bus and the component |
| Binding | What a deployment provides to connect the tools to its bus ([section 8](#8-binding-to-a-bus)) |

**Where the data is taken.** The input recording holds what the simulation side published on the bus, before the transport. The output capture holds what arrives on the bus from the component, after the transport. Whatever the transport does (unit conversion, filtering, repetition) happens again in every run and is not in the files. The reference run and the candidate run use the same binding and the same transport parts.

## 2. Rules common to the input recording and the output capture

These two files are JSON Lines files with the extension `.jsonl`.

1. The file is UTF-8 text without a byte order mark.
2. Every line ends with one line feed (`\n`), the last line too. There is no carriage return and no empty line.
3. Each line is one JSON object ([RFC 8259](https://www.rfc-editor.org/rfc/rfc8259)) and nothing else: no blank space before or after it. Member names are unique in every object, also in the objects inside it.
4. The first line is the **header**, the last line is the **end record**, and every line between them is a **sample**. The member `type` says which: `"header"`, `"sample"` or `"end"`.
5. An object has exactly the members this document defines for it, each with its type. The type of a member includes what its table says about its value: a fixed text, a list of allowed texts, "at least one". An unknown member, a missing member or a member of the wrong type makes the file invalid. The exceptions are named where they apply: optional members, and the objects whose member names are free.
6. An **integer** is a JSON number written without sign, fraction or exponent, from 0 to 9007199254740991.
7. A **number** is a JSON number that is finite when read as a 64-bit float. `1e999` is not allowed. A tool that writes a number it received writes a text that reads back as the same 64-bit float.
8. `t_ns` is an integer: nanoseconds on the timeline. In file order `t_ns` never decreases. Samples with equal `t_ns` keep their file order.
9. `seq` is an integer counted for each signal on its own. The first sample of a signal has `seq` 0 and each later sample of that signal has the previous `seq` plus 1.
10. A **run identifier** is a string of 1 to 64 characters from `A-Z`, `a-z`, `0-9`, `.`, `_` and `-`. Whoever starts a run gives it an identifier that was not used before.
11. A **checksum** is the SHA-256 of all bytes of a file, written as 64 lowercase hexadecimal characters.
12. A **UTC time** is a string `YYYY-MM-DDThh:mm:ssZ` that names a real date and time. It is information for people. No tool uses it to order or align data.
13. A **text** is a non-empty string.
14. A file need not be written while the run goes on. A tool may keep the samples and write the file after the run has ended.

A file that breaks a rule of this document is **invalid**. A tool that reads an invalid file stops, names the rule and the line, and uses nothing from the file.

## 3. Input recording

### 3.1 Signals

| Signal | Meaning | Type | Unit | Range | Published |
|---|---|---|---|---|---|
| `sim_time` | Simulation clock: time elapsed in the simulation | number | s | ≥ 0. Never lower than the previous `sim_time` sample | With every simulation step |
| `vehicle_speed` | Speed of the vehicle | number | km/h | ≥ 0 | With every simulation step, unless the signal is lost |
| `speed_adjustment` | Change of the set speed that the driver asks for. Positive is faster | number | km/h | Any number | When the driver asks |
| `cruise_engaged` | Cruise control is engaged on the vehicle side | boolean | — | `true` or `false` | When the state changes or is confirmed |

`t_ns` of a sample is the time at which the recorder received the value. The recorder writes every value it receives, in the order received. It removes no repeats and adds nothing.

### 3.2 Header

| Member | Type | Meaning |
|---|---|---|
| `type` | string | `"header"` |
| `format` | string | `"input-recording"` |
| `version` | integer | `1` |
| `run_id` | run identifier | The simulation run that produced the recording |
| `started_utc` | UTC time | When the recorder started |
| `synthetic` | boolean | `true` when the file was written by hand or generated. `false` only when it was recorded from a real simulation run |
| `recorder` | object | `name` (text) and `version` (text) of the tool that wrote the file |
| `revisions` | object | The exact revision of each simulation-side part. Member names are free; each value is a text. At least one member |
| `settings` | object | The settings somebody needs to repeat the run. Member names are free; each value is a text. May be empty |
| `initial_cruise_engaged` | boolean | State of cruise control at time zero. Must be `false`: a recording starts while cruise control is not engaged |
| `signal_loss` | array | The declared interruptions ([3.5](#35-signal-loss)). May be empty |
| `notes` | string | Optional. For people; tools ignore it |

### 3.3 Sample

| Member | Type | Meaning |
|---|---|---|
| `type` | string | `"sample"` |
| `t_ns` | integer | Time the recorder received the value |
| `signal` | string | One of the four names in [3.1](#31-signals) |
| `seq` | integer | Counter of this signal |
| `value` | number or boolean | The value, with the type of its signal |

### 3.4 End record

| Member | Type | Meaning |
|---|---|---|
| `type` | string | `"end"` |
| `complete` | boolean | `true` when the recorder stopped normally and wrote every value it received |
| `reason` | text | Present exactly when `complete` is `false`: why |
| `end_ns` | integer | Time the recorder stopped. Not lower than the last `t_ns` |
| `counts` | object | Exactly one integer member for each of the four signals: the number of its samples in the file. A signal without samples has 0 |

Nothing after `end_ns` is replayed or compared. Whoever makes a recording keeps the recorder running until the outputs that matter have appeared.

### 3.5 Signal loss

A signal that stops on purpose is a fault to show, not missing data. The person who makes the recording declares it in `signal_loss`. Each entry is an object with exactly these members:

| Member | Type | Meaning |
|---|---|---|
| `signal` | string | One of the four names |
| `from_ns` | integer | Start of the interruption |
| `to_ns` | integer or `null` | End of the interruption. `null` means that the signal does not come back in this recording |

With a `to_ns`, the interruption covers every time `t` with `from_ns ≤ t < to_ns`. With `null` it covers every `t ≥ from_ns`.

### 3.6 When an input recording is valid

| Rule | Text |
|---|---|
| IR-1 | The file follows rules 1 to 3 of [section 2](#2-rules-common-to-the-input-recording-and-the-output-capture) |
| IR-2 | The first line is a header with `format` `"input-recording"` and `version` 1. No other line is a header |
| IR-3 | The last line is an end record. No other line is an end record. Every other line is a sample |
| IR-4 | Every object has exactly its members, each with its type as rule 5 of section 2 defines it |
| IR-5 | `t_ns` never decreases, and `end_ns` is not lower than the last `t_ns` |
| IR-6 | For each signal, `seq` starts at 0 and rises by 1 |
| IR-7 | `counts` equals the number of samples of each signal |
| IR-8 | Every value is in the range of its signal, and `sim_time` never decreases |
| IR-9 | `complete` is `true` |
| IR-10 | `initial_cruise_engaged` is `false` |
| IR-11 | Every `signal_loss` entry has exactly its members. `from_ns ≤ end_ns`, and when `to_ns` is not `null`, `from_ns ≤ to_ns ≤ end_ns`. The entries of one signal are in time order and do not overlap; after an entry with `to_ns` `null` there is no further entry of that signal. No sample of the signal lies inside an entry |
| IR-12 | There is at least one `sim_time` sample and at least one `vehicle_speed` sample |

What a recorder does with a value it should not get:

| Value received | The recorder |
|---|---|
| Text that is not well formed for the type of its signal ([4.3](#43-sample)), or a number that is not finite | Stops and writes the end record with `complete` `false` and the reason. The file is invalid by IR-9 |
| A well-formed value outside the range of its signal, for example a negative speed | Writes it as it came. The file is invalid by IR-8 and shows what happened |

An invalid recording is kept as a record of the attempt. It is never replayed.

### 3.7 How a replayer uses an input recording

| Rule | Text |
|---|---|
| RP-1 | Check the recording against [3.6](#36-when-an-input-recording-is-valid) first. Refuse an invalid recording and name the rule. A refused replay publishes nothing and writes no output capture |
| RP-2 | Before time zero the component is freshly started and its inputs are connected. Nothing is published before time zero. The time from the start of the component to time zero is written in the capture header ([4.2](#42-header)) |
| RP-3 | Publish the value of each sample at time zero plus its `t_ns`, in file order. Never publish a sample early. The **lateness** of a sample is the time from that moment to the moment just before the replayer calls the bus to publish it, read on the replayer's monotonic clock |
| RP-4 | Publish nothing else: no value where the recording has no sample, nothing inside a declared signal loss, no repeats to keep a signal alive |
| RP-5 | The replay is open loop. The inputs are replayed as recorded and do not react to the outputs of the component |
| RP-6 | Report in the output capture how many samples were published and the largest lateness ([4.4](#44-end-record)). If a sample cannot be published, stop publishing; the capture then ends with `complete` `false` |

## 4. Output capture

### 4.1 Signals

| Signal | Meaning | Type | Unit |
|---|---|---|---|
| `target_speed` | The speed the component is holding | number | km/h |
| `acceleration_request` | The acceleration the component asks for, in the unit the component declares. Negative is braking | number | m/s² |
| `cancel` | The component asks to leave cruise control | boolean | — |

A capture is an observation. It has no value ranges: a strange value is written as it arrived, so that the comparison can show it. The component may be silent on a signal, for example while cruise control is not engaged. Silence is written as no samples.

### 4.2 Header

| Member | Type | Meaning |
|---|---|---|
| `type` | string | `"header"` |
| `format` | string | `"output-capture"` |
| `version` | integer | `1` |
| `run_id` | run identifier | The component run that was captured |
| `started_utc` | UTC time | When the capture started |
| `synthetic` | boolean | `true` when the file was written by hand or generated. `false` only when it was captured from a running component |
| `role` | string | `"reference"` or `"candidate"` |
| `source` | string | `"live"` or `"replay"`: how the component received its inputs |
| `input_recording` | object | The inputs of this run, copied from the input recording: `run_id`, `sha256` (checksum of the recording file), `end_ns`, `samples` (integer, the number of sample lines in the recording) and `synthetic` (boolean) |
| `started_before_zero_ns` | integer or `null` | The time from the start of the component to time zero. The capture tool computes it from the moment the component started, which it is given or observes. `null` when the tool does not know that moment |
| `capture_tool` | object | `name` (text) and `version` (text) |
| `build` | object | What was run ([4.5](#45-build-configuration-and-target)) |
| `configuration` | object | The run-time settings of the component that change its behaviour. Member names are free; each value is a text. May be empty |
| `target` | object | Where it ran ([4.5](#45-build-configuration-and-target)) |
| `notes` | string | Optional. For people; tools ignore it |

In a live capture, `run_id` equals `input_recording.run_id`. In a replay capture the two differ.

### 4.3 Sample

| Member | Type | Meaning |
|---|---|---|
| `type` | string | `"sample"` |
| `t_ns` | integer | Time the capture tool received the value |
| `signal` | string | One of the three names in [4.1](#41-signals) |
| `seq` | integer | Counter of this signal |
| `value` | number, boolean or `null` | The value, with the type of its signal. `null` when the text that arrived was malformed |
| `raw` | string | Present exactly when `value` is `null`: the text as it arrived |

**Well-formed text.** A tool that reads a value from the bus first removes the characters space, tab, carriage return and line feed from both ends of the text. What is left is well formed for a number when it is a JSON number and that number is finite. It is well formed for a boolean when it is exactly `true` or `false`. Any other text is malformed, for example `nan`, `inf`, `True` or an empty text.

`raw` holds the text as it arrived, before anything was removed. Bytes that are not UTF-8 are replaced by U+FFFD. `raw` is for people; no tool compares it.

### 4.4 End record

| Member | Type | Meaning |
|---|---|---|
| `type` | string | `"end"` |
| `complete` | boolean | `true` when the capture ran normally from time zero to `end_ns` and, in a replay, every input sample was published |
| `reason` | text | Present exactly when `complete` is `false`: why |
| `end_ns` | integer | Time the capture stopped. Not lower than the last `t_ns` |
| `counts` | object | Exactly one integer member for each of the three signals: the number of its samples in the file |
| `before_zero` | object | Exactly one integer member for each of the three signals: the number of values received before time zero. They are not in the file (CP-3) |
| `replay` | object | Present exactly when `source` is `"replay"`: `samples_published` (integer) and `max_lateness_ns` (integer, the largest lateness of a published sample, as RP-3 defines it) |

### 4.5 Build, configuration and target

`build`:

| Member | Type | Meaning |
|---|---|---|
| `component` | text | Name of the component |
| `source_revision` | text | Exact revision of its source, for example a full commit hash |
| `patches` | array | Checksum of each patch applied to that source before building, in the order applied. May be empty |
| `toolchain` | text | Compiler or development kit, with its version |
| `binaries` | array | One object for each executable that ran: `name` (text) and `sha256` (checksum of the file that was put on the target). At least one |

`target`:

| Member | Type | Meaning |
|---|---|---|
| `os` | string | `"linux"` or `"qnx"` |
| `os_version` | text | Version of the operating system |
| `arch` | string | `"x86_64"` or `"aarch64"` |
| `kind` | string | `"board"` (real hardware), `"emulator"` or `"host"` (a computer or a container on it) |
| `machine` | text | Which one, for example the board model or the emulator and its version |

**Where these values come from.** The capture tool measures `t_ns`, the values, the counts, the replay report and `started_before_zero_ns`. It copies `input_recording` from the recording. Everything else in the header (`run_id`, `role`, `source`, `synthetic`, `build`, `configuration`, `target`) is given to the tool by whoever starts the run, and the tool writes it unchanged. The formats carry these statements; they do not prove them.

### 4.6 When an output capture is valid

| Rule | Text |
|---|---|
| OC-1 | The file follows rules 1 to 3 of [section 2](#2-rules-common-to-the-input-recording-and-the-output-capture) |
| OC-2 | The first line is a header with `format` `"output-capture"` and `version` 1. No other line is a header |
| OC-3 | The last line is an end record. No other line is an end record. Every other line is a sample |
| OC-4 | Every object has exactly its members, each with its type as rule 5 of section 2 defines it. `raw` is present exactly when `value` is `null` |
| OC-5 | `t_ns` never decreases, and `end_ns` is not lower than the last `t_ns` |
| OC-6 | For each signal, `seq` starts at 0 and rises by 1 |
| OC-7 | `counts` equals the number of samples of each signal |
| OC-8 | `complete` is `true` |
| OC-9 | `end_ns` is not lower than `input_recording.end_ns`: the capture covers the whole input recording |
| OC-10 | `replay` is present exactly when `source` is `"replay"`, and then `samples_published` equals `input_recording.samples` |
| OC-11 | When `source` is `"live"`, `run_id` equals `input_recording.run_id`. When it is `"replay"`, they differ |

### 4.7 How a capture is made

| Rule | Text |
|---|---|
| CP-1 | **Replay.** The replayer and the capture tool are one program, or share one monotonic clock. Time zero is the replay's time zero |
| CP-2 | **Live.** The program that records the inputs also captures the outputs, with one monotonic clock; time zero is the moment it started. It writes the capture after it has closed the recording, because the header copies the recording's checksum. The component was started before time zero, and cruise control is not engaged at time zero |
| CP-3 | In a replay the capture tool is receiving before time zero. A value received before time zero is not written as a sample; it is counted in `before_zero`. In a live run nothing is received before time zero, because time zero is the moment the program starts, and `before_zero` is 0 for each signal. From time zero on, every value received on the three signals is written, in the order received. Remove no repeats and add nothing |
| CP-4 | The capture stops at or after the end of the input recording (`input_recording.end_ns`). How long after is free: nothing after that end is compared ([5.3](#53-how-two-captures-are-compared), C-6) |
| CP-5 | The capture tool only reads the outputs. It publishes nothing on the outputs. During a replay nothing uses the outputs to control a vehicle |
| CP-6 | If the capture is interrupted, write the end record with `complete` `false` and the reason. A file without an end record is also invalid |

## 5. Comparison

### 5.1 What the comparator receives

1. The reference capture.
2. The candidate capture.
3. The criteria ([5.2](#52-criteria)).
4. Optionally, the input recording that both captures name.

### 5.2 Criteria

The criteria are an input: one JSON object. The comparator has no built-in values. Version 1 can express this form (the zeros stand for values that somebody must choose):

```json
{
  "signals": {
    "target_speed":         {"max_time_shift_ns": 0, "max_abs_difference": 0.0, "require_samples": true},
    "acceleration_request": {"max_time_shift_ns": 0, "max_abs_difference": 0.0, "require_samples": true},
    "cancel":               {"max_time_shift_ns": 0, "require_samples": false}
  },
  "max_replay_lateness_ns": 0
}
```

| Member | Type | Meaning |
|---|---|---|
| `signals` | object | Exactly one member for each of the three output signals |
| `max_time_shift_ns` | integer | How far apart in time two matching samples may be |
| `max_abs_difference` | number, ≥ 0 | How far apart in value two matching samples may be. `target_speed` and `acceleration_request` must have it; `cancel` must not |
| `require_samples` | boolean | `true`: the comparison is only valid if the reference has samples of this signal to compare. `false` does not switch the signal off: when a capture has samples of the signal and none could be compared, step C-8 (c) still answers `invalid` |
| `max_replay_lateness_ns` | integer | Optional. The largest lateness a replay may report |

Rule 5 of section 2 applies: every member above is required except `max_replay_lateness_ns`, and no other member is allowed.

### 5.3 How two captures are compared

The comparator works through these steps in order. A step that answers `invalid` ends the comparison.

| Step | Text |
|---|---|
| C-1 | Read both captures and check each against [4.6](#46-when-an-output-capture-is-valid). If a capture file is not there or cannot be read, the comparator stops with an error and writes no result: there is no file to take a checksum of. If a capture is invalid, the verdict is `invalid` |
| C-2 | The reference capture must have `role` `"reference"` and the candidate capture `role` `"candidate"`. The two files must have different checksums. If both captures have `source` `"replay"`, they must have different `run_id`s. Otherwise the verdict is `invalid` |
| C-3 | Both captures must name the same input recording: equal `run_id`, `sha256`, `end_ns`, `samples` and `synthetic`. If the input recording is given, it must be valid by [3.6](#36-when-an-input-recording-is-valid), and its checksum, its `run_id`, `end_ns` and `synthetic`, and its number of sample lines must equal what the captures name. Otherwise the verdict is `invalid` |
| C-4 | The criteria must have the form of [5.2](#52-criteria). If they are missing, are not JSON or do not have that form, the verdict is `invalid` |
| C-5 | If `max_replay_lateness_ns` is given, every capture with `source` `"replay"` must report a `max_lateness_ns` that is not higher. Otherwise the verdict is `invalid`: the run did not receive the inputs on time |
| C-6 | The compared window ends at `W`, the `end_ns` of the input recording. A sample is **judged** when its `t_ns ≤ W`. Later samples stay in the files and are not compared |
| C-7 | For each signal, with its `max_time_shift_ns` as `S`. A judged sample whose `value` is `null` is **unmatched**. A judged sample with a value **needs a counterpart** when `S ≤ t_ns ≤ W − S`. A **counterpart** of a sample is a sample of the same signal in the other capture whose `value` is not `null`, whose `t_ns` differs by at most `S`, and whose value is equal (`cancel`) or differs by at most `max_abs_difference` (the two numeric signals). The difference of two values is the absolute value of their subtraction as 64-bit floats, compared with `≤`. One sample may be the counterpart of several samples. A sample that needs a counterpart and has none is **unmatched** |
| C-8 | The verdict is `invalid` in three cases. (a) `require_samples` is `true` for a signal and the reference has no sample of that signal that needs a counterpart. (b) In none of the three signals does the reference have a sample that needs a counterpart: there is nothing to compare against. (c) A signal has judged samples with a value in at least one of the captures, but no sample of that signal needs a counterpart in either capture: the time shift leaves nothing of that signal to compare. Samples whose `value` is `null` do not count for (c) |
| C-9 | The check of a signal is **met** when no sample of that signal is unmatched, in the reference and in the candidate. The verdict is `pass` when all three checks are met, and `fail` otherwise |

The comparison is symmetric from C-9 on: a sample that only one capture has is unmatched, whichever capture it is. C-8 comes first: when the reference has nothing to compare, the answer is `invalid`, not `fail`.

The comparator never rounds a value.

### 5.4 The three verdicts

| Verdict | Meaning |
|---|---|
| `pass` | Both captures are valid, they rest on the same input recording, and every check is met under the criteria given |
| `fail` | Both captures are valid and comparable, and at least one check is not met |
| `invalid` | No valid comparison was possible. It says nothing about the component |

If the comparator stops with an error and writes no result, there is no verdict. No verdict is never a pass.

**What the rules guarantee about missing data.** None of these can end in `pass`: a capture file that is not there, is cut, has a sample removed or is not complete; a replay that did not publish every sample; missing criteria; a malformed output value inside the window; a reference with nothing to compare. An input recording that is cut, has a sample removed or is not complete is refused by the replayer (RP-1), and by the comparator when the recording is given to it (C-3).

**What they do not guarantee.** A value that was lost before it reached the recorder or the capture tool is in no file, and nothing in the file shows it. A comparison can therefore pass although values were lost on the way, in the cases that open points 3, 4, 10 and 14 describe. The result shows how many samples were compared, so that a reader can judge it. The comparator need not be given the input recording: the result then says `verified` `false`, and the check of the recording rests on the replayer alone.

## 6. Comparison result

The result is one JSON object in a file with the extension `.json`. The file is UTF-8 text without a byte order mark. Blank space between the JSON tokens is free, so the file may be written on one line or on many. Member names are unique in every object. Rules 5 to 7 and 10 to 13 of [section 2](#2-rules-common-to-the-input-recording-and-the-output-capture) apply.

### 6.1 Members

| Member | Type | Meaning |
|---|---|---|
| `format` | string | `"comparison-result"` |
| `version` | integer | `1` |
| `result_id` | run identifier | This comparison. Given by whoever starts the comparison or made by the comparator. Each comparison has its own, also when the same files are compared again |
| `created_utc` | UTC time | When the result was written |
| `comparator` | object | `name` (text) and `version` (text) |
| `synthetic` | boolean | `false` only when both capture entries are valid and say `synthetic` `false`, and the member `input_recording` of this result is an object that says `synthetic` `false`. Otherwise `true`, also when `input_recording` is `null` |
| `input_recording` | object or `null` | An object exactly when both captures are valid and name the same input recording (the five members of step C-3 are equal). This is read from the two headers, whatever step ended the comparison. The object has `run_id`, `sha256`, `end_ns`, `samples` and `synthetic` as named, and `verified` (boolean): `true` when the input recording file was given and step C-3 ran and passed. When `verified` is `true` there is also `revisions`, copied from the recording header |
| `reference` | object | The reference capture ([6.2](#62-a-capture-in-the-result)) |
| `candidate` | object | The candidate capture ([6.2](#62-a-capture-in-the-result)) |
| `same_source` | boolean or `null` | `true` when both builds have the same `source_revision` and the same `patches` in the same order. `null` when a capture is not valid |
| `same_configuration` | boolean or `null` | `true` when both `configuration` objects have the same member names with the same texts. `null` when a capture is not valid |
| `criteria` | any JSON value | The criteria exactly as given. `null` when none were given or when what was given is not JSON |
| `window_end_ns` | integer or `null` | `W` of step C-6. `null` when the verdict is `invalid` |
| `checks` | array | One entry for each of the three signals, in the order `target_speed`, `acceleration_request`, `cancel` ([6.3](#63-a-check)). No signal twice. Empty when the verdict is `invalid` |
| `verdict` | string | `"pass"`, `"fail"` or `"invalid"` |
| `reasons` | array | Texts. Empty for `pass`. For `fail`, exactly one text for each check that is not met. For `invalid`, at least one text: the step that ended the comparison and why |

A different source or configuration does not change the verdict. It is reported so that the reader sees it.

### 6.2 A capture in the result

| Member | Type | Meaning |
|---|---|---|
| `sha256` | checksum | Checksum of the capture file as given |
| `valid` | boolean | Result of step C-1 for this file |
| `run_id`, `role`, `source`, `synthetic`, `started_before_zero_ns`, `build`, `configuration`, `target` | as in [4.2](#42-header) | Copied from the capture header. Present exactly when `valid` is `true` |
| `end_ns` | integer | Copied from the end record. Present exactly when `valid` is `true` |
| `replay` | object | Copied from the end record. Present exactly when `valid` is `true` and `source` is `"replay"` |

### 6.3 A check

Each count exists once for the reference and once for the candidate.

| Member | Type | Meaning |
|---|---|---|
| `signal` | string | The output signal |
| `reference_judged`, `candidate_judged` | integer | Judged samples of this signal: those with `t_ns ≤ W` |
| `reference_malformed`, `candidate_malformed` | integer | Judged samples whose `value` is `null` |
| `reference_compared`, `candidate_compared` | integer | Samples that needed a counterpart |
| `reference_unmatched`, `candidate_unmatched` | integer | Unmatched samples: the malformed ones, and those that needed a counterpart and had none |
| `first_unmatched_ns` | integer or `null` | `t_ns` of the earliest unmatched sample of either capture. `null` when there is none |
| `met` | boolean | `true` exactly when both unmatched counts are 0 |

### 6.4 When a comparison result is valid

| Rule | Text |
|---|---|
| CR-1 | The file is one JSON object with exactly the members of [6.1](#61-members), each with its type as rule 5 of section 2 defines it. The checks are in the order of 6.1 and no signal is there twice |
| CR-2 | `verdict` `"pass"`: both captures are `valid`, `input_recording` and `window_end_ns` are not `null`, there are three checks and all are `met`, and `reasons` is empty |
| CR-3 | `verdict` `"fail"`: both captures are `valid`, `input_recording` and `window_end_ns` are not `null`, there are three checks, at least one is not `met`, and `reasons` has exactly one text for each check that is not `met` |
| CR-4 | `verdict` `"invalid"`: `checks` is empty, `window_end_ns` is `null`, and `reasons` is not empty |
| CR-5 | In every check: `met` is `true` exactly when both unmatched counts are 0; `first_unmatched_ns` is `null` exactly when `met` is `true`; and for each capture, malformed ≤ judged, compared ≤ judged − malformed, and malformed ≤ unmatched ≤ malformed + compared |
| CR-6 | `synthetic` follows its rule in [6.1](#61-members) |
| CR-7 | When the verdict is `pass` or `fail`, `criteria` has the form of [5.2](#52-criteria) |
| CR-8 | `same_source` and `same_configuration` are `null` exactly when a capture is not `valid`; otherwise they say what the two capture entries show. `input_recording` is `null` when a capture is not `valid` |
| CR-9 | When the verdict is `pass` or `fail`, the result agrees with the steps of [5.3](#53-how-two-captures-are-compared), in exactly these points. C-1: every capture entry has an `end_ns` not lower than `input_recording.end_ns`, and every replay entry has `samples_published` equal to `input_recording.samples`. C-2: the reference entry has `role` `"reference"`, the candidate entry `role` `"candidate"`, their checksums differ, and two replay entries have different `run_id`s. C-5: when the criteria give `max_replay_lateness_ns`, no replay entry reports a higher `max_lateness_ns`. C-6: `window_end_ns` equals `input_recording.end_ns`. C-8 (a): every signal with `require_samples` `true` has a `reference_compared` above 0. C-8 (b): at least one check has a `reference_compared` above 0. C-8 (c): no check has both compared counts 0 while a capture has more judged samples than malformed ones |

A reader that gets an invalid result, or no result, shows "no verdict". It never shows a pass.

## 7. Missing, late, repeated and malformed data

| Case | Input recording | Output capture | Comparison result |
|---|---|---|---|
| **Missing** | A sample removed from the file breaks IR-6 or IR-7. A cut file breaks IR-3, or IR-1 when it is cut inside a line. The recording is invalid and is not replayed (RP-1). A signal that stops on purpose is declared ([3.5](#35-signal-loss)) and is not missing data | A sample removed from the file breaks OC-6 or OC-7; a cut file breaks OC-3 or OC-1; a replay that did not publish every sample breaks OC-10. An invalid capture gives `invalid`, and a capture that is not there gives no result at all (C-1). A silent output is not missing data: it is compared. A sample without a counterpart gives `fail` (C-9); a reference with nothing to compare gives `invalid` (C-8) | Missing criteria give `invalid` (C-4). A missing or invalid result is shown as "no verdict" |
| **Late** | In the file, a sample with a lower `t_ns` than the one before breaks IR-5. In a replay, a sample is never published early; its lateness is measured and the largest is reported (RP-3, RP-6) | A value that arrives after the capture stopped is not in the file; the capture must cover the input recording (OC-9). An output that comes later than the criteria allow has no counterpart and gives `fail` (C-7). A replay that was too late gives `invalid` when the criteria set a limit (C-5) | A result is never changed after it is written. A later comparison is a new result with its own `result_id` |
| **Repeated** | Equal values in a row are data: they are recorded and replayed as they came. The same `seq` twice breaks IR-6 | Equal values in a row are data: they are captured and compared as they came. The same `seq` twice breaks OC-6 | The same captures compared twice give two results. Neither replaces the other. A capture compared with itself gives `invalid` (C-2) |
| **Malformed** | A file that breaks a rule is refused (RP-1). A value that cannot be written ends the recording as not complete (IR-9); a value out of range is written and breaks IR-8 | A file that breaks a rule gives `invalid` (C-1). A malformed value is written with `value` `null` and `raw`; inside the window it is unmatched, so the verdict cannot be `pass` (C-7) | Malformed criteria give `invalid` (C-4). A file that breaks CR-1 to CR-9 is shown as "no verdict" |

## 8. Binding to a bus

The formats do not name a bus, and this document gives no binding. Without a binding, the bus side of a recorder, a replayer or a capture tool cannot be written. With one, this document is the rest.

A deployment provides:

1. The bus and the library to reach it.
2. The address on the bus of each of the seven signals, for example a topic name.
3. One message on an address carries one value as text, in the form of the table below, and nothing else.
4. A bus that hands a value only to those who are subscribed when it is published. A bus that stores values and hands them over later is outside version 1.
5. Who starts and stops the component, and how a replayer learns that the inputs of the component are connected (RP-2).
6. During a replay: the replayer is the only one that publishes on the four input addresses, and nothing that controls a vehicle reads the three output addresses.

| Type | Text a replayer writes on the bus |
|---|---|
| number | Any JSON number text that reads back as the same 64-bit float and has a decimal point or an exponent, for example `50.0`, `-0.5` or `1e-05` |
| boolean | `true` or `false` |

A recorder and a capture tool accept any text that is well formed by [4.3](#43-sample).

The transport may carry numbers with less precision than the files, for example as 32-bit floats. The files keep what the tools read, and the comparator never rounds. Whoever sets the criteria takes the transport into account.

## 9. What version 1 leaves open

| # | Open point |
|---|---|
| 1 | **The pass criteria.** No value is set for any time shift, difference or lateness. The form in [5.2](#52-criteria) is what version 1 can express; the answer may need another form, and then a new version. The criteria cannot ask for a least number of compared samples; the result shows the numbers |
| 2 | **A limit on replay lateness.** It is optional in the criteria. Whether a pass must always have one is not decided |
| 3 | **Samples lost before the recorder or the capture tool.** The publishing rates were not measured, so no largest gap between samples is set. A value that never reached a tool is not detected |
| 4 | **A silent capture path.** A capture path that loses every value of a signal looks the same as a silent component. If only one capture is affected, the verdict is `fail` or `invalid`. If both are affected in the same way and `require_samples` is `false` for that signal, the verdict can be `pass` |
| 5 | **Another place to take the data.** Version 1 takes the data on the bus. A replay that goes around the transport would need the data taken at the component, and a new version |
| 6 | **Readiness and the wait before time zero.** How a replayer knows that the inputs are connected belongs to the binding. The wait from the start of the component to time zero is written in the capture but has no limit, and the two runs may differ in it |
| 7 | **Simulation clock that goes back, and recordings that start engaged.** Both are invalid in version 1 |
| 8 | **Malformed inputs on purpose.** A recording cannot hold a malformed input value. The only fault it can express is a signal that stops |
| 9 | **The scale of the acceleration request.** The file carries the number in the unit the component declares. Whether a consumer reads it in that unit is outside these formats |
| 10 | **Matching is not one to one.** One sample can be the counterpart of several, so samples lost in one capture, or a different output rate, do not always fail a comparison |
| 11 | **Checksums and identity are statements.** A checksum shows that a file changed, not who wrote it. Build, configuration and target are given to the capture tool and are not proven |
| 12 | **Live against replay.** A live component has received inputs before time zero; a replayed one has not. A replay also adds one bus delay, because a recording holds the time a value was received, not the time it was sent. Version 1 corrects neither. Capturing the reference by replay as well avoids both |
| 13 | **After the end of the recording.** What the component does after the last input, for example when the inputs stop, is not compared |
| 14 | **The edges of the window.** A sample in the first or the last `max_time_shift_ns` of the window is not required to have a counterpart. A signal whose only samples lie there makes the comparison `invalid` (C-8 (c)). A value received just before time zero is not in the file at all (CP-3), so where time zero falls can change the verdict for an output that the component sends when it starts |

## 10. Samples and the validator

The [samples](samples/README.md) hold valid and invalid files of each format: seven files, because a comparison needs two valid captures. [`tools/validate.py`](tools/validate.py) checks a file against the rules IR, OC and CR and names the rules that a file breaks:

```sh
python3 tools/validate.py samples/input-recording.valid.jsonl
python3 -m unittest discover -s tools
```

The validator checks one file at a time, in stages. For a recording or a capture: the file itself (rule 1 of its list), its structure (rules 2 and 3), the members (rule 4), then the content. For a result: CR-1, then the other rules. A file that fails a stage is not taken to the next one, so the validator may show fewer rules than the file breaks. It does not compare captures; steps C-1 to C-9 belong to the comparator.
