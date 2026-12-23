param([Parameter(Mandatory)][ValidateSet('x64', 'arm64')][string] $Architecture)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -cne 'true' -or
    $env:GITHUB_REPOSITORY -cne 'alanperius/claudexx' -or
    $env:GITHUB_REPOSITORY_ID -cne '1496798655' -or
    $env:GITHUB_EVENT_NAME -cne 'push' -or
    $env:GITHUB_REF -cne 'refs/heads/ci/hotfix-two-tabs-native' -or
    $env:CLAUDEXX_RUNNER_ENVIRONMENT -cne 'github-hosted' -or
    $env:RUNNER_OS -cne 'Windows' -or $env:RUNNER_ARCH -ine $Architecture) {
  throw 'The test requires its pinned GitHub-hosted Windows runner.'
}

$product = 'a2634794f3e361bfc0973a432f179893b825a814'
$productTree = 'ff95fcbcc5bb35365590b283944d9b185a2260b8'
$parent = & git show -s --format=%P HEAD
if ($LASTEXITCODE -ne 0 -or $parent -cne 'f112b525d2ad84ce8eb98df5fc518372e60d8daf') { throw 'Unexpected previous diagnostic.' }
$parent = & git show -s --format=%P $parent
if ($LASTEXITCODE -ne 0 -or $parent -cne '4f052a2a1ddba6fe083c188f9f3843d04170e561') { throw 'Unexpected first diagnostic.' }
$parent = & git show -s --format=%P $parent
if ($LASTEXITCODE -ne 0 -or $parent -cne $product) { throw 'Unexpected diagnostic parent.' }
$baseCommit = & git show -s --format=%P $product
if ($LASTEXITCODE -ne 0 -or $baseCommit -cne 'f73d490271fa5deb14b08b9bb70353b8031b1364') { throw 'Unexpected product parent.' }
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
      '123fcf3a6e3e158391e9edc823672d3149b1f885b2fa5ebe80d1bd7b6976a851') {
    throw 'The Windows candidate ZIP did not match the reviewed contents.'
  }
  Write-Output 'Exact candidate Windows candidate ZIP verified.'
} finally {
  foreach ($key in $saved.Keys) { [Environment]::SetEnvironmentVariable($key, $saved[$key]) }
}
$fixtureTar = Join-Path $lab 'fixture.tar'
$files = @( 'native_console_fixture', 'native_fixture_providers', 'windows_backend_trace', 'windows_conpty',
            'windows_native_console', 'windows_native_preflight', 'windows_native_roundtrip',
            'windows_standard_token', 'windows_temporary_account' ) | ForEach-Object { "tests/$_.py" }
& git -c core.autocrlf=false -c core.eol=lf archive --format=tar --output=$fixtureTar $fixture -- @files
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
function Protect-Observation([string] $relative, [int] $count, [string] $before, [string] $after, [string] $header) {
  $file = Join-Path $env:GITHUB_WORKSPACE $relative
  if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant() -cne $before) {
    throw 'Unexpected observer source.'
  }
  $s = [IO.File]::ReadAllText($file)
  $needle = 'json.loads(binding.read_bytes())'
  if ([regex]::Matches($s, [regex]::Escape($needle)).Count -ne $count) { throw 'Unexpected binding reads.' }
  $s = $s.Replace($needle, 'observe_binding(binding)')
  $s = $header.Replace("`r`n", "`n") + "`n`n" + $s
  [IO.File]::WriteAllText($file, $s, [Text.UTF8Encoding]::new($false))
  if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant() -cne $after) {
    throw 'Unexpected observer output.'
  }
}
Protect-Observation 'tests/native_console_fixture.py' 8 'e8252bebfa2cffedfaf63f6e28054eb2af73584c071d783ee8e9ce3d564900f3' '17939973c08e6afd53097d0afb01173459c4b3415b1f45c7dd565676133b3e9d' @'
# Read under the same advisory lock as the publisher. Reading a Windows
# file without FILE_SHARE_DELETE can itself block atomic replacement.
def observe_binding(binding):
    from codexp_cli.windows_files import locked_file
    lock = binding.parent / "lock"
    assert lock.is_file() and not lock.is_symlink()
    with locked_file(lock, shared=True, wait=4):
        return json.loads(binding.read_bytes())
'@
Protect-Observation 'tests/windows_native_roundtrip.py' 7 '1996ec059cf9ecf310c7f8b564890d1d7228a237c3b64f93319db0b115e769d1' '46f9ac82d436b793c02dd8fee260aff220ec8eb1b50932e6856780b3dfc36e97' @'
from native_console_fixture import observe_binding
'@
Replace-FixtureValue 'tests/windows_temporary_account.py' "refs/heads/$fixtureBranch" 'refs/heads/ci/hotfix-two-tabs-native'
Replace-FixtureValue 'tests/windows_native_preflight.py' 'codex_version, claude_version = "0.177.4", "2.1.347"' `
  'codex_version, claude_version = "0.178.0", "2.1.347"'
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
& python -B tests/windows_temporary_account.py --codex $codex[0].FullName --claude $claude --rounds 10
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
