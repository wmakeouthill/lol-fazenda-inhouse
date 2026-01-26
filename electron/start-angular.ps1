# Script para inicializar Electron com Angular (porta 4200)

$ErrorActionPreference = "Continue"

Write-Host "Iniciando Electron com Angular..." -ForegroundColor Green
Write-Host "   - Frontend: http://localhost:4200" -ForegroundColor Cyan
Write-Host "   - Backend: http://localhost:8080" -ForegroundColor Yellow
Write-Host ""

# Determinar o caminho correto do main.js
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$mainJsPath = Join-Path $scriptDir "main.js"

# Se nao encontrou no diretorio do script, tentar diretorio atual
if (-not (Test-Path $mainJsPath)) {
    if (Test-Path "main.js") {
        $mainJsPath = "main.js"
        $scriptDir = Get-Location
    } elseif (Test-Path "electron\main.js") {
        $mainJsPath = "electron\main.js"
        $scriptDir = Get-Location
    } else {
        Write-Host "ERRO: main.js nao encontrado!" -ForegroundColor Red
        Write-Host "   Procurou em: $mainJsPath" -ForegroundColor Yellow
        exit 1
    }
}

Write-Host "Usando: $mainJsPath" -ForegroundColor Gray

# Configurar frontend
$frontendUrl = "http://localhost:4200"
$frontendName = "Angular"

# Garantir que não esteja rodando como Node
$env:ELECTRON_RUN_AS_NODE = $null

# Verificar servicos
Write-Host "`nVerificando servicos..." -ForegroundColor Yellow
try {
    $backendCheck = Test-NetConnection -ComputerName localhost -Port 8080 -InformationLevel Quiet -WarningAction SilentlyContinue -ErrorAction SilentlyContinue
    $frontendCheck = Test-NetConnection -ComputerName localhost -Port 4200 -InformationLevel Quiet -WarningAction SilentlyContinue -ErrorAction SilentlyContinue
    
    if ($backendCheck) { Write-Host "OK Backend Python (8080)" -ForegroundColor Green } else { Write-Host "AVISO Backend Python (8080) nao esta rodando" -ForegroundColor Yellow }
    if ($frontendCheck) { Write-Host "OK Frontend $frontendName (4200)" -ForegroundColor Green } else { Write-Host "AVISO Frontend $frontendName (4200) nao esta rodando" -ForegroundColor Yellow }
} catch {
    Write-Host "AVISO Nao foi possivel verificar os servicos" -ForegroundColor Yellow
}

# Verificar se package.json existe, senao criar
$packageJsonPath = Join-Path $scriptDir "package.json"
if (-not (Test-Path $packageJsonPath)) {
    Write-Host "Criando package.json..." -ForegroundColor Yellow
    $packageJson = @{
        name = "lol-matchmaking-electron"
        version = "1.0.0"
        description = "Electron app for LoL Matchmaking"
        main = "main.js"
        scripts = @{
            start = "electron ."
            dev = "electron . --dev"
        }
        devDependencies = @{
            electron = "^28.0.0"
            ws = "^8.14.2"
        }
    } | ConvertTo-Json -Depth 10
    $utf8NoBom = New-Object System.Text.UTF8Encoding $false
    $packageJsonText = $packageJson | ConvertTo-Json -Depth 10
    [System.IO.File]::WriteAllText($packageJsonPath, $packageJsonText, $utf8NoBom)
}

# Verificar se node_modules existe
$nodeModulesPath = Join-Path $scriptDir "node_modules"
if (-not (Test-Path $nodeModulesPath)) {
    Write-Host "Instalando dependencias do Electron..." -ForegroundColor Yellow
    Push-Location $scriptDir
    npm install
    Pop-Location
}

# Executar Electron usando npm script
Write-Host "`nIniciando Electron com $frontendName..." -ForegroundColor Green
Write-Host "   Pressione Ctrl+C para encerrar`n" -ForegroundColor Gray

Push-Location $scriptDir
try {
    npm run electron:angular
} catch {
    Write-Host "`nERRO ao executar Electron: $_" -ForegroundColor Red
    Write-Host "   Tentando instalar dependencias novamente..." -ForegroundColor Yellow
    npm install
    npm run electron:angular
} finally {
    Pop-Location
}
