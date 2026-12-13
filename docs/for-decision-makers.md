# For decision makers

## The problem

Vehicle software is moving between platforms: from a Linux prototype to a real-time operating system, from one supplier's stack to another, from one hardware generation to the next. Each move raises the same question, and it is usually answered late, by hand, on a test bench or in a vehicle:

**Does the function still behave as it did?**

The later the answer comes, the more it costs. And "we tested it and it looked fine" is not something a supplier can hand to a customer, or a customer can check.

## What this shows

One vehicle function, a cruise control built on the open Eclipse S-CORE stack, was moved from Linux to **QNX 8.0**. Instead of judging the move by eye, the same recorded drive was played into both builds, and their outputs were compared by a program with stated limits.

| Shown | Result |
|---|---|
| Normal operation | The QNX build gave the outputs of the Linux build, within a tenth of a second and half a kilometre per hour |
| A fault: the speed signal is lost | The QNX build asked to leave cruise control after 1.14 s; the Linux build after 1.12 to 1.13 s |
| A defect put in on purpose | The check failed, as it must |
| Missing or cut data | Reported as invalid, never as a pass |
| The check as part of everyday work | A change pushed to the repository starts the whole check by itself, and the commit gets a green or a red mark with a report ([how](from-a-push-to-a-check.md)) |
| A new drive, not only a stored one | Two drives made in a simulator were recorded and checked on QNX within the same hour: pass and pass |

Everything needed to check the evidence and to repeat the QNX side is in this repository: the source, the recordings, the outputs, the limits, the verdicts and the steps. The simulator that made the recordings is not. The recorded evidence can be checked in one minute; the QNX run is meant to be repeated in under an hour on a laptop with the free QNX licence. So far it was repeated on a second laptop of ours, not yet by a person outside the project.

## What the answer looks like

Every run ends in one page that says the verdict first, in words. Two real ones, from runs of 2026-12-12 on GitHub ([all files](../results/workflow-20261212/README.md)):

| The good build | The deliberately broken build |
|---|---|
| ![The report of a run that passed: "Run: PASS", every expected target ran and both results are pass; the drive was recorded; QNX 8.0 in QEMU with the revision and checksums of what ran; two replays, both pass.](images/report-pass.png) | ![The report of a run that failed: "Run: FAIL", the result of the speed-loss drive is fail; the table says why: 3 cancel requests in the reference and none from the candidate.](images/report-fail.png) |

## Why it matters to an OEM or a Tier-1

- **Evidence instead of opinion.** A verdict comes with the files it rests on and their checksums. A customer, an auditor or a second team can run the comparison again and get the same answer.
- **Earlier.** The check runs on a laptop, before a board or a vehicle is available. Problems of a port show up when they are cheap.
- **A common language between companies.** The recording, the outputs and the result are documented plain-text formats. A supplier can deliver a component together with the proof that it behaves as agreed; the customer can verify it without the supplier's tools.
- **Honest about failure.** The method is shown failing on a broken component and refusing incomplete data. A check that can only pass is worth nothing.
- **Open.** Apache-2.0. No tool here needs a commercial licence; QNX itself is used under its free non-commercial licence, and a commercial user brings their own.

## What it does not show (read this before quoting it)

- It ran in an emulator (QEMU) and, in a few replays, on one Raspberry Pi 5 development board ([its files](../results/board-20261213/README.md)), **not on vehicle hardware**.
- It is **open loop**: the recorded drive does not react to the function. It shows that the function gives the same answers to the same inputs, not that a vehicle drives the same.
- It covers **one function, three recorded drives and one fault**, with a few runs on one machine. The limits are at least as wide as the Linux build differs from itself between two replays (a tenth of a second between two matching values); it is **not a real-time or a safety proof**.
- The component and the bridge come from another project; what is new here is the method and the tools around them.
- The evidence files carry checksums, **not signatures**: they show that files agree, not who made them. A proof between companies would need signed files.
- The source of the component comes from a project whose repository is not public: the commit named here cannot be opened by a reader.

## What adopting it would mean

| Step | Effort | You get |
|---|---|---|
| Try it | One person, one hour | An own opinion, from an own run |
| Apply it to one of your functions | A recorder for that function's inputs and outputs (the part that is specific); the formats, the comparator and the page are reused | A repeatable acceptance check for every port and every change of that function |
| Make it part of delivery | Agree limits with your supplier or customer per function; store recordings, captures and results with the release | Acceptance on evidence, at every release |

## Next

A developer can show you a result page in a minute: `make pages` after cloning. The technical overview is [how-it-works.md](how-it-works.md); the full results are in [results/qnx-qemu](../results/qnx-qemu/README.md).
