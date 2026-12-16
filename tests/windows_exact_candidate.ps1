param([Parameter(Mandatory)][ValidateSet('x64', 'arm64')][string] $Architecture)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -cne 'true' -or
    $env:GITHUB_REPOSITORY -cne 'alanperius/claudexx' -or
    $env:GITHUB_REPOSITORY_ID -cne '1496798655' -or
    $env:GITHUB_EVENT_NAME -cne 'push' -or
    $env:GITHUB_REF -cne 'refs/heads/ci/windows-codex-178' -or
    $env:CLAUDEXX_RUNNER_ENVIRONMENT -cne 'github-hosted' -or
    $env:RUNNER_OS -cne 'Windows' -or $env:RUNNER_ARCH -ine $Architecture) {
  throw 'The test requires its pinned GitHub-hosted Windows runner.'
}

$product = '339056d95409b9cc5b45125be5dcf6890c9bc865'
$productTree = '9717e47c49738ba2f5e047b989e1f528b725057b'
$marketplaceBranch = 'release/beta6-candidate'
$repository = 'https://github.com/alanperius/claudexx.git'
if ($Architecture -ceq 'x64') {
  $fixture = '5d143fc858cdc5a9158f22538e23641b1e59abce'
  $fixtureTree = 'c49cf19e28a23af4a87b8b16de204637f480789a'
  $fixtureBranch = 'feature/beta6-windows'
  $codexTarget = 'x86_64-pc-windows-msvc'
  $codexSha = 'b46485bda8f31d2368e59f6afab21dacc0497b2324c72c64ed36e3cbc017ba64'
  $claudeSha = 'b5a0a64845ce97f00069a31c10278ac5eb66dab56f186e53cd33a12ff66ea7d6'
} else {
  $fixture = '41f05bbc53028e51657b9ed40a8f794843a25040'
  $fixtureTree = '5bd0e54d12d5b6a4142684e3bbf09e2d28ee4943'
  $fixtureBranch = 'ci/windows-arm64-runtime'
  $codexTarget = 'aarch64-pc-windows-msvc'
  $codexSha = '278d697205e3da28496d9178b88522d2bb098b8b7035124eb30f65f17c5a3600'
  $claudeSha = '82d18669e7130355f70e15b31f399a94f9c41aa1822874bedfed7ae078a4c07b'
}
$trees = @{}
$trees[$product] = $productTree
$trees[$fixture] = $fixtureTree
foreach ($commit in $trees.Keys) {
  $actual = & git rev-parse "$commit^{tree}"
  if ($LASTEXITCODE -ne 0 -or $actual -cne $trees[$commit]) {
    throw 'The requested product or reused fixture tree did not match its pin.'
  }
}
& git diff --quiet $product -- .agents .claude-plugin plugins/claudexx
if ($LASTEXITCODE -ne 0) { throw 'The test checkout package differs from the exact candidate.' }

function Confirm-PublicBranch {
  $env:GIT_CONFIG_NOSYSTEM = '1'
  $env:GIT_CONFIG_GLOBAL = 'NUL'
  $env:GIT_TERMINAL_PROMPT = '0'
  $env:GCM_INTERACTIVE = 'Never'
  $env:GIT_ALLOW_PROTOCOL = 'https'
  $ref = & git -c credential.helper= ls-remote --heads $repository "refs/heads/$marketplaceBranch"
  if ($LASTEXITCODE -ne 0 -or ($ref -split "`t")[0] -cne $product) {
    throw 'The public marketplace branch no longer points at the tested commit.'
  }
}
Confirm-PublicBranch

$lab = Join-Path $env:RUNNER_TEMP 'claudexx-windows-native'
New-Item -ItemType Directory -Path $lab | Out-Null
New-Item -ItemType Directory -Path (Join-Path $lab 'codex') | Out-Null
$fixtureTar = Join-Path $lab 'fixture.tar'
$files = @( 'native_console_fixture', 'native_fixture_providers', 'windows_backend_trace', 'windows_conpty',
            'windows_native_console', 'windows_native_preflight', 'windows_native_roundtrip',
            'windows_standard_token', 'windows_temporary_account' ) | ForEach-Object { "tests/$_.py" }
& git archive --format=tar --output=$fixtureTar $fixture -- @files
if ($LASTEXITCODE -ne 0) { throw 'Could not export the pinned disposable fixtures.' }
& tar.exe -xf $fixtureTar
if ($LASTEXITCODE -ne 0) { throw 'Could not extract the pinned disposable fixtures.' }

function Replace-FixtureValue([string] $relative, [string] $old, [string] $new) {
  $file = Join-Path $env:GITHUB_WORKSPACE $relative
  $source = [IO.File]::ReadAllText($file)
  if ([regex]::Matches($source, [regex]::Escape($old)).Count -ne 1) {
    throw 'The pinned fixture did not contain exactly one known configuration value.'
  }
  [IO.File]::WriteAllText($file, $source.Replace($old, $new))
}
Replace-FixtureValue 'tests/windows_temporary_account.py' "refs/heads/$fixtureBranch" 'refs/heads/ci/windows-codex-178'
Replace-FixtureValue 'tests/windows_native_preflight.py' 'codex_version, claude_version = "0.177.4", "2.1.347"' `
  'codex_version, claude_version = "0.178.0", "2.1.347"'
if ($Architecture -ceq 'x64') {
  Replace-FixtureValue 'tests/windows_native_preflight.py' 'branch = "ci-beta6-https-fixture"' ('branch = "' + $marketplaceBranch + '"')
  $previous = '416739089a59192cfbdefa15df21fa6af5a26736'
  $tree = & git rev-parse "$previous^{tree}"
  if ($LASTEXITCODE -ne 0 -or $tree -cne '74bfa5fe29219c07f28dc0b5616efd5afb5f39f9') {
    throw 'The previous Windows development snapshot did not match its pin.'
  }
  $previousTar = Join-Path $lab 'previous-package.tar'
  & git archive --format=tar --output=$previousTar $previous -- plugins/claudexx
  if ($LASTEXITCODE -ne 0) { throw 'Could not export the previous Windows package fixture.' }
  $previousDirectory = Join-Path $env:GITHUB_WORKSPACE 'windows-previous-package'
  New-Item -ItemType Directory -Path $previousDirectory | Out-Null
  & tar.exe -xf $previousTar -C $previousDirectory
  if ($LASTEXITCODE -ne 0) { throw 'Could not extract the previous Windows package fixture.' }
  & python -B tests/windows_exact_version_cycle.py
  if ($LASTEXITCODE -ne 0) { throw 'Could not configure the versioned Windows rollback fixture.' }
}

function Get-VerifiedFile($url, $out, $expected) {
  & curl.exe --fail --silent --show-error --location --retry 2 --max-time 120 $url --output $out
  if ($LASTEXITCODE -ne 0) { throw 'Official download failed.' }
  if ((Get-FileHash -Algorithm SHA256 $out).Hash.ToLowerInvariant() -cne $expected) {
    throw 'The official input checksum did not match.'
  }
}
$archive = Join-Path $lab 'codex.tar.gz'
Get-VerifiedFile "https://github.com/openai/codex/releases/download/rust-v0.178.0/codex-package-$codexTarget.tar.gz" $archive $codexSha
& tar.exe -xzf $archive -C (Join-Path $lab 'codex')
if ($LASTEXITCODE -ne 0) { throw 'Could not extract the official Codex archive.' }
$claude = Join-Path $lab 'claude.exe'
Get-VerifiedFile "https://downloads.claude.ai/claude-code-releases/2.1.347/win32-$Architecture/claude.exe" $claude $claudeSha
Get-VerifiedFile 'https://files.pythonhosted.org/packages/59/d0/bb522283b90853afbf506cd5b71c650cf708829914efd0003d615cf426cd/pyte-0.8.2-py3-none-any.whl' `
  (Join-Path $lab 'pyte.whl') '85db42a35798a5aafa96ac4d8da78b090b2c933248819157fc0e6f78876a0135'
Get-VerifiedFile 'https://files.pythonhosted.org/packages/fd/84/fd2ba7aafacbad3c4201d395674fc6348826569da3c0937e75505ead3528/wcwidth-0.2.13-py2.py3-none-any.whl' `
  (Join-Path $lab 'wcwidth.whl') '3da69048e4540d84af32131829ff948f1e022c1c6bdb8d6102117aac784f6859'
$codex = @(Get-ChildItem (Join-Path $lab 'codex') -Filter codex.exe -File -Recurse)
if ($codex.Length -ne 1) { throw 'Expected one official Codex launcher.' }
$pe = @'
import sys
import sysconfig
from pathlib import Path

architecture, *binaries = sys.argv[1:]
python_platform, machine = {"x64": ("win-amd64", 0x8664), "arm64": ("win-arm64", 0xaa64)}[architecture]
assert sysconfig.get_platform() == python_platform
for name in binaries:
    with Path(name).open("rb") as binary:
        assert binary.read(2) == b"MZ"
        binary.seek(0x3c)
        offset = int.from_bytes(binary.read(4), "little")
        binary.seek(offset)
        assert binary.read(4) == b"PE\0\0"
        assert int.from_bytes(binary.read(2), "little") == machine
print(f"Native {architecture} confirmed for Python, Claude Code and Codex CLI.")
'@
$pe | python -B - $Architecture $codex[0].FullName $claude
if ($LASTEXITCODE -ne 0) { throw 'The native executable architecture check failed.' }
$env:PYTHONPATH = 'plugins/claudexx'
& python -B tests/windows_temporary_account.py --codex $codex[0].FullName --claude $claude --rounds 10
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Confirm-PublicBranch
