# Work Log

Chronological record of merged PRs and closed issues. Maintained by the Guide triage role.

## Entries

## Archives

- [2026-11](work_log/WORK_LOG_2026-11.md)
- [2026-10](work_log/WORK_LOG_2026-10.md)

### 2026-12-31

- **PR #302**: docs(roadmap): V4 and design benches done, on-chip bias validation next
- **PR #296**: refactor(sim): share the fleet toolchain bootstrap
- **PR #297**: Use one dictionary for duplicate detection and JSON object construction
- **PR #293**: Render B-P1 pin reads and B-IP3 grid setup in V5 controls
- **PR #294**: Drop the unused cap argument from B-IP3 and B-P1 protocol builders
- **Issue #301** (closed): Bring ROADMAP.md up to date: V4 and the design benches are done, on-chip bias is next
- **Issue #290** (closed): Share the pinned toolchain bootstrap between the two fleet launchers
- **Issue #284** (closed): Use one dictionary for duplicate detection and JSON object construction
- **Issue #282** (closed): Render B-P1 pin diagnostics and B-IP3 grid setup inside the V5 deck builder
- **Issue #292** (closed): Drop the unused cap_s argument from B-IP3 and B-P1 protocol builders

### 2026-12-29

- **PR #277**: design: on-chip constant-gm bias with a logic enable for the tail and bleed gates (#273)
- **PR #287**: chore(loom): resync installed Loom to v0.20.203
- **PR #286**: chore(loom): resync installed Loom to v0.20.200
- **PR #285**: chore(loom): resync installed Loom to v0.20.199
- **PR #283**: docs: Guide document maintenance update

### 2026-12-28

- **PR #280**: chore(loom): resync installed Loom to v0.20.196
- **PR #279**: feat(bench): take the B-IP3 reading at reltol 1e-5 and add --options to a reading (#272)
- **PR #278**: refactor(bench): share one ngspice launch between the capped and uncapped entries
- **PR #276**: fix(bench): resample the simulator's own time points for the IM3 benches (#274)
- **Issue #272** (closed): Take the linearity reading of the mixer core at the solver setting that passes the step check
- **Issue #275** (closed): Simplify: share capped and uncapped ngspice launch plumbing
- **Issue #274** (closed): Correct adaptive-grid sampling of weak IM3 tones in KA4 and B-IP3

### 2026-12-27

- **PR #271**: chore(loom): resync installed Loom to v0.20.192

### 2026-12-26

- **PR #268**: refactor(sim): render the two M1 FFT windows in one place
- **PR #269**: chore(loom): resync installed Loom to v0.20.187
- **PR #266**: refactor(sim): share one sibling-bench loader and design preflight entry (B-P1, B-ISO, B-IP3)
- **PR #265**: refactor(sim): render the RF source and solver options when the V5 fixture is built
- **PR #263**: chore(loom): resync installed Loom to v0.20.186
- **PR #252**: sim: add B-P1 input P1dB bench with a compressive known answer (#246)
- **PR #261**: refactor(sim): define the discard and cap options once for the design benches
- **Issue #267** (closed): Render the two M1 FFT windows in one place
- **Issue #264** (closed): Simplify: share one sibling-bench loader and design preflight entry across the design benches
- **Issue #262** (closed): Build the shared V5 fixture with each bench’s RF source and solver settings
- **Issue #246** (closed): Build the P1dB bench (B-P1) with a compressive known answer and take a first R8 reading
- **Issue #258** (closed): Simplify: define the settling-discard and leg-cap options once for the design benches

### 2026-12-25

- **PR #260**: B-IP3: solver sweep shows the halved-step gate reads the step pattern; reltol 1e-4 in the bench, -40 dBm still fails
- **PR #259**: refactor(sim): keep the design-stage PDK/OSDI preflight in one place
- **PR #257**: chore(loom): resync installed Loom to v0.20.184
- **Issue #253** (closed): B-IP3 on the Gilbert core: IM3 fails the halved-step gate, so there is no IIP3 reading yet
- **Issue #251** (closed): Simplify: keep the design-stage PDK/OSDI preflight in one place instead of three copies
- **PR #254**: B-IP3 bench for the Gilbert core; first runs are gate-failed, so no IIP3 reading yet
- **Issue #244** (closed): Take a first IIP3 reading of the Gilbert core with the validated two-tone method (bench B-IP3, row R7)
- **PR #250**: Build the isolation bench (B-ISO) with known answers and first R10-R12 readings
- **PR #248**: docs(sizing): compare PMOS bleed variants; no variant adopted, design unchanged
- **Issue #245** (closed): Build the isolation bench (B-ISO) with known answers and take first R10, R11 and R12 readings
- **Issue #243** (closed): Try a narrower, higher-overdrive PMOS bleed source to raise the Gilbert core's conversion gain above +6.8 dB

### 2026-12-24

- **PR #241**: sim(s11-design): re-take the R2 reading on the re-sized Gilbert core
- **Issue #239** (closed): Re-take the B-S11 R2 reading on the re-sized Gilbert core
- **PR #237**: sim: B-S11 RF input-match bench with known answers and a first R2 reading
- **Issue #235** (closed): Build the RF input-match bench (B-S11) with a known-answer check and take a first reading
- **PR #236**: feat: re-size the Gilbert core with PMOS current bleeding for conversion gain (+6.8 dB at 9.4 mW)
- **PR #233**: chore(loom): resync installed Loom to v0.20.176
- **Issue #234** (closed): Re-size the Gilbert core for conversion gain: the first cell reads −21.1 dB against a > 10 dB target

### 2026-12-22

- **PR #231**: chore(loom): resync installed Loom to v0.20.165
- **PR #229**: chore(loom): resync installed Loom to v0.20.164

### 2026-12-20

- **PR #227**: feat: add the V5 design-cell B-CG bench and record its reading
- **Issue #226** (closed): V5 first design cell: B-CG conversion gain of the Gilbert mixer at the typical corner with per-HBT model-validity report
- **PR #224**: feat: add the SG13G2 Gilbert mixer and verify its DC bias
- **Issue #222** (closed): Select SiGe HBT mixer and active input-balun topology and commit initial schematic sources and netlist (T1 item 1)
- **PR #220**: test(sim): document the KA3 noise source calibration shortfall
- **PR #219**: feat(sim): add KA3 noise known-answer bench, M6 stamp and M7 gate
- **Issue #216** (closed): Implement V4 check 3 behavioural B-NF noise known-answer bench and stamped M6 noisefactor mechanic

### 2026-12-19

- **PR #217**: feat(signoff): add the KA4 IIP3 bench to the T1 item-9 envelope
- **Issue #215** (closed): Bind KA4 polynomial IIP3 bench into T1 item-9 testbench inventory, envelope and manifest

### 2026-12-17

- **PR #213**: refactor(sim): build default record names in the shared bench writer
- **PR #211**: Bump Repo Skills 0.26.1 -> 0.29.20
- **Issue #212** (closed): Share default evidence filename construction between KA4 and the V3 benches

### 2026-12-16

- **PR #209**: chore(loom): resync installed Loom to v0.20.144
- **PR #207**: refactor(sim): register KA4's common CLI options from the shared runner
- **PR #205**: chore(loom): resync installed Loom to v0.20.136
- **Issue #206** (closed): Reuse the shared bench CLI options in KA4

### 2026-12-13

- **PR #201**: chore(loom): resync installed Loom to v0.20.125
- **PR #204**: feat(sim): add KA4 polynomial IIP3 bench and M5 slope-fit stamp
- **Issue #203** (closed): T1 verification — implement the V4 polynomial IIP3 known-answer check

### 2026-12-08

- **PR #199**: chore(loom): resync installed Loom to v0.20.112

### 2026-12-07

- **PR #198**: chore(loom): resync installed Loom to v0.20.108
- **PR #193**: chore(loom): resync installed Loom to v0.20.101
- **PR #195**: chore(loom): resync installed Loom to v0.20.103
- **PR #196**: refactor(sim): grade M1 against the shared protocol limit only
- **Issue #194** (closed): Remove the unused V3 M1 tolerance override so grades match evidence

### 2026-12-06

- **PR #188**: chore(loom): resync installed Loom to v0.20.95
- **PR #190**: refactor: share the IF power-gain conversion between KA1 and KA2
- **Issue #189** (closed): Share the IF power-gain calculation between KA1 and KA2

### 2026-12-05

- **PR #186**: chore(loom): resync installed Loom to v0.20.92

### 2026-12-04

- **PR #184**: chore(loom): resync installed Loom to v0.20.87
- **PR #180**: chore(loom): resync installed Loom to v0.20.84

### 2026-12-03

- **PR #168**: docs: correct the README citation in the mixer target table
- **Issue #164** (closed): Update the target spec’s reference to the former README table
- **PR #169**: refactor(sim): share M1 grading and protocol record tolerances
- **Issue #165** (closed): Single-source the M1 agreement limit and shared protocol tolerances across V3 benches

### 2026-12-02

- **PR #162**: docs: link README to the mixer targets and bench cold starts
- **Issue #37** (closed): Remove the duplicated R1–R15 spec table and status prose from README.md: a second, ungated copy of the ratified spec
- **PR #160**: fix(sim): derive the KA1/KA2 RF-drive dBm labels from the available watts
- **Issue #158** (closed): Derive KA1 and KA2 RF power labels from the available watts
- **PR #157**: fix(sim): derive V3 record leg labels and wall-clock keys from the leg steps
- **Issue #156** (closed): Derive V3 evidence timestep labels from the steps used in the decks
- **PR #155**: refactor(sim): format KA2 LO edges and KA5 amplitude from constants
- **Issue #154** (closed): Use EDGE_S and TONE_V_OC in the KA2 and KA5 executable SPICE sources
- **Issue #149** (closed): Record status: decision record 0003 was ratified by operator on 2026-11-30 (PR #56); file still reads proposed

### 2026-11-30

- **PR #56**: spec: repair two stale citations in target-spec.md under record 0003
- **Issue #47** (closed): spec/target-spec.md still defers D4 to closed issue #3; record 0002 decided it
- **PR #139**: chore(loom): resync installed Loom to v0.20.59
- **PR #143**: ci: share one manifest-binding script across both signoff jobs
- **Issue #142** (closed): Share one manifest-binding script across signoff-item9 and signoff-item10 in ci.yml

### 2026-11-28

- **PR #138**: chore: resync installed Loom surfaces

### 2026-11-26

- **Issue #134** (closed): Use the calculated RF drive amplitude in the KA1 and KA2 sine sources
- **PR #135**: fix(sim): drive both mixer RF sources from the calculated peak voltage
- **Issue #120** (closed): Trim unchecked toolchain, protocol and mechanics duplicates from sim/*/testbench/tb.json
- **PR #126**: refactor(sim): trim the V3 tb.json to identity and entry points
- **Issue #130** (closed): CI does not assert item 9's manifest binding (signoff-item9 is drift-only)
- **PR #133**: ci: assert item 9's manifest binding in signoff-item9
- **Issue #127** (closed): Derive V3 stimulus frequencies and FFT bins from one tone plan
- **PR #132**: refactor(sim): derive V3 deck tones and FFT bins from one runner plan
- **PR #129**: ci: gate the item-9 signoff envelope for drift
- **PR #123**: refactor(sim): read V3 deck source and load values from the shared runner constants
- **Issue #125** (closed): CI has no drift check for the item 9 envelope: a stale signoff/testbenches/envelope.json stays green
- **Issue #122** (closed): Use shared source and load values in the V3 ngspice decks
- **PR #121**: refactor(sim): read V3 record M4 limits from the convergence grader
- **PR #119**: docs(sim): single ngspice build recipe, pin read from toolchain.json
- **Issue #112** (closed): Read V3 record tolerances from the M4 convergence grader
- **Issue #118** (closed): Deduplicate the ngspice build recipe and hardcoded SHA-256 across the sim READMEs
- **PR #115**: test: share the synthetic bench fixture and isolate its ngspice pin
- **Issue #114** (closed): Share the V3 bench test fixture so measurement tests survive an ngspice pin bump

### 2026-11-24

- **PR #106**: fix: check the gate self-test fixture root before any fixture git command
- **Issue #102** (closed): Use one checked temporary directory for gate self-test fixtures

### 2026-11-23

- **PR #109**: refactor(sim): fold the shared V3 bench scaffold into runner.py
- **PR #107**: refactor(sim): read the ngspice major pin from sim/toolchain.json in the shared runner
- **PR #23**: docs(spec): record operator ratification of target spec, mark provisional rows
- **Issue #108** (closed): Fold the repeated V3 bench main() scaffold into runner.py
- **Issue #104** (closed): Read the ngspice major from the toolchain pin in all three V3 benches
- **Issue #2** (closed): Draft and ratify the target spec

### 2026-11-21

- **PR #105**: fix(sim): write bench samples by basename so spaced scratch paths work
- **PR #100**: feat(sim): add V3 known-answer benches with stamped bench mechanics
- **PR #99**: layout: npn13G2 reaches status: match on the PDK-runset engine at current klt
- **Issue #103** (closed): Allow V3 bench scratch directories with spaces
- **Issue #98** (closed): Re-run the lvs-device-coverage probe at current klt: does npn13G2 reach status: match on the PDK-runset route?
- **Issue #97** (closed): V3: known-answer benches 1, 2 and 5 on behavioural elements, with tb.json and a cold-start command per bench (T1 item 9)

### 2026-11-19

- **PR #95**: docs: gate the tracker refresh on a final read before its PATCH
- **Issue #94** (closed): Tracker #5 refresh has no cross-host mutual exclusion (duplicate audit comment)
- **PR #93**: docs: give Guide a standing procedure for keeping tracker #5 current
- **Issue #91** (closed): Assign Guide responsibility for keeping T1 tracker #5 current
- **Issue #54** (closed): Refresh tracker #5's body: its T1 checklist predates PRs #6/#8 and now reads false

### 2026-11-18

- **PR #89**: ci: run the required checks on merge_group and fail the records gate closed without a base
- **Issue #87** (closed): Merge queue: add the merge_group trigger and adapt the PR-metadata gates
- **PR #85**: test: assert gate failure propagates through check-all.sh; fix the CI-job-order wording
- **Issue #83** (closed): check-all.sh: add a control that a failing gate exits nonzero, and fix the "CI job order" wording
- **PR #82**: ci: single-source the gate list in check-all.sh, drop the wiring-drift test
- **Issue #81** (closed): Single-source the CI gate: ci.yml jobs call scripts/check-all.sh, drop the wiring-drift assertion

### 2026-11-17

- **PR #77**: chore(loom): resync installed Loom to v0.19.1306
- **Issue #46** (closed): File record 0002's three sg13g2-sat-rx findings on that repo

### 2026-11-16

- **PR #73**: chore(loom): resync installed Loom to v0.19.1302

### 2026-11-15

- **PR #69**: docs: drop duplicated derived-artefacts tables from lvs-device-coverage PROVENANCE.md
- **Issue #67** (closed): Trim the five duplicated 'Derived artefacts' tables from lvs-device-coverage PROVENANCE.md files
- **PR #68**: ci: item-10 conjunct-equivalence tripwire for klt pin bumps
- **Issue #65** (closed): item-10 control harness does not pin which conjunct of the assertion does the rejecting
- **PR #66**: fix: select assert_invoked wiring needles by path form, not basename prefix
- **Issue #63** (closed): assert_invoked matches a basename, so a nested scripts/ gate can pass on a sibling's wiring
- **PR #62**: ci: negative and positive controls for the item-10 manifest-binding gate
- **Issue #59** (closed): The new item-10 manifest-binding CI gate has no re-runnable negative control
- **PR #61**: test: assert check-all.sh covers every derived scripts/ entry point
- **Issue #55** (closed): Two unchecked copies of the gate list remain after #42: check-all.sh and signoff inventory.json
- **PR #58**: test: close the three mutation gaps in the verify_pdk fixture control
- **Issue #50** (closed): verify_pdk CI control cannot catch a hash-algorithm swap or two _target() parser branches
- **PR #57**: ci: gate the item-10 manifest hash binding, label the pin, document signoff regeneration
- **Issue #39** (closed): Gate the item-10 manifest hash binding in CI, and label what it anchors
- **PR #48**: test: derive ci.yml wiring assertion from tracked entry points
- **Issue #42** (closed): Derive the ci.yml wiring assertion in scripts/test-checks.sh instead of hardcoding a five-name list
- **PR #52**: docs(roadmap): drop hand-synced status sections duplicated by WORK_PLAN.md and tracker #5
- **Issue #51** (closed): Trim ROADMAP.md: drop stale hand-synced status sections that WORK_PLAN.md and #5 already own
- **PR #45**: test: add PDK-independent fixture control for the verify_pdk gate
- **Issue #43** (closed): PDK integrity gate has no CI-executed negative control: all 5 tests in sim/tools/tests skip without PDK_ROOT

### 2026-11-14

- **PR #44**: fix: point lint at scripts/check-all.sh, drop dead worktree:return entry
- **PR #41**: refactor: drop the unenforced PDK-pin copy from sim/pdk.json
- **PR #36**: feat(layout): add klt LVS device-coverage evidence for five SG13G2 golden cells
- **PR #35**: docs: decide D4 — classify sg13g2-sat-rx bench mechanics and specify the reuse-lock entry shape
- **PR #34**: docs(spec): record the pinned-LNA-interface re-check against LNA main
- **PR #28**: docs: roadmap as of 2026-11-13
- **Issue #40** (closed): spec/target-spec.md PDK-pin row cites sim/pdk.json, which no longer carries a pin
- **Issue #38** (closed): Trim package.json scripts: a dead worktree:return entry and lint's diverged copy of the gate list
- **Issue #33** (closed): Remove the duplicated PDK-pin fields in sim/pdk.json: an unchecked second copy of the enforced pin
- **Issue #31** (closed): LVS device-coverage probe for npn13G2 and candidate passives before topology selection
- **Issue #30** (closed): Decide deferred item D4: which bench mechanics are shared with sg13g2-sat-rx
- **Issue #29** (closed): Compare the pinned sg13g2-lna interface with current LNA main and record the result

### 2026-11-12

- **PR #25**: Bump Repo Skills 0.25.10 -> 0.26.1

### 2026-11-07

- **PR #21**: Bump Repo Skills 0.25.1 -> 0.25.10

### 2026-11-04

- **PR #7**: docs(spec): propose target spec, cascade arithmetic and ratification record

