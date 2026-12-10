# pdfs a single page - which is pretty much all you want to do for a changelog page
# typically used to provide an early version for an upcoming version

# USAGE
# .\changelog-pdf.ps1 <version-page>
# e.g. .\changelog-pdf.ps1 2027.0.0

param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^\d+\.\d+$')]
    [string]$Version
)

$chrome = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
$url = "http://127.0.0.1:10000/changelog/$Version"
$output = Join-Path (Get-Location).Path "$Version-PyTUFLOW_Changelog.pdf"
$profile = Join-Path ([System.IO.Path]::GetTempPath()) "changelog-chrome-$([guid]::NewGuid())"

try {
    $process = Start-Process -FilePath $chrome -Wait -PassThru -ArgumentList @(
        '--headless'
        '--disable-gpu'
        '--disable-background-mode'
        '--no-first-run'
        "`"--user-data-dir=$profile`""
        "`"--print-to-pdf=$output`""
        $url
    )

    if ($process.ExitCode -ne 0) {
        throw "Chrome exited with code $($process.ExitCode)."
    }
}
finally {
    if (Test-Path -LiteralPath $profile) {
        Remove-Item -LiteralPath $profile -Recurse -Force
    }
}