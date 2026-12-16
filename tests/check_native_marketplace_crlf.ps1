param([Parameter(Mandatory)][ValidateSet('x64', 'arm64')][string] $Architecture)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -cne 'true' -or
    $env:GITHUB_REPOSITORY -cne 'alanperius/claudexx' -or
    $env:GITHUB_REPOSITORY_ID -cne '1496798655' -or
    $env:GITHUB_EVENT_NAME -cne 'push' -or
    $env:GITHUB_REF -cne 'refs/heads/ci/windows-marketplace-qualification' -or
    $env:CLAUDEXX_RUNNER_ENVIRONMENT -cne 'github-hosted' -or
    $env:RUNNER_OS -cne 'Windows' -or $env:RUNNER_ARCH -ine $Architecture) {
  throw 'The test requires its pinned GitHub-hosted Windows runner.'
}
$product = 'a3d9fe8e2dea185923d3a63a4228ec94f4661d3b'
if ((& git rev-parse "$product^{tree}") -cne '7414d37873271d3e5d25125d618ec1f6224ebd54') {
  throw 'The exact candidate tree did not match its pin.'
}
& git diff --exit-code $product HEAD -- .gitattributes .agents .claude-plugin plugins/claudexx
if ($LASTEXITCODE -ne 0) { throw 'The public branch package differs from the verified candidate.' }
if ((& git rev-parse HEAD) -cne $env:GITHUB_SHA) { throw 'Unexpected diagnostic head.' }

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
& git fetch --no-tags https://github.com/alanperius/claudexx.git "refs/heads/$fixtureBranch"
if ($LASTEXITCODE -ne 0) { throw 'Could not load the reviewed fixture objects.' }
if ((& git rev-parse "$fixture^{tree}") -cne $fixtureTree) { throw 'Expected the reviewed fixture tree.' }

$lab = Join-Path $env:RUNNER_TEMP 'claudexx-native-marketplace'
New-Item -ItemType Directory -Path $lab | Out-Null
New-Item -ItemType Directory -Path (Join-Path $lab 'codex') | Out-Null
$fixtureTar = Join-Path $lab 'fixture.tar'
& git -c core.autocrlf=false -c core.eol=lf archive --format=tar --output=$fixtureTar $fixture -- tests/windows_standard_token.py tests/windows_temporary_account.py
if ($LASTEXITCODE -ne 0) { throw 'Could not export the pinned disposable-account helpers.' }
& tar.exe -xf $fixtureTar
if ($LASTEXITCODE -ne 0) { throw 'Could not extract the pinned disposable-account helpers.' }
$launcher = Join-Path $env:GITHUB_WORKSPACE 'tests/windows_temporary_account.py'
$source = [IO.File]::ReadAllText($launcher)
$oldRef = "refs/heads/$fixtureBranch"
if ([regex]::Matches($source, [regex]::Escape($oldRef)).Count -ne 1) {
  throw 'The disposable-account helper branch guard changed unexpectedly.'
}
$source = $source.Replace($oldRef, 'refs/heads/ci/windows-marketplace-qualification')
$pack = '        checkout / "direct-checkout" / ".git" / "objects" / "pack",'
if ([regex]::Matches($source, [regex]::Escape($pack)).Count -ne 1) {
  throw 'The fixture cleanup guard changed unexpectedly.'
}
$source = $source.Replace($pack, $pack + "`n" + '        checkout / "claude" / "plugins" / "marketplaces" / "claudexx-marketplace" / ".git" / "objects" / "pack",')
$source = $source.Replace($pack, $pack + "`n" + '        root / "market-source-http" / "market-source.git" / "objects" / "pack",')
$source = $source.Replace($pack, $pack + "`n" + '        checkout / "verified local profiles" / "claude" / "plugins" / "marketplaces" / "claudexx-marketplace" / ".git" / "objects" / "pack",')
$source = $source.Replace($pack, $pack + "`n" + '        checkout / "verified local profiles" / "codex" / ".tmp" / "marketplaces" / "claudexx-local" / ".git" / "objects" / "pack",')
$source = $source.Replace($pack, $pack + "`n" + '        checkout / "documented install profiles" / "claude" / "plugins" / "marketplaces" / "claudexx-marketplace" / ".git" / "objects" / "pack",')
$source = $source.Replace($pack, $pack + "`n" + '        checkout / "scoped newline profiles" / "claude" / "plugins" / "marketplaces" / "claudexx-marketplace" / ".git" / "objects" / "pack",')
$source = $source.Replace($pack, $pack + "`n" + '        checkout / "scoped newline profiles" / "codex" / ".tmp" / "marketplaces" / "claudexx-local" / ".git" / "objects" / "pack",')
[IO.File]::WriteAllText($launcher, $source)

function Get-VerifiedFile($url, $out, $expected) {
  & curl.exe --disable --fail --silent --show-error --location --retry 2 --max-time 120 $url --output $out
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
& python -B tools/check_distribution.py --committed
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$package = Join-Path $lab 'candidate.zip'
& python -B tools/build_plugin.py $package
if ($LASTEXITCODE -ne 0 -or (Get-FileHash -LiteralPath $package -Algorithm SHA256).Hash.ToLowerInvariant() -cne
    '18fe885ddfec28c526f084ab3a4bbbac7cdfd0f1c88b6e983dd0410bb0a95a59') {
  throw 'The candidate ZIP does not match the reviewed contents.'
}
Write-Output 'Exact marketplace candidate ZIP verified.'
& python -B tests/check_native_marketplace_crlf.py --codex $codex[0].FullName --claude $claude --revision $env:GITHUB_SHA
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& python -B tests/check_native_marketplace_crlf.py --codex $codex[0].FullName --claude $claude --revision $env:GITHUB_SHA --offline-default
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
