# build-and-push-vps.ps1 - Build local e deploy para a VPS via SSH/SCP
#
# Uso:
#   .\build-and-push-vps.ps1                      # build e deploy de tudo
#   .\build-and-push-vps.ps1 -Target backend      # so o backend
#   .\build-and-push-vps.ps1 -Target frontend     # so o frontend
#   .\build-and-push-vps.ps1 -SkipBuild           # so faz push (imagens ja buildadas)
#   .\build-and-push-vps.ps1 -SkipDeploy          # so build + push, sem reiniciar containers

param(
    [ValidateSet("all", "backend", "frontend")]
    [string]$Target = "all",
    [switch]$SkipBuild  = $false,
    [switch]$SkipDeploy = $false
)

$ErrorActionPreference = "Stop"

# --- Configuracoes ---
$VPS_HOST = "204.216.170.224"
$VPS_PORT = "22"
$VPS_USER = "ubuntu"
$SSH_KEY  = "C:\Users\wcaco\Downloads\ssh-key-2026-03-05.key"
$VPS_DIR  = "/home/ubuntu/lol-fazenda-inhouse"

$BACKEND_IMAGE      = "lol-backend:latest"
$BACKEND_CONTEXT    = "backend-pythonic"
$BACKEND_DOCKERFILE = "backend-pythonic\Dockerfile.prod"

$FRONTEND_IMAGE      = "lol-frontend:latest"
$FRONTEND_CONTEXT    = "frontend"
$FRONTEND_DOCKERFILE = "frontend\Dockerfile.prod"

$SSH = "ssh -i `"$SSH_KEY`" -p $VPS_PORT -o StrictHostKeyChecking=no ${VPS_USER}@${VPS_HOST}"
$SCP = "scp -i `"$SSH_KEY`" -P $VPS_PORT -o StrictHostKeyChecking=no"

# --- Helpers ---
function Log($msg)  { Write-Host "" ; Write-Host "[$(Get-Date -Format HH:mm:ss)] === $msg ===" -ForegroundColor Cyan }
function Ok($msg)   { Write-Host "  OK  $msg" -ForegroundColor Green }
function Warn($msg) { Write-Host "  !!  $msg" -ForegroundColor Yellow }
function Fail($msg) { Write-Host "  XX  $msg" -ForegroundColor Red ; exit 1 }

function Run-Ssh($cmd) {
    $result = Invoke-Expression "$SSH `"$cmd`""
    return $result
}

function Build-Image($imageName, $dockerfile, $context) {
    Log "Build $imageName"
    docker build -f $dockerfile -t $imageName $context
    if ($LASTEXITCODE -ne 0) { Fail "Falha no build de $imageName" }
    Ok "Build concluido: $imageName"
}

function Push-Image($imageName) {
    Log "Transferindo $imageName para a VPS"

    $tmpFile = [System.IO.Path]::GetTempFileName() + ".tar"

    Write-Host "  Salvando imagem em arquivo .tar..." -ForegroundColor Gray
    docker save $imageName -o $tmpFile
    if ($LASTEXITCODE -ne 0) { Fail "Falha ao salvar imagem $imageName" }

    $sizeMb = [math]::Round((Get-Item $tmpFile).Length / 1MB, 1)
    Write-Host "  Tamanho: ${sizeMb}MB - enviando via SCP..." -ForegroundColor Gray

    Invoke-Expression "$SCP `"$tmpFile`" ${VPS_USER}@${VPS_HOST}:/tmp/docker_push.tar"
    if ($LASTEXITCODE -ne 0) {
        Remove-Item $tmpFile -ErrorAction SilentlyContinue
        Fail "Falha no SCP"
    }

    Write-Host "  Carregando imagem na VPS..." -ForegroundColor Gray
    Run-Ssh "docker load -i /tmp/docker_push.tar && rm /tmp/docker_push.tar"
    if ($LASTEXITCODE -ne 0) {
        Remove-Item $tmpFile -ErrorAction SilentlyContinue
        Fail "Falha ao carregar imagem na VPS"
    }

    Remove-Item $tmpFile -ErrorAction SilentlyContinue
    Ok "$imageName carregada na VPS"
}

# --- Verifica SSH ---
Log "Verificando conexao SSH com a VPS"
$sshTest = Run-Ssh "echo ok"
if ($sshTest -notmatch "ok") {
    Fail "SSH falhou. Verifique a chave em: $SSH_KEY"
}
Ok "SSH OK"

# --- Backend ---
if ($Target -eq "all" -or $Target -eq "backend") {
    if (-not $SkipBuild) { Build-Image $BACKEND_IMAGE $BACKEND_DOCKERFILE $BACKEND_CONTEXT }
    Push-Image $BACKEND_IMAGE
}

# --- Frontend ---
if ($Target -eq "all" -or $Target -eq "frontend") {
    if (-not $SkipBuild) { Build-Image $FRONTEND_IMAGE $FRONTEND_DOCKERFILE $FRONTEND_CONTEXT }
    Push-Image $FRONTEND_IMAGE
}

# --- Envia arquivos de configuracao ---
if (-not $SkipDeploy) {
    Log "Enviando docker-compose.prod.yml para a VPS"
    Run-Ssh "mkdir -p $VPS_DIR"
    Invoke-Expression "$SCP docker-compose.prod.yml ${VPS_USER}@${VPS_HOST}:${VPS_DIR}/docker-compose.prod.yml"
    if ($LASTEXITCODE -ne 0) { Fail "Falha ao enviar docker-compose.prod.yml" }
    Ok "docker-compose.prod.yml enviado"

    # Envia .env.prod local para a VPS
    if (-not (Test-Path ".env.prod")) { Fail ".env.prod nao encontrado localmente (raiz do projeto)" }
    Log "Enviando .env.prod para a VPS"
    Invoke-Expression "$SCP .env.prod ${VPS_USER}@${VPS_HOST}:${VPS_DIR}/.env.prod"
    if ($LASTEXITCODE -ne 0) { Fail "Falha ao enviar .env.prod" }
    Ok ".env.prod enviado"

    # --- Deploy na VPS ---
    Log "Fazendo deploy na VPS"

    if ($Target -eq "all") {
        Run-Ssh "cd $VPS_DIR && docker compose -f docker-compose.prod.yml up -d --remove-orphans"
    } elseif ($Target -eq "backend") {
        Run-Ssh "cd $VPS_DIR && docker compose -f docker-compose.prod.yml up -d --no-deps backend-python"
    } elseif ($Target -eq "frontend") {
        Run-Ssh "cd $VPS_DIR && docker compose -f docker-compose.prod.yml up -d --no-deps frontend"
    }

    if ($LASTEXITCODE -ne 0) { Fail "Falha no docker compose up" }

    Log "Status dos containers"
    Run-Ssh "cd $VPS_DIR && docker compose -f docker-compose.prod.yml ps"
    Ok "Deploy concluido!"
}

Write-Host ""
Write-Host "  Frontend: http://${VPS_HOST}" -ForegroundColor White
Write-Host "  Backend:  http://${VPS_HOST}:8080" -ForegroundColor White
Write-Host ""
