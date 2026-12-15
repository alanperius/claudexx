# Platform support

The table describes the beta.5 Linux candidate and its CI scope. A package
check validates the catalogs and ZIP on its runner. It does not run either
agent or exercise Windows session handling.

| Platform | Status | CI scope |
| --- | --- | --- |
| macOS Apple Silicon | Tested with both official CLIs and simulated providers | POSIX regressions, package |
| macOS Intel | Not yet verified end to end | POSIX regressions, package |
| Ubuntu 22.04 x64 | Partially tested (synthetic POSIX regression) | POSIX regressions, package |
| Linux x64 on the Ubuntu 24.04 runner | Tested with both official CLIs and simulated providers in a Debian container | POSIX regressions, package, native integration |
| Linux ARM64 | Tested with both official CLIs and simulated providers in a virtualized Debian container | Ubuntu 24.04 ARM64 POSIX regressions and package |
| Windows Server 2022 and 2025 x64 | Runtime unsupported | Package in PowerShell, plus Git Bash on 2025 |
| Windows 11 ARM64 | Runtime unsupported | Package in PowerShell |
| Windows 11 x64 desktop and WSL2 Ubuntu | Not yet verified | No end-to-end job |

Pull requests run the Intel macOS and Ubuntu 24.04 x64 synthetic suites,
relative-link and package checks, and a redacted secret scan. Pushes to
`main` and manual workflow runs also cover Apple Silicon and the rest of
the matrix. The workflow accepts an optional
synthetic benchmark on manual runs. Visit the
[Actions tab](https://github.com/alanperius/claudexx/actions/workflows/tests.yml)
for executed jobs and their results. CI uses standard GitHub-hosted runners
and fixture data. The macOS pasteboard tests are reported as skipped on Linux
because they exercise the macOS clipboard interface.

Linux native integration runs the official binaries with loopback providers in a Debian container on the Ubuntu runner. A Linux container does not establish WSL2 behavior. A Windows Server runner
does not cover Windows 11 desktop or interactive-session behavior. The
[development validation log](development-validation.md) records provider and
platform evidence for releases.
