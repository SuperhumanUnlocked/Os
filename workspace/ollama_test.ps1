param(
  [string]$PromptText = "Schreibe einen kurzen deutschen Text über Äpfel. Beende den Text zwingend mit: [ENDE]. Beispiel: ""Der Apfel ist eine Frucht ... [ENDE]"""
)

$models = @(
  "llama3.2-vision:11b",
  "qwen2.5:7b-instruct"
)

function Invoke-Ollama([string]$Model, [string]$Text, [int]$NumPredict = 300) {
  $body = @{
    model   = $Model
    prompt  = $Text
    stream  = $false
    options = @{
      num_predict    = $NumPredict
      num_ctx        = 1024
      temperature    = 0.35
      repeat_penalty = 1.15
      stop           = @("[ENDE]")
    }
  } | ConvertTo-Json

  return Invoke-RestMethod -Uri "http://localhost:11434/api/generate" -Method Post -ContentType "application/json" -Body $body
}

"=== OLLAMA TEST ==="
"Prompt: $PromptText"
"Zeit:  $(Get-Date -Format s)"
"--------------------"

foreach ($m in $models) {
  $sw = [System.Diagnostics.Stopwatch]::StartNew()
  try {
    $r = Invoke-Ollama -Model $m -Text $PromptText -NumPredict 350
    $sw.Stop()
    $text = $r.response

    $ok = $false
    if ($text -match "\[ENDE\]") { $ok = $true }

    $outFile = "D:\ai\workspace\test_$($m.Replace(':','_')).txt"
    ($text -replace '\[ENDE\].*$','') | Out-File $outFile -Encoding utf8

    "Modell: $m"
    "Dauer:  {0:N2} s" -f ($sw.Elapsed.TotalSeconds)
    "Marker gefunden: $ok"
    "Wörter: $((Get-Content $outFile -Raw).Split().Count)"
    "Output: $outFile"
    "--------------------"
  }
  catch {
    $sw.Stop()
    "Modell: $m"
    "Fehler: $($_.Exception.Message)"
    "--------------------"
  }
}
