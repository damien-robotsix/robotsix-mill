# Changelog

## [0.25.9](https://github.com/damien-robotsix/robotsix-mill/compare/v0.25.8...v0.25.9) (2026-12-30)


### Bug Fixes

* refine/implement: deterministic-check drafts that name no file write an EMPTY file_map.json, so the implementer's new source module (and sibling test) trips the stray-file gate and stalls a fully-automatable proposal (20261230T181750Z-refine-implement-deterministic-check-dra-cd63) ([#3754](https://github.com/damien-robotsix/robotsix-mill/issues/3754)) ([910f81e](https://github.com/damien-robotsix/robotsix-mill/commit/910f81eba52ae8bb07638b6dac3261055f54d2d0))

## [0.25.8](https://github.com/damien-robotsix/robotsix-mill/compare/v0.25.7...v0.25.8) (2026-12-19)


### Bug Fixes

* state_sync: consolidate/all stale pre-rename state-name-in-test-name references by class instead of one mechanical-rename ticket per test file (20261218T202640Z-state-sync-consolidate-all-stale-pre-ren-1d1c) ([#3742](https://github.com/damien-robotsix/robotsix-mill/issues/3742)) ([31c5c2c](https://github.com/damien-robotsix/robotsix-mill/commit/31c5c2cfed945d941ad3073d5eb1c7e26a28003a))

## [0.25.7](https://github.com/damien-robotsix/robotsix-mill/compare/v0.25.6...v0.25.7) (2026-12-11)


### Bug Fixes

* mill: retry GitHub PR create on 403 rate-limit with backoff instead of blocking (20261211T095920Z-mill-retry-github-pr-create-on-403-rate-99f3) ([#3722](https://github.com/damien-robotsix/robotsix-mill/issues/3722)) ([31bffab](https://github.com/damien-robotsix/robotsix-mill/commit/31bffab066471bbcb943d8b730a4e301f7120b18))

## [0.25.6](https://github.com/damien-robotsix/robotsix-mill/compare/v0.25.5...v0.25.6) (2026-12-10)


### Bug Fixes

* run-health: route known operator-owned external failure signatures (forge token-scope `API returned False`, `stored credential expired/rejected`) to ONE stable operator ticket and suppress per-board/after-close re-filing that spawns no-diff refine→implement cycles (20261210T114250Z-run-health-route-known-operator-owned-ex-38b1) ([#3718](https://github.com/damien-robotsix/robotsix-mill/issues/3718)) ([f23cda8](https://github.com/damien-robotsix/robotsix-mill/commit/f23cda8c3487be8353c512cdd6a0795d8a439dac))

## [0.25.5](https://github.com/damien-robotsix/robotsix-mill/compare/v0.25.4...v0.25.5) (2026-12-09)


### Bug Fixes

* doc agent: never stage/commit its `_doc_result.json` report byproduct (keep it out of the generated-artifact allowlist + git diff) (20261209T015003Z-doc-agent-never-stage-commit-its-doc-res-19ad) ([#3715](https://github.com/damien-robotsix/robotsix-mill/issues/3715)) ([574fac0](https://github.com/damien-robotsix/robotsix-mill/commit/574fac011e30b505887b083061893af268d579ca))

## [0.25.4](https://github.com/damien-robotsix/robotsix-mill/compare/v0.25.3...v0.25.4) (2026-12-07)


### Bug Fixes

* bespoke:component-security-audit on robotsix-website interrupted by process restart (2×, last 12-07) — restart re-arm (20261207T150956Z-bespoke-component-security-audit-on-robo-d3c2) ([#3707](https://github.com/damien-robotsix/robotsix-mill/issues/3707)) ([f1e02af](https://github.com/damien-robotsix/robotsix-mill/commit/f1e02afdba3ac7ab83508ffa0cebc558b184f830))
* ci_fix: out-of-scope tickets park forever behind a stale blocked fix ticket even when the failing check is already green at origin/main HEAD (20261202T185720Z-ci-fix-out-of-scope-tickets-park-forever-f245) ([#3689](https://github.com/damien-robotsix/robotsix-mill/issues/3689)) ([29ea636](https://github.com/damien-robotsix/robotsix-mill/commit/29ea63639f13ef2b90e52a2e65863c5ef4affefe))
* Extend check_config_sync.py invariant 5 to compare list-valued settings defaults against config.example.json (add list-divergence allowlist) (20261207T130229Z-extend-check-config-sync-py-invariant-5-e680) ([#3704](https://github.com/damien-robotsix/robotsix-mill/issues/3704)) ([fcef757](https://github.com/damien-robotsix/robotsix-mill/commit/fcef757f869bc215be937119870802041ad6118c))
* module_curator: verify advisory 'path no longer exists' premise flags against live HEAD and reference count before attaching them to tickets (20261125T012800Z-module-curator-verify-advisory-path-no-l-fcaf) ([#3679](https://github.com/damien-robotsix/robotsix-mill/issues/3679)) ([4d0b0e1](https://github.com/damien-robotsix/robotsix-mill/commit/4d0b0e1bbd478b0585f24b0a4b13d942ce2f34f2))
* survey source: skip re-filing a conformance gap already covered by an open ticket with the same meta-gap-id (20261124T135219Z-survey-source-skip-re-filing-a-conforman-e5c3) ([#3674](https://github.com/damien-robotsix/robotsix-mill/issues/3674)) ([cfb1b7f](https://github.com/damien-robotsix/robotsix-mill/commit/cfb1b7f55155687200a14e44582c78ebacb6aa58))
* trace-review: 2 finding(s) for trace `0dea0fda` (session: robotsix-cost-monitor · audit-20261124T102908Z-b524776f) (20261124T230132Z-trace-review-2-finding-s-for-trace-0dea0-3970) ([#3677](https://github.com/damien-robotsix/robotsix-mill/issues/3677)) ([b6f732e](https://github.com/damien-robotsix/robotsix-mill/commit/b6f732e8ebc985c169bb19d80e01997cd1a314da))
* trace-review: 2 finding(s) for trace `bee8590d` (session: robotsix-cost-monitor · survey-20261123T141417Z-f4a0af0b) (20261123T200401Z-trace-review-2-finding-s-for-trace-bee85-5128) ([#3671](https://github.com/damien-robotsix/robotsix-mill/issues/3671)) ([b8e58cf](https://github.com/damien-robotsix/robotsix-mill/commit/b8e58cfacef7e0e754583b376f21fea9380268af))

## [0.25.3](https://github.com/damien-robotsix/robotsix-mill/compare/v0.25.2...v0.25.3) (2026-11-21)


### Bug Fixes

* refine/triage routing: file agent-sourced cross-repo code-quality reports on the board owning the fix-target path (robotsix-github-workflows), not the reporting workspace's board (20261121T000158Z-refine-triage-routing-file-agent-sourced-5f00) ([#3659](https://github.com/damien-robotsix/robotsix-mill/issues/3659)) ([45f4660](https://github.com/damien-robotsix/robotsix-mill/commit/45f466062b4b694e2e4da80e94a17b60a19a821d))
* survey source: dedup Standardize proposals by their stable survey-gap-id marker before filing (Conventional Commits PR-title filed 6×, coverage fail-under 3×) (20261121T000158Z-survey-source-dedup-standardize-proposal-7585) ([#3658](https://github.com/damien-robotsix/robotsix-mill/issues/3658)) ([704764e](https://github.com/damien-robotsix/robotsix-mill/commit/704764e8d74779a9ab0e3b39d6468294e3d41daa))

## [0.25.2](https://github.com/damien-robotsix/robotsix-mill/compare/v0.25.1...v0.25.2) (2026-11-19)


### Bug Fixes

* ci_fix: out-of-scope CI failure — docker-pr-scan-mill / Scan, docker-pr-scan-sandbox / Scan (20261119T180833Z-ci-fix-out-of-scope-ci-failure-docker-pr-d0e8) ([#3652](https://github.com/damien-robotsix/robotsix-mill/issues/3652)) ([b3b5ca2](https://github.com/damien-robotsix/robotsix-mill/commit/b3b5ca28bf502a624fa50d68e15934953c96d860))
* trace-review: 1 finding(s) for trace `de906ed1` (session: robotsix-website · audit-20261119T092835Z-9d57493f) (20261119T160749Z-trace-review-1-finding-s-for-trace-de906-7fbd) ([#3650](https://github.com/damien-robotsix/robotsix-mill/issues/3650)) ([120a2b8](https://github.com/damien-robotsix/robotsix-mill/commit/120a2b8235a20cfc97cd969e851fb97d38969fcb))

## [0.25.1](https://github.com/damien-robotsix/robotsix-mill/compare/v0.25.0...v0.25.1) (2026-11-19)


### Bug Fixes

* Docs CI on main: unpin Python 3.14.5 (no Ubuntu 26.04 build) and upgrade griffelib docs toolchain (20261104T191844Z-ci-failure-docs-on-main-ffe9) ([#3591](https://github.com/damien-robotsix/robotsix-mill/issues/3591)) ([fb16733](https://github.com/damien-robotsix/robotsix-mill/commit/fb1673375f9f1a26908ba0f9b096fbdfcf1dc549))
* refine/auto-approve: make the `.github/workflows/**` sensitive-path gate content-aware instead of fail-closing on any workflow diff (20261118T142454Z-refine-auto-approve-make-the-github-work-c440) ([#3631](https://github.com/damien-robotsix/robotsix-mill/issues/3631)) ([9a6a611](https://github.com/damien-robotsix/robotsix-mill/commit/9a6a6112138c11958e47e4240ede1d859e08911d))
* trace-review: 1 finding(s) for trace `368a89d2` (session: robotsix-invest · audit-20261118T082542Z-9934f87e) (20261118T094311Z-trace-review-1-finding-s-for-trace-368a8-3188) ([#3628](https://github.com/damien-robotsix/robotsix-mill/issues/3628)) ([ef53afd](https://github.com/damien-robotsix/robotsix-mill/commit/ef53afd063915a0a67ceafce75bb89fc45357e23))


### Documentation

* trace-review: 1 finding(s) for trace `790d3e9f` (session: robotsix-invest · 20261117T112718Z-scrutiny-pass-on-alpaca-tools-per-tool-h-cbb2) (20261118T094205Z-trace-review-1-finding-s-for-trace-790d3-726a) ([#3627](https://github.com/damien-robotsix/robotsix-mill/issues/3627)) ([efe11ef](https://github.com/damien-robotsix/robotsix-mill/commit/efe11eff5d343596abd23fb0a4221afd2d2b9d38))

## [0.25.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.24.2...v0.25.0) (2026-11-15)


### Features

* implement: don't block on deferred items that are only sandbox-unrunnable verification steps (e.g. `docker build`) when CI covers them (20261115T125237Z-implement-don-t-block-on-deferred-items-3fd8) ([#3624](https://github.com/damien-robotsix/robotsix-mill/issues/3624)) ([bc71a58](https://github.com/damien-robotsix/robotsix-mill/commit/bc71a58d714ded25fc035bfc884ea9e3e6a7799d))

## [0.24.2](https://github.com/damien-robotsix/robotsix-mill/compare/v0.24.1...v0.24.2) (2026-11-15)


### Bug Fixes

* ci_fix: out-of-scope CI failure — ci / Tests, Security audit (20261115T041417Z-ci-fix-out-of-scope-ci-failure-ci-tests-f16b) ([#3621](https://github.com/damien-robotsix/robotsix-mill/issues/3621)) ([4f617aa](https://github.com/damien-robotsix/robotsix-mill/commit/4f617aa37afdaae8d0461f5e778adde6974a360b))
* trace-review: 1 finding(s) for trace `c9017cea` (session: robotsix-file-hub · 20261114T093013Z-ci-failure-ci-on-main-b255) (20261115T033936Z-trace-review-1-finding-s-for-trace-c9017-d1f6) ([#3620](https://github.com/damien-robotsix/robotsix-mill/issues/3620)) ([6b869e7](https://github.com/damien-robotsix/robotsix-mill/commit/6b869e74126d6dbd485fe79fa8f8d9736adc449a))
* trace-review: 2 finding(s) for trace `35dfaf12` (session: robotsix-chat · completeness_check-20261114T210347Z-9b402b1e) (20261115T033833Z-trace-review-2-finding-s-for-trace-35dfa-1c09) ([#3618](https://github.com/damien-robotsix/robotsix-mill/issues/3618)) ([a6f4c00](https://github.com/damien-robotsix/robotsix-mill/commit/a6f4c0039af32748aab4e40045f746a9f2676966))
* trace-review: 3 finding(s) for trace `5952f407` (session: robotsix-mill · config_sync-20261114T221044Z-76cc5f85) (20261115T033903Z-trace-review-3-finding-s-for-trace-5952f-5f1c) ([#3619](https://github.com/damien-robotsix/robotsix-mill/issues/3619)) ([428a38d](https://github.com/damien-robotsix/robotsix-mill/commit/428a38d51fd22d3567c86e46bacd52daba25c4f0))

## [0.24.1](https://github.com/damien-robotsix/robotsix-mill/compare/v0.24.0...v0.24.1) (2026-11-12)


### Bug Fixes

* trace-review: 2 finding(s) for trace `fc88fc4e` (session: robotsix-modules · bc_check-20261112T192722Z-94435b84) (20261112T202822Z-trace-review-2-finding-s-for-trace-fc88f-10f1) ([#3612](https://github.com/damien-robotsix/robotsix-mill/issues/3612)) ([b1d9b1d](https://github.com/damien-robotsix/robotsix-mill/commit/b1d9b1d295a486e6e0c78735c7f4b515aa6b9366))

## [0.24.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.23.3...v0.24.0) (2026-11-10)


### Features

* module_curator: run a repo-wide stale-path sweep in the reorg child's implement/review step so old paths in non-Python files do not need follow-up tickets (20261110T111702Z-module-curator-run-a-repo-wide-stale-pat-9a46) ([#3608](https://github.com/damien-robotsix/robotsix-mill/issues/3608)) ([c5dfdb7](https://github.com/damien-robotsix/robotsix-mill/commit/c5dfdb7a9cdc4ae826555ca7cf660a7114451e89))

## [0.23.3](https://github.com/damien-robotsix/robotsix-mill/compare/v0.23.2...v0.23.3) (2026-11-10)


### Bug Fixes

* bespoke:component-security-audit/website interrupted by process restart again (2× in ~5h, latest 2026-11-10 03:31) (20261110T041836Z-bespoke-component-security-audit-website-2b90) ([#3607](https://github.com/damien-robotsix/robotsix-mill/issues/3607)) ([954ef24](https://github.com/damien-robotsix/robotsix-mill/commit/954ef241ec2e7ba65c8a7ceaed8ab63d0eb327d5))
* ci_fix: the merged-fix recheck guard should decide by commit ancestry (is the fix's merge commit in head_sha?), not by whether the run started before the merge (20261109T233041Z-ci-fix-the-merged-fix-recheck-guard-shou-c4bf) ([#3601](https://github.com/damien-robotsix/robotsix-mill/issues/3601)) ([9527bb2](https://github.com/damien-robotsix/robotsix-mill/commit/9527bb23cca34db1d9a1a3cfb1b3f86e7d0cea64))
* module size: verify import paths and re-exports after module_size splits (20261110T024557Z-module-size-verify-import-paths-and-re-e-2ac5) ([#3606](https://github.com/damien-robotsix/robotsix-mill/issues/3606)) ([c723b6f](https://github.com/damien-robotsix/robotsix-mill/commit/c723b6faa892264b2d9d84c48add604542ec5b68))
* retrospect: skip the LLM pass for ci-source tickets force-closed by ci-stale-gate / ci-auto-close (20261109T210134Z-retrospect-skip-the-llm-pass-for-ci-sour-644d) ([#3598](https://github.com/damien-robotsix/robotsix-mill/issues/3598)) ([6b212ca](https://github.com/damien-robotsix/robotsix-mill/commit/6b212caff5700c3ce9e9202b352f25dfef01e092))


### Documentation

* module size: check test coverage and documentation drift after module_size splits (20261110T024557Z-module-size-check-test-coverage-and-docu-515e) ([#3605](https://github.com/damien-robotsix/robotsix-mill/issues/3605)) ([9692e34](https://github.com/damien-robotsix/robotsix-mill/commit/9692e348c0486ba3d433af4f4680467cd8d25046))

## [0.23.2](https://github.com/damien-robotsix/robotsix-mill/compare/v0.23.1...v0.23.2) (2026-11-07)


### Bug Fixes

* ci_fix: out-of-scope CI failure — docker-pr-scan-proxy / Scan (20261106T083839Z-ci-fix-out-of-scope-ci-failure-docker-pr-5ca3) ([#3592](https://github.com/damien-robotsix/robotsix-mill/issues/3592)) ([7af0669](https://github.com/damien-robotsix/robotsix-mill/commit/7af06696df3bec63f5d6a6e262ba3edd8613875b))
* trace-review: 1 finding(s) for trace `ce09ea0e` (session: robotsix-chat · 20261106T231736Z-module-size-split-src-robotsix-chat-repo-b9d2) (20261107T033609Z-trace-review-1-finding-s-for-trace-ce09e-346d) ([#3594](https://github.com/damien-robotsix/robotsix-mill/issues/3594)) ([6e48117](https://github.com/damien-robotsix/robotsix-mill/commit/6e4811701fc0ddd70dbd1aac5a8a847cac315d0f))

## [0.23.1](https://github.com/damien-robotsix/robotsix-mill/compare/v0.23.0...v0.23.1) (2026-11-05)


### Bug Fixes

* refine: a fast-path auto-approve APPROVE verdict must be final, not re-judged by a second LLM auto-approve in _resolve_next_state (20261105T161618Z-refine-a-fast-path-auto-approve-approve-8f1d) ([#3589](https://github.com/damien-robotsix/robotsix-mill/issues/3589)) ([c5232c8](https://github.com/damien-robotsix/robotsix-mill/commit/c5232c8b652cf716a971a01f30cb4bb4b236a572))

## [0.23.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.22.1...v0.23.0) (2026-11-04)


### Features

* ci source: skip or auto-close `CI failure: <workflow> on <branch>` tickets when the workflow file is gone at branch HEAD or a newer run is green (20261104T180924Z-ci-source-skip-or-auto-close-ci-failure-7afb) ([#3584](https://github.com/damien-robotsix/robotsix-mill/issues/3584)) ([bf210f6](https://github.com/damien-robotsix/robotsix-mill/commit/bf210f6e60c3664d73261ea2cf2155a193b10f48))
* ci_fix_dependency: detect a recurring out-of-scope failure signature and require a recurrence guard instead of re-applying the same revert (20261104T140017Z-ci-fix-dependency-detect-a-recurring-out-1761) ([#3577](https://github.com/damien-robotsix/robotsix-mill/issues/3577)) ([b471aee](https://github.com/damien-robotsix/robotsix-mill/commit/b471aee281ddd48cca44999ea74b0901fea88c79))


### Bug Fixes

* audit: dedup gap_ids regardless of token order (`ci_dart_format_gate` vs `dart_format_ci_gate` filed twice) (20261104T140519Z-audit-dedup-gap-ids-regardless-of-token-d4ef) ([#3579](https://github.com/damien-robotsix/robotsix-mill/issues/3579)) ([a08cb5a](https://github.com/damien-robotsix/robotsix-mill/commit/a08cb5a48b091d93b0a8198d0861ac57312c932a))
* ci_fix: count a failure as in-scope when the failing CI step was added by the ticket's own diff (20261104T140519Z-ci-fix-count-a-failure-as-in-scope-when-e140) ([#3580](https://github.com/damien-robotsix/robotsix-mill/issues/3580)) ([4d91d5e](https://github.com/damien-robotsix/robotsix-mill/commit/4d91d5e01ec52c77e0fbccb780a12fdfdde8258a))
* ci_fix: stop filing self-reported 'fixed/close/ignore' completion notes as new draft tickets; record them on the originating ticket instead (20261104T180937Z-ci-fix-stop-filing-self-reported-fixed-c-a5e8) ([#3583](https://github.com/damien-robotsix/robotsix-mill/issues/3583)) ([1abc8ab](https://github.com/damien-robotsix/robotsix-mill/commit/1abc8ab4de449be4e039720097f92f2f9b30ca6d))
* implement/delivery: record 'already satisfied at base' as its own outcome and short-circuit remediation tickets whose deliverable already exists (20261104T140017Z-implement-delivery-record-already-satisf-e199) ([#3578](https://github.com/damien-robotsix/robotsix-mill/issues/3578)) ([81a4d3a](https://github.com/damien-robotsix/robotsix-mill/commit/81a4d3a7343f4dc35e7de6712f0fbf6f9fe7c935))
* refine/fast-path: detect operator-only prerequisites in draft specs and route to human_issue_approval instead of auto-approving into implement (20261104T155613Z-refine-fast-path-detect-operator-only-pr-88c7) ([#3582](https://github.com/damien-robotsix/robotsix-mill/issues/3582)) ([e9e9308](https://github.com/damien-robotsix/robotsix-mill/commit/e9e93084407d53dc21084bb2911a16e2b237aecb))

## [0.22.1](https://github.com/damien-robotsix/robotsix-mill/compare/v0.22.0...v0.22.1) (2026-11-02)


### Bug Fixes

* ci_fix agent: stop filing 'Agent report:' / 'DONE:' progress notes as board tickets on the target repo (20261031T221127Z-ci-fix-agent-stop-filing-agent-report-do-0c9f) ([#3572](https://github.com/damien-robotsix/robotsix-mill/issues/3572)) ([03062df](https://github.com/damien-robotsix/robotsix-mill/commit/03062dfc32496e364c3fdcefaaf04da204586d67))
* **ci_fix:** never park a dependency-audit failure as non-code-fixable ([#3570](https://github.com/damien-robotsix/robotsix-mill/issues/3570)) ([be4c267](https://github.com/damien-robotsix/robotsix-mill/commit/be4c267f597997e7b10052fcc7ef2cc06945afea))
* refine: don't treat the CI log tail in source=ci tickets as a 'prescriptive spec' (stop skipping refine and auto-approving empty specs) (20261101T122020Z-refine-don-t-treat-the-ci-log-tail-in-so-bba9) ([#3573](https://github.com/damien-robotsix/robotsix-mill/issues/3573)) ([74151b1](https://github.com/damien-robotsix/robotsix-mill/commit/74151b10b65a3bfab6729b28ecfce61dc0c55daa))

## [0.22.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.21.1...v0.22.0) (2026-11-01)


### Features

* forge parity: GitLab adapter lacks read_repo_file / list_repo_files (fleet file tools blind on GitLab repos) (20261031T171156Z-forge-parity-gitlab-adapter-lacks-read-r-014a) ([#3539](https://github.com/damien-robotsix/robotsix-mill/issues/3539)) ([72fcd22](https://github.com/damien-robotsix/robotsix-mill/commit/72fcd222598d202973df756dbe64768484ef071f))
* forge_parity: GitLab adapter lacks get_authenticated_user_login / get_repo_description / head_check_runs (20261031T195224Z-forge-parity-gitlab-adapter-lacks-get-au-3e8e) ([#3546](https://github.com/damien-robotsix/robotsix-mill/issues/3546)) ([9057a7a](https://github.com/damien-robotsix/robotsix-mill/commit/9057a7a2c61c9daec344e0c0c42345cffcb7e4d6))


### Bug Fixes

* ci source: attach the failing job/step's error lines instead of the last 20k chars of the whole run log (20261030T132322Z-ci-source-attach-the-failing-job-step-s-43e6) ([#3554](https://github.com/damien-robotsix/robotsix-mill/issues/3554)) ([fb3a917](https://github.com/damien-robotsix/robotsix-mill/commit/fb3a917c689c6ff55f815c84e08e39ecb13018e4))
* ci_fix: don't spawn a new out-of-scope dependency ticket when a ci_fp-matching fix just merged — re-run CI on the parent's head instead (20261031T145555Z-ci-fix-don-t-spawn-a-new-out-of-scope-de-8ba4) ([#3537](https://github.com/damien-robotsix/robotsix-mill/issues/3537)) ([a6476ed](https://github.com/damien-robotsix/robotsix-mill/commit/a6476eda8ce0052c69c78953b8d92778bc5f3cfc))
* ci_fix: out-of-scope CI failure — docker-pr-scan-mill / Scan, ci / Tests, Security audit (20261031T091439Z-ci-fix-out-of-scope-ci-failure-docker-pr-bd92) ([#3532](https://github.com/damien-robotsix/robotsix-mill/issues/3532)) ([7fd253c](https://github.com/damien-robotsix/robotsix-mill/commit/7fd253cfbf20250270fd0ea4228d97c254851646))
* component-security-audit: missing HTTP security headers, unguarded web_fetch SSRF sink, legacy flat openrouter_api_key fallback (20261031T142025Z-component-security-audit-missing-http-se-1ae6) [WIP] ([#3561](https://github.com/damien-robotsix/robotsix-mill/issues/3561)) ([d658e6b](https://github.com/damien-robotsix/robotsix-mill/commit/d658e6b560f87b636fde587fce90a1323b352ef4))
* forge parity: GitLab adapter lacks get_workflow_file / list_path_commits_since (stale-CI gate inert on GitLab) (20261031T171156Z-forge-parity-gitlab-adapter-lacks-get-wo-dd50) ([#3538](https://github.com/damien-robotsix/robotsix-mill/issues/3538)) ([a87bea6](https://github.com/damien-robotsix/robotsix-mill/commit/a87bea67b6353d9727d2572b974d0c62b90d6ff8))
* forge parity: GitLab adapter lacks list_tag_workflow_runs (tag pipeline runs invisible) (20261031T171156Z-forge-parity-gitlab-adapter-lacks-list-t-f1ad) ([#3541](https://github.com/damien-robotsix/robotsix-mill/issues/3541)) ([6889c05](https://github.com/damien-robotsix/robotsix-mill/commit/6889c056db5b1118622da5fc5a87f557c2b2d0fc))
* forge_parity: GitLab adapter lacks commit_ci_conclusion (20261031T195219Z-forge-parity-gitlab-adapter-lacks-commit-2880) ([#3545](https://github.com/damien-robotsix/robotsix-mill/issues/3545)) ([d6f58eb](https://github.com/damien-robotsix/robotsix-mill/commit/d6f58ebd28b2349578bf4544c712ad9a955fb7ae))
* implement agent prompt: never write substitute test runners or stubs when pytest/ruff is missing — report 'skipped: missing tool' (20261101T094248Z-implement-agent-prompt-never-write-subst-f6fb) ([#3555](https://github.com/damien-robotsix/robotsix-mill/issues/3555)) ([626ace4](https://github.com/damien-robotsix/robotsix-mill/commit/626ace4635a591206cc90b9d5481ceffff75615e))
* **merge:** skip the full re-poll of an unchanged parked HUMAN_MR_APPROVAL PR ([#3550](https://github.com/damien-robotsix/robotsix-mill/issues/3550)) ([1684fef](https://github.com/damien-robotsix/robotsix-mill/commit/1684fef7c9f1b261dc7ad91c3056068e890f3035))
* module_curator: re-check docs/modules.yaml on HEAD before implementing an `unclassified:<path>` ticket, and stop follow-up tickets from treating a "no change needed" close as "nothing delivered" (20261101T191900Z-module-curator-re-check-docs-modules-yam-6013) ([#3559](https://github.com/damien-robotsix/robotsix-mill/issues/3559)) ([b8c4148](https://github.com/damien-robotsix/robotsix-mill/commit/b8c414803a09287da0533e622b4f051d0491ff6d))
* scope-triage: stop the repo awareness gate from rejecting CI-failure tickets because the log tail contains `robotsix-mill[bot]` (20261030T132320Z-scope-triage-stop-the-repo-awareness-gat-6099) ([#3527](https://github.com/damien-robotsix/robotsix-mill/issues/3527)) ([6500c97](https://github.com/damien-robotsix/robotsix-mill/commit/6500c97d6e40ad7550470968c8b45881ba58859e))
* trace-review: 1 finding(s) for trace `8f5b0e91` (session: robotsix-mill · 20261031T142025Z-component-security-audit-missing-http-se-1ae6) (20261101T193915Z-trace-review-1-finding-s-for-trace-8f5b0-be22) ([#3560](https://github.com/damien-robotsix/robotsix-mill/issues/3560)) ([8073da6](https://github.com/damien-robotsix/robotsix-mill/commit/8073da648519c6f2e907850dc5eb471e453cd176))
* trace-review: 1 finding(s) for trace `b0644354` (session: robotsix-central-deploy · 20261031T133721Z-component-security-audit-chat-volume-fil-365c) (20261101T193950Z-trace-review-1-finding-s-for-trace-b0644-320a) ([#3562](https://github.com/damien-robotsix/robotsix-mill/issues/3562)) ([6415fde](https://github.com/damien-robotsix/robotsix-mill/commit/6415fde36fc741e8902db8a23d7919ebb6c15a1e))
* trace-review: 1 finding(s) for trace `fdb0241e` (session: meta · meta-20261030T104836Z-a2bb4829) (20261030T123148Z-trace-review-1-finding-s-for-trace-fdb02-de26) ([#3526](https://github.com/damien-robotsix/robotsix-mill/issues/3526)) ([39d9049](https://github.com/damien-robotsix/robotsix-mill/commit/39d904938705a44a043502f4173c963559854d11))
* trace-review: file findings about mill's own stage behaviour on the robotsix-mill board (20261101T094304Z-trace-review-file-findings-about-mill-s-1c3b) ([#3556](https://github.com/damien-robotsix/robotsix-mill/issues/3556)) ([49d271f](https://github.com/damien-robotsix/robotsix-mill/commit/49d271fc994a1842a1623665eb1975e80757c195))


### Documentation

* Fix broken tests/test_implement.py link and stale test_implement.py path references after module-size splits (20261031T195844Z-fix-broken-tests-test-implement-py-link-4f43) ([#3547](https://github.com/damien-robotsix/robotsix-mill/issues/3547)) ([c671262](https://github.com/damien-robotsix/robotsix-mill/commit/c67126230eca6a56f4e483abe1401df9fd0906e5))

## [0.21.1](https://github.com/damien-robotsix/robotsix-mill/compare/v0.21.0...v0.21.1) (2026-10-30)


### Bug Fixes

* Retrospect AGENT.md follow-ups: append to an existing section instead of adding a duplicate heading (20261029T091523Z-retrospect-agent-md-follow-ups-append-to-43ce) ([#3519](https://github.com/damien-robotsix/robotsix-mill/issues/3519)) ([9e97c36](https://github.com/damien-robotsix/robotsix-mill/commit/9e97c36a3571ddab2d7682ff08d8f9dca4a4fc71))

## [0.21.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.20.0...v0.21.0) (2026-10-29)


### Features

* ci_monitor: watch tag-triggered release workflows, not only main — auto-mail's Release image job was red on v0.10.0/v0.11.0/v0.11.1 unseen (20261028T153808Z-ci-monitor-watch-tag-triggered-release-w-380c) ([#3515](https://github.com/damien-robotsix/robotsix-mill/issues/3515)) ([509c56d](https://github.com/damien-robotsix/robotsix-mill/commit/509c56da27c6c17a03b24b9cd13bbca88f813117))


### Bug Fixes

* **ci-auto-close:** a green workflow_dispatch on the failing head closes main tickets too ([#3518](https://github.com/damien-robotsix/robotsix-mill/issues/3518)) ([1938194](https://github.com/damien-robotsix/robotsix-mill/commit/1938194882fc092dee31a9fce5a33e0b31c03d81))
* forge: surface a missing App `checks`/`statuses` read permission instead of silently treating private-repo check-runs as absent (20261029T073241Z-forge-surface-a-missing-app-checks-statu-3e16) ([#3517](https://github.com/damien-robotsix/robotsix-mill/issues/3517)) ([c6e724f](https://github.com/damien-robotsix/robotsix-mill/commit/c6e724f5654ecb4a3066e684661b95259f1ea44b))
* **forge:** fetch check-run annotations from the annotations endpoint ([#3514](https://github.com/damien-robotsix/robotsix-mill/issues/3514)) ([77fde3d](https://github.com/damien-robotsix/robotsix-mill/commit/77fde3d28ea73933871b43d7d2d915b223b3185b))
* merge stage: when mergeable_state=blocked with green checks, diff required status contexts (incl. app id) against head check-runs and name the renamed/removed context (20261028T113626Z-merge-stage-when-mergeable-state-blocked-3948) ([#3510](https://github.com/damien-robotsix/robotsix-mill/issues/3510)) ([ec03fb0](https://github.com/damien-robotsix/robotsix-mill/commit/ec03fb098c543a933d4ce7fc976268fdea0e6e89))
* scope-triage: read the full per-file diff before ESCALATE instead of deciding from a truncated summary (20261029T065026Z-scope-triage-read-the-full-per-file-diff-81c5) ([#3516](https://github.com/damien-robotsix/robotsix-mill/issues/3516)) ([9314aa2](https://github.com/damien-robotsix/robotsix-mill/commit/9314aa2f2c0dd2ed261470f759e6039e5a265b2d))

## [0.20.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.19.1...v0.20.0) (2026-10-28)


### Features

* An operator answer that requires a code change has no path back to implement (awaiting_user_reply -&gt; ready is forbidden; /answer only re-reviews) (20261026T140450Z-an-operator-answer-that-requires-a-code-3d70) ([#3470](https://github.com/damien-robotsix/robotsix-mill/issues/3470)) ([69d5add](https://github.com/damien-robotsix/robotsix-mill/commit/69d5add6308d5b56ced9b8f413a20ef50716eeee))
* ci source / refine: close stale 'CI failure: &lt;workflow&gt; on main' tickets (green-since, stale-run, upstream-only checks) before they reach ready (20261027T110906Z-ci-source-refine-close-stale-ci-failure-dca6) ([#3490](https://github.com/damien-robotsix/robotsix-mill/issues/3490)) ([f5d23a3](https://github.com/damien-robotsix/robotsix-mill/commit/f5d23a37c264e081fb37df0d9f5cab6091b53415))
* ci source + ci_fix: put the failing step's log in the ticket body and remediate uv-audit transitive CVEs deterministically with uv lock --upgrade-package (20261027T132317Z-ci-source-ci-fix-put-the-failing-step-s-7363) ([#3493](https://github.com/damien-robotsix/robotsix-mill/issues/3493)) ([e430f24](https://github.com/damien-robotsix/robotsix-mill/commit/e430f24e4e6f01441596e44cb69ad438348a2ccc))
* ci_fix-spawned dependency tickets: carry the failing run's log evidence and let review read CI logs instead of asking a human (20261028T040029Z-ci-fix-spawned-dependency-tickets-carry-1001) ([#3505](https://github.com/damien-robotsix/robotsix-mill/issues/3505)) ([48e5173](https://github.com/damien-robotsix/robotsix-mill/commit/48e5173244b56c6c2310e3970b7cd32ca6a93c4d))
* ci_fix: classify 'Dependency graph / code scanning not enabled' failures as repo_setting_block (name the setting, escalate once, no auto-resume) (20261027T114141Z-ci-fix-classify-dependency-graph-code-sc-55d4) ([#3491](https://github.com/damien-robotsix/robotsix-mill/issues/3491)) ([a9804dc](https://github.com/damien-robotsix/robotsix-mill/commit/a9804dc051d2d6bfc936ede7729e1c133f581243))
* Deviation from an OPERATOR APPROVAL CONSTRAINT must pause (ask_user) or fail review, never ship self-justified (9ad3 pinned 54 commits below the floor) (20261027T071007Z-deviation-from-an-operator-approval-cons-b589) ([#3485](https://github.com/damien-robotsix/robotsix-mill/issues/3485)) ([05dcca4](https://github.com/damien-robotsix/robotsix-mill/commit/05dcca4ec61eea8eccf239b2e7a10c87e4f31e8a))
* review/implement: read-only cross-repo file access for registered fleet repos so standards tickets verify cited workflows instead of asking a human (20261028T043508Z-review-implement-read-only-cross-repo-fi-253e) ([#3508](https://github.com/damien-robotsix/robotsix-mill/issues/3508)) ([855cafd](https://github.com/damien-robotsix/robotsix-mill/commit/855cafd77e77952b45f1957cfa0e9a87b7525382))
* sandbox: ship actionlint + zizmor + uvx and match the repo's uv pin so workflow changes can be linted before review; report missing linters as a blocking skipped result (20261027T231008Z-sandbox-ship-actionlint-zizmor-uvx-and-m-af72) ([#3499](https://github.com/damien-robotsix/robotsix-mill/issues/3499)) ([7a03364](https://github.com/damien-robotsix/robotsix-mill/commit/7a033644be49ff7c0e9592bd61b407e8ff877d51))


### Bug Fixes

* Auto-unblock after an out-of-scope CI-fix dependency sends the ticket back to draft and re-gates it at human_issue_approval (20261026T180024Z-auto-unblock-after-an-out-of-scope-ci-fi-a1e7) ([#3474](https://github.com/damien-robotsix/robotsix-mill/issues/3474)) ([7c0dc93](https://github.com/damien-robotsix/robotsix-mill/commit/7c0dc93914f0c3315afe29d66192000ac0567341))
* ci_fix: dedup out-of-scope 'startup_failure, pre-existing' report tickets per run id and route reusable-workflow causes to the github-workflows board (20261027T132316Z-ci-fix-dedup-out-of-scope-startup-failur-07cf) ([#3492](https://github.com/damien-robotsix/robotsix-mill/issues/3492)) ([375fbbb](https://github.com/damien-robotsix/robotsix-mill/commit/375fbbbc9fb9f97d74d85fa50213476c5fb582ed))
* deliver: on push 403 'denied to robotsix-mill[bot]' invalidate the cached installation token and retry once before blocking (20261027T080936Z-deliver-on-push-403-denied-to-robotsix-m-41b2) ([#3486](https://github.com/damien-robotsix/robotsix-mill/issues/3486)) ([8119b8a](https://github.com/damien-robotsix/robotsix-mill/commit/8119b8a05dfa5d40e8adc90aa7cb6d6ff89926cf))
* Feed the human_issue_approval -&gt; ready transition note (operator approval constraints) to implement and review (20261027T041356Z-feed-the-human-issue-approval-ready-tran-eb6c) ([#3482](https://github.com/damien-robotsix/robotsix-mill/issues/3482)) ([0603a13](https://github.com/damien-robotsix/robotsix-mill/commit/0603a138e3200a2cc8474bd8c3344be78076f95b))
* **forge:** a check run with a conclusion and completed_at is finished even at status in_progress ([#3463](https://github.com/damien-robotsix/robotsix-mill/issues/3463)) ([ab56ad6](https://github.com/damien-robotsix/robotsix-mill/commit/ab56ad64292a0bc39728eb6a8612a8578b700d2b))
* GitHub billing block missed: the 'registered no check-run' synthesised failure carries annotations=[] so classify_ci_run never sees the spending-limit text (20261027T000401Z-github-billing-block-missed-the-register-45b8) ([#3479](https://github.com/damien-robotsix/robotsix-mill/issues/3479)) ([c001d01](https://github.com/damien-robotsix/robotsix-mill/commit/c001d0183d360b6deff42c684bea50923853eb6d))
* Make approval-constraint pin enforcement fail closed when the ancestry lookup cannot run (20261027T081459Z-make-approval-constraint-pin-enforcement-5204) ([#3487](https://github.com/damien-robotsix/robotsix-mill/issues/3487)) ([8e272aa](https://github.com/damien-robotsix/robotsix-mill/commit/8e272aa795e52058ddf30d16ce41fb52066dfb2f))
* meta pass: file extraction drafts on the receiving repo's board (target_repo_id), not the unimplementable `meta` board (20261027T063547Z-meta-pass-file-extraction-drafts-on-the-4c81) ([#3484](https://github.com/damien-robotsix/robotsix-mill/issues/3484)) ([c640ca9](https://github.com/damien-robotsix/robotsix-mill/commit/c640ca942ca9cc241518e6de5e5b7ab581459302))
* Production sandboxes run from the mill image (sandbox_image pin), so [#3499](https://github.com/damien-robotsix/robotsix-mill/issues/3499)'s lint tools never reached them: install actionlint/zizmor/uvx in the main Dockerfile + startup tool-inventory check (20261028T011900Z-production-sandboxes-run-from-the-mill-i-d1b1) ([#3501](https://github.com/damien-robotsix/robotsix-mill/issues/3501)) ([89654ce](https://github.com/damien-robotsix/robotsix-mill/commit/89654ce56fe829b9045cb3e72304e79886d13182))
* refine: don't take the 'prescriptive spec — code blocks' shortcut on ci-source tickets whose only fence is the CI log tail (20261028T004025Z-refine-don-t-take-the-prescriptive-spec-2195) ([#3500](https://github.com/damien-robotsix/robotsix-mill/issues/3500)) ([e2f0872](https://github.com/damien-robotsix/robotsix-mill/commit/e2f08728c8bd7db7f2e883c08765b5fc4e3c0414))
* Review-spawned follow-up tickets land on the `meta` board instead of the parent's board (20261026T123209Z-review-spawned-follow-up-tickets-land-on-fcb1) ([#3468](https://github.com/damien-robotsix/robotsix-mill/issues/3468)) ([0d38f3e](https://github.com/damien-robotsix/robotsix-mill/commit/0d38f3ec85983be6de561a73e8bc3320dc646aab))
* **review:** drop gate-era escalation comments from the review prior-context ([#3462](https://github.com/damien-robotsix/robotsix-mill/issues/3462)) ([8b271f8](https://github.com/damien-robotsix/robotsix-mill/commit/8b271f8e1353e8c4968ee4e7b8b451a73b8631c2))
* Run the merge stage on its own lane (not behind the implement concurrency gate) and let merge-now act on a mergeable implement_complete ticket (20261027T145057Z-run-the-merge-stage-on-its-own-lane-not-65a3) ([#3496](https://github.com/damien-robotsix/robotsix-mill/issues/3496)) ([da44eaa](https://github.com/damien-robotsix/robotsix-mill/commit/da44eaa569a9c1ad780d8c080a2e964391dcbf9c))
* Sandboxes run a stale `:main` tag after digest-based deploys: resolve sandbox_image to the running mill digest (or pull the tag) instead of trusting the host's cached tag (20261028T040149Z-sandboxes-run-a-stale-main-tag-after-dig-5ee7) ([#3507](https://github.com/damien-robotsix/robotsix-mill/issues/3507)) ([d4c486b](https://github.com/damien-robotsix/robotsix-mill/commit/d4c486b235e4d104eddb09a4f5eee08548e966e5))
* Scanner rollup epics are created even when a pass files zero children, leaving empty 'Rollup: &lt;source&gt;' epics open forever (20261026T232332Z-scanner-rollup-epics-are-created-even-wh-0d50) ([#3478](https://github.com/damien-robotsix/robotsix-mill/issues/3478)) ([5f895de](https://github.com/damien-robotsix/robotsix-mill/commit/5f895de38d65cf36615b3270b273b2d31e8469a3))
* scope-triage ESCALATE re-blocks a resumed ticket identically: the gate reads the spec only, never the resume note or comments (20261026T132358Z-scope-triage-escalate-re-blocks-a-resume-e890) ([#3469](https://github.com/damien-robotsix/robotsix-mill/issues/3469)) ([b079927](https://github.com/damien-robotsix/robotsix-mill/commit/b07992779cd43a0ee8a589e626618b20bd2a8c81))
* scope-triage prompt: name the JSON key `action` explicitly — first generation returns `verdict` and fails ScopeTriageVerdict validation (20261026T195253Z-scope-triage-prompt-name-the-json-key-ac-46b5) ([#3476](https://github.com/damien-robotsix/robotsix-mill/issues/3476)) ([b62b072](https://github.com/damien-robotsix/robotsix-mill/commit/b62b0725400f82004c9f280e327f0e3e46d099c8))
* scope-triage repo-awareness gate rejects a correctly-boarded ticket because its text uses mill vocabulary (20261026T123209Z-scope-triage-repo-awareness-gate-rejects-0567) ([#3467](https://github.com/damien-robotsix/robotsix-mill/issues/3467)) ([b21ea72](https://github.com/damien-robotsix/robotsix-mill/commit/b21ea72db17b43487a8a9a4f7eaf492567055bab))
* survey runner: file per-repo companion tickets (and their rollup epic) on the board of the repo the evidence names, not the surveyed repo's board (20261028T025441Z-survey-runner-file-per-repo-companion-ti-5ac8) ([#3502](https://github.com/damien-robotsix/robotsix-mill/issues/3502)) ([4b97ed4](https://github.com/damien-robotsix/robotsix-mill/commit/4b97ed41486ae891d98848a7875fd852e327517f))
* trace-review runner: file findings about mill stages/sandbox/prompts on the mill board (trace_review_target_repo_id), not on the inspected session's board (20261027T231009Z-trace-review-runner-file-findings-about-f02d) ([#3498](https://github.com/damien-robotsix/robotsix-mill/issues/3498)) ([d844ef7](https://github.com/damien-robotsix/robotsix-mill/commit/d844ef7713b3ca634b3b10e4f49c0d3557878b9a))
* trace-review: 1 finding(s) for trace `1325b8df` (session: robotsix-mill · 20261027T132317Z-triage-boilerplate-runner-file-findings-724b) (20261027T223612Z-trace-review-1-finding-s-for-trace-1325b-49fa) ([#3497](https://github.com/damien-robotsix/robotsix-mill/issues/3497)) ([08b86c1](https://github.com/damien-robotsix/robotsix-mill/commit/08b86c107752eecf89fcecc58a0f1b06e45ab12c))
* trace-review: 1 finding(s) for trace `bffbb10a` (session: robotsix-mill · 20261026T180024Z-auto-unblock-after-an-out-of-scope-ci-fi-a1e7) (20261026T193842Z-trace-review-1-finding-s-for-trace-bffbb-0ccd) ([#3475](https://github.com/damien-robotsix/robotsix-mill/issues/3475)) ([df48946](https://github.com/damien-robotsix/robotsix-mill/commit/df48946e88dcfed82f932d684f8bd3de24d74062))
* triage_boilerplate runner: file findings on the owning board (mill / github-workflows) as implementable checks, not on the scanned repo's board (20261027T132317Z-triage-boilerplate-runner-file-findings-724b) ([#3494](https://github.com/damien-robotsix/robotsix-mill/issues/3494)) ([94753f6](https://github.com/damien-robotsix/robotsix-mill/commit/94753f6d0a694f6a4db91a18728ecacc0ba974f8))
* upstream-only CI check: detect empty caller inputs/secrets (e.g. `app-id:` blank at create-github-app-token) and classify as repo_setting_block, not reusable-internal (20261028T075528Z-upstream-only-ci-check-detect-empty-call-6d07) ([#3509](https://github.com/damien-robotsix/robotsix-mill/issues/3509)) ([90c6fac](https://github.com/damien-robotsix/robotsix-mill/commit/90c6fac910db4d8d31b78f054c1fdcdffd912713))
* Wrap remaining git_ops.push sites in push_with_token_retry (ci_fix, roadmap_sync_runner) (20261027T085502Z-wrap-remaining-git-ops-push-sites-in-pus-08c5) ([#3488](https://github.com/damien-robotsix/robotsix-mill/issues/3488)) ([1119a09](https://github.com/damien-robotsix/robotsix-mill/commit/1119a0989c6bd97bbeaa872d3c0f944483251d93))


### Documentation

* AGENT.md: CI workflows — Every workflow job that runs its own steps declares `timeout-minutes` next to i… (20261028T040013Z-agent-md-ci-workflows-every-workflow-job-a689) ([#3506](https://github.com/damien-robotsix/robotsix-mill/issues/3506)) ([2d78bd9](https://github.com/damien-robotsix/robotsix-mill/commit/2d78bd9d32a7ca45a64abf0b8bb773b3f3b59189))

## [0.19.1](https://github.com/damien-robotsix/robotsix-mill/compare/v0.19.0...v0.19.1) (2026-10-26)


### Bug Fixes

* Epic re-eval: stop the serial follow-up loop (near-identical children re-filed after each no-delivery close) (20261025T134514Z-epic-re-eval-stop-the-serial-follow-up-l-53ff) ([#3450](https://github.com/damien-robotsix/robotsix-mill/issues/3450)) ([09c013c](https://github.com/damien-robotsix/robotsix-mill/commit/09c013cf694a4a67799f618e2b329c7206842f63))
* **forge:** fall back to the forge token when forge_repo_create_token 401s ([#3448](https://github.com/damien-robotsix/robotsix-mill/issues/3448)) ([7e45ee3](https://github.com/damien-robotsix/robotsix-mill/commit/7e45ee374dbe06bc4334a0ffa31e43b6e70bd4ec))
* run_health follow-up drafts never appear in recent-proposals (2 passes) while repo_description_sync keeps erroring on robotsix-mill (4×) (20261025T213818Z-run-health-follow-up-drafts-never-appear-7348) ([#3454](https://github.com/damien-robotsix/robotsix-mill/issues/3454)) ([73572b8](https://github.com/damien-robotsix/robotsix-mill/commit/73572b8129ffbe05da92c0b70d4e6b7e618083c2))


### Documentation

* scm consolidation (3/3): migrate vcs/forge docs under docs/scm/ (20261025T172332Z-scm-consolidation-3-3-migrate-vcs-forge-076c) ([#3455](https://github.com/damien-robotsix/robotsix-mill/issues/3455)) ([9ded7e4](https://github.com/damien-robotsix/robotsix-mill/commit/9ded7e4802da106c93d89b4b0c5ac77a0986f373))

## [0.19.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.18.0...v0.19.0) (2026-10-24)


### Features

* module_size scan: emit one addressable child per finding with path, line and symbol counts (20261024T120008Z-module-size-scan-emit-one-addressable-ch-6260) ([#3444](https://github.com/damien-robotsix/robotsix-mill/issues/3444)) ([1a97248](https://github.com/damien-robotsix/robotsix-mill/commit/1a97248ee982371a3c2ea055101101ca13d596b9))

## [0.18.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.17.3...v0.18.0) (2026-10-24)


### Features

* Add a "Remove repo from mill" button (with confirmation) to the repo view (20261023T162555Z-add-a-remove-repo-from-mill-button-with-9d42) ([#3434](https://github.com/damien-robotsix/robotsix-mill/issues/3434)) ([b919c72](https://github.com/damien-robotsix/robotsix-mill/commit/b919c725d22fb8d4c4b7b04cc9c29dec277a9eef))


### Bug Fixes

* Bespoke periodic drafts: route each draft to its target repo's board (draft_repo_ids) instead of the host board (20261023T162255Z-bespoke-periodic-drafts-route-each-draft-a0b6) ([#3433](https://github.com/damien-robotsix/robotsix-mill/issues/3433)) ([1752a77](https://github.com/damien-robotsix/robotsix-mill/commit/1752a7781375b88cc8e7b53942eda493ef3f40b1))
* **implement:** drop gate-era comments from the implement feedback block ([#3429](https://github.com/damien-robotsix/robotsix-mill/issues/3429)) ([141c266](https://github.com/damien-robotsix/robotsix-mill/commit/141c26643d20e4e46c07e061ddac39c7a51938a4))
* **implement:** keep reference_files.json paths-only on every finalize path ([#3430](https://github.com/damien-robotsix/robotsix-mill/issues/3430)) ([ef57030](https://github.com/damien-robotsix/robotsix-mill/commit/ef57030fad153a1367576c325c9c39f3526ef035))
* Settings panel cannot be closed in robotsix-mill UI (20261023T162429Z-settings-panel-cannot-be-closed-in-robot-ad10) ([#3432](https://github.com/damien-robotsix/robotsix-mill/issues/3432)) ([1e6acb6](https://github.com/damien-robotsix/robotsix-mill/commit/1e6acb627e4bb478b69f58c3571f01f9008ae4f2))
* trace-review: 1 finding(s) for trace `4e522846` (session: meta · meta-20261024T002204Z-4de8e2a1) (20261024T032458Z-trace-review-1-finding-s-for-trace-4e522-d107) ([#3440](https://github.com/damien-robotsix/robotsix-mill/issues/3440)) ([fc6c2da](https://github.com/damien-robotsix/robotsix-mill/commit/fc6c2da90299728affbe922ad1e320fb0b5fcf99))
* trace-review: 2 finding(s) for trace `7a080891` (session: robotsix-mill · 20261023T162555Z-add-a-remove-repo-from-mill-button-with-9d42) (20261023T221755Z-trace-review-2-finding-s-for-trace-7a080-d995) ([#3435](https://github.com/damien-robotsix/robotsix-mill/issues/3435)) ([0a23112](https://github.com/damien-robotsix/robotsix-mill/commit/0a231122d213a5d7b7ec503ee6731d76609bd936))


### Documentation

* trace-review: 2 finding(s) for trace `f8a4e18a` (session: robotsix-mill · 20261023T162255Z-bespoke-periodic-drafts-route-each-draft-a0b6) (20261023T221930Z-trace-review-2-finding-s-for-trace-f8a4e-dc3a) ([#3436](https://github.com/damien-robotsix/robotsix-mill/issues/3436)) ([849bf82](https://github.com/damien-robotsix/robotsix-mill/commit/849bf82210ad7ae3546ed43d19bd58cc1d7d3ad8))
* Triage boilerplate: CI/audit failure caused by a CVE in a transitive dependency (uv lock --upgrade-package) (20261024T081200Z-triage-boilerplate-ci-audit-failure-caus-fc21) ([#3441](https://github.com/damien-robotsix/robotsix-mill/issues/3441)) ([d5583f8](https://github.com/damien-robotsix/robotsix-mill/commit/d5583f815dcb8fa4c82f457550a60792e51a7912))

## [0.17.3](https://github.com/damien-robotsix/robotsix-mill/compare/v0.17.2...v0.17.3) (2026-10-22)


### Bug Fixes

* CI failure: CI on main (20261022T091907Z-ci-failure-ci-on-main-79e5) ([#3419](https://github.com/damien-robotsix/robotsix-mill/issues/3419)) ([8d25bd2](https://github.com/damien-robotsix/robotsix-mill/commit/8d25bd28dba97d9f8745d0f57748fdac81c00974))
* CI failure: Security Audit on main (20261022T091903Z-ci-failure-security-audit-on-main-b1c2) ([#3420](https://github.com/damien-robotsix/robotsix-mill/issues/3420)) ([921470a](https://github.com/damien-robotsix/robotsix-mill/commit/921470ab2ad34e5ff955fc42cae9c7c103d06d9b))
* ci_fix: out-of-scope CI failure — ci / Tests, audit (20261022T193524Z-ci-fix-out-of-scope-ci-failure-ci-tests-7e30) ([#3428](https://github.com/damien-robotsix/robotsix-mill/issues/3428)) ([63a3f31](https://github.com/damien-robotsix/robotsix-mill/commit/63a3f31cf29d8f21da045193bc6cbe727a0ea71d))
* **implement:** never close a CI-failure ticket DONE on a no_change_needed empty diff ([#3422](https://github.com/damien-robotsix/robotsix-mill/issues/3422)) ([151bda7](https://github.com/damien-robotsix/robotsix-mill/commit/151bda7fe8fd98a2091f1f7167880361302dc2fe))
* **periodic:** thread the board into periodic agents' ticket tools ([#3426](https://github.com/damien-robotsix/robotsix-mill/issues/3426)) ([7e49116](https://github.com/damien-robotsix/robotsix-mill/commit/7e4911642cb8731de1546ebee060286d664dc0ae))
* repo_description_sync: forge description update fails on every board ('update failed (API returned False)', ~16x across 15 boards) (20261022T185806Z-repo-description-sync-forge-description-749b) ([#3427](https://github.com/damien-robotsix/robotsix-mill/issues/3427)) ([cf9527a](https://github.com/damien-robotsix/robotsix-mill/commit/cf9527a8d4ba8cd1f9e6849d61f444f532a39816))

## [0.17.2](https://github.com/damien-robotsix/robotsix-mill/compare/v0.17.1...v0.17.2) (2026-10-21)


### Bug Fixes

* **ci:** bump docker-release past the ghwf assert-image-user inner pin move ([#3416](https://github.com/damien-robotsix/robotsix-mill/issues/3416)) ([ca1e4cc](https://github.com/damien-robotsix/robotsix-mill/commit/ca1e4cce8d3afac2e5556aae94f4babb332ccd4e))
* **ci:** bump docker-release past the ghwf docker-smoke re-pin ([#3414](https://github.com/damien-robotsix/robotsix-mill/issues/3414)) ([02067bc](https://github.com/damien-robotsix/robotsix-mill/commit/02067bc0a378691bce87158056adc56aed945e02))
* **ci:** bump docker-release past the ghwf root-user gate fix ([#3415](https://github.com/damien-robotsix/robotsix-mill/issues/3415)) ([3fbe956](https://github.com/damien-robotsix/robotsix-mill/commit/3fbe956bdd3e047f942da412320b20e1a56ec8d5))
* **ci:** bump docker-release to the ghwf fix for the assert-image-user pin ([#3412](https://github.com/damien-robotsix/robotsix-mill/issues/3412)) ([d3037bb](https://github.com/damien-robotsix/robotsix-mill/commit/d3037bbc3f607d5ba28669c96c42375eeac9453b))

## [0.17.1](https://github.com/damien-robotsix/robotsix-mill/compare/v0.17.0...v0.17.1) (2026-10-21)


### Bug Fixes

* **ci:** grant the deps-bump caller job the permissions bump.yml needs ([#3408](https://github.com/damien-robotsix/robotsix-mill/issues/3408)) ([5378cf8](https://github.com/damien-robotsix/robotsix-mill/commit/5378cf8ccf2c7f4c2f79e92d1cb9af73244e2c1d))

## [0.17.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.16.0...v0.17.0) (2026-10-15)


### Features

* After merging a fix for a red scheduled workflow, dispatch that workflow on main so ci-auto-close can verify it (don't wait for the next cron) (20261013T074212Z-after-merging-a-fix-for-a-red-scheduled-4883) ([#3366](https://github.com/damien-robotsix/robotsix-mill/issues/3366)) ([e1e4ba4](https://github.com/damien-robotsix/robotsix-mill/commit/e1e4ba415699233f522529e2dc52c560295cf38b))
* forge parity: GitLab missing CI workflow introspection/dispatch overrides (ci-auto-close + cancelled-run redispatch silently no-op on GitLab) (20261015T063801Z-forge-parity-gitlab-missing-ci-workflow-8e10) ([#3387](https://github.com/damien-robotsix/robotsix-mill/issues/3387)) ([3e96be0](https://github.com/damien-robotsix/robotsix-mill/commit/3e96be0319bfa55b38ee8e9a888343def17a0692))
* Give code-quality scanner fan-out a bulk auto-disposition policy (stop flooding the human gate) (20261013T101256Z-give-code-quality-scanner-fan-out-a-bulk-4db7) ([#3362](https://github.com/damien-robotsix/robotsix-mill/issues/3362)) ([ea9d10d](https://github.com/damien-robotsix/robotsix-mill/commit/ea9d10db67b26a515a74df367b2151b7046e02a6))


### Bug Fixes

* forge parity: GitLab missing list_pr_comments override causes duplicate disposition comments (20261015T063801Z-forge-parity-gitlab-missing-list-pr-comm-723f) ([#3386](https://github.com/damien-robotsix/robotsix-mill/issues/3386)) ([2536a53](https://github.com/damien-robotsix/robotsix-mill/commit/2536a5329b12150a22f71baff5ef9edeb5156ebc))
* pin_bump runner: stale own PRs saturate the in-flight cap and block every newer library bump (20260907T201805Z-pin-bump-runner-stale-own-prs-saturate-t-3e08) ([#3373](https://github.com/damien-robotsix/robotsix-mill/issues/3373)) ([550fa7e](https://github.com/damien-robotsix/robotsix-mill/commit/550fa7e2f4f32cb321a3be32b5b11b6530f5e58a))

## [0.16.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.15.12...v0.16.0) (2026-10-13)


### Features

* ci_fix transient detector: classify lychee link-check network errors (external URL unreachable) as transient and rerun instead of filing a CI-failure ticket (20261012T204101Z-ci-fix-transient-detector-classify-lyche-e2d9) ([#3354](https://github.com/damien-robotsix/robotsix-mill/issues/3354)) ([c203f44](https://github.com/damien-robotsix/robotsix-mill/commit/c203f44ed99c87d3b0f33951767865a2f0520ec2))


### Bug Fixes

* **ci-monitor:** match the workflow name as a whole word in the canonical-ticket title fallback ([#3361](https://github.com/damien-robotsix/robotsix-mill/issues/3361)) ([40c063a](https://github.com/damien-robotsix/robotsix-mill/commit/40c063a734376b899dfdce6f7a2b3fe6f533d499))
* **deps:** pin robotsix-llmio to a backport of the claude_sdk fixes (connector + AskUserQuestion deny, Skill deny, confinement, prompt spill) ([#3357](https://github.com/damien-robotsix/robotsix-mill/issues/3357)) ([191f6ab](https://github.com/damien-robotsix/robotsix-mill/commit/191f6ab6d2569a490b647313dc39f6dd3dbbee8f))
* **refine:** parse auto-approve verdicts prefixed by a Decision label ([#3352](https://github.com/damien-robotsix/robotsix-mill/issues/3352)) ([6a101fb](https://github.com/damien-robotsix/robotsix-mill/commit/6a101fb799ff82a97cdc5756a74be0f956acfc5c))
* **tools:** accept write_file(file_path=), edit_file(replace_all=) and verify_diff(description=) ([#3358](https://github.com/damien-robotsix/robotsix-mill/issues/3358)) ([9407b93](https://github.com/damien-robotsix/robotsix-mill/commit/9407b930fe315d00d77dd869955c083357c9847e))

## [0.15.12](https://github.com/damien-robotsix/robotsix-mill/compare/v0.15.11...v0.15.12) (2026-10-06)


### Bug Fixes

* **blocked_auto_resume:** auto-resume tickets blocked by an OpenRouter 402 credit shortfall ([#3339](https://github.com/damien-robotsix/robotsix-mill/issues/3339)) ([030db38](https://github.com/damien-robotsix/robotsix-mill/commit/030db38a3752d09b19041b688cd75ced85268d59))
* CI failure: Security Audit on main (20261006T115338Z-ci-failure-security-audit-on-main-80d7) ([#3343](https://github.com/damien-robotsix/robotsix-mill/issues/3343)) ([791e241](https://github.com/damien-robotsix/robotsix-mill/commit/791e2418fec7c7415cb1a08933b719da6237a3e1))
* **ci:** bump the shared Docker workflow pin so the hardening render step runs from the shared repo ([#3340](https://github.com/damien-robotsix/robotsix-mill/issues/3340)) ([7ae4225](https://github.com/damien-robotsix/robotsix-mill/commit/7ae4225437934f9901eb6b2ccdadf68eb7658a16))
* **pin_bump:** run the cross-repo pass once per interval, not once per repo loop ([#3338](https://github.com/damien-robotsix/robotsix-mill/issues/3338)) ([23e5954](https://github.com/damien-robotsix/robotsix-mill/commit/23e5954212ab1d014217d11aed48f30d7cb5c43a))
* trace-review: 1 finding(s) for trace `286caccb` (session: 20260928T185245Z-add-structured-logging-instrumentation-t-e6fd) (20261006T161424Z-trace-review-1-finding-s-for-trace-286ca-b8e6) ([#3348](https://github.com/damien-robotsix/robotsix-mill/issues/3348)) ([ab91fbc](https://github.com/damien-robotsix/robotsix-mill/commit/ab91fbc66e4bf32175f164e70b1c54b7a6b8e902))

## [0.15.11](https://github.com/damien-robotsix/robotsix-mill/compare/v0.15.10...v0.15.11) (2026-09-29)


### Bug Fixes

* uppercase state examples in epic_status agent system_prompt (20260928T134836Z-fix-uppercase-state-examples-in-epic-sta-33ca) ([#3333](https://github.com/damien-robotsix/robotsix-mill/issues/3333)) ([69df03c](https://github.com/damien-robotsix/robotsix-mill/commit/69df03c6e7c8cb05469aaeec69b4d1752ce52461))
* uppercase state value "READY" in test (tests/stages/implement/test_implement_phase_coordinator.py) (20260928T134836Z-fix-uppercase-state-value-ready-in-test-1d01) ([#3332](https://github.com/damien-robotsix/robotsix-mill/issues/3332)) ([b760d12](https://github.com/damien-robotsix/robotsix-mill/commit/b760d128111dc2a6114d02fea3febda542bf6724))

## [0.15.10](https://github.com/damien-robotsix/robotsix-mill/compare/v0.15.9...v0.15.10) (2026-09-27)


### Bug Fixes

* CI failure: Release on main (20260927T123036Z-ci-failure-release-on-main-fe9d) ([#3324](https://github.com/damien-robotsix/robotsix-mill/issues/3324)) ([ad244aa](https://github.com/damien-robotsix/robotsix-mill/commit/ad244aaa06c06156cdc694f2e9d36fb4c6ecdc36))

## [0.15.9](https://github.com/damien-robotsix/robotsix-mill/compare/v0.15.8...v0.15.9) (2026-09-26)


### Bug Fixes

* Implement agent false file-state verification claims delay CI discovery (20260926T120632Z-implement-agent-false-file-state-verific-05e5) ([#3320](https://github.com/damien-robotsix/robotsix-mill/issues/3320)) ([39d54de](https://github.com/damien-robotsix/robotsix-mill/commit/39d54de9b6de826b0c102129157750ea3a546d2d))

## [0.15.8](https://github.com/damien-robotsix/robotsix-mill/compare/v0.15.7...v0.15.8) (2026-09-25)


### Bug Fixes

* pin_bump errors on GitHub API for robotsix-http (500 Server Error, 7×) (20260925T124900Z-pin-bump-errors-on-github-api-for-robots-375b) ([#3316](https://github.com/damien-robotsix/robotsix-mill/issues/3316)) ([b51e490](https://github.com/damien-robotsix/robotsix-mill/commit/b51e490df4fe636b6f2cfeaef06d9b0faef69c20))

## [0.15.7](https://github.com/damien-robotsix/robotsix-mill/compare/v0.15.6...v0.15.7) (2026-09-25)


### Bug Fixes

* ci_fix out-of-scope spawner can create a mutual dependency deadlock, and never rebases a behind-main branch before declaring it red (20260922T091737Z-ci-fix-out-of-scope-spawner-can-create-a-a78c) ([#3312](https://github.com/damien-robotsix/robotsix-mill/issues/3312)) ([b04382b](https://github.com/damien-robotsix/robotsix-mill/commit/b04382b90dd77047ee89c3156f2a88f281ff1ae3))

## [0.15.6](https://github.com/damien-robotsix/robotsix-mill/compare/v0.15.5...v0.15.6) (2026-09-19)


### Documentation

* CI failure: Docs on main (20260919T074447Z-ci-failure-docs-on-main-04a2) ([#3292](https://github.com/damien-robotsix/robotsix-mill/issues/3292)) ([348565b](https://github.com/damien-robotsix/robotsix-mill/commit/348565bb76ec62929d0729a4682b85da5f523c48))

## [0.15.5](https://github.com/damien-robotsix/robotsix-mill/compare/v0.15.4...v0.15.5) (2026-09-18)


### Bug Fixes

* Add error handling to CLI commands for HTTP API and file I/O failures (20260917T040536Z-add-error-handling-to-cli-commands-for-h-6fcb) ([#3265](https://github.com/damien-robotsix/robotsix-mill/issues/3265)) ([7469662](https://github.com/damien-robotsix/robotsix-mill/commit/746966200f8e2545dfbdabf24d866a54c6684dc8))
* **agents:** bind the Claude SDK model to the explicitly resolved slot ([#3272](https://github.com/damien-robotsix/robotsix-mill/issues/3272)) ([c06b4b7](https://github.com/damien-robotsix/robotsix-mill/commit/c06b4b730c5d6bee5262167663222c74fc3e413f))

## [0.15.4](https://github.com/damien-robotsix/robotsix-mill/compare/v0.15.3...v0.15.4) (2026-09-15)


### Bug Fixes

* trace-review: 1 finding(s) for trace `80c00876` (session: robotsix-mill · trace_review-20260915T184020Z-2e67aebf) (20260915T220355Z-trace-review-1-finding-s-for-trace-80c00-dd3d) ([#3262](https://github.com/damien-robotsix/robotsix-mill/issues/3262)) ([edf283c](https://github.com/damien-robotsix/robotsix-mill/commit/edf283c4ceb9f21aaa766498f0afbd772ffa67e5))

## [0.15.3](https://github.com/damien-robotsix/robotsix-mill/compare/v0.15.2...v0.15.3) (2026-09-15)


### Bug Fixes

* config drift: pin_bump_interval_seconds default mismatch (model=86400, json=0) (20260912T233329Z-config-drift-pin-bump-interval-seconds-d-90b7) ([#3249](https://github.com/damien-robotsix/robotsix-mill/issues/3249)) ([031e620](https://github.com/damien-robotsix/robotsix-mill/commit/031e620a9ec42800ed5e1910a8395be97bddc0ec))
* forge parity: GitLab missing required_status_contexts override (single-adapter override) (20260911T203334Z-forge-parity-gitlab-missing-required-sta-e09a) ([#3239](https://github.com/damien-robotsix/robotsix-mill/issues/3239)) ([b321c34](https://github.com/damien-robotsix/robotsix-mill/commit/b321c34bba87c9d0d1fd7eafbdff77822e0b9e14))
* post_comment has no idempotency guard for rapid same-body calls in one run (20260912T162315Z-post-comment-has-no-idempotency-guard-fo-3d41) ([#3246](https://github.com/damien-robotsix/robotsix-mill/issues/3246)) ([6c47c21](https://github.com/damien-robotsix/robotsix-mill/commit/6c47c21120a14120e8f425e28f3e6b9a7060fb7c))
* Review agent: compile()/ast.parse files against the target Python before flagging comma-form `except A, B:` as a blocking Python-2 SyntaxError (20260911T061722Z-review-agent-compile-ast-parse-files-aga-1bab) ([#3237](https://github.com/damien-robotsix/robotsix-mill/issues/3237)) ([3fe8711](https://github.com/damien-robotsix/robotsix-mill/commit/3fe871156002d4d4d4713cb0feda494dd20925de))


### Documentation

* AGENT.md: Agent implementation — Periodic agents must wire explicit `usage_limits` via `dynamic_kwargs_fn` in `m… (20260913T081640Z-agent-md-agent-implementation-periodic-a-1c56) ([#3252](https://github.com/damien-robotsix/robotsix-mill/issues/3252)) ([f0aa0a6](https://github.com/damien-robotsix/robotsix-mill/commit/f0aa0a6ad9b48770da90464037ff00d6187b604c))

## [0.15.2](https://github.com/damien-robotsix/robotsix-mill/compare/v0.15.1...v0.15.2) (2026-09-12)


### Bug Fixes

* Merge/ci_fix: approve `action_required` workflow runs on the ticket's own PR instead of blocking on 'zero check runs' (20260910T105824Z-merge-ci-fix-approve-action-required-wor-d1e2) ([#3234](https://github.com/damien-robotsix/robotsix-mill/issues/3234)) ([38d4393](https://github.com/damien-robotsix/robotsix-mill/commit/38d4393264e08a01280df727061f9270891d44ca))

## [0.15.1](https://github.com/damien-robotsix/robotsix-mill/compare/v0.15.0...v0.15.1) (2026-09-11)


### Bug Fixes

* **ci-monitor:** file startup_failure runs instead of skipping them ([#3227](https://github.com/damien-robotsix/robotsix-mill/issues/3227)) ([79e11d3](https://github.com/damien-robotsix/robotsix-mill/commit/79e11d3fb0730f3615431118222b9c96de2edc2d))
* **explore:** log a per-attempt outcome line naming the slot and budget ([#3228](https://github.com/damien-robotsix/robotsix-mill/issues/3228)) ([1cdfd2a](https://github.com/damien-robotsix/robotsix-mill/commit/1cdfd2a61205d3cdf84264d42b0f0eb3edafc455))
* **periodic:** mint an App clone token when the static forge_token secret is unset ([#3226](https://github.com/damien-robotsix/robotsix-mill/issues/3226)) ([746c658](https://github.com/damien-robotsix/robotsix-mill/commit/746c658730fd9f9f965b789ef7a223a56b5ba1d7))

## [0.15.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.14.0...v0.15.0) (2026-09-09)


### Features

* Retrospect chain guard: stop re-filing the same unmet operational follow-up; escalate the root to human_issue_approval (20260909T082541Z-retrospect-chain-guard-stop-re-filing-th-2fff) ([#3223](https://github.com/damien-robotsix/robotsix-mill/issues/3223)) ([6309697](https://github.com/damien-robotsix/robotsix-mill/commit/63096973186b6eb25dc150ffcb7d2dba957c32bd))


### Bug Fixes

* **orphaned-pr-check:** never track dependabot / release-please / pin-bump foreign PRs ([#3218](https://github.com/damien-robotsix/robotsix-mill/issues/3218)) ([9382a9a](https://github.com/damien-robotsix/robotsix-mill/commit/9382a9a7ad2a06b361c3947c8b6286ffcf592ec4))

## [0.14.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.13.1...v0.14.0) (2026-09-09)


### Features

* Progress-aware stage deadline: stall window + hard ceiling (scope split from 20260907T144252Z) (20260908T071338Z-scope-split-from-20260907t144252z-implem-da2b) ([#3214](https://github.com/damien-robotsix/robotsix-mill/issues/3214)) ([8629d2b](https://github.com/damien-robotsix/robotsix-mill/commit/8629d2b72f017ed3442a3bdb2b85bcfb877788ab))
* **refine:** default the refine agent to level 3 ([#3181](https://github.com/damien-robotsix/robotsix-mill/issues/3181)) ([32328b1](https://github.com/damien-robotsix/robotsix-mill/commit/32328b1d93a68fe22bb057b67a6a3c2e1c295daa))


### Bug Fixes

* **agents:** resolve docs/modules.yaml against the ticket workspace, not the process cwd ([#3206](https://github.com/damien-robotsix/robotsix-mill/issues/3206)) ([8494220](https://github.com/damien-robotsix/robotsix-mill/commit/8494220c6fe61ede815bccc22c8f5bf75e70f19b))
* **alembic:** keep the once-per-process logging sentinel on the root logger — env.py is re-executed per upgrade, so every init_db added root handlers ([#3197](https://github.com/damien-robotsix/robotsix-mill/issues/3197)) ([8c0bfa8](https://github.com/damien-robotsix/robotsix-mill/commit/8c0bfa86fc5a05fa6ccebdc4a610e3ef28bd8fa5))
* Auto-approve 'triage failed' fallback routes trivially-approvable docs-only tickets to human_issue_approval (20260907T143647Z-auto-approve-triage-failed-fallback-rout-8f97) ([#3186](https://github.com/damien-robotsix/robotsix-mill/issues/3186)) ([eee7a9c](https://github.com/damien-robotsix/robotsix-mill/commit/eee7a9cb205a5fbfcc1e324c5d3fdf49106cd487))
* CI auto-close runner never self-moots a CI-failure ticket fixed by re-running the same failing run (20260907T145521Z-ci-auto-close-runner-never-self-moots-a-b78b) ([#3187](https://github.com/damien-robotsix/robotsix-mill/issues/3187)) ([1a34b32](https://github.com/damien-robotsix/robotsix-mill/commit/1a34b32c287a3b6e9f84c6ad13c66de6c5d88a95))
* **ci_fix:** cap fetch_ci_logs output so a full_log fetch can never exceed the model context ([#3198](https://github.com/damien-robotsix/robotsix-mill/issues/3198)) ([3085f94](https://github.com/damien-robotsix/robotsix-mill/commit/3085f94c24a8c364dbc939028410e7c174438cdb))
* **ci_fix:** classify an actions/upload-artifact FinalizeArtifact 403 as transient infrastructure ([#3207](https://github.com/damien-robotsix/robotsix-mill/issues/3207)) ([d3b7e4c](https://github.com/damien-robotsix/robotsix-mill/commit/d3b7e4c47cfffcfac42c2a0186c5f837f43d0d86))
* **ci-auto-close:** anchor an aged-out failing run by its Created timestamp instead of skipping forever ([#3211](https://github.com/damien-robotsix/robotsix-mill/issues/3211)) ([c9b7e55](https://github.com/damien-robotsix/robotsix-mill/commit/c9b7e55979bb1abf28994b8d8668ffe4cc2f7cfb))
* **ci-auto-close:** moot ci tickets that acquired a branch without a PR ([#3184](https://github.com/damien-robotsix/robotsix-mill/issues/3184)) ([9e1148f](https://github.com/damien-robotsix/robotsix-mill/commit/9e1148fbdf6dca71ac9a0aed6f0737c17939c381))
* config_sync on robotsix-mill failing: request_limit of 50 exceeded (error, 1×) (20260907T215027Z-config-sync-on-robotsix-mill-failing-req-93cc) ([#3200](https://github.com/damien-robotsix/robotsix-mill/issues/3200)) ([f46f863](https://github.com/damien-robotsix/robotsix-mill/commit/f46f86387f1b58c034e08cf8d811d04f55475032))
* **deps:** bump httpx2/httpcore2 to 2.12.0 for the four 2026-09-09 advisories ([#3208](https://github.com/damien-robotsix/robotsix-mill/issues/3208)) ([bc8d2c8](https://github.com/damien-robotsix/robotsix-mill/commit/bc8d2c886edf9714240a46b44a47c86d0661ef8d))
* **explore:** size the scout timeout for the slot it actually runs on and stop retrying fallback timeouts ([#3212](https://github.com/damien-robotsix/robotsix-mill/issues/3212)) ([ac0ef22](https://github.com/damien-robotsix/robotsix-mill/commit/ac0ef226d1fb979b7e77b99e524acae4349a2196))
* **implement:** keep millisecond precision in the phase-timings artifact total ([#3216](https://github.com/damien-robotsix/robotsix-mill/issues/3216)) ([ddbe451](https://github.com/damien-robotsix/robotsix-mill/commit/ddbe451c4b4a5e9cb1cf36313885b3195b454f4e))
* **implement:** treat a sandbox OOM kill (exit 137) as an environment artifact in the baseline gate ([#3191](https://github.com/damien-robotsix/robotsix-mill/issues/3191)) ([f728d98](https://github.com/damien-robotsix/robotsix-mill/commit/f728d980e239b6a67aa70d34dfec2ad7ea32cbad))
* **periodic:** repo_description_sync clones with the per-repo forge token ([#3174](https://github.com/damien-robotsix/robotsix-mill/issues/3174)) ([f9ed835](https://github.com/damien-robotsix/robotsix-mill/commit/f9ed835c6252f6786ce78e6b30254b53241fc5f4))
* **refine:** auto-approve verdict parser tolerates Markdown emphasis around the token ([#3204](https://github.com/damien-robotsix/robotsix-mill/issues/3204)) ([6c7689b](https://github.com/damien-robotsix/robotsix-mill/commit/6c7689bd16655d28bb9f2ccec78d9accdc626f75))
* **refine:** reject refine results that changed subject instead of persisting them ([#3178](https://github.com/damien-robotsix/robotsix-mill/issues/3178)) ([ff2b6dd](https://github.com/damien-robotsix/robotsix-mill/commit/ff2b6dd8b191a41a375e00b0f7acceefcbce7cf7))
* **sandbox:** light slot lane + cooperative abandonment for explore's read-only commands ([#3192](https://github.com/damien-robotsix/robotsix-mill/issues/3192)) ([54cae4d](https://github.com/damien-robotsix/robotsix-mill/commit/54cae4d76b64ab48fd6220de125aee73fda61674))
* **sandbox:** restore exec bit on the Dart SDK binaries after zipfile extraction ([#3189](https://github.com/damien-robotsix/robotsix-mill/issues/3189)) ([94d6bb0](https://github.com/damien-robotsix/robotsix-mill/commit/94d6bb085cb8c8fe2a8ce18b66d0ee207f8334dd))
* scope-triage EXPAND cap splits legitimately-scoped multi-file changes into child tickets and blocks the parent (20260908T074320Z-scope-triage-expand-cap-splits-legitimat-9ca2) ([#3199](https://github.com/damien-robotsix/robotsix-mill/issues/3199)) ([7ad9ecb](https://github.com/damien-robotsix/robotsix-mill/commit/7ad9ecb39a390616e5121cee79682bc91d9b0e06))
* scope-triage EXPAND cap strands the parent ticket in permanent BLOCKED after splitting overflow to a child (20260908T194021Z-scope-triage-expand-cap-strands-the-pare-29d1) ([#3201](https://github.com/damien-robotsix/robotsix-mill/issues/3201)) ([67c71e2](https://github.com/damien-robotsix/robotsix-mill/commit/67c71e24fc938492fa926510f4accfffaac102f1))
* **tools:** accept the argument names models habitually send (file_path, timeout, comment, prompt, command, branch) ([#3190](https://github.com/damien-robotsix/robotsix-mill/issues/3190)) ([b4d65f2](https://github.com/damien-robotsix/robotsix-mill/commit/b4d65f2bc9abf0af0c9fc28392335df92d669bb8))
* **tools:** accept the argument shapes models actually send to edit_file, read_file and parallel_commands ([#3210](https://github.com/damien-robotsix/robotsix-mill/issues/3210)) ([9a41b9a](https://github.com/damien-robotsix/robotsix-mill/commit/9a41b9ab20a8afd1a9656132b747e4aa1d8e05ac))
* **tools:** read_file accepts limit=None at the schema level ([#3173](https://github.com/damien-robotsix/robotsix-mill/issues/3173)) ([e7014a8](https://github.com/damien-robotsix/robotsix-mill/commit/e7014a8e5457924711ec29d696119516e236bd59))
* **trace_review:** run the trace inspector tool-less when its level routes to the Claude SDK ([#3205](https://github.com/damien-robotsix/robotsix-mill/issues/3205)) ([93470a9](https://github.com/damien-robotsix/robotsix-mill/commit/93470a905c56d34711b8655ec87ea0450f45e41d))
* Worker: stop duplicate stage runs of one ticket (pop-time requeue drops _pending) and record, don't crash on, outcomes whose ticket state changed mid-run (20260907T072712Z-worker-stop-duplicate-stage-runs-of-one-0629) ([#3171](https://github.com/damien-robotsix/robotsix-mill/issues/3171)) ([8f1e9d9](https://github.com/damien-robotsix/robotsix-mill/commit/8f1e9d97268a793e494cb84c1f88fcb741cf4de9))
* **worker:** make the stage deadline actually stop the agent — signal an abandon Event the tools honour ([#3213](https://github.com/damien-robotsix/robotsix-mill/issues/3213)) ([68c8e19](https://github.com/damien-robotsix/robotsix-mill/commit/68c8e19b9a5eb20cb31046d07c6ac5ca07f1a8e9))
* **worker:** surface swallowed forge listings and close stale [ASK_USER] threads on the retrospect-timeout close path ([#3193](https://github.com/damien-robotsix/robotsix-mill/issues/3193)) ([ca303a2](https://github.com/damien-robotsix/robotsix-mill/commit/ca303a2ade07eaf977df45bdd700328af22bb14d))

## [0.13.1](https://github.com/damien-robotsix/robotsix-mill/compare/v0.13.0...v0.13.1) (2026-09-07)


### Bug Fixes

* **explore:** size the explore sub-agent timeout to observed Claude SDK latency (30s → 90s) ([#3168](https://github.com/damien-robotsix/robotsix-mill/issues/3168)) ([f915cb6](https://github.com/damien-robotsix/robotsix-mill/commit/f915cb607f328e96cce73876a317cacdc88416a2))
* **tools:** accept an ignored 'description' label on run_command ([#3169](https://github.com/damien-robotsix/robotsix-mill/issues/3169)) ([efaec71](https://github.com/damien-robotsix/robotsix-mill/commit/efaec7173fec7ff7b3949a2f8fc5470a05fc44b3))

## [0.13.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.12.0...v0.13.0) (2026-09-06)


### ⚠ BREAKING CHANGES

* agent YAML levels are 1..3; the claude_exhaustion_paid_fallback setting is gone (prod configs must rename it and renumber agent_levels per the mapping above).

### Features

* adopt llmio 3-level provider-failover model selection ([#3084](https://github.com/damien-robotsix/robotsix-mill/issues/3084)) ([734fe54](https://github.com/damien-robotsix/robotsix-mill/commit/734fe54385b92db03185977de9444b2db4081b5e))


### Bug Fixes

* Add directive-compliance gate before DELIVERABLE merge on review round-cap (3/3) exhaustion (20260901T135731Z-add-directive-compliance-gate-before-del-5ac0) ([#3100](https://github.com/damien-robotsix/robotsix-mill/issues/3100)) ([bd3025e](https://github.com/damien-robotsix/robotsix-mill/commit/bd3025e96cbae56f7b9a0aa99c7331f6e675bb26))
* cap CI-failure ticket log embeds at 20K chars so agents can read them ([#3132](https://github.com/damien-robotsix/robotsix-mill/issues/3132)) ([cabf1d7](https://github.com/damien-robotsix/robotsix-mill/commit/cabf1d7399cd2e340913399df4d2dc5795e1ce98))
* **ci_fix:** dedup out-of-scope escalations across parent tickets ([#3092](https://github.com/damien-robotsix/robotsix-mill/issues/3092)) ([e54fe24](https://github.com/damien-robotsix/robotsix-mill/commit/e54fe240dd3468e0a6e1be2df71a7b48c8329452))
* **ci_fix:** drop raw job logs from the per-cycle history note ([#3164](https://github.com/damien-robotsix/robotsix-mill/issues/3164)) ([f82cb81](https://github.com/damien-robotsix/robotsix-mill/commit/f82cb81ee1166dd5ca86557d7b03493209430a64))
* ci-fix agent reports PUSH_OK while push did not land (remote HEAD != local HEAD), false-DONE blocks merge gate (20260904T161105Z-ci-fix-agent-reports-push-ok-while-push-7a75) ([#3140](https://github.com/damien-robotsix/robotsix-mill/issues/3140)) ([8d10244](https://github.com/damien-robotsix/robotsix-mill/commit/8d10244369dda9260f6435af09f296370726596c))
* **core:** mark_done fires unblocks so moot dependencies resume their dependents ([#3107](https://github.com/damien-robotsix/robotsix-mill/issues/3107)) ([60b55a1](https://github.com/damien-robotsix/robotsix-mill/commit/60b55a1ee83ec79511b98152a705101db7872c47))
* **deploy:** pin mill memory via robotsix.deploy.mem-limit label (4.5g) ([#3104](https://github.com/damien-robotsix/robotsix-mill/issues/3104)) ([4a074fb](https://github.com/damien-robotsix/robotsix-mill/commit/4a074fb380c4197d6af1df961d458dd5b4e21c4e))
* **deploy:** pin the claude-mount label to /home/mill/.claude ([#3086](https://github.com/damien-robotsix/robotsix-mill/issues/3086)) ([3342c1e](https://github.com/damien-robotsix/robotsix-mill/commit/3342c1e86d36ba009b5a63332ccec0719c30b5ff))
* **deps:** bump mkdocs-material to 9.7.7 for GHSA-xvg9-69gf-fjrf ([#3133](https://github.com/damien-robotsix/robotsix-mill/issues/3133)) ([1ba7044](https://github.com/damien-robotsix/robotsix-mill/commit/1ba70445f64b0b783a8126dfdadbd9c4e7b89adb))
* **deps:** bump robotsix-llmio to 70c6ae9 — exact claudeSDK tool-name roster ([#3106](https://github.com/damien-robotsix/robotsix-mill/issues/3106)) ([fdba8a8](https://github.com/damien-robotsix/robotsix-mill/commit/fdba8a8d611e6f54c07f1f452d65910c422fd9ae))
* **deps:** refresh first-party git pin revs (2026-09-01 caretaker sweep) ([#3096](https://github.com/damien-robotsix/robotsix-mill/issues/3096)) ([6ad47f1](https://github.com/damien-robotsix/robotsix-mill/commit/6ad47f1e728fc30a98c7e4369e00e165ccd9f90e))
* exempt pin-bump sweep branches from the orphaned-PR check ([#3135](https://github.com/damien-robotsix/robotsix-mill/issues/3135)) ([e461022](https://github.com/damien-robotsix/robotsix-mill/commit/e461022799ce1b18388912c18fa886367a5c5b23))
* forge check_status must not read a check-run-less SHA as green when workflow runs exist ([#3156](https://github.com/damien-robotsix/robotsix-mill/issues/3156)) ([c750927](https://github.com/damien-robotsix/robotsix-mill/commit/c75092759307184059a45e8ea1d84629086d45cb))
* Implement stage: run `ruff check` + `ruff format --check` on changed files before certifying/pushing (20260905T102953Z-implement-stage-run-ruff-check-ruff-form-c90c) ([#3154](https://github.com/damien-robotsix/robotsix-mill/issues/3154)) ([12f8bcb](https://github.com/damien-robotsix/robotsix-mill/commit/12f8bcbb72cf899fd1cfbea75ed36dd048bc66ef))
* **langfuse:** skip string observation IDs in trace_step_usage_records ([#3163](https://github.com/damien-robotsix/robotsix-mill/issues/3163)) ([550157d](https://github.com/damien-robotsix/robotsix-mill/commit/550157d71b6cd44553e4ca822355784c4756c2ea))
* log the traceback when wrapping a coordinator crash into AgentRunError ([#3157](https://github.com/damien-robotsix/robotsix-mill/issues/3157)) ([29034c0](https://github.com/damien-robotsix/robotsix-mill/commit/29034c0ff8aecef3ca2cf49b9adc6a7760aa2571))
* Merge stage cannot find cross-repo PRs: implement_complete tickets with a PR in another repo stall forever (20260903T173801Z-merge-stage-cannot-find-cross-repo-prs-i-4efb) ([#3153](https://github.com/damien-robotsix/robotsix-mill/issues/3153)) ([f28a55b](https://github.com/damien-robotsix/robotsix-mill/commit/f28a55b0c848fb154e4dc4d5fc21315e29fd915f))
* parallel edit_file calls on the same file race and lose edits (20260904T174230Z-parallel-edit-file-calls-on-the-same-fil-0260) ([#3145](https://github.com/damien-robotsix/robotsix-mill/issues/3145)) ([a4ee92e](https://github.com/damien-robotsix/robotsix-mill/commit/a4ee92e4382955b7c8bc9fd421f0c65829a64d31))
* **refine:** never cancel dep-gated drafts — defer instead of DONE ([#3108](https://github.com/damien-robotsix/robotsix-mill/issues/3108)) ([7a5c55d](https://github.com/damien-robotsix/robotsix-mill/commit/7a5c55da84e8c1971fb2b03edb2679b42b818b3e))
* reject 'superseded/replaced by' closures as dedup targets ([#3158](https://github.com/damien-robotsix/robotsix-mill/issues/3158)) ([fd0eca7](https://github.com/damien-robotsix/robotsix-mill/commit/fd0eca7c9ae3cf9b3c966825360a196fc4480f54))
* Self-heal PRs the forge opened with zero CI runs (empty check rollup) (20260901T071238Z-self-heal-prs-the-forge-opened-with-zero-0182) ([#3091](https://github.com/damien-robotsix/robotsix-mill/issues/3091)) ([7259368](https://github.com/damien-robotsix/robotsix-mill/commit/7259368a5c81e29b721748377ff581d0b5d8d116))
* **tests:** deflake stale-branch cleanup loop test ([#3165](https://github.com/damien-robotsix/robotsix-mill/issues/3165)) ([d3f736b](https://github.com/damien-robotsix/robotsix-mill/commit/d3f736b853e550652ad3be9cdd3de4e208155ae3))
* Wire meta_exclude into load_repos_config so the opt-out actually works (20260902T223921Z-wire-meta-exclude-into-load-repos-config-3b9b) ([#3119](https://github.com/damien-robotsix/robotsix-mill/issues/3119)) ([c6c605d](https://github.com/damien-robotsix/robotsix-mill/commit/c6c605d487b13e36211ee333835219dd23025461))
* **worker:** brake the epic re-eval duplicate-children storm ([#3117](https://github.com/damien-robotsix/robotsix-mill/issues/3117)) ([9cf0711](https://github.com/damien-robotsix/robotsix-mill/commit/9cf07118ca8083c43348fbbcdaec1eb3d54a765d))
* Workspace git prep: self-heal stale .git/index.lock (and refuse pointless resumes on identical terminal block reasons) (20260903T172844Z-workspace-git-prep-self-heal-stale-git-i-5fc1) ([#3130](https://github.com/damien-robotsix/robotsix-mill/issues/3130)) ([c26abb7](https://github.com/damien-robotsix/robotsix-mill/commit/c26abb7581bc6a8242b9abb80c1afd72280704f8))

## [0.12.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.11.0...v0.12.0) (2026-08-31)


### Features

* Add dependency-resolution gate to refine stage to short-circuit blocked epic children (20260821T144144Z-add-dependency-resolution-gate-to-refine-7b5e) ([#3025](https://github.com/damien-robotsix/robotsix-mill/issues/3025)) ([e8bbc98](https://github.com/damien-robotsix/robotsix-mill/commit/e8bbc98e5c19d82add331c7310d24ca8cfb96e06))
* adopt the five-tier llmio level map (haiku as level 2) ([#3043](https://github.com/damien-robotsix/robotsix-mill/issues/3043)) ([10cf7a7](https://github.com/damien-robotsix/robotsix-mill/commit/10cf7a782930d6590c5bc78088a7cfa61a0f73ff))
* **agents:** run_command refuses full-suite pytest — the stage gate owns the whole run ([#3059](https://github.com/damien-robotsix/robotsix-mill/issues/3059)) ([83b2c02](https://github.com/damien-robotsix/robotsix-mill/commit/83b2c025b22fd4c7fb8d7ae60f0facccbc4b5707))
* Cap scope-triage EXPAND cycles per ticket — force a split proposal instead of re-queueing (20260824T225847Z-cap-scope-triage-expand-cycles-per-ticke-e5ed) ([#2991](https://github.com/damien-robotsix/robotsix-mill/issues/2991)) ([1ec0e8d](https://github.com/damien-robotsix/robotsix-mill/commit/1ec0e8de4abd586328460a3b6b7895fb29ceaa0e))
* **ci:** build sdist + wheel on PRs and assert bundled resources ship ([#3028](https://github.com/damien-robotsix/robotsix-mill/issues/3028)) ([c82890d](https://github.com/damien-robotsix/robotsix-mill/commit/c82890d6fe58c36495f1e64c1bbfaadc2b30903d))
* Config cleanup follow-up: rename surviving UPPERCASE env-style keys to lowercase (config-standard compliance) (20260826T230136Z-config-cleanup-follow-up-rename-survivin-4ccd) ([#3004](https://github.com/damien-robotsix/robotsix-mill/issues/3004)) ([7987a80](https://github.com/damien-robotsix/robotsix-mill/commit/7987a800ef1f6e91a9c554380dff7e982aa4611a))
* **config:** per-stage llmio capability level via agent_levels ([#3031](https://github.com/damien-robotsix/robotsix-mill/issues/3031)) ([f19518b](https://github.com/damien-robotsix/robotsix-mill/commit/f19518bcd04d1f5935e6e7f28371d45485ece013))
* Delete completed one-time migration script scripts/remove_periodic_bools.py (20260826T071936Z-delete-completed-one-time-migration-scri-789f) ([#3016](https://github.com/damien-robotsix/robotsix-mill/issues/3016)) ([766f3cd](https://github.com/damien-robotsix/robotsix-mill/commit/766f3cd16c01b44274e63661ea169b01ea32d21f))
* **diagnostics:** report priority tickets stalled at implement_complete (20260825T052251Z-proactive-root-cause-diagnosis-when-prio-85f5) ([#3017](https://github.com/damien-robotsix/robotsix-mill/issues/3017)) ([ea45b35](https://github.com/damien-robotsix/robotsix-mill/commit/ea45b353dda7d0b683aa9755cbd9a88e38a05780))
* **diagnostic:** turn recurring CI failures into prevention rules in the implement memory ledger ([#3064](https://github.com/damien-robotsix/robotsix-mill/issues/3064)) ([88f5021](https://github.com/damien-robotsix/robotsix-mill/commit/88f5021349d1077442697e507214c8cb67167ae9))
* **explore:** run the exploration sub-agent on a configurable tier (default haiku) ([#3063](https://github.com/damien-robotsix/robotsix-mill/issues/3063)) ([9dc1cd9](https://github.com/damien-robotsix/robotsix-mill/commit/9dc1cd9990ea249aa2d3a045bd631bf11c38345c))
* **retrospect:** skip the LLM retrospect for uneventful (first-time-green) tickets ([#3061](https://github.com/damien-robotsix/robotsix-mill/issues/3061)) ([80ed99d](https://github.com/damien-robotsix/robotsix-mill/commit/80ed99dc4af6cb11855eea3ff933ed2e51978258))
* **worker:** blocked auto-resume pass — retry resumable blocks once after a cooldown ([#3062](https://github.com/damien-robotsix/robotsix-mill/issues/3062)) ([5aa5492](https://github.com/damien-robotsix/robotsix-mill/commit/5aa54921b5c880821d148bf1774f108da2b0f21f))
* **worker:** park on Claude usage exhaustion instead of blocking or paying for a fallback tier ([#3054](https://github.com/damien-robotsix/robotsix-mill/issues/3054)) ([04f87e7](https://github.com/damien-robotsix/robotsix-mill/commit/04f87e71f63939ab7f12ee287d5d8b31c044f350))


### Bug Fixes

* [diagnostic] recurring CI failure: key=c0dff799 (31 tickets) (20260826T065604Z-diagnostic-recurring-ci-failure-key-c0df-ec59) ([#3003](https://github.com/damien-robotsix/robotsix-mill/issues/3003)) ([4d70a84](https://github.com/damien-robotsix/robotsix-mill/commit/4d70a84839d0c31933f646e9a0fb9f7aca11ee8d))
* **agents:** a Claude-backed start never falls back onto a paid tier unless opted in ([#3058](https://github.com/damien-robotsix/robotsix-mill/issues/3058)) ([63e5e65](https://github.com/damien-robotsix/robotsix-mill/commit/63e5e65eb8a00283c5d0b7d4cd3dde501002c37a))
* **agents:** fall back to an OpenRouter tier when the Claude tier is unavailable ([#3044](https://github.com/damien-robotsix/robotsix-mill/issues/3044)) ([5aeb8e1](https://github.com/damien-robotsix/robotsix-mill/commit/5aeb8e1aa692760f28ec2a37867aca1b8aff035c))
* **api:** GET /tickets reported cost_usd 0.0 for every ticket (20260825T...-e4a6) ([#3020](https://github.com/damien-robotsix/robotsix-mill/issues/3020)) ([0e8197d](https://github.com/damien-robotsix/robotsix-mill/commit/0e8197de8def2882dcef4c42d63d71e21e0413b3))
* **ci_fix:** auto-resume tickets parked on a red target branch ([#3008](https://github.com/damien-robotsix/robotsix-mill/issues/3008)) ([6d2e969](https://github.com/damien-robotsix/robotsix-mill/commit/6d2e969e3a162b52c539ac9deb40a4e2f2d5409a))
* Closure stage must verify repo state before asserting a gap is 'already fixed' (20260827T152458Z-closure-stage-must-verify-repo-state-bef-8df5) ([#3033](https://github.com/damien-robotsix/robotsix-mill/issues/3033)) ([e981ad8](https://github.com/damien-robotsix/robotsix-mill/commit/e981ad854dacc209bee21e0243f22763323a73e5))
* **deps:** bump robotsix-http to clear the permanent TokenMintError ([#3027](https://github.com/damien-robotsix/robotsix-mill/issues/3027)) ([a05233b](https://github.com/damien-robotsix/robotsix-mill/commit/a05233b31b196fe7b3048faabcb4aeedd74b75f4))
* **deps:** bump robotsix-llmio so level-2 provider routing applies to mimo ([#3029](https://github.com/damien-robotsix/robotsix-mill/issues/3029)) ([fa02293](https://github.com/damien-robotsix/robotsix-mill/commit/fa022939a0e9dc635ffbf7a88e0506b6ffdebfb5))
* **deps:** bump robotsix-llmio so wrapped finish_reason=error is retried ([#3034](https://github.com/damien-robotsix/robotsix-mill/issues/3034)) ([84f7267](https://github.com/damien-robotsix/robotsix-mill/commit/84f7267013f0c66061a552653aab94c81ba22707))
* **deps:** bump robotsix-llmio to a valid level-1 model and a workable level-2 cap ([#3007](https://github.com/damien-robotsix/robotsix-mill/issues/3007)) ([da7f6be](https://github.com/damien-robotsix/robotsix-mill/commit/da7f6be9bea1aa016bf305c04032d05fb153a369))
* **deps:** bump robotsix-llmio to pick up session-limit fallback ([#3015](https://github.com/damien-robotsix/robotsix-mill/issues/3015)) ([ea6edc9](https://github.com/damien-robotsix/robotsix-mill/commit/ea6edc97a57f14385f09f07ef934eeecd527ed3d))
* **diagnostic:** do not file tickets for runs interrupted by a process restart ([#3011](https://github.com/damien-robotsix/robotsix-mill/issues/3011)) ([138ae91](https://github.com/damien-robotsix/robotsix-mill/commit/138ae91973d50a91a9af6278443fc98a01f34804))
* document reset-fingerprint in the chat skill, and stop pointing at DELETE for it ([#3024](https://github.com/damien-robotsix/robotsix-mill/issues/3024)) ([82b3fac](https://github.com/damien-robotsix/robotsix-mill/commit/82b3fac217b8575ff7362433fb63f7cf4c9f84bb))
* Fix document agent's AttributeError when handling SDK tool result objects (20260829T102018Z-fix-document-agent-s-attributeerror-when-579e) ([#3047](https://github.com/damien-robotsix/robotsix-mill/issues/3047)) ([498d87e](https://github.com/damien-robotsix/robotsix-mill/commit/498d87ef9106f570a9387e78e0d2b66f964b2293))
* Fix: git push fails with invalid credential despite healthy GitHub App installation token (20260824T193107Z-fix-git-push-fails-with-invalid-credenti-fa09) ([#2983](https://github.com/damien-robotsix/robotsix-mill/issues/2983)) ([a0e5b28](https://github.com/damien-robotsix/robotsix-mill/commit/a0e5b284055ec6176292d1761a109a19693fd68d))
* GET /tickets list endpoint returns cost_usd 0.0 while GET /tickets/{id} returns the real value (20260824T225853Z-get-tickets-list-endpoint-returns-cost-u-f27e) ([#2995](https://github.com/damien-robotsix/robotsix-mill/issues/2995)) ([93b96fb](https://github.com/damien-robotsix/robotsix-mill/commit/93b96fbe0f2ab0ab4289c0972d4e502915ef32b3))
* **implement:** a scope-triage REJECT send-back must not arm the spec-fingerprint guard ([#3048](https://github.com/damien-robotsix/robotsix-mill/issues/3048)) ([8a53f51](https://github.com/damien-robotsix/robotsix-mill/commit/8a53f511fc48ed389fd041ca344bd339b645d40c))
* **implement:** never record a spec fingerprint for a provider/model failure ([#3009](https://github.com/damien-robotsix/robotsix-mill/issues/3009)) ([9bd2860](https://github.com/damien-robotsix/robotsix-mill/commit/9bd286045f832e57bd5dc96be330f440148009ef))
* **implement:** resolve bare-basename summary claims against branch changes ([#3010](https://github.com/damien-robotsix/robotsix-mill/issues/3010)) ([6a9bb51](https://github.com/damien-robotsix/robotsix-mill/commit/6a9bb51254a48e386a38850d04cecf22e0249eae))
* **implement:** scope-triage lets infrastructure errors reach the worker (park) instead of blocking ([#3066](https://github.com/damien-robotsix/robotsix-mill/issues/3066)) ([e247440](https://github.com/damien-robotsix/robotsix-mill/commit/e24744005abfb6d91fa917a6ad8b0b618d0a10d4))
* **merge,ci_fix:** stop blocking tickets on CI that can never report ([#2985](https://github.com/damien-robotsix/robotsix-mill/issues/2985)) ([52317b2](https://github.com/damien-robotsix/robotsix-mill/commit/52317b22ea9502265558310d4620efcfd2842b21))
* **merge:** a branch-added file the target already carries is superseded, not dropped ([#3053](https://github.com/damien-robotsix/robotsix-mill/issues/3053)) ([5b80ca0](https://github.com/damien-robotsix/robotsix-mill/commit/5b80ca01e4668a4e1c10dbec999117ade733d933))
* Migrate web_knowledge_model off dead base slug deepseek/deepseek-v4-flash to pinned snapshot deepseek/deepseek-v4-flash-20260731 (20260826T231424Z-migrate-web-knowledge-model-off-dead-bas-0c4a) ([#3005](https://github.com/damien-robotsix/robotsix-mill/issues/3005)) ([b9c6540](https://github.com/damien-robotsix/robotsix-mill/commit/b9c654086fb326ef14f39e2f69aa655ab2719be3))
* **pin_bump:** substitute the rev with a function, not a template ([#3006](https://github.com/damien-robotsix/robotsix-mill/issues/3006)) ([1e4eb23](https://github.com/damien-robotsix/robotsix-mill/commit/1e4eb2337e33348421806b65e86e1a572c27a5d8))
* **refine:** a failed triage classifier falls through to refine instead of parking at the human gate ([#3055](https://github.com/damien-robotsix/robotsix-mill/issues/3055)) ([39aec13](https://github.com/damien-robotsix/robotsix-mill/commit/39aec133702e543058c55c3509fabbf1c88d95de))
* **refine:** a triage classifier that exhausts its request budget falls through to refine ([#3037](https://github.com/damien-robotsix/robotsix-mill/issues/3037)) ([304b5c1](https://github.com/damien-robotsix/robotsix-mill/commit/304b5c1e26a189c4e8692da1bca521d63f479daa))
* **sandbox:** stop sandboxes inheriting the mill image HEALTHCHECK (20260825T...-b74c) ([#3021](https://github.com/damien-robotsix/robotsix-mill/issues/3021)) ([109c49f](https://github.com/damien-robotsix/robotsix-mill/commit/109c49f45e6a6830cd4c956814262c393af1567a))
* trace-review: 2 finding(s) for trace `31c0409f` (session: robotsix-board · trace_review-20260828T212901Z-425276c1) (20260828T221600Z-trace-review-2-finding-s-for-trace-31c04-ccdb) ([#3041](https://github.com/damien-robotsix/robotsix-mill/issues/3041)) ([75d8e81](https://github.com/damien-robotsix/robotsix-mill/commit/75d8e81188b8e9de130b3fcd01f6ac087ab03385))
* **tracing:** record the exception so Langfuse shows a real error message ([#2987](https://github.com/damien-robotsix/robotsix-mill/issues/2987)) ([108bbd1](https://github.com/damien-robotsix/robotsix-mill/commit/108bbd176f5543fb4805ec1dd43fc27d63fb3ecb))
* **vcs:** recognise the mill's GitHub App in the divergence check ([#2993](https://github.com/damien-robotsix/robotsix-mill/issues/2993)) ([26478b5](https://github.com/damien-robotsix/robotsix-mill/commit/26478b53cd8189fa7ea16d5e0397693aaccfd50a))
* **worker:** a failing retrospect closes the merged ticket instead of blocking it ([#3042](https://github.com/damien-robotsix/robotsix-mill/issues/3042)) ([a6af6cc](https://github.com/damien-robotsix/robotsix-mill/commit/a6af6cc61efb99e44e4a655caedd24c3d7382c60))
* **worker:** guard against duplicate ticket+stage dispatch (20260825T...-8ec0) ([#3022](https://github.com/damien-robotsix/robotsix-mill/issues/3022)) ([8fcda1e](https://github.com/damien-robotsix/robotsix-mill/commit/8fcda1edd1f4e0f45d02e8358167de4b1843bf65))


### Performance Improvements

* **sandbox:** install pip extras once into the shared cache, not per run_command ([#3056](https://github.com/damien-robotsix/robotsix-mill/issues/3056)) ([4756557](https://github.com/damien-robotsix/robotsix-mill/commit/47565573b3b74ad13d2a41797057452362c67bf6))


### Documentation

* Update _ticket_to_card docstring and _chat_skill API docs for board_id field (20260829T195919Z-update-ticket-to-card-docstring-and-chat-e370) ([#3052](https://github.com/damien-robotsix/robotsix-mill/issues/3052)) ([39802e4](https://github.com/damien-robotsix/robotsix-mill/commit/39802e45f737eddd21189b8507180110e423d7de))

## [0.11.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.10.1...v0.11.0) (2026-08-24)


### Features

* Implement stage: zero-diff early-abort guard to stop spawn-limit thrash (real-cash cost lever) (20260817T201807Z-implement-stage-zero-diff-early-abort-gu-5896) ([#2922](https://github.com/damien-robotsix/robotsix-mill/issues/2922)) ([6a48870](https://github.com/damien-robotsix/robotsix-mill/commit/6a48870f7d1edd3275f815a2eecee892366d7a97))
* Monitor auto-pauses repeatedly despite user refresh requests (20260809T222914Z-monitor-auto-pauses-repeatedly-despite-u-ded9) ([#2958](https://github.com/damien-robotsix/robotsix-mill/issues/2958)) ([26eee82](https://github.com/damien-robotsix/robotsix-mill/commit/26eee82bdbcce9a5739206918926c4aac861ae5c))
* Remove dead root-level helper scripts `_gen_schema.py` and `_check_advanced.py` (20260816T111424Z-remove-dead-root-level-helper-scripts-ge-d107) ([#2937](https://github.com/damien-robotsix/robotsix-mill/issues/2937)) ([a7ab17c](https://github.com/damien-robotsix/robotsix-mill/commit/a7ab17ccb8b3ab8fcc2ce1e8740f3437885a7df7))
* Remove stray committed doc-agent artifacts (`doc-agent-ledger.md`, `.doc_memory_ledger.md`, `doc_agent_output.json`) (20260816T144516Z-remove-stray-committed-doc-agent-artifac-8874) ([#2939](https://github.com/damien-robotsix/robotsix-mill/issues/2939)) ([505f685](https://github.com/damien-robotsix/robotsix-mill/commit/505f6856c29300c37afa9788ba4ba639a388af6c))


### Bug Fixes

* agent_limitation — Auto-approve deepseek-v4-flash model consistently returns an `artifacts` JSON field not pr (20260809T015500Z-agent-limitation-auto-approve-deepseek-v-74fd) ([#2930](https://github.com/damien-robotsix/robotsix-mill/issues/2930)) ([a7489c7](https://github.com/damien-robotsix/robotsix-mill/commit/a7489c77ec2bdaa7e701300f5efd761422aa9965))
* ci_fix: report_issue: true but no board-report skill in skills list (20260817T075707Z-ci-fix-report-issue-true-but-no-board-re-b5b6) ([#2941](https://github.com/damien-robotsix/robotsix-mill/issues/2941)) ([91e0eb0](https://github.com/damien-robotsix/robotsix-mill/commit/91e0eb08aed8634f353b2184714dc55507b045cd))
* **config:** persist the secrets key so it survives container recreation ([#2946](https://github.com/damien-robotsix/robotsix-mill/issues/2946)) ([2f6b594](https://github.com/damien-robotsix/robotsix-mill/commit/2f6b594645bcac1a0fe2e95265489c045fc483e8))
* **docker:** build @robotsix/ui from source so Release can publish again ([#2950](https://github.com/damien-robotsix/robotsix-mill/issues/2950)) ([8c49864](https://github.com/damien-robotsix/robotsix-mill/commit/8c498647a96fbb1f13ac9c2475bdf1102508cba4))
* Fix `security-audit.yml` SBOM step: `uv audit --output-format json` is a vulnerability report, not an SBOM (20260816T062920Z-fix-security-audit-yml-sbom-step-uv-audi-6464) ([#2936](https://github.com/damien-robotsix/robotsix-mill/issues/2936)) ([cd1af1e](https://github.com/damien-robotsix/robotsix-mill/commit/cd1af1eea96037353942c2297764267912d52570))
* give the Dockerfile UI stage a WORKDIR ([#2919](https://github.com/damien-robotsix/robotsix-mill/issues/2919)) ([2c402bc](https://github.com/damien-robotsix/robotsix-mill/commit/2c402bc597345350cf40eb81fb1cd6b57e18b490))
* **guards:** stop two guards from permanently stranding tickets ([#2971](https://github.com/damien-robotsix/robotsix-mill/issues/2971)) ([38d98f2](https://github.com/damien-robotsix/robotsix-mill/commit/38d98f28ce0e2a890a3d48d9a0cd5c8ebaea6db7))
* Implement stage: verify changelog.d/ towncrier fragment exists on disk before reporting it as a completed deliverable (20260821T072859Z-implement-stage-verify-changelog-d-townc-10fa) ([#2955](https://github.com/damien-robotsix/robotsix-mill/issues/2955)) ([e41f56b](https://github.com/damien-robotsix/robotsix-mill/commit/e41f56b375a3dea877b8ad9e074187e9352ebe94))
* Implement-stage spawns abort silently pre-LLM: no Langfuse trace, no cost, no recorded error — widespread SPAWN_LIMIT_EXHAUSTED with empty block notes (20260816T140259Z-implement-stage-spawns-abort-silently-pr-59c7) ([#2918](https://github.com/damien-robotsix/robotsix-mill/issues/2918)) ([6923436](https://github.com/damien-robotsix/robotsix-mill/commit/692343697a269e8a8fb476fb1f13cc1b13bb1e27))
* Implement/draft fast-path falsely concludes 'already satisfied' (empty diff) on tickets requiring new code — 2 confirmed occurrences (20260816T072353Z-implement-draft-fast-path-falsely-conclu-2c7b) ([#2924](https://github.com/damien-robotsix/robotsix-mill/issues/2924)) ([dfd9a88](https://github.com/damien-robotsix/robotsix-mill/commit/dfd9a88b53cfaff983109d1ae6829335d3ddc268))
* **implement:** stop summary verification flagging non-file claims ([#2932](https://github.com/damien-robotsix/robotsix-mill/issues/2932)) ([e35cbcc](https://github.com/damien-robotsix/robotsix-mill/commit/e35cbcc42b43722f4145ec7916c4920b4e80d2ea))
* **ingest:** close the dedup check-then-create race ([#2951](https://github.com/damien-robotsix/robotsix-mill/issues/2951)) ([95395f9](https://github.com/damien-robotsix/robotsix-mill/commit/95395f900422bef82a7174c332079632be6e73c7))
* reattach the UI stage hadolint ignore to its RUN ([#2921](https://github.com/damien-robotsix/robotsix-mill/issues/2921)) ([d1b2fce](https://github.com/damien-robotsix/robotsix-mill/commit/d1b2fce70f7af177d1834cd0f07855aeea34d1f3))
* **resume:** clear a tripped implement-review cycle cap on resume-blocked ([#2963](https://github.com/damien-robotsix/robotsix-mill/issues/2963)) ([3dae827](https://github.com/damien-robotsix/robotsix-mill/commit/3dae827009acac7c3ef904b580d5ecd0ec92c2f1))
* Review stage replays a stale cached 'request changes' verdict, trapping tickets in the implement/review cycle ceiling (20260822T235513Z-review-stage-replays-a-stale-cached-requ-6abc) [WIP] ([#2976](https://github.com/damien-robotsix/robotsix-mill/issues/2976)) ([6c34e7e](https://github.com/damien-robotsix/robotsix-mill/commit/6c34e7e26f33005b91944eaa66c701e697c84017))
* **review:** key the outcome cache on the reviewer, not just its inputs ([#2957](https://github.com/damien-robotsix/robotsix-mill/issues/2957)) ([b0e0eda](https://github.com/damien-robotsix/robotsix-mill/commit/b0e0eda9e9528ee0b1f9e65a2521e6a75f6d9e76))
* **stages:** stop five self-inflicted causes of blocked tickets ([#2956](https://github.com/damien-robotsix/robotsix-mill/issues/2956)) ([a34839e](https://github.com/damien-robotsix/robotsix-mill/commit/a34839e3df66dc032d57923e767509ff9e80e976))


### Documentation

* Remove stale `_check_advanced.py` reference from `secrets.py` docstring (20260821T180450Z-remove-stale-check-advanced-py-reference-b1d5) ([#2967](https://github.com/damien-robotsix/robotsix-mill/issues/2967)) ([97117bc](https://github.com/damien-robotsix/robotsix-mill/commit/97117bcafeacdeccf71e7256a3937c1e8a80d128))

## [0.10.1](https://github.com/damien-robotsix/robotsix-mill/compare/v0.10.0...v0.10.1) (2026-08-17)


### Bug Fixes

* close the pydantic-ai scratch event loop after agent runs ([#2917](https://github.com/damien-robotsix/robotsix-mill/issues/2917)) ([fe52e7c](https://github.com/damien-robotsix/robotsix-mill/commit/fe52e7c51aa6f9f8df1b450f1f94b4d0418d7c49))
* Handle OpenRouter finish_reason='error' as non-retriable provider fault in all pipeline stages (20260816T154125Z-handle-openrouter-finish-reason-error-as-2d2a) ([#2915](https://github.com/damien-robotsix/robotsix-mill/issues/2915)) ([cafb726](https://github.com/damien-robotsix/robotsix-mill/commit/cafb726d1aa3a327d4e93aa7822dc40b41afe820))
* Ingest dedup always fails open: dedup.yaml prompt directives (read_file/list_dir) trip the prompt/tool guard when repo_dir=None (20260816T211944Z-ingest-dedup-always-fails-open-dedup-yam-fea8) ([#2912](https://github.com/damien-robotsix/robotsix-mill/issues/2912)) ([5bfdd4b](https://github.com/damien-robotsix/robotsix-mill/commit/5bfdd4bd805154931cc367f4a783515535b9bfc6))

## [0.10.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.9.0...v0.10.0) (2026-08-16)


### Features

* Adopt the shared @robotsix/ui config panel; stop rejecting secrets on PUT /config (20260802T192012Z-adopt-the-shared-robotsix-ui-config-pane-aadb) ([#2824](https://github.com/damien-robotsix/robotsix-mill/issues/2824)) ([92844d8](https://github.com/damien-robotsix/robotsix-mill/commit/92844d88569601104e6c5c1804180f70e4081682))
* Fleet-wide notification service with a robotsix-chat sink — mill's BLOCKED alerts have never fired (20260809T115025Z-fleet-wide-notification-service-with-a-r-444f) ([#2872](https://github.com/damien-robotsix/robotsix-mill/issues/2872)) ([63b8aae](https://github.com/damien-robotsix/robotsix-mill/commit/63b8aae9d147d7ae84ef6811b57039ca1fac9ec0))

## [0.9.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.8.0...v0.9.0) (2026-08-16)


### Features

* Scope-triage should reject tickets whose domain concepts don't exist in the repo (20260814T232305Z-scope-triage-should-reject-tickets-whose-36fa) ([#2901](https://github.com/damien-robotsix/robotsix-mill/issues/2901)) ([fe95d75](https://github.com/damien-robotsix/robotsix-mill/commit/fe95d757abbc490c1b04ba84838b3a099436de0b))


### Documentation

* document the LLM context-bounding config keys added by PRs [#2902](https://github.com/damien-robotsix/robotsix-mill/issues/2902)/[#2904](https://github.com/damien-robotsix/robotsix-mill/issues/2904)/[#2906](https://github.com/damien-robotsix/robotsix-mill/issues/2906) (20260816T003037Z-docs-document-the-llm-context-bounding-c-89b4) ([#2908](https://github.com/damien-robotsix/robotsix-mill/issues/2908)) ([a14b05f](https://github.com/damien-robotsix/robotsix-mill/commit/a14b05f637db6928f992b944f1ff7acc5479b3c4))

## [0.8.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.7.0...v0.8.0) (2026-08-14)


### Features

* Emit per-call LLM input-token metric tagged (stage_name, model) for cost attribution (20260814T213129Z-emit-per-call-llm-input-token-metric-tag-1e81) ([#2899](https://github.com/damien-robotsix/robotsix-mill/issues/2899)) ([8a926cb](https://github.com/damien-robotsix/robotsix-mill/commit/8a926cb87f93a24801223df8f73a07847e6cca00))

## [0.7.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.6.0...v0.7.0) (2026-08-14)


### Features

* agent_limitation — Reviewer-agreement classifier returned DISAGREE for purely administrative reviewer feedbac (20260807T145619Z-agent-limitation-reviewer-agreement-clas-fb70) ([#2843](https://github.com/damien-robotsix/robotsix-mill/issues/2843)) ([fd1821f](https://github.com/damien-robotsix/robotsix-mill/commit/fd1821f8b62065a8052146a5117ba96ab27ff0d4))
* Display per-job CI status in the merge-info drawer (board-mill.js) (20260809T161458Z-display-per-job-ci-status-in-the-merge-i-1c0f) ([#2878](https://github.com/damien-robotsix/robotsix-mill/issues/2878)) ([601a90b](https://github.com/damien-robotsix/robotsix-mill/commit/601a90b71e5f23d4eade83256c8ea4165927cf9a))
* Emit a ticket state-change notification so paused chat monitors can wake (20260809T145846Z-emit-a-ticket-state-change-notification-c521) ([#2874](https://github.com/damien-robotsix/robotsix-mill/issues/2874)) ([d7024b0](https://github.com/damien-robotsix/robotsix-mill/commit/d7024b0639fd8c51bd33960679ec1ead7d3999f1))
* Expose a chat-allowlisted endpoint to close/resolve an open [ASK_USER] comment thread (20260809T102651Z-expose-a-chat-allowlisted-endpoint-to-cl-a869) ([#2870](https://github.com/damien-robotsix/robotsix-mill/issues/2870)) ([93d2d2a](https://github.com/damien-robotsix/robotsix-mill/commit/93d2d2a8792935619c10b4d940cf70b62de11169))
* Expose the diagnostic event store over the API (GET /diagnostic-events) — the CI-failure learning loop is unobservable (20260809T062409Z-expose-the-diagnostic-event-store-over-t-213c) ([#2864](https://github.com/damien-robotsix/robotsix-mill/issues/2864)) ([4c417fe](https://github.com/damien-robotsix/robotsix-mill/commit/4c417fe61d28e10ebc27b19b7ca1fb4e79cdada4))
* Harden forge-auth configuration validation and recovery (20260802T184753Z-harden-forge-auth-configuration-validati-e75b) ([#2868](https://github.com/damien-robotsix/robotsix-mill/issues/2868)) ([0bf63d0](https://github.com/damien-robotsix/robotsix-mill/commit/0bf63d0409dba15e29bedc561e535c28bbbe5e5c))
* Missing tool: force rebase of stale PRs from human_mr_approval state (20260809T060436Z-missing-tool-force-rebase-of-stale-prs-f-6303) ([#2861](https://github.com/damien-robotsix/robotsix-mill/issues/2861)) ([c5f5a40](https://github.com/damien-robotsix/robotsix-mill/commit/c5f5a40c8782e054edf2c10b34ca6a4d9e6925a7))
* Monitor for upstream CI breakage on target branch should block PRs before exhausting auto-fix cycles (20260805T105204Z-monitor-for-upstream-ci-breakage-on-targ-b553) ([#2839](https://github.com/damien-robotsix/robotsix-mill/issues/2839)) ([6196e94](https://github.com/damien-robotsix/robotsix-mill/commit/6196e945d1d91ee3b0cdcfd295324b70245e2953))
* Skip human approval re-request when sensitive-path PR diff is identical to previously approved diff (20260808T091309Z-skip-human-approval-re-request-when-sens-b0c0) ([#2851](https://github.com/damien-robotsix/robotsix-mill/issues/2851)) ([4636479](https://github.com/damien-robotsix/robotsix-mill/commit/46364799f848e696acfe8ea9e1f787fc9621bbbb))


### Bug Fixes

* add is_disk_full_error check to retry.py is_transient to avoid burning retries on ENOSPC (20260810T075109Z-fix-add-is-disk-full-error-check-to-retr-5fac) ([#2887](https://github.com/damien-robotsix/robotsix-mill/issues/2887)) ([2aee51f](https://github.com/damien-robotsix/robotsix-mill/commit/2aee51f17e905dde8c61cd4d8449e1e73eaec813))
* Add verification gate for implement agent's work-completion claims before accepting summary (20260812T031006Z-add-verification-gate-for-implement-agen-dd30) ([#2891](https://github.com/damien-robotsix/robotsix-mill/issues/2891)) ([c58697f](https://github.com/damien-robotsix/robotsix-mill/commit/c58697f835653afbb425a0e500ee179d8087062b))
* agent_limitation — The agent made 3 edit_file calls (ids: 65fd17ba7dc5e633, 28b6bb9e84a843b1, 29d3f782a7f58de (20260807T203600Z-agent-limitation-the-agent-made-3-edit-f-29d7) ([#2885](https://github.com/damien-robotsix/robotsix-mill/issues/2885)) ([c5ae727](https://github.com/damien-robotsix/robotsix-mill/commit/c5ae727c96f0f8ec4fe66df047f1e03a5e6e4cd5))
* agent_limitation — The implement agent's pre-flight scope gate mis-classified this PR as 'no Python files tou (20260804T123615Z-agent-limitation-the-implement-agent-s-p-469f) ([#2837](https://github.com/damien-robotsix/robotsix-mill/issues/2837)) ([a53532e](https://github.com/damien-robotsix/robotsix-mill/commit/a53532e7500a249f6ee229e2a516afc58322e24d))
* Answering an implement clarifying question should clear the stale-spec/fingerprint guard so the ticket doesn't re-block on resume (20260809T221733Z-answering-an-implement-clarifying-questi-718f) ([#2886](https://github.com/damien-robotsix/robotsix-mill/issues/2886)) ([14c860c](https://github.com/damien-robotsix/robotsix-mill/commit/14c860ce32a2b36edc64215c78d49ea1c48fb699))
* bespoke:security-posture-audit errors on hexarchy: ticket not found in any configured board (3×, trending up) (20260808T105912Z-bespoke-security-posture-audit-errors-on-4dc4) ([#2853](https://github.com/damien-robotsix/robotsix-mill/issues/2853)) ([c80bdba](https://github.com/damien-robotsix/robotsix-mill/commit/c80bdba0531989f0fbc2556b80a464e9e47bf85f))
* CI failure: CI on main (20260810T130051Z-ci-failure-ci-on-main-7383) ([#2845](https://github.com/damien-robotsix/robotsix-mill/issues/2845)) ([3c6670d](https://github.com/damien-robotsix/robotsix-mill/commit/3c6670d000f2e68cf52fc51baca21bb67a9d83ce))
* CI-failure fix creation should consider token-permission issues as a root cause category (20260809T060437Z-ci-failure-fix-creation-should-consider-ea88) ([#2862](https://github.com/damien-robotsix/robotsix-mill/issues/2862)) ([d12dbd8](https://github.com/damien-robotsix/robotsix-mill/commit/d12dbd884513c248edd8300444317a2937c90840))
* ci-fix: stop advertising "Resume to retry" on fingerprint-repeat blocks (20260808T182349Z-ci-fix-stop-advertising-resume-to-retry-a6b0) ([#2854](https://github.com/damien-robotsix/robotsix-mill/issues/2854)) ([89170b2](https://github.com/damien-robotsix/robotsix-mill/commit/89170b2a7b9adb438fdebf3ded3b5f3d1fab66f1))
* config drift: ci_fix_max_iterations default mismatch (model=3, config.example.json=5) (20260809T063902Z-config-drift-ci-fix-max-iterations-defau-e6ff) ([#2867](https://github.com/damien-robotsix/robotsix-mill/issues/2867)) ([37c95ab](https://github.com/damien-robotsix/robotsix-mill/commit/37c95ab6a8d56a9b64c0b9cb9cb7ce1628cb9c9a))
* config drift: ci_fix_wait_timeout_s default mismatch (model=900.0, json=1500.0) (20260810T022411Z-config-drift-ci-fix-wait-timeout-s-defau-484f) ([#2879](https://github.com/damien-robotsix/robotsix-mill/issues/2879)) ([b148875](https://github.com/damien-robotsix/robotsix-mill/commit/b14887519ff9696a0adf3fd0b13fb775db9d16cb))
* config drift: rebase_drop_exempt_paths missing `.secrets.baseline` entry (20260810T022411Z-config-drift-rebase-drop-exempt-paths-mi-40c6) ([#2880](https://github.com/damien-robotsix/robotsix-mill/issues/2880)) ([33e1ad5](https://github.com/damien-robotsix/robotsix-mill/commit/33e1ad564a0bd8fc8178c537feb3e4cce4fa0a34))
* config_sync pass ignores the _MODEL_FIELDS_NOT_IN_JSON allowlist and files false-positive drift drafts (20260809T125856Z-config-sync-pass-ignores-the-model-field-9d7f) ([#2873](https://github.com/damien-robotsix/robotsix-mill/issues/2873)) ([7a4e968](https://github.com/damien-robotsix/robotsix-mill/commit/7a4e968e3482dbf086d7204ebbdd5d3be6e4311a))
* Detect merge conflicts in the fix cycle and escalate instead of retrying (20260808T190210Z-detect-merge-conflicts-in-the-fix-cycle-4996) ([#2855](https://github.com/damien-robotsix/robotsix-mill/issues/2855)) ([d3f061e](https://github.com/damien-robotsix/robotsix-mill/commit/d3f061e82f9e20f1d58189d78227787174e1002c))
* Documentation stage calls ask_user (and attempts source edits) without pausing the ticket, leaving a merge-blocking [ASK_USER] thread (20260809T100924Z-documentation-stage-calls-ask-user-and-a-4cd9) ([#2869](https://github.com/damien-robotsix/robotsix-mill/issues/2869)) ([46a7b84](https://github.com/damien-robotsix/robotsix-mill/commit/46a7b84bd8bbbbbb8c4e76371bc1b97b16042391))
* Fix _changelog_validate.py: don't skip fragment validation when repo uses both release-please and towncrier (20260812T075808Z-fix-changelog-validate-py-don-t-skip-fra-9bbc) ([#2893](https://github.com/damien-robotsix/robotsix-mill/issues/2893)) ([4f4172b](https://github.com/damien-robotsix/robotsix-mill/commit/4f4172b688d88830665ebd42acda73184df45299))
* Fix triage NO_CHANGE path: verify branch is merged to main before closing as DONE (20260809T155749Z-fix-triage-no-change-path-verify-branch-bbcc) ([#2875](https://github.com/damien-robotsix/robotsix-mill/issues/2875)) ([8fc2ae4](https://github.com/damien-robotsix/robotsix-mill/commit/8fc2ae412b6ee7848845ebe79d0d1411cde8fbdf))
* Fix verification gate: extend _verify_summary_claims to handle 'added X to Y' phrasings and verify modifications via git diff (20260812T175136Z-fix-verification-gate-extend-verify-summ-1dac) ([#2895](https://github.com/damien-robotsix/robotsix-mill/issues/2895)) ([8dba9bf](https://github.com/damien-robotsix/robotsix-mill/commit/8dba9bf2abe2b85af5a9e8134193cfb3e45523ac))
* Implement agent adds stale paths to docs/modules.yaml without verifying file existence (2nd occurrence) (20260812T030204Z-implement-agent-adds-stale-paths-to-docs-f451) ([#2890](https://github.com/damien-robotsix/robotsix-mill/issues/2890)) ([c7d2e89](https://github.com/damien-robotsix/robotsix-mill/commit/c7d2e8961fddebdbef9ae0563175dc31ea90dbfa))
* Implement cycle retry limit should skip trivial cosmetic issues (20260807T221416Z-implement-cycle-retry-limit-should-skip-0a1c) ([#2846](https://github.com/damien-robotsix/robotsix-mill/issues/2846)) ([f5022c7](https://github.com/damien-robotsix/robotsix-mill/commit/f5022c721de8ce1dd7c0623a0c91828112ddf659))
* implement reports files it never wrote — no per-pass baseline, so a no-op sendback measures as 'passed' (20260809T115003Z-implement-reports-files-it-never-wrote-n-903b) ([#2871](https://github.com/damien-robotsix/robotsix-mill/issues/2871)) ([2a72f3a](https://github.com/damien-robotsix/robotsix-mill/commit/2a72f3ad4cc5c244fca326da0e23edb8c4fc5c80))
* optimization — The refine agent (sonnet, observation e3e5ef920f3d3319) produced 13,250 output tokens at $ (20260809T023020Z-optimization-the-refine-agent-sonnet-obs-7d4c) ([#2859](https://github.com/damien-robotsix/robotsix-mill/issues/2859)) ([4057142](https://github.com/damien-robotsix/robotsix-mill/commit/4057142d59bbd60e533154b53e91ad498eaecd96))
* pass_runner: same-board drafts bypass gap-id dedup — bespoke passes re-file identical tickets every run (20260809T061837Z-pass-runner-same-board-drafts-bypass-gap-0815) ([#2863](https://github.com/damien-robotsix/robotsix-mill/issues/2863)) ([0ea1bfe](https://github.com/damien-robotsix/robotsix-mill/commit/0ea1bfea4c363642bdf68779cc10eac5e8837821))
* stop blocking resume runs whose branch carries committed work ([#2896](https://github.com/damien-robotsix/robotsix-mill/issues/2896)) ([999609b](https://github.com/damien-robotsix/robotsix-mill/commit/999609bd57819d1eb52d8874be58dc8a254af023))
* stop blocking tickets on four recoverable conditions ([#2884](https://github.com/damien-robotsix/robotsix-mill/issues/2884)) ([1b34ada](https://github.com/damien-robotsix/robotsix-mill/commit/1b34adadacf024de1e633bb6e4e8fc93578db6e7))
* stop the four guards that made BLOCKED a one-way door ([#2866](https://github.com/damien-robotsix/robotsix-mill/issues/2866)) ([f8da7d5](https://github.com/damien-robotsix/robotsix-mill/commit/f8da7d5052da22e0d42a127d581e719280625507))
* survey parse error on robotsix-central-deploy: no JSON object in model response (2×) (20260807T013323Z-survey-parse-error-on-robotsix-central-d-e28c) ([#2842](https://github.com/damien-robotsix/robotsix-mill/issues/2842)) ([9207e5a](https://github.com/damien-robotsix/robotsix-mill/commit/9207e5ade9a7c23b95a1d0283934f9046fa784c4))
* trace-review files one draft per finding and misroutes across boards — one trace produced 4 drafts on 2 boards (20260809T062849Z-trace-review-files-one-draft-per-finding-87ba) ([#2865](https://github.com/damien-robotsix/robotsix-mill/issues/2865)) ([b03d7fe](https://github.com/damien-robotsix/robotsix-mill/commit/b03d7fe39a2d7e1ac8fa33d4d32119e54f621795))


### Documentation

* Fix stale module count in AGENT.md: says 19 modules, actual is 20 (20260812T075808Z-fix-stale-module-count-in-agent-md-says-eac5) ([#2892](https://github.com/damien-robotsix/robotsix-mill/issues/2892)) ([b2a2e80](https://github.com/damien-robotsix/robotsix-mill/commit/b2a2e80bb2c6bfde9eda6c3d2823ce20c83dceeb))
* Reorganize module deploy: align to per-module layout (src/docs/tests) (20260809T035024Z-reorganize-module-deploy-align-to-per-mo-e3e4) ([#2857](https://github.com/damien-robotsix/robotsix-mill/issues/2857)) ([c76c5b5](https://github.com/damien-robotsix/robotsix-mill/commit/c76c5b5a71f2eac8cf7877da3725e2754c4f5eca))
* Reorganize module skills: align to per-module layout (src/docs/tests) (20260809T035024Z-reorganize-module-skills-align-to-per-mo-78fd) ([#2858](https://github.com/damien-robotsix/robotsix-mill/issues/2858)) ([bb7c284](https://github.com/damien-robotsix/robotsix-mill/commit/bb7c284676dc7ba90b188a7caaad37c4f6429f81))

## [0.6.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.5.0...v0.6.0) (2026-08-10)


### Features

* Add pre-commit hook to enforce `.trivyignore` expiry annotations (20260804T143808Z-add-pre-commit-hook-to-enforce-trivyigno-a70c) ([#2838](https://github.com/damien-robotsix/robotsix-mill/issues/2838)) ([43ec348](https://github.com/damien-robotsix/robotsix-mill/commit/43ec34832359c36bb4e0f63a0bccfe907468408c))
* Improve CI failure diagnosis by exposing job-level status in the mill board API (20260803T092623Z-improve-ci-failure-diagnosis-by-exposing-be21) ([#2821](https://github.com/damien-robotsix/robotsix-mill/issues/2821)) ([fb31255](https://github.com/damien-robotsix/robotsix-mill/commit/fb312553684ffe0822ce9092006b2ba14431a61c))
* run agents through llmio's tier-fallback loop ([#2830](https://github.com/damien-robotsix/robotsix-mill/issues/2830)) ([d4a2b97](https://github.com/damien-robotsix/robotsix-mill/commit/d4a2b97a6d507640af9562d3aa2e05b4ed808698))


### Bug Fixes

* agent_limitation — Every run_command invocation in the trace is polluted by a sandbox env hook that triggers (20260804T122541Z-agent-limitation-every-run-command-invoc-d8ab) ([#2835](https://github.com/damien-robotsix/robotsix-mill/issues/2835)) ([91ee9b9](https://github.com/damien-robotsix/robotsix-mill/commit/91ee9b93e9a75c76ac9ce36f2743bf37ab066907))
* agent_limitation — Root AGENT span 9f475bc14081061b ('test_gap run') ended at ERROR 'UnexpectedModelBehavior: (20260804T122541Z-agent-limitation-root-agent-span-9f475bc-2d49) ([#2836](https://github.com/damien-robotsix/robotsix-mill/issues/2836)) ([c79873e](https://github.com/damien-robotsix/robotsix-mill/commit/c79873e69213fdc782201ca533144b264b9cfa53))

## [0.5.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.4.0...v0.5.0) (2026-08-09)


### Features

* Move periodic-agent interval from global config into per-agent YAML (overridable by overlay) (20260809T062413Z-move-periodic-agent-interval-from-global-0b63) ([#2819](https://github.com/damien-robotsix/robotsix-mill/issues/2819)) ([ddfe7e3](https://github.com/damien-robotsix/robotsix-mill/commit/ddfe7e38ac78ff94c9e8c7c4c17c94cb37fd0534))


### Bug Fixes

* **diagnostic:** register the concrete checks so the pass stops running zero ([#2820](https://github.com/damien-robotsix/robotsix-mill/issues/2820)) ([ef463f0](https://github.com/damien-robotsix/robotsix-mill/commit/ef463f01dd709a46132c4db6276cf5658f320488))
* **implement:** stop resume-blocked being a no-op against the preflight guards ([#2818](https://github.com/damien-robotsix/robotsix-mill/issues/2818)) ([625a36d](https://github.com/damien-robotsix/robotsix-mill/commit/625a36d62e38ee77cd9359d9360a6f06dafbd506))
* **rebase:** exempt .secrets.baseline from the drop guard ([#2817](https://github.com/damien-robotsix/robotsix-mill/issues/2817)) ([d5ecfd8](https://github.com/damien-robotsix/robotsix-mill/commit/d5ecfd8d270510c8fda6d64af287adf422dee74c))
* **rebase:** stop the drop guard advising a retry that cannot work ([#2815](https://github.com/damien-robotsix/robotsix-mill/issues/2815)) ([ef68d95](https://github.com/damien-robotsix/robotsix-mill/commit/ef68d9595d91aff5d20584a37f26335ec7a618dc))

## [0.4.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.3.0...v0.4.0) (2026-08-09)


### Features

* Autonomous MR lifecycle: mill rebases conflicted PRs, merges mergeable PRs continuously, escalates only on validity doubts (20260808T075448Z-autonomous-mr-lifecycle-mill-rebases-con-958d) ([#2814](https://github.com/damien-robotsix/robotsix-mill/issues/2814)) ([610a594](https://github.com/damien-robotsix/robotsix-mill/commit/610a59411a43cb11a07cc6d4fd9d2d9cf15fbe76))


### Bug Fixes

* **release:** don't fail lock-sync when the release branch is gone ([#2812](https://github.com/damien-robotsix/robotsix-mill/issues/2812)) ([5db323b](https://github.com/damien-robotsix/robotsix-mill/commit/5db323b101b9fde919208bf2392bd702d0481726))

## [0.3.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.2.1...v0.3.0) (2026-08-09)


### Features

* **periodic:** cap the drafts one periodic pass run can create ([#2810](https://github.com/damien-robotsix/robotsix-mill/issues/2810)) ([e9e513c](https://github.com/damien-robotsix/robotsix-mill/commit/e9e513caeb28a4c840e2139cbcdda8ccb3b738f1))


### Bug Fixes

* **deliver:** keep the changelog kind so PR titles are not all chore ([#2806](https://github.com/damien-robotsix/robotsix-mill/issues/2806)) ([cae58bb](https://github.com/damien-robotsix/robotsix-mill/commit/cae58bb3b96c4b3c68ac579e3ced6debcad7c6fc))
* **implement:** unclaim a dropped fragment from modules.yaml ([#2809](https://github.com/damien-robotsix/robotsix-mill/issues/2809)) ([e0f996a](https://github.com/damien-robotsix/robotsix-mill/commit/e0f996a344d4bc42e6712817562ded9d4fbc8cf6))
* **periodic:** credit_balance was wired to a non-pass-shaped runner ([#2811](https://github.com/damien-robotsix/robotsix-mill/issues/2811)) ([40bfaca](https://github.com/damien-robotsix/robotsix-mill/commit/40bfaca7a6a0002f91093446e17f7980070126ae))

## [0.2.1](https://github.com/damien-robotsix/robotsix-mill/compare/v0.2.0...v0.2.1) (2026-08-09)


### Bug Fixes

* **deliver:** emit conventional-commit subjects so releases see mill's work ([#2802](https://github.com/damien-robotsix/robotsix-mill/issues/2802)) ([bdb2e33](https://github.com/damien-robotsix/robotsix-mill/commit/bdb2e33c4578fddb74996703e8e37c7483c80e8d))

## [0.2.0](https://github.com/damien-robotsix/robotsix-mill/compare/v0.1.0...v0.2.0) (2026-08-08)


### Features

* **config:** report pinned settings that shadow a changed default ([#2771](https://github.com/damien-robotsix/robotsix-mill/issues/2771)) ([74cb5e2](https://github.com/damien-robotsix/robotsix-mill/commit/74cb5e2a77b072a25b9c051075e1ac22fd81cffe))
* **merge:** let an operator send a reviewed PR back to implement ([#2652](https://github.com/damien-robotsix/robotsix-mill/issues/2652)) ([e3227eb](https://github.com/damien-robotsix/robotsix-mill/commit/e3227ebda1611d4e7658e9893ae9d2460d184dce))
* **refine:** standards gate — discard drafts whose goal violates robotsix-standards ([#2784](https://github.com/damien-robotsix/robotsix-mill/issues/2784)) ([6cbd55f](https://github.com/damien-robotsix/robotsix-mill/commit/6cbd55fb07ad8da9e9f5f9e87ec34e5d08b9b0af))
* **release:** static version and release-please ([#2793](https://github.com/damien-robotsix/robotsix-mill/issues/2793)) ([fc1fc89](https://github.com/damien-robotsix/robotsix-mill/commit/fc1fc895c2a76367d75dfbbb72f8a37b7e22f050))
* resume-blocked accepts an operator note to bypass the stale-spec guard ([#2301](https://github.com/damien-robotsix/robotsix-mill/issues/2301)) ([45ac4ea](https://github.com/damien-robotsix/robotsix-mill/commit/45ac4eaa573798c0ab5db71e5bdf529deb7b0bd7))
* **sandbox:** cap each sandbox's CPU with sandbox_cpus ([#2719](https://github.com/damien-robotsix/robotsix-mill/issues/2719)) ([e984f9b](https://github.com/damien-robotsix/robotsix-mill/commit/e984f9b7d494ed666a5142d1abdde968ad96116d))


### Bug Fixes

* **agents:** use llmio's task_budget clamp instead of mill's own workarounds ([#2728](https://github.com/damien-robotsix/robotsix-mill/issues/2728)) ([482ec2d](https://github.com/damien-robotsix/robotsix-mill/commit/482ec2deed2b030d29ab4c1408c74fb4aaa052eb))
* **agents:** write changelog fragments instead of editing CHANGELOG.md ([#2769](https://github.com/damien-robotsix/robotsix-mill/issues/2769)) ([0620a6f](https://github.com/damien-robotsix/robotsix-mill/commit/0620a6f33ae31d230f92d8dc5b6259d361c443b2))
* await async tools in implement progress wrapper ([#2394](https://github.com/damien-robotsix/robotsix-mill/issues/2394)) ([a173450](https://github.com/damien-robotsix/robotsix-mill/commit/a1734501b0e9e236c6c5e34cb085c7b4c8e89a49))
* **board:** remove the column-move control and its 500ing route ([#2724](https://github.com/damien-robotsix/robotsix-mill/issues/2724)) ([0d53526](https://github.com/damien-robotsix/robotsix-mill/commit/0d53526688afa5e4b4baf22587d74c555571f30d))
* **changelog:** map a kind onto the repo's own towncrier spelling ([#2776](https://github.com/damien-robotsix/robotsix-mill/issues/2776)) ([2c0743f](https://github.com/damien-robotsix/robotsix-mill/commit/2c0743f4b10a871a45786e967b24cf2d07b6e93b))
* **changelog:** skip validation on release-please repos ([#2791](https://github.com/damien-robotsix/robotsix-mill/issues/2791)) ([46a5613](https://github.com/damien-robotsix/robotsix-mill/commit/46a5613916b6608a5da3f62d5653ae99bd4bb5d4))
* **ci_fix:** bound the empty-commit CI refresh so real failures reach the fix agent ([#2723](https://github.com/damien-robotsix/robotsix-mill/issues/2723)) ([92de273](https://github.com/damien-robotsix/robotsix-mill/commit/92de27344fb52938b717404168bb8fb45817a3d1))
* **ci_fix:** stop the stage killing its own agent mid-verify-loop ([#2737](https://github.com/damien-robotsix/robotsix-mill/issues/2737)) ([379a0d4](https://github.com/damien-robotsix/robotsix-mill/commit/379a0d499896af2de318be48d665545ccc54b6cb))
* **config:** restore JSON config-file sourcing on Settings ([#2717](https://github.com/damien-robotsix/robotsix-mill/issues/2717)) ([a117a7a](https://github.com/damien-robotsix/robotsix-mill/commit/a117a7a8d19e17e44e453ca123d384001206e62d))
* **config:** restore secrets sourcing + surface missing creds on the board ([#2720](https://github.com/damien-robotsix/robotsix-mill/issues/2720)) ([fcae936](https://github.com/damien-robotsix/robotsix-mill/commit/fcae936b936646026e2d010aa0a670d0dea573dc))
* **deps:** bump cryptography to 50.0.0 to clear main's audit failure ([#2760](https://github.com/damien-robotsix/robotsix-mill/issues/2760)) ([c87e2ee](https://github.com/damien-robotsix/robotsix-mill/commit/c87e2ee1503ac35d88e4cf37467bddfcb9977796))
* **deps:** bump mcp 1.27.2 -&gt; 1.28.1 (CVE-2026-59950) ([#2396](https://github.com/damien-robotsix/robotsix-mill/issues/2396)) ([d60bc2a](https://github.com/damien-robotsix/robotsix-mill/commit/d60bc2abcf0e8c5298381f909ccb77306ad830b3))
* **implement:** changelog-only review re-spawn short-circuits to BLOCKED in preflight (b92d, v5 — supersedes [#2642](https://github.com/damien-robotsix/robotsix-mill/issues/2642)) ([#2645](https://github.com/damien-robotsix/robotsix-mill/issues/2645)) ([cf8cb95](https://github.com/damien-robotsix/robotsix-mill/commit/cf8cb95d25714b48b7376ee6fe652767f33670e3))
* **implement:** don't block a resume whose edits already landed ([#2766](https://github.com/damien-robotsix/robotsix-mill/issues/2766)) ([3fdf4fe](https://github.com/damien-robotsix/robotsix-mill/commit/3fdf4fe38f313c9ef031440743694ed533342316))
* **implement:** don't take an LLM-free bypass when a reviewer asked for changes ([#2664](https://github.com/damien-robotsix/robotsix-mill/issues/2664)) ([59abf50](https://github.com/damien-robotsix/robotsix-mill/commit/59abf5011ef3ac2fd96594c212ec623bbb6e01d9))
* **implement:** flood guard counts newly added files, not every file ([#2770](https://github.com/damien-robotsix/robotsix-mill/issues/2770)) ([e7844d4](https://github.com/damien-robotsix/robotsix-mill/commit/e7844d4954fe235d986ce2610a73adbbff3f311f))
* **implement:** preserve uncommitted work on resume + loosen large-file loop-guard ([#2596](https://github.com/damien-robotsix/robotsix-mill/issues/2596)) ([c92cf2a](https://github.com/damien-robotsix/robotsix-mill/commit/c92cf2a8eb949dc29d3328db3570f0d521364ee5))
* **implement:** refund the spawn budget when a ticket makes progress ([#2637](https://github.com/damien-robotsix/robotsix-mill/issues/2637)) ([8d1dab2](https://github.com/damien-robotsix/robotsix-mill/commit/8d1dab2f093422ca5156594821ab2ab1afbbc94d))
* **implement:** resume guard routes to DELIVERABLE so the PR actually opens ([#2599](https://github.com/damien-robotsix/robotsix-mill/issues/2599)) ([2a04e3a](https://github.com/damien-robotsix/robotsix-mill/commit/2a04e3ad216fdf1736efa1047fe95f563f4c3baf))
* **limits:** disable per-ticket budget caps and drop agent max_tokens ([#2764](https://github.com/damien-robotsix/robotsix-mill/issues/2764)) ([59b9ac4](https://github.com/damien-robotsix/robotsix-mill/commit/59b9ac493e50c7b634ecbae952f145351152eaab))
* loop guard refused every command once a file was grepped 3 times ([#2377](https://github.com/damien-robotsix/robotsix-mill/issues/2377)) ([2183b7b](https://github.com/damien-robotsix/robotsix-mill/commit/2183b7bd6c51f9423e58ea74270bb40e0b96ee76))
* **merge:** bound the CI refresh to one empty commit per branch head ([#2726](https://github.com/damien-robotsix/robotsix-mill/issues/2726)) ([11b599a](https://github.com/damien-robotsix/robotsix-mill/commit/11b599a7bcf33b18cc1c05152a113c380515c3f4))
* **merge:** don't restart CI on every poll while checks are still running ([#2700](https://github.com/damien-robotsix/robotsix-mill/issues/2700)) ([c175f45](https://github.com/damien-robotsix/robotsix-mill/commit/c175f45f1a4e4d26b262c0e907ad349728445e30))
* **merge:** retry a merge rejected by a not-yet-reported required check ([#2729](https://github.com/damien-robotsix/robotsix-mill/issues/2729)) ([796b2bc](https://github.com/damien-robotsix/robotsix-mill/commit/796b2bc42321f00a7a6c52d4ef41c366fc522549))
* **merge:** stop the rebase drop guard blocking on registry files ([#2765](https://github.com/damien-robotsix/robotsix-mill/issues/2765)) ([8758194](https://github.com/damien-robotsix/robotsix-mill/commit/87581949b506f3e446383e23598f432a4fe0b85b))
* **modules:** drop changelog.d reintroduced by in-flight PRs ([#2799](https://github.com/damien-robotsix/robotsix-mill/issues/2799)) ([0caf552](https://github.com/damien-robotsix/robotsix-mill/commit/0caf552fd1e798bd5c3c7b0154c7eb0156345dff))
* **pass_runner:** stop the rollup source set from shadowing the scanner set ([#2715](https://github.com/damien-robotsix/robotsix-mill/issues/2715)) ([479b221](https://github.com/damien-robotsix/robotsix-mill/commit/479b221fa7d6f91bd17a3bc09ec46d83ba8729c5))
* **refine:** fall back to the draft instead of hard-blocking on a degenerate spec ([#2661](https://github.com/damien-robotsix/robotsix-mill/issues/2661)) ([de25137](https://github.com/damien-robotsix/robotsix-mill/commit/de25137f9407330abe0ddf3dbf5296f46db8f315))
* **refine:** prior-SKIP replay must not carry the old routing verdict ([#2650](https://github.com/damien-robotsix/robotsix-mill/issues/2650)) ([4b26172](https://github.com/damien-robotsix/robotsix-mill/commit/4b26172b9004f66cd5ec41d3afade6af0aa9c93c))
* **refine:** raise max_tokens to the task_budget floor; don't swallow API 400s ([#2727](https://github.com/damien-robotsix/robotsix-mill/issues/2727)) ([0e7b036](https://github.com/damien-robotsix/robotsix-mill/commit/0e7b0368edfa68c81281da34725fff3b99c46b0d))
* **refine:** suspicion patterns must defer to the classifier, not reject ([#2647](https://github.com/damien-robotsix/robotsix-mill/issues/2647)) ([229df9b](https://github.com/damien-robotsix/robotsix-mill/commit/229df9bb3a3701c7d904941c26b2fd79056ed9b2))
* **release:** mint an App token so release PRs get CI ([#2795](https://github.com/damien-robotsix/robotsix-mill/issues/2795)) ([1be9e06](https://github.com/damien-robotsix/robotsix-mill/commit/1be9e0688086f7681437e3060abac361497c5e6c))
* **release:** regenerate uv.lock on the release branch ([#2798](https://github.com/damien-robotsix/robotsix-mill/issues/2798)) ([d5d2f2a](https://github.com/damien-robotsix/robotsix-mill/commit/d5d2f2a9885ea10fe167cb3b3ade48359f6af9d7))
* **retrospect:** reject a draft whose body is a placeholder ([#2677](https://github.com/damien-robotsix/robotsix-mill/issues/2677)) ([bd30be7](https://github.com/damien-robotsix/robotsix-mill/commit/bd30be72d3b449dd0b40aaac980fcc5b52ce3e74))
* route green-CI behind-target PRs to REBASING instead of polling forever ([#2440](https://github.com/damien-robotsix/robotsix-mill/issues/2440)) ([398ac49](https://github.com/damien-robotsix/robotsix-mill/commit/398ac499bb06ce6ad3976379d80d2814fd7d37ac))
* **sandbox:** admit sandbox slots by priority instead of arrival order ([#2725](https://github.com/damien-robotsix/robotsix-mill/issues/2725)) ([3bb0db3](https://github.com/damien-robotsix/robotsix-mill/commit/3bb0db3465bc706b8cef4a5175caa25ab64f653b))
* **sandbox:** keep the uv/pip cache out of the RAM-backed /tmp ([#2714](https://github.com/damien-robotsix/robotsix-mill/issues/2714)) ([fed03fc](https://github.com/damien-robotsix/robotsix-mill/commit/fed03fcdef55ab8d207503ddad90a77afbfaadf7))
* **sandbox:** make max_global_concurrency a hard ceiling on live sandboxes ([#2713](https://github.com/damien-robotsix/robotsix-mill/issues/2713)) ([e8fd94b](https://github.com/damien-robotsix/robotsix-mill/commit/e8fd94bf7d972a6c4a29a5ed718c02df43369e0e))
* **sandbox:** re-attach egress proxy before every sandbox spawn ([#2282](https://github.com/damien-robotsix/robotsix-mill/issues/2282)) ([956eb3e](https://github.com/damien-robotsix/robotsix-mill/commit/956eb3ec476290eaf7b453950343fd4f4225d2ce))
* **stage-cache:** never store or replay a BLOCKED outcome ([#2666](https://github.com/damien-robotsix/robotsix-mill/issues/2666)) ([c3a4c5b](https://github.com/damien-robotsix/robotsix-mill/commit/c3a4c5bd1250689b9a1a73c71fbf032351384966))
* stop _check_progress from blocking the event loop on every ticket ([#2299](https://github.com/damien-robotsix/robotsix-mill/issues/2299)) ([e8d51a9](https://github.com/damien-robotsix/robotsix-mill/commit/e8d51a99b5c159ff06a9b16c5f71923f5a94a042))
* stop /health and /chat-skill from starving behind the agent thread pool ([#2297](https://github.com/damien-robotsix/robotsix-mill/issues/2297)) ([56cab17](https://github.com/damien-robotsix/robotsix-mill/commit/56cab17291ffae4d841ec05300b9d307cc495046))
* stop a full data volume from mass-blocking the board ([#2759](https://github.com/damien-robotsix/robotsix-mill/issues/2759)) ([bd1a9be](https://github.com/damien-robotsix/robotsix-mill/commit/bd1a9be29d23156425d25105452368bf8bba143c))
* stop periodic supervisor loops from blocking the event loop ([#2298](https://github.com/damien-robotsix/robotsix-mill/issues/2298)) ([be31d3f](https://github.com/damien-robotsix/robotsix-mill/commit/be31d3fe7dd4bac60797f31d7a309e56d8df96c1))
* **tests:** drop unused unittest.mock.patch import ([#2722](https://github.com/damien-robotsix/robotsix-mill/issues/2722)) ([3e59f97](https://github.com/damien-robotsix/robotsix-mill/commit/3e59f97b02daa3eee4ffda577e44cfad42c4970c))
* **tests:** langfuse helpers stopped enabling tracing after the config cutover ([#2718](https://github.com/damien-robotsix/robotsix-mill/issues/2718)) ([3496711](https://github.com/damien-robotsix/robotsix-mill/commit/3496711dfc1f09db7c76747fe90f50747aa8bbaa))
* three faults that dead-end tickets — retired-state rows, unbounded git, false rebase-drop ([#2632](https://github.com/damien-robotsix/robotsix-mill/issues/2632)) ([ccc09fd](https://github.com/damien-robotsix/robotsix-mill/commit/ccc09fdf082b132d596ab56eb8a75bf27aec49ea))
* treat SQLite 'database is locked' as transient and raise the busy timeout ([#2782](https://github.com/damien-robotsix/robotsix-mill/issues/2782)) ([10f1790](https://github.com/damien-robotsix/robotsix-mill/commit/10f17904f35fd757843f79cbddf0faa9c3ef45f0))
* two ways a ticket parks forever with no path forward ([#2646](https://github.com/damien-robotsix/robotsix-mill/issues/2646)) ([144eb4a](https://github.com/damien-robotsix/robotsix-mill/commit/144eb4a022dc8123a4053b154cfb6d68f82aaa56))
* unblock the merge pipeline — wire auto_merge_enabled + break the ci_fix deadlock ([#2629](https://github.com/damien-robotsix/robotsix-mill/issues/2629)) ([05bb516](https://github.com/damien-robotsix/robotsix-mill/commit/05bb516342d18562d2cc460ee2c89a037e8d76e5))
* **vcs:** stop reporting mill's own bots as a foreign human push ([#2663](https://github.com/damien-robotsix/robotsix-mill/issues/2663)) ([fc57318](https://github.com/damien-robotsix/robotsix-mill/commit/fc5731887c4afdab907b67964566e82b048626a1))
* **worker:** check the sandbox overlay filesystem in the disk gate ([#2768](https://github.com/damien-robotsix/robotsix-mill/issues/2768)) ([38354c2](https://github.com/damien-robotsix/robotsix-mill/commit/38354c2eb9085647518efdffcf95c92abbb8146d))
* **worker:** rank the global concurrency slot so priority works fleet-wide ([#2721](https://github.com/damien-robotsix/robotsix-mill/issues/2721)) ([69fb305](https://github.com/damien-robotsix/robotsix-mill/commit/69fb305981e1533a6d441693ccee0ef8efd41974))

## 0.1.0 (2026-08-08)

### Features

- Added a daily config pin-drift check. `config/config.json` pins ~288 settings and
  a pin always beats the model default, so changing a `Field(default=…)` is a no-op
  in production until someone edits the pin too. That silently reverted the move to
  weekly periodics — twelve generators ran daily for weeks at roughly 7× the
  intended ticket volume — and a change disabling the per-ticket spend caps. Both
  were found by hand, long after. The pass reports only drift not listed in
  `config_pin_drift_baseline`, so deliberate operator choices stay quiet. (config-pin-drift-check)
- Add a refine-time standards gate: for repos that follow robotsix-standards (auto-detected from the `robotsix-` id prefix, overridable per repo via `follows_standards` in repos.yaml), a single cheap LLM call discards agent-spawned drafts whose goal violates an explicit standards prohibition (e.g. "publish to npm" vs distribution-packaging.md's no-registry rule) before any refine budget is spent. The fetched standards context now also includes distribution-packaging.md and free-tier-only.md so both the gate and the refine agent see the fleet's prohibition rules. (refine-standards-gate)
- New `sandbox_cpus` setting caps each sandbox container's CPU, in cores
  (`MILL_SANDBOX_CPUS`, `0` = unlimited, the previous behaviour). Sandboxes
  already capped memory and PIDs but nothing bounded CPU, so
  `max_global_concurrency` bounded the sandbox *count* while host load stayed
  unbounded — N sandboxes could take N cores. Setting a quota makes the two
  proportional, which is what allows raising the concurrency cap on a small host. (sandbox-cpu-quota)
- Add outbound event mechanism that fires HTTP POSTs to configured subscriber URLs on every ticket state transition. Events carry ``{ticket_id, board_id, old_state, new_state, timestamp}``. Delivery is best-effort and asynchronous — subscriber downtime does not block or slow down ticket transitions. Configured via ``subscriber_urls`` and ``subscriber_shared_secret`` settings. (20260807T133210Z-emit-outbound-ticket-state-change-events-b31b)
- Auto-rebase PRs that become conflicted due to sibling merges: when a PR in human_mr_approval or waiting_auto_merge is detected as conflicted, the merge stage now tries the server-side update-branch API first — resolving base-moved-forward conflicts cheaply without invoking the rebase agent. Genuine content conflicts still fall through to the rebase agent as before. (20260807T210552Z-auto-rebase-prs-that-fall-into-merge-con-2f27)
- Add ``module_size`` periodic agent: scans source and test files for
  excessive line counts and proposes concrete split tickets for the
  highest-priority offenders. (#0)
- Added `POST /tickets/{id}/request-implementation-changes`, letting an operator reviewing an open PR send the ticket back to the implement stage for rework. Previously the only send-back path was `request-changes`, which applies to `human_issue_approval` and re-refines the spec from `draft` — discarding the implementation — so an operator who simply wanted the code adjusted had no way to ask for it. The ticket returns to `ready` and implement re-runs against the same spec. The request body is required and is recorded as a comment, which is the channel the implement stage reads operator feedback from; the stale-spec fingerprint guard and the implement spawn counter are cleared so an operator request is never refused for an unchanged spec or an exhausted retry budget. Documented in the chat skill so robotsix-chat can offer it alongside `merge-now` as the two outcomes of a PR review.

### Bugfixes

- `ci_fix` no longer livelocks on a genuinely failing CI. When the rebase was a no-op the stage pushed an empty commit to force a fresh CI run — reasonable for a stale or flaky run — and then read the check status about two seconds later. The run it had just triggered was necessarily still `queued`, so the status came back `pending` and the stage returned to `implement_complete` without ever reaching the fix path below it. Every subsequent entry into `fixing_ci` did the same thing, so a real failure was refreshed forever and never diagnosed: on `robotsix-auto-mail` ticket `…-6a4e` this cycled for hours (each pass returning in under 10 seconds) while the fix agent ran zero times. The refresh is now bounded — one per failure, reset on genuine forward progress — and the stage returns immediately after pushing rather than reading a status it just invalidated. Once the budget is spent it falls through to the real status, so a failure that survives a fresh run reaches the fix agent. (bound-ci-fix-empty-commit-refresh)
- The merge stage's CI refresh now pushes at most one empty commit per branch head, and skips the empty commit entirely when the rebase it just did already pushed. Previously every entry into the `implement_complete` poll that found a concluded CI run pushed a fresh no-op commit, and a ticket bouncing `implement_complete → fixing_ci → implement_complete` re-entered that poll on each transition: observed on `robotsix-http` ticket `…-d320`, three empty commits in 22 seconds from two different call sites, each one abandoning the CI run the previous had triggered. The in-flight guard added earlier stops the refresh while checks are running, but not this case, where each run concludes before the next poll. A sentinel now records the head SHA produced by the last refresh, so the next poll is a no-op until something real moves the branch on — self-resetting, so a landed fix still gets its own refresh budget. (bound-merge-poll-ci-refresh)
- The implement agent now records changelog entries as towncrier fragments
  (`add_changelog_fragment`) instead of inserting bullets into `CHANGELOG.md`
  (`insert_changelog_entry`). Every ticket previously wrote to the same spot under
  `## 0.0.0 (unreleased)`, so any two open PRs conflicted pairwise — a
  combinatorial problem no `gh pr update-branch` could resolve. Fragments are one
  file per ticket, which is what the fleet standard requires and what makes
  parallel PRs conflict-free. The fragment directory and valid types are read from
  each repo's own `[tool.towncrier]`, since the fleet is not uniform. (changelog-fragment-tool)
- ci_fix: the stage no longer kills its own agent mid-verify-loop. The ci-fix agent owns a fix→push→``wait_for_ci``→verify loop budgeted at ``ci_fix_max_iterations × ci_fix_wait_timeout_s``, but the stage wrapper fell back to the generic ``stage_timeout_seconds`` (2400 s) because ``ci_fix`` had no override — with the values pinned in production that killed the agent at 26% of its sanctioned budget and discarded fixes it had already pushed. ``ci_fix`` accounted for 25 of the 31 stage timeouts ever recorded. The stage ceiling is now *derived* from the agent's budget so the two cannot drift apart, a ci_fix deadline is retried as a transient stall instead of hard-blocking the ticket (matching ``implement``), and the shipped loop defaults are resized to observed run times (3 × 900 s; sampled successful runs finished in 300-900 s on a single iteration). (ci-fix-stage-budget)
- Classify SQLite "database is locked" errors on the mill's own per-board DB as transient so lock contention gets a stage retry with backoff instead of escalating the ticket to BLOCKED, and raise the SQLite busy timeout from 5s to 30s so write bursts across the worker thread pool rarely hit the lock error at all. (db-locked-is-transient)
- The disk gate now checks the container root alongside `data_dir`, via the new
  `disk_check_extra_paths` setting. Sandbox containers write package installs to
  the Docker overlay, which lives on a different device from the workspace
  volume — so a rebase could fail three times with ENOSPC on every command while
  the gate, looking only at the data volume, saw 146 GB free and waved the ticket
  straight back in. Park notes now name the filesystem that is actually full. (disk-gate-checks-overlay-fs)
- Turn off the per-ticket runaway budgets (`max_spend_usd_per_ticket`,
  `max_traces_per_ticket`, `max_openrouter_marginal_usd_per_ticket`) and remove
  `max_tokens` from every agent definition.

  A per-ticket budget is the wrong unit for guarding against a model that
  consumes erratically: that is a property of the model, not of whichever ticket
  happened to be running, so the cap punishes the unlucky ticket while the real
  problem continues on the next one. Measured against real fleet behaviour these
  fired on ordinary long work rather than on runaways — on 2026-08-06 the trace
  cap alone had 20 tickets BLOCKED at $0.00 of recorded OpenRouter spend.

  Agent `max_tokens` could not be honoured at all on the Claude SDK transport:
  it was forwarded as an advisory `task_budget` that capped nothing and instead
  told the model it had a small allowance for the whole task. Also bumps the
  llmio pin to pick up the transport-side fix.

  The mechanism is retained, not deleted — set any cap non-zero to re-arm it.
  `max_turns` and the per-stage wall-clock timeout remain the real backstops. (drop-per-ticket-budget-caps)
- The edit-claim contradiction guard no longer blocks a resuming run whose edits
  were an idempotent re-application. When every file the run claimed to edit is
  already changed on the branch, the empty diff means a prior pass committed the
  work — not that the work was lost — and the ticket proceeds to deliver. An edit
  to a file the branch never touched still trips the guard. (edit-claim-resume-idempotent)
- Fixed stale `files:` trigger paths in the `validate-config-sync` and `check-builtin-kinds` pre-commit hooks so they fire locally on relevant file edits. (fix-stale-pre-commit-files-triggers)
- The scope-triage flood guard now counts only files the branch newly introduced,
  not every out-of-scope file. A build-artifact flood is thousands of new paths; a
  cross-cutting refactor is edits to files that already existed. Counting both
  alike blocked exactly the changes that are most tedious by hand — a
  default-account removal touching 79 files and a mypy-gate promotion touching 71,
  both correctly scoped and neither containing an artifact. The prompt-overflow
  protection the cap also provided moves to a separate, far higher
  `scope_triage_hard_max_files` ceiling. (flood-guard-newly-added)
- Data-dir GC now reclaims the ``.venv`` inside workspaces of PARKED
  tickets — ``BLOCKED``, ``HUMAN_MR_APPROVAL`` and ``HUMAN_ISSUE_APPROVAL``.
  Previously only terminal states (``CLOSED`` / ``EPIC_CLOSED`` /
  ``ANSWERED``) were reclaimable, so a blocked ticket pinned its whole
  dependency tree indefinitely. Measured on the deploy box 2026-08-06: 157
  parked workspaces holding 45 GB of ``.venv``, 34 GB of it under
  ``BLOCKED`` — on the very volume whose exhaustion had blocked 146 of
  those tickets, a loop that could not drain on its own. Only ``.venv`` is
  removed; the clone, its git history and any uncommitted work stay
  inspectable for the human the ticket is parked for, and ``uv sync``
  rebuilds the venv on resume from the shared package cache. Guarded by a
  1-hour park-age threshold and a live-sandbox check so a ticket resumed
  mid-pass never loses its venv under a running sync. Knobs:
  ``data_dir_gc_prune_parked_venvs`` (default on) and
  ``data_dir_gc_prune_parked_venvs_age_seconds``. (gc-parked-ticket-venvs)
- Restored the Langfuse test helpers' tracing setup. The config-standard cutover
  moved the Langfuse credentials onto `Settings` itself, but the helpers in
  `tests/langfuse/` still populated only the `Secrets` singleton — so
  `Settings.tracing_enabled` was False, every runner short-circuited, and 17
  tests asserted against empty results. They now set the `Settings` fields too. (langfuse-test-tracing-creds)
- A full data volume no longer mass-blocks the board. ENOSPC now
  classifies as transient, and — mirroring the existing network-outage
  parking — a stage that fails on a genuinely full volume PARKS without
  consuming a retry attempt, re-polling every
  ``disk_full_retry_seconds`` until space returns. Previously ENOSPC was
  fatal, so one full volume became one hand-resumable BLOCKED ticket per
  affected ticket: 146 of them on 2026-08-06, whose retained workspaces
  then pinned the disk they were waiting on. A new pre-dispatch admission
  gate (``disk_min_free_mb``, default 5 GB) parks tickets *before* a stage
  starts, so a stage can no longer die partway through and leave a
  half-written workspace consuming the space it just ran out of. Disk
  exhaustion arriving as subprocess stderr is detected too, so a
  ``git clone`` that died on a full disk is no longer reported as an
  opaque ``Fatal: CalledProcessError``. (park-tickets-on-full-disk)
- The global concurrency cap now admits waiting tickets by rank instead of arrival order, so the priority flag works fleet-wide rather than only within one board. Each repo's queue already sorted its own tickets `(priority, then closest-to-CLOSED, then FIFO)`, but every board then contended for the same `max_global_concurrency` slots through a plain `asyncio.Semaphore` — which hands slots out strictly FIFO and cannot see what its waiters are carrying. In production (26 consumer tasks across 21 boards, cap 3) a flagged ticket won its own queue instantly and then lost the global slot to whichever other repo's unflagged ticket happened to reach the semaphore first, so operators flagged a ticket and watched unflagged work start ahead of it. The new `PriorityGate` keeps the same cap but orders its waiters by the `(priority_rank, stage_rank)` tuple the per-board queues already use, breaking ties FIFO so nothing starves within a rank. (priority-aware-global-slot)
- The sandbox concurrency ceiling now admits waiting work by priority instead of arrival order, closing the last priority-blind gate on the path from "operator flags a ticket" to "that ticket runs". The ceiling deliberately lives where sandboxes are created, so it is shared between ticket stages — which carry the operator's flag — and the ~20 per-repo periodic passes (audit, test-gap, survey, …), which carry nothing. Because it was a plain `BoundedSemaphore`, a `test_gap_workspace` pass could take the last of the three slots ahead of a flagged ticket that had already won both its board queue and the global stage gate. The pool now orders its waiters by the same `(priority_rank, stage_rank)` tuple used elsewhere, breaking ties FIFO, with the same bounded wait and the same `SandboxError` on timeout. The board consumer publishes each ticket's rank through a context variable, which `asyncio.to_thread` carries into the worker thread, so no stage signature changes; passes that never set it keep the unflagged default. (priority-aware-sandbox-slots)
- Bumped `pypdf` to 6.15.0, closing GHSA-fp3f-mc75-235c and GHSA-fwg2-594c-jp42
  (both resource exhaustion). The release landed inside the rolling `exclude-newer`
  window, so it needed a per-package override — the same shape as the cryptography
  override above it. (pypdf-advisories)
- The post-rebase drop guard no longer blocks tickets over registry and
  boilerplate files. `docs/modules.yaml` and `site/modules.yaml` join the
  changelog paths already exempt, and the list is now the
  `rebase_drop_exempt_paths` setting rather than a hardcoded tuple. These files
  are a function of the whole repo and are re-derived by CI, so a rebase settles
  them on a version matching neither the branch nor the target — a case the
  blob-equality excuse cannot clear, which reported healthy reconciliations as
  silent drops. (rebase-drop-exempt-registry)
- Unblock the refine agent, which was failing every call, and stop a permanent API error from being swallowed as a successful empty run.

  On the Claude SDK transport an agent's `max_tokens` becomes `task_budget.total`, which the API rejects below 20,000 tokens. `refine.yaml` set `8192`, so with `refine_subscription_tier_routing_enabled` on, every refine call was rejected with `400 \`task_budget.total\` must be at least 20,000 tokens for this model`. Raised to `20000` — a hard floor, not a preference.

  The failure was invisible because the SDK collapses the 400 into its degenerate-`success` frame, which `_is_claude_sdk_degenerate_result` matched through the cause chain — so the refine runner logged "treating as successful run with no changes" and returned an empty result. An API `400` now takes precedence over that signature in both `_is_claude_sdk_degenerate_result` and `is_transient`, so it fails loudly instead of silently no-opping (and is never retried — the retry re-sends an identically invalid request). Matched on the message so the guard holds regardless of the installed `robotsix_llmio` version; scoped to 400, since 429 and 5xx stay retryable. (refine-task-budget-floor)
- `Settings()` reads `config/config.json` again. The clean-cutover to the
  robotsix config-standard (#2525) removed the model's JSON source and replaced
  it with a `load_settings()` helper that was never wired to a caller — and
  nothing else reads the file, so every one of the several hundred bare
  `Settings()` constructions across the codebase silently fell back to model
  defaults. The commit had not been deployed yet; the next deploy would have
  reverted mill's entire runtime configuration, `MILL_MAX_GLOBAL_CONCURRENCY`
  included. The file source is restored below `os.environ`, and
  `tests/config/test_config.py` now pins the precedence. (restore-json-config-sourcing)
- Sandbox `uv`/`pip` caches now live on a shared disk-backed volume subpath
  instead of the sandbox's `/tmp`. `HOME=/tmp` is a tmpfs — RAM charged to the
  container's own memory limit — so ever since the test gate began installing the
  project, each sandbox spent its memory budget caching the dependency tree
  (measured: 625 MB of `/tmp/.cache` in one live sandbox, another pinned at
  1022 MiB against a 1 GiB cap). The tmpfs is also size-bounded now, so an
  overflow fails with `ENOSPC` rather than an unexplained OOM kill, and the
  sandbox-reaper pass drops the shared cache once it exceeds its budget. (sandbox-cache-off-tmpfs)
- `max_global_concurrency` is now a hard ceiling on live `mill-sbx-*` sandbox
  containers, not just on board-consumer stages. It was applied only around
  `process_ticket`, so the ~20 per-repo periodic passes, the meta-agent, the
  diagnostic pass and refine's warnings collection all spawned sandboxes outside
  it — with the cap set to 1, three sandboxes ran at once. The limit now lives in
  `sandbox.run()` itself, where the containers are actually created. (sandbox-hard-ceiling)
- Scanner findings are grouped under a rollup epic again for all 19 scanner
  sources, not 5. #2672 (epic parents for scanner findings) and #2667 (collapse N
  findings into one ticket) landed as concurrent PRs and both named their source
  set `_SCANNER_SOURCES`, so the second definition silently shadowed the first —
  `AUDIT`, `TRACE_HEALTH` and 12 others stopped getting an epic parent. The
  narrower set is now `_ROLLUP_SOURCES`. This also clears the `no-redef` mypy
  violation that was failing CI on `main` and therefore on every open PR. (scanner-sources-name-collision)
- Delegate the Claude SDK `task_budget` floor and API-400 classification to `robotsix_llmio` instead of reimplementing them locally.

  `robotsix-llmio` is bumped to `c65df6b`, which adds `build_task_budget()` (clamps a below-floor `max_tokens` up to the API's 20,000-token `task_budget` minimum) and `ClaudeSDKPermanentAPIError` (an API 400, excluded from the transient set). With those in place:

  - `refine.yaml` returns to its intended `max_tokens: 8192`. The previous bump to `20000` was mill working around the floor itself, which also silently loosened the cap on the OpenRouter path, where `max_tokens` is a real per-response limit rather than an advisory budget. llmio now clamps only the Claude SDK value, warning once.
  - `agents/retry.py` drops its local `_is_permanent_api_error` message matcher and its `_chain_contains` helper in favour of llmio's `is_claude_sdk_permanent_api_error`. `is_transient` no longer needs an explicit guard either — `is_claude_sdk_transient` already excludes a 400 ahead of the degenerate-`success` signature. `_is_claude_sdk_degenerate_result` still defers to the library predicate, since the refine runner consults it directly when deciding whether to swallow a failure as an empty result.

  Adds a regression test asserting that **every** agent definition's `max_tokens` yields an API-valid `task_budget`, so a future below-floor value can't take a stage offline again. This also covers `retrospect` (16384) and `periodic/completeness_check` (8192), which were previously safe only because they don't route to the Claude SDK.

  (use-llmio-task-budget-clamp)
- Wire per-repo `auto_merge_enabled` from `repos.yaml`/`repos.json` through `load_repos_config()` to `RepoConfig`. Previously the field was declared and documented but never passed from the config data, so per-repo opt-in was silently ignored. (wire-auto-merge-enabled)
- `changelog_fragment` now maps a requested kind onto the repo's own towncrier spelling instead of rejecting it. robotsix-llmio names its types `feat`/`fix` where every other repo uses `feature`/`bugfix`, so an agent choosing the majority spelling hit a hard error and the ticket blocked. A kind with no configured equivalent still raises, because towncrier silently skips a fragment with an unconfigured extension. (20260808T040000Z-changelog-kind-aliases)
- Fix `GET /tickets?created_after=...` filter: naive ISO-8601 datetimes (e.g. `2020-01-01T00:00:00`) are now treated as UTC instead of raising a `TypeError` inside the ORM layer. The list endpoint also now skips individual tickets whose enrichment fails (e.g. a row with NULL `created_at`) instead of 500-ing the whole board — the bad row is logged and the remaining tickets are returned. (20260808T072512Z-get-tickets-list-endpoint-returns-an-err-916e)
- Fix queue.task_done() counter mismatch in the drain-at-gate-entry loop that would cause queue.join() to hang forever after N swaps. Also fix cap-deferred rank undoing (demoted tickets were re-enqueued at their real priority rank during drain swaps) and extract _peek() helper for PriorityQueue private-attribute access. (20260808T113243Z-global-gate-head-of-line-blocking-a-boar-2b91)
- Fix config drift: `auto_merge_enabled` in `config.example.json` now matches the model default (`true`) and the documented default. (20260801T125422Z-config-drift-auto-merge-enabled-default-5475)
- Retrospect stage now enforces ``retrospect_max_drafts_per_run`` — the per-run draft cap that was declared in settings but never consumed at runtime. Drafts, follow-ups, and AGENT.md proposal tickets all count against the same shared cap, and surplus proposals are silently skipped once the budget is exhausted. (20260802T160626Z-wire-retrospect-max-drafts-per-run-into-2a1e)
- Changelog validation now skips repos that have migrated to release-please. `_modules_yaml_check` does not merely report — it *inserts* a `changelog.d/*.md` glob into `docs/modules.yaml`, so on a release-please repo (which has no such directory) mill was actively breaking the repo's own `check-registration` job the next time it worked a ticket there. (20260808T195500Z-changelog-validate-skip-release-please)
- The CI_FAILURE diagnostic event emitter in the ci_fix stage now falls back to `ticket.board_id` when `ctx.repo_config` is `None` or has no `board_id`.  Previously a missing or unresolvable repo config silently skipped the event, starving the recurring-category → auto-fix-proposal pipeline of input.  Successful and skipped emissions are now logged at info / warning level for observability.  Three regression tests cover the happy path, the `repo_config=None` fallback, and the non-emission on pending CI. (20260807T195906Z-ci-failure-diagnostic-emitter-is-not-emi-e251)
- Fix test suite: disable disk-admission gate in test Settings so tests are not parked at DRAFT/READY due to insufficient free space in /tmp. (20260807T210552Z-auto-rebase-prs-that-fall-into-merge-con-2f27)
- Regenerate uv.lock after removing cryptography exclude-newer-package override in pyproject.toml, resolving the stale `cryptography = "2026-08-01T00:00:00Z"` entry that would cause `uv sync --locked` to fail in CI. (20260807T211754Z-bump-cryptography-to-50-0-0-to-remediate-a309)
- Allow `POST /tickets/ingest` to create tickets on the synthetic `meta` board by falling back to `repos.meta` when the `repo_id` is not in `repos.repos`. (20260807T212743Z-post-tickets-ingest-rejects-the-syntheti-8791)
- Bump `cryptography` to 50.0.0, clearing GHSA-m2h6-j472-rp4c and
  GHSA-g6cj-pr64-35w5 (a Bleichenbacher oracle in PKCS#7 EnvelopedData
  decryption). The vulnerability scan had been failing on `main` since
  2026-08-03, which tripped mill's own target-branch-debt guard and blocked
  13 tickets from merging. The fix version landed inside the rolling 7-day
  `exclude-newer` window, so it needed a per-package override to be
  resolvable — safe to remove once the window has passed. (bump-cryptography-50)
- Merge: a forge merge rejection that only means "a required status check has not reported yet" no longer strands the ticket. GitHub answers 405 both for a permanent refusal and for a still-settling required gate; mill collapsed both into the guess ``merge not allowed (branch protection?)``, discarded the response body, and transitioned straight to ``BLOCKED``. The rejection is now marked retryable, carries GitHub's own message, and is re-polled up to five passes before failing closed. (merge-405-retryable-not-blocked)
- A triage note matching `_TRIAGE_REJECTION_PATTERNS` no longer rejects the ticket by itself; it now only suppresses the deterministic auto-approve shortcut so the LLM classifier decides. These patterns are substrings of free-form LLM prose, and the identical phrase carries opposite meanings depending on its referent — "Grounding is confirmed: the source file exists, the test file does not exist" describes the work to do, while "'mail-ingester' does not exist anywhere in this repository" is a genuinely ungrounded premise. Treating a match as a verdict rejected the first kind too, parking healthy tickets in `human_issue_approval`, a state with no automated stage that nothing ever closes, so they accumulated indefinitely. Confirmed false positives included a test-coverage ticket whose target module exists, a devcontainer fix rejected over an unrelated footnote, and a `NO_CHANGE` audit describing its desired end state. The classifier reads the actual spec and can tell the cases apart; over-matching now costs one classifier call rather than stranding a ticket.
- Fix the deploy-time config-standard footprint gate
  (`validate_config_standard_footprint`) that globbed every `*.yaml`/`*.yml`
  in a repo and blocked any delivery whose tree carried ordinary yaml
  (`config/default.yaml`, a root `docker-compose.yml`, `.pre-commit-config.yaml`,
  `mkdocs.yml`, …) — which was virtually every repo, blocking tickets
  fleet-wide. The gate now only flags a genuine stray `_standards/` copy, the
  one artifact that is never legitimate.
- Git operations that talk to a remote (clone, fetch, push) now run under a 300s timeout with `GIT_TERMINAL_PROMPT=0`, and per-repo clone/fetch refreshes are capped at two concurrent operations. Every stage offloads its blocking work to Python's default thread pool, which holds only `min(32, cpu_count + 4)` threads — 8 on the deploy host — so an unbounded git call that stalled removed one worker from that pool permanently, and a bad or expired token could hang on `/dev/tty` rather than failing. With ~22 registered repos all refreshing simultaneously at start-up (the supervisor deliberately skips its initial delay), this was observed live as the entire pool wedged in the periodic repo refresh while merge stages sat "active" for 10+ minutes having done no work. `TimeoutExpired` is now credential-redacted like `CalledProcessError`, since its `cmd` carries the same tokenized URL.
- Implement loop no longer wastes the entire spawn budget on no-progress
  re-attempts (b92d): a review re-spawn whose previous attempt committed
  only changelog fragments while review threads remain open now escalates
  to BLOCKED in preflight — before the agent loop, without consuming a
  spawn — and the block note carries the reviewer's open gap list (not
  the summary tail). Adds regression tests locking review-feedback
  injection into the implement context after a review bounce.
- Implement no longer takes an LLM-free bypass when a reviewer has asked for changes. The trivial-config-only, rename-only and spec-exact levels apply whatever is already in the working tree and never read the feedback field, so on a review sendback they re-emitted the exact diff the reviewer had just rejected. Review sent it straight back, implement bypassed again, and after four identical passes the cycle ceiling blocked the ticket for human review — a loop that produced the largest blocked class on the board, with reviews naming a concrete edit and every pass summarised "trivial config-only addition". Those three levels are now skipped whenever feedback is present; the cheaper level-1 model stays available because it is a real LLM pass and can act on what the reviewer asked for.
- Implement resume guard now routes a green-CI-but-no-open-PR branch to DELIVERABLE (which opens the PR) instead of IMPLEMENT_COMPLETE (the post-deliver merge-poll state). Routing to IMPLEMENT_COMPLETE skipped the deliver stage entirely, so the PR was never created and the ticket churned back into implement until the spawn cap tripped — the deeper half of the "implement finishes green but never emits a PR" deadlock.
- Implement stage: preserve uncommitted edits on resume. When a cycle terminated on a non-finalizing exit path (transient `AgentRunError` re-raise, pause/interrupt, worker-scheduled retry) it left real edits uncommitted in the worktree; the next resume's `try_rebase_onto` (`git reset --hard` + `git clean -fd`) silently destroyed them, so the agent re-did the work every spawn until the spawn cap tripped and the ticket blocked with 0 commits. `_clone_and_branch` now WIP-commits a dirty worktree that has no commits beyond base before the rebase, so the work survives to the deliver stage.
- Per-repo `auto_merge_enabled` is now read from the repos config and defaults to enabled. The field was declared on `RepoConfig` but never populated in `load_repos_config()`, so it kept its opt-in `False` default for every repo regardless of configuration — making gate 3 of the auto-merge eligibility check unsatisfiable fleet-wide. Every green, review-approved PR bounced back to `HUMAN_MR_APPROVAL` instead of merging, and boards filled with tickets no automated stage could advance. Auto-merge remains gated by the global switch, the global kill-switch, the review gate, the trusted-bot-author check and the sensitive-path globs; set `auto_merge_enabled: false` on a repo entry to opt that repo out.
- Refine no longer hard-blocks a ticket when the refiner returns no usable spec. Both degenerate-spec paths resolved the next state from a literal empty string, which always tripped the "never auto-approve an empty spec" guard and returned `BLOCKED` — while the recorded note still claimed the original draft had been kept and the run had carried on. Every ticket whose refiner produced nothing has been silently blocked since that guard landed, including ones with substantial drafts, making it the single largest blocked class on the board. The next state is now resolved from the original draft: a substantive draft follows its normal approval route, and a draft that is *also* degenerate still blocks — correctly, and with a note that says so instead of claiming otherwise.
- Replaying a prior `triage SKIP` verdict now keeps only the triage's own reasoning. The stored history note also carries the routing verdict appended to it (`" | auto-approve: …"`), and the short-circuit replayed the whole string: it rewrote the stale verdict into the new history entry, where it reads as a fresh decision, and fed it back in as `triage_note` so the obsolete verdict re-derived itself on every pass. A ticket in that state could never be re-judged — live, 11 tickets kept replaying an `auto-approve: REJECTED` suffix produced by a gate that no longer exists, even after the gate was fixed.
- Retrospect no longer files a draft whose body is a placeholder. The spawn condition tested `draft_body` for truthiness only, and a body of literally `"..."` is truthy, so such a draft reached the board with a plausible title and then blocked in refine, which could not build a spec from it. Both the improvement-draft and the follow-up paths now reject a degenerate body. The predicate refine already used for this moved to `core.text_noop` so the body an agent may file and the spec refine will accept can never disagree; dropping an under-specified finding costs one report the agent can raise again, while filing it costs a refine pass and a permanent blocked ticket.
- The `NO_CHANGE`→implement route no longer forwards its own triage reason as a rejection signal. When triage concludes a ticket's work is already done, refine deliberately routes it to `READY` so the implement stage can verify the claim against the live tree. But it also passed the triage reason to the auto-approve gate, and a `NO_CHANGE` reason says by definition "this is already implemented / no change is needed" — verbatim what `_TRIAGE_REJECTION_PATTERNS` scans for. The gate therefore fired on the premise of the route itself, diverting the ticket to `HUMAN_ISSUE_APPROVAL`, where it sat indefinitely: nothing auto-closes that state and no operator approves a ticket whose own note says there is nothing to do. Live, such tickets accumulated for up to six days and became the board's largest and oldest bucket. The spec still faces the normal auto-approve triage; only the self-referential rejection match is skipped.
- The implement stage's spawn counter is now cleared when a ticket leaves `READY` for a later stage. The counter caps implement invocations so a ticket looping through `BLOCKED`→`READY`→`BLOCKED` cannot burn unbounded LLM quota, but nothing ever reset it on success — it was monotonic across the ticket's entire life. A ticket therefore got three implement passes *ever*, and a fourth (an entirely routine outcome after review feedback) dead-ended it with `implement spawn limit reached (3/3)` no matter how much genuine progress it had made. That became the largest blocked class on the live board, on tickets whose own summaries reported every gate passing. Loop protection is unaffected: the implement↔review ping-pong is separately bounded by `implement_cycles` against `max_implement_review_cycles`, and an unproductive ticket never reaches a progress state, so its budget still runs out. The block message no longer tells operators to delete a workspace file — `resume_blocked` has always cleared the counter itself.
- The merge stage no longer pushes a new head SHA while CI checks are still running. Each `IMPLEMENT_COMPLETE` poll refreshed the branch unconditionally — rebasing, or pushing an empty commit when the branch was already current — to un-stick a stale SHA pinning old failed check-runs. A new SHA makes the forge abandon the in-progress run and start a fresh one, and the poll interval is far shorter than a CI run, so every poll restarted the very checks it was waiting on and no run could ever conclude. Measured on the live board: 477 empty commits in one hour across 15 tickets, one of them looping for 20 hours restarting 18 checks every 2 minutes, with 22 tickets stacked in `IMPLEMENT_COMPLETE` because none could finish CI. A cheap probe now skips the refresh while anything is in flight; once a run has concluded the refresh still happens before the status the stage acts on is read, so a stale failing SHA is re-run rather than re-diagnosed as a genuine failure.
- The per-stage outcome cache no longer stores or replays a BLOCKED outcome. Its premise — same input, same result, so skip the expensive re-run — does not hold for BLOCKED, which means a human must intervene; resume-blocked, a code fix and a config change all exist to produce a *different* result next pass. Caching it made a blocked ticket unrecoverable unless its description changed: a ticket resumed after the fix written for it had been deployed logged `refine cache hit (hash=…) → blocked` and replayed the pre-fix outcome verbatim, note and all, without running the fixed code. Root-cause fixes could not reach the tickets they were written for. The read path also ignores pre-existing BLOCKED entries, so workspaces already holding one recover on their next pass rather than needing the cache file deleted by hand.
- The post-push check no longer reports mill's own automation as a foreign human push. It required every commit ahead of the target to have both author and committer equal to `mill@robotsix.local`, so a repo's own CI auto-format commit (`github-actions[bot]@users.noreply.github.com`) and mill's own GitHub App (`…+robotsix-mill[bot]@users.noreply.github.com`, committed by `noreply@github.com`) were classified as foreign. Affected tickets were blocked with "a human likely pushed to the PR branch. Manual reconciliation required" when no human had touched the branch. Commits from GitHub Apps and Actions are now recognised as automation, matched on the shared `[bot]@users.noreply.github.com` suffix so app installation ids need no enumeration. A genuine human commit still trips the check.
- The post-rebase integrity check no longer reports a file as silently dropped when the target branch already carries the branch's version of it. A file legitimately leaves the post-rebase diff when a sibling PR lands the same change first — the rebase correctly collapses the now-redundant delta to nothing — and blocking on that dead-ends a perfectly healthy ticket. Live, ten tickets blocked on the identical `Dockerfile` immediately after the canonical fix for it merged from another PR. Both cases leave `HEAD` agreeing with the target afterwards, so the rebase stage now snapshots each changed file's blob id before the agent runs and a file is excused only when the target's content is byte-for-byte what the branch was trying to deliver; a genuinely discarded change leaves the target on its original content and is still reported.
- Ticket deletion, redraft and the data-dir GC now remove history rows with bulk `DELETE` statements instead of loading each row as an ORM object. Materialising a `TicketEvent` decodes its `state` column through the strict SQLModel `Enum`, which raises `KeyError` for any value retired from `State` since the row was written — live, 200 legacy `MAINTENANCE` rows across five boards made every archived-ticket purge crash. Because the purge runs from `transition()`, each crash also aborted the worker's post-transition stage chaining, costing the ticket a poll cycle, and archived tickets accumulated without bound. Rows being deleted never need to be decoded, and this is now one statement per table rather than a `SELECT` plus N deletes.
- `POST /tickets/{id}/merge-now` is now documented in the `/chat-skill` document, with explicit guidance to call it rather than sending the operator to the forge UI. The endpoint was implemented and served but absent from the skill — the chat agent's only description of the mill API — so the agent could not know it existed and told operators to open the PR and merge by hand, which is precisely the manual step the endpoint exists to remove. A ticket parks in `human_mr_approval` when the merge stage deliberately declines to auto-merge (sensitive path such as `.github/workflows/**`, or a repo on the infra denylist); the PR is already green and mergeable and only a human decision is missing, so the agent should surface the blocking reason and then act on the answer itself. A new test enumerates state-changing ticket routes from the live router and fails when one is undocumented, against a recorded baseline of the seven operator-only routes that were already exempt.
- `ci_fix` dependency tickets are now exempt from the pre-existing target-branch CI-debt guard. The guard blocks a PR when every workflow failing on its head is also failing on the merge target — but a `ci_fix` ticket is spawned precisely to repair that debt, so blocking it deadlocked the board: the repair for a red `main` was refused because `main` was red, and only a human merging by hand could break the cycle. Observed live on `robotsix-chat`, where one red Dockerfile check wedged 22 tickets along with all three `ci_fix` tickets spawned to clear it. These tickets now fall through to the auto-fix loop, which remains bounded by the existing cross-stage cycle counter.
- `run_command` loop-guard no longer bricks legitimate large-file exploration. It now counts only *distinct* greps per file (byte-identical repeats are already refused separately) and raises the per-file threshold from 3 to 8, so a large source file that genuinely needs many different greps is not refused after the third one.

### Deprecations and Removals

- Board: removed the per-card column-move control and the `POST /board/move/{card_id}/{target_status}` route behind it. The route had been returning 500 (`AttributeError: 'str' object has no attribute 'value'` in `board_move`), and the control itself was already invisible on the mill board — `board-mill.css` hid it with `.board-card-move { display: none }` because all 22 mill columns are automated pipeline stages, so a manual move "is misleading and can drop a ticket into a state inconsistent with the pipeline". robotsix-board no longer renders the form, so both the hide rule and mill's `move_endpoint()` / `move_endpoint_template()` adapter methods are gone. A state change goes through `POST /tickets/{id}/transition`, the path the pipeline itself uses. Mill's own "Move to board…" button (`.move-btn`, `POST /tickets/{id}/migrate`) is unaffected — it migrates a ticket between repos, not between columns.

### Misc

- 20260801T130251Z-upgrade-ruff-from-0-15-15-to-0-16-0-and-cb29, #0

### Other changes

- Promote mypy from advisory to a gating CI check and clear 293 `[type-arg]` baseline errors — bare `dict`, `list`, `Task`, `Queue`, `PriorityQueue`, `tuple`, `set`, `Pattern`, `CompletedProcess`, `AbstractAsyncContextManager`, and `TypeDecorator` generics now carry explicit type arguments. The baseline shrinks from 697 to 412 lines (~41% reduction). Add `make mypy-baseline-shrink` target for snapshot regeneration.
- Remove `docker` pytest marker and two dead integration tests (`tests/sandbox/test_sandbox_integration.py`) that had no CI execution path. Sandbox integration behavior is already covered hermetic-ally by the monkeypatched tests in `tests/sandbox/test_sandbox.py`.
- Harden module-registration CI check against deleted-but-not-yet-git-rm'd files: filter out files that no longer exist on disk before flagging them as unclassified.  Update implement agent instructions to ``git rm`` deleted files before running ``check-registration``, preventing the loop where an agent keeps re-adding a ``docs/modules.yaml`` entry for a file it just deleted.
- Add docstring to `PrioritySlots.release` matching the sibling `acquire` method. (mill: Resolve dead docker-marked sandbox integration tests: give them a real CI home or mark local-only (20260806T184416Z-resolve-dead-docker-marked-sandbox-integ-c421))
- Add dedicated unit tests for `PollLoopsMixin` (`_initial_delay`, `_load_ci_state`, `_prune_ci_state`, `_find_canonical_ci_ticket`, `_fetch_run_logs_with_deferral`, `_dependabot_title`, `_dependabot_body`) and for `processing.py` helpers (`_post_trace_event`, `_block_ticket_and_notify`, `_handle_stage_error`, `_maybe_reevaluate_epic`, `_root_span_attributes`, `_root_input_summary`, `_root_output_summary`)
- Configure Renovate `platformAutomerge` (squash) for patch, minor, and digest dependency updates, replacing the dead `dependabot-auto-merge.yml` wrapper that gated only on `dependabot[bot]` (Renovate PRs were never auto-merged).
- Sandbox: clean stale build artifacts (`build/`, `src/*.egg-info/`) before every project install so a single transient setuptools failure doesn't poison the entire sandbox run. Audit agent prompt updated to treat repeated identical build errors as a terminal signal and fall back to pre-built-venv commands.
- Tighten the implement agent's prompt around external-dependency tickets:
  add a pre-flight existence check for the target manifest file (emit
  `no_change_needed` early when the file is absent), require the agent
  to declare and validate the before→after version against local git
  tags before editing, treat unverified web results as terminal, and
  enforce one-edit convergence so investigation can't consume the full
  run budget on a single-line change.) (mill: Resolve dead docker-marked sandbox integration tests: give them a real CI home or mark local-only (20260806T184416Z-resolve-dead-docker-marked-sandbox-integ-c421))
- Strengthen `run_command` tool docstring to explicitly forbid prefixing commands with ``cd`` to any absolute path (the sandbox already sets the working directory), preventing agents from hallucinating workspace-root ``cd`` prefixes that waste ~160 s on doomed calls.
- Implement stage: when `github_token()` fails permanently (e.g. missing
  credentials, App not installed), clone failures now skip the transient-retry
  loop and BLOCK immediately with a clear root-cause message ("no auth token
  available"), instead of burning through retry attempts on an unfixable error. (mill: tool_error — Multiple run_command observations (612ef4f942217042, 23d7e1f705253e2d and their parallel s (20260806T001800Z-tool-error-multiple-run-command-observat-e242))
- Refine stage memory persistence now degrades gracefully on disk-full errors instead of failing the ticket. The `persist_memory_db` retry loop now covers SELECT operations (not just commit/flush), and `_emergency_vacuum` runs a WAL checkpoint before VACUUM to improve recovery odds when `/tmp` is nearly full.
- Fix unbounded no-op CI refresh commits in `ci_fix_mixin`: pass a sentinel path to `_refresh_branch_for_ci` so that a ticket bouncing BLOCKED→resume pushes at most one empty commit per branch head, mirroring the bound already in `ci_poll`. Remove the dead `_CI_EMPTY_COMMIT_COUNTER` / `_MAX_CI_EMPTY_COMMIT_REFRESHES` constants.
- The fixing_ci/implement cycle ceiling no longer counts transient CI
  failures (runner crashes, network resets, Docker flakes, auth outages)
  against the auto-fix budget.  A green PR on a fast-moving base branch
  can no longer be hard-blocked by infrastructure churn masquerading as
  CI failures.
- Add `rerun_workflow` to `GitLabForgeCIMixin`, backed by GitLab's `POST /projects/:id/pipelines/:pipeline_id/retry` endpoint. Previously, CI-fix agents on GitLab repos could not automatically retry failed pipelines.
- ci_fix: include run URLs in `wait_for_ci` failure summaries so the agent can pass them to `fetch_ci_logs`; hardened `fetch_ci_logs` to reject placeholder ids with actionable guidance; added prompt instruction to never guess a run id.
- Add `board-read` skill to `agent_definitions/implement.yaml` (`skills: [board-report, board-read, ask_user_guardrails]`). The implement agent has `read_ticket: true` but was the only agent with that flag missing the `board-read` skill, which provides guidance on using the `read_ticket` tool in sandbox environments.
- Extract `_maybe_collapse_scanner_rollup` and `_create_one_draft` helpers from `run_agent_pass` (~160-line loop body), leaving a shallow coordinator that sequences phases and persists memory. No behavior change. (mill: Investigate refine-stage sqlite 'database or disk is full' persistence errors blocking observation writes (20260804T171734Z-investigate-refine-stage-sqlite-database-caa5))
- Decomposed `_poll_implement_complete` (334 lines, 7-level nesting) in `ci_poll.py` into a shallow state-machine coordinator plus three focused helpers: `_refresh_branch_for_ci_if_idle`, `_handle_ci_failure_route`, and `_merge_or_promote_when_green`.
  Decomposed `_handle_out_of_scope` (194 lines, 8-level nesting) in `ci_fix.py` into a thin coordinator plus four helpers: `_reject_in_scope_alerts`, `_refresh_stale_branch_once`, `_retry_transient_ci_failure`, and `_spawn_or_reuse_fix`.
  Pure extraction — no behavior change.
- Remove dead backward-compat alias `_PLACEHOLDER_SPEC_PHRASES` from `stages/refine/helpers.py` (zero consumers; everyone binds directly to the canonical `PLACEHOLDER_BODY_PHRASES`).
- Remove dead backward-compat artifacts from `Secrets`: `model_dump()` method and `_secret_field_names` class attribute.
- Fix ``_extract_check_names`` to parse the ``## ❌ FAILED: <name>`` format produced by ``_build_failing_summary``, so the ci-fix agent timeout diagnostic note correctly names the failing CI check(s) instead of returning ``(unknown)`` or ``**Summary:**``.
- ci_fix: added ``ci_fix_agent_timeout_seconds`` (default 1800 s). The ci-fix agent call is now wrapped with its own wall-clock timeout that fires *before* the worker's generic ``stage_timeout_seconds``. When the agent exceeds its budget the stage produces a diagnostic BLOCKED note (failing check name, elapsed time) instead of a bare "timed out after 2400 s" — the operator can see *what* CI check was being worked on.
- Add `audit-ignore` to the CI workflow call with the same three CVE ignores as `security-audit.yml`, so the `uv audit --frozen --preview` step introduced by the python-ci.yml reusable workflow bump (e94a9aad) no longer fails the ci / Tests job before tests run.  The three CVEs are all false positives: PYSEC-2025-183 (pyjwt, disputed), MAL-2026-4750 (fastapi, withdrawn), and GHSA-9xwg-3r6f-jcx2 (pymdown-extensions, already fixed).
- Add `audit-ignore` to `ci.yml` with the same CVE ignores as `security-audit.yml`, so `uv audit --frozen --preview` (introduced by the python-ci.yml reusable workflow bump to e94a9aad) does not fail the ci / Tests job before tests run.
- Bound Hypothesis `st.text()` strategies with `max_size` limits in `test_web_knowledge.py` and `test_core_dedup.py` to prevent resource exhaustion in CI from unconstrained string generation.
- Complete the config-standard cutover: remove all `MILL_CONFIG_FILE`, `MILL_SECRETS_FILE`, and `MILL_REPOS_FILE` env-var reads. `ROBOTSIX_CONFIG_FILE` is now the sole config-file locator. Delete `config/repos.example.yaml` (repos now live in the main config file). Update smoke test and docs accordingly. (mill: CI red on main: ci / Tests job failing (exit code 1) — fix the failing test(s) (20260802T103726Z-ci-red-on-main-ci-tests-job-failing-exit-07b1))
- Fix stale capability-levels table in `docs/config/configuration.md`: add missing level-4 row and move `epic_breakdown` from level 3 to level 4. Also correct the model-tier-rebalance CHANGELOG entry to reflect that `meta_triage` stayed at level 3 (not moved to level 2).
- **Model tier rebalance:** move `epic_breakdown` from level 3 (opus) to level 4 (fable-5) to reduce weekly Claude subscription token pressure — fable-5 handles structured JSON output reliably at lower cost. `pipeline/meta_triage` stays at level 3 (opus) due to the existing test `test_meta_triage_model_defaults_to_capable_tier` which asserts `level == 3` ("capable" tier). `refine` remains at level 3 (opus) as the only stage that genuinely needs it. Level 4 is now a valid agent-definition tier, documented in the schema and configuration reference.
- Adopt the canonical Langfuse projects block (robotsix-standards#189). Mill's own Langfuse credentials move from flat `secrets.langfuse_*` keys into a top-level `langfuse` block: `{"host": "https://...", "projects": {"robotsix-mill": {"public_key": "...", "secret_key": "...", "project_id": "..."}}}`. Per-repo `langfuse_*` fields on `RepoConfig` are unchanged. A `model_validator` strips old `secrets.langfuse_*` keys at startup so an unmigrated config starts cleanly (traces nothing) instead of crash-looping. (mill: 20260802T133619Z-adopt-the-canonical-langfuse-projects-cr-0660 resume-preserve WIP [WIP])
- ci_fix agent: add pre-commit hook verification guidance to the system prompt — fetch upstream `.pre-commit-hooks.yaml` before guessing hook config, verify Docker image tags exist before pushing, and confirm the pinned revision actually exposes the hook manifest.  Reduces the guess-and-push loop that burns CI verification iterations on misconfigured pre-commit entries.
- `scripts/emit_config_schema.py --check` now prints a unified diff showing
  exactly what differs when the committed schema drifts from the generated
  one, giving CI-fix agents (and humans) actionable signal instead of a
  bare "stale" message.
- Re-synced `mypy-baseline.txt`: removed 2 stale entries for resolved strict-mode violations, fixing CI's baseline-ratchet step on main.
- Implement agent: always run `robotsix-modules check-registration` as a pre-DONE gate, not just when new files are created. This catches glob drift from file moves, deletions, and directory restructuring before the post-merge auto-fix cycle.
- Rebase agent now receives the PR's implement-stage file list and any previously-dropped files as context, so it preserves them during conflict resolution instead of silently discarding them. Fixed a short-circuit bug in `check_rebase_diff_integrity` that missed drops when all PR files were removed.
- Wire `mypy_baseline` into the pass registry, CLI, and periodic config toggles, matching the sibling `llm_agent` passes so it can be triggered on-demand via `mill mypy-baseline` or the board pass-run endpoint. (mill: Implement agent must run `robotsix-modules check-registration` (or reconcile modules.yaml globs) before declare-DONE when moving files or editing module paths (20260731T180026Z-implement-agent-must-run-robotsix-module-3478))
- Refine block notes now include a diagnostic reason when a refined spec is rejected as degenerate — distinguishing empty specs from placeholder-phrase matches (e.g. "tbd", "see above") so operators can tell real spec gaps from false negatives.
- Add three guardrails to the meta-agent's periodic-workflow coverage prompt (§3) to prevent recurring re-add/remove churn: language-scope check (skip source-scanner agents for repos lacking the target language), deliberate-removal check (grep CHANGELOG before classifying absence as regression), and the guiding rule that "was merged before" does not mean "should exist now."
- AGENT.md: add "## Import hygiene" rule codifying that side-effect imports
  (e.g. ORM table registration) must be module-level with `# noqa: F401`,
  never function-local, to survive Ruff/vulture auto-fix passes.
- Wire `parallel_commands` into the audit periodic agent's toolset via a new `include_parallel_commands` flag on `make_agent_runner` / `run_periodic_agent` / `_build_periodic_tools`, so the agent that originally motivated the tool can actually use it.
- ci_fix: stop pushing empty no-op commits before diagnosing CI failures. The stage now reads job logs first, classifies the failure via `is_transient_ci_failure()`, and only re-triggers (via `rerun_workflow`, not empty commits) for transient infrastructure flakes. Deterministic failures proceed directly to the ci-fix agent for root-cause fixing. The agent prompt now explicitly forbids empty commits and requires failure classification before any code change. (mill: meta-planner: gap-detector treats deliberately-removed periodic agents as regressions; add config-scope + CHANGELOG guardrail (20260801T083252Z-meta-planner-gap-detector-treats-deliber-1cb5))
- **Breaking (sandbox):** `sandbox.run()` now defaults `install_project=True` so the workspace clone is the imported tree in ALL sandbox paths — not just the test gate. Callers that must skip the install (e.g. ad-hoc commands with no egress proxy) can pass `install_project=False` explicitly. This fixes the root cause behind the `implement.yaml` step-0 stopgap (PR #2679), where coordinating/chat agents wasted ~69 LLM rounds discovering the workspace clone wasn't on the import path.
- Document CLI shell-completion convention in AGENT.md: when adding a CLI subcommand, regenerate `contrib/completions/` and commit in the same change to avoid CI failures.
- Promote `from . import models` to module-level in `db.py`
  with `# noqa: F401`. A function-local noqa import was
  silently deleted by a ruff auto-fix pass, breaking
  SQLModel schema creation. The module-level pattern already
  exists in `alembic/env.py`; this aligns `db.py` with it.
- Document stage: prevent the doc agent from overwriting source/test files under `src/`, `tests/`, and `www/` by passing `write_blocked_prefixes` to `build_fs_tools`. The `write_file`, `edit_file`, and `delete_file` tools now refuse to mutate paths that start with any blocked prefix. (mill: AGENT.md: CLI — When adding a CLI subcommand (a `_RUNNERS` entry in `src/robotsix_mill/cli/__in… (20260801T012300Z-agent-md-cli-when-adding-a-cli-subcomman-3530))
- Decomposed `_poll_one_repo_ci` (301-line god-method) into four focused helpers (`_load_ci_state`, `_prune_ci_state`, `_latest_runs_by_workflow`, `_fetch_run_logs_with_deferral`) plus a lean coordinator that sequences high-level steps, mirroring the review.py `run` decomposition style.
- Fix Docker Hub non-library image digest resolution: `_registry_digest` now uses `registry-1.docker.io` for the OCI manifest URL while keeping `auth.docker.io` for token requests only. Previously the same host was used for both, causing manifest requests to fail against the auth server. Also properly splits `token_host`/`manifest_host` parameters so non-Docker-Hub registries (quay.io, etc.) get their own host for both calls instead of being hardcoded to Docker Hub. (mill: Fix Docker Hub non-library digest resolution: _registry_digest must use registry-1.docker.io (not auth.docker.io) as manifest host (20260801T033242Z-fix-docker-hub-non-library-digest-resolu-7c98))
- Raise `retries:` in `agent_definitions/review.yaml` and `agent_definitions/document.yaml` from 2 to 3 to reduce `UnexpectedModelBehavior: Exceeded maximum output retries` failures
- Refine stage-cache now keys on a hash of the refine module's Python source
  files in addition to the ticket description content, so pipeline-code
  changes (e.g. gate fixes) automatically invalidate the cache and force
  a fresh re-refine rather than replaying a stale pre-fix verdict.
- **Board discovery tests**: Added 7 tests covering `_collect_candidate_boards` (own-board inclusion, `default_repo_id` fallback, disk-scan-failure resilience, dedup), `resolve_by_suffix`/`list_children_across_boards` bound-board coverage, and `_board_for` default-repo discovery from board-less services — the scenario closest to the reported "ticket not found" error.
- **Board discovery**: `_collect_candidate_boards` now always includes the service's own `board_id` (not only when `prepend_self` was set), and falls back to `default_repo_id` when its on-disk DB exists but the repo is absent from `repos.yaml`. Fixes "ticket not found in any configured board" errors for the config_sync and bespoke agents whose tickets can land on boards outside the managed-repo registry.
- Remove the deprecated legacy `robotsix_mill/runners/` shim package. All CLI
  subcommands now import directly from `robotsix_mill.agents.runners.*`.
- Fix stale docstring in `run_answer_agent`: the answer agent now gets web access via the `web_knowledge` flag (injecting `ask_web_knowledge`), not a direct `web_research` tool.
- Fix ``init_db()`` missing ``from . import models`` import that was
  accidentally dropped during the ``_init_locks`` refactor, which could
  cause ``SQLModel.metadata.create_all()`` to produce no tables when
  ``init_db`` is the first code path to touch models.  Also add a
  defensive ``mkdir`` before Alembic commands and a ``timeout=5``
  connect arg in ``alembic/env.py`` to guard against transient
  "unable to open database file" failures under xdist.
- mill: Land stranded implement loop-escalation fixes (b92d): remove the `blocked_from` guard in `_load_implement_context` so review feedback is injected on every resume including review→READY bounces, and add `_NOT_DOC_ONLY_TERMS_RE` refine doc-only pre-check to prevent false doc-only classification.
- Add missing `PeriodicAgentResult` import and `TriageBoilerplateResult` alias in `triage_boilerplate.py` — the triage-boilerplate periodic agent would crash with `AttributeError` on `getattr(module, "PeriodicAgentResult")` before reaching its prompt. Updated YAML `output_type` to `TriageBoilerplateResult` for consistency.
- Add `scripts/resolve_docker_digest.py`: resolves `image:tag` → sha256 digest via the Docker Hub REST API and OCI registry manifest API, so "pin Docker base images" tickets can resolve digests programmatically without pausing for operator input. (mill: Autonomously resolve Docker base-image digests instead of asking the operator (20260731T123627Z-autonomously-resolve-docker-base-image-d-d662))
- `run_command` now consults `read_file`'s read-dedup state: shell commands that re-read already-served file content (sed, cat, awk, head, tail) are refused with a REFUSED message, closing a loophole where agents could bypass the read_file dedup guard by reading through a shell command.
- Add a pre-flight step to the implement agent's system prompt: before editing Python source files, confirm the installed package resolves to the workspace `src/` directory rather than `site-packages`, to prevent wasted rounds editing the wrong tree.
- Raise ``web_research_request_limit`` and ``web_knowledge_request_limit`` defaults from 12 to 16 model turns to prevent ``UsageLimitExceeded`` budget exhaustion on multi-page web research tasks. Fix hardcoded budget literals in ``ask_web_knowledge`` tool description so they stay in sync with the setting.
- Board UI: add **Re‑implement** button for tickets in `human_mr_approval` — posts a change-request comment via the existing `request-implementation-changes` API, transitions the ticket back to `READY` so the implement agent re-runs against the existing PR branch without requiring the PR to be closed first.
- Cap web_fetch calls per web_research sub-agent invocation at 4 (new `web_research_fetch_max_calls` setting), raise `web_research_request_limit` from 8 to 12, and return a distinct "budget exhausted" error when the sub-agent hits `UsageLimitExceeded` — prevents the sub-agent from exhausting its request budget on excessive fetches before synthesizing an answer.
- Fix Re‑implement button flicker on fresh drawer open by including it in `updateMergeButton()` (both render paths now build identical HTML for `ticket-merge-btn-area`). Also add `.reimplement-btn:disabled` to the in-flight-lock CSS list so the button dims during `lockWhile`.
- Audit agent: add `run_command` batching guidance to prevent serial tool-call storms (chain multiple one-liners with `&&` or delegate to `explore`/`parallel_explore`).
- Document board-hygiene settings (draft TTL auto-close, open-ticket cap, rollup epics) in the configuration reference
- `wait_for_ci` now includes the GitHub Actions `run_id` in the `CI_FAILING` output
  prefix (e.g. `[sha: 04cdd8f, run: 30399400000]`), so the ci-fix agent can pass it
  directly to `fetch_ci_logs` without blindly guessing run IDs.
- `ask_user` tool now emits an operator notification (via the existing ntfy channel) when it opens an `[ASK_USER]` thread, so the operator sees the question before the 3-day timeout fires.
- Auto-merge is now **opt-out** (default `True`) instead of opt-in. The global
  `auto_merge_enabled` setting defaults to `True` — merging green PRs is the
  mill's job, no toggle required. Set `auto_merge_enabled: false` to opt a
  specific repo out.
- Branch-protection rejections during auto-merge now transition the ticket to
  `blocked` with the forge error message recorded in history, instead of
  silently parking in `human_mr_approval`.
- **Scanner rollup**: periodic scanner passes (docstring_coverage, module_size,
  test_gap, health, completeness_check) now roll up multiple findings into a
  single ticket per run when `scanner_rollup` is enabled (default true),
  cutting ~80% of scanner ticket inflow. Configurable via `scanner_rollup`
  and `scanner_max_drafts_per_run`.
- **Ingest dedup hardening**: `POST /tickets/ingest` now applies a normalized-title
  fingerprint check before the LLM dedup, catching same-symptom reports that
  differ only in timestamps, file paths, or counters. Re-reporting a symptom
  whose normalized title matches an existing open ticket appends a history
  note instead of creating a duplicate.
- **Per-source rate caps**: added `scanner_max_drafts_per_run` (default 5) and
  `retrospect_max_drafts_per_run` (default 2) settings to cap high-volume
  feedback sources.
- Classify transient CI failures (ECONNRESET, buildkit boot timeouts, setup-uv fetch errors, runner shutdowns, etc.) before spawning a blocking `ci_fix_dependency` ticket. Transient failures now trigger automatic workflow re-runs (up to `ci_transient_max_retries`, default 3) instead of immediately spawning a fix ticket.
- `resume-blocked` for CI-failed tickets now refreshes the PR branch (rebase + empty-commit) **before** evaluating CI, so a transient flake that has since resolved un-sticks in one resume instead of re-reading the same stale failing run forever.
- fix(implement): advance to DELIVERABLE when the branch has committed-ahead work and the agent produces no new file edits (non-zero tool calls but zero edit calls), instead of looping until the spawn limit trips
- Added `tail` query parameter to `GET /tickets/{id}/history`, returning the last N events in chronological order without requiring the caller to know the total event count.
- `read_ticket` tool now fetches only the most recent 50 history events (``order="desc"``, ``limit=50``) so the final event is always visible even for tickets with very large histories. The chat skill doc now documents the history endpoint's ``limit``, ``offset``, and ``order`` query params.
- Emit a SPAWN_LIMIT_EXHAUSTED diagnostic event when the implement spawn
  counter hits its limit, with the last attempt's summary tail included in
  the event reason. Agents (including the periodic diagnostic agent) can
  now discover spawn-limit exhaustion programmatically via the shared
  diagnostic event store.
- Add reverse-check invariant (#4) to `scripts/check_config_docs_sync.py`: `_check_stale_no_doc_exceptions` flags every `_MODEL_FIELDS_NOT_IN_DOCS` entry whose env var now resolves in `docs/config/configuration.md`, so a field that gains documentation without removing its exception causes the script to exit non-zero.
- Added "Config & docs conventions" section to `AGENT.md`: when `config.example.json` intentionally diverges from a Settings model default, document the override in `docs/config/configuration.md` using the established `sandbox.image` pattern.
- Refine: short-circuit to human approval when the triage classifier fails instead of falling through to the expensive opus refine agent. Saves ~$1.84 per ticket when the cheap triage model is unavailable.
- Added `mypy_baseline` periodic agent: monitors `mypy-baseline.txt` and `mypy-baseline-test.txt` entry counts, detects growth across file boundaries, and files draft tickets categorized by error code (`[type-arg]`, `[no-untyped-def]`, etc.) — closes the gap where pre-commit (staged-files-only) and advisory CI let cross-file mypy regressions silently grow the baseline.
- Auto-answer: replying to an open `[ASK_USER]` thread on an `awaiting_user_reply` ticket now automatically closes the thread and resumes the ticket — no separate close-thread step required.
- Add `exclude-newer = "7 days"` to `[tool.uv]` in `pyproject.toml` — newly-published package versions (< 7 days old) are excluded from `uv lock --upgrade` resolution, providing a cooldown window for the community to detect malicious releases before they propagate via automated Renovate bumps. (mill: Add `exclude-newer` dependency cooldown to `[tool.uv]` for supply-chain defense-in-depth (20260729T174433Z-add-exclude-newer-dependency-cooldown-to-abc0))
- Auto-heal stuck auto-merge tickets whose PR is merely out-of-date with the target branch: mill now calls the forge's update-branch API (server-side) and retries auto-merge after CI re-runs, instead of bouncing to `human_mr_approval`. Genuine failures (conflict, red CI) still bounce as before.
- Cleaned up ~70 stale entries from `_MODEL_FIELDS_NOT_IN_DOCS` in `scripts/check_config_docs_sync.py`: removed fields already documented in `docs/config/configuration.md`, moved `deliver_max_identical_blocks` and `refine_web_fetch_*` to the config-file-only group, and removed two nonexistent fields (`trace_review_max_inspector_runs_per_pass`, `sandbox_push_token`). Added `review_diff_max_chars` to the default-mismatch exceptions (doc uses `200_000` for readability; model stores `200000`).
- Document the intentional `refine_trivial_model_level` override in `config.example.json` (`3` for flat-cost Claude subscription vs. code default `2` for pay-per-token DeepSeek Pro) in `docs/config/configuration.md`.
- Fix false "already satisfied" closure on resumed tickets: when the ticket branch carries ahead-of-target WIP commits (resume-preserve) but the work has not been merged into origin/main, the implement stage now proceeds to CODE_REVIEW → deliver instead of short-circuiting to DONE. This prevents stranding unmerged work and the gap from regrowing.
- `explore` sub-agent: stop retrying on non-transient errors (e.g. account-out-of-credits 402) instead of burning 3 retry attempts against a model that will never succeed.
- Wire `credit_balance` pass into `_PASS_REGISTRY` so it is triggerable
  via the board UI and API, not only on its hourly poll schedule.
- Refine stage: add output-length guidance to system prompt (target 2500–4000 words, prefer bullets, aim for ~4000 tokens). Lower `refine_trivial_model_level` default from 3 (Claude sonnet) to 2 (DeepSeek Pro) so straightforward gap-fill tickets use a cheaper model, saving ~$0.90 per trivial refine.
- **Stale-spec fingerprint guard now durably suppressed after `resume-blocked`.**  When an operator resumes a blocked ticket with a justification note, the guard's cleared state persists across subsequent spawns for the same spec fingerprint — the ticket only re-blocks when the spec actually changes.  Previously the guard re-triggered on the next implement attempt even after a manual resume, forcing repeated operator intervention.
- Wire per-repo `auto_merge_enabled` from `repos.yaml`/`repos.json` through `load_repos_config()` to `RepoConfig`. Previously the field was declared and documented but never passed from the config data, so per-repo opt-in was silently ignored.
- Document `MILL_DIAGNOSTIC_EVENTS_PATH` env var in the periodic-agents config table (`docs/config/configuration.md`).
- Document `gates.delta_context_retry_enabled` (`MILL_DELTA_CONTEXT_RETRY_ENABLED`, default `true`) in the configuration reference under section 11.3 Refine routing.
- config-sync: `max_refine_passes_per_ticket` — already documented in section 11.2 (Stages tuning) of `docs/config/configuration.md`; no docs change needed.
- Document `max_refine_passes_per_ticket` (`MILL_MAX_REFINE_PASSES_PER_TICKET`, default 3) in the configuration reference under "Stages tuning"
- Tighten implement agent tool-use discipline: forbid `run_command` for trivial
  file-content lookups (`grep`, `cat`, `ls`, `head`, `tail`, `wc` on known paths)
  and direct the model to use `read_file` or `explore` instead.
- Add documentation row for `implement_max_spawns_per_ticket` in `docs/config/configuration.md`.
- Document `implement_stall_threshold` in the configuration reference table (Section 3).
- mill: ci_fix: narrow success criterion to dispatched check(s) only — agent now reports DONE when its assigned check(s) pass even if unrelated pre-existing failures remain red, and compares new CI_FAILING summaries against the original dispatch summary to determine scope
- **Fix:** spawn counter increment moved to after all preflight guards pass, so blocks from late guards (stale respawn, stall detector, cycle cap, tool/skill/workspace integrity) no longer burn a spawn slot.  Previously the counter was incremented early in preflight and later checks could block the spawn without any LLM work, exhausting the 3/3 budget with near-zero spend and no implement-cycle traces.
- Added deterministic fast-path for trivial config-only changes (new presence/config files ≤40 lines). Bypasses the LLM coordinator entirely for tickets that only add fresh `.yaml`/`.toml`/`.md`/etc. files — handled via `_handle_trivial_config_change` mirroring the rename-only pattern.
- Eliminate duplicate `_CODQL_CHECK_NAMES` definition in `ci_fix_codeql.py`; import from canonical definition in `ci_fix_helpers` instead.
- Add `POST /tickets/{id}/answer` endpoint so the chat agent can deliver an operator-supplied answer to a ticket in `awaiting_user_reply`. Posts the answer to the open `[ASK_USER]` thread, closes it, and auto-resumes the ticket back to its originating state.
- Add missing `.robotsix-mill/periodic/roadmap_sync.yaml` presence file so the periodic scheduler discovers and runs the `roadmap_sync` workflow.
- Fix vulture "unused variable 'frame'" warning in `src/robotsix_mill/runtime/tracing.py` by prefixing the unused signal handler parameter with `_`.
- **config**: Moved `deploy_api_url` to its correct alphabetical position in `config.example.json` and removed it from the config-sync exception set in `scripts/check_config_sync.py`, permanently enforcing its presence (`deploy_api_url` is no longer an optional/exception field).
- Add `deploy_api_url` to `config/config.example.json` and document it in `docs/config/configuration.md` (section 6 Service).
- Wire `roadmap_sync` as a fully scheduled periodic pass: add `roadmap_sync_periodic`/`roadmap_sync_interval_seconds` settings fields, register it in `_BUILTIN_KINDS` as `schedule_only`, and add the runner to `_SCHEDULE_ONLY_RUNNERS` so the periodic supervisor can schedule it automatically.
- `_revert_standard_configs` no longer auto-reverts standard config files
  (`.pre-commit-config.yaml`, `docker-compose.yml`, `mkdocs.yml`) when the
  ticket's `file_map` declares them as relevant scope; they now pass through
  to the scope-triage LLM for normal evaluation.
- Remove stale agent references (`maintenance.yaml`, `periodic/cost_analyst.yaml`) from AGENT.md example lists; both files were deleted in earlier commits.
- Enabled expanded Ruff lint rules (SIM, C4, LOG, G, ERA, PGH, RUF, PT) in
  ``pyproject.toml``. Applied ~540 auto-fixes across 223 files (``ruff --fix``
  + ``--unsafe-fixes``) for safe transformations like nested-with flattening,
  contextlib.suppress, collapsible-ifs, needless-bool simplification,
  collection-literal conversions, and Yoda-condition fixes. Grandfathered
  remaining pre-existing violations via per-file-ignores: RUF001-003 and
  ERA001 blanket-suppressed for ``src/**`` and ``scripts/**``, RUF012
  per-file for 6 source modules, PT/SIM/RUF059/RUF012/ERA/E402/PGH004/B017/
  B018 noise blanket-suppressed for ``tests/**``, SIM103 for ``dev/**``.
  Recovered ~80 bandit/other violations exposed when RUF100 stripped
  inline ``# noqa:`` comments during the unsafe-fix pass — added per-file
  ignores for those too. All gates pass: ruff check, ruff format, mypy
  (no new errors), deptry, vulture.
- `_build_failing_summary` now includes an explicit pass/fail indicator (❌ FAILED: / ✅ PASSED:) per check instead of the ambiguous `Failing check #N` label. Check-run conclusions are now preserved through `_extract_annotations` (GitHub) and `_get_failed_jobs` (GitLab) so the summary can show the genuine status at a glance.
- Consolidate `runners` module into `agents.runners` sub-package to break the circular dependency between `agents` and `runners`.  All runner source files move to `src/robotsix_mill/agents/runners/` and test files to `tests/agents/runners/`.  A deprecation shim at `src/robotsix_mill/runners/__init__.py` preserves backward-compatible imports for one release cycle.
- Enable Ruff D (pydocstyle) rules with Google convention, suppressing D105/D107/D205/D415.  Auto-fixed ~260 mechanical violations; remaining D102/D417 gaps are per-file-ignored with FIXME markers for incremental cleanup.
- Enable pytest-xdist parallel test execution: add `-n auto` to CI pytest-args, `parallel = true` to coverage config, and restructure `make test` with `coverage combine` for accurate multi-worker coverage. Add `make test-fast` for no-coverage parallel runs.
- Fix `test_gap_interval_seconds` documented default in `docs/config/configuration.md`: `86400` → `604800` (7 days), matching the Pydantic model default in `_settings_periodic.py`.
- Fix stale code comment: survey interval default now correctly stated as 604800 (7 days) in `_settings_periodic.py`.
- Document `trace_review_min_confidence` in the `trace_review` config table (`docs/config/configuration.md`).
- Fix `survey_interval_seconds` documented default in `docs/config/configuration.md`: was `86400` (1 day), now matches the Pydantic model default of `604800` (7 days).
- Fix `docs/config/configuration.md` audit agent table: default for `MILL_AUDIT_INTERVAL_SECONDS` corrected from 86400 to 604800 (7 days), matching the Pydantic model field default.
- Fix `docs/config/configuration.md`: the `MILL_META_INTERVAL_SECONDS` default was documented as `86400` (1 day) but the model default is `604800` (7 days). Now documents the correct `604800` default.
- Fix stale `doc_request_limit` default in `agent_definitions/document.yaml`: both the budget description ("default 16" → "default 32") and tool-use discipline section ("budget (16)" → "budget (32)") now match the actual config default of 32.
- Fix `board_list_cache_ttl_seconds` default drift: changed Pydantic model default from `0.0` to `3.0` to match `config.example.json` and docs, making the board-list cache enabled by default as intended.
- Add `check-builtin-kinds` pre-commit hook to validate `_BUILTIN_KINDS` cross-sync across workflow portability, periodic passes, poll loops, and agent definitions.
- Updated all stale `config/repos.yaml` references in the Repos registry section of `docs/config/configuration.md` to reference `config/config.json`'s `"repos"` key, matching the actual loader behaviour.
- Add `check-builtin-kinds` pre-commit hook to validate `_BUILTIN_KINDS` cross-sync between `workflow_portability.py`, `_passes.py`, `poll_loops.py`, `.robotsix-mill/periodic/`, and `agent_definitions/periodic/`.
- Added `scripts/check_builtin_kinds.py` pre-commit hook that cross-validates `_BUILTIN_KINDS` against `.robotsix-mill/periodic/`, `agent_definitions/periodic/`, and `_passes.py` to prevent multi-site synchronization drift. Fixed the known inconsistency: added `"roadmap_sync": "schedule_only"` to `_BUILTIN_KINDS`. Registered the hook in `.pre-commit-config.yaml` and `.github/workflows/ci.yml`.
- Refine agent: add "Run pytest only once" guidance to combine all flags into a single invocation, avoiding wasted duplicate full-suite runs.
- Add `credit_balance` to `_BUILTIN_KINDS` as `"schedule_only"` so `kind_for("credit_balance")` returns the correct kind and `is_portable` returns `True` consistently with other schedule-only workflows.
- Reclassify `repo_description_sync` from `schedule_only` to `llm_agent` so that
  per-repo presence-file overrides (``prompt_overlay`` / ``system_prompt``) take
  effect at runtime. The custom runner now receives ``definition_override`` from
  the periodic-workflow dispatch path instead of loading the built-in YAML
  directly from disk.
- Fix stale `config/repos.yaml` references in the "Deployed log folder" section
  of `docs/config/configuration.md` — the repos config lives under the `"repos"`
  key of `config/config.json`, not in a standalone `config/repos.yaml`
- Post-rebase diff integrity check: after every rebase the pipeline now
  verifies that all implement-stage source files still appear in the
  branch diff vs merge-base.  If the rebase agent silently dropped a
  file (the PR's changes were discarded during conflict resolution),
  the ticket is BLOCKED with a diagnostic listing the dropped files.
  Excludes `CHANGELOG.md` and `changelog.d/` from the comparison.
- Stuck-loop detector in implement stage now considers committed branch-ahead-of-main work (not just working-tree changes), preventing false BLOCKED when a prior cycle already committed and pushed complete work
- Implement agent: add instruction to register new changelog fragment files in `docs/modules.yaml` under the `core` module's `paths` list.
- Extended `scripts/check_config_sync.py` with invariant 4: validates code-comment `Default N` values against the actual `Field(default=N)` in the Settings model. Scans `_settings_periodic.py` and `_settings_core.py` for comment-stated numeric defaults, resolves the associated field name, and reports mismatches. Fixed the stale `roadmap_sync_interval_seconds` comment (said 86400/daily, actual 604800).
- Fix zero-edit implement loop persisting after #2552: the resume-with-ahead-branch
  path in `_detect_no_change_contradiction` was gated on `_any_repo_has_changes`
  returning False, which bundles both working-tree cleanliness AND branch-not-ahead.
  On a resume the branch IS ahead (prior commits from earlier passes), so the
  guard never fired and the ticket fell through to CODE_REVIEW → re-implement →
  spawn-limit BLOCKED.  Add a new exit path that detects "resuming + clean working
  tree + branch ahead" and routes directly to DONE (already satisfied).
- Added 12 unit tests for the GitLab pagination helper `_paginated_get` (single/multi-page, empty, HTTP errors, item transforms, parameter forwarding).
- Implement stage scope guardrail: auto-revert standard config files
  (``.pre-commit-config.yaml``, ``docker-compose.yml``, ``mkdocs.yml``)
  when they appear out-of-scope after an agent pass.  These repo
  scaffolding files are occasionally regenerated by the agent (driven
  by AGENT.md conventions) even when the ticket scope is narrow — the
  guardrail now reverts them to ``origin/<target>`` instead of blocking
  or consuming LLM tokens on scope-triage.
- Decompose the 598-line `ReviewStage.run` method into an orchestrator (~95 lines) and six private helpers: `_resolve_diff_and_metadata`, `_clone_cross_repo_workflows`, `_resolve_review_level`, `_validate_action_shas`, `_handle_review_verdict`, and `_handle_request_changes`. Each helper encapsulates a distinct responsibility (diff computation, cross-repo cloning, model-level routing, action-ref validation, verdict routing, and REQUEST_CHANGES processing). Behaviour is unchanged — all 57 review-stage tests pass.
- Implement stage: zero-edit runs with all gates green now route to
  DONE (already satisfied) instead of re-spawning and eventually
  hitting the spawn-limit BLOCKED.  Two paths fixed: resuming with
  empty diff in `_detect_no_change_contradiction`, and resuming with
  zero tool calls in `_verify_repo_changes`.
- Pin `pymdown-extensions>=11.0.0` in the docs dependency group to resolve GHSA-9xwg-3r6f-jcx2 (path traversal in the b64 extension, fixed in 11.0.0).
- Extract ``preflight`` gate checks from ``PhaseCoordinatorMixin`` to a new
  ``phase_coordinator_preflight.py`` module (reduces ``phase_coordinator.py``
  from 1414 → 1123 lines).
- **fix:** newly created `ci_fix_dependency` tickets are now transitioned to `READY` immediately so the worker's poll loop picks them up, preventing the silent deadlock where a draft fix ticket was created but never enqueued.
- Add CI gate (`check_sourcekind_frontend_parity.py`) to prevent Python `SourceKind` / JS `SOURCE_CLASS` / CSS `.src-*` drift. Fix existing drift: add missing `user`, `repo_description_sync`, and `config_standard` JS entries; remove duplicate `docstring_coverage` key.
- Add `pytest-randomly>=4.1.0` to dev dependencies for randomized test-order detection
- Implement the config-ownership standard component config surface: `GET /config`, `PUT /config` (with validation and secret rejection), `GET /config/versions`, and `POST /config/rollback`. Secrets are always masked as `**********` on read and rejected on write — they remain env-injected by the deploy plane. A Settings panel in the board UI (⚙ Settings) lets operators view and edit component-owned config fields at runtime without a redeploy, with a version-history tab for rollback.
- Bump `pypdf` minimum constraint from `>=5` to `>=6.14.2` to pick up fixes for CVE-2026-59935, CVE-2026-59936, CVE-2026-59937, and CVE-2026-59938.
- Deliverable-stage config-standard footprint check now only flags files that the ticket branch actually touched (added, modified, or deleted). Pre-existing fleet-standard files like `.pre-commit-config.yaml` and `docker-compose.yml` no longer block delivery when they are not part of the branch's change set.
- Add missing `module_size` entry to `SOURCE_CLASS` map in `board-mill.js` and corresponding `.src-module_size` CSS rule in `board-mill.css`, so tickets with `SourceKind.MODULE_SIZE` render with the correct source badge instead of the fallback `.src-user` badge.
- Fix four stale Langfuse credential descriptions in `docs/config/configuration.md`: the Secrets reference table (5 rows), footnote ¹, `deployed_log_folder` prose, **and the Repos registry intro paragraph** all described the data flow backward. Now correctly describe the global secrets block → `Secrets` → `_apply_global_langfuse` → `RepoConfig` path, and that all repos share the same global Langfuse configuration.
- Add `docs/stages/implement.md` — a narrative design document covering the implement-stage lifecycle, fix iteration loop, resume path, submodule breakdown, config knobs, scope-triage sub-gate, and cross-spawn stall guard.
- Config-standard footprint validation at deliverable stage now only inspects files the ticket's branch actually changed (three-dot diff), ignoring pre-existing repo files that the ticket never touched. Previously, files like `.pre-commit-config.yaml` that exist in the repo but were not part of the ticket's diff would block deliverable.
- Document `sandbox_push_token` in the Secrets reference table (`docs/config/configuration.md`).
- `commit_all()` is now no-op-safe: after staging with `git add -A`, it checks `git status --porcelain` and returns silently if nothing is staged, avoiding a `CalledProcessError` from `git commit` on a clean tree (e.g. review-fix passes whose net diff is a pure deletion). The implement stage's `_finalize` also wraps `commit_all()` calls with stderr capture so that git failure diagnostics appear in ticket history instead of just the command line.
- Periodic agents (survey, audit, health, etc.) now catch the Claude SDK degenerate "error result: success" exception and degrade gracefully to a no-op pass with preserved memory, matching the refine agent's existing guard.
- Config-standard 4-file footprint enforcement: CI gate rejects PRs
  adding files outside the canonical footprint, deploy-time validation
  blocks out-of-footprint files before push, and the refine stage
  enumerates the approved footprint for config-standard tickets.
- Bring sandbox git-push bridge credential under the managed Secrets surface
  with a dedicated ``sandbox_push_token`` field, a push-access health probe
  in ``/health/ready``, and distinct ``PUSH_AUTH_ERROR`` classification so
  operators can distinguish a credential blind spot from a code defect.
- Fix malformed base URL in lifecycle wrapper: `deploy_api_url` now validates the `https?://` scheme at config time, and `check_deploy_freshness()` normalizes bare hostnames by prepending `https://` when a scheme is missing, so httpx never sees a URL it can't parse.
- Rewrite `docs/langfuse/observability.md` to describe the current global `secrets:` block mechanism instead of the removed per-repo `langfuse:` blocks. Removed all references to `langfuse_from` inheritance.
- Remove dead re-exports ``_status`` and ``_is_openrouter_upstream_error`` from ``agents.retry`` — neither symbol had any callers.
- Add dedicated unit tests for ``_paginated_get`` (10 tests covering single/multi-page, 401 retry, exception fallback, boundary cases, URL/params forwarding).
- Implement agent now has a robotsix-standards-specific README TOC rule
  that explicitly covers the three prose tables (Every repository,
  Deployable components, Deployment system), closing the remaining gap
  where new standards pages updated mkdocs.yml and docs/index.md but
  missed README.md.
- Extract `_persist_artifacts_and_run_guardrail` helper from duplicated block in `_handle_rename_only_change` and `_handle_spec_exact_edits` (copy-paste cleanup).
- Add deterministic programmatic gates (meta runner + refine stage) that reject tickets proposing to enable internal (non-portable) periodic workflows on managed repos, using the data-driven portability map in `workflow_portability.py` — stops `state_sync` and other mill-only workflows from being proposed for non-mill repos before implement is ever reached.
- Mill now handles empty GitHub repos gracefully: when cloning a freshly-created repo with no commits, `git_ops.clone()` auto-seeds an initial commit (author: robotsix-mill bot, message: "Initial bootstrap commit") instead of failing. This eliminates the long-standing papercut where every new repo registration required a manual first commit before the mill could process tickets against it.
- Install tini as the container PID 1 via the Docker image ENTRYPOINT, so orphaned subprocess grandchildren (e.g. ``git`` spawned by the transient ``claude`` CLI that exits before waiting on its children) are reaped instead of accumulating as zombies. Observed as 4067 defunct ``git`` processes after ~21h uptime when running under central-deploy (whose v1 contract does not support ``init: true``).
- Annotate advanced/expert-only config settings with `"advanced": true` in the JSON schema so the deploy UI can hide them behind an "Show advanced settings" toggle. Common operator-facing settings (URLs, feature toggles, secrets, paths) remain visible.
- Add workflow portability classification (`is_portable`, `render_workflow_portability`) to the periodic loader, derived from the existing `_BUILTIN_KINDS` kind map. Refine and meta agents now receive a data-driven **Workflow Portability** table and gate internal-workflow enablement proposals (e.g. `state_sync`, `frontend_sync`) instead of hardcoding individual workflow names.
- Add `vulture` (dead-code detection) to the implement stage's mandatory pre-flight checks, alongside ruff, mypy, and deptry, so lint failures are caught locally before the PR/CI round-trip.
- Emit `CI_FAILURE` diagnostic events on every ticket entering `fixing_ci`, with a stable normalized failure key so recurring failure modes cluster. Add `RecurringCIFailureCheck` diagnostic check that auto-files fix-proposal draft tickets when a failure key has been hit by enough distinct tickets (threshold configurable via `diagnostic_ci_failure_threshold`, default 3).
- Remove outdated per-repo `langfuse:` blocks from `docs/config/configuration.md` — Langfuse credentials are configured globally in the `secrets:` block, not per-repo.
- Extract special-case edit handlers from `implementation_logic.py` into new `implementation_editing.py` module — `_verify_repo_changes`, `_handle_rename_only_change`, `_handle_spec_exact_edits`, and `_find_insertion_point` now live in `_ImplementationEditingMixin` (~565 lines moved).
- Extract scope-guardrail + preflight tests (~1238 lines) from
  `tests/stages/implement/test_implement.py` into new
  `tests/stages/implement/test_implement_preflight.py` (module-size split)
- Enable `module_size` periodic agent by adding its per-repo presence file (`.robotsix-mill/periodic/module_size.yaml`).
- Fix Alembic proxy-registry race condition: add global ``_alembic_lock`` to serialize all ``_run_alembic_migrations`` calls across boards, preventing ``KeyError: 'config'`` when concurrent ``init_db`` calls collide on Alembic's process-global proxy registry (observed as CI flake in ``test_generate_children_applies_epic_body`` under xdist).
- Replace cached `github_token()` with on-demand `github_push_token()` in deliver and periodic runner push paths (changelog autofill, roadmap sync, pin bump), following the same per-push App-token renewal pattern already used by ci_fix/rebase. Eliminates stale-token push failures when a cached App installation token expires mid-flight.
- Implement agent now checks and updates `README.md` TOC tables when
  creating, renaming, or removing documentation pages under `docs/`,
  preventing the recurring TOC-drift defect seen in robotsix-standards.
- Implement agent: add investigation-only ticket detection. When a ticket spec asks the implement agent to investigate a failure on a different board/repo, the agent now produces a diagnosis via `no_change_needed` (written to `implement.md`) instead of making spurious code edits, since the implement stage has no cross-repo trace/log access.
- Add `hypothesis` as a dev dependency and introduce property-based
  tests for pure-function invariants: `parse_duration`/`format_duration`
  round-trip, `normalize` idempotency, `_slug` invariants, and
  `_stamp_frontmatter`/`_parse_frontmatter` body-lossless round-trip.
- Fix ``_validate_changelog_fragments``: import validation logic in-process
  from ``_changelog_validate`` instead of shelling out to a script
  resolved via ``parents[3]`` (which pointed at ``src/``, not the repo
  root, so the validation never ran in production).
- Add docstring to `CaseTolerantEnum.process_bind_param` in `src/robotsix_mill/core/models.py`.
- Add docstring to `CaseTolerantEnum.process_result_value` in `src/robotsix_mill/core/models.py`.
- Add ``scripts/validate-changelog.py`` — pre-commit changelog fragment validator that ensures trailing newlines and ``docs/modules.yaml`` registration, called automatically by the implement stage's ``_finalize`` before committing. Also fixes a missing trailing newline in ``maybe_generate_towncrier_fragment``.
- `github_push_token()` now requests `workflows:write` alongside
  `contents:write` when minting a GitHub App installation access
  token, fixing push failures for pushes that touch
  `.github/workflows/` files.
- Add docstring to `RunEntry` dataclass in `run_registry.py` documenting all seven fields and lifecycle semantics.
- `doc_classifier` system prompt refined with explicit user-facing criteria (new public API, config field changes, exception contracts, CLI changes) and standardized classification format with examples
- Implement stage: clear cached summary and reference files on resume-blocked to prevent the agent from being fed its own prior output as context, which caused byte-identical replay across cycles.  Preserve stall-detection state in `implement_stall_state.json` so the cross-spawn stall guard survives operator-initiated resume/reset cycles.  The preflight stall guard now falls back to this JSON file when `implement.md` is absent.
- `review_revision.py`: migrate from unscoped `github_token()` to `github_push_token()` (scoped `contents:write`) for force-push and pre-push reconcile fetch, matching the ci_fix/rebase push paths (PR #2483).
- Expand sandbox-path guard in doc and review agent prompts: the old
  prompt only warned against reading from outside paths (`/tmp/`, etc.);
  now also warns against writing — `write_file` and `edit_file` will
  reject them too. Prevents recurring ~$0.002-per-occurrence tool-call
  waste from agents attempting to write to unreachable paths.
- git push operations (ci_fix, rebase) now use `github_push_token()`, which mints a fresh, least-privilege GitHub App installation token scoped to `contents: write` on the target repository — eliminating the dependency on long-lived, expiring PATs for push authentication.
- Fix: implement stage now clears stale conversation state on spawn-limit BLOCK and resume_blocked, so corrective operator feedback is loaded into a fresh agent conversation instead of being drowned out by a replayed prior transcript.
- Add cross-spawn stall guard to implement stage: detects when the agent's output is byte-identical across consecutive BLOCKED cycles, stops consuming spawn rounds before the limit is exhausted, and blocks with an actionable diagnostic that surfaces unaddressed review comment IDs.  Controlled by new ``implement_stall_threshold`` setting (default 2).
- Fingerprint guard now respects operator force-retry: `resume-blocked` with a justification note (or any BLOCKED→READY transition with a note) clears the stale-spec guard for exactly one implement cycle, instead of silently re-blocking on an unchanged fingerprint.
  The automatic-refusal diagnostic now names `resume-blocked` as a remedy alongside the existing spec-update and reset-fingerprint options.
- Register the `module_size` periodic agent in all three registration points: ``_BUILTIN_KINDS`` (periodic loader), ``_PASS_REGISTRY`` (passes API), and CLI ``_RUNNERS`` + ``add_parser`` (``robotsix-mill module-size`` subcommand).
- Add `.shellcheckrc` with Bash dialect and external-sources settings for consistent shellcheck behavior across scripts.
- Add shellcheck pre-commit hook (`shellcheck-py`, severity=warning) to lint shell scripts at commit time.
- Add `lint-sh` Makefile target that runs `shellcheck` on all shell scripts, and chain it into the `lint` target.
- Add `module_size` to the periodic-agent lists in `docs/agents/agent-yaml-schema.md` (category and read_ticket fields).
- Stale `CHANGES_REQUESTED` forge reviews are now actively dismissed instead of only being silently discarded. Added `dismiss_review` to the Forge interface (`base.py`, `github_pr.py`, `gitlab/core.py`) and extended `_pr_review_status` to return `review_id`. The core fix in `_review_changes_requested_outcome` detects stale reviews regardless of `review_feedback_enabled`, preventing approved MRs from bouncing back to `human_mr_approval` on a stale review artifact.
- Remove the review-artifact requirement from the auto-merge eligibility gate.
  The upstream `human_mr_approval` operator gate is the authoritative review
  decision point; the redundant downstream artifact check in
  `_auto_merge_eligible()` has been removed.  Approved, CI-green tickets in
  `waiting_auto_merge` now merge to `done` without bouncing back to
  `human_mr_approval`.
- Add `alembic check` drift gate in CI (`mill-specific` job) to catch un-generated migrations when models change.  Also add `make check-migrations` target for local use.
- Implement stage: edit-claim contradiction guard now retries within the pass
  (with diagnostic feedback) instead of immediately BLOCKING on fresh runs,
  preventing the BLOCKED→READY→BLOCKED loop across stage-level retries. The
  guard also produces a detailed root-cause diagnostic (missing args, lost
  edits, un-replayable tool kind) via the new ``_build_edit_claim_diagnostic``
  helper.
- Remove dead no-op function ``_validate_cross_repo_forge_compat`` from
  ``config/repos.py`` and its lone call site. Both GitHub and GitLab adapters
  already support cross-fork MRs.
- Add module-level docstrings to ``cli/ticket.py`` and ``cli/serve.py``.
- Relocate implement-stage test files into `tests/stages/implement/` subdirectory.
- Refactor `_evaluate_test_results` and `_run_scope_guardrail`: extract six cohesive helpers (`_run_smoke_gate`, `_detect_no_change_contradiction`, `_verify_repo_changes`, `_clean_binary_artifacts`, `_filter_vendored_deps`, `_run_scope_triage_classification`) to reduce complexity hotspots (~60% line-count reduction in both functions).
- Review stage: ``_verify_action_sha()`` now accepts an optional ``token`` parameter and uses ``git_ops._authed_url()`` to authenticate ``git ls-remote`` calls against private repos — previously unauthenticated calls produced false-positive "SHA not found" errors for private repos like ``damien-robotsix/robotsix-github-workflows``.  Added ``_reusable_workflow_sha_refs_from_diff()`` to extract SHA refs from reusable-workflow ``uses:`` lines (previously skipped by ``_action_refs_from_diff()``).  ``ReviewStage.run()`` fetches the GitHub token and passes it to both the action-ref and reusable-workflow-ref validation loops.
- Resolve `skills_dir` / `language_instructions_dir` robustly: skill
  injection, the language-snippet loader, and the implement preflight now
  fall back to the packaged resource directories (with a one-time warning)
  when the configured directory doesn't exist, instead of hard-blocking
  every ticket with "missing skill file". Also drop the CWD-relative
  `skills_dir`/`language_instructions_dir` entries from
  `config.example.json` — they resolve against /app in the container and
  were the source of the 2026-07-19 board-wide preflight blocks (the fix
  ticket itself could not run: circular dependency).
- Fix `Worker.stop()` to handle `ExceptionGroup` wrapping `CancelledError`
  in Python ≥3.11 by using `except*` instead of bare `except`.
- Fix pipeline-wide agent-run crash: bump `robotsix-llmio` pin past the
  sync-wrapper fix (sync `call_with_retry`/`run_agent` invoked the caller's
  `run_sync`-style fn inside `asyncio.run()`, breaking every draft-refine and
  triage call), and add a running-loop guard to mill's `run_agent` mirroring
  #2451: when called with an event loop running (e.g. on the Claude SDK's
  loop), the retry session is delegated to a thread so `run_sync` can create
  its own loop.
- Fix redraft/re-block loop for tickets with existing all-green branches: implement stage now detects when a remote branch has green CI but no open PR and routes to IMPLEMENT_COMPLETE so the deliver stage re-opens the PR instead of re-running the implement loop. Also add a guard ensuring every BLOCKED transition records a reason in the history event.
- Add deploy-freshness gate to prevent wasted implement attempts on stale worker images. The implement preflight and resume-blocked paths now check ``GET /services/mill`` (when ``deploy_api_url`` is configured) and park tickets with an explicit "awaiting redeploy" note when the running image predates the latest digest.
- Add `state_sync` to the periodic-agent lists in `docs/agents/agent-yaml-schema.md` (category field reference and `read_ticket` field reference).
- Update `docs/agents/agent-yaml-schema.md`: replace stale `board` skill references with the three actual skills (`ask_user_guardrails`, `board-read`, `board-report`) and reflect `refine.yaml`'s real `skills` list
- Implement stage now bootstraps empty remote repos (no commits, no branches) with an initial README commit instead of blocking the ticket. Ports the cd2c pattern from the periodic meta agent's `clone_all_repos` path.
- Correct stale `modules: true` opt-in claim in `AGENT.md`: `refine.yaml` has opted in, `meta.yaml` explicitly sets `modules: false`.
- Remove dead `.src-security-posture` CSS rule from board-mill.css (no matching SourceKind enum member exists)
- `human_mr_approval`: discard stale `REQUEST_CHANGES` reviews when the PR head has changed since the review was cast (compare `review.commit_id` against `pr.head.sha`). Prevents the verified 7-cycle verdict-replay loop that dominated tickets where the diff issue was externally remediated.
- Fix `language_instructions_dir` default to resolve via `importlib.resources` instead of a bare relative `Path`, so the built-in language snippets are found in installed (container) mode. Add a preflight check that hard-blocks when the directory is absent, catching container-only path-resolution gaps before a model pass opens.
- Fix: meta-ticket workspace setup crashes on freshly-created empty repos — `build_meta_workspace` now detects empty remotes and bootstraps them with an initial commit, matching the existing `clone_all_repos` behaviour.
- Implement stage preflight now hard-blocks (instead of silently degrading) when the agent definition has no tools, a referenced skill file is missing, or the workspace directory is inaccessible. Each failure includes the specific path/condition in the error note, preventing the zero-tool-call no-op loop seen on non-mill boards.
- Bump `robotsix-llmio` git pin past 2026-07-16 to pick up
  optional-`RunContext` fix (`_tool_converter` now accepts tools
  with `ctx: RunContext[None] = None`, resolving a Claude SDK
  `takes_ctx=True` block on `read_file` and similar tools).
- Clear stale review artifact and stage-outcome cache on successful rebase so the review gate re-evaluates the current diff instead of replaying a cached REQUEST_CHANGES verdict. Also invalidate the review cache when the auto-merge eligibility gate detects a stale (head-SHA-mismatched) verdict.
- Fix zero-edit implement loop persisting after prior fix: the `reprompt_if_unstructed` guard now checks for zero tool calls BEFORE the `isinstance(expected_type)` short-circuit, so structured `ImplementResult` envelopes with no tool calls trigger a re-prompt (unless `no_change_needed=True`). Also, the per-pass stuck-loop detection in `_implement_loop` now computes `progress` regardless of `has_diff`, so leftover changes from a prior session cannot mask a current pass that contributed zero tool calls.
- Survey periodic pass now classifies findings as repo-specific or fleet-wide convention candidates, and can file companion tickets on the ``robotsix-standards`` board for generalizable conventions. The runner supports cross-board ticket creation via the new ``draft_target_repo_ids`` field on ``PeriodicAgentResult``, with creation-time dedup on the target board to prevent duplicate standards proposals across repos.
- Add zero-tool-call guard in implement stage: a pass where the agent issues no tool calls and produces no diff now surfaces a distinct BLOCKED error immediately in both the retry loop and the resume→CODE_REVIEW path, rather than masquerading as a generic no-edit stall. (mill: Implement agent spins with zero tool calls / zero edits on robotsix-auto-mail workspace (20260718T152204Z-implement-agent-spins-with-zero-tool-cal-1620))
- Resolve six trivial `# type: ignore` suppressions with proper type annotations, shrinking the mypy baseline by 4 entries (708→704).
- `state_sync` is now a mill-internal periodic agent (kind `mill_only`) — it no longer appears as an opt-in presence-file pass for managed repos. The agent continues to run against robotsix-mill on its existing schedule via the periodic supervisor's mill-repo guard.
- Add `verify_diff` tool to the implement agent: replaces 3-5 `run_command` grep/awk verification calls per `edit_file` with a single `git diff --stat` call plus optional expected-file cross-check. Registered in `ToolRegistry` category `git` and steered by a new "Batch verification with `verify_diff`" prompt section.
- Add module-level docstrings to `runtime/worker/processing.py` and `runtime/worker/epic.py`, matching the style of the other worker submodules.
- `resume-blocked` now only resets the implement spawn counter when the ticket was actually blocked at the spawn limit (counter ≥ `implement_max_spawns_per_ticket`), and records the reset as a history event ("spawn counter reset via resume-blocked"). Tickets blocked from READY for other reasons keep their counter intact.
- Add tiered test-run policy to implement agent prompt: targeted tests first, broader related tests second, never escalate to full suite (pipeline job).
- Add batching discipline rule to implement agent prompt: batch `git grep` / `run_command` questions into a single `explore` or `parallel_explore` call to reduce round-trips and wall-clock cost.
- Add `changelog_autofill_periodic` and `changelog_autofill_interval_seconds` settings fields, giving the changelog-autofill schedule-only pass a configurable kill-switch and interval (previously hardcoded to 86400 s with no disable option).
- GitLab forge: implement cross-project merge request support via `target_project_id` when `head_repo` is provided, matching the GitHub adapter's cross-fork PR workflow. Remove the `NotImplementedError` stub and the `_validate_cross_repo_forge_compat` guard that rejected `cross_repo_target` for GitLab.
- Document stage: deterministic short-circuit for doc-only diffs (all paths are `.md` or under `docs/`), skipping the classifier + doc agent and saving $0.005–0.01 per occurrence.
- Add class-level docstring to `PeriodicPassesMixin` describing its per-repo periodic pass orchestration.
- Added docstring to ``health_ready`` endpoint in ``_health.py`` documenting the readiness probe's Args, Returns shape, and 503-on-failure behaviour.
- Add docstring to `WorkerPool.start()` method in `src/robotsix_mill/runtime/worker/core.py`.
- Merge gate: stale review verdicts no longer block auto-merge after a rebase. The review artifact now records the branch head SHA; when the current PR head differs the stale verdict is ignored. Prevents the merge gate from re-posting byte-identical REQUEST_CHANGES verdicts that no longer apply to the rebased branch.
- Document `sandbox.image` dev-vs-prod dual default: the Pydantic model default is `python:3.14-slim` for lightweight local development, while the production JSON config overrides to `robotsix/mill-sandbox:latest` (includes `uv` and toolchain). Added inline docstring comment and updated config docs table to match.
- Fix orphan `agent run` Langfuse traces: propagate OTel/contextvars across
  `ThreadPoolExecutor` boundaries in watchdog/timeout helpers so pydantic-ai
  agent spans nest under the stage-named root trace instead of creating
  unattributed root spans.
- Update `docs/agents/agent-yaml-schema.md` to match the current `AgentDefinition` model: replace `model` with `level`, replace `web` with `web_knowledge`, add missing field docs (`list_epic_children`, `list_threads`, `ask_user`, `inject_agent_md`, `inject_language_conventions`, `max_tokens`), update category listings and tools table, fix `read_ticket` section.
- Fix `coordinator_timeout_seconds` model default drift: changed from 900 to 600 in `_settings_core.py` to match `config/config.example.json` and documentation.
- Fixed typo `rebasin` → `rebasing` in the valid State values list in the chat-skill endpoint docstring.
- Save conversation state on `AgentBudgetError` (budget exhaustion) so
  the implement agent can resume from where it left off instead of
  restarting from scratch. The BLOCKED→READY resume path now loads
  saved conversation state alongside `previous_attempt_summary`.
- Auto-generate board passes dropdown from the pass registry; remove hand-wired routes and buttons for trace_health, langfuse_cleanup, meta, and run_health — all passes now trigger via the generic ``POST /passes/{pass_id}/run`` endpoint.  Passes are grouped by kind (LLM Agents, Runners, Global) in the dropdown.
- **Board UI**: replaced hand-wired "Agents" dropdown with a dynamically-populated "Passes" dropdown driven by the periodic pass registry (`GET /passes` + `POST /passes/{pass_id}/run`). Passes are grouped by kind (LLM Agents / Runners). Adding a new pass to `_PASS_REGISTRY` is now the only wiring needed to make it manually triggerable from the board.
- Sync `STATE_TRACE` in `board-mill.js` with the canonical `STAGE_FOR_STATE` mapping from `states.py`: corrected `ready`→`"implement"`, `implement_complete`→`"merge"`, `rebasing`→`"merge"`, `done`→`"retrospect"`; added missing `draft: "refine"`; removed terminal `closed` (no stage).
- Extract shared standards-awareness prompt block into `agent_definitions/_shared/standards-awareness.yaml` and add `!include` resolution to `yaml_loader.py`. Survey and audit agents now consume the canonical block via `!include` instead of maintaining separate copies.
- Route small mechanical refactors (≤40 lines, no new files) to level-1 review model, reducing review cost for fully-prescribed extraction/move tickets by ~10×.
- Remove deprecated `env_doc_sync` periodic agent (agent definition, implementation module, route, CLI, board UI, config settings, and all test coverage). Env-var documentation consistency is now governed by robotsix-standards policy with audit enforcement.
- Remove the `security_posture` periodic agent entirely: delete the agent definition, source module, tests, runner config, CLI entry, HTTP route, board UI button, settings fields, and all code/docs references. Security posture is being codified in robotsix-standards as an auditable standard.
- New periodic agent `docstring_coverage`: scans Python source modules for public functions, classes, and methods with zero docstring, prioritizes by complexity, and files draft tickets. Includes YAML definition, Python module, presence file, SourceKind entry, settings, periodic-runner registration, CLI/API/board-UI wiring, and test suite.
- Add module-level docstring to `src/robotsix_mill/dev_tooling/__init__.py`.
- Add module-level docstrings to worker submodules (`core.py`, `poll_loops.py`, `periodic_passes.py`), describing each mixin's role in the event-driven consumer assembly.
- Fix SQLite engine leak in Alembic migrations: `alembic/env.py` now disposes its engine after each run, and `init_db` skips redundant `create_all` + Alembic passes when the board is already initialized. Together these eliminate a file-descriptor leak that caused "unable to open database file" errors in CI under test suites with many tests sharing a worker process.
- Fix infinite auto-approval loop: the mechanical draft fast-path now rejects empty/whitespace drafts, preventing tickets with empty descriptions from being auto-approved in a cycle (approve → refine produces empty body → fast-path approves again).
- ci_fix: rebase onto main before scanning CI so stale branches produce a fresh run against current main; include branch HEAD SHA in the consecutive-identical failure fingerprint to prevent the re-block loop on already-resolved upstream failures; clear depends-on after spawning an out-of-scope dependency fix so the operator's resume-blocked is not silently parked by the unmet-dependency gate
- Changed the Pydantic default for `api_host` from `"127.0.0.1"` to `"0.0.0.0"` to match the shipped `config/config.example.json`. Updated `docs/config/configuration.md` accordingly, closing a three-way config-drift gap.
- Fix stale `tester` reference in `docs/agents/agent-yaml-schema.md` — renamed to `run_tests` to match the renamed agent definition.
- Remove 11 backward-compat aliases (`AuditPassResult`, `AgentCheckPassResult`, etc.) from `periodic_runner.py`; all callers now import `PeriodicPassResult` directly.
- Register five missing CLI subcommands (`state-sync`, `env-doc-sync`, `frontend-sync`, `security-posture`, `triage-boilerplate`) in argparse so they are reachable from the command line.
- Deduplicate ``_resolve_repo_config`` by delegating repo-id resolution to
  ``_resolve_repo_id``; collapse three identical ``elif`` arms in
  ``_run_and_print`` into a single ``elif cmd in (...)`` block.
- Change all 14 built-in periodic workflow defaults from daily (86400 s) to weekly (604800 s): `agent_check`, `bc_check`, `completeness_check`, `diagnostic`, `env_doc_sync`, `frontend_sync`, `health`, `meta`, `module_curator`, `repo_description_sync`, `run_health`, `state_sync`, `survey`, `test_gap`. Per-repo overrides via `.robotsix-mill/periodic/<name>.yaml` (`interval:` field) are unchanged — repos that need faster cadence can override back to `1d`.
- Sandbox test timeouts (rc=124) now produce a deterministic ENV-ERROR diagnosis
  instead of invoking the expensive LLM distiller, letting the fix-loop circuit
  breaker fire immediately without burning 30+ requests per cycle.
- Add `MILL_MEMBER_SYNC_PERIODIC` and `MILL_MEMBER_SYNC_INTERVAL_SECONDS` env var rows to the "Env-var-only periodic agents" table in `docs/config/configuration.md`.
- Document `MILL_CONFIG_SYNC_PERIODIC` and `MILL_CONFIG_SYNC_INTERVAL_SECONDS` env vars in the "Env-var-only periodic agents" table (`docs/config/configuration.md`).
- docs: add `stale_branch_cleanup` to footnote ² exception list in `docs/config/configuration.md` so that its 86400 s (1 day) default is documented, matching the Pydantic model default.
- Docs: add `langfuse_cleanup` to the footnote ² list of agents that default to 86400 s (1 day) interval in `docs/config/configuration.md`.
- Updated the periodic-agent generic interval default in `docs/config/configuration.md` from `86400` (1 day) to `604800` (7 days), matching the actual model defaults for the majority of periodic agents. Added a footnote listing the agents that default to `86400` (1 day) or `3600` (1 hour).
- Document `implement_pass_timeout` / `MILL_IMPLEMENT_PASS_TIMEOUT` in the config reference table (section 2, Request limits).
- Document `sandbox_op_timeout` / `MILL_SANDBOX_OP_TIMEOUT` in the configuration reference (section 9, Sandbox).
- Added the ``diagnostic`` periodic pass to ``_SCHEDULE_ONLY_RUNNERS`` so repos with a ``diagnostic.yaml`` presence file have it scheduled (previously it was silently skipped). Extended ``scripts/check_builtin_kinds.py`` with invariant 5 to catch future ``schedule_only`` entries that are missing scheduler wiring.
- Document `ci_debt_recheck` periodic agent in `docs/config/configuration.md`: add to periodic agent list and document `MILL_CI_DEBT_RECHECK_PERIODIC` (default `true`) and `MILL_CI_DEBT_RECHECK_INTERVAL_SECONDS` (default `3600`) env vars
- Docs: added `roadmap_sync`, `frontend_sync`, and `pin_bump` to the periodic agent list and env-var reference table in `docs/config/configuration.md`.
- Document `docstring_coverage` and `module_size` periodic agents in `docs/config/configuration.md` — add them to the periodic agent list and add dedicated subsections with env-var tables.
- Add `repo-description-sync` CLI subcommand, wiring the already-registered periodic pass into the CLI `_RUNNERS` dict, add_parser block, and `_resolve_repo_config` branch.
- Added `changelog-autofill` CLI subcommand, wiring the existing schedule_only runner for manual invocation.
- Add missing `.robotsix-mill/periodic/roadmap_sync.yaml` presence file so the periodic scheduler discovers and runs the `roadmap_sync` workflow.
