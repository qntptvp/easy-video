# Generate a set of test videos with ffmpeg (no downloads). Output: data\test-media\
# They cover the cases real camera/phone/OBS files tend to break:
#   long 1080p talking-head-like file with periodic silences, 4K60 HEVC, phone video with
#   rotation metadata, variable frame rate MKV, 29.97 fps 4:3 MOV with PCM audio,
#   video without audio, audio-only file.
#   powershell -ExecutionPolicy Bypass -File scripts\make-test-media.ps1 [-Minutes 10]
param([int]$Minutes = 10)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Out = Join-Path $Root "data\test-media"
New-Item -ItemType Directory -Force $Out | Out-Null

function FF([string[]]$ffargs) {
    & ffmpeg -hide_banner -loglevel error -y @ffargs
    if ($LASTEXITCODE -ne 0) { throw "ffmpeg failed: $($ffargs -join ' ')" }
}

# tone with a 2 s gap every 7 s: loud but NOT speech (silence detection must not keep it)
$speech = "aevalsrc='0.3*sin(2*PI*220*t)*gt(mod(t\,7)\,2)':s=48000"
$secs = $Minutes * 60

# Real speech for the talking-head file: Windows text-to-speech with pauses of varying length
# (0.3 s .. 4 s), so silence detection and the automatic silence cut can be tried for real.
function New-SpeechWav([string]$path, [int]$seconds) {
    try {
        Add-Type -AssemblyName System.Speech
        $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
        $p = New-Object System.Speech.Synthesis.PromptBuilder
        $lines = @(
            "Welcome back to the channel.", "Today we are going to edit a video together.",
            "First, import the footage.", "Then remove the long pauses.",
            "Short pauses between words should stay.", "Let me think about that for a moment.",
            "Okay, here is the next point.", "Thanks for watching, and see you next time."
        )
        $pauses = @(300, 800, 1500, 2500, 4000, 600)
        # SAPI speaks roughly 2.5 s per line; generate a bit more than needed, ffmpeg trims it
        $n = [math]::Ceiling($seconds / 4.0) + 2
        for ($i = 0; $i -lt $n; $i++) {
            $p.AppendText($lines[$i % $lines.Count])
            $p.AppendBreak([TimeSpan]::FromMilliseconds($pauses[$i % $pauses.Count]))
        }
        $s.SetOutputToWaveFile($path)
        $s.Speak($p)
        $s.Dispose()
        return $true
    } catch {
        Write-Host "  (Windows text-to-speech not available, using a tone instead)"
        return $false
    }
}

Write-Host "1/7 talking-head-${Minutes}min-1080p30.mp4 (speech with pauses)"
$wav = Join-Path $Out "_speech.wav"
$audioIn = if (New-SpeechWav $wav $secs) { @("-i", $wav) } else { @("-f","lavfi","-i","${speech}:d=$secs") }
FF (@("-f","lavfi","-i","testsrc=s=1920x1080:r=30:d=$secs") + $audioIn + @(
     "-t","$secs","-c:v","libx264","-preset","veryfast","-crf","28","-pix_fmt","yuv420p",
     "-c:a","aac","-b:a","128k", (Join-Path $Out "talking-head-${Minutes}min-1080p30.mp4")))
if (Test-Path $wav) { Remove-Item $wav }

Write-Host "2/7 4k60-hevc.mp4 (30 s; browsers often cannot play HEVC -> needs the proxy)"
FF @("-f","lavfi","-i","testsrc2=s=3840x2160:r=60:d=30","-f","lavfi","-i","sine=frequency=440:d=30",
     "-c:v","libx265","-x265-params","log-level=error","-preset","ultrafast","-crf","30","-tag:v","hvc1","-pix_fmt","yuv420p",
     "-c:a","aac", (Join-Path $Out "4k60-hevc.mp4"))

Write-Host "3/7 phone-vertical-rotated.mp4 (stored 1920x1080, displayed 1080x1920)"
$tmp = Join-Path $Out "_landscape.mp4"
FF @("-f","lavfi","-i","testsrc2=s=1920x1080:r=30:d=20","-f","lavfi","-i","${speech}:d=20",
     "-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-c:a","aac", $tmp)
FF @("-display_rotation:v:0","90","-i",$tmp,"-c","copy", (Join-Path $Out "phone-vertical-rotated.mp4"))
Remove-Item $tmp

Write-Host "4/7 vfr.mkv (variable frame rate)"
FF @("-f","lavfi","-i","testsrc2=s=1280x720:r=30:d=20","-f","lavfi","-i","sine=frequency=330:d=20",
     "-vf","setpts='N/30/TB+0.01*sin(N/3)/TB'","-fps_mode","passthrough",
     "-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-c:a","libopus",
     (Join-Path $Out "vfr.mkv"))

Write-Host "5/7 ntsc-2997-4x3.mov (29.97 fps, 640x480, PCM audio)"
FF @("-f","lavfi","-i","smptebars=s=640x480:r=30000/1001:d=20","-f","lavfi","-i","sine=frequency=1000:d=20",
     "-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-c:a","pcm_s16le",
     (Join-Path $Out "ntsc-2997-4x3.mov"))

Write-Host "6/7 no-audio.mp4"
FF @("-f","lavfi","-i","testsrc2=s=1280x720:r=25:d=15",
     "-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p", (Join-Path $Out "no-audio.mp4"))

Write-Host "7/7 music-only.m4a"
FF @("-f","lavfi","-i","sine=frequency=523:d=30","-c:a","aac", (Join-Path $Out "music-only.m4a"))

Write-Host "Done -> $Out" -ForegroundColor Green
Get-ChildItem $Out | Format-Table Name, @{n="MB";e={[math]::Round($_.Length/1MB,1)}}
