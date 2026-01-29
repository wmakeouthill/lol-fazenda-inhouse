const electron = require("electron");
const { spawn } = require("node:child_process");
const app = electron?.app || electron?.default?.app;
const BrowserWindow =
  electron?.BrowserWindow || electron?.default?.BrowserWindow;
const Menu = electron?.Menu || electron?.default?.Menu;
const dialog = electron?.dialog || electron?.default?.dialog;
const http = require("node:http");
const https = require("node:https");
const fs = require("node:fs");
const path = require("node:path");
const WebSocket = require("ws");
const ipcMain = electron?.ipcMain || electron?.default?.ipcMain;

if (!app || !BrowserWindow) {
  let electronPath = null;
  if (typeof electron === "string") {
    electronPath = electron;
  } else if (typeof electron?.default === "string") {
    electronPath = electron.default;
  }

  if (electronPath) {
    console.error(
      "[electron] Electron APIs não disponíveis. Reexecutando com o binário do Electron..."
    );
    const env = { ...process.env };
    delete env.ELECTRON_RUN_AS_NODE;
    const args = process.argv.slice(1);
    const child = spawn(electronPath, args, {
      stdio: "inherit",
      env,
      detached: true,
      windowsHide: false,
    });
    child.unref();
    child.on("exit", (code) => process.exit(code ?? 0));
    process.exit(0);
  } else {
    console.error(
      "[electron] Electron APIs não disponíveis. Execute via Electron (ex: npm run electron:react)."
    );
    process.exit(1);
  }
}

// ✅ NOVO: Redis opcional para logs unificados
let Redis = null;
try {
  Redis = require("redis");
  safeLog(
    "✅ [Player-Sessions] [UNIFIED-LOGS] Redis disponível para logs unificados"
  );
} catch (error) {
  safeLog(
    "⚠️ [Player-Sessions] [UNIFIED-LOGS] Redis não disponível - logs unificados desabilitados"
  );
}

// ✅ NOVO: Variável global para a janela principal
let mainWindow = null;

// ✅ NOVO: Cache de identificação para evitar identificações desnecessárias
let lastIdentifiedSession = null;
let lastIdentificationTimestamp = 0;
const IDENTIFICATION_COOLDOWN = 5000; // 5 segundos de cooldown

// ✅ LOGS HABILITADOS - Salvar arquivos de log na raiz
let LOG_FILE = path.join(__dirname, "..", "electron.log");
let FRONTEND_LOG_FILE = path.join(__dirname, "..", "frontend.log");

function logInternalError(context, error) {
  try {
    console.warn(`[electron] ${context}`, error);
  } catch (_error) {
    // ignore console errors
  }
}

function sanitizeForLog(value) {
  try {
    if (value === null || value === undefined) return value;
    // primitives
    if (
      typeof value === "string" ||
      typeof value === "number" ||
      typeof value === "boolean"
    )
      return value;
    // Error
    if (value instanceof Error)
      return { message: value.message, stack: value.stack };
    // Clone objects/arrays and redact sensitive keys
    const redactKeys = new Set([
      "password",
      "auth",
      "token",
      "authorization",
      "Authorization",
    ]);
    const clone = Array.isArray(value) ? [] : {};
    for (const k in value) {
      try {
        if (redactKeys.has(k)) clone[k] = "<redacted>";
        else clone[k] = sanitizeForLog(value[k]);
      } catch (e) {
        clone[k] = String(value[k]);
      }
    }
    return clone;
  } catch (e) {
    return String(value);
  }
}

function appendLogLine(line, logFile = LOG_FILE) {
  // ✅ Salvar logs em arquivo especificado
  if (!logFile) return;
  
  try {
    const timestamp = new Date().toISOString();
    const logLine = `[${timestamp}] ${line}\n`;
    fs.appendFileSync(logFile, logLine, "utf8");
  } catch (e) {
    logInternalError("appendLogLine failed", e);
  }
}

function appendFrontendLog(...args) {
  try {
    const parts = args.map((a) => {
      try {
        return typeof a === "string" ? a : JSON.stringify(sanitizeForLog(a));
      } catch (e) {
        return String(a);
      }
    });
    appendLogLine("[frontend] " + parts.join(" "), FRONTEND_LOG_FILE);
  } catch (e) {
    logInternalError("appendFrontendLog failed", e);
  }
}

function safeLog(...args) {
  try {
    // Keep normal console output for dev
    console.log("[electron]", ...args);
  } catch (e) {
    logInternalError("safeLog console output failed", e);
  }
  try {
    const parts = args.map((a) => {
      try {
        return typeof a === "string" ? a : JSON.stringify(sanitizeForLog(a));
      } catch (e) {
        return String(a);
      }
    });
    appendLogLine("[main] " + parts.join(" "));
  } catch (e) {
    logInternalError("safeLog file output failed", e);
  }
}

function ensureTrailingSlash(u) {
  return u && u.endsWith("/") ? u : u + "/";
}

function normalizeFrontendUrl(raw) {
  if (!raw) return null;
  const trimmed = String(raw).trim();
  if (!trimmed) return null;
  return trimmed.replace(/\/+$/, "");
}

function normalizeSummonerName(value) {
  if (!value) return null;
  return String(value).toLowerCase().trim();
}

function buildCustomSessionId(fullName) {
  if (!fullName) return null;
  return `player_${String(fullName)
    .replaceAll("#", "_")
    .replaceAll(/\W/g, "_")
    .toLowerCase()}`;
}

function getPlayerName(player) {
  if (!player || typeof player !== "object") return null;
  return player.summonerName || player.gameName || player.name || null;
}

function isPlayerInList(players, currentNormalized, logPrefix) {
  if (!Array.isArray(players)) return false;
  for (const player of players) {
    const playerName = getPlayerName(player);
    if (playerName && normalizeSummonerName(playerName) === currentNormalized) {
      if (logPrefix) {
        safeLog(`${logPrefix} ${playerName}`);
      }
      return true;
    }
  }
  return false;
}

function logTeamPlayers(label, players) {
  if (!Array.isArray(players) || players.length === 0) return;
  safeLog(label);
  players.forEach((player, index) => {
    safeLog(
      `🎯 [session-match-found]   [${index}] ${getPlayerName(player) || "UNKNOWN"}`
    );
  });
}

function sendToRenderer(channel, payload, logMessage) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send(channel, payload);
    if (logMessage) {
      safeLog(logMessage);
    }
    return true;
  }
  return false;
}

function buildMatchFoundFrontendData(eventPayload) {
  const frontendData = { ...(eventPayload.data || eventPayload) };

  if (!frontendData.matchId && eventPayload.data?.matchId) {
    frontendData.matchId = eventPayload.data.matchId;
  }
  if (!frontendData.matchId && eventPayload.matchId) {
    frontendData.matchId = eventPayload.matchId;
  }

  if (frontendData.teams && (frontendData.teams.blue || frontendData.teams.red)) {
    frontendData.team1 =
      frontendData.team1 || frontendData.teams.blue?.players || [];
    frontendData.team2 =
      frontendData.team2 || frontendData.teams.red?.players || [];
  }

  return frontendData;
}

function findPlayerInTeams(teams, currentNormalized, logPrefix) {
  if (!teams) return false;

  const bluePlayers = teams.blue?.players || [];
  const redPlayers = teams.red?.players || [];

  if (logPrefix) {
    safeLog(`${logPrefix} Teams structure:`, Object.keys(teams));
    safeLog(`${logPrefix} Blue players count:`, bluePlayers.length);
    safeLog(`${logPrefix} Red players count:`, redPlayers.length);
  }

  return (
    isPlayerInList(bluePlayers, currentNormalized, "🎮 [draft-started] ✅ Jogador encontrado em teams.blue:") ||
    isPlayerInList(redPlayers, currentNormalized, "🎮 [draft-started] ✅ Jogador encontrado em teams.red:")
  );
}

function resolveGameTeamsPayload(json) {
  if (json.gameData && (json.gameData.team1 || json.gameData.team2)) {
    return {
      team1: json.gameData.team1,
      team2: json.gameData.team2,
      source: "gameData.team1/team2",
    };
  }
  if (json.data && json.data.gameData) {
    return {
      team1: json.data.gameData.team1,
      team2: json.data.gameData.team2,
      source: "data.gameData.team1/team2",
    };
  }
  if (json.team1 || json.team2) {
    return {
      team1: json.team1,
      team2: json.team2,
      source: "direct team1/team2",
    };
  }
  if (json.teams && json.teams.blue && json.teams.red) {
    return {
      team1: json.teams.blue.players || [],
      team2: json.teams.red.players || [],
      source: "teams.blue/red.players",
    };
  }

  return { team1: null, team2: null, source: "unknown" };
}

async function closeExistingWebSocket() {
  if (!wsClient) return;
  const previousState = wsClient.readyState;
  console.log(
    `[electron] ⚠️ Fechando conexão WebSocket anterior (state: ${previousState})`
  );
  safeLog(
    `⚠️ [ELECTRON MAIN] Fechando conexão WebSocket anterior antes de criar nova (state: ${previousState})`
  );

  isIntentionalDisconnect = true;

  try {
    wsClient.removeAllListeners();
    if (previousState !== WebSocket.CLOSED && previousState !== WebSocket.CLOSING) {
      wsClient.close(1000, "new-connection");
    }
  } catch (closeError) {
    console.error("[electron] ❌ Erro ao fechar conexão anterior:", closeError);
  }

  wsClient = null;
  await new Promise((resolve) => setTimeout(resolve, 100));
  isIntentionalDisconnect = false;
}

async function getPreGeneratedSessionInfo() {
  try {
    const summonerData = await performLcuRequest(
      "GET",
      "/lol-summoner/v1/current-summoner"
    );
    if (summonerData && summonerData.gameName && summonerData.tagLine) {
      const fullName = `${summonerData.gameName}#${summonerData.tagLine}`;
      return {
        customSessionId: buildCustomSessionId(fullName),
        summonerName: fullName,
      };
    }
  } catch (err) {
    safeLog(
      "⚠️ [ELECTRON] Não foi possível pré-gerar customSessionId (LCU pode estar desconectado)",
      err
    );
  }

  return { customSessionId: null, summonerName: null };
}

function buildGatewayWebSocketUrl(parsed, sessionInfo) {
  const wsProtocol = parsed.protocol === "https:" ? "wss:" : "ws:";
  let wsUrl =
    wsProtocol +
    "//" +
    parsed.hostname +
    (parsed.port ? ":" + parsed.port : "") +
    "/api/ws";

  const wsParams = [];
  if (sessionInfo.customSessionId) {
    wsParams.push(
      `customSessionId=${encodeURIComponent(sessionInfo.customSessionId)}`
    );
  }
  if (sessionInfo.summonerName) {
    wsParams.push(`summonerName=${encodeURIComponent(sessionInfo.summonerName)}`);
  }
  if (wsParams.length > 0) {
    wsUrl += `?${wsParams.join("&")}`;
    safeLog("🔗 [ELECTRON] WebSocket URL com params:", wsUrl);
  }

  return wsUrl;
}

function createGatewayWebSocket(wsUrl, sessionInfo) {
  return new WebSocket(wsUrl, {
    headers: {
      "User-Agent": "LoL-Matchmaking-Electron/1.0.0",
      ...(sessionInfo.customSessionId
        ? { "X-Custom-Session-Id": sessionInfo.customSessionId }
        : {}),
      ...(process.env.BACKEND_GATEWAY_TOKEN
        ? { Authorization: "Bearer " + process.env.BACKEND_GATEWAY_TOKEN }
        : {}),
    },
  });
}

function attachGatewayEventHandlers(backendBase, wsUrl) {
  wsClient.on("open", () => {
    safeLog("✅ [ELECTRON MAIN] WebSocket gateway conectado:", wsUrl);
    resetWebSocketReconnect();
    startWebSocketHeartbeat();
    startSessionSyncMonitor();
    startHeartbeat();

    const info = readLockfileInfo();
    const register = {
      type: "identify",
      playerId: process.env.ELECTRON_CLIENT_ID || "electron-client",
      data: { lockfile: info },
    };
    try {
      wsClient.send(JSON.stringify(register));
    } catch (e) {
      safeLog("ws send register error", String(e));
    }

    setTimeout(() => {
      (async () => {
        try {
          if (info) {
            try {
              const result = await performLcuRequest(
                "GET",
                "/lol-summoner/v1/current-summoner"
              );
              if (
                result &&
                typeof result === "object" &&
                result.gameName &&
                result.tagLine
              ) {
                const fullName = `${result.gameName}#${result.tagLine}`;
                if (!result.displayName || result.displayName === "") {
                  result.displayName = fullName;
                }
                if (!result.summonerName || result.summonerName === "") {
                  result.summonerName = fullName;
                }
              }

              safeLog("proactive lcu current-summoner ->", result);

              if (
                result &&
                typeof result === "object" &&
                result.gameName &&
                result.tagLine
              ) {
                const summonerName =
                  result.displayName || `${result.gameName}#${result.tagLine}`;
                const identifyWithSummoner = {
                  type: "identify",
                  playerId: process.env.ELECTRON_CLIENT_ID || "electron-client",
                  summonerName: summonerName,
                  data: {
                    lockfile: info,
                    gameName: result.gameName,
                    tagLine: result.tagLine,
                  },
                };
                try {
                  wsClient.send(JSON.stringify(identifyWithSummoner));
                  safeLog(`✅ Identify com summonerName enviado: ${summonerName}`);
                } catch (e) {
                  safeLog("❌ Erro ao enviar identify com summonerName", String(e));
                }

                const registerLcuConnection = {
                  type: "register_lcu_connection",
                  summonerName: summonerName,
                  port: info.port,
                  authToken: info.password,
                  protocol: info.protocol || "https",
                  profileIconId: result.profileIconId || null,
                  puuid: result.puuid || null,
                  summonerId: result.summonerId || null,
                };
                try {
                  wsClient.send(JSON.stringify(registerLcuConnection));
                  safeLog(
                    `🎯 LCU connection registrada para ${summonerName} (profileIcon: ${
                      result.profileIconId || "N/A"
                    })`
                  );
                } catch (e) {
                  safeLog("❌ Erro ao registrar LCU connection", String(e));
                }
              }

              let summonerId = null;
              try {
                if (result) {
                  if (typeof result === "object") {
                    summonerId =
                      result.summonerId ||
                      result.id ||
                      result.puuid ||
                      result.accountId ||
                      result.displayName ||
                      null;
                  } else if (typeof result === "string") {
                    try {
                      const parsed = JSON.parse(result);
                      if (parsed && typeof parsed === "object") {
                        summonerId =
                          parsed.summonerId ||
                          parsed.id ||
                          parsed.puuid ||
                          parsed.accountId ||
                          parsed.displayName ||
                          null;
                      }
                    } catch (e) {
                      logInternalError("summonerId parse failed", e);
                    }
                  }
                }
              } catch (e) {
                safeLog("extract summoner id failed", String(e));
              }

              const bodyForBackend =
                result && typeof result === "object" ? { ...result } : { raw: result };
              if (summonerId) bodyForBackend.summonerId = summonerId;
              const statusMsg = {
                type: "lcu_status",
                data: {
                  status: 200,
                  body: bodyForBackend,
                  summonerId: summonerId,
                },
              };
              wsClient.send(JSON.stringify(statusMsg));
            } catch (err) {
              const statusMsg = {
                type: "lcu_status",
                data: { status: 500, error: String(err), summonerId: null },
              };
              try {
                wsClient.send(JSON.stringify(statusMsg));
              } catch (e) {
                safeLog("failed to send lcu_status", String(e));
              }
            }
          }
        } catch (e) {
          safeLog("proactive lcu check failed", String(e));
        }
      })();
    }, 250);

    if (lastRendererIdentify) {
      try {
        wsClient.send(
          JSON.stringify({ type: "identify", data: lastRendererIdentify })
        );
      } catch (e) {
        safeLog("ws send renderer identify error", String(e));
      }
    }

    initializeDiscordOnConnect();
  });

  wsClient.on("message", async (msg) => {
    console.log(
      "[electron] 📨 [MAIN] Mensagem WebSocket recebida (raw):",
      msg.toString().substring(0, 200)
    );
    try {
      const json = JSON.parse(msg.toString());
      console.log(
        "[electron] 📨 [MAIN] Mensagem WebSocket parsed, type:",
        json.type
      );
      await handleWebSocketMessage(json);
    } catch (e) {
      safeLog("ws gateway message error", String(e));
    }
  });

  wsClient.on("close", (code, reason) => {
    safeLog(
      "⚠️ [ELECTRON MAIN] WebSocket gateway fechado - code:",
      code,
      "reason:",
      reason && reason.toString()
    );
    stopWebSocketHeartbeat();
    stopIdentityMonitor();
    stopSessionSyncMonitor();
    stopHeartbeat();
    wsClient = null;

    if (isIntentionalDisconnect) {
      safeLog(
        "⏭️ [ELECTRON MAIN] Desconexão intencional, não agendando reconexão"
      );
    } else {
      scheduleWebSocketReconnect(backendBase);
    }
  });

  wsClient.on("error", (err) => {
    safeLog("❌ [ELECTRON MAIN] Erro no WebSocket gateway:", String(err));
    safeLog(
      "❌ [ELECTRON MAIN] Detalhes do erro:",
      JSON.stringify(err, null, 2)
    );
  });
}

// ✅ NOVO: Seleção manual da pasta do League of Legends
async function selectLeagueInstallationPath(mainWindow) {
  try {
    const result = await dialog.showOpenDialog(mainWindow, {
      title: "Selecionar Pasta do League of Legends",
      message: "Escolha a pasta onde está instalado o League of Legends",
      properties: ["openDirectory"],
      defaultPath: "C:/Riot Games/League of Legends",
    });

    if (!result.canceled && result.filePaths.length > 0) {
      const selectedPath = result.filePaths[0];
      const lockfilePath = path.join(selectedPath, "lockfile");

      if (fs.existsSync(lockfilePath)) {
        const userDataPath = app.getPath("userData");
        const configDir = path.join(userDataPath, "lol-config");

        if (!fs.existsSync(configDir)) {
          fs.mkdirSync(configDir, { recursive: true });
        }

        const configPath = path.join(configDir, "league-config.json");
        const config = {
          customLeaguePath: selectedPath,
          lockfilePath: lockfilePath,
          lastUpdated: new Date().toISOString(),
          userId: process.env.USERNAME || "unknown",
        };

        fs.writeFileSync(configPath, JSON.stringify(config, null, 2));
        updateLockfileCandidates(selectedPath);

        safeLog("✅ [Electron] Pasta do League configurada:", selectedPath);

        dialog.showMessageBox(mainWindow, {
          type: "info",
          title: "Configuração Salva",
          message: "Pasta do League of Legends configurada com sucesso!",
          detail: `Caminho: ${selectedPath}\nLockfile: ${lockfilePath}`,
        });

        if (wsClient && wsClient.readyState === WebSocket.OPEN) {
          safeLog("🔄 [Electron] Tentando reconectar com novo caminho...");
          setTimeout(() => {
            checkLockfileAndConnect();
          }, 1000);
        }
      } else {
        dialog.showErrorBox(
          "Erro",
          "Lockfile não encontrado na pasta selecionada!\n\nVerifique se o League of Legends está instalado corretamente nesta pasta."
        );
      }
    }
  } catch (error) {
    safeLog("❌ [Electron] Erro ao selecionar pasta do League:", error);
    dialog.showErrorBox(
      "Erro",
      "Erro ao configurar pasta do League of Legends"
    );
  }
}

// ✅ NOVO: Atualizar lista de candidatos com caminho personalizado
function updateLockfileCandidates(customPath) {
  const customLockfile = path.join(customPath, "lockfile");

  // Remover duplicatas e adicionar caminho personalizado no início
  const allCandidates = [
    customLockfile,
    "C:/Riot Games/League of Legends/lockfile",
    "D:/Riot Games/League of Legends/lockfile",
    "E:/Riot Games/League of Legends/lockfile",
    "F:/Riot Games/League of Legends/lockfile",
    "G:/Riot Games/League of Legends/lockfile",
  ];

  // Remover duplicatas mantendo ordem
  const uniqueCandidates = [...new Set(allCandidates)];

  // Atualizar variável global
  lockfileCandidates = uniqueCandidates;

  safeLog(
    "✅ [Electron] Candidatos de lockfile atualizados:",
    uniqueCandidates
  );
}

// ✅ NOVO: Limpeza apenas do cache local
async function performLocalCacheCleanup(mainWindow) {
  try {
    safeLog("🧹 [Electron] Iniciando limpeza de cache local...");

    // Limpar cache do frontend
    await mainWindow.webContents.executeJavaScript(`
      // Limpar localStorage
      localStorage.clear();
      
      // Limpar sessionStorage
      sessionStorage.clear();
      
      // Limpar cache do navegador
      if ('caches' in globalThis) {
        caches.keys().then(names => {
          names.forEach(name => {
            caches.delete(name);
          });
        });
      }
      
      console.log('🧹 [Frontend] Cache local limpo');
    `);

    // Limpar cache do Electron (dados do usuário se necessário)
    try {
      const userDataPath = app.getPath("userData");
      const tempDir = path.join(userDataPath, "temp");
      if (fs.existsSync(tempDir)) {
        fs.rmSync(tempDir, { recursive: true, force: true });
        safeLog("🧹 [Electron] Cache temporário do Electron limpo");
      }
    } catch (error) {
      safeLog("⚠️ [Electron] Erro ao limpar cache do Electron:", error);
    }

    safeLog("✅ [Electron] Limpeza de cache local concluída");

    // Mostrar confirmação
    dialog.showMessageBox(mainWindow, {
      type: "info",
      title: "Cache Limpo",
      message: "Cache local limpo com sucesso!",
      detail: "localStorage, sessionStorage e cache do navegador foram limpos.",
    });
  } catch (error) {
    safeLog("❌ [Electron] Erro durante limpeza de cache local:", error);
    dialog.showErrorBox("Erro", "Erro ao limpar cache local");
  }
}

// ✅ NOVO: Limpeza completa + revinculação
async function performCompleteRefresh(mainWindow) {
  try {
    safeLog("🧹 [Electron] Iniciando limpeza completa...");

    // 1. Parar monitor de identidade
    stopIdentityMonitor();

    // 2. Limpar cache local primeiro
    await performLocalCacheCleanup(mainWindow);

    // 3. Solicitar limpeza de estado Redis do backend
    if (wsClient && wsClient.readyState === WebSocket.OPEN) {
      const cleanupRequest = {
        type: "clear_player_state",
        source: "electron_main",
        timestamp: Date.now(),
        reason: "complete_refresh",
      };

      wsClient.send(JSON.stringify(cleanupRequest));
      safeLog("🧹 [Electron] Solicitação de limpeza Redis enviada");
    }

    // 4. Aguardar um pouco para limpeza
    await new Promise((resolve) => setTimeout(resolve, 1000));

    // 5. Recarregar página
    mainWindow.reload();

    // 6. Aguardar carregamento e reestabelecer conexão
    setTimeout(async () => {
      if (wsClient && wsClient.readyState === WebSocket.OPEN) {
        safeLog("🔄 [Electron] Reestabelecendo vinculação...");

        // ✅ REIDENTIFICAÇÃO PROATIVA: Após reload completo
        safeLog(
          "🔄 [PROACTIVE-REIDENTIFY] Motivo: Reload completo do app (limpeza de estado)"
        );
        const lockfileInfo = readLockfileInfo();
        if (lockfileInfo) {
          await identifyPlayerToBackend(lockfileInfo);
        }

        // Reiniciar monitor de identidade
        startIdentityMonitor();

        safeLog("✅ [Electron] Limpeza completa e revinculação concluídas");
      }
    }, 3000);
  } catch (error) {
    safeLog("❌ [Electron] Erro durante limpeza completa:", error);
  }
}

// ✅ NOVO: Carregar configuração personalizada do League
function loadLeagueConfig() {
  try {
    // ✅ CARREGAR do diretório do usuário
    const userDataPath = app.getPath("userData");
    const configDir = path.join(userDataPath, "lol-config");
    const configPath = path.join(configDir, "league-config.json");

    if (fs.existsSync(configPath)) {
      const configData = fs.readFileSync(configPath, "utf8");
      const config = JSON.parse(configData);

      if (config.customLeaguePath) {
        safeLog(
          "✅ [Electron] Configuração personalizada carregada:",
          config.customLeaguePath
        );
        safeLog("✅ [Electron] Configuração salva em:", configPath);
        updateLockfileCandidates(config.customLeaguePath);
        return config.customLeaguePath;
      }
    } else {
      safeLog(
        "ℹ️ [Electron] Nenhuma configuração personalizada encontrada em:",
        configPath
      );
    }
  } catch (error) {
    safeLog(
      "⚠️ [Electron] Erro ao carregar configuração personalizada:",
      error
    );
  }
  return null;
}

// ✅ NOVO: Função auxiliar para verificar lockfile e conectar
function checkLockfileAndConnect() {
  try {
    const lockfileInfo = readLockfileInfo();
    if (lockfileInfo) {
      safeLog("🔄 [Electron] Lockfile detectado, reconectando...");
      // Aqui você pode adicionar lógica adicional de reconexão se necessário
    }
  } catch (error) {
    safeLog("❌ [Electron] Erro ao verificar lockfile:", error);
  }
}

async function startApp() {
  try {
    await app.whenReady();
    console.log("[electron] ========== APP READY ==========");
    const isDev =
      process.argv.includes("--dev") || process.env.ELECTRON_DEV === "1";
    console.log("[electron] isDev:", isDev);

    // ✅ NOVO: Carregar configuração personalizada do League
    loadLeagueConfig();

    const frontendUrl = getFrontendUrl();
    const backendUrl = await pickBackendUrl();
    console.log("[electron] Frontend URL:", frontendUrl);
    console.log("[electron] Backend URL:", backendUrl);
    mainWindow = createWindow(frontendUrl, isDev);
    console.log("[electron] Janela criada, iniciando watchers...");
    // start monitoring lockfile and report to backend
    try {
      startLockfileWatcher(backendUrl);
      console.log("[electron] Lockfile watcher iniciado");
      // also start websocket gateway client to backend for LCU RPCs
      try {
        console.log("[electron] *** CHAMANDO startWebSocketGateway ***");
        startWebSocketGateway(backendUrl);
        console.log("[electron] *** startWebSocketGateway RETORNOU ***");
      } catch (err) {
        console.error("[electron] ❌ ERRO no startWebSocketGateway:", err);
        safeLog("websocket gateway failed to start", err);
      }
    } catch (err) {
      console.error("[electron] ❌ ERRO no lockfile watcher:", err);
      safeLog("lockfile watcher failed to start", err);
    }
  } catch (err) {
    safeLog("app.whenReady error", err);
    app.quit();
  }
}

void startApp();

app.on("window-all-closed", () => {
  stopWebSocketHeartbeat(); // Parar heartbeat
  if (wsReconnectTimer) {
    clearTimeout(wsReconnectTimer);
    wsReconnectTimer = null;
  }
  app.quit();
});

// --- Lockfile watcher & reporter -------------------------------------------------
// Parses Riot lockfile format and POSTs LCU config to backend /api/lcu/configure
function parseLockfileContent(content) {
  // expected: <name>:<pid>:<port>:<password>:<protocol>
  const parts = (content || "").trim().split(":");
  if (parts.length >= 5) {
    return {
      name: parts[0],
      pid: parts[1],
      port: Number.parseInt(parts[2], 10) || 0,
      password: parts[3],
      protocol: parts[4],
    };
  }
  return null;
}

function postConfigToBackend(backendBase, cfg) {
  try {
    const url = new URL("/api/lcu/configure", backendBase).toString();
    safeLog("posting LCU config to", url, cfg);

    const body = JSON.stringify({
      host: "127.0.0.1",
      port: cfg.port,
      protocol: cfg.protocol,
      password: cfg.password,
    });
    const parsed = new URL(url);
    const lib = parsed.protocol === "https:" ? https : http;
    const options = {
      method: "POST",
      hostname: parsed.hostname,
      port: parsed.port || (parsed.protocol === "https:" ? 443 : 80),
      path: parsed.pathname + (parsed.search || ""),
      headers: {
        "Content-Type": "application/json",
        "Content-Length": Buffer.byteLength(body, "utf8"),
      },
      timeout: 5000,
    };

    const req = lib.request(options, (res) => {
      let data = "";
      res.on("data", (chunk) => {
        data += chunk;
      });
      res.on("end", () => {
        safeLog("backend response", res.statusCode, data);
      });
    });
    req.on("error", (err) =>
      safeLog("error posting config to backend", String(err))
    );
    req.on("timeout", () => {
      req.destroy();
      safeLog("postConfigToBackend timeout");
    });
    req.write(body);
    req.end();
  } catch (err) {
    safeLog("postConfigToBackend failed", String(err));
  }
}

function startLockfileWatcher(backendBase) {
  const candidates = [
    "C:/Riot Games/League of Legends/lockfile",
    "D:/Riot Games/League of Legends/lockfile",
    "E:/Riot Games/League of Legends/lockfile",
    path.join(
      process.env.LOCALAPPDATA || "",
      "Riot Games",
      "League of Legends",
      "lockfile"
    ),
    path.join(
      process.env.USERPROFILE || "",
      "AppData",
      "Local",
      "Riot Games",
      "League of Legends",
      "lockfile"
    ),
  ];

  let lastSeen = "";

  // handle single candidate path: return true if the path exists (so we should stop searching)
  function handleCandidate(p) {
    if (!p) return false;
    if (!fs.existsSync(p)) return false;
    try {
      const content = fs.readFileSync(p, { encoding: "utf8" });
      if (content && content !== lastSeen) {
        lastSeen = content;
        const parsed = parseLockfileContent(content);
        if (parsed) {
          safeLog("lockfile parsed", parsed);
          postConfigToBackend(backendBase, parsed);

          // ✅ REIDENTIFICAÇÃO PROATIVA: Lockfile detectado pela primeira vez
          safeLog(
            "🔄 [PROACTIVE-REIDENTIFY] Motivo: Lockfile detectado (primeira conexão com LCU)"
          );
          setTimeout(() => {
            identifyPlayerToBackend(parsed);
          }, 2000); // Aguardar 2s para garantir que LCU está pronto

          // ✅ NOVO: Inicializar monitoramento proativo
          setTimeout(() => {
            initializeProactiveMonitoring();
          }, 3000); // Aguardar 3s para garantir que identificação foi enviada
        } else {
          safeLog("lockfile found but could not parse", p);
        }
      }
      return true; // path exists -> stop after first found path
    } catch (err) {
      safeLog("error reading lockfile candidate", p, String(err));
      return false; // error reading this candidate, continue to next
    }
  }

  function probeOnce() {
    for (const p of candidates) {
      if (handleCandidate(p)) return;
    }
  }

  // initial probe
  probeOnce();

  // poll every 5 seconds; fs.watch on this path can be flaky across permissions and Windows paths
  const iv = setInterval(probeOnce, 5000);

  // stop when app quits
  app.on("will-quit", () => {
    clearInterval(iv);

    // ✅ NOVO: Limpar conexão Redis e desabilitar logs unificados
    if (redisSubscriber) {
      redisSubscriber.quit();
      safeLog("📋 [Player-Sessions] [UNIFIED-LOGS] Conexão Redis encerrada");
    }
    unifiedLogsEnabled = false;
    safeLog(
      "📋 [Player-Sessions] [UNIFIED-LOGS] Logs unificados desabilitados"
    );
  });

  safeLog("lockfile watcher started, probing candidates", candidates);
}

// -------------------------------------------------------------------------------

// --- WebSocket gateway client ---------------------------------------------------
async function startWebSocketGateway(backendBase) {
  // Log direto para garantir que aparece mesmo se safeLog falhar
  console.log("[electron] === startWebSocketGateway CHAMADO ===");
  console.log("[electron] backendBase:", backendBase);

  try {
    // ✅ CRÍTICO: Fechar conexão anterior se existir para evitar duplicatas
    if (wsClient) {
      const previousState = wsClient.readyState;
      console.log(
        `[electron] ⚠️ Fechando conexão WebSocket anterior (state: ${previousState})`
      );
      safeLog(
        `⚠️ [ELECTRON MAIN] Fechando conexão WebSocket anterior antes de criar nova (state: ${previousState})`
      );

      // ✅ CRÍTICO: Marcar como desconexão intencional para evitar reconexão automática
      isIntentionalDisconnect = true;

      try {
        // Remover listeners para evitar reconexão recursiva
        wsClient.removeAllListeners();

        // Fechar conexão apenas se não estiver já fechada
        if (
          previousState !== WebSocket.CLOSED &&
          previousState !== WebSocket.CLOSING
        ) {
          wsClient.close(1000, "new-connection");
        }
      } catch (closeError) {
        console.error(
          "[electron] ❌ Erro ao fechar conexão anterior:",
          closeError
        );
      }

      wsClient = null;

      // ✅ Aguardar um momento para garantir que a conexão foi totalmente fechada
      await new Promise((resolve) => setTimeout(resolve, 100));

      // ✅ Resetar flag após fechar
      isIntentionalDisconnect = false;
    }

    // backendBase is like http://localhost:8080/ -> ws url replace protocol
    const parsed = new URL(backendBase);
    const wsProtocol = parsed.protocol === "https:" ? "wss:" : "ws:";
    // ✅ NOVO: PRÉ-GERAR customSessionId ANTES de conectar
    // Isso dá ao Electron controle total sobre sua identidade
    let preGeneratedCustomSessionId = null;
    let preGeneratedSummonerName = null;
    try {
      const summonerData = await performLcuRequest(
        "GET",
        "/lol-summoner/v1/current-summoner"
      );
      if (summonerData && summonerData.gameName && summonerData.tagLine) {
        const fullName = `${summonerData.gameName}#${summonerData.tagLine}`;
        preGeneratedCustomSessionId = buildCustomSessionId(fullName);
        preGeneratedSummonerName = fullName;

        safeLog(
          "🎯 [ELECTRON] CustomSessionId PRÉ-GERADO:",
          preGeneratedCustomSessionId
        );
        safeLog("   Summoner:", fullName);
      }
    } catch (err) {
      safeLog("⚠️ [ELECTRON] Não foi possível pré-gerar customSessionId (LCU pode estar desconectado)");
    }

    // ✅ CORREÇÃO: Usar /api/ws que tem CoreWebSocketHandler com suporte a register_lcu_connection
    // ✅ NOVO: Incluir customSessionId como query parameter se disponível
    let wsUrl =
      wsProtocol +
      "//" +
      parsed.hostname +
      (parsed.port ? ":" + parsed.port : "") +
      "/api/ws";
    
    const wsParams = [];
    if (preGeneratedCustomSessionId) {
      wsParams.push(`customSessionId=${encodeURIComponent(preGeneratedCustomSessionId)}`);
    }
    if (preGeneratedSummonerName) {
      wsParams.push(`summonerName=${encodeURIComponent(preGeneratedSummonerName)}`);
    }
    if (wsParams.length > 0) {
      wsUrl += `?${wsParams.join("&")}`;
      safeLog("🔗 [ELECTRON] WebSocket URL com params:", wsUrl);
    }

    console.log("[electron] 🔌 WebSocket URL construída:", wsUrl);
    safeLog(
      "🔌 [ELECTRON MAIN] Tentando conectar WebSocket gateway em:",
      wsUrl
    );

    wsClient = new WebSocket(wsUrl, {
      headers: {
        // ✅ CORREÇÃO: Adicionar User-Agent para identificar o Electron
        "User-Agent": "LoL-Matchmaking-Electron/1.0.0",
        // ✅ NOVO: Enviar customSessionId também no header como backup
        ...(preGeneratedCustomSessionId
          ? { "X-Custom-Session-Id": preGeneratedCustomSessionId }
          : {}),
        // optional auth token for backend (set BACKEND_GATEWAY_TOKEN env)
        ...(process.env.BACKEND_GATEWAY_TOKEN
          ? { Authorization: "Bearer " + process.env.BACKEND_GATEWAY_TOKEN }
          : {}),
      },
    });

    wsClient.on("open", () => {
      safeLog("✅ [ELECTRON MAIN] WebSocket gateway conectado:", wsUrl);
      resetWebSocketReconnect(); // Reset tentativas de reconexão
      startWebSocketHeartbeat(); // Iniciar heartbeat

      // ✅ NOVO: Iniciar monitores de sincronização e heartbeat
      startSessionSyncMonitor(); // Monitor de sincronização (60s)
      startHeartbeat(); // Heartbeat com dados atualizados (30s)
      // send a register/identify message
      const info = readLockfileInfo();
      const register = {
        type: "identify",
        playerId: process.env.ELECTRON_CLIENT_ID || "electron-client",
        data: { lockfile: info },
      };
      try {
        wsClient.send(JSON.stringify(register));
      } catch (e) {
        safeLog("ws send register error", String(e));
      }
      // Proactive LCU status check: perform a quick /lol-summoner/v1/current-summoner
      // and inform backend so it can mark the gateway as having a working LCU.
      setTimeout(() => {
        (async () => {
          try {
            if (info) {
              try {
                const result = await performLcuRequest(
                  "GET",
                  "/lol-summoner/v1/current-summoner"
                );

                // ✅ CRÍTICO: Construir displayName e summonerName se vierem vazios do LCU
                if (
                  result &&
                  typeof result === "object" &&
                  result.gameName &&
                  result.tagLine
                ) {
                  const fullName = `${result.gameName}#${result.tagLine}`;
                  if (!result.displayName || result.displayName === "") {
                    result.displayName = fullName;
                  }
                  if (!result.summonerName || result.summonerName === "") {
                    result.summonerName = fullName;
                  }
                }

                safeLog("proactive lcu current-summoner ->", result);

                // ✅ NOVO: Enviar identify com summonerName para configurar LCU no banco
                if (
                  result &&
                  typeof result === "object" &&
                  result.gameName &&
                  result.tagLine
                ) {
                  const summonerName =
                    result.displayName ||
                    `${result.gameName}#${result.tagLine}`;
                  const identifyWithSummoner = {
                    type: "identify",
                    playerId:
                      process.env.ELECTRON_CLIENT_ID || "electron-client",
                    summonerName: summonerName,
                    data: {
                      lockfile: info,
                      gameName: result.gameName,
                      tagLine: result.tagLine,
                    },
                  };
                  try {
                    wsClient.send(JSON.stringify(identifyWithSummoner));
                    safeLog(
                      `✅ Identify com summonerName enviado: ${summonerName}`
                    );
                  } catch (e) {
                    safeLog(
                      "❌ Erro ao enviar identify com summonerName",
                      String(e)
                    );
                  }

                  // ✅ NOVO: Registrar conexão LCU no registry para roteamento multi-player
                  const registerLcuConnection = {
                    type: "register_lcu_connection",
                    summonerName: summonerName,
                    port: info.port,
                    authToken: info.password,
                    protocol: info.protocol || "https",
                    profileIconId: result.profileIconId || null, // ✅ NOVO: Incluir profileIconId do LCU
                    puuid: result.puuid || null, // ✅ NOVO: Incluir puuid
                    summonerId: result.summonerId || null, // ✅ NOVO: Incluir summonerId
                  };
                  try {
                    wsClient.send(JSON.stringify(registerLcuConnection));
                    safeLog(
                      `🎯 LCU connection registrada para ${summonerName} (profileIcon: ${
                        result.profileIconId || "N/A"
                      })`
                    );
                  } catch (e) {
                    safeLog("❌ Erro ao registrar LCU connection", String(e));
                  }
                }

                // attempt to extract a stable summoner identifier so backend can mark the gateway as connected
                let summonerId = null;
                try {
                  if (result) {
                    if (typeof result === "object") {
                      summonerId =
                        result.summonerId ||
                        result.id ||
                        result.puuid ||
                        result.accountId ||
                        result.displayName ||
                        null;
                    } else if (typeof result === "string") {
                      // sometimes the API returns a bare string; try to parse
                      try {
                        const parsed = JSON.parse(result);
                        if (parsed && typeof parsed === "object")
                          summonerId =
                            parsed.summonerId ||
                            parsed.id ||
                            parsed.puuid ||
                            parsed.accountId ||
                            parsed.displayName ||
                            null;
                      } catch (e) {
                        logInternalError("summonerId parse failed", e);
                      }
                    }
                  }
                } catch (e) {
                  safeLog("extract summoner id failed", String(e));
                }

                // ensure body contains a stable summonerId field at top-level so backend can extract it
                const bodyForBackend =
                  result && typeof result === "object"
                    ? { ...result }
                    : { raw: result };
                if (summonerId) bodyForBackend.summonerId = summonerId;
                const statusMsg = {
                  type: "lcu_status",
                  data: {
                    status: 200,
                    body: bodyForBackend,
                    summonerId: summonerId,
                  },
                };
                wsClient.send(JSON.stringify(statusMsg));
              } catch (err) {
                const statusMsg = {
                  type: "lcu_status",
                  data: { status: 500, error: String(err), summonerId: null },
                };
                try {
                  wsClient.send(JSON.stringify(statusMsg));
                } catch (e) {
                  safeLog("failed to send lcu_status", String(e));
                }
              }
            }
          } catch (e) {
            safeLog("proactive lcu check failed", String(e));
          }
        })();
      }, 250);
      // if we have a pending identify from renderer, send it
      if (lastRendererIdentify) {
        try {
          wsClient.send(
            JSON.stringify({ type: "identify", data: lastRendererIdentify })
          );
        } catch (e) {
          safeLog("ws send renderer identify error", String(e));
        }
      }

      // Initialize Discord bot after WebSocket connection
      initializeDiscordOnConnect();
    });

    wsClient.on("message", async (msg) => {
      console.log(
        "[electron] 📨 [MAIN] Mensagem WebSocket recebida (raw):",
        msg.toString().substring(0, 200)
      );
      try {
        const json = JSON.parse(msg.toString());
        console.log(
          "[electron] 📨 [MAIN] Mensagem WebSocket parsed, type:",
          json.type
        );

        await handleWebSocketMessage(json);
      } catch (e) {
        safeLog("ws gateway message error", String(e));
      }
    });

    wsClient.on("close", (code, reason) => {
      safeLog(
        "⚠️ [ELECTRON MAIN] WebSocket gateway fechado - code:",
        code,
        "reason:",
        reason && reason.toString()
      );
      stopWebSocketHeartbeat(); // Parar heartbeat original
      stopIdentityMonitor(); // Parar monitor de identidade
      stopSessionSyncMonitor(); // ✅ NOVO: Parar monitor de sincronização
      stopHeartbeat(); // ✅ NOVO: Parar heartbeat com dados
      wsClient = null;

      // ✅ CRÍTICO: Só agendar reconexão se NÃO for uma desconexão intencional
      if (isIntentionalDisconnect) {
        safeLog(
          "⏭️ [ELECTRON MAIN] Desconexão intencional, não agendando reconexão"
        );
      } else {
        scheduleWebSocketReconnect(backendBase);
      }
    });
    wsClient.on("error", (err) => {
      safeLog("❌ [ELECTRON MAIN] Erro no WebSocket gateway:", String(err));
      safeLog(
        "❌ [ELECTRON MAIN] Detalhes do erro:",
        JSON.stringify(err, null, 2)
      );
    });
  } catch (err) {
    safeLog("startWebSocketGateway error", String(err));
  }
}

const SKIP_REIDENTIFICATION_EVENTS = new Set([
  "electron_identified",
  "player_identified",
  "player_session_updated",
  "session_sync_confirmed",
  "session_sync_status",
  "queue_status",
  "queue_update",
  "queue_timer_update",
  "queue_entry_requested",
  "queue_entry_request",
  "player_joined_queue",
  "player_left_queue",
  "match_found",
  "match_ready",
  "acceptance_progress",
  "acceptance_timer",
  "all_players_accepted",
  "player_accepted",
  "player_declined",
  "draft_starting",
  "draft_started",
  "draft_update",
  "draft_updated",
  "draft_cancelled",
  "pick_completed",
  "ban_completed",
  "draft_timer_update",
  "draft_phase_changed",
  "draft_confirmation_updated",
  "final_draft_confirmed",
  "game_starting",
  "game_started",
  "game_in_progress",
  "game_update",
  "game_cancelled",
  "game_ended",
  "winner_modal",
  "vote_winner",
  "match_result",
  "match_ended",
  "match_cancelled",
  "queue_cancelled",
  "discord_users",
  "discord_status",
  "discord_channel_change",
  "discord_connected",
  "discord_disconnected",
  "lcu_status_ack",
  "lcu_connected",
  "lcu_disconnected",
  "lcu_summoner_updated",
  "request_identity_confirmation",
  "request_identity_verification",
  "request_lcu_identification",
  "spectator_mode_enabled",
  "spectator_mode_disabled",
  "spectator_data",
  "unknown",
  "error",
  "ping",
  "pong",
  "heartbeat",
  "connection_status",
]);

const IGNORED_IDENTITY_EVENTS = {
  request_identity_confirmation:
    "   Motivo: Electron gerencia identificação PROATIVAMENTE (não aceita solicitações forçadas)",
  queue_entry_requested:
    "   Motivo: Sessão já está ativa - backend tem customSessionId vinculado",
  request_identity_verification:
    "   Motivo: Backend NÃO DEVE solicitar identificação - Electron gerencia proativamente",
};

async function handleWebSocketMessage(json) {
  const handler = WEB_SOCKET_HANDLERS.get(json.type);
  if (handler) {
    await handler(json);
    return;
  }
  handleUnclassifiedWebSocketMessage(json);
}

function handleUnclassifiedWebSocketMessage(json) {
  if (SKIP_REIDENTIFICATION_EVENTS.has(json.type)) {
    return;
  }

  safeLog(
    `⚠️ [Player-Sessions] Evento '${json.type}' NÃO está na lista de skip - verificando se requer reidentificação...`
  );
  checkAndRebindOnSummonerEvent(json.type || "unknown", json);
}

async function handleLcuRequestMessage(json) {
  console.log(
    "[electron] 🎯 [MAIN] LCU REQUEST recebido!",
    json.id,
    json.method,
    json.path
  );
  safeLog("ws gateway received lcu_request", json.id, json.method, json.path);
  try {
    safeLog("ws gateway calling performLcuRequest for", json.path);
    const result = await performLcuRequest(
      json.method || "GET",
      json.path,
      json.body
    );
    safeLog(
      "ws gateway performLcuRequest success for",
      json.path,
      "result type:",
      typeof result
    );
    const resp = { type: "lcu_response", id: json.id, status: 200, body: result };
    wsClient.send(JSON.stringify(resp));
    safeLog("ws gateway sent lcu_response for", json.id);
  } catch (err) {
    safeLog("lcu_request handler error", String(err));
    const resp = { type: "lcu_response", id: json.id, status: 500, error: String(err) };
    wsClient.send(JSON.stringify(resp));
    safeLog("ws gateway sent lcu_response error for", json.id);
  }
}

async function handleDiscordRequestMessage(json) {
  safeLog("ws gateway received discord_request", json.id, json.method, json.path);
  try {
    const result = await performDiscordRequest(
      json.method || "GET",
      json.path,
      json.body
    );
    safeLog(
      "ws gateway performDiscordRequest success for",
      json.path,
      "result type:",
      typeof result
    );
    const resp = {
      type: "discord_response",
      id: json.id,
      status: 200,
      body: result,
    };
    wsClient.send(JSON.stringify(resp));
    safeLog("ws gateway sent discord_response for", json.id);
  } catch (err) {
    safeLog("discord_request handler error", String(err));
    const resp = {
      type: "discord_response",
      id: json.id,
      status: 500,
      error: String(err),
    };
    wsClient.send(JSON.stringify(resp));
    safeLog("ws gateway sent discord_response error for", json.id);
  }
}

async function handleDiscordStatusMessage() {
  safeLog("ws gateway received get_discord_status");
  try {
    const status = await getDiscordStatus();
    wsClient.send(JSON.stringify({ type: "discord_status", data: status }));
    safeLog("ws gateway sent discord_status");
  } catch (err) {
    safeLog("get_discord_status error", String(err));
    wsClient.send(
      JSON.stringify({
        type: "discord_status",
        data: { isConnected: false, error: String(err) },
      })
    );
  }
}

async function handleDiscordUsersOnlineMessage() {
  safeLog("ws gateway received get_discord_users_online");
  try {
    const users = await getDiscordUsersOnline();
    wsClient.send(JSON.stringify({ type: "discord_users_online", users }));
    safeLog("ws gateway sent discord_users_online", users.length, "users");
  } catch (err) {
    safeLog("get_discord_users_online error", String(err));
    wsClient.send(
      JSON.stringify({
        type: "discord_users_online",
        users: [],
        error: String(err),
      })
    );
  }
}

async function handleConfirmIdentityMessage(json, isCritical) {
  const logPrefix = isCritical
    ? "ws gateway received confirm_identity_critical - ação crítica:"
    : "ws gateway received confirm_identity";
  if (isCritical) {
    safeLog(logPrefix, json.actionType);
  } else {
    safeLog(logPrefix);
  }

  try {
    const summoner = await performLcuRequest(
      "GET",
      "/lol-summoner/v1/current-summoner"
    );
    const response = {
      type: isCritical ? "identity_confirmed_critical" : "identity_confirmed",
      requestId: json.id,
      summonerName: `${summoner.gameName}#${summoner.tagLine}`,
      puuid: summoner.puuid,
      summonerId: summoner.summonerId,
      timestamp: Date.now(),
      ...(isCritical ? { actionType: json.actionType } : {}),
    };
    wsClient.send(JSON.stringify(response));
    safeLog(
      isCritical
        ? "✅ [Electron] Identidade CRÍTICA confirmada:"
        : "✅ [Electron] Identidade confirmada:",
      response.summonerName,
      isCritical ? "para ação:" : "",
      isCritical ? json.actionType : ""
    );
  } catch (err) {
    safeLog(
      isCritical
        ? "❌ [Electron] Erro ao confirmar identidade CRÍTICA:"
        : "❌ [Electron] Erro ao confirmar identidade:",
      err
    );
    wsClient.send(
      JSON.stringify({
        type: "identity_confirmation_failed",
        requestId: json.id,
        error: "LCU_DISCONNECTED",
      })
    );
  }
}

function handleSessionMigratedMessage(json) {
  safeLog(
    `✅ [Electron] Backend confirmou migração de sessão: ${json.oldSessionId} → ${json.newSessionId}`
  );
  if (lastKnownCustomSessionId) {
    safeLog(`✅ [Electron] Sessão customizada ativa: ${lastKnownCustomSessionId}`);
  }
}

function handleSessionMigrationFailedMessage(json) {
  safeLog(`❌ [Electron] Falha na migração de sessão: ${json.error}`);
}

function handleActiveSessionsListMessage(json) {
  safeLog("📋 [Player-Sessions] ===== LISTA DE SESSÕES ATIVAS =====");
  safeLog("📋 [Player-Sessions] Total de sessões:", json.totalSessions);
  safeLog("📋 [Player-Sessions] Sessões identificadas:", json.identifiedSessions);
  safeLog("📋 [Player-Sessions] Sessões locais:", json.localSessions);

  if (json.sessions && json.sessions.length > 0) {
    safeLog("📋 [Player-Sessions] === DETALHES DAS SESSÕES ===");
    json.sessions.forEach((session, index) => {
      safeLog(`📋 [Player-Sessions] Sessão ${index + 1}:`);
      safeLog(`📋 [Player-Sessions]   - Session ID: ${session.sessionId}`);
      safeLog(
        `📋 [Player-Sessions]   - Summoner: ${session.summonerName || "N/A"}`
      );
      safeLog(`📋 [Player-Sessions]   - PUUID: ${session.puuid || "N/A"}`);
      safeLog(
        `📋 [Player-Sessions]   - Conectado em: ${session.connectedAt || "N/A"}`
      );
      safeLog(
        `📋 [Player-Sessions]   - Última atividade: ${session.lastActivity || "N/A"}`
      );
      safeLog(`📋 [Player-Sessions]   - IP: ${session.ip || "N/A"}`);
      safeLog(
        `📋 [Player-Sessions]   - User Agent: ${session.userAgent || "N/A"}`
      );
    });
  } else {
    safeLog("📋 [Player-Sessions] Nenhuma sessão identificada encontrada");
  }
  safeLog("📋 [Player-Sessions] ===================================");
}

function handlePlayerSessionLogsEnabledMessage(json) {
  safeLog(
    "✅ [Player-Sessions] [UNIFIED-LOGS] Logs [Player-Sessions] habilitados com sucesso!"
  );
  safeLog(`✅ [Player-Sessions] [UNIFIED-LOGS] SessionId: ${json.sessionId}`);
}

function handlePlayerSessionLogsErrorMessage(json) {
  safeLog(
    "❌ [Player-Sessions] [UNIFIED-LOGS] Erro ao habilitar logs unificados:",
    json.error
  );
}

function handleIgnoredIdentityEvent(json) {
  safeLog(`⚠️ [Player-Sessions] [ELECTRON] Evento IGNORADO: ${json.type}`);
  const reason = IGNORED_IDENTITY_EVENTS[json.type];
  if (reason) {
    safeLog(reason);
  }
}

async function handleDraftStartedMessage(json) {
  safeLog(
    "🎮 [ELECTRON MAIN] draft_started recebido no wsClient.on('message') - chamando handleDraftStartedEvent"
  );
  await handleDraftStartedEvent(json);
}

function handleQueueStatusMessage(json) {
  safeLog("📊 [Queue] queue_status recebido:", json);
  if (mainWindow && mainWindow.webContents) {
    mainWindow.webContents.send("queue-status", json);
    safeLog("✅ [Queue] queue_status enviado para frontend via IPC");
  }
}

function handleQueueUpdateMessage(json) {
  safeLog("📊 [Queue] queue_update recebido:", json);
  if (mainWindow && mainWindow.webContents) {
    mainWindow.webContents.send("queue-update", json);
    safeLog("✅ [Queue] queue_update enviado para frontend via IPC");
  }
}

function handleBackendConnectionSuccessMessage(json) {
  safeLog("🔌 [Connection] backend_connection_success recebido:", json);
  if (mainWindow && mainWindow.webContents) {
    mainWindow.webContents.send("backend-connection", json);
    safeLog("✅ [Connection] backend-connection enviado para frontend via IPC");
  }
}

function handlePlayerSessionUpdatedMessage(json) {
  safeLog("🔔 [Session] player_session_updated recebido:", json);
  if (mainWindow && mainWindow.webContents) {
    mainWindow.webContents.send("player-session-update", json);
    safeLog("✅ [Session] player-session-update enviado para frontend via IPC");
  }
}

function handleLcuStatusAckMessage(json) {
  safeLog("🔌 [LCU] lcu_status_ack recebido:", json);
  if (mainWindow && mainWindow.webContents) {
    mainWindow.webContents.send("lcu-status", json.data || json);
  }
}

function handleLcuConnectedMessage(json) {
  safeLog("🔌 [LCU] lcu_connected recebido:", json);
  if (mainWindow && mainWindow.webContents) {
    mainWindow.webContents.send("lcu-connected", json.summoner || json.data || json);
    mainWindow.webContents.send("lcu-status", {
      isConnected: true,
      summoner: json.summoner || json.data || json,
      gameflowPhase: json.gameflowPhase || json.phase,
    });
  }
}

function handleLcuDisconnectedMessage(json) {
  safeLog("🔌 [LCU] lcu_disconnected recebido:", json);
  if (mainWindow && mainWindow.webContents) {
    mainWindow.webContents.send("lcu-disconnected");
    mainWindow.webContents.send("lcu-status", {
      isConnected: false,
      summoner: null,
    });
  }
}

function handleLcuSummonerUpdatedMessage(json) {
  safeLog("🔌 [LCU] lcu_summoner_updated recebido:", json);
  if (mainWindow && mainWindow.webContents) {
    mainWindow.webContents.send("lcu-status", {
      isConnected: true,
      summoner: json.summoner || json.data || json,
      gameflowPhase: json.gameflowPhase || json.phase,
    });
  }
}

function handleSessionSyncStatusMessage(json) {
  handleSessionSyncStatus(json);
}

function handleSessionSyncConfirmedMessage(json) {
  safeLog("✅ [Session Sync] Backend confirmou sincronização:", json.data);
}

function handleDeprecatedQueueEntryRequestMessage() {
  safeLog(
    "⚠️ [Player-Sessions] [ELECTRON] Evento DEPRECIADO: queue_entry_request - IGNORANDO"
  );
}

const WEB_SOCKET_HANDLERS = new Map([
  ["lcu_request", handleLcuRequestMessage],
  ["discord_request", handleDiscordRequestMessage],
  ["get_discord_status", handleDiscordStatusMessage],
  ["get_discord_users_online", handleDiscordUsersOnlineMessage],
  ["confirm_identity", (json) => handleConfirmIdentityMessage(json, false)],
  ["confirm_identity_critical", (json) => handleConfirmIdentityMessage(json, true)],
  ["session_migrated", handleSessionMigratedMessage],
  ["session_migration_failed", handleSessionMigrationFailedMessage],
  ["active_sessions_list", handleActiveSessionsListMessage],
  ["player_session_log", (json) => displayUnifiedLog(json)],
  ["player_session_logs_enabled", handlePlayerSessionLogsEnabledMessage],
  ["player_session_logs_error", handlePlayerSessionLogsErrorMessage],
  ["request_identity_confirmation", handleIgnoredIdentityEvent],
  ["queue_entry_requested", handleIgnoredIdentityEvent],
  ["request_identity_verification", handleIgnoredIdentityEvent],
  ["match_found", handleMatchFoundEvent],
  ["draft_started", handleDraftStartedMessage],
  ["draft_starting", handleDraftStartedEvent],
  ["game_in_progress", handleGameInProgressEvent],
  ["match_cancelled", handleMatchCancelledEvent],
  ["acceptance_timer", handleAcceptanceTimerEvent],
  ["acceptance_progress", handleAcceptanceProgressEvent],
  ["reconnect_check", handleReconnectCheckEvent],
  ["restore_active_match", handleRestoreActiveMatchEvent],
  ["draft_timer", handleDraftTimerEvent],
  ["draft_update", handleDraftUpdateEvent],
  ["draft_updated", handleDraftUpdatedEvent],
  ["pick_champion", handlePickChampionEvent],
  ["ban_champion", handleBanChampionEvent],
  ["draft_confirmed", handleDraftConfirmedEvent],
  ["draft_confirmation_update", handleDraftConfirmationUpdateEvent],
  ["game_started", handleGameStartedEvent],
  ["winner_modal", handleWinnerModalEvent],
  ["vote_winner", handleVoteWinnerEvent],
  ["match_vote_progress", handleMatchVoteProgressEvent],
  ["match_vote_update", handleMatchVoteUpdateEvent],
  ["spectator_muted", handleSpectatorMutedEvent],
  ["spectator_unmuted", handleSpectatorUnmutedEvent],
  ["draft_cancelled", handleDraftCancelledEvent],
  ["game_cancelled", handleGameCancelledEvent],
  ["queue_status", handleQueueStatusMessage],
  ["queue_update", handleQueueUpdateMessage],
  ["backend_connection_success", handleBackendConnectionSuccessMessage],
  ["player_session_updated", handlePlayerSessionUpdatedMessage],
  ["lcu_status_ack", handleLcuStatusAckMessage],
  ["lcu_connected", handleLcuConnectedMessage],
  ["lcu_disconnected", handleLcuDisconnectedMessage],
  ["lcu_summoner_updated", handleLcuSummonerUpdatedMessage],
  ["session_sync_status", handleSessionSyncStatusMessage],
  ["session_sync_confirmed", handleSessionSyncConfirmedMessage],
  ["queue_entry_request", handleDeprecatedQueueEntryRequestMessage],
]);

// shared ws client reference and last identify from renderer
let wsClient = null;
let lastRendererIdentify = null;
let wsReconnectAttempts = 0;

// ✅ NOVO: Flag para logs unificados habilitados
let unifiedLogsEnabled = false;

// ✅ CRÍTICO: Flag para evitar reconexão durante troca intencional de conexão
let isIntentionalDisconnect = false;
let redisSubscriber = null;
let wsReconnectTimer = null;
let wsHeartbeatTimer = null;
const WS_MAX_RECONNECT_ATTEMPTS = 10;
const WS_BASE_BACKOFF_MS = 2000; // 2 segundos
const WS_MAX_BACKOFF_MS = 60000; // 1 minuto
const WS_HEARTBEAT_INTERVAL = 60000; // 60 segundos

// ✅ NOVO: Variáveis para identificação automática
let lastKnownPuuid = null;
let lastKnownSummoner = null;
let lastKnownCustomSessionId = null;
let identityMonitorTimer = null;

// ✅ NOVO: Variáveis para configuração personalizada do League
let lockfileCandidates = [
  "C:/Riot Games/League of Legends/lockfile",
  "D:/Riot Games/League of Legends/lockfile",
  "E:/Riot Games/League of Legends/lockfile",
  path.join(
    process.env.LOCALAPPDATA || "",
    "Riot Games",
    "League of Legends",
    "lockfile"
  ),
  path.join(
    process.env.USERPROFILE || "",
    "AppData",
    "Local",
    "Riot Games",
    "League of Legends",
    "lockfile"
  ),
];

// Discord integration
let discordBot = null;
let discordChannelId = null;
let discordUsers = [];
let discordStatus = {
  isConnected: false,
  botUsername: null,
  channelName: null,
};

// ✅ NOVO: Variável para controlar cooldown de reidentificação
let lastIdentificationTime = 0;
const IDENTIFICATION_COOLDOWN_MS = 5000; // 5 segundos entre reidentificações

// ✅ NOVO: Função proativa para enviar identificação LCU com cooldown
async function sendProactiveIdentification(reason) {
  try {
    // ✅ CRÍTICO: Verificar cooldown para evitar reidentificações excessivas
    const now = Date.now();
    const timeSinceLastIdentification = now - lastIdentificationTime;

    if (timeSinceLastIdentification < IDENTIFICATION_COOLDOWN_MS) {
      const remainingCooldown = Math.ceil(
        (IDENTIFICATION_COOLDOWN_MS - timeSinceLastIdentification) / 1000
      );
      safeLog(
        `⏳ [Player-Sessions] [ELECTRON] Reidentificação bloqueada por cooldown (${remainingCooldown}s restantes). Motivo ignorado: ${reason}`
      );
      return; // Bloquear reidentificação
    }

    safeLog(
      "🔗 [Player-Sessions] [ELECTRON] Enviando identificação proativa (motivo: " +
        reason +
        ")"
    );

    const lockfileInfo = readLockfileInfo();
    if (lockfileInfo) {
      lastIdentificationTime = now; // Atualizar timestamp ANTES de enviar
      await identifyPlayerToBackend(lockfileInfo);
      safeLog(
        "✅ [Player-Sessions] [ELECTRON] Identificação proativa enviada com sucesso"
      );
    } else {
      safeLog(
        "❌ [Player-Sessions] [ELECTRON] Lockfile não encontrado para identificação proativa"
      );
    }
  } catch (error) {
    safeLog(
      "❌ [Player-Sessions] [ELECTRON] Erro na identificação proativa:",
      error
    );
  }
}

// ✅ NOVO: Sistema de monitoramento proativo de eventos summonerName#tagline
let currentSummonerInfo = null;
let proactiveMonitoringEnabled = false;

// ✅ NOVO: Inicializar monitoramento proativo
function initializeProactiveMonitoring() {
  try {
    safeLog(
      "🔗 [Player-Sessions] [ELECTRON] Inicializando monitoramento proativo..."
    );

    // Buscar informações do summoner atual
    const lockfileInfo = readLockfileInfo();
    if (lockfileInfo) {
      performLcuRequest("GET", "/lol-summoner/v1/current-summoner")
        .then((summoner) => {
          currentSummonerInfo = {
            summonerName: summoner.displayName,
            gameName: summoner.gameName,
            tagLine: summoner.tagLine,
            puuid: summoner.puuid,
            summonerId: summoner.summonerId,
          };

          safeLog(
            "🔗 [Player-Sessions] [ELECTRON] Monitoramento proativo ativo para: " +
              currentSummonerInfo.summonerName
          );
          proactiveMonitoringEnabled = true;
        })
        .catch((error) => {
          safeLog(
            "❌ [Player-Sessions] [ELECTRON] Erro ao inicializar monitoramento proativo:",
            error
          );
        });
    }
  } catch (error) {
    safeLog(
      "❌ [Player-Sessions] [ELECTRON] Erro ao inicializar monitoramento proativo:",
      error
    );
  }
}

// ✅ NOVO: Verificar se evento envolve summoner atual e revincular
function checkAndRebindOnSummonerEvent(eventType, eventData) {
  if (!proactiveMonitoringEnabled || !currentSummonerInfo) {
    // Log apenas em debug para não poluir logs
    return false;
  }

  try {
    // Verificar se o evento menciona o summoner atual
    const summonerMentioned = checkSummonerMention(eventData);

    if (summonerMentioned) {
      safeLog(
        "🔗 [Player-Sessions] [PROACTIVE-MONITOR] Evento '" +
          eventType +
          "' menciona summoner atual (" +
          currentSummonerInfo.summonerName +
          ") - revinculando..."
      );
      sendProactiveIdentification("event_" + eventType);
      return true;
    } else {
      // Log apenas quando evento não menciona (para debug)
      // safeLog("🔍 [Player-Sessions] [PROACTIVE-MONITOR] Evento '" + eventType + "' NÃO menciona summoner atual - ignorando");
    }
  } catch (error) {
    safeLog(
      "❌ [Player-Sessions] [PROACTIVE-MONITOR] Erro ao verificar evento summoner:",
      error
    );
  }

  return false;
}

// ✅ NOVO: Verificar se dados mencionam o summoner atual DE FORMA ESPECÍFICA
// ⚠️ IMPORTANTE: Apenas reidentificar se o evento é DIRECIONADO ao jogador,
// não se apenas menciona ele em uma lista de jogadores
function checkSummonerMention(data) {
  if (!data || !currentSummonerInfo) {
    return false;
  }

  try {
    // ✅ CORREÇÃO: Verificar campos ESPECÍFICOS que indicam que o evento é para este jogador
    // NÃO fazer busca genérica no JSON inteiro (causa falsos positivos)
    
    // 1. Verificar se há campo "summonerName" ou "playerId" no nível raiz
    if (data.summonerName || data.playerId || data.targetPlayer) {
      const targetName = (data.summonerName || data.playerId || data.targetPlayer || "").toLowerCase();
      const currentName = currentSummonerInfo.summonerName.toLowerCase();
      const currentGameName = currentSummonerInfo.gameName.toLowerCase();
      
      return targetName === currentName || targetName === currentGameName;
    }
    
    // 2. Verificar se há campo "puuid" específico
    if (data.puuid) {
      return data.puuid.toLowerCase() === currentSummonerInfo.puuid.toLowerCase();
    }
    
    // 3. Se não há campos específicos, NÃO reidentificar
    // (evita falsos positivos em listas de jogadores)
    return false;
  } catch (error) {
    logInternalError("checkSummonerMention failed", error);
    return false;
  }
}

// ✅ NOVO: Verificar se a solicitação é para este jogador (LÓGICA CORRETA)
async function verifyIfRequestIsForThisPlayer(requestedSummonerName) {
  try {
    // Verificar se temos informações do summoner atual
    if (!currentSummonerInfo) {
      safeLog(
        "⚠️ [Player-Sessions] [ELECTRON] Nenhuma informação de summoner atual disponível"
      );
      return false;
    }

    // Buscar summoner atual do LCU
    const summoner = await performLcuRequest(
      "GET",
      "/lol-summoner/v1/current-summoner"
    );

    if (!summoner || !summoner.gameName || !summoner.tagLine) {
      safeLog("⚠️ [Player-Sessions] [ELECTRON] Summoner não disponível no LCU");
      return false;
    }

    const currentSummonerName = `${summoner.gameName}#${summoner.tagLine}`;

    // ✅ COMPARAR: Normalizar ambos os nomes para comparação
    const requestedNormalized = requestedSummonerName.toLowerCase().trim();
    const currentNormalized = currentSummonerName.toLowerCase().trim();

    const isMatch = requestedNormalized === currentNormalized;

    safeLog(`🔍 [Player-Sessions] [ELECTRON] Verificação de identidade:`);
    safeLog(
      `🔍 [Player-Sessions] [ELECTRON] Solicitado: "${requestedSummonerName}" → "${requestedNormalized}"`
    );
    safeLog(
      `🔍 [Player-Sessions] [ELECTRON] Atual LCU: "${currentSummonerName}" → "${currentNormalized}"`
    );
    safeLog(
      `🔍 [Player-Sessions] [ELECTRON] É para este jogador: ${
        isMatch ? "SIM" : "NÃO"
      }`
    );

    return isMatch;
  } catch (error) {
    safeLog(
      "❌ [Player-Sessions] [ELECTRON] Erro ao verificar se solicitação é para este jogador:",
      error
    );
    return false;
  }
}

// ✅ NOVO: Sistema de Handlers Centralizados para Eventos de Jogo
async function handleMatchFoundEvent(json) {
  try {
    safeLog(
      "🎯 [session-match-found] ===== MATCH_FOUND RECEBIDO NO ELECTRON ====="
    );
    safeLog("🎯 [session-match-found] MatchId:", json.data?.matchId);
    safeLog("🎯 [session-match-found] Timestamp:", json.timestamp);

    // ✅ BUSCAR summoner atual do LCU para comparação
    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "🎯 [session-match-found] Current summoner:",
      currentSummoner || "UNKNOWN"
    );
    safeLog(
      "🎯 [session-match-found] WebSocket conectado:",
      wsClient && wsClient.readyState === WebSocket.OPEN ? "SIM" : "NÃO"
    );

    // ✅ VERIFICAR se este match_found é para o jogador atual
    // ✅ CORREÇÃO CRÍTICA: Passar json.data (não json) pois os teams estão em data
    const isForThisPlayer = await isMatchFoundForThisPlayer(
      json.data || json,
      currentSummoner
    );

    if (!isForThisPlayer) {
      safeLog(
        "🎯 [session-match-found] ❌ Match_found NÃO é para este jogador - ignorando"
      );
      return;
    }

    safeLog("🎯 [session-match-found] ✅ Match_found É para este jogador!");

    // ✅ LOG detalhado dos jogadores na partida
    const data = json.data || json;
    logTeamPlayers("🎯 [session-match-found] Team 1:", data.team1);
    logTeamPlayers("🎯 [session-match-found] Team 2:", data.team2);

    safeLog(
      "🎯 [session-match-found] ================================================"
    );

    // ✅ ENVIAR para o frontend via IPC
    if (mainWindow && !mainWindow.isDestroyed()) {
      const frontendData = buildMatchFoundFrontendData(json);
      sendToRenderer(
        "match-found",
        frontendData,
        "🎯 [session-match-found] ✅ Match_found enviado para o frontend via IPC"
      );
    } else {
      safeLog(
        "🎯 [session-match-found] ❌ MainWindow não disponível - não foi possível enviar para frontend"
      );
    }
  } catch (error) {
    safeLog("❌ [session-match-found] Erro ao processar match_found:", error);
  }
}

// ✅ NOVO: Buscar summoner atual do LCU
async function getCurrentSummonerFromLCU() {
  try {
    const summoner = await performLcuRequest(
      "GET",
      "/lol-summoner/v1/current-summoner"
    );
    if (summoner && summoner.gameName && summoner.tagLine) {
      return `${summoner.gameName}#${summoner.tagLine}`;
    }
    return null;
  } catch (error) {
    safeLog(
      "⚠️ [session-match-found] Erro ao buscar summoner atual do LCU:",
      error.message
    );
    return null;
  }
}

// ✅ NOVO: Verificar se match_found é para este jogador
async function isMatchFoundForThisPlayer(json, currentSummoner) {
  if (!currentSummoner) {
    safeLog("⚠️ [session-match-found] Summoner atual não disponível");
    return false;
  }

  const currentNormalized = normalizeSummonerName(currentSummoner);

  return (
    isPlayerInList(json.team1, currentNormalized) ||
    isPlayerInList(json.team2, currentNormalized) ||
    isPlayerInList(json.players, currentNormalized)
  );
}

// ✅ NOVO: Verificar se draft_starting é para este jogador (estrutura específica)
async function isDraftForThisPlayer(json, currentSummoner) {
  if (!currentSummoner) {
    safeLog("⚠️ [draft-started] Summoner atual não disponível");
    return false;
  }

  const currentNormalized = normalizeSummonerName(currentSummoner);
  safeLog(`🎮 [isDraftForThisPlayer] Buscando jogador: ${currentNormalized}`);
  safeLog(`🎮 [isDraftForThisPlayer] JSON tem teams:`, !!json.teams);
  safeLog(`🎮 [isDraftForThisPlayer] JSON tem team1:`, !!json.team1);
  safeLog(`🎮 [isDraftForThisPlayer] JSON tem team2:`, !!json.team2);

  // ✅ PRIORIDADE 1: Verificar em teams.blue.players e teams.red.players
  if (findPlayerInTeams(json.teams, currentNormalized, "🎮 [isDraftForThisPlayer]")) {
    return true;
  }

  // ✅ PRIORIDADE 2: Verificar em team1 e team2 (compatibilidade)
  if (
    isPlayerInList(
      json.team1,
      currentNormalized,
      "🎮 [draft-started] ✅ Jogador encontrado em team1:"
    ) ||
    isPlayerInList(
      json.team2,
      currentNormalized,
      "🎮 [draft-started] ✅ Jogador encontrado em team2:"
    )
  ) {
    return true;
  }

  safeLog(
    `🎮 [draft-started] ❌ Jogador ${currentNormalized} não encontrado no draft`
  );
  return false;
}

// ✅ NOVO: Handler para draft_started
async function handleDraftStartedEvent(json) {
  try {
    safeLog(
      "🎮 [draft-started] ===== DRAFT_STARTED RECEBIDO NO ELECTRON ====="
    );
    safeLog("🎮 [draft-started] MatchId:", json.data?.matchId);
    safeLog("🎮 [draft-started] Timestamp:", json.timestamp);
    safeLog("🎮 [draft-started] Type:", json.type);
    safeLog("🎮 [draft-started] Has data:", !!json.data);
    safeLog(
      "🎮 [draft-started] Data keys:",
      json.data ? Object.keys(json.data) : "NO DATA"
    );
    safeLog("🎮 [draft-started] JSON completo:", JSON.stringify(json, null, 2));

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "🎮 [draft-started] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    // ✅ CORREÇÃO: Os dados estão em json.data, mas também precisamos preservar matchId
    safeLog("🔍 [draft-started] json.data existe?", !!json.data);
    safeLog("🔍 [draft-started] json.data tem teams?", !!json.data?.teams);
    safeLog(
      "🔍 [draft-started] json.data keys:",
      json.data ? Object.keys(json.data) : "NO DATA"
    );

    const draftData = getDraftDataFromEvent(json);
    safeLog("🎮 [draft-started] draftData type:", typeof draftData);
    safeLog("🎮 [draft-started] draftData tem teams:", !!draftData.teams);
    safeLog("🎮 [draft-started] draftData.matchId:", draftData.matchId);
    safeLog("🎮 [draft-started] json.matchId:", json.matchId);

    // ✅ DIAGNÓSTICO: Verificar se há dados de times no JSON
    logDraftTeams(draftData);

    // ✅ DIAGNÓSTICO CRÍTICO: Ver exatamente o que será passado para validação
    safeLog(
      "🔍 [draft-started] ANTES da validação - draftData tem teams?",
      !!draftData.teams
    );
    safeLog(
      "🔍 [draft-started] ANTES da validação - draftData keys:",
      Object.keys(draftData)
    );

    // ✅ CORREÇÃO: Usar função específica para draft passando draftData
    const isForThisPlayer = await isDraftForThisPlayer(
      draftData,
      currentSummoner
    );

    if (!isForThisPlayer) {
      safeLog(
        "🎮 [draft-started] ❌ Draft_started NÃO é para este jogador - ignorando"
      );
      safeLog("🎮 [draft-started] DEBUG: currentSummoner=" + (currentSummoner || "UNKNOWN"));
      safeLog("🎮 [draft-started] DEBUG: json.data=" + JSON.stringify(json.data || json, null, 2).substring(0, 500));
      return;
    }

    safeLog("🎮 [draft-started] ✅ Draft_started É para este jogador!");
    safeLog(
      "🎮 [draft-started] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      // ✅ CORREÇÃO CRÍTICA: Converter teams.blue/teams.red para team1/team2
      const frontendData = normalizeDraftFrontendData(draftData);

      // ✅ CORREÇÃO: Detectar tipo de evento e enviar o correto
      const eventType =
        json.type === "draft_starting" ? "draft-starting" : "draft-started";
      // ✅ CORREÇÃO: Enviar draftData completo (já com matchId)
      sendToRenderer(
        eventType,
        frontendData,
        `🎮 [draft-started] ✅ ${eventType} enviado para o frontend via IPC`
      );
      safeLog(
        `🎮 [draft-started] FrontendData keys: ${Object.keys(frontendData).join(
          ", "
        )}`
      );
    } else {
      safeLog(
        "🎮 [draft-started] ❌ MainWindow não disponível - não foi possível enviar para frontend"
      );
    }
  } catch (error) {
    safeLog("❌ [draft-started] Erro ao processar draft_started:", error);
  }
}

// ✅ NOVO: Verificar se game_in_progress é para este jogador
async function isGameInProgressForThisPlayer(json, currentSummoner) {
  if (!currentSummoner) {
    safeLog("⚠️ [game-in-progress] Summoner atual não disponível");
    return false;
  }

  const currentNormalized = normalizeSummonerName(currentSummoner);
  const { team1, team2, source } = resolveGameTeamsPayload(json);

  if (source === "unknown") {
    safeLog("⚠️ [game-in-progress] Nenhuma estrutura de times encontrada");
    safeLog(
      "🔍 [game-in-progress] DEBUG - Estrutura do JSON:",
      JSON.stringify(Object.keys(json))
    );
  } else {
    safeLog(`🔍 [game-in-progress] Usando estrutura ${source}`);
  }

  if (
    isPlayerInList(
      team1,
      currentNormalized,
      "🏁 [game-in-progress] ✅ Jogador encontrado em team1:"
    ) ||
    isPlayerInList(
      team2,
      currentNormalized,
      "🏁 [game-in-progress] ✅ Jogador encontrado em team2:"
    ) ||
    isPlayerInList(
      json.players,
      currentNormalized,
      "🏁 [game-in-progress] ✅ Jogador encontrado em players:"
    )
  ) {
    return true;
  }

  safeLog(
    `🏁 [game-in-progress] ❌ Jogador ${currentNormalized} não encontrado no jogo`
  );
  return false;
}

// ✅ NOVO: Verificar se winner_modal é para este jogador
async function isWinnerModalForThisPlayer(json, currentSummoner) {
  if (!currentSummoner) {
    safeLog("⚠️ [winner-modal] Summoner atual não disponível");
    return false;
  }

  const currentNormalized = normalizeSummonerName(currentSummoner);

  if (
    isPlayerInList(
      json.team1,
      currentNormalized,
      "🏆 [winner-modal] ✅ Jogador encontrado em team1:"
    ) ||
    isPlayerInList(
      json.team2,
      currentNormalized,
      "🏆 [winner-modal] ✅ Jogador encontrado em team2:"
    )
  ) {
    return true;
  }

  safeLog(
    `🏆 [winner-modal] ❌ Jogador ${currentNormalized} não encontrado na partida`
  );
  return false;
}

// ✅ NOVO: Verificar se vote_winner é para este jogador
async function isVoteWinnerForThisPlayer(json, currentSummoner) {
  if (!currentSummoner) {
    safeLog("⚠️ [vote-winner] Summoner atual não disponível");
    return false;
  }

  const currentNormalized = normalizeSummonerName(currentSummoner);

  if (
    isPlayerInList(
      json.team1,
      currentNormalized,
      "🗳️ [vote-winner] ✅ Jogador encontrado em team1:"
    ) ||
    isPlayerInList(
      json.team2,
      currentNormalized,
      "🗳️ [vote-winner] ✅ Jogador encontrado em team2:"
    )
  ) {
    return true;
  }

  safeLog(
    `🗳️ [vote-winner] ❌ Jogador ${currentNormalized} não encontrado na partida`
  );
  return false;
}

// ✅ NOVO: Verificar se spectator event é para este jogador
async function isSpectatorEventForThisPlayer(json, currentSummoner) {
  if (!currentSummoner) {
    safeLog("⚠️ [spectator] Summoner atual não disponível");
    return false;
  }

  const currentNormalized = normalizeSummonerName(currentSummoner);

  // ✅ Verificar se é o espectador mencionado no evento
  if (json.spectator) {
    const spectatorName = json.spectator.toLowerCase().trim();
    if (spectatorName === currentNormalized) {
      safeLog(
        `👁️ [spectator] ✅ Este é o espectador mencionado: ${json.spectator}`
      );
      return true;
    }
  }

  // ✅ Verificar se é jogador da partida (para notificações)
  if (
    isPlayerInList(
      json.team1,
      currentNormalized,
      "👁️ [spectator] ✅ Jogador encontrado em team1:"
    ) ||
    isPlayerInList(
      json.team2,
      currentNormalized,
      "👁️ [spectator] ✅ Jogador encontrado em team2:"
    )
  ) {
    return true;
  }

  safeLog(
    `👁️ [spectator] ❌ Jogador ${currentNormalized} não encontrado no evento`
  );
  return false;
}

// ✅ NOVO: Handler para game_in_progress
async function handleGameInProgressEvent(json) {
  try {
    safeLog(
      "🏁 [game-in-progress] ===== GAME_IN_PROGRESS RECEBIDO NO ELECTRON ====="
    );
    safeLog("🏁 [game-in-progress] MatchId:", json.data?.matchId);
    safeLog("🏁 [game-in-progress] Timestamp:", json.timestamp);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "🏁 [game-in-progress] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    // ✅ CORREÇÃO: Usar função específica para game_in_progress
    const isForThisPlayer = await isGameInProgressForThisPlayer(
      json,
      currentSummoner
    );

    if (!isForThisPlayer) {
      safeLog(
        "🏁 [game-in-progress] ❌ Game_in_progress NÃO é para este jogador - ignorando"
      );
      return;
    }

    safeLog("🏁 [game-in-progress] ✅ Game_in_progress É para este jogador!");
    safeLog(
      "🏁 [game-in-progress] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("game-in-progress", json);
      safeLog(
        "🏁 [game-in-progress] ✅ Game_in_progress enviado para o frontend via IPC"
      );
    }
  } catch (error) {
    safeLog("❌ [game-in-progress] Erro ao processar game_in_progress:", error);
  }
}

async function handleAcceptanceTimerEvent(json) {
  try {
    safeLog(
      "⏰ [acceptance-timer] ===== ACCEPTANCE_TIMER RECEBIDO NO ELECTRON ====="
    );
    safeLog("⏰ [acceptance-timer] MatchId:", json.data?.matchId);
    safeLog(
      "⏰ [acceptance-timer] SecondsRemaining:",
      json.data?.secondsRemaining
    );
    safeLog("⏰ [acceptance-timer] Timestamp:", json.timestamp);
    safeLog(
      "⏰ [acceptance-timer] JSON completo:",
      JSON.stringify(json, null, 2)
    );

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "⏰ [acceptance-timer] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    // ✅ CRÍTICO: VALIDAR se este evento é para o jogador atual via LCU
    // CustomSessionId é imutável e baseado em gameName#tagLine do LCU
    if (!currentSummoner) {
      safeLog(
        "⏰ [acceptance-timer] ❌ Current summoner não disponível - ignorando"
      );
      return;
    }

    // ✅ NOVO: VALIDAR ownership via customSessionId
    // Backend enviou este evento para um summonerName específico
    // Verificar se corresponde ao nosso jogador atual do LCU
    const backendTargetSummoner = json.targetSummoner || currentSummoner;

    // Normalizar para comparação
    const normalizedBackend = backendTargetSummoner.toLowerCase().trim();
    const normalizedCurrent = currentSummoner.toLowerCase().trim();

    if (normalizedBackend !== normalizedCurrent) {
      safeLog(
        "⏰ [acceptance-timer] ⚠️ Evento NÃO é para este jogador (ignorando)"
      );
      safeLog(`   Backend enviou para: ${backendTargetSummoner}`);
      safeLog(`   Jogador atual (LCU): ${currentSummoner}`);
      return; // ✅ IGNORAR - não é para este jogador
    }

    safeLog("⏰ [acceptance-timer] ✅ Acceptance_timer É para este jogador!");
    safeLog(
      "⏰ [acceptance-timer] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("acceptance-timer", json);
      safeLog(
        "⏰ [acceptance-timer] ✅ Acceptance_timer enviado para o frontend via IPC"
      );
    } else {
      safeLog(
        "⏰ [acceptance-timer] ❌ MainWindow não disponível - não foi possível enviar para frontend"
      );
    }
  } catch (error) {
    safeLog("❌ [acceptance-timer] Erro ao processar acceptance_timer:", error);
  }
}

async function handleAcceptanceProgressEvent(json) {
  try {
    safeLog(
      "📊 [acceptance-progress] ===== ACCEPTANCE_PROGRESS RECEBIDO NO ELECTRON ====="
    );
    safeLog("📊 [acceptance-progress] MatchId:", json.data?.matchId);
    safeLog(
      "📊 [acceptance-progress] AcceptedCount:",
      json.data?.acceptedCount
    );
    safeLog("📊 [acceptance-progress] TotalPlayers:", json.data?.totalPlayers);
    safeLog(
      "📊 [acceptance-progress] AcceptedPlayers:",
      json.data?.acceptedPlayers
    );
    safeLog("📊 [acceptance-progress] Timestamp:", json.timestamp);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "📊 [acceptance-progress] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    // ✅ CRÍTICO: VALIDAR se este evento é para o jogador atual via LCU
    if (!currentSummoner) {
      safeLog(
        "📊 [acceptance-progress] ❌ Current summoner não disponível - ignorando"
      );
      return;
    }

    // ✅ NOVO: VALIDAR ownership via customSessionId
    const backendTargetSummoner = json.targetSummoner || currentSummoner;
    const normalizedBackend = backendTargetSummoner.toLowerCase().trim();
    const normalizedCurrent = currentSummoner.toLowerCase().trim();

    if (normalizedBackend !== normalizedCurrent) {
      safeLog(
        "📊 [acceptance-progress] ⚠️ Evento NÃO é para este jogador (ignorando)"
      );
      safeLog(`   Backend enviou para: ${backendTargetSummoner}`);
      safeLog(`   Jogador atual (LCU): ${currentSummoner}`);
      return; // ✅ IGNORAR
    }

    safeLog(
      "📊 [acceptance-progress] ✅ Acceptance_progress É para este jogador!"
    );
    safeLog(
      "📊 [acceptance-progress] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("acceptance-progress", json);
      safeLog(
        "📊 [acceptance-progress] ✅ Acceptance_progress enviado para o frontend via IPC"
      );
    } else {
      safeLog(
        "📊 [acceptance-progress] ❌ MainWindow não disponível - não foi possível enviar para frontend"
      );
    }
  } catch (error) {
    safeLog(
      "❌ [acceptance-progress] Erro ao processar acceptance_progress:",
      error
    );
  }
}

// ✅ NOVO: Handler para reconnect_check
async function handleReconnectCheckEvent(json) {
  try {
    safeLog(
      "🔄 [reconnect-check] ===== RECONNECT_CHECK RECEBIDO NO ELECTRON ====="
    );
    safeLog("🔄 [reconnect-check] Timestamp:", json.timestamp);
    safeLog("🔄 [reconnect-check] Reason:", json.reason);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "🔄 [reconnect-check] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    if (!currentSummoner) {
      safeLog(
        "🔄 [reconnect-check] ❌ Current summoner não disponível - ignorando"
      );
      return;
    }

    // ✅ Verificar se tem partida ativa chamando o endpoint my-active-match
    try {
      const backendBase = await pickBackendUrl();
      const response = await fetch(
        `${backendBase}api/queue/my-active-match?summonerName=${encodeURIComponent(
          currentSummoner
        )}`,
        {
          method: "GET",
          headers: {
            "User-Agent": "LoL-Matchmaking-Electron/1.0.0",
            "X-Summoner-Name": currentSummoner,
            ...(process.env.BACKEND_GATEWAY_TOKEN
              ? { Authorization: "Bearer " + process.env.BACKEND_GATEWAY_TOKEN }
              : {}),
          },
        }
      );

      let hasActiveMatch = false;
      let matchData = null;

      if (response.ok) {
        const data = await response.json();
        if (data && data.success !== false) {
          hasActiveMatch = true;
          matchData = data;
          safeLog(
            "🔄 [reconnect-check] ✅ Partida ativa encontrada:",
            data.matchId,
            data.status
          );
        }
      } else if (response.status === 404) {
        safeLog("🔄 [reconnect-check] ✅ Nenhuma partida ativa (404)");
      } else {
        safeLog(
          "🔄 [reconnect-check] ⚠️ Erro ao verificar partida ativa:",
          response.status,
          response.statusText
        );
      }

      // ✅ Enviar resposta para o backend
      if (wsClient && wsClient.readyState === WebSocket.OPEN) {
        const responseData = {
          type: "reconnect_check_response",
          data: {
            summonerName: currentSummoner,
            hasActiveMatch: hasActiveMatch,
            matchData: matchData,
            timestamp: Date.now(),
          },
        };

        wsClient.send(JSON.stringify(responseData));
        safeLog(
          "🔄 [reconnect-check] ✅ Resposta enviada para o backend:",
          hasActiveMatch ? "TEM partida ativa" : "NÃO TEM partida ativa"
        );
      } else {
        safeLog(
          "🔄 [reconnect-check] ❌ WebSocket não conectado - não foi possível responder"
        );
      }
    } catch (error) {
      safeLog(
        "❌ [reconnect-check] Erro ao verificar partida ativa:",
        error.message
      );
    }

    safeLog(
      "🔄 [reconnect-check] ================================================"
    );
  } catch (error) {
    safeLog("❌ [reconnect-check] Erro ao processar reconnect_check:", error);
  }
}

// ✅ NOVO: Handler para restore_active_match
async function handleRestoreActiveMatchEvent(json) {
  try {
    safeLog(
      "🔄 [restore-active-match] ===== RESTORE_ACTIVE_MATCH RECEBIDO NO ELECTRON ====="
    );
    safeLog("🔄 [restore-active-match] MatchId:", json.matchId);
    safeLog("🔄 [restore-active-match] Status:", json.status);
    safeLog("🔄 [restore-active-match] SummonerName:", json.summonerName);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "🔄 [restore-active-match] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    if (!currentSummoner) {
      safeLog(
        "🔄 [restore-active-match] ❌ Current summoner não disponível - ignorando"
      );
      return;
    }

    // ✅ Verificar se é para este jogador
    if (currentSummoner.toLowerCase() !== json.summonerName.toLowerCase()) {
      safeLog(
        "🔄 [restore-active-match] ❌ Não é para este jogador - ignorando"
      );
      return;
    }

    safeLog(
      "🔄 [restore-active-match] ✅ Restaurando estado da partida para este jogador!"
    );

    // ✅ Enviar evento para o frontend baseado no status da partida
    if (mainWindow && !mainWindow.isDestroyed()) {
      if (json.status === "found") {
        // Partida encontrada - mostrar modal de aceitação
        mainWindow.webContents.send("match-found", json.matchData);
        safeLog(
          "🔄 [restore-active-match] ✅ Modal match_found enviado para o frontend"
        );
      } else if (json.status === "draft") {
        // Draft ativo - mostrar tela de draft
        mainWindow.webContents.send("draft-started", json.matchData);
        safeLog(
          "🔄 [restore-active-match] ✅ Tela de draft enviada para o frontend"
        );
      } else if (json.status === "in_progress") {
        // Jogo em progresso - mostrar modal de game in progress
        mainWindow.webContents.send("game-in-progress", json.matchData);
        safeLog(
          "🔄 [restore-active-match] ✅ Modal game_in_progress enviado para o frontend"
        );
      } else {
        safeLog(
          "🔄 [restore-active-match] ⚠️ Status desconhecido:",
          json.status
        );
      }
    } else {
      safeLog(
        "🔄 [restore-active-match] ❌ MainWindow não disponível - não foi possível restaurar estado"
      );
    }

    safeLog(
      "🔄 [restore-active-match] ================================================"
    );
  } catch (error) {
    safeLog(
      "❌ [restore-active-match] Erro ao processar restore_active_match:",
      error
    );
  }
}

// ✅ DRAFT EVENT HANDLERS
// ✅ REMOVIDO: Função handleDraftStartedEvent duplicada (versão antiga)
// Usar a versão atualizada nas linhas 1934-2046

async function handleDraftTimerEvent(json) {
  try {
    safeLog("⏰ [draft-timer] ===== DRAFT_TIMER RECEBIDO NO ELECTRON =====");
    safeLog("⏰ [draft-timer] MatchId:", json.matchId);
    safeLog("⏰ [draft-timer] SecondsRemaining:", json.secondsRemaining);
    safeLog("⏰ [draft-timer] CurrentPlayer:", json.currentPlayer);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog("⏰ [draft-timer] Current summoner:", currentSummoner || "UNKNOWN");

    const isForThisPlayer = await isMatchFoundForThisPlayer(
      json,
      currentSummoner
    );

    if (!isForThisPlayer) {
      safeLog(
        "⏰ [draft-timer] ❌ Draft_timer NÃO é para este jogador - ignorando"
      );
      return;
    }

    safeLog("⏰ [draft-timer] ✅ Draft_timer É para este jogador!");
    safeLog(
      "⏰ [draft-timer] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("draft-timer", json);
      safeLog(
        "⏰ [draft-timer] ✅ Draft_timer enviado para o frontend via IPC"
      );
    }
  } catch (error) {
    safeLog("❌ [draft-timer] Erro ao processar draft_timer:", error);
  }
}

async function handleDraftUpdateEvent(json) {
  try {
    // ✅ CORREÇÃO CRÍTICA: Extrair dados de json.data
    const draftData = json.data || json;

    safeLog(
      "🔄 [draft-update] ===== DRAFT_UPDATE (TIMER) RECEBIDO NO ELECTRON ====="
    );
    safeLog("🔄 [draft-update] MatchId:", draftData.matchId);
    safeLog("🔄 [draft-update] TimeRemaining:", draftData.timeRemaining);
    safeLog("🔄 [draft-update] Timestamp:", json.timestamp);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "🔄 [draft-update] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    // ✅ CORREÇÃO: draft_update é apenas timer - se não houver filtro, enviar para todos
    let isForThisPlayer = true;
    if (
      draftData.allowedSummoners &&
      Array.isArray(draftData.allowedSummoners)
    ) {
      isForThisPlayer = draftData.allowedSummoners.some(
        (player) =>
          player.toLowerCase().trim() === currentSummoner.toLowerCase().trim()
      );
      safeLog(
        `🔄 [draft-update] Validação por allowedSummoners: ${isForThisPlayer}`
      );
    } else if (json.targetSummoner) {
      isForThisPlayer =
        json.targetSummoner.toLowerCase().trim() ===
        currentSummoner.toLowerCase().trim();
      safeLog(
        `🔄 [draft-update] Validação por targetSummoner: ${isForThisPlayer}`
      );
    } else {
      safeLog(
        "🔄 [draft-update] Sem filtro de destino - enviando para todos"
      );
    }

    if (!isForThisPlayer) {
      safeLog(
        "🔄 [draft-update] ❌ Draft_update NÃO é para este jogador - ignorando"
      );
      return;
    }

    safeLog("🔄 [draft-update] ✅ Draft_update É para este jogador!");
    safeLog(
      "🔄 [draft-update] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      // ✅ draftData já foi extraído no início
      let frontendData = { ...draftData };

      // ✅ CRÍTICO: Garantir que matchId seja preservado
      if (!frontendData.matchId && json.matchId) {
        frontendData.matchId = json.matchId;
        safeLog("🔄 [draft-update] matchId adicionado do json:", json.matchId);
      }

      // Se o backend enviou teams.blue e teams.red, converter para team1 e team2
      if (
        frontendData.teams &&
        (frontendData.teams.blue || frontendData.teams.red)
      ) {
        safeLog(
          "🔄 [draft-update] Convertendo teams.blue/red para team1/team2"
        );

        frontendData.team1 =
          frontendData.team1 || frontendData.teams.blue?.players || [];
        frontendData.team2 =
          frontendData.team2 || frontendData.teams.red?.players || [];

        safeLog(`🔄 [draft-update] Team1 length: ${frontendData.team1.length}`);
        safeLog(`🔄 [draft-update] Team2 length: ${frontendData.team2.length}`);
      }

      mainWindow.webContents.send("draft-update", frontendData);
      safeLog(
        "🔄 [draft-update] ✅ Draft_update enviado para o frontend via IPC"
      );
    }
  } catch (error) {
    safeLog("❌ [draft-update] Erro ao processar draft_update:", error);
  }
}

async function handleDraftUpdatedEvent(json) {
  try {
    // ✅ CORREÇÃO CRÍTICA: Extrair dados de json.data
    const draftData = json.data || json;

    safeLog(
      "✅ [draft-updated] ===== DRAFT_UPDATED RECEBIDO NO ELECTRON ====="
    );
    safeLog("✅ [draft-updated] MatchId:", draftData.matchId);
    safeLog("✅ [draft-updated] CurrentPlayer:", draftData.currentPlayer);
    safeLog(
      "✅ [draft-updated] CurrentActionType:",
      draftData.currentActionType
    );
    safeLog("✅ [draft-updated] CurrentAction:", draftData.currentAction);
    safeLog("✅ [draft-updated] Timestamp:", json.timestamp);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "✅ [draft-updated] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    // ✅ CORREÇÃO: Passar draftData ao invés de json
    const isForThisPlayer = await isDraftForThisPlayer(
      draftData,
      currentSummoner
    );

    if (!isForThisPlayer) {
      safeLog(
        "✅ [draft-updated] ❌ Draft_updated NÃO é para este jogador - ignorando"
      );
      return;
    }

    safeLog("✅ [draft-updated] ✅ Draft_updated É para este jogador!");
    safeLog(
      "✅ [draft-updated] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      // ✅ draftData já foi extraído no início
      let frontendData = { ...draftData };

      // ✅ CRÍTICO: Garantir que matchId seja preservado
      if (!frontendData.matchId && json.matchId) {
        frontendData.matchId = json.matchId;
        safeLog("✅ [draft-updated] matchId adicionado do json:", json.matchId);
      }

      // Se o backend enviou teams.blue e teams.red, converter para team1 e team2
      if (
        frontendData.teams &&
        (frontendData.teams.blue || frontendData.teams.red)
      ) {
        safeLog(
          "🔄 [draft-updated] Convertendo teams.blue/red para team1/team2"
        );

        frontendData.team1 =
          frontendData.team1 || frontendData.teams.blue?.players || [];
        frontendData.team2 =
          frontendData.team2 || frontendData.teams.red?.players || [];

        safeLog(
          `🔄 [draft-updated] Team1 length: ${frontendData.team1.length}`
        );
        safeLog(
          `🔄 [draft-updated] Team2 length: ${frontendData.team2.length}`
        );
      }

      mainWindow.webContents.send("draft-updated", frontendData);
      safeLog(
        "✅ [draft-updated] ✅ Draft_updated enviado para o frontend via IPC"
      );
    }
  } catch (error) {
    safeLog("❌ [draft-updated] Erro ao processar draft_updated:", error);
  }
}

async function handlePickChampionEvent(json) {
  try {
    safeLog(
      "⚔️ [pick-champion] ===== PICK_CHAMPION RECEBIDO NO ELECTRON ====="
    );
    safeLog("⚔️ [pick-champion] MatchId:", json.matchId);
    safeLog("⚔️ [pick-champion] ChampionId:", json.championId);
    safeLog("⚔️ [pick-champion] Player:", json.player);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "⚔️ [pick-champion] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    // ✅ CORREÇÃO: Usar função específica para draft
    const isForThisPlayer = await isDraftForThisPlayer(json, currentSummoner);

    if (!isForThisPlayer) {
      safeLog(
        "⚔️ [pick-champion] ❌ Pick_champion NÃO é para este jogador - ignorando"
      );
      return;
    }

    safeLog("⚔️ [pick-champion] ✅ Pick_champion É para este jogador!");
    safeLog(
      "⚔️ [pick-champion] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("pick-champion", json);
      safeLog(
        "⚔️ [pick-champion] ✅ Pick_champion enviado para o frontend via IPC"
      );
    }
  } catch (error) {
    safeLog("❌ [pick-champion] Erro ao processar pick_champion:", error);
  }
}

async function handleBanChampionEvent(json) {
  try {
    safeLog("🚫 [ban-champion] ===== BAN_CHAMPION RECEBIDO NO ELECTRON =====");
    safeLog("🚫 [ban-champion] MatchId:", json.matchId);
    safeLog("🚫 [ban-champion] ChampionId:", json.championId);
    safeLog("🚫 [ban-champion] Player:", json.player);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "🚫 [ban-champion] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    // ✅ CORREÇÃO: Usar função específica para draft
    const isForThisPlayer = await isDraftForThisPlayer(json, currentSummoner);

    if (!isForThisPlayer) {
      safeLog(
        "🚫 [ban-champion] ❌ Ban_champion NÃO é para este jogador - ignorando"
      );
      return;
    }

    safeLog("🚫 [ban-champion] ✅ Ban_champion É para este jogador!");
    safeLog(
      "🚫 [ban-champion] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("ban-champion", json);
      safeLog(
        "🚫 [ban-champion] ✅ Ban_champion enviado para o frontend via IPC"
      );
    }
  } catch (error) {
    safeLog("❌ [ban-champion] Erro ao processar ban_champion:", error);
  }
}

async function handleDraftConfirmedEvent(json) {
  try {
    safeLog(
      "✅ [draft-confirmed] ===== DRAFT_CONFIRMED RECEBIDO NO ELECTRON ====="
    );
    safeLog("✅ [draft-confirmed] MatchId:", json.matchId);
    safeLog("✅ [draft-confirmed] Timestamp:", json.timestamp);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "✅ [draft-confirmed] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    // ✅ CORREÇÃO: Usar função específica para draft
    const isForThisPlayer = await isDraftForThisPlayer(json, currentSummoner);

    if (!isForThisPlayer) {
      safeLog(
        "✅ [draft-confirmed] ❌ Draft_confirmed NÃO é para este jogador - ignorando"
      );
      return;
    }

    safeLog("✅ [draft-confirmed] ✅ Draft_confirmed É para este jogador!");
    safeLog(
      "✅ [draft-confirmed] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("draft-confirmed", json);
      safeLog(
        "✅ [draft-confirmed] ✅ Draft_confirmed enviado para o frontend via IPC"
      );
    }
  } catch (error) {
    safeLog("❌ [draft-confirmed] Erro ao processar draft_confirmed:", error);
  }
}

// ✅ NOVO: Handler para progresso de confirmação do draft
async function handleDraftConfirmationUpdateEvent(json) {
  try {
    const data = json.data || json;
    
    safeLog("📊 [draft-confirmation-update] ===== CONFIRMAÇÃO DO DRAFT ATUALIZADA =====");
    safeLog("📊 [draft-confirmation-update] MatchId:", data.matchId);
    safeLog("📊 [draft-confirmation-update] Confirmados:", data.confirmedCount, "/", data.totalPlayers);
    safeLog("📊 [draft-confirmation-update] Todos confirmaram:", data.allConfirmed);
    
    // ✅ SEMPRE enviar para o frontend (todos na partida devem ver o progresso)
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("draft-confirmation-update", data);
      safeLog("✅ [draft-confirmation-update] Progresso enviado para o frontend via IPC");
    }
  } catch (error) {
    safeLog("❌ [draft-confirmation-update] Erro ao processar:", error);
  }
}

// ✅ GAME EVENT HANDLERS
async function handleGameStartedEvent(json) {
  try {
    safeLog("🎮 [game-started] ===== GAME_STARTED RECEBIDO NO ELECTRON =====");
    safeLog("🎮 [game-started] MatchId:", json.data?.matchId || json.matchId);
    safeLog("🎮 [game-started] Timestamp:", json.timestamp);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "🎮 [game-started] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    // ✅ CORREÇÃO: Extrair gameData da estrutura enviada pelo backend
    // Backend envia: { type: "game_started", matchId: ..., gameData: {...} }
    let gameData = json.data?.gameData || json.gameData || json.data || json;

    // ✅ CORREÇÃO: Se matchId não está em gameData, buscar em json ou json.data
    if (!gameData.matchId) {
      gameData.matchId = json.data?.matchId || json.matchId;
    }

    // ✅ Preservar gameData na estrutura correta para validação
    const validationData = gameData;

    const isForThisPlayer = await isGameInProgressForThisPlayer(
      validationData,
      currentSummoner
    );

    if (!isForThisPlayer) {
      safeLog(
        "🎮 [game-started] ❌ Game_started NÃO é para este jogador - ignorando"
      );
      return;
    }

    safeLog("🎮 [game-started] ✅ Game_started É para este jogador!");
    safeLog(
      "🎮 [game-started] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      // ✅ CORREÇÃO: Enviar gameData completo com estrutura preservada
      const frontendData = {
        matchId: gameData.matchId,
        gameData: gameData, // ✅ Preservar gameData na estrutura esperada pelo frontend
        status: gameData.status || "in_progress"
      };
      
      mainWindow.webContents.send("game-started", frontendData);
      safeLog(
        "🎮 [game-started] ✅ Game_started enviado para o frontend via IPC",
        { matchId: frontendData.matchId, hasGameData: !!frontendData.gameData }
      );
    }
  } catch (error) {
    safeLog("❌ [game-started] Erro ao processar game_started:", error);
  }
}

async function handleWinnerModalEvent(json) {
  try {
    safeLog("🏆 [winner-modal] ===== WINNER_MODAL RECEBIDO NO ELECTRON =====");
    safeLog("🏆 [winner-modal] MatchId:", json.matchId);
    safeLog("🏆 [winner-modal] Timestamp:", json.timestamp);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "🏆 [winner-modal] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    // ✅ CORREÇÃO: Usar função específica para winner_modal
    const isForThisPlayer = await isWinnerModalForThisPlayer(
      json,
      currentSummoner
    );

    if (!isForThisPlayer) {
      safeLog(
        "🏆 [winner-modal] ❌ Winner_modal NÃO é para este jogador - ignorando"
      );
      return;
    }

    safeLog("🏆 [winner-modal] ✅ Winner_modal É para este jogador!");
    safeLog(
      "🏆 [winner-modal] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("winner-modal", json);
      safeLog(
        "🏆 [winner-modal] ✅ Winner_modal enviado para o frontend via IPC"
      );
    }
  } catch (error) {
    safeLog("❌ [winner-modal] Erro ao processar winner_modal:", error);
  }
}

async function handleVoteWinnerEvent(json) {
  try {
    safeLog("🗳️ [vote-winner] ===== VOTE_WINNER RECEBIDO NO ELECTRON =====");
    safeLog("🗳️ [vote-winner] MatchId:", json.matchId);
    safeLog("🗳️ [vote-winner] Winner:", json.winner);
    safeLog("🗳️ [vote-winner] Voter:", json.voter);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog("🗳️ [vote-winner] Current summoner:", currentSummoner || "UNKNOWN");

    // ✅ CORREÇÃO: Usar função específica para vote_winner
    const isForThisPlayer = await isVoteWinnerForThisPlayer(
      json,
      currentSummoner
    );

    if (!isForThisPlayer) {
      safeLog(
        "🗳️ [vote-winner] ❌ Vote_winner NÃO é para este jogador - ignorando"
      );
      return;
    }

    safeLog("🗳️ [vote-winner] ✅ Vote_winner É para este jogador!");
    safeLog(
      "🗳️ [vote-winner] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("vote-winner", json);
      safeLog(
        "🗳️ [vote-winner] ✅ Vote_winner enviado para o frontend via IPC"
      );
    }
  } catch (error) {
    safeLog("❌ [vote-winner] Erro ao processar vote_winner:", error);
  }
}

// ✅ NOVO: Handler para match_vote_progress
async function handleMatchVoteProgressEvent(json) {
  try {
    safeLog(
      "🗳️ [match-vote-progress] ===== MATCH_VOTE_PROGRESS RECEBIDO NO ELECTRON ====="
    );
    safeLog("🗳️ [match-vote-progress] MatchId:", json.matchId);
    safeLog(
      "🗳️ [match-vote-progress] VotedPlayers:",
      json.votedPlayers?.length || 0
    );

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "🗳️ [match-vote-progress] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    // ✅ CORREÇÃO: Usar função específica para votação
    const isForThisPlayer = await isVoteWinnerForThisPlayer(
      json,
      currentSummoner
    );

    if (!isForThisPlayer) {
      safeLog(
        "🗳️ [match-vote-progress] ❌ Match_vote_progress NÃO é para este jogador - ignorando"
      );
      return;
    }

    safeLog(
      "🗳️ [match-vote-progress] ✅ Match_vote_progress É para este jogador!"
    );
    safeLog(
      "🗳️ [match-vote-progress] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("match-vote-progress", json);
      safeLog(
        "🗳️ [match-vote-progress] ✅ Match_vote_progress enviado para o frontend via IPC"
      );
    }
  } catch (error) {
    safeLog(
      "❌ [match-vote-progress] Erro ao processar match_vote_progress:",
      error
    );
  }
}

// ✅ NOVO: Handler para match_vote_update
async function handleMatchVoteUpdateEvent(json) {
  try {
    safeLog(
      "🔄 [match-vote-update] ===== MATCH_VOTE_UPDATE RECEBIDO NO ELECTRON ====="
    );
    safeLog("🔄 [match-vote-update] MatchId:", json.matchId);
    safeLog("🔄 [match-vote-update] PlayerName:", json.playerName);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "🔄 [match-vote-update] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    // ✅ CORREÇÃO: Usar função específica para votação
    const isForThisPlayer = await isVoteWinnerForThisPlayer(
      json,
      currentSummoner
    );

    if (!isForThisPlayer) {
      safeLog(
        "🔄 [match-vote-update] ❌ Match_vote_update NÃO é para este jogador - ignorando"
      );
      return;
    }

    safeLog("🔄 [match-vote-update] ✅ Match_vote_update É para este jogador!");
    safeLog(
      "🔄 [match-vote-update] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("match-vote-update", json);
      safeLog(
        "🔄 [match-vote-update] ✅ Match_vote_update enviado para o frontend via IPC"
      );
    }
  } catch (error) {
    safeLog(
      "❌ [match-vote-update] Erro ao processar match_vote_update:",
      error
    );
  }
}

// ✅ SPECTATOR EVENT HANDLERS
async function handleSpectatorMutedEvent(json) {
  try {
    safeLog(
      "🔇 [spectator-muted] ===== SPECTATOR_MUTED RECEBIDO NO ELECTRON ====="
    );
    safeLog("🔇 [spectator-muted] MatchId:", json.matchId);
    safeLog("🔇 [spectator-muted] Spectator:", json.spectator);
    safeLog("🔇 [spectator-muted] MutedBy:", json.mutedBy);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "🔇 [spectator-muted] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    // ✅ CORREÇÃO: Usar função específica para spectator events
    const isForThisPlayer = await isSpectatorEventForThisPlayer(
      json,
      currentSummoner
    );

    if (!isForThisPlayer) {
      safeLog(
        "🔇 [spectator-muted] ❌ Spectator_muted NÃO é para este jogador - ignorando"
      );
      return;
    }

    safeLog("🔇 [spectator-muted] ✅ Spectator_muted É para este jogador!");
    safeLog(
      "🔇 [spectator-muted] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("spectator-muted", json);
      safeLog(
        "🔇 [spectator-muted] ✅ Spectator_muted enviado para o frontend via IPC"
      );
    }
  } catch (error) {
    safeLog("❌ [spectator-muted] Erro ao processar spectator_muted:", error);
  }
}

async function handleSpectatorUnmutedEvent(json) {
  try {
    safeLog(
      "🔊 [spectator-unmuted] ===== SPECTATOR_UNMUTED RECEBIDO NO ELECTRON ====="
    );
    safeLog("🔊 [spectator-unmuted] MatchId:", json.matchId);
    safeLog("🔊 [spectator-unmuted] Spectator:", json.spectator);
    safeLog("🔊 [spectator-unmuted] UnmutedBy:", json.unmutedBy);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "🔊 [spectator-unmuted] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    // ✅ CORREÇÃO: Usar função específica para spectator events
    const isForThisPlayer = await isSpectatorEventForThisPlayer(
      json,
      currentSummoner
    );

    if (!isForThisPlayer) {
      safeLog(
        "🔊 [spectator-unmuted] ❌ Spectator_unmuted NÃO é para este jogador - ignorando"
      );
      return;
    }

    safeLog("🔊 [spectator-unmuted] ✅ Spectator_unmuted É para este jogador!");
    safeLog(
      "🔊 [spectator-unmuted] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("spectator-unmuted", json);
      safeLog(
        "🔊 [spectator-unmuted] ✅ Spectator_unmuted enviado para o frontend via IPC"
      );
    }
  } catch (error) {
    safeLog(
      "❌ [spectator-unmuted] Erro ao processar spectator_unmuted:",
      error
    );
  }
}

// ✅ CANCELLATION EVENT HANDLERS
async function handleMatchCancelledEvent(json) {
  try {
    safeLog(
      "❌ [match-cancelled] ===== MATCH_CANCELLED RECEBIDO NO ELECTRON ====="
    );
    safeLog("❌ [match-cancelled] MatchId:", json.data?.matchId);
    safeLog("❌ [match-cancelled] Reason:", json.data?.reason);
    safeLog("❌ [match-cancelled] CancelledBy:", json.data?.declinedPlayer);
    safeLog("❌ [match-cancelled] Timestamp:", json.timestamp);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "❌ [match-cancelled] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    // ✅ CRÍTICO: VALIDAR via targetSummoner (não usar isMatchFoundForThisPlayer que requer teams)
    const backendTargetSummoner = json.targetSummoner || currentSummoner;
    const normalizedBackend = backendTargetSummoner.toLowerCase().trim();
    const normalizedCurrent = currentSummoner.toLowerCase().trim();

    if (normalizedBackend !== normalizedCurrent) {
      safeLog(
        "❌ [match-cancelled] ⚠️ Evento NÃO é para este jogador (ignorando)"
      );
      safeLog(`   Backend enviou para: ${backendTargetSummoner}`);
      safeLog(`   Jogador atual (LCU): ${currentSummoner}`);
      return; // ✅ IGNORAR
    }

    safeLog("❌ [match-cancelled] ✅ Match_cancelled É para este jogador!");
    safeLog(
      "❌ [match-cancelled] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("match-cancelled", json);
      safeLog(
        "❌ [match-cancelled] ✅ Match_cancelled enviado para o frontend via IPC"
      );
    }
  } catch (error) {
    safeLog("❌ [match-cancelled] Erro ao processar match_cancelled:", error);
  }
}

async function handleDraftCancelledEvent(json) {
  try {
    safeLog(
      "🚫 [draft-cancelled] ===== DRAFT_CANCELLED RECEBIDO NO ELECTRON ====="
    );
    safeLog("🚫 [draft-cancelled] MatchId:", json.data?.matchId);
    safeLog("🚫 [draft-cancelled] Reason:", json.data?.reason);
    safeLog("🚫 [draft-cancelled] CancelledBy:", json.data?.cancelledBy);
    safeLog("🚫 [draft-cancelled] Timestamp:", json.timestamp);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "🚫 [draft-cancelled] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    // ✅ CORREÇÃO CRÍTICA: Passar json.data (não json) pois os teams estão em data
    const isForThisPlayer = await isMatchFoundForThisPlayer(
      json.data || json,
      currentSummoner
    );

    if (!isForThisPlayer) {
      safeLog(
        "🚫 [draft-cancelled] ❌ Draft_cancelled NÃO é para este jogador - ignorando"
      );
      return;
    }

    safeLog("🚫 [draft-cancelled] ✅ Draft_cancelled É para este jogador!");
    safeLog(
      "🚫 [draft-cancelled] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("draft-cancelled", json);
      safeLog(
        "🚫 [draft-cancelled] ✅ Draft_cancelled enviado para o frontend via IPC"
      );
    }
  } catch (error) {
    safeLog("❌ [draft-cancelled] Erro ao processar draft_cancelled:", error);
  }
}

async function handleGameCancelledEvent(json) {
  try {
    safeLog(
      "🏳️ [game-cancelled] ===== GAME_CANCELLED RECEBIDO NO ELECTRON ====="
    );
    safeLog("🏳️ [game-cancelled] MatchId:", json.data?.matchId);
    safeLog("🏳️ [game-cancelled] Reason:", json.data?.reason);
    safeLog("🏳️ [game-cancelled] CancelledBy:", json.data?.cancelledBy);
    safeLog("🏳️ [game-cancelled] Timestamp:", json.timestamp);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "🏳️ [game-cancelled] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    // ✅ CORREÇÃO CRÍTICA: Passar json.data (não json) pois os teams estão em data
    const isForThisPlayer = await isMatchFoundForThisPlayer(
      json.data || json,
      currentSummoner
    );

    if (!isForThisPlayer) {
      safeLog(
        "🏳️ [game-cancelled] ❌ Game_cancelled NÃO é para este jogador - ignorando"
      );
      return;
    }

    safeLog("🏳️ [game-cancelled] ✅ Game_cancelled É para este jogador!");
    safeLog(
      "🏳️ [game-cancelled] ================================================"
    );

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("game-cancelled", json);
      safeLog(
        "🏳️ [game-cancelled] ✅ Game_cancelled enviado para o frontend via IPC"
      );
    }
  } catch (error) {
    safeLog("❌ [game-cancelled] Erro ao processar game_cancelled:", error);
  }
}

// ✅ NOVO: Sistema de Validação de Ações do Jogo
async function validateAndSendGameAction(actionType, actionData) {
  try {
    safeLog(
      `🔐 [game-action] ===== VALIDANDO AÇÃO: ${actionType.toUpperCase()} =====`
    );

    // ✅ BUSCAR summoner atual do LCU para validação
    const currentSummoner = await getCurrentSummonerFromLCU();
    if (!currentSummoner) {
      safeLog(
        `🔐 [game-action] ❌ Summoner não disponível - ação ${actionType} negada`
      );
      return false;
    }

    safeLog(`🔐 [game-action] Summoner atual: ${currentSummoner}`);
    safeLog(`🔐 [game-action] Ação: ${actionType}`);
    safeLog(`🔐 [game-action] Dados:`, actionData);

    // ✅ ADICIONAR dados de validação
    const validatedAction = {
      ...actionData,
      summonerName: currentSummoner,
      timestamp: Date.now(),
      validatedByElectron: true,
    };

    // ✅ ENVIAR para o backend via WebSocket
    if (ws && ws.readyState === WebSocket.OPEN) {
      const message = {
        type: actionType,
        data: validatedAction,
      };

      ws.send(JSON.stringify(message));
      safeLog(
        `🔐 [game-action] ✅ Ação ${actionType} enviada para o backend com validação`
      );
      safeLog(
        `🔐 [game-action] ================================================`
      );
      return true;
    } else {
      safeLog(
        `🔐 [game-action] ❌ WebSocket não conectado - ação ${actionType} não enviada`
      );
      return false;
    }
  } catch (error) {
    safeLog(`❌ [game-action] Erro ao validar ação ${actionType}:`, error);
    return false;
  }
}

// ✅ NOVO: Handlers IPC para TODAS as ações do frontend (SEGURANÇA TOTAL)

// === MATCH ACTIONS ===
ipcMain.handle("game-action-accept-match", async (event, matchData) => {
  return await validateAndSendGameAction("accept_match", matchData);
});

ipcMain.handle("game-action-decline-match", async (event, matchData) => {
  return await validateAndSendGameAction("decline_match", matchData);
});

ipcMain.handle("game-action-cancel-match", async (event, matchData) => {
  return await validateAndSendGameAction("cancel_match", matchData);
});

// === QUEUE ACTIONS ===
ipcMain.handle("game-action-join-queue", async (event, queueData) => {
  return await validateAndSendGameAction("join_queue", queueData);
});

ipcMain.handle("game-action-leave-queue", async (event, queueData) => {
  return await validateAndSendGameAction("leave_queue", queueData);
});

// === DRAFT ACTIONS ===
ipcMain.handle("game-action-pick-champion", async (event, pickData) => {
  return await validateAndSendGameAction("pick_champion", pickData);
});

ipcMain.handle("game-action-ban-champion", async (event, banData) => {
  return await validateAndSendGameAction("ban_champion", banData);
});

ipcMain.handle("game-action-select-lane", async (event, laneData) => {
  return await validateAndSendGameAction("select_lane", laneData);
});

ipcMain.handle("game-action-confirm-draft", async (event, draftData) => {
  return await validateAndSendGameAction("confirm_draft", draftData);
});

// === GAME IN PROGRESS ACTIONS ===
ipcMain.handle("game-action-vote-winner", async (event, voteData) => {
  return await validateAndSendGameAction("vote_winner", voteData);
});

ipcMain.handle("game-action-report-result", async (event, resultData) => {
  return await validateAndSendGameAction("report_result", resultData);
});

ipcMain.handle("game-action-surrender", async (event, surrenderData) => {
  return await validateAndSendGameAction("surrender", surrenderData);
});

// === SPECTATOR ACTIONS (OPCIONAL - só se tiver ações de moderação) ===
ipcMain.handle("game-action-mute-spectator", async (event, muteData) => {
  return await validateAndSendGameAction("mute_spectator", muteData);
});

ipcMain.handle("game-action-unmute-spectator", async (event, unmuteData) => {
  return await validateAndSendGameAction("unmute_spectator", unmuteData);
});

// === GENERAL ACTIONS ===
ipcMain.handle("game-action-ping", async (event, pingData) => {
  return await validateAndSendGameAction("ping", pingData);
});

ipcMain.handle("game-action-heartbeat", async (event, heartbeatData) => {
  return await validateAndSendGameAction("heartbeat", heartbeatData);
});

// ✅ NOVO: Função para identificar jogador automaticamente ao backend
async function identifyPlayerToBackend(lockfileInfo) {
  try {
    safeLog("🔍 [Electron] Identificando jogador automaticamente...");

    // 1. Buscar summoner do LCU
    const summoner = await performLcuRequest(
      "GET",
      "/lol-summoner/v1/current-summoner"
    );

    if (!summoner || !summoner.gameName || !summoner.tagLine) {
      safeLog("⚠️ [Electron] Summoner não disponível no LCU ainda");
      return;
    }

    // 2. Construir customSessionId
    const fullName = `${summoner.gameName}#${summoner.tagLine}`;
    const customSessionId = buildCustomSessionId(fullName);

    // ✅ NOVO: Verificar se já identificamos recentemente COM MESMA SESSION
    const now = Date.now();
    if (
      lastIdentifiedSession === customSessionId &&
      now - lastIdentificationTimestamp < IDENTIFICATION_COOLDOWN
    ) {
      safeLog(
        `⏭️ [Electron] Identificação ignorada - mesma sessão identificada há ${
          Math.round((now - lastIdentificationTimestamp) / 1000)
        }s`,
        customSessionId
      );
      return;
    }

    // ✅ NOVO: Se a sessão mudou, SEMPRE identificar (novo jogador no LCU)
    if (lastIdentifiedSession && lastIdentifiedSession !== customSessionId) {
      safeLog(
        "🔄 [Electron] NOVA SESSÃO DETECTADA - Identificando novo jogador:",
        {
          old: lastIdentifiedSession,
          new: customSessionId,
        }
      );
    }

    // 3. Buscar ranked info (opcional, mas útil)
    const ranked = await performLcuRequest(
      "GET",
      "/lol-ranked/v1/current-ranked-stats"
    ).catch(() => null);

    const payload = {
      type: "electron_identify",
      source: "electron_main", // ✅ Fonte confiável!
      timestamp: Date.now(),

      // ✅ CRÍTICO: SessionId customizado baseado no jogador real
      customSessionId: customSessionId,

      // Dados do summoner
      summonerName: fullName,
      gameName: summoner.gameName,
      tagLine: summoner.tagLine,
      puuid: summoner.puuid, // ✅ CRÍTICO para validação!
      summonerId: summoner.summonerId,
      profileIconId: summoner.profileIconId,
      summonerLevel: summoner.summonerLevel,

      // Dados de ranked (opcional)
      tier: ranked?.queueMap?.RANKED_SOLO_5x5?.tier,
      division: ranked?.queueMap?.RANKED_SOLO_5x5?.division,

      // LCU connection info
      lcuInfo: lockfileInfo
        ? {
            host: lockfileInfo.host || "127.0.0.1",
            port: lockfileInfo.port,
            protocol: lockfileInfo.protocol || "https",
            authToken: btoa(`riot:${lockfileInfo.password}`),
          }
        : null,
    };

    // ✅ NOVO: LOG DETALHADO DA VINCULAÇÃO PLAYER-SESSÃO CUSTOMIZADA (ELECTRON → BACKEND)
    safeLog(
      "🔗 [Player-Sessions] ===== ELECTRON → BACKEND: IDENTIFICAÇÃO COM SESSION CUSTOMIZADA ====="
    );
    safeLog("🔗 [Player-Sessions] [ELECTRON] Summoner:", fullName);
    safeLog(
      "🔗 [Player-Sessions] [ELECTRON] Custom SessionId:",
      customSessionId
    );
    safeLog("🔗 [Player-Sessions] [ELECTRON] PUUID:", summoner.puuid);
    safeLog(
      "🔗 [Player-Sessions] [ELECTRON] Summoner ID:",
      summoner.summonerId
    );
    safeLog(
      "🔗 [Player-Sessions] [ELECTRON] Profile Icon:",
      summoner.profileIconId
    );
    safeLog("🔗 [Player-Sessions] [ELECTRON] Level:", summoner.summonerLevel);
    safeLog(
      "🔗 [Player-Sessions] [ELECTRON] Ranked:",
      ranked?.queueMap?.RANKED_SOLO_5x5?.tier,
      ranked?.queueMap?.RANKED_SOLO_5x5?.division
    );
    safeLog(
      "🔗 [Player-Sessions] [ELECTRON] LCU Host:",
      lockfileInfo?.host || "127.0.0.1"
    );
    safeLog("🔗 [Player-Sessions] [ELECTRON] LCU Port:", lockfileInfo?.port);
    safeLog(
      "🔗 [Player-Sessions] [ELECTRON] WebSocket Status:",
      wsClient?.readyState === WebSocket.OPEN ? "CONECTADO" : "DESCONECTADO"
    );
    safeLog(
      "🔗 [Player-Sessions] ======================================================"
    );

    // 4. ✅ ENVIAR ao backend com sessionId customizado
    if (wsClient && wsClient.readyState === WebSocket.OPEN) {
      wsClient.send(JSON.stringify(payload));
      safeLog(
        `✅ [Electron] Identificação com sessionId customizado enviada: ${fullName} → ${customSessionId}`
      );

      // ✅ ATUALIZAR CACHE APÓS IDENTIFICAÇÃO BEM-SUCEDIDA
      lastIdentifiedSession = customSessionId;
      lastIdentificationTimestamp = Date.now();
      safeLog(
        "💾 [Electron] Cache de identificação atualizado:",
        customSessionId
      );

      // Armazenar dados localmente para detectar mudanças
      lastKnownPuuid = summoner.puuid;
      lastKnownSummoner = fullName;
      lastKnownCustomSessionId = customSessionId;

      // ✅ NOVO: SOLICITAR LISTA DE SESSÕES ATIVAS APÓS IDENTIFICAÇÃO
      setTimeout(() => {
        requestActiveSessionsList();
        // ✅ NOVO: Habilitar logs unificados [Player-Sessions]
        enableUnifiedLogs();
      }, 2000); // Aguardar 2s para backend processar
    } else {
      safeLog(
        "❌ [Electron] WebSocket não está conectado, não foi possível enviar identificação"
      );
    }
  } catch (err) {
    safeLog("❌ [Electron] Erro ao identificar player:", err);
  }
}

// ✅ NOVO: Monitor de mudanças de summoner (a cada 30s)
function startIdentityMonitor() {
  if (identityMonitorTimer) {
    clearInterval(identityMonitorTimer);
  }

  identityMonitorTimer = setInterval(async () => {
    try {
      const summoner = await performLcuRequest(
        "GET",
        "/lol-summoner/v1/current-summoner"
      );

      if (summoner && summoner.puuid !== lastKnownPuuid) {
        // 🚨 SUMMONER MUDOU!
        const oldCustomSessionId = lastKnownCustomSessionId;

        safeLog(
          "🔄 [Electron] Summoner mudou! Antigo:",
          lastKnownPuuid,
          "Novo:",
          summoner.puuid
        );

        // ✅ ATUALIZAR todas as referências locais
        lastKnownPuuid = summoner.puuid;
        lastKnownSummoner = `${summoner.gameName}#${summoner.tagLine}`;

        // ✅ NOVO: Criar novo sessionId customizado para o novo jogador
        const newCustomSessionId = buildCustomSessionId(lastKnownSummoner);

        lastKnownCustomSessionId = newCustomSessionId;

        safeLog(
          `🔄 [Electron] SessionId customizado atualizado: ${oldCustomSessionId} → ${newCustomSessionId}`
        );

        // ✅ REIDENTIFICAÇÃO PROATIVA: CustomSessionId mudou (summoner name mudou no LCU)
        safeLog(
          "🔄 [PROACTIVE-REIDENTIFY] Motivo: CustomSessionId mudou (summoner alterado no LCU)"
        );
        const lockfileInfo = readLockfileInfo();
        if (lockfileInfo) {
          await identifyPlayerToBackend(lockfileInfo);
        }

        // ✅ NOVO: Reinicializar monitoramento proativo após reconexão
        setTimeout(() => {
          initializeProactiveMonitoring();
        }, 2000);
      }
    } catch (e) {
      logInternalError("identity monitor failed", e);
      // LCU desconectado ou erro
      if (lastKnownPuuid !== null) {
        safeLog("⚠️ [Electron] LCU desconectado, limpando identificação");
        lastKnownPuuid = null;
        lastKnownSummoner = null;
        lastKnownCustomSessionId = null; // ✅ NOVO: Limpar sessionId customizado também
      }
    }
  }, 30000); // A cada 30s

  safeLog("✅ [Electron] Monitor de identidade iniciado (30s)");
}

// ✅ NOVO: Parar monitor de identidade
function stopIdentityMonitor() {
  if (identityMonitorTimer) {
    clearInterval(identityMonitorTimer);
    identityMonitorTimer = null;
    safeLog("🛑 [Electron] Monitor de identidade parado");
  }
}

// ✅ NOVO: Monitor de sincronização de sessão com backend (a cada 60s)
let sessionSyncMonitorTimer = null;
let lastSyncCheckTime = 0;
const SYNC_CHECK_INTERVAL_MS = 60000; // 60 segundos

function startSessionSyncMonitor() {
  if (sessionSyncMonitorTimer) {
    clearInterval(sessionSyncMonitorTimer);
  }

  sessionSyncMonitorTimer = setInterval(async () => {
    try {
      // Verificar se WebSocket está conectado
      if (!wsClient || wsClient.readyState !== WebSocket.OPEN) {
        return;
      }

      // Verificar se temos dados de identificação
      if (!lastKnownCustomSessionId || !lastKnownSummoner) {
        return;
      }

      // ✅ Solicitar verificação de sincronização ao backend
      const verifyRequest = {
        type: "verify_session_sync",
        customSessionId: lastKnownCustomSessionId,
        summonerName: lastKnownSummoner,
        timestamp: Date.now(),
      };

      wsClient.send(JSON.stringify(verifyRequest));
      lastSyncCheckTime = Date.now();

      safeLog(
        `🔍 [Session Sync] Verificando sincronização: ${lastKnownCustomSessionId}`
      );
    } catch (error) {
      safeLog("❌ [Session Sync] Erro ao verificar sincronização:", error);
    }
  }, SYNC_CHECK_INTERVAL_MS);

  safeLog("✅ [Session Sync] Monitor de sincronização iniciado (60s)");
}

function stopSessionSyncMonitor() {
  if (sessionSyncMonitorTimer) {
    clearInterval(sessionSyncMonitorTimer);
    sessionSyncMonitorTimer = null;
    safeLog("🛑 [Session Sync] Monitor de sincronização parado");
  }
}

// ✅ NOVO: Handler para resposta de session_sync_status
function handleSessionSyncStatus(data) {
  try {
    const {
      isSynced,
      issues,
      actualCustomSessionId,
      actualSummonerName,
    } = data;

    if (isSynced) {
      safeLog("✅ [Session Sync] Sessão sincronizada com backend");
    } else {
      safeLog(
        "⚠️ [Session Sync] Sessão DESSINCRONIZADA com backend! Issues:",
        issues
      );
      safeLog(
        `   Expected: customSID=${lastKnownCustomSessionId}, summoner=${lastKnownSummoner}`
      );
      safeLog(
        `   Actual: customSID=${actualCustomSessionId}, summoner=${actualSummonerName}`
      );

      // ✅ REIDENTIFICAÇÃO PROATIVA: Dessincronização detectada
      safeLog(
        "🔄 [PROACTIVE-REIDENTIFY] Motivo: Dessincronização detectada (session_sync_status mismatch)"
      );
      const lockfileInfo = readLockfileInfo();
      if (lockfileInfo) {
        identifyPlayerToBackend(lockfileInfo);
      }
    }
  } catch (error) {
    safeLog("❌ [Session Sync] Erro ao processar session_sync_status:", error);
  }
}

// ✅ NOVO: Heartbeat periódico com dados atualizados (a cada 30s)
let heartbeatTimer = null;
const HEARTBEAT_INTERVAL_MS = 30000; // 30 segundos

function startHeartbeat() {
  if (heartbeatTimer) {
    clearInterval(heartbeatTimer);
  }

  heartbeatTimer = setInterval(async () => {
    try {
      // Verificar se WebSocket está conectado
      if (!wsClient || wsClient.readyState !== WebSocket.OPEN) {
        return;
      }

      // Verificar se temos dados de identificação
      if (!lastKnownCustomSessionId || !lastKnownSummoner) {
        return;
      }

      // ✅ Buscar dados atualizados do LCU
      const summoner = await performLcuRequest(
        "GET",
        "/lol-summoner/v1/current-summoner"
      ).catch(() => null);

      if (!summoner) {
        return; // LCU desconectado
      }

      // ✅ Enviar heartbeat com dados atualizados
      const heartbeatData = {
        type: "electron_heartbeat",
        customSessionId: lastKnownCustomSessionId,
        summonerName: lastKnownSummoner,
        puuid: summoner.puuid,
        profileIconId: summoner.profileIconId,
        summonerLevel: summoner.summonerLevel,
        timestamp: Date.now(),
      };

      wsClient.send(JSON.stringify(heartbeatData));

      safeLog(
        `💓 [Heartbeat] Enviado: ${lastKnownSummoner} (${lastKnownCustomSessionId})`
      );
    } catch (error) {
      logInternalError("heartbeat send failed", error);
    }
  }, HEARTBEAT_INTERVAL_MS);

  safeLog("✅ [Heartbeat] Heartbeat iniciado (30s)");
}

function stopHeartbeat() {
  if (heartbeatTimer) {
    clearInterval(heartbeatTimer);
    heartbeatTimer = null;
    safeLog("🛑 [Heartbeat] Heartbeat parado");
  }
}

// ✅ NOVO: Solicitar lista de sessões ativas do backend
function requestActiveSessionsList() {
  try {
    if (wsClient && wsClient.readyState === WebSocket.OPEN) {
      const request = {
        type: "get_active_sessions",
        timestamp: Date.now(),
      };

      wsClient.send(JSON.stringify(request));
      safeLog("📋 [Electron] Solicitando lista de sessões ativas...");
    } else {
      safeLog(
        "❌ [Electron] WebSocket não conectado para solicitar sessões ativas"
      );
    }
  } catch (error) {
    safeLog("❌ [Electron] Erro ao solicitar sessões ativas:", error);
  }
}

// ✅ NOVO: Habilitar logs unificados [Player-Sessions]
function enableUnifiedLogs() {
  try {
    if (wsClient && wsClient.readyState === WebSocket.OPEN) {
      const request = {
        type: "enable_unified_logs",
        timestamp: Date.now(),
      };

      wsClient.send(JSON.stringify(request));
      safeLog(
        "📋 [Player-Sessions] [UNIFIED-LOGS] Habilitando logs unificados..."
      );

      // ✅ NOVO: Desabilitar Redis temporariamente (logs unificados opcionais)
      safeLog(
        "⚠️ [Player-Sessions] [UNIFIED-LOGS] Redis desabilitado - usando apenas WebSocket"
      );
      unifiedLogsEnabled = true;
    } else {
      safeLog(
        "❌ [Player-Sessions] [UNIFIED-LOGS] WebSocket não conectado para habilitar logs unificados"
      );
    }
  } catch (error) {
    safeLog(
      "❌ [Player-Sessions] [UNIFIED-LOGS] Erro ao habilitar logs unificados:",
      error
    );
  }
}

// ✅ NOVO: Conectar ao Redis para receber logs unificados (se disponível)
function connectToRedisForUnifiedLogs() {
  if (!Redis) {
    safeLog("❌ [Player-Sessions] [UNIFIED-LOGS] Redis não disponível");
    return;
  }

  try {
    // Configuração do Redis (ajustar conforme necessário)
    const redisConfig = {
      socket: {
        host: "localhost", // ou IP do servidor Redis
        port: 6379,
      },
      retryDelayOnFailover: 100,
      maxRetriesPerRequest: 3,
    };

    // Criar subscriber para logs unificados
    redisSubscriber = Redis.createClient(redisConfig);

    redisSubscriber.on("connect", () => {
      safeLog(
        "✅ [Player-Sessions] [UNIFIED-LOGS] Conectado ao Redis para logs unificados"
      );

      // Subscrever ao canal de logs player-sessions
      redisSubscriber.subscribe("player_session_logs");
      safeLog(
        "📋 [Player-Sessions] [UNIFIED-LOGS] Inscrito no canal player_session_logs"
      );
      unifiedLogsEnabled = true;
    });

    redisSubscriber.on("message", (channel, message) => {
      try {
        const logData = JSON.parse(message);
        displayUnifiedLog(logData);
      } catch (error) {
        safeLog(
          "❌ [Player-Sessions] [UNIFIED-LOGS] Erro ao processar log do Redis:",
          error
        );
      }
    });

    redisSubscriber.on("error", (error) => {
      safeLog("❌ [Player-Sessions] [UNIFIED-LOGS] Erro no Redis:", error);
      unifiedLogsEnabled = false;
    });

    redisSubscriber.on("end", () => {
      safeLog("📋 [Player-Sessions] [UNIFIED-LOGS] Conexão Redis encerrada");
      unifiedLogsEnabled = false;
    });

    // Conectar
    redisSubscriber.connect().catch((error) => {
      safeLog(
        "❌ [Player-Sessions] [UNIFIED-LOGS] Erro ao conectar ao Redis:",
        error
      );
      unifiedLogsEnabled = false;
    });
  } catch (error) {
    safeLog(
      "❌ [Player-Sessions] [UNIFIED-LOGS] Erro ao configurar Redis:",
      error
    );
    unifiedLogsEnabled = false;
  }
}

// ✅ NOVO: Função para exibir logs unificados no console do Electron
function displayUnifiedLog(logData) {
  try {
    if (logData.type === "player_session_log") {
      const timestamp = new Date(logData.timestamp).toLocaleTimeString();
      const level = logData.level.toUpperCase();
      const tag = logData.tag || "[Player-Sessions]";
      const message = logData.message || "";

      // Formatar log com timestamp e nível
      const logMessage = `[${timestamp}] ${level} ${tag} ${message}`;

      // Exibir no console do Electron
      safeLog(logMessage);

      // ✅ NOVO: Também exibir no console do DevTools se estiver aberto
      if (mainWindow && mainWindow.webContents) {
        const escapedLogMessage = logMessage.replaceAll("'", String.raw`\'`);
        mainWindow.webContents
          .executeJavaScript(
            `
          console.log('${escapedLogMessage}');
        `
          )
          .catch((err) => {
            // Ignorar erros se DevTools não estiver aberto
          });
      }
    }
  } catch (error) {
    safeLog(
      "❌ [Player-Sessions] [UNIFIED-LOGS] Erro ao processar log unificado:",
      error
    );
  }
}

// Função de reconexão inteligente com backoff exponencial
function scheduleWebSocketReconnect(backendBase) {
  if (wsReconnectTimer) {
    clearTimeout(wsReconnectTimer);
    wsReconnectTimer = null;
  }

  if (wsReconnectAttempts >= WS_MAX_RECONNECT_ATTEMPTS) {
    safeLog("ws gateway: max reconnect attempts reached, stopping");
    return;
  }

  wsReconnectAttempts++;
  const backoff = Math.min(
    WS_BASE_BACKOFF_MS * Math.pow(1.5, wsReconnectAttempts - 1),
    WS_MAX_BACKOFF_MS
  );

  safeLog(
    `ws gateway: scheduling reconnect attempt ${wsReconnectAttempts}/${WS_MAX_RECONNECT_ATTEMPTS} in ${backoff}ms`
  );

  wsReconnectTimer = setTimeout(() => {
    wsReconnectTimer = null;
    startWebSocketGateway(backendBase);
  }, backoff);
}

// Reset reconexão quando conecta com sucesso
function resetWebSocketReconnect() {
  wsReconnectAttempts = 0;
  if (wsReconnectTimer) {
    clearTimeout(wsReconnectTimer);
    wsReconnectTimer = null;
  }
}

// Iniciar heartbeat para manter conexão ativa
function startWebSocketHeartbeat() {
  if (wsHeartbeatTimer) {
    clearInterval(wsHeartbeatTimer);
  }

  wsHeartbeatTimer = setInterval(() => {
    if (wsClient && wsClient.readyState === WebSocket.OPEN) {
      try {
        wsClient.send(
          JSON.stringify({ type: "ping", ts: new Date().toISOString() })
        );
        safeLog("ws gateway: heartbeat sent");
      } catch (e) {
        safeLog("ws gateway: heartbeat error", String(e));
      }
    }
  }, WS_HEARTBEAT_INTERVAL);

  safeLog("ws gateway: heartbeat started");
}

// Parar heartbeat
function stopWebSocketHeartbeat() {
  if (wsHeartbeatTimer) {
    clearInterval(wsHeartbeatTimer);
    wsHeartbeatTimer = null;
    safeLog("ws gateway: heartbeat stopped");
  }
}

// IPC handler so preload/renderer can send a richer identify payload
ipcMain.handle("lcu:identify", async (_evt, payload) => {
  try {
    lastRendererIdentify = payload;
    if (wsClient && wsClient.readyState === WebSocket.OPEN) {
      wsClient.send(JSON.stringify({ type: "identify", data: payload }));
    }
    return { success: true };
  } catch (err) {
    safeLog("ipc lcu:identify error", String(err));
    return { success: false, error: String(err) };
  }
});

// ✅ NOVO: Handlers para sistema de storage por usuário
ipcMain.handle("storage:savePlayerData", async (_evt, summonerName, data) => {
  try {
    const userDataPath = app.getPath("userData");
    const storageDir = path.join(userDataPath, "player-cache");

    // Criar diretório se não existir
    if (!fs.existsSync(storageDir)) {
      fs.mkdirSync(storageDir, { recursive: true });
    }

    // Sanitizar nome do arquivo (remover caracteres inválidos)
    const safeName = summonerName.replaceAll(/[^a-zA-Z0-9#-]/g, "_");
    const filePath = path.join(storageDir, `${safeName}.json`);

    // Salvar dados
    fs.writeFileSync(filePath, JSON.stringify(data, null, 2), "utf8");
    safeLog(`💾 [Storage] Dados salvos para: ${summonerName} em ${filePath}`);

    return { success: true, path: filePath };
  } catch (err) {
    safeLog("❌ [Storage] Erro ao salvar dados:", String(err));
    return { success: false, error: String(err) };
  }
});

ipcMain.handle("storage:loadPlayerData", async (_evt, summonerName) => {
  try {
    const userDataPath = app.getPath("userData");
    const storageDir = path.join(userDataPath, "player-cache");
    const safeName = summonerName.replaceAll(/[^a-zA-Z0-9#-]/g, "_");
    const filePath = path.join(storageDir, `${safeName}.json`);

    if (!fs.existsSync(filePath)) {
      safeLog(`📂 [Storage] Arquivo não encontrado para: ${summonerName}`);
      return null;
    }

    const content = fs.readFileSync(filePath, "utf8");
    const data = JSON.parse(content);
    safeLog(`✅ [Storage] Dados carregados para: ${summonerName}`);

    return data;
  } catch (err) {
    safeLog("❌ [Storage] Erro ao carregar dados:", String(err));
    return null;
  }
});

ipcMain.handle("storage:clearPlayerData", async (_evt, summonerName) => {
  try {
    const userDataPath = app.getPath("userData");
    const storageDir = path.join(userDataPath, "player-cache");
    const safeName = summonerName.replaceAll(/[^a-zA-Z0-9#-]/g, "_");
    const filePath = path.join(storageDir, `${safeName}.json`);

    if (fs.existsSync(filePath)) {
      fs.unlinkSync(filePath);
      safeLog(`🗑️ [Storage] Dados removidos para: ${summonerName}`);
    }

    return { success: true };
  } catch (err) {
    safeLog("❌ [Storage] Erro ao remover dados:", String(err));
    return { success: false, error: String(err) };
  }
});

ipcMain.handle("storage:listPlayers", async (_evt) => {
  try {
    const userDataPath = app.getPath("userData");
    const storageDir = path.join(userDataPath, "player-cache");

    if (!fs.existsSync(storageDir)) {
      return [];
    }

    const files = fs.readdirSync(storageDir);
    const players = files
      .filter((f) => f.endsWith(".json"))
      .map((f) => f.replaceAll(".json", "").replaceAll(/_/g, " ")); // Reverter sanitização

    safeLog(`📋 [Storage] ${players.length} jogadores encontrados no cache`);
    return players;
  } catch (err) {
    safeLog("❌ [Storage] Erro ao listar jogadores:", String(err));
    return [];
  }
});

function readLockfileInfo() {
  // ✅ NOVO: Usar lista de candidatos atualizada (inclui caminho personalizado)
  for (const p of lockfileCandidates) {
    try {
      if (p && fs.existsSync(p)) {
        const content = fs.readFileSync(p, "utf8");
        const parsed = parseLockfileContent(content);
        if (parsed) {
          safeLog("✅ [Electron] Lockfile encontrado em:", p);
          return {
            host: "127.0.0.1",
            port: parsed.port,
            protocol: parsed.protocol,
            password: parsed.password,
          };
        }
      }
    } catch (err) {
      safeLog("readLockfileInfo error", String(err));
    }
  }
  safeLog(
    "⚠️ [Electron] Nenhum lockfile encontrado nos candidatos:",
    lockfileCandidates
  );
  return null;
}

function performLcuRequest(method, pathname, body) {
  return new Promise((resolve, reject) => {
    const info = readLockfileInfo();
    if (!info) return reject(new Error("lockfile not found"));

    try {
      const isHttps = info.protocol === "https";
      const protocol = isHttps ? https : http;
      const urlBase = `${info.protocol}://${info.host}:${info.port}`;
      const full = new URL(
        pathname.startsWith("/") ? pathname : `/${pathname}`,
        urlBase
      );
      const auth =
        "Basic " + Buffer.from(`riot:${info.password}`).toString("base64");
      const payload = body ? JSON.stringify(body) : undefined;
      const opts = {
        method: method || "GET",
        headers: {
          Authorization: auth,
          "Content-Type": "application/json",
        },
      };
      // if LCU is https with self-signed cert, allow it for local requests
      if (isHttps) {
        try {
          opts.agent = new https.Agent({ rejectUnauthorized: false });
        } catch (e) {
          safeLog(
            "could not create https agent to ignore self-signed certs",
            String(e)
          );
        }
      }

      const req = protocol.request(full, opts, (res) => {
        let data = "";
        res.on("data", (c) => (data += c.toString()));
        res.on("end", () => {
          try {
            const isJson = (res.headers["content-type"] || "").includes(
              "application/json"
            );
            const parsed = isJson && data ? JSON.parse(data) : data;
            if (res.statusCode >= 200 && res.statusCode < 300) resolve(parsed);
            else reject(new Error(`LCU status ${res.statusCode}: ${data}`));
          } catch (e) {
            reject(e);
          }
        });
      });
      req.on("error", (e) => reject(e));
      if (payload) req.write(payload);
      req.end();
    } catch (err) {
      reject(err);
    }
  });
}

// =============================================================================
// Discord Integration Functions
// =============================================================================

// Perform Discord API request
function performDiscordRequest(method, pathname, body) {
  return new Promise((resolve, reject) => {
    if (!discordBot) {
      return reject(new Error("Discord bot not initialized"));
    }

    try {
      // For now, return mock data - in real implementation, this would call Discord API
      const mockResponse = {
        status: 200,
        data: {
          message: "Discord request processed",
          path: pathname,
          method: method,
        },
      };
      resolve(mockResponse);
    } catch (err) {
      safeLog("discord request error", String(err));
      return reject(err);
    }
  });
}

// Get Discord status
async function getDiscordStatus() {
  try {
    // In real implementation, this would check if Discord bot is connected
    // For now, return mock status
    return {
      isConnected: discordStatus.isConnected,
      botUsername: discordStatus.botUsername,
      channelName: discordStatus.channelName,
      usersCount: discordUsers.length,
    };
  } catch (err) {
    safeLog("getDiscordStatus error", String(err));
    return {
      isConnected: false,
      error: String(err),
    };
  }
}

// Get Discord users online
async function getDiscordUsersOnline() {
  try {
    // In real implementation, this would fetch users from Discord channel
    // For now, return mock users
    return discordUsers;
  } catch (err) {
    safeLog("getDiscordUsersOnline error", String(err));
    return [];
  }
}

// Initialize Discord bot (mock implementation)
async function initializeDiscordBot() {
  try {
    safeLog("initializing Discord bot...");

    // In real implementation, this would:
    // 1. Load Discord token from settings
    // 2. Initialize Discord client
    // 3. Connect to Discord
    // 4. Join the configured channel
    // 5. Start monitoring users

    // Mock initialization
    discordStatus.isConnected = true;
    discordStatus.botUsername = "LoL Matchmaking Bot";
    discordStatus.channelName = "lol-matchmaking";

    // Mock users
    discordUsers = [
      {
        id: "user1",
        username: "FZD Ratoso",
        displayName: "FZD Ratoso",
        linkedNickname: {
          gameName: "FZD Ratoso",
          tagLine: "fzd",
        },
        inChannel: true,
        joinedAt: new Date().toISOString(),
      },
    ];

    safeLog("Discord bot initialized successfully");
    return true;
  } catch (err) {
    safeLog("Discord bot initialization error", String(err));
    discordStatus.isConnected = false;
    return false;
  }
}

// Start Discord monitoring
function startDiscordMonitoring() {
  if (!discordStatus.isConnected) {
    safeLog("Discord bot not connected, cannot start monitoring");
    return;
  }

  // In real implementation, this would:
  // 1. Monitor voice channel for user joins/leaves
  // 2. Update discordUsers array
  // 3. Send updates to backend via WebSocket

  safeLog("Discord monitoring started");

  // Mock periodic updates
  setInterval(() => {
    if (wsClient && wsClient.readyState === WebSocket.OPEN) {
      const update = {
        type: "discord_users_online",
        users: discordUsers,
        timestamp: new Date().toISOString(),
      };
      wsClient.send(JSON.stringify(update));
    }
  }, 30000); // Update every 30 seconds
}

// Initialize Discord when WebSocket connects
function initializeDiscordOnConnect() {
  setTimeout(async () => {
    await initializeDiscordBot();
    if (discordStatus.isConnected) {
      startDiscordMonitoring();
    }
  }, 2000); // Wait 2 seconds after WebSocket connection
}

// -------------------------------------------------------------------------------

// Log onde os logs estão sendo salvos
safeLog("🚀 [ELECTRON MAIN] Iniciando processo principal do Electron");
safeLog("📁 [ELECTRON MAIN] Logs sendo salvos em:", LOG_FILE);
