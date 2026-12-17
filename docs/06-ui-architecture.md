<p align="center"><strong>HUBA</strong> &middot; <em>FPGA-based probabilistic computer</em></p>

---

# User interface architecture

> How the desktop application for HUBA is built and how it talks to `huba-backend`. For the UI authors and for the backend author, who implements the other end of the protocol.

| Field  | Value           |
| ------ | --------------- |
| Status | Draft           |
| Date   | 2026-12-16      |
| Author | Emilia Łukasiuk |

## Purpose

HUBA needs a desktop application in which a user connects to the board, loads a problem, sets an annealing schedule, starts a run, watches the energy fall and reads the answer. This document fixes the shape of that application before any of it is written. Three ways of joining an Electron application to the C backend were compared, and the chosen one runs `huba-backend` as a separate process that the application starts and talks to in JSON-RPC 2.0 over its standard input and output. The backend therefore stays the only program that touches the serial port and the device registers, the application can be built and tested before the backend exists, and the same binary keeps serving the command line and the tests. The protocol itself, the way live data are read from the board without changing the hardware contract, the module boundaries inside the application and the order of building them follow in Sections 4 to 10.

## 1. Requirements

The application sits at the top of the chain described in [System overview](02-system-overview.md) and adds no new path to the device. Table 1 lists what it has to do and the reason for each requirement.

*Table 1. Requirements for the user interface.*

| ID | Requirement | Reason |
| -- | ----------- | ------ |
| `ui-device` | Connect to the board or to the emulator, show `VERSION`, the limits from `CAPS0..2` and `STATUS` | The user must see which device and which limits a run will use |
| `ui-problem` | Load a problem, show its size, its colours and whether it fits the device | Step 6 of a run in document 2 checks the package against the limits, and the user needs the answer before starting |
| `ui-run` | Start and stop a run with a schedule of `β` values and sweeps | Annealing is a sequence of runs, one per `β` (document 3, Section 5) |
| `ui-live` | Show the energy and the best state while a run is in progress | A run can take long enough that the user needs evidence that it advances |
| `ui-debug` | Read and write single registers and show the frames on the link | Bringing up the board needs a view below the level of whole runs |
| `ui-noboard` | Work against the Python emulator with no board attached | Most development and every automated test happens without hardware |
| `ui-types` | Type-check every message that crosses between the application and the backend | A field renamed on one side must fail a build or a test, not a demo |
| `ui-modules` | Keep each panel independent of the others | Panels are written by different people and some, like the debug view, may be dropped from a release |

## 2. Choice of the connection between the application and the backend

Electron runs JavaScript in two kinds of processes, a main process with access to the operating system and renderer processes that draw the windows. The C code can reach the main process in two ways, and a third option avoids the C code altogether. Table 2 compares the three.

*Table 2. Ways of joining the Electron application to the device.*

| Property | A. Native addon | B. Backend as a child process | C. UART in TypeScript |
| -------- | --------------- | ----------------------------- | --------------------- |
| Who drives the device | backend library inside the Electron main process | `huba-backend`, a separate process | the application itself |
| Types at the boundary | hand-written `.d.ts` beside C headers | one schema, checked at run time on both sides | not applicable |
| Effect of a crash in C | the application dies | the application reports it and restarts the backend | not applicable |
| Build | recompiled for each Electron version and each OS | an ordinary CMake binary | none |
| Device logic | once, in C | once, in C | twice, in C and in TypeScript |
| Use outside the UI | none | command line, tests, scripts | none |

Option C was rejected first, because it repeats in TypeScript the frames, the bank building, the `β` tables and the register sequences that the backend already owns, and every change to [Hardware contract](03-hardware-contract.md) would then have to be made in two languages. Option A keeps one implementation but ties the backend to the binary interface of one Electron version, so every Electron upgrade needs a rebuild on every operating system, and a fault in the serial code ends the Electron process with the window. Option B costs one JSON encoding per message, which is negligible next to a link of 115 200 baud, and in return isolates crashes, keeps the backend usable from the command line and lets the application be developed against a fake backend before the real one exists. Option B was therefore chosen. The application does not depend on Electron through this protocol, so a later move to another shell such as Tauri would reuse the backend and the protocol unchanged.

## 3. Processes and ownership of state

Figure 1 shows the processes of one session. The renderer talks only to the main process, the main process talks only to `huba-backend`, and only `huba-backend` talks to the device.

```text
renderer (React)                 window.huba.call / window.huba.on
   │  Electron IPC
   ▼
main process (TypeScript)        starts the backend, checks every message against the schema
   │  JSON-RPC 2.0, one message per line, stdin / stdout
   ▼
huba-backend serve (C)           the only owner of the device
   │  bytes of document 3, Section 8
   ▼
serial:/dev/...  → DE10-Lite board
tcp:127.0.0.1:5555 → tools/hw/serve.py → Emulator
```

*Figure 1. Processes of one session and the links between them.*

Each piece of state has exactly one owner, and every other process holds at most a read-only copy of it. Table 3 lists the owners. The rule that follows from it is that the renderer never infers device state from its own actions. It shows what the backend last reported, so a stopped run, a lost link or a register written from the debug view cannot leave the window showing something the device does not hold.

*Table 3. Owners of state.*

| State | Owner | Copies |
| ----- | ----- | ------ |
| open serial port, `SEQ` counter, retries | `huba-backend` | none |
| loaded problem, its colouring, banks and `β` tables | `huba-backend` | summary in the renderer store |
| run in progress, its schedule and its progress | `huba-backend` | mirror in the renderer store, fed by events |
| backend process, JSON-RPC request ids | Electron main process | none |
| panel layout, chart zoom, form drafts | renderer | none |

## 4. Backend protocol

### 4.1. Framing and conventions

`huba-backend serve` reads JSON-RPC 2.0 messages [4] from its standard input and writes them to its standard output, one UTF-8 JSON object per line with no line breaks inside it. Standard output carries protocol messages and nothing else, while every log line goes to standard error, where the main process collects it for the log view. The backend exits when its standard input closes, so a crashed or closed application never leaves an orphan process holding the serial port.

Requests come only from the application and responses and notifications only from the backend. A message with `method` and `id` is therefore a request, a message with `result` or `error` is a response, and a message with `method` and no `id` is an event. Field names are in camelCase. Every integer on the wire fits in 53 bits, including the 64-bit cycle count, which at a 50 MHz clock would need more than five years of run time to exceed that range, so JSON numbers carry all values exactly. Spin states travel as packed 32-bit words in the convention of document 3, Section 1, with p-bit `32w + k` in bit `k` of word `w`.

The backend reads requests on one thread and drives the device on another. The device thread is the only one that opens the serial port, and it takes requests from a queue, so `run.stop` and `device.status` are answered while a run is being polled.

### 4.2. Methods

Table 4 lists the methods. The names of parameters and results are given only to show the scope of each method, because the field-level definition is `protocol/schema.ts` (Section 4.5).

*Table 4. Methods of the backend protocol.*

| Method | Parameters | Result | Errors |
| ------ | ---------- | ------ | ------ |
| `session.hello` | none | protocol version, backend version | none |
| `device.listPorts` | none | serial ports with their descriptions | none |
| `device.connect` | `target`, such as `serial:/dev/cu.usbserial-A1` or `tcp:127.0.0.1:5555` | `version`, `caps` | 3, 4, 7 |
| `device.disconnect` | none | empty | none |
| `device.status` | none | `STATUS` decoded into flags and error code | 1, 3 |
| `problem.load` | `path` of a problem file | `problemId`, `n`, `nnz`, `numColors`, `fits`, `violations`, optional `layout` | 5, 6 |
| `run.start` | `problemId`, `schedule` of `{beta, sweeps}`, seeds, initial state, `snapshotEvery`, `pollMs` | `runId` | 1, 2, 3, 4, 6 |
| `run.stop` | `runId` | empty, the run ends with a `run.finished` event | 1, 3 |
| `debug.regRead` | `addr`, `len` | `words` | 1, 3 |
| `debug.regWrite` | `addr`, `words` | empty | 1, 2, 3, 4 |
| `debug.frameLog` | `enabled` | empty | none |

Problem formats belong to the backend. The application passes a file path and never computes `J`, `h` or a colouring itself, so the Max-Cut, vertex cover and Ising readers exist once, in C. A write made through `debug.regWrite` goes through the backend like every other access, and the backend marks the loaded problem as no longer on the device, which makes the next `run.start` load it again.

### 4.3. Events

Table 5 lists the events. Energies are sent both as the raw device value `E` and in problem units `scale·E + offset` (document 3, Section 2), because only the backend holds `scale` and `offset` and the application must not convert them itself.

*Table 5. Events sent by the backend.*

| Event | Content | When |
| ----- | ------- | ---- |
| `run.progress` | `runId`, schedule step, `beta`, `sweepsDone`, `eCur`, `bestE`, `bestValue`, `flipCount` | every `pollMs` while a run is in progress |
| `run.snapshot` | `runId`, `sweepTotal`, packed `state` | after each chunk when `snapshotEvery` is set, and after each schedule step |
| `run.finished` | `runId`, outcome `done`, `stopped` or `error`, `bestE`, `bestValue`, `bestState`, `bestSweep`, `sweepTotal`, `flipCount`, `cycles` | once per run |
| `link.frame` | direction, bytes in hexadecimal, time | for each frame, while the frame log is enabled |
| `device.lost` | reason | when a frame stays unanswered after three resends (document 3, Section 8) |

### 4.4. Errors

The backend uses the JSON-RPC codes from −32700 to −32600 for malformed messages and the application codes of Table 6 for everything else. Each error carries a human-readable `message` and, where it helps, a `data` object, such as the list of violated package rules for code 5.

*Table 6. Application error codes.*

| Code | Name | Meaning |
| ---- | ---- | ------- |
| 1 | `NOT_CONNECTED` | no device is open |
| 2 | `BUSY` | a run is in progress, or the device answered with `RESP` 0x04 |
| 3 | `LINK` | no valid response after three resends |
| 4 | `DEVICE` | `STATUS.ERR` is set, `data` holds the error code of document 3, Section 6 |
| 5 | `PROBLEM_INVALID` | the problem breaks a rule of the package, `data` lists the rules |
| 6 | `PROBLEM_TOO_LARGE` | the problem exceeds a limit from `CAPS0..2`, `data` names the limit |
| 7 | `WRONG_DEVICE` | `ID` is not `0x48554241` or the major version differs |

### 4.5. Types and versioning

The protocol has one machine-readable definition, `protocol/schema.ts`, written with the zod library [6]. It declares every method with its parameter and result schemas and every event with its content, and the TypeScript types of the whole application are inferred from it, so no type is written twice. Listing 1 shows the pattern.

```ts
export const methods = {
  "device.connect": { params: z.object({ target: z.string() }), result: DeviceInfo },
  // one entry per method of Table 4
} as const;

export type Method = keyof typeof methods;
export type Params<M extends Method> = z.infer<(typeof methods)[M]["params"]>;
export type Result<M extends Method> = z.infer<(typeof methods)[M]["result"]>;

export interface HubaApi {
  call<M extends Method>(method: M, params: Params<M>): Promise<Result<M>>;
  on<E extends EventName>(event: E, listener: (body: EventBody<E>) => void): () => void;
}
```

*Listing 1. Method map and the API that the renderer receives.*

C cannot use a zod schema, so the C side is checked against it with golden exchanges in `protocol/fixtures/`, in the same way that the golden vectors of document 3, Section 10 check the backend, the emulator and the FPGA against each other. Each fixture file is one scenario, such as connecting, loading the AND gate of document 3 and running it, written as the JSON lines that cross the pipe in order. The TypeScript tests check that every line parses against the schema, and the backend tests feed the requests to `huba-backend serve` and compare its answers with the recorded ones, ignoring the fields that change from run to run (`time`, `cycles`). If this document and `schema.ts` disagree, `schema.ts` is right and this document is corrected.

`session.hello` returns the protocol version as a major and a minor number. The application refuses to work with a backend of a different major version and shows both versions, because an unreported mismatch would appear later as messages that fail validation in the middle of a run.

## 5. Live data from the device

Document 3 allows reads at any time but no writes other than one word to `CTRL` while a run is in progress. `W_ADDR` cannot be moved during a run, so the live spin state in the `STATE` region cannot be read until the run ends. The registers that can be read during a run are `STATUS`, `E_CUR`, `BEST_E`, `BEST_SWEEP`, `SWEEPS_DONE`, `SWEEP_TOTAL`, `FLIP_COUNT` and the `BEST_STATE` words, and `run.progress` is built from them.

One poll consists of a one-word read of `STATUS` and one incrementing six-word read of the registers from `E_CUR` to `FLIP_COUNT`. With the frame sizes of document 3, Section 8 (7 bytes per read request, 6 + 4·`LEN` bytes per response) this is 7 + 10 + 7 + 30 = 54 bytes, which at 10 bit times per byte and 115 200 baud occupies the link for 4.7 ms. A polling period of 100 ms therefore uses about 5 % of the link time. This figure excludes the latency of the USB-UART adapter, which the PC pays twice per poll because it waits for each response, and the default period is to be confirmed by a measurement on the board.

An animation of the whole state, of the kind `tools/viz` plays, is obtained without changing the contract by splitting a run into chunks. With `snapshotEvery = k` the backend runs `k` sweeps, reads `STATE` while the device is idle, sends `run.snapshot` and starts the next chunk. According to the algorithm of document 3, Section 5, `START` resets only `SWEEPS_DONE` and keeps the spins, the generator states, `E_CUR`, the best state and the counters. A run of `m·k` sweeps and `m` runs of `k` sweeps therefore produce the same sequence of states and the same answer, and a test on the emulator is to confirm this (Section 9). The price is link time. For `n = 1024` one snapshot costs a write of `W_ADDR` (11 + 6 bytes), a 32-word read of `W_DATA` (7 + 134 bytes) and a write of `START` (11 + 6 bytes), which is 175 bytes or at least 15 ms per chunk before adapter latency. Snapshots are meant for small problems and slow demonstrations, and runs measured for speed leave `snapshotEvery` unset. A register that exposes the live state during a run would be a change to document 3 and is listed as an open question in Section 11.

## 6. Electron application

### 6.1. Main process

The main process holds one `BackendBridge`. It starts `huba-backend serve` from the path in the `HUBA_BACKEND` environment variable or, in a packaged build, from the copy shipped inside the application, then sends `session.hello` and checks the version. It splits standard output into lines, parses each line, validates it against `protocol/schema.ts` and either resolves the pending call with the same `id` or forwards the event to the windows. A message that fails validation is logged with the raw line and turned into an error for the waiting call, so a fault in the C code shows up as a named schema violation instead of an undefined field in a panel. When the backend exits unexpectedly the bridge rejects every pending call, sends a `backend.exit` event to the renderer and starts the backend again on the next call.

Requests from the renderer are validated as well before they are written to the pipe. The renderer is part of the same application, but checking both directions in one place means the backend never receives a message the schema does not allow.

### 6.2. Preload and security settings

Windows are created with `contextIsolation`, `sandbox` and no `nodeIntegration`, as recommended by the Electron security checklist [5]. The preload script exposes one object, `window.huba` of type `HubaApi` from Listing 1, built on two IPC channels, `huba:call` for requests and `huba:event` for events. The renderer has no access to Node, to `ipcRenderer` or to the file system, and it opens problem files through a dialog run by the main process, which returns only the chosen path.

### 6.3. Renderer

The renderer is written in React with TypeScript in strict mode. One store holds the mirror of Table 3 and is changed only by call results and backend events, never by a panel directly. Each panel is a folder under `src/renderer/features/` that imports the protocol types, `window.huba` and the store, and no panel imports another. A panel can therefore be removed or replaced without touching the others. Table 7 lists the panels.

*Table 7. Panels of the renderer.*

| Panel | Shows and does | Uses |
| ----- | -------------- | ---- |
| `device` | target choice, connect and disconnect, version, limits, status flags | `device.*`, `device.lost` |
| `problem` | file choice, size, colours, fit against the limits, list of violations | `problem.load` |
| `run` | schedule editor, seeds, initial state, snapshot setting, start and stop | `run.start`, `run.stop` |
| `monitor` | energy against sweeps, best energy, best state as a matrix, snapshot playback | `run.progress`, `run.snapshot`, `run.finished` |
| `debug` | register read and write, frame log | `debug.*`, `link.frame` |
| `log` | standard error of the backend, bridge errors | `backend.exit`, bridge log |

The energy chart uses uPlot, chosen because it draws streamed time series on a canvas at a low cost per point. The state matrix is drawn on a canvas with the colours of `tools/viz/frames.py`, so a run looks the same in the application and in a saved animation. When `problem.load` returns a `layout`, the matrix uses it, and otherwise the p-bits are shown as a near-square grid.

### 6.4. Tooling

The application is built with electron-vite and packaged with electron-builder, which copies the `huba-backend` binary for the target operating system into the application resources. Unit tests run in Vitest and end-to-end tests drive the real window through Playwright's Electron support. ESLint and `tsc --noEmit` run in strict mode, and a type error fails the build.

## 7. Running without a board

The backend reaches the emulator through a second transport. With `target = tcp:host:port` it writes the same frames to a TCP socket instead of a serial port, and `tools/hw/serve.py` listens on that socket, passes every received byte to `Emulator.feed` with the current time and sends back what `Emulator.read_tx` returns (document 5). The backend is unaware of which kind of device answers, and the application only shows the target string. This bridge depends on `tools/hw/frames.py` and `tools/hw/emulator.py`, which are still planned, and until they exist the application is developed against the fake backend of Section 9.

## 8. Repository layout

Figure 2 shows the folders that this design adds to the layout of document 2, Figure 2.

```text
protocol/
├── schema.ts           zod definition of every method, result and event
└── fixtures/           golden exchanges, one JSON message per line
ui/                     Electron application, TypeScript
├── src/main/           BackendBridge, file dialogs, window creation
├── src/preload/        window.huba
├── src/renderer/
│   ├── store/          mirror of the backend state
│   └── features/       device, problem, run, monitor, debug, log
├── tests/              Vitest, including fake-backend.ts
└── e2e/                Playwright tests of the window
backend/src/serve.c     serve mode of huba-backend, on the same core as the command line
tools/hw/serve.py       TCP bridge from the backend to the emulator
```

*Figure 2. Folders added for the user interface.*

## 9. Verification

Table 8 lists the tests that check the application, the protocol and the backend against each other. They follow the pattern of document 2, Table 3, in which each side is tested alone against shared golden data before the sides are joined.

*Table 8. Test levels of the user interface.*

| Test | Compares | Must be |
| ---- | -------- | ------- |
| schema against fixtures (Vitest) | every line of `protocol/fixtures` against `schema.ts` | valid |
| backend against fixtures (`backend/tests`) | answers of `huba-backend serve` against the recorded ones | identical except `time` and `cycles` |
| bridge (Vitest) | `BackendBridge` against a fake process that sends malformed lines, exits early or answers out of order | each case reported as specified in Section 6.1 |
| application against fake backend (Playwright) | the window driven through connect, load, run and stop, with `fake-backend.ts` replaying fixtures | panels show the replayed values |
| chunked run (Python `unittest`) | emulator, one run of `m·k` sweeps against `m` runs of `k` sweeps | identical state, best state and counters |
| full chain (Playwright, manual at first) | application, backend and emulator through `serve.py` | the AND gate of document 3 ends with `BEST_E = −3` |
| board | the same session on the DE10-Lite | same answer as the emulator |

## 10. Build order

The application does not wait for the backend, because the fake backend replays the fixtures. Table 9 gives the order in which the parts are built and the condition that ends each step.

*Table 9. Build order.*

| # | Build | Done when |
| - | ----- | --------- |
| 1 | `protocol/schema.ts` and fixtures for connect, load and the AND gate run | the schema test passes and the backend author has accepted the fixtures |
| 2 | Electron shell, `BackendBridge`, preload, `fake-backend.ts` | the bridge tests pass and the window shows `session.hello` from the fake backend |
| 3 | `device`, `problem` and `log` panels | the Playwright test connects and loads a problem against the fake backend |
| 4 | `run` and `monitor` panels | the Playwright test runs the AND gate and shows its energy and best state |
| 5 | `huba-backend serve`, transport over TCP | the backend fixture test passes |
| 6 | `tools/hw/serve.py`, after the emulator exists | the full-chain test passes |
| 7 | `debug` panel, packaging | a packaged build starts its bundled backend on each target system |

## 11. Open questions

Table 10 lists the decisions that this draft cannot make alone, who makes each and what the draft assumes until then.

*Table 10. Open questions.*

| Question | Decided by | Assumed in this draft |
| -------- | ---------- | --------------------- |
| Does `huba-backend` get a `serve` mode beside its command line, on one shared core? | backend author | yes, the design depends on it |
| Which problem file formats does the backend read? | backend author | the application passes a path and shows the backend's errors |
| Is a register for the live state during a run worth a change to document 3? | backend, emulator and Verilog authors | no, chunked runs provide snapshots |
| Which operating systems are packaged? | team | the systems the team develops on, decided before step 7 |
| What polling period is the default? | UI author, after a measurement on the board | 100 ms |

## References

- [1] [System overview](02-system-overview.md), document 2, Figure 1 and Tables 1 and 3
- [2] [Hardware contract v0](03-hardware-contract.md), document 3, Sections 1, 5, 6, 8 and 10
- [3] [Python API](05-python-api.md), document 5, Table 4
- [4] JSON-RPC Working Group, *JSON-RPC 2.0 Specification*, https://www.jsonrpc.org/specification
- [5] Electron, *Security* (tutorial, checklist of recommendations), https://www.electronjs.org/docs/latest/tutorial/security
- [6] zod, *Documentation*, https://zod.dev

---

<p align="center"><sub><strong>HUBA</strong> &middot; Licensed under the Apache License 2.0 &middot; see the <code>LICENSE</code> file in the repository root</sub></p>
