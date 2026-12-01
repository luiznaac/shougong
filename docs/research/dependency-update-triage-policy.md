---
title: Dependency-update triage — community best practice and a risk-tier policy for shougong
source: GitHub Dependabot/Renovate official docs, GitHub merge-queue docs, and community practitioner write-ups (HN, dev.to, Stack Overflow, vendor blogs) — see Community sources
date: 2026-12-01
status: research
---

# Dependency-update triage — community best practice and a risk-tier policy for shougong

## Question

How should shougong triage and merge its open dependency-update PRs? Which bumps are safe to
merge on green CI alone, and which need the full acceptance stack (or a migration)? This note backs
the risk-tier policy the `dependency-update-triage` run applies to this repo's tail.

## Summary

The ecosystem converged on a **metadata-driven, risk-tiered** policy: classify each bump by
`update-type` (major vs minor/patch), `dependency-type` (direct/indirect, production/development)
and **what the diff touches** (app source vs CI config vs Docker base image vs lockfile), then route
each tier to a different gate. Green CI is necessary but provably insufficient for runtime/UI
changes; it is sufficient for the low tiers. The repo's own Dependabot auto-merge policy
(`tools/dependabot/decide-auto-merge.mjs`) already encodes the low tiers.

## Risk tiers (what the community gates each with)

| Tier | Examples | Gate |
|---|---|---|
| Dev/patch/minor, build-only | dev-dependency groups, lockfile maintenance, digest pins | Merge on green required CI (the repo already auto-merges this class) |
| CI-config only | `actions/*` version bumps in `.github/workflows` | Green CI + one-line diff review; the new action code only truly runs post-merge on `master`, so treat a major action swap as higher-risk |
| Docker base image / compose tag | `node`/`python` base image tag, `mysql` compose tag | Build must pass; a **major** base-image or DB-engine bump needs a runtime smoke (or full acceptance for a DB engine), not just build |
| App runtime / UI deps | frontend `vite`/`react`/`typescript`, backend `fastapi`/`sqlalchemy`/`pydantic` | Green CI **and** end-to-end acceptance over the flows the dep reaches |
| Major that breaks CI | `typescript` 5→7, `vite` 6→8 + `plugin-react` 4→6 | Do not force: hold/pin with a reason, or do a dedicated human migration PR; take majors in sequence and read changelogs; a coupled major (peer-dep locked) lands as one combined migration |

## Findings (each with its owning source)

1. **Auto-merge consensus: patch (prod+dev) and minor-dev on green CI; minor-prod after a look; majors to a human.** The repo's `decide-auto-merge.mjs` matches this (patch/minor/dev merge on green required checks; major/security/unknown hold). ([Renovate automerge](https://docs.renovatebot.com/key-concepts/automerge/), [Tyler Dukes policy matrix](https://tydukes.github.io/coding-style-guide/05_ci_cd/dependency_update_policies/), [Will Larson](https://lethain.com/dependabot-auto-merge/))
2. **Base images, CI-action tags and docker tags are their own tier — build-only green is accepted for digest/patch, not for a new major/distro or an action-code swap in a privileged workflow.** Some teams never auto-merge `docker`/`github-actions` at any size because action code runs with the workflow token and a base image moves the whole runtime. ([Safeguard Security](https://safeguard.sh/resources/blog/should-a-bot-update-your-container-base-image), [Renovate Docker docs](https://docs.renovatebot.com/docker/), [GitHub: optimizing PR creation](https://docs.github.com/en/code-security/tutorials/secure-your-dependencies/optimizing-pr-creation-version-updates))
3. **A red major is not forced.** Hold/pin with a reason and a revisit date, or open a dedicated migration branch; sequence majors 1→2→3→4 and read each changelog; a coupled major (peer-dep locked) is one combined upgrade, not two. ([Renovate upgrade best practices](https://docs.renovatebot.com/upgrade-best-practices/), [Patchlit: dependabot PR failing CI](https://patchlit.dev/blog/dependabot-pr-failing-ci), [Anki dependabot guidance](https://docs.ankiweb.net/developers/dependabot))
4. **Green group → merge; red group → exclude the culprit or ungroup, never merge the batch.** GitHub's own troubleshooting says split the offender with `exclude-patterns` or drop the group. ([GitHub: dependabot-errors](https://docs.github.com/en/code-security/reference/supply-chain-security/troubleshoot-dependabot/dependabot-errors), [Renovate noise-reduction](https://docs.renovatebot.com/noise-reduction/))
5. **The main giant-group complaint is un-bisectable, un-revertable diffs.** A real PR batching "TypeScript 5.6→7.0, Vite 6→8" plus 17 crates "cannot be split, bisected, or reverted per dependency"; the fix is `update-types: [minor, patch]` on the group so majors open individually. ([Renovate Discussion #13959](https://github.com/renovatebot/renovate/discussions/13959), [typescript-eslint #9372](https://github.com/typescript-eslint/typescript-eslint/issues/9372), [`lockbisect`](https://github.com/BenMalaga/lockbisect))
6. **Merge queue + dependency dashboard are the batching layer.** The queue re-runs required checks on the combined queue; the dashboard gates majors behind approval; `minimumReleaseAge` is the supply-chain cooldown. This repo's Dependabot `cooldown` already applies `default-days: 3`, `semver-major-days: 14`. ([GitHub merge queue](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue), [Renovate automerge](https://docs.renovatebot.com/key-concepts/automerge/))
7. **Green CI is provably insufficient for runtime/UI majors.** A React bump passed typecheck/lint/build/deploy and shipped a blank page because `react` and `react-dom` diverged; an interview study found 14.6% of patch and 37.9% of minor upgrades carried an API break. ([qa.tech](https://qa.tech/blog/dependabot-auto-merge), [dev.to: "Dependabot said green"](https://dev.to/maheswarsah00/dependabot-said-green-the-app-was-blank-so-i-made-kane-cli-check-before-it-merges-1e0a), [HN 32436316](https://news.ycombinator.com/item?id=32436316))

## Application to shougong's current tail

- **Green minor/patch/dev bundles** (`#96`, `#194`, `#258`, `#259`) and **green CI-only action bumps**
  (`#39`, `#40`) — merge on green required CI, the repo's own auto-merge class.
- **Dockerfile/compose base images** — `#48` (python), `#49` (node) are major base-image tags: gate on
  the image build (the `publish` check) plus a runtime smoke; `#69` (mysql 8.4→26.10) is a DB-engine
  major: needs the acceptance stack (migrations against the new engine).
- **Red frontend toolchain majors** — `#97` (vite 8) + `#98` (plugin-react 6) are peer-locked: they
  are one coupled migration, not two merges. `#50` (TypeScript 7) needs the `tsconfig` `baseUrl`
  removal plus whatever else TS 7 breaks. Treat all three as a dedicated frontend-toolchain
  migration (combined branch), not as force-merges.

## Community sources

- Will Larson, *lethain.com*, 2025-12-18 — https://lethain.com/dependabot-auto-merge/
- Tyler Dukes, *DevOps Engineering Style Guide*, n.d. — https://tydukes.github.io/coding-style-guide/05_ci_cd/dependency_update_policies/
- Ajay Kumar, *ajayk.sh*, 2026-11-10 — https://www.ajayk.sh/blog/renovate-auto-merge-setup-guide/
- Dr. Claas Wilke, *Senacor Blog*, 2024-09-25 — https://senacor.blog/how-to-renovate-why-and-how-you-should-use-automated-dependency-updates-in-your-software-projects/
- Safeguard Security Team, *safeguard.sh*, 2026-10-18 — https://safeguard.sh/resources/blog/should-a-bot-update-your-container-base-image
- lfxyz, *Hacker News* item 42734675, 2025-01-17 — https://news.ycombinator.com/item?id=42734675
- NHI Mgmt Group, *nhimg.org*, 2026-10-27 — https://nhimg.org/dependency-update-automation-guide
- Patchlit, *patchlit.dev*, 2026-10-25 — https://patchlit.dev/blog/dependabot-pr-failing-ci
- rarkins, *Renovate Discussion #13959*, 2022-02-02 — https://github.com/renovatebot/renovate/discussions/13959
- bradzacher, *typescript-eslint #9372*, 2024-06-23 — https://github.com/typescript-eslint/typescript-eslint/issues/9372
- BenMalaga, *lockbisect*, n.d. — https://github.com/BenMalaga/lockbisect
- qa.tech, 2026-11-02 — https://qa.tech/blog/dependabot-auto-merge
- Maheswar Sahoo, *dev.to*, 2026-11-25 — https://dev.to/maheswarsah00/dependabot-said-green-the-app-was-blank-so-i-made-kane-cli-check-before-it-merges-1e0a
- dynamite-ready, *Hacker News* item 32436316, 2022-08-12 — https://news.ycombinator.com/item?id=32436316
- stevepike, *Hacker News* item 45997568, 2025-11-20 — https://news.ycombinator.com/item?id=45997568
