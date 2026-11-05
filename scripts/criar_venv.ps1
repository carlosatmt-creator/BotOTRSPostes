# Recria o .venv do projeto no Python que PRODUCAO usa (o de `.python-version`).
#
#   powershell -File scripts\criar_venv.ps1            # recria de verdade
#   powershell -File scripts\criar_venv.ps1 -Ensaio    # so mostra o que faria
#
# Por que existe: em 27/10/2026 o Python que criou o .venv foi desinstalado, e o
# sintoma foi `.venv\Scripts\python.exe` dizendo apenas "did not find executable".
# Nada no repositorio dizia como sair dali, nem qual versao instalar. Producao, o
# CI e o Dockerfile rodam 3.11; a maquina de desenvolvimento ja teve 3.14 -- e
# passar numa versao nao prova passar na outra.
#
# O .venv e descartavel (esta no .gitignore e sai de requirements-dev.txt), entao
# apagar o antigo nao perde nada. Ele so e apagado depois de achar o Python certo:
# sem ele, o script para ANTES de tocar em qualquer coisa.
param([switch]$Ensaio)

$raiz = Split-Path -Parent $PSScriptRoot
$alvo = (Get-Content (Join-Path $raiz ".python-version") -TotalCount 1).Trim()
$venv = Join-Path $raiz ".venv"

# `py -0p` lista os Pythons instalados, um por linha: " -V:3.11 *   C:\...\python.exe".
$python = $null
$lista = & py -0p
foreach ($linha in $lista) {
    if ($linha -match "-V:$([regex]::Escape($alvo))\S*\s+\*?\s*(\S.*python\.exe)\s*$") {
        $python = $Matches[1].Trim()
        break
    }
}

if (-not $python) {
    Write-Host "Python $alvo NAO esta instalado nesta maquina."
    Write-Host "Instale e rode este script de novo:"
    Write-Host "    winget install Python.Python.$alvo"
    exit 1
}

Write-Host "Python $alvo : $python"
Write-Host "Recriaria : $venv"
if ($Ensaio) {
    Write-Host "(ensaio: nada foi alterado)"
    exit 0
}

# So apaga se for mesmo a pasta .venv da raiz do projeto.
if ((Test-Path $venv) -and ($venv -eq (Join-Path $raiz ".venv"))) {
    Remove-Item -Recurse -Force $venv
}

& $python -m venv $venv
if ($LASTEXITCODE -ne 0) { Write-Host "Falhou ao criar o .venv"; exit 1 }

$pip = Join-Path $venv "Scripts\python.exe"
& $pip -m pip install --upgrade pip
& $pip -m pip install -r (Join-Path $raiz "requirements-dev.txt")
if ($LASTEXITCODE -ne 0) { Write-Host "Falhou ao instalar requirements-dev.txt"; exit 1 }

Write-Host ""
Write-Host "Pronto. Confira com:  .venv\Scripts\python.exe scripts\verificar.py --back"
