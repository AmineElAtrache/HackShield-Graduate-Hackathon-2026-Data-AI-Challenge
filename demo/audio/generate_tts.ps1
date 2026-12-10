# Generate the synthetic French voice notes with the Windows fr-FR voice (mono, 16-bit PCM, 24 kHz).
# Entries with "source": "record" must be recorded by a person and converted with:
#   ffmpeg -i note.m4a -ac 1 -ar 24000 -c:a pcm_s16le -map_metadata -1 note.wav
Add-Type -AssemblyName System.Speech
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(24000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
$french = $voice.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -eq "fr-FR" } | Select-Object -First 1
if (-not $french) { throw "Install a French (fr-FR) Windows speech voice first." }
$voice.SelectVoice($french.VoiceInfo.Name)
$voice.Rate = -1
foreach ($note in (Get-Content (Join-Path $here "scripts.json") -Raw -Encoding UTF8 | ConvertFrom-Json)) {
    if ($note.source -ne "tts") { continue }
    $path = Join-Path $here $note.file
    $voice.SetOutputToWaveFile($path, $format)
    $voice.Speak($note.text)
    $voice.SetOutputToNull()
    Write-Output "Wrote $path"
}
$voice.Dispose()
