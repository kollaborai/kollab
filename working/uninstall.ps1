<#
.SYNOPSIS
Kollab Uninstaller (Windows)

.DESCRIPTION
Stops running Kollab processes and removes every Kollab install it finds: the
desktop app (NSIS installer), uv tool, pipx and pip. Settings, conversations
and API keys stay unless you pass -Purge. It lists everything first and asks
before changing anything. A source checkout (an editable install) is reported
and left alone. Runs in Windows PowerShell 5.1 and PowerShell 7.

  irm https://raw.githubusercontent.com/kollaborai/kollab/main/uninstall.ps1 | iex
  & ([scriptblock]::Create((irm https://raw.githubusercontent.com/kollaborai/kollab/main/uninstall.ps1))) -Purge

.PARAMETER Purge
Also delete %USERPROFILE%\.kollab and .kollab-dev (settings, conversations,
agents), the desktop app's data and the API keys in Credential Manager.

.PARAMETER DryRun
List what would be removed and change nothing.

.PARAMETER Yes
Do not ask before removing.
#>
[CmdletBinding()]
param(
    [switch]$Purge,
    [switch]$DryRun,
    [switch]$Yes
)

# `irm | iex` runs this in the caller's session, where `exit` would close the
# window: the work is a function, and only a script file sets an exit code.
$script:KollabUninstallExit = 0

function Test-Command([string]$Name) {
    [bool](Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue)
}

# A Kollab process, matched on what runs, never on an argument that merely
# mentions kollab: kollab.exe / kollab-desktop.exe, or Python running kollab's
# console script or one of its modules.
function Test-KollabProcess([string]$Name, [string]$CommandLine) {
    if ($Name -match '^kollab(-desktop)?(\.exe)?$') { return $true }
    if ($Name -notmatch '^python') { return $false }
    # The interpreter (quoted or not), its flags, then kollab's script or module.
    $CommandLine -match ('^\s*("[^"]*"|\S+)(\s+-[A-Za-z]+)*\s+(' +
        '("[^"]*[\\/]kollab(\.exe)?"|[^"\s]*[\\/]kollab(\.exe)?)(\s|$)|' +
        '-m\s+kollabor_|-c\s+"?from kollabor_)')
}

function Invoke-KollabUninstall {
    $ErrorActionPreference = 'Continue'
    $userHome = if ($env:USERPROFILE) { $env:USERPROFILE } else { $HOME }
    $onWindows = ($IsWindows -eq $true) -or ($PSVersionTable.PSEdition -eq 'Desktop')
    $steps = New-Object System.Collections.Generic.List[object]
    $notes = New-Object System.Collections.Generic.List[string]

    # --- processes -------------------------------------------------------

    if ($onWindows) {
        $procs = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
            $_.ProcessId -ne $PID -and (Test-KollabProcess $_.Name "$($_.CommandLine)")
        })
        foreach ($p in $procs) {
            $id = $p.ProcessId
            $line = "$($p.CommandLine)"
            if ($line.Length -gt 100) { $line = $line.Substring(0, 100) }
            $steps.Add([pscustomobject]@{
                Text = "stop process ${id}: $line"
                Action = { Stop-Process -Id $id -Force -ErrorAction SilentlyContinue }.GetNewClosure()
            })
        }
    }

    # --- desktop app (per-user NSIS installer) ----------------------------

    $uninstallKeys = @(
        'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall',
        'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall',
        'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall'
    )
    foreach ($key in $uninstallKeys) {
        if (-not (Test-Path $key)) { continue }
        $entries = @(Get-ItemProperty "$key\*" -ErrorAction SilentlyContinue |
            Where-Object { $_.DisplayName -eq 'Kollab' })
        foreach ($entry in $entries) {
            if ("$($entry.UninstallString)" -match '^"?([^"]+?\.exe)"?') {
                $exe = $Matches[1]
                $steps.Add([pscustomobject]@{
                    Text = "desktop app Kollab $($entry.DisplayVersion) ($exe)"
                    Action = {
                        Start-Process -FilePath $exe -ArgumentList '/S' -Wait
                        # The NSIS uninstaller hands off to a copy of itself; wait for it.
                        for ($i = 0; $i -lt 60 -and (Test-Path $exe); $i++) { Start-Sleep -Seconds 1 }
                    }.GetNewClosure()
                })
            }
        }
    }

    # --- Python package managers ------------------------------------------

    if ((Test-Command 'uv') -and ((uv tool list 2>$null) -match '^kollab ')) {
        $steps.Add([pscustomobject]@{ Text = 'uv tool install of kollab'; Action = { uv tool uninstall kollab } })
    }
    if ((Test-Command 'pipx') -and ((pipx list --short 2>$null) -match '^kollab ')) {
        $steps.Add([pscustomobject]@{ Text = 'pipx install of kollab'; Action = { pipx uninstall kollab } })
    }
    $python = if (Test-Command 'python') { 'python' } elseif (Test-Command 'py') { 'py' } else { $null }
    if ($python) {
        $show = @(& $python -m pip show kollab 2>$null)
        if ($LASTEXITCODE -eq 0 -and $show.Count) {
            $editable = @($show | Where-Object { $_ -like 'Editable project location: *' }) -replace '^Editable project location: ', ''
            if ("$editable") {
                $notes.Add("source checkout at $editable (editable install): left alone")
            } else {
                # kollab and the kollabor-* packages it pulls in.
                $dists = @(& $python -m pip list --format=freeze 2>$null | ForEach-Object {
                    if ($_ -match '^(kollab|kollabor-[a-z0-9-]+)==') { $Matches[1] }
                })
                if (-not $dists.Count) { $dists = @('kollab') }
                $steps.Add([pscustomobject]@{
                    Text = "pip install of kollab ($python)"
                    Action = { & $python -m pip uninstall -y @dists }.GetNewClosure()
                })
            }
        }
    }

    # --- data ----------------------------------------------------------------

    $dataDirs = @((Join-Path $userHome '.kollab'), (Join-Path $userHome '.kollab-dev'))
    if ($env:APPDATA) { $dataDirs += (Join-Path $env:APPDATA 'ai.kollabor.kollab') }
    if ($env:LOCALAPPDATA) { $dataDirs += (Join-Path $env:LOCALAPPDATA 'ai.kollabor.kollab') }
    $dataDirs = @($dataDirs | Where-Object { Test-Path -LiteralPath $_ })

    # Python keyring stores a key under target "kollab" or "<name>@kollab".
    $credentials = @()
    if (Test-Command 'cmdkey') {
        $credentials = @(cmdkey /list 2>$null | ForEach-Object {
            if ($_ -match 'Target:\s*(?:LegacyGeneric:target=)?(.+?)\s*$') { $Matches[1] }
        } | Where-Object { $_ -match '^(.+@)?kollab(-dev)?$' })
    }

    if ($Purge) {
        foreach ($dir in $dataDirs) {
            $steps.Add([pscustomobject]@{
                Text = "data $dir"
                Action = { Remove-Item -LiteralPath $dir -Recurse -Force -ErrorAction Stop }.GetNewClosure()
            })
        }
        foreach ($target in $credentials) {
            $steps.Add([pscustomobject]@{
                Text = "Credential Manager entry $target"
                Action = { cmdkey "/delete:$target" | Out-Null }.GetNewClosure()
            })
        }
    } else {
        foreach ($dir in $dataDirs) { $notes.Add("kept $dir (-Purge deletes it)") }
        if ($credentials.Count) {
            $notes.Add("kept $($credentials.Count) API key(s) in Credential Manager (-Purge deletes them)")
        }
    }

    # --- report, ask, remove -------------------------------------------------

    if ($notes.Count) {
        Write-Output 'Left alone:'
        $notes | ForEach-Object { Write-Output "  $_" }
        Write-Output ''
    }
    if (-not $steps.Count) {
        Write-Output 'Nothing to remove: no Kollab install found.'
        return
    }
    Write-Output 'Will remove:'
    $steps | ForEach-Object { Write-Output "  $($_.Text)" }
    Write-Output ''

    if ($DryRun) {
        Write-Output 'Dry run: nothing changed.'
        return
    }
    if (-not $Yes) {
        try {
            $answer = Read-Host 'Continue? [y/N]'
        } catch {
            Write-Output 'No console to ask on. Run it again with -Yes to remove the items above.'
            $script:KollabUninstallExit = 1
            return
        }
        if ($answer -notmatch '^(y|yes)$') {
            Write-Output 'Nothing changed.'
            $script:KollabUninstallExit = 1
            return
        }
    }

    $failed = @()
    foreach ($step in $steps) {
        Write-Output "removing: $($step.Text)"
        $global:LASTEXITCODE = 0
        try {
            & $step.Action
            if ($LASTEXITCODE) { throw "exited with $LASTEXITCODE" }
        } catch {
            $failed += "$($step.Text): $_"
        }
    }
    $global:LASTEXITCODE = 0

    Write-Output ''
    $left = Get-Command 'kollab' -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($left) {
        Write-Output "Still on PATH: $($left.Source) (not an install this script knows; a source checkout?)"
    }
    Write-Output 'Project folders can hold their own .kollab\ (local agents, hooks); those stay.'
    if ($failed.Count) {
        Write-Output 'Failed:'
        $failed | ForEach-Object { Write-Output "  $_" }
        $script:KollabUninstallExit = 1
        return
    }
    Write-Output 'Kollab is uninstalled.'
}

Invoke-KollabUninstall
if ($PSCommandPath) { exit $script:KollabUninstallExit }
