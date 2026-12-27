# Platform support

## 1.1.0

See the [integration checks](https://github.com/alanperius/claudexx/pull/21/checks) and [release commit runs](https://github.com/alanperius/claudexx/actions?query=branch%3Amain). Apple Silicon and Linux x64 exercise native clients with simulated providers. macOS Intel exercises the POSIX suite. Windows x64 and ARM64 run package and runtime checks. Linux ARM64 POSIX tests and WSL2 regression coverage are distinct from native end-to-end qualification. Use the version-specific results below for earlier native tests.

The [reliability study](reliability.md) covers an earlier 1.1.0 candidate, including a local catalogue upgrade and rollback with Claude Code 2.1.358 and Codex CLI 0.179.0. Its authenticated results do not evaluate the final preference display change.

## 1.1.0-beta.2 pre-release

The [two-tab release run](https://github.com/alanperius/claudexx/actions/runs/51864332481) used the exact release commit on macOS 26.7.3 ARM64 with native CLIs and a simulated provider. Checks on the [reviewed tree](https://github.com/alanperius/claudexx/pull/23) also covered Linux x64 native loopback, macOS Intel POSIX and Windows NTFS and command handling on x64 and ARM64. WSL2 and Linux ARM64 were not requalified for this release.

The [beta.2 benchmark](real-context.md) uses synthetic histories on Apple Silicon. See each PR for the tested commit and the separate platform jobs. An offline context score cannot establish native platform support.

[Beta.1 validation](context-validation.md) separates local tests, native clients with a simulated provider and CI. The earlier releases below describe the exact packages tested. The 1.0.1 two-tab flow remains required on Apple Silicon.

## Claudexx 1.0

Use matching versions in both clients. Close the affected tabs after active
turns finish before an update or rollback. The [release candidate checks](development-validation.md#version-100-rc1)
record the earlier test setup.

| Platform | Setup | Server used in the 1.0.0 release candidate checks |
| --- | --- | --- |
| macOS on Apple Silicon | [Use two tabs](install.md#two-tabs-on-apple-silicon). Paste the line from Claude into the other tab. | The RC used a foreground server due to a test environment restriction. |
| Linux x64 | Use the [Linux installation](install.md#macos-linux-and-wsl2-installation). | Managed server on Ubuntu 22.04. |
| Windows x64 | Use [PowerShell and a local catalog](install.md#native-windows-powershell-installation). Keep both agent homes and bridge state on local NTFS. | Foreground server on Windows Server 2025. The separate [physical Windows 11 check](development-validation.md#phase-4-stabilization) used a managed server before version numbering changed. |

For a [foreground connection on Windows](troubleshooting.md#windows-native-codex-cannot-attach-to-its-local-daemon),
use the Windows instructions. In [WSL2](install.md#native-windows-and-wsl2),
install both Linux clients inside the guest and keep private state on guest
ext4. Additional checks cover Linux ARM64, Windows ARM64 and WSL2. The [1.0.1 Mac checks](development-validation.md#version-101-two-tab-checks)
covered the two-tab workflow with the official clients on both Apple
Silicon and Intel, including a cold start and recovery after interruption.

## Published beta.6 results

The table records earlier tests with the published beta.6 package.
Package checks validate the catalogs and ZIP. Native integration runs
exercise agent sessions separately.

| Platform | Status | Validation scope |
| --- | --- | --- |
| macOS Apple Silicon | Tested with both official CLIs and simulated providers | POSIX regressions, package, and native paired transfers through ordinary resume on the managed daemon in hosted macOS 26 |
| macOS 15 Intel | Tested with both official CLIs, simulated providers and clipboard shim | POSIX regressions, package, and native paired transfers through ordinary resume on the managed daemon |
| Ubuntu 22.04 x64 | Tested with both official CLIs and simulated providers in an Ubuntu container | POSIX regressions, package, and ten native paired transfers through ordinary resume on the managed daemon |
| Ubuntu 24.04 x64 | Tested with both official CLIs and simulated providers in an Ubuntu container | POSIX regressions, package, and ten native paired transfers through ordinary resume on the managed daemon |
| Ubuntu 24.04 ARM64 | Tested with both official CLIs and simulated providers in an Ubuntu container | POSIX regressions, package, and ten native paired transfers through ordinary resume on the managed daemon |
| Windows Server 2022 and 2025 x64 | Experimental | NTFS archive and command fixtures on both versions. Server 2025 passed ten bidirectional cycles, closed-tab resume, retry, acknowledgement and plugin reinstall with the official CLIs, a foreground App Server and simulated providers. Managed daemon startup remains unverified. |
| Windows 11 ARM64 (hosted) | Experimental | Native ARM64 NTFS and command regressions, package, and ten paired cycles with the official ARM64 CLIs, a foreground App Server and simulated providers. Managed daemon startup remains unverified. |
| Windows 11 x64 desktop | Experimental | A normal terminal on build 26100 ran ten native Push/Pull cycles through the managed App Server with simulated providers. The fixture also verified resume, explicit retry, reinstall and shutdown. |
| WSL2 Ubuntu 24.04 x64 | Tested with both official Linux CLIs and simulated providers | Ten bidirectional cycles using ordinary resume on managed Codex, plus beta.4 rollback and managed daemon shutdown, passed on guest ext4. Two more cycles passed with a Windows-mounted project and private state on guest ext4. The bridge rejects Windows-backed private storage in WSL. Mixed Windows/WSL profiles remain unverified. |

Pull requests run the Intel macOS and Ubuntu 24.04 x64 synthetic suites,
relative-link and package checks, and a redacted secret scan. A separate
[Apple Silicon workflow](../.github/workflows/two-tabs-macos.yml) checks a
clean two-tab transfer, clipboard contents, Push, Pull and recovery on pull
requests and pushes to `main`. See the [release criteria](development-validation.md#two-tab-release-check).
Pushes to `main` and manual Tests runs cover the full POSIX and Windows
matrix. Tests also accepts an optional synthetic benchmark on manual runs. Visit the
[Actions tab](https://github.com/alanperius/claudexx/actions/workflows/tests.yml)
for executed jobs and their results. CI uses standard GitHub-hosted runners
and fixture data. The macOS pasteboard tests are reported as skipped on Linux
because they exercise the macOS clipboard interface.

Linux native integration runs the official binaries with loopback providers
in disposable Ubuntu and Debian containers on matching hosted CPU
architectures. WSL2 results come from a separate guest boot on a Windows
runner. The Windows native-agent evidence covers disposable standard-user
accounts, hosted terminal fixtures and a separate run in an ordinary
[Windows 11 x64 desktop terminal](development-validation.md#windows-11-x64-desktop).
The [development validation log](development-validation.md) records the
tested CLI versions and environments.


## Python runtime

The bridge requires Python 3.10 or later. Choose a Python release that still
receives updates when setting up a new installation. Python 3.10 reached
end-of-life in October 2026. [Python release status](https://devguide.python.org/versions/).

| Environment | Python versions | Evidence |
| --- | --- | --- |
| Ubuntu 24.04 x64 | 3.10.22, 3.11.18, 3.15.3 | Synthetic regression, pseudo-terminal and committed package checks |
| macOS Apple Silicon | 3.14.6 | Synthetic regression, pseudo-terminal and committed package checks on a physical Mac |
| Windows Server 2025 x64 and hosted Windows 11 ARM64 | 3.15.3 | Native NTFS and command checks, plus committed package checks |

These runs used the same development runtime for the interpreter comparison.
The [hosted results](https://github.com/alanperius/claudexx/actions/runs/49716655151)
record the exact versions and fixtures.
