param([Parameter(Mandatory)][ValidateSet('x64', 'arm64')][string] $Architecture)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -cne 'true' -or
    $env:GITHUB_REPOSITORY -cne 'alanperius/claudexx' -or
    $env:GITHUB_REPOSITORY_ID -cne '1496798655' -or
    $env:GITHUB_EVENT_NAME -cne 'push' -or
    $env:GITHUB_REF -cne 'refs/heads/ci/stable-win-versions' -or
    $env:CLAUDEXX_RUNNER_ENVIRONMENT -cne 'github-hosted' -or
    $env:RUNNER_OS -cne 'Windows' -or $env:RUNNER_ARCH -ine $Architecture) {
  throw 'The test requires its pinned GitHub-hosted Windows runner.'
}

$product = '5e9147d91c5a25e6fa5f98d6482add51a7486544'
$productTree = 'a9372d0392a7b333ad2217adbcc01803279adb9f'
$parent = & git show -s --format=%P HEAD
if ($LASTEXITCODE -ne 0 -or $parent -cne $product) { throw 'Unexpected diagnostic parent.' }
$baseCommit = & git show -s --format=%P $product
if ($LASTEXITCODE -ne 0 -or $baseCommit -cne '8dd707dd5c10899b248d5f3cb1f651c84d7a3a74') { throw 'Unexpected product parent.' }
if ($Architecture -ceq 'x64') {
  $codexTarget = 'x86_64-pc-windows-msvc'
  $codexSha = 'b46485bda8f31d2368e59f6afab21dacc0497b2324c72c64ed36e3cbc017ba64'
  $claudeSha = 'b5a0a64845ce97f00069a31c10278ac5eb66dab56f186e53cd33a12ff66ea7d6'
} else {
  $codexTarget = 'aarch64-pc-windows-msvc'
  $codexSha = '278d697205e3da28496d9178b88522d2bb098b8b7035124eb30f65f17c5a3600'
  $claudeSha = '82d18669e7130355f70e15b31f399a94f9c41aa1822874bedfed7ae078a4c07b'
}
$fixture = '41f05bbc53028e51657b9ed40a8f794843a25040'
$fixtureTree = '5bd0e54d12d5b6a4142684e3bbf09e2d28ee4943'
$fixtureBranch = 'ci/windows-arm64-runtime'
$env:CLAUDEXX_PINNED_NATIVE_ARCH = $Architecture.ToUpperInvariant()
& git fetch --no-tags https://github.com/alanperius/claudexx.git refs/heads/ci/windows-arm64-runtime
if ($LASTEXITCODE -ne 0) { throw 'Could not load the reviewed diagnostic fixture.' }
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

$lab = Join-Path $env:RUNNER_TEMP 'claudexx-windows-native'
New-Item -ItemType Directory -Path $lab | Out-Null
New-Item -ItemType Directory -Path (Join-Path $lab 'codex') | Out-Null
$unit = Join-Path $lab 'unit'
foreach ($directory in @('home', 'roaming', 'local', 'tmp', 'codex', 'claude', 'bridge')) {
  New-Item -ItemType Directory -Path (Join-Path $unit $directory) -Force | Out-Null
}
$isolated = @{
  HOME=(Join-Path $unit 'home'); USERPROFILE=(Join-Path $unit 'home')
  APPDATA=(Join-Path $unit 'roaming'); LOCALAPPDATA=(Join-Path $unit 'local')
  TEMP=(Join-Path $unit 'tmp'); TMP=(Join-Path $unit 'tmp'); TMPDIR=(Join-Path $unit 'tmp')
  CODEX_HOME=(Join-Path $unit 'codex'); CLAUDE_CONFIG_DIR=(Join-Path $unit 'claude')
  CODEXP_HOME=(Join-Path $unit 'bridge'); PYTHONPATH='plugins/claudexx;tests'
}
$saved = @{}
try {
  foreach ($key in $isolated.Keys) {
    $saved[$key] = [Environment]::GetEnvironmentVariable($key)
    [Environment]::SetEnvironmentVariable($key, $isolated[$key])
  }
  & python -B -m unittest test_daemon_transport.AppServerCleanup windows_archive_probe windows_storage_probe
  if ($LASTEXITCODE -ne 0) { throw 'The Windows transport or archive fixtures did not pass.' }
  $zip = Join-Path $lab 'candidate.zip'
  & python -B tools/build_plugin.py $zip
  if ($LASTEXITCODE -ne 0 -or (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant() -cne
      '6ee40d21c4e66fa4dc20233cdc4e7370f9c5c6191cf8574920823e500b25ecf7') {
    throw 'The Windows candidate ZIP did not match the reviewed contents.'
  }
  $beta = '01ff9d1095d8a84acca463505d1dd94ebc58bdfe'
  $anc = & git rev-parse --verify "${product}~3"
  if ($LASTEXITCODE -ne 0 -or $anc -cne $beta) { throw 'Baseline commit mismatch.' }
  $bt = & git rev-parse --verify "${beta}^{tree}"
  if ($LASTEXITCODE -ne 0 -or $bt -cne 'b6b417a9998f022203793be74be88b46793cc344') { throw 'Baseline tree mismatch.' }
  $inputs = Join-Path $env:GITHUB_WORKSPACE 'tests/version-input'
  $old = Join-Path $inputs 'previous'
  $artifacts = Join-Path $inputs 'input'
  if (Test-Path -LiteralPath $inputs) { throw 'Expected an empty staging location.' }
  New-Item -ItemType Directory -Path $inputs,$old,$artifacts | Out-Null
  $oldTar = Join-Path $lab 'published.tar'
  & git archive --format=tar --output=$oldTar $beta -- .agents .claude-plugin plugins/claudexx tools/build_plugin.py LICENSE
  if ($LASTEXITCODE -ne 0) { throw 'Failed to export baseline.' }
  & tar.exe -xf $oldTar -C $old
  if ($LASTEXITCODE -ne 0) { throw 'Failed to extract baseline.' }
  $betaZip = Join-Path $artifacts 'beta6.zip'
  & python -IB (Join-Path $old 'tools/build_plugin.py') $betaZip
  if ($LASTEXITCODE -ne 0 -or (Get-FileHash -LiteralPath $betaZip -Algorithm SHA256).Hash.ToLowerInvariant() -cne
      '18fe885ddfec28c526f084ab3a4bbbac7cdfd0f1c88b6e983dd0410bb0a95a59') {
    throw 'Baseline ZIP mismatch.'
  }
  Copy-Item -LiteralPath $zip -Destination (Join-Path $artifacts 'rc.zip')
  Write-Output 'Verified release candidate and published beta.6 ZIPs.'
} finally {
  foreach ($key in $saved.Keys) { [Environment]::SetEnvironmentVariable($key, $saved[$key]) }
}
$fixtureTar = Join-Path $lab 'fixture.tar'
$files = @( 'native_console_fixture', 'windows_backend_trace', 'windows_conpty',
            'windows_native_console', 'windows_native_roundtrip',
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
Replace-FixtureValue 'tests/windows_temporary_account.py' "refs/heads/$fixtureBranch" 'refs/heads/ci/stable-win-versions'
Replace-FixtureValue 'tests/windows_temporary_account.py' '"RUNNER_ARCH": "ARM64"' `
  '"RUNNER_ARCH": os.environ["CLAUDEXX_PINNED_NATIVE_ARCH"]'

function Get-VerifiedFile($url, $out, $expected) {
  & curl.exe --disable --fail --silent --show-error --location --proto =https --proto-redir =https --retry 2 --max-time 120 $url --output $out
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
& python -B tests/windows_temporary_account.py --codex $codex[0].FullName --claude $claude --rounds 2
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Output 'Temporary account and profile cleanup completed.'
