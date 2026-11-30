# One-time setup of the offline NLLB-200 translation model (adds Tamil and ~200 other languages).
# Converts Meta's official facebook/nllb-200-distilled-600M weights to CTranslate2 int8 (~600 MB)
# in backend/data/nllb, using a temporary Python environment that is deleted afterwards.
# Needs ~4 GB free temporarily. Licence of the model: CC-BY-NC-4.0 (non-commercial use only).
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$out = Join-Path $root "backend\data\nllb"
$tmp = Join-Path ([IO.Path]::GetTempPath()) "nllb_setup"
$env:HF_HOME = Join-Path $tmp "hfcache"
python -m venv (Join-Path $tmp "venv")
$py = Join-Path $tmp "venv\Scripts\python.exe"
& $py -m pip install -q --upgrade pip
& $py -m pip install -q torch --index-url https://download.pytorch.org/whl/cpu
& $py -m pip install -q "ctranslate2==4.9.1" "transformers<5" sentencepiece protobuf
& (Join-Path $tmp "venv\Scripts\ct2-transformers-converter.exe") --model facebook/nllb-200-distilled-600M `
    --quantization int8 --output_dir $out --copy_files sentencepiece.bpe.model --force
Remove-Item -Recurse -Force $tmp
Write-Host "NLLB model ready in $out"
