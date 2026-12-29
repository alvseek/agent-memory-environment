<# Writes synthetic speech to a folder, with the voices of Windows. Plays nothing. #>
param([Parameter(Mandatory)][string]$Folder)
Add-Type -AssemblyName System.Speech
New-Item -ItemType Directory -Force $Folder | Out-Null
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
$texts = [ordered]@{
    stop = 'Stop.'
    stopall = 'Stop everything.'
    dont = "Don't stop the server."
    cancel = 'Open the settings page. <break time="700ms"/> Cancel.'
    short = 'Open the Unreal editor and run the skill test.'
    names = 'Ask Hermod and Munnin about the TBPA and the LSGI project.'
    stopthen = 'Stop. <break time="900ms"/> Use the other file instead.'
    yes = 'Yes.'
    long = 'I want you to look at the encounter on the second map, because the boss is moving too fast when the players come through the northern gate, and then compare the numbers in the log with the numbers in the design document, and if the difference is bigger than ten percent write me a short list with the three most likely reasons, and after that open the settings of the camera, set the distance to four hundred units, run the test again with two players, and tell me whether the orange light near the wooden bridge is still flickering when the storm begins.'
    pauses = 'First, please open the project and wait until everything is loaded. <break time="600ms"/> Then start the encounter from the map, and watch the health bar of the boss. <break time="600ms"/> When it reaches fifty percent, take a picture and save it in the reports folder. <break time="600ms"/> After that, close the game and tell me how long the whole thing took.'
}
foreach ($voice in 'David', 'Zira') {
    $speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer
    $speaker.SelectVoice("Microsoft $voice Desktop")
    foreach ($name in $texts.Keys) {
        $speaker.SetOutputToWaveFile((Join-Path $Folder "$voice-$name.wav"), $format)
        $speaker.SpeakSsml("<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='en-US'>$($texts[$name])</speak>")
    }
    $speaker.Dispose()
}
