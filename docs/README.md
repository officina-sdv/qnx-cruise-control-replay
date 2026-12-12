# Guides

| Guide | For | Time to read |
|---|---|---|
| [getting-started.md](getting-started.md) | Setting it up and running it, step by step, with what you should see | 10 minutes |
| [troubleshooting.md](troubleshooting.md) | When a step does not do what the guide says | as needed |
| [how-it-works.md](how-it-works.md) | The parts, what flows between them, and where each lives in the repository | 10 minutes |
| [from-a-push-to-a-check.md](from-a-push-to-a-check.md) | The workflow: what a push starts, on which machine each stage runs, the runs you can open | 5 minutes |
| [for-decision-makers.md](for-decision-makers.md) | What problem this solves, what is proven, what is not, and what adopting it would mean | 5 minutes |
| [by-hand.md](by-hand.md) | Every command behind the `make` targets, for those who want to run each one themselves | 15 minutes |

## Words used in these pages

| Word | Here it means |
|---|---|
| Component | The cruise control: one program, `cruise_control_main`, with two helper programs (`gatewayd`, `someipd`) |
| Guest | The QNX 8.0 system that runs inside QEMU on your machine |
| QEMU | The emulator: a program that behaves like a computer, so that QNX can boot without a board |
| SOME/IP | The network protocol the component speaks, common in vehicles |
| Zenoh | The network protocol the simulation side speaks |
| Bridge | The program that translates between Zenoh and SOME/IP; it runs in a container |
| Router | A small Zenoh server where the adapter and the bridge meet; a container, on port 7447 |
| Adapter | Our program that plays a recording into the component and writes down what comes out |
| TAP device | A network connection between your machine and the guest; making it is the one step that needs root |
| Recording, capture, result | The three kinds of evidence file: what went in, what came out, and the verdict |

Reference pages live beside what they describe: the [file formats](../interfaces/public/INTERFACES.md), the [recordings](../recordings/README.md), the [results](../results/qnx-qemu/README.md).
