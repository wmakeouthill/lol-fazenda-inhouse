// ---------------------------------------------------------------------------
// Carrega variáveis do .env local antes de tudo (sem dependências extras)
// ---------------------------------------------------------------------------
(function loadRuntimeConfiguration() {
  const fs = require("fs");
  const path = require("path");
  const envPath = path.join(__dirname, ".env");
  if (!fs.existsSync(envPath)) return;
  try {
    const lines = fs.readFileSync(envPath, "utf8").split(/\r?\n/);
    for (const line of lines) {
      const trimmed = line.trim();
      if (!trimmed || trimmed.startsWith("#")) continue;
      const eqIndex = trimmed.indexOf("=");
      if (eqIndex < 1) continue;
      const key = trimmed.slice(0, eqIndex).trim();
      const value = trimmed.slice(eqIndex + 1).trim();
      // Não sobrescreve variáveis já definidas no ambiente do SO
      if (!(key in process.env)) {
        process.env[key] = value;
      }
    }
  } catch (e) {
    console.warn("[electron] Falha ao carregar .env:", e.message);
  }
})();

(function loadPackagedAppConfig() {
  const fs = require("node:fs");
  const path = require("node:path");
  const candidateDirectories = [
    __dirname,
    process.resourcesPath,
    process.execPath ? path.dirname(process.execPath) : null,
  ].filter(Boolean);

  for (const directoryPath of [...new Set(candidateDirectories)]) {
    const configPath = path.join(directoryPath, "app-config.json");
    if (!fs.existsSync(configPath)) continue;

    try {
      const config = JSON.parse(fs.readFileSync(configPath, "utf8"));
      for (const [key, value] of Object.entries(config || {})) {
        if (!(key in process.env) && value !== null && value !== undefined) {
          process.env[key] = String(value).trim();
        }
      }
    } catch (e) {
      console.warn("[electron] Falha ao carregar app-config.json:", e.message);
    }
  }
})();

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
const { randomUUID } = require("node:crypto");
const WebSocket = require("ws");
const ipcMain = electron?.ipcMain || electron?.default?.ipcMain;
const GrpcManager = require("./src/grpc/grpc_manager");
const { DiscordIpcClient } = require("./src/discord_ipc");

GrpcManager.onConnectionChange = (connectionData) => {
  if (!connectionData?.connected) {
    return;
  }

  handleBackendConnectionSuccessMessage({
    type: "backend_connection_success",
    transport: "grpc",
    ...connectionData,
  });
};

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

// ✅ NOVO: Redis removido (não utilizado no backend atual)

// ✅ NOVO: Variável global para a janela principal
let mainWindow = null;

// ✅ NOVO: Cache de identificação para evitar identificações desnecessárias
let lastIdentifiedSession = null;
let lastIdentificationTimestamp = 0;
const IDENTIFICATION_COOLDOWN = 5000; // 5 segundos de cooldown

// ✅ LOGS HABILITADOS - Salvar arquivos de log na raiz
let LOG_FILE = path.join(__dirname, "..", "electron.log");
let FRONTEND_LOG_FILE = path.join(__dirname, "..", "frontend.log");
let cachedInstallationIdentity = null;
let cachedProcessSessionId = null;
const INSTALLATION_ID_FILE_NAME = "installation-id.json";
let lastLoggedLockfilePath = null;
let lastMissingLockfileLogAt = 0;

function logInternalError(context, error) {
  console.warn(`[electron] ${context}`, error);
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
        logInternalError("sanitizeForLog failed to clone key", e);
        clone[k] = String(value[k]);
      }
    }
    return clone;
  } catch (e) {
    logInternalError("sanitizeForLog failed", e);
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
        logInternalError("appendFrontendLog stringify failed", e);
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
        logInternalError("safeLog stringify failed", e);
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

function getAppIconPath() {
  const candidates = [
    process.resourcesPath ? path.join(process.resourcesPath, "icon.ico") : null,
    path.join(__dirname, "..", "build", "icon.ico"),
    path.join(__dirname, "icon.ico"),
  ];

  return candidates.find((candidate) => candidate && fs.existsSync(candidate));
}

function createWindow(frontendUrl, isDev) {
  const preloadPath = path.join(__dirname, "preload.js");
  const window = new BrowserWindow({
    width: 1280,
    height: 720,
    icon: getAppIconPath(),
    show: true,
    webPreferences: {
      preload: preloadPath,
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
  });

  window.on("closed", () => {
    if (mainWindow === window) {
      mainWindow = null;
    }
  });

  try {
    window.loadURL(frontendUrl);
  } catch (error) {
    safeLog("Falha ao carregar frontend URL", frontendUrl, error);
  }

  if (isDev) {
    try {
      window.webContents.openDevTools({ mode: "detach" });
    } catch (error) {
      safeLog("Falha ao abrir DevTools", error);
    }
  }

  return window;
}

// ✅ Função para obter URL do frontend das variáveis de ambiente
function getFrontendUrl() {
  const HARDCODED_FRONTEND_URL = "http://204.216.170.224";

  // Se ELECTRON_FRONTEND_URL está definida, usar ela
  const raw =
    process.env && process.env["ELECTRON_FRONTEND_URL"]
      ? String(process.env["ELECTRON_FRONTEND_URL"]).trim()
      : null;

  if (raw) {
    return normalizeFrontendUrl(raw) || HARDCODED_FRONTEND_URL;
  }

  // Usar URL padrão
  return HARDCODED_FRONTEND_URL;
}

// ✅ Função para obter URL do backend das variáveis de ambiente
async function pickBackendUrl() {
  const HARDCODED_BACKEND_URL = "http://204.216.170.224";

  // Se ELECTRON_BACKEND_URL ou BACKEND_URL está definida, usar ela
  const raw =
    process.env &&
      (process.env["ELECTRON_BACKEND_URL"] || process.env["BACKEND_URL"])
      ? String(
        process.env["ELECTRON_BACKEND_URL"] || process.env["BACKEND_URL"]
      ).replace(/\/+$/, "")
      : null;

  if (raw) {
    return raw;
  }

  // Usar URL padrão
  return HARDCODED_BACKEND_URL.replace(/\/+$/, "");
}

function normalizeSummonerName(value) {
  if (!value) return null;
  return String(value).toLowerCase().trim();
}

function normalizeIdentityComponent(value) {
  if (!value) return "";
  return String(value).replaceAll("#", "_").replaceAll(/\W/g, "_").toLowerCase();
}

function getInstallationIdentityFilePath() {
  return path.join(app.getPath("userData"), INSTALLATION_ID_FILE_NAME);
}

function createInstallationIdentity() {
  return {
    installationId: `install_${normalizeIdentityComponent(randomUUID())}`,
    createdAt: new Date().toISOString(),
  };
}

function getProcessSessionId() {
  if (!cachedProcessSessionId) {
    cachedProcessSessionId = `session_${normalizeIdentityComponent(randomUUID())}`;
  }

  return cachedProcessSessionId;
}

function getInstallationIdentity() {
  if (cachedInstallationIdentity?.installationId) {
    return cachedInstallationIdentity;
  }

  const fallbackIdentity = createInstallationIdentity();

  try {
    const filePath = getInstallationIdentityFilePath();
    const directoryPath = path.dirname(filePath);

    if (!fs.existsSync(directoryPath)) {
      fs.mkdirSync(directoryPath, { recursive: true });
    }

    if (fs.existsSync(filePath)) {
      const storedContent = fs.readFileSync(filePath, "utf8");
      const parsedIdentity = JSON.parse(storedContent);

      if (
        parsedIdentity &&
        typeof parsedIdentity.installationId === "string" &&
        parsedIdentity.installationId.trim() !== ""
      ) {
        cachedInstallationIdentity = {
          installationId: parsedIdentity.installationId.trim(),
          createdAt: parsedIdentity.createdAt || null,
        };
        return cachedInstallationIdentity;
      }
    }

    cachedInstallationIdentity = fallbackIdentity;
    fs.writeFileSync(
      filePath,
      JSON.stringify(cachedInstallationIdentity, null, 2),
      "utf8"
    );
    safeLog(
      "🔐 [Electron] Installation identity criada:",
      cachedInstallationIdentity.installationId
    );
    return cachedInstallationIdentity;
  } catch (error) {
    logInternalError("installation identity load/create failed", error);
    return null;
  }
}

function buildCustomSessionId(fullName) {
  if (!fullName) return null;
  const normalizedPlayer = normalizeIdentityComponent(fullName);
  if (!normalizedPlayer) return null;

  const installationIdentity = getInstallationIdentity();
  const installationId = installationIdentity?.installationId;
  const processSessionId = getProcessSessionId();

  if (!installationId || !processSessionId) {
    return null;
  }

  return `player_${normalizedPlayer}__${installationId}__${processSessionId}`;
}

function getPlayerName(player) {
  if (typeof player === "string") return player;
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

const CRITICAL_RENDERER_ACK_BY_CHANNEL = {
  "match-found": "match_found_acknowledged",
  "draft-starting": "draft_acknowledged",
  "draft-started": "draft_acknowledged",
  "game-started": "game_acknowledged",
};

const ACK_TYPE_TO_BACKEND_EVENT = {
  match_found_acknowledged: "match.found",
  draft_acknowledged: "draft.draft_started",
  game_acknowledged: "game.started",
};

function getCriticalMatchId(payload) {
  const matchId = payload?.matchId ?? payload?.data?.matchId ?? payload?.match_id;
  if (matchId === undefined || matchId === null || matchId === "") {
    return null;
  }
  return String(matchId);
}

function rememberPendingCriticalRendererEvent(channel, payload) {
  const ackType = CRITICAL_RENDERER_ACK_BY_CHANNEL[channel];
  const matchId = getCriticalMatchId(payload);
  if (!ackType || !matchId) {
    return;
  }

  pendingCriticalRendererEvents.set(matchId, {
    ackType,
    channel,
    payload,
    matchId,
  });
}

function acknowledgePendingCriticalRendererEvent(ackType, matchId) {
  const normalizedMatchId = getCriticalMatchId({ matchId });
  if (!ackType || !normalizedMatchId) {
    return false;
  }

  const pendingEvent = pendingCriticalRendererEvents.get(normalizedMatchId);
  if (!pendingEvent || pendingEvent.ackType !== ackType) {
    return false;
  }

  pendingCriticalRendererEvents.delete(normalizedMatchId);
  return true;
}

function clearPendingCriticalRendererEvent(matchId) {
  const normalizedMatchId = getCriticalMatchId({ matchId });
  if (!normalizedMatchId) {
    return false;
  }
  return pendingCriticalRendererEvents.delete(normalizedMatchId);
}

function sendCriticalEventToRenderer(channel, payload, logMessage) {
  rememberPendingCriticalRendererEvent(channel, payload);
  return sendToRenderer(channel, payload, logMessage);
}

function replayPendingCriticalRendererEvents() {
  if (!pendingCriticalRendererEvents.size) {
    return 0;
  }

  let replayed = 0;
  for (const pendingEvent of pendingCriticalRendererEvents.values()) {
    if (sendToRenderer(pendingEvent.channel, pendingEvent.payload, null)) {
      replayed += 1;
    }
  }
  return replayed;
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

function getDraftDataFromEvent(eventPayload) {
  const draftData = { ...(eventPayload?.data || eventPayload || {}) };
  const matchId =
    draftData.matchId ??
    draftData.match_id ??
    eventPayload?.matchId ??
    eventPayload?.match_id ??
    eventPayload?.data?.matchId ??
    eventPayload?.data?.match_id;

  if (matchId !== undefined && matchId !== null && matchId !== "") {
    draftData.matchId = matchId;
    draftData.match_id = draftData.match_id ?? matchId;
  }

  const currentIndex =
    draftData.currentIndex ??
    draftData.currentActionIndex ??
    draftData.currentAction ??
    draftData.action_index;
  if (currentIndex !== undefined && currentIndex !== null) {
    draftData.currentIndex = currentIndex;
    draftData.currentAction =
      draftData.currentAction ?? draftData.currentActionIndex ?? currentIndex;
  }

  const timeRemaining =
    draftData.timeRemaining ??
    draftData.secondsRemaining ??
    draftData.seconds ??
    draftData.timerSeconds;
  if (timeRemaining !== undefined && timeRemaining !== null) {
    draftData.timeRemaining = timeRemaining;
    draftData.secondsRemaining = draftData.secondsRemaining ?? timeRemaining;
    draftData.timerSeconds =
      draftData.timerSeconds ?? draftData.timeoutSeconds ?? timeRemaining;
  }

  if (draftData.teams && (draftData.teams.blue || draftData.teams.red)) {
    draftData.team1 = draftData.team1 || draftData.teams.blue?.players || [];
    draftData.team2 = draftData.team2 || draftData.teams.red?.players || [];
  }

  if (!Array.isArray(draftData.actions) && Array.isArray(draftData.phases)) {
    draftData.actions = [...draftData.phases];
  }
  if (!Array.isArray(draftData.phases) && Array.isArray(draftData.actions)) {
    draftData.phases = [...draftData.actions];
  }

  return draftData;
}

function logDraftTeams(draftData) {
  if (!draftData || typeof draftData !== "object") {
    return;
  }

  const team1Names = Array.isArray(draftData.team1)
    ? draftData.team1.map((player) => getPlayerName(player) || "UNKNOWN")
    : [];
  const team2Names = Array.isArray(draftData.team2)
    ? draftData.team2.map((player) => getPlayerName(player) || "UNKNOWN")
    : [];

  if (team1Names.length) {
    safeLog("🎮 [draft-started] Team1 players:", team1Names.join(", "));
  }
  if (team2Names.length) {
    safeLog("🎮 [draft-started] Team2 players:", team2Names.join(", "));
  }

  if (draftData.teams && typeof draftData.teams === "object") {
    safeLog("🎮 [draft-started] Teams structure:", Object.keys(draftData.teams));
    const bluePlayers = draftData.teams.blue?.players || [];
    const redPlayers = draftData.teams.red?.players || [];
    if (bluePlayers.length) {
      safeLog(
        "🎮 [draft-started] Blue players:",
        bluePlayers.map((player) => getPlayerName(player) || "UNKNOWN").join(", ")
      );
    }
    if (redPlayers.length) {
      safeLog(
        "🎮 [draft-started] Red players:",
        redPlayers.map((player) => getPlayerName(player) || "UNKNOWN").join(", ")
      );
    }
  }
}

function normalizeDraftFrontendData(draftData) {
  const frontendData = { ...getDraftDataFromEvent(draftData) };

  if (frontendData.teams && (frontendData.teams.blue || frontendData.teams.red)) {
    safeLog("🔄 [draft-started] Convertendo teams.blue/red para team1/team2");
    frontendData.team1 = frontendData.team1 || frontendData.teams.blue?.players || [];
    frontendData.team2 = frontendData.team2 || frontendData.teams.red?.players || [];
    safeLog(`🔄 [draft-started] Team1 length: ${frontendData.team1.length}`);
    safeLog(`🔄 [draft-started] Team2 length: ${frontendData.team2.length}`);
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
    logInternalError("pre-generated customSessionId failed", err);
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
      if (info) {
        void handleProactiveLcuStatus(info);
      }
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

function ensureSummonerDisplayFields(result) {
  if (!result || typeof result !== "object") return;
  if (!result.gameName || !result.tagLine) return;
  const fullName = `${result.gameName}#${result.tagLine}`;
  if (!result.displayName || result.displayName === "") {
    result.displayName = fullName;
  }
  if (!result.summonerName || result.summonerName === "") {
    result.summonerName = fullName;
  }
}

function extractSummonerId(result) {
  if (!result) return null;
  if (typeof result === "object") {
    return (
      result.summonerId ||
      result.id ||
      result.puuid ||
      result.accountId ||
      result.displayName ||
      null
    );
  }
  if (typeof result === "string") {
    try {
      const parsed = JSON.parse(result);
      if (parsed && typeof parsed === "object") {
        return (
          parsed.summonerId ||
          parsed.id ||
          parsed.puuid ||
          parsed.accountId ||
          parsed.displayName ||
          null
        );
      }
    } catch (error) {
      logInternalError("summonerId parse failed", error);
    }
  }
  return null;
}

function sendIdentifyWithSummoner(info, result) {
  if (!result || typeof result !== "object") return;
  if (!result.gameName || !result.tagLine) return;

  const summonerName = result.displayName || `${result.gameName}#${result.tagLine}`;
  const identifyWithSummoner = {
    type: "identify",
    playerId: process.env.ELECTRON_CLIENT_ID || "electron-client",
    summonerName,
    data: {
      lockfile: info,
      gameName: result.gameName,
      tagLine: result.tagLine,
    },
  };
  try {
    wsClient.send(JSON.stringify(identifyWithSummoner));
    safeLog(`✅ Identify com summonerName enviado: ${summonerName}`);
  } catch (error) {
    safeLog("❌ Erro ao enviar identify com summonerName", String(error));
  }
}

function sendRegisterLcuConnection(info, result) {
  if (!result || typeof result !== "object") return;
  if (!result.gameName || !result.tagLine) return;

  const summonerName = result.displayName || `${result.gameName}#${result.tagLine}`;
  const registerLcuConnection = {
    type: "register_lcu_connection",
    summonerName,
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
      `🎯 LCU connection registrada para ${summonerName} (profileIcon: ${result.profileIconId || "N/A"
      })`
    );
  } catch (error) {
    safeLog("❌ Erro ao registrar LCU connection", String(error));
  }
}

function sendLcuStatus(result, summonerId) {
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
}

function sendLcuStatusError(error) {
  const statusMsg = {
    type: "lcu_status",
    data: { status: 500, error: String(error), summonerId: null },
  };
  try {
    wsClient.send(JSON.stringify(statusMsg));
  } catch (sendError) {
    safeLog("failed to send lcu_status", String(sendError));
  }
}

async function handleProactiveLcuStatus(info) {
  try {
    const result = await performLcuRequest(
      "GET",
      "/lol-summoner/v1/current-summoner"
    );
    ensureSummonerDisplayFields(result);
    safeLog("proactive lcu current-summoner ->", result);
    sendIdentifyWithSummoner(info, result);
    sendRegisterLcuConnection(info, result);
    const summonerId = extractSummonerId(result);
    sendLcuStatus(result, summonerId);

    // Tenta vincular automaticamente ao Discord via IPC (fire-and-forget)
    if (result && result.gameName && result.tagLine) {
      const fullName = `${result.gameName}#${result.tagLine}`;
      tryAutoLinkDiscord(fullName).catch((err) =>
        safeLog("[discord-ipc] auto-link error (non-fatal)", String(err))
      );
    }
  } catch (error) {
    sendLcuStatusError(error);
  }
}

// ---------------------------------------------------------------------------
// Discord IPC auto-link
// ---------------------------------------------------------------------------

/** Singleton do cliente Discord IPC (reutilizado entre chamadas). */
let _discordIpcClient = null;

/**
 * Tenta obter o usuário Discord logado localmente e vincular ao summoner via backend.
 *
 * Fluxo:
 *  1. Conecta ao Discord IPC (named pipe local — sem OAuth, sem browser)
 *  2. Recebe o usuário Discord do handshake (id, username)
 *  3. Chama POST /api/v1/discord/auto-link com discord_id + summoner_name
 *
 * Requer que o Discord esteja aberto na máquina e que DISCORD_CLIENT_ID esteja
 * configurado (Application ID do bot — visível no Discord Developer Portal).
 *
 * @param {string} summonerName - Ex: "Faker#BR1"
 */
/**
 * @typedef {{ success: true, action: string, summoner: string, discordUsername: string }
 *          | { success: false, error: string }} AutoLinkResult
 */

/**
 * Tenta vincular o summoner ao Discord via IPC local.
 * Retorna um objeto de resultado — não lança exceções.
 * @param {string} summonerName
 * @returns {Promise<AutoLinkResult>}
 */
async function tryAutoLinkDiscord(summonerName) {
  const clientId = process.env.DISCORD_CLIENT_ID;
  if (!clientId) {
    safeLog("[discord-ipc] DISCORD_CLIENT_ID não configurado — auto-link desabilitado");
    return { success: false, error: "DISCORD_CLIENT_ID não configurado" };
  }

  const backendBase = currentBackendBaseUrl;
  if (!backendBase) {
    safeLog("[discord-ipc] backendBaseUrl não disponível ainda — ignorando");
    return { success: false, error: "Backend não conectado" };
  }

  // Reutiliza cliente já conectado
  if (_discordIpcClient && _discordIpcClient.isConnected && _discordIpcClient.user) {
    return _postAutoLink(backendBase, _discordIpcClient.user, summonerName);
  }

  // Cria novo cliente e conecta
  _discordIpcClient = new DiscordIpcClient(clientId);
  _discordIpcClient.on("disconnected", () => {
    safeLog("[discord-ipc] Conexão com Discord encerrada");
    _discordIpcClient = null;
  });

  try {
    const user = await _discordIpcClient.connect();
    safeLog(`[discord-ipc] Usuário Discord detectado: ${user.username} (${user.id})`);
    return _postAutoLink(backendBase, user, summonerName);
  } catch (err) {
    safeLog("[discord-ipc] Não foi possível conectar ao Discord:", String(err));
    _discordIpcClient = null;
    return { success: false, error: "Discord não encontrado — abra o Discord primeiro" };
  }
}

/**
 * Envia requisição de auto-link ao backend e retorna o resultado.
 * @param {string} backendBase
 * @param {{ id: string, username: string }} discordUser
 * @param {string} summonerName
 * @returns {Promise<AutoLinkResult>}
 */
async function _postAutoLink(backendBase, discordUser, summonerName) {
  const params = new URLSearchParams({
    discord_id: discordUser.id,
    discord_username: discordUser.username,
    summoner_name: summonerName,
  });
  const url = `${backendBase}/api/v1/discord/auto-link?${params}`;

  return new Promise((resolve) => {
    const urlParsed = new URL(url);
    const lib = urlParsed.protocol === "https:" ? https : http;

    const req = lib.request(
      {
        hostname: urlParsed.hostname,
        port: urlParsed.port || (urlParsed.protocol === "https:" ? 443 : 80),
        path: urlParsed.pathname + urlParsed.search,
        method: "POST",
        headers: { "Content-Length": 0 },
      },
      (res) => {
        let body = "";
        res.on("data", (chunk) => (body += chunk));
        res.on("end", () => {
          try {
            const json = JSON.parse(body);
            safeLog(`[discord-ipc] Auto-link ${json.action}: ${discordUser.username} → ${summonerName}`);
            resolve({
              success: true,
              action: json.action,
              summoner: summonerName,
              discordUsername: discordUser.username,
            });
          } catch (_) {
            safeLog("[discord-ipc] Auto-link resposta inesperada:", body);
            resolve({ success: false, error: "Resposta inesperada do backend" });
          }
        });
      }
    );

    req.on("error", (err) => {
      safeLog("[discord-ipc] Erro na requisição auto-link:", String(err));
      resolve({ success: false, error: String(err) });
    });

    req.end();
  });
}

/**
 * Handler IPC exposto ao renderer via preload.
 * Permite que o botão "Vincular" na fila dispare o auto-link.
 */
ipcMain.handle("discord:auto-link", async () => {
  if (!lastKnownSummoner) {
    return {
      success: false,
      error: "League of Legends não detectado — abra o cliente primeiro",
    };
  }
  return tryAutoLinkDiscord(lastKnownSummoner);
});

// ✅ Fase 7: Mapeamento de eventos gRPC → handlers (usado pelo stream)
const GRPC_EVENT_MAPPING = {
  "queue.queue_update": "queue_update",
  "queue.player_joined": "player_joined_queue",
  "queue.player_left": "player_left_queue",
  "match.match_found": "match_found",
  "match.found": "match_found",
  "match.acceptance_progress": "acceptance_progress",
  "match.acceptance_timer": "acceptance_timer",
  "match.timer": "acceptance_timer",
  "match.player_accepted": "player_accepted",
  "match.player_declined": "player_declined",
  "match.cancelled": "match_cancelled",
  match_linked: "match_linked",
  "draft.draft_started": "draft_started",
  "draft.draft_action": "draft_updated",
  "draft.draft_completed": "draft_updated",
  "draft.timer": "draft_timer",
  "draft.pick": "pick_champion",
  "draft.ban": "ban_champion",
  "draft.confirmation_update": "draft_confirmation_update",
  "draft.confirmed": "draft_confirmed",
  "draft.cancelled": "draft_cancelled",
  "game.started": "game_started",
  "game.ended": "game_ended",
  "game.lp_update": "game_lp_update",
  "game.cancelled": "game_cancelled",
};

function buildGrpcEventEnvelope(event, mappedType) {
  let payload = event.payload;

  if ((!payload || typeof payload !== "object") && event.payload_json) {
    try {
      payload = JSON.parse(event.payload_json);
    } catch (error) {
      safeLog("[electron] Falha ao parsear payload_json do gRPC:", error);
      payload = {};
    }
  }

  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    payload = {};
  }

  if (
    mappedType === "acceptance_timer" &&
    payload.secondsRemaining === undefined &&
    payload.seconds !== undefined
  ) {
    payload.secondsRemaining = payload.seconds;
  }

  if (event.match_id !== undefined && payload.matchId === undefined) {
    payload.matchId = event.match_id;
  }

  return {
    type: mappedType,
    data: payload,
    ...payload,
    timestamp: event.timestamp_ms || Date.now(),
    messageId: event.message_id || undefined,
  };
}

let gatewayEventChain = Promise.resolve();

function dispatchGrpcGatewayEvent(event) {
  const mappedType = GRPC_EVENT_MAPPING[event.event_type] || event.event_type;
  const handler = WEB_SOCKET_HANDLERS.get(mappedType);
  const json = buildGrpcEventEnvelope(event, mappedType);

  // um de cada vez, na ordem em que chegaram: a tela não recebe o velho depois do novo
  gatewayEventChain = gatewayEventChain
    .then(() => {
      // com prazo: uma chamada presa ao LoL não pode segurar o resto da fila
      let timer;
      const giveUp = new Promise((resolve) => (timer = setTimeout(resolve, 5000)));
      const handled = handler ? handler(json) : sendToRenderer("gateway:event", json, null);
      return Promise.race([handled, giveUp]).finally(() => clearTimeout(timer));
    })
    .catch((error) => safeLog("[electron] Falha ao tratar evento:", mappedType, error));
  return gatewayEventChain;
}

// Único ponto que abre o canal de eventos; reabre quando a sessão muda (troca de conta).
function ensureGatewayStream(summonerName, customSessionId) {
  if (GrpcManager.streamState?.customSessionId === customSessionId) return;
  GrpcManager.startStream(summonerName, customSessionId, dispatchGrpcGatewayEvent);
}

async function resolveValidatedSummonerName(fallbackSummoner) {
  const currentSummoner = await getCurrentSummonerFromLCU();
  if (currentSummoner) {
    return currentSummoner;
  }

  if (lastKnownSummoner) {
    return lastKnownSummoner;
  }

  if (fallbackSummoner) {
    return fallbackSummoner;
  }

  throw new Error("Summoner atual nao disponivel no Electron/LCU");
}

async function postCriticalEventAckToBackend(
  ackType,
  matchId,
  summonerName,
  customSessionId
) {
  if (!currentBackendBaseUrl) {
    throw new Error("Backend URL atual nao disponivel no Electron");
  }
  if (!customSessionId) {
    throw new Error("customSessionId required for critical event ack");
  }

  const response = await fetch(
    `${currentBackendBaseUrl}/api/sync/critical-event/ack`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "User-Agent": "LoL-Matchmaking-Electron/1.0.0",
        "X-Summoner-Name": summonerName,
        ...(process.env.BACKEND_GATEWAY_TOKEN
          ? { Authorization: "Bearer " + process.env.BACKEND_GATEWAY_TOKEN }
          : {}),
      },
      body: JSON.stringify({
        type: ackType,
        matchId,
        summonerName,
        customSessionId,
      }),
    }
  );

  let data = null;
  try {
    data = await response.json();
  } catch (_error) {
    data = null;
  }

  if (!response.ok || data?.success === false) {
    throw new Error(
      data?.error ||
        `Falha ao confirmar ack critico no backend (HTTP ${response.status})`
    );
  }

  return data;
}

async function postMatchVoteToBackend(matchId, summonerName, lcuGameId) {
  if (!currentBackendBaseUrl) {
    throw new Error("Backend URL atual nao disponivel no Electron");
  }

  const customSessionId = lastKnownCustomSessionId || buildCustomSessionId(summonerName);
  if (!customSessionId) {
    throw new Error("customSessionId required for match vote");
  }

  const response = await fetch(
    `${currentBackendBaseUrl}/api/match/${matchId}/vote`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "User-Agent": "LoL-Matchmaking-Electron/1.0.0",
        "X-Summoner-Name": summonerName,
        "X-Custom-Session-Id": customSessionId,
        ...(process.env.BACKEND_GATEWAY_TOKEN
          ? { Authorization: "Bearer " + process.env.BACKEND_GATEWAY_TOKEN }
          : {}),
      },
      body: JSON.stringify({
        summonerName,
        lcuGameId,
      }),
    }
  );

  let data = null;
  try {
    data = await response.json();
  } catch (_error) {
    data = null;
  }

  if (!response.ok || data?.success === false) {
    throw new Error(
      data?.detail ||
        data?.error ||
        `Falha ao votar na vinculacao da partida (HTTP ${response.status})`
    );
  }

  return data;
}

async function requestDraftStateFromBackend(matchId, reason = "manual") {
  const numericMatchId = Number(matchId);
  if (!Number.isFinite(numericMatchId) || numericMatchId <= 0) {
    throw new Error("matchId invalido para request_draft_state");
  }

  const backendBaseUrl = currentBackendBaseUrl || (await pickBackendUrl());
  const summonerName = await resolveValidatedSummonerName();
  const response = await fetch(
    `${backendBaseUrl}/api/match/${numericMatchId}/draft-session`,
    {
      method: "GET",
      headers: {
        "Content-Type": "application/json",
        "User-Agent": "LoL-Matchmaking-Electron/1.0.0",
        "X-Summoner-Name": summonerName,
        ...(process.env.BACKEND_GATEWAY_TOKEN
          ? { Authorization: "Bearer " + process.env.BACKEND_GATEWAY_TOKEN }
          : {}),
      },
    }
  );

  let data = null;
  try {
    data = await response.json();
  } catch (_error) {
    data = null;
  }

  if (!response.ok || !data || data.exists === false) {
    throw new Error(
      data?.detail ||
        data?.error ||
        `Falha ao buscar snapshot atual do draft (HTTP ${response.status})`
    );
  }

  const draftPayload = {
    ...data,
    matchId: data.matchId || data.id || numericMatchId,
    syncSource: "request_draft_state",
    syncReason: reason,
    requestedBy: summonerName,
    _syncTimestamp: Date.now(),
  };
  const eventTimestamp = new Date().toISOString();

  safeLog("🔄 [draft-sync] Snapshot atual do draft recebido do backend", {
    matchId: draftPayload.matchId,
    reason,
    currentAction: draftPayload.currentAction,
    currentPlayer: draftPayload.currentPlayer,
    timeRemaining: draftPayload.timeRemaining,
    status: draftPayload.status,
    phase: draftPayload.currentPhase || draftPayload.phase,
    confirmedCount: draftPayload.confirmedCount,
  });

  await handleDraftUpdatedEvent({
    type: "draft_updated",
    matchId: draftPayload.matchId,
    data: draftPayload,
    timestamp: eventTimestamp,
  });

  const timeRemaining =
    draftPayload.timeRemaining ?? draftPayload.timerSeconds;
  if (timeRemaining !== undefined) {
    await handleDraftUpdateEvent({
      type: "draft_update",
      matchId: draftPayload.matchId,
      data: {
        matchId: draftPayload.matchId,
        timeRemaining,
        timerSeconds: draftPayload.timerSeconds ?? timeRemaining,
        syncSource: "request_draft_state",
        syncReason: reason,
      },
      timestamp: eventTimestamp,
    });
  }

  return {
    success: true,
    refreshed: true,
    matchId: draftPayload.matchId,
    currentAction: draftPayload.currentAction,
    timeRemaining,
    phase: draftPayload.currentPhase || draftPayload.phase,
    confirmedCount: draftPayload.confirmedCount || 0,
  };
}

let streamStartTimer = null;

function startGrpcStreamWhenReady(backendBase) {
  clearTimeout(streamStartTimer);
  getPreGeneratedSessionInfo().then((sessionInfo) => {
    // o LoL pode demorar a subir: sem isso o app ficava sem canal até reiniciar
    const summonerKnown = sessionInfo?.summonerName && sessionInfo.customSessionId;
    if (!summonerKnown || !GrpcManager.isConnected) {
      streamStartTimer = setTimeout(
        () => startGrpcStreamWhenReady(backendBase),
        summonerKnown ? 1000 : 3000
      );
      return;
    }
    console.log("[electron] 🔒 Iniciando gRPC Event Stream para:", sessionInfo.summonerName);
    ensureGatewayStream(sessionInfo.summonerName, sessionInfo.customSessionId);
  });
}

async function startWebSocketGateway(backendBase) {
  console.log("[electron] === startWebSocketGateway (gRPC-only) ===");
  try {
    let grpcUrl;
    try {
      const parsed = new URL(backendBase);
      grpcUrl = parsed.hostname + ":50052";
    } catch (e) {
      grpcUrl = backendBase.replace("http://", "").replace("https://", "").split(":")[0] + ":50052";
    }
    GrpcManager.init(grpcUrl);
    console.log("[electron] WebSocket desativado (Fase 7). Apenas gRPC.");
    setTimeout(() => startGrpcStreamWhenReady(backendBase), 1500);
  } catch (err) {
    console.error("[electron] Erro ao iniciar gRPC:", err);
  }
}

async function connectWebSocketGateway(backendBase) {
  const parsed = new URL(backendBase);
  const sessionInfo = await getPreGeneratedSessionInfo();
  if (sessionInfo.customSessionId) {
    safeLog(
      "🎯 [ELECTRON] CustomSessionId PRÉ-GERADO:",
      sessionInfo.customSessionId
    );
    safeLog("   Summoner:", sessionInfo.summonerName);
  }

  const wsUrl = buildGatewayWebSocketUrl(parsed, sessionInfo);
  console.log("[electron] 🔌 WebSocket URL construída:", wsUrl);
  safeLog("🔌 [ELECTRON MAIN] Tentando conectar WebSocket gateway em:", wsUrl);

  wsClient = createGatewayWebSocket(wsUrl, sessionInfo);
  attachGatewayEventHandlers(backendBase, wsUrl);

  // ✅ Mapeamento de eventos gRPC para handlers existentes
  const GRPC_EVENT_MAPPING = {
    // Queue
    "queue.queue_update": "queue_update",
    "queue.player_joined": "player_joined_queue",
    "queue.player_left": "player_left_queue",

    // Match / acceptance
    // Backend publica evento no event_bus como "match.match_found"
    // e o payload normalmente tem phase="match_found".
    // O frontend espera o tipo simples "match_found".
    "match.match_found": "match_found",
    "match.found": "match_found", // fallback para futuros ajustes de nome
    "match.acceptance_progress": "acceptance_progress",
    "match.timer": "acceptance_timer", // Verificar nome exato no backend
    "match.player_accepted": "player_accepted",
    "match.player_declined": "player_declined",
    "match.cancelled": "match_cancelled",

    // Draft
    "draft.starting": "draft_starting",
    "draft.started": "draft_started",
    "draft.update": "draft_update",
    "draft.timer": "draft_timer",
    "draft.pick": "pick_champion",
    "draft.ban": "ban_champion",
    "draft.confirmed": "draft_confirmed",

    // Game
    "game.started": "game_started",
    "game.cancelled": "game_cancelled"
  };

  // Iniciar Stream gRPC se possível
  if (sessionInfo.summonerName && GrpcManager.isConnected) {
    console.log("[electron] 🔒 Iniciando gRPC Event Stream para:", sessionInfo.summonerName);

    GrpcManager.startStream(sessionInfo.summonerName, sessionInfo.customSessionId, (event) => {
      console.log("[electron] 📨 [GRPC] Evento recebido:", event.event_type);

      dispatchGrpcGatewayEvent(event);
      return;
      const mappedType = GRPC_EVENT_MAPPING[event.event_type] || event.event_type;
      const handler = WEB_SOCKET_HANDLERS.get(mappedType);

      if (handler) {
        console.log(`[electron] 🔄 [GRPC] Dispatching to WS handler: ${mappedType}`);
        // Payload gRPC já vem como objeto JS
        // Adicionamos type para compatibilidade com handlers que checam json.type
        const json = { type: mappedType, ...event.payload };
        // Alguns handlers esperam timestamp
        if (!json.timestamp) json.timestamp = Date.now();

        handler(json);
      } else {
        console.log(`[electron] ⚠️ [GRPC] No WS handler found for: ${event.event_type} (mapped: ${mappedType})`);
        // Fallback: Enviar para renderer como evento genérico
        sendToRenderer("gateway:event", event, null);
      }
    });
  } else if (sessionInfo.summonerName) {
    // Se gRPC ainda não conectou (heartbeat pending), tentar em breve
    setTimeout(() => {
      if (GrpcManager.isConnected) {
        console.log("[electron] 🔒 Iniciando gRPC Event Stream (delayed) para:", sessionInfo.summonerName);
        GrpcManager.startStream(sessionInfo.summonerName, sessionInfo.customSessionId, (event) => {
          console.log("[electron] 📨 [GRPC] Evento recebido:", event.event_type);

          dispatchGrpcGatewayEvent(event);
          return;
          const mappedType = GRPC_EVENT_MAPPING[event.event_type] || event.event_type;
          const handler = WEB_SOCKET_HANDLERS.get(mappedType);

          if (handler) {
            console.log(`[electron] 🔄 [GRPC] Dispatching to WS handler: ${mappedType}`);
            const json = { type: mappedType, ...event.payload };
            if (!json.timestamp) json.timestamp = Date.now();
            handler(json);
          } else {
            sendToRenderer("gateway:event", event, null);
          }
        });
      }
    }, 1000);
  }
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

        if (GrpcManager.isConnected) {
          safeLog("🔄 [Electron] Novo caminho configurado - stream pode ser reiniciado.");
          setTimeout(() => checkLockfileAndConnect(), 1000);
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

void (async () => { // NOSONAR - Electron main process runs in CommonJS, top-level await is not available.
  try {
    await app.whenReady();
    console.log("[electron] ========== APP READY ==========");
    const isDev =
      process.env.ELECTRON_DEV === "1" ||
      process.argv.includes("--dev") ||
      !app.isPackaged;
    console.log("[electron] isDev:", isDev);

    // ✅ NOVO: Carregar configuração personalizada do League
    loadLeagueConfig();

    const frontendUrl = getFrontendUrl();
    const backendUrl = await pickBackendUrl();
    currentBackendBaseUrl = String(backendUrl || "").replace(/\/+$/, "");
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
})();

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

function shouldPushLcuConfigToBackend(backendBase) {
  const forcedValue = String(
    process.env?.ELECTRON_FORCE_LCU_CONFIG_PUSH || ""
  ).trim().toLowerCase();
  if (forcedValue === "1" || forcedValue === "true") {
    return true;
  }

  try {
    const parsed = new URL(String(backendBase || ""));
    return (
      parsed.hostname === "127.0.0.1" ||
      parsed.hostname === "localhost" ||
      parsed.hostname === "::1"
    );
  } catch (error) {
    safeLog("⚠️ [Electron] Backend URL inválida para push legado de LCU:", {
      backendBase,
      error: String(error),
    });
    return false;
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
  let loggedLegacyPushSkip = false;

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
          if (shouldPushLcuConfigToBackend(backendBase)) {
            postConfigToBackend(backendBase, parsed);
          } else if (!loggedLegacyPushSkip) {
            loggedLegacyPushSkip = true;
            safeLog(
              "ℹ️ [Electron] Push legado /api/lcu/configure ignorado para backend não local",
              backendBase
            );
          }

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
  });

  safeLog("lockfile watcher started, probing candidates", candidates);
}

// -------------------------------------------------------------------------------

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
      json.path || json.endpoint,
      json.body || json.body_json
    );
    safeLog(
      "ws gateway performLcuRequest success for",
      json.path || json.endpoint,
      "result type:",
      typeof result
    );
    
    // Fase 7: enviar resposta LCU via gRPC
    const bodyJson = typeof result === "string" ? result : JSON.stringify(result || {});
    await GrpcManager.sendLcuResponseToBackend(json.id, 200, bodyJson, "");
    safeLog("lcu_response enviada via gRPC para", json.id);
  } catch (err) {
    safeLog("lcu_request handler error", String(err));
    await GrpcManager.sendLcuResponseToBackend(
      json.id,
      500,
      "{}",
      String(err)
    ).catch((e) => safeLog("sendLcuResponseToBackend error", e));
  }
}

async function handleDiscordRequestMessage(json) {
  if (!wsClient || wsClient.readyState !== WebSocket.OPEN) {
    safeLog("discord_request ignorado (gRPC-only)");
    return;
  }
  safeLog("ws gateway received discord_request", json.id, json.method, json.path);
  try {
    const result = await performDiscordRequest(
      json.method || "GET",
      json.path,
      json.body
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
    wsClient.send(
      JSON.stringify({
        type: "discord_response",
        id: json.id,
        status: 500,
        error: String(err),
      })
    );
  }
}

async function handleDiscordStatusMessage() {
  if (!wsClient || wsClient.readyState !== WebSocket.OPEN) {
    safeLog("get_discord_status ignorado (gRPC-only)");
    return;
  }
  try {
    const status = await getDiscordStatus();
    wsClient.send(JSON.stringify({ type: "discord_status", data: status }));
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
  if (!wsClient || wsClient.readyState !== WebSocket.OPEN) {
    safeLog("get_discord_users_online ignorado (gRPC-only)");
    return;
  }
  try {
    const users = await getDiscordUsersOnline();
    wsClient.send(JSON.stringify({ type: "discord_users_online", users }));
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
    ? "confirm_identity_critical:"
    : "confirm_identity:";
  safeLog(logPrefix, isCritical ? json.actionType : "");

  try {
    const summoner = await performLcuRequest(
      "GET",
      "/lol-summoner/v1/current-summoner"
    );
    const summonerName = `${summoner.gameName}#${summoner.tagLine}`;
    const token = lastKnownCustomSessionId || buildCustomSessionId(summonerName);
    await GrpcManager.confirmIdentity(summonerName, token);
    safeLog(
      isCritical ? "✅ [Electron] Identidade CRÍTICA confirmada:" : "✅ [Electron] Identidade confirmada:",
      summonerName
    );
  } catch (err) {
    safeLog("❌ [Electron] Erro ao confirmar identidade:", err);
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
    const payload = json?.data && !Array.isArray(json.data) ? json.data : json;
    const playersList =
      payload?.playersList ||
      payload?.playersInQueueList ||
      (Array.isArray(json?.data) ? json.data : null) ||
      payload?.data ||
      [];
    const normalizedQueueUpdate = {
      ...json,
      data: playersList,
      playersList,
      playersInQueueList: playersList,
      totalPlayers:
        payload?.totalPlayers ??
        payload?.playersInQueue ??
        payload?.players ??
        playersList.length,
    };
    mainWindow.webContents.send("queue-update", normalizedQueueUpdate);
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
  ["draft_timer", handleDraftTimerEventV2],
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
  ["match_linked", handleMatchLinkedEvent],
  ["game_ended", handleGameEndedEvent],
  ["game_lp_update", handleGameLpUpdateEvent],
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
let currentBackendBaseUrl = null;
const pendingCriticalRendererEvents = new Map();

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
          const fullName =
            summoner?.gameName && summoner?.tagLine
              ? `${summoner.gameName}#${summoner.tagLine}`
              : summoner?.displayName || summoner?.internalName || "";

          if (!fullName) {
            proactiveMonitoringEnabled = false;
            safeLog(
              "⚠️ [Player-Sessions] [ELECTRON] Monitoramento proativo não iniciado: summoner ainda indisponível no LCU"
            );
            return;
          }

          currentSummonerInfo = {
            summonerName: fullName,
            gameName: summoner.gameName,
            tagLine: summoner.tagLine,
            puuid: summoner.puuid,
            summonerId: summoner.summonerId,
          };

          safeLog(
            "🔗 [Player-Sessions] [ELECTRON] Monitoramento proativo ativo para: " +
            fullName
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
      `🔍 [Player-Sessions] [ELECTRON] É para este jogador: ${isMatch ? "SIM" : "NÃO"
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
      sendCriticalEventToRenderer(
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
  // o servidor só manda ao canal o que é deste jogador; com o LoL lento o evento sumia
  const streamSummoner = GrpcManager.streamState?.summonerName;
  if (streamSummoner) return streamSummoner;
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
    findPlayerInTeams(json.teams, currentNormalized, "ðŸŽ® [match-found]") ||
    isPlayerInList(json.team1, currentNormalized) ||
    isPlayerInList(json.team2, currentNormalized) ||
    isPlayerInList(json.players, currentNormalized) ||
    isPlayerInList(json.recipients, currentNormalized)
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
      sendCriticalEventToRenderer(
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
      json.recipients,
      currentNormalized,
      "🏆 [winner-modal] ✅ Jogador encontrado em recipients:"
    ) ||
    isPlayerInList(
      json.players,
      currentNormalized,
      "🏆 [winner-modal] ✅ Jogador encontrado em players:"
    ) ||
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
      json.recipients,
      currentNormalized,
      "🗳️ [vote-winner] ✅ Jogador encontrado em recipients:"
    ) ||
    isPlayerInList(
      json.players,
      currentNormalized,
      "🗳️ [vote-winner] ✅ Jogador encontrado em players:"
    ) ||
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
    // CustomSessionId identifica jogador + instalação + processo atual do Electron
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
            ...(lastKnownCustomSessionId
              ? { "X-Custom-Session-Id": lastKnownCustomSessionId }
              : {}),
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

      // Fase 7: reconnect_check_response não tem RPC gRPC dedicado
      safeLog(
        "🔄 [reconnect-check] gRPC-only: resposta reconnect_check não enviada (sem RPC)"
      );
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

async function handleDraftTimerEventV2(json) {
  try {
    const draftData = getDraftDataFromEvent(json);

    safeLog("⏰ [draft-timer] ===== DRAFT_TIMER RECEBIDO NO ELECTRON =====");
    safeLog("⏰ [draft-timer] MatchId:", draftData.matchId);
    safeLog(
      "⏰ [draft-timer] SecondsRemaining:",
      draftData.secondsRemaining ?? draftData.timeRemaining
    );
    safeLog("⏰ [draft-timer] CurrentPlayer:", draftData.currentPlayer);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog("⏰ [draft-timer] Current summoner:", currentSummoner || "UNKNOWN");

    let isForThisPlayer = true;
    const currentNormalized = normalizeSummonerName(currentSummoner);
    if (Array.isArray(draftData.recipients) && currentNormalized) {
      isForThisPlayer = draftData.recipients.some(
        (player) =>
          normalizeSummonerName(getPlayerName(player)) === currentNormalized
      );
      safeLog(`⏰ [draft-timer] Validação por recipients: ${isForThisPlayer}`);
    } else if (
      Array.isArray(draftData.players) ||
      draftData.teams ||
      draftData.team1 ||
      draftData.team2
    ) {
      isForThisPlayer = await isDraftForThisPlayer(
        draftData,
        currentSummoner
      );
    } else {
      safeLog("⏰ [draft-timer] Sem filtro de destino - enviando para todos");
    }

    if (!isForThisPlayer) {
      safeLog("⏰ [draft-timer] ❌ Draft_timer NÃO é para este jogador - ignorando");
      return;
    }

    safeLog("⏰ [draft-timer] ✅ Draft_timer É para este jogador!");
    safeLog("⏰ [draft-timer] ================================================");

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("draft-timer", draftData);
      safeLog("⏰ [draft-timer] ✅ Draft_timer enviado para o frontend via IPC");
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
    // o servidor manda os times em `session`, não na raiz do evento
    const withTeams = json.teams || json.team1 ? json : json.session || json.gameData || json;
    const isForThisPlayer = await isDraftForThisPlayer(withTeams, currentSummoner);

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

      sendCriticalEventToRenderer("game-started", frontendData, null);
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

async function handleMatchLinkedEvent(json) {
  try {
    safeLog("🔗 [match-linked] ===== MATCH_LINKED RECEBIDO NO ELECTRON =====");
    safeLog("🔗 [match-linked] MatchId:", json.matchId);
    safeLog("🔗 [match-linked] Winner:", json.winner);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "🔗 [match-linked] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    const isForThisPlayer = await isVoteWinnerForThisPlayer(
      json,
      currentSummoner
    );

    if (!isForThisPlayer) {
      safeLog(
        "🔗 [match-linked] ❌ Match_linked NÃO é para este jogador - ignorando"
      );
      return;
    }

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("match-linked", json);
      safeLog(
        "🔗 [match-linked] ✅ Match_linked enviado para o frontend via IPC"
      );
    }
  } catch (error) {
    safeLog("❌ [match-linked] Erro ao processar match_linked:", error);
  }
}

async function handleGameEndedEvent(json) {
  try {
    safeLog("🏁 [game-ended] ===== GAME_ENDED RECEBIDO NO ELECTRON =====");
    safeLog("🏁 [game-ended] MatchId:", json.matchId);
    safeLog("🏁 [game-ended] Winner:", json.winner);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "🏁 [game-ended] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    const isForThisPlayer = await isVoteWinnerForThisPlayer(
      json,
      currentSummoner
    );

    if (!isForThisPlayer) {
      safeLog(
        "🏁 [game-ended] ❌ Game_ended NÃO é para este jogador - ignorando"
      );
      return;
    }

    clearPendingCriticalRendererEvent(json.matchId);

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("game-ended", json);
      safeLog(
        "🏁 [game-ended] ✅ Game_ended enviado para o frontend via IPC"
      );
    }
  } catch (error) {
    safeLog("❌ [game-ended] Erro ao processar game_ended:", error);
  }
}

async function handleGameLpUpdateEvent(json) {
  try {
    safeLog("📈 [game-lp-update] ===== GAME_LP_UPDATE RECEBIDO NO ELECTRON =====");
    safeLog("📈 [game-lp-update] MatchId:", json.matchId);

    const currentSummoner = await getCurrentSummonerFromLCU();
    safeLog(
      "📈 [game-lp-update] Current summoner:",
      currentSummoner || "UNKNOWN"
    );

    const isForThisPlayer = await isVoteWinnerForThisPlayer(
      json,
      currentSummoner
    );

    if (!isForThisPlayer) {
      safeLog(
        "📈 [game-lp-update] ❌ Game_lp_update NÃO é para este jogador - ignorando"
      );
      return;
    }

    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("game-lp-update", json);
      safeLog(
        "📈 [game-lp-update] ✅ Game_lp_update enviado para o frontend via IPC"
      );
    }
  } catch (error) {
    safeLog("❌ [game-lp-update] Erro ao processar game_lp_update:", error);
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
    clearPendingCriticalRendererEvent(json.data?.matchId || json.matchId);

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
    clearPendingCriticalRendererEvent(json.data?.matchId || json.matchId);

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
    clearPendingCriticalRendererEvent(json.data?.matchId || json.matchId);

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

    // Fase 7: mute_spectator, unmute_spectator, ping, heartbeat não têm RPC gRPC dedicado
    safeLog(
      `🔐 [game-action] ⚠️ Ação ${actionType} sem RPC gRPC (modo gRPC-only) - ignorada`
    );
    return false;
  } catch (error) {
    safeLog(`❌ [game-action] Erro ao validar ação ${actionType}:`, error);
    return false;
  }
}

// ✅ NOVO: Handlers IPC para TODAS as ações do frontend (SEGURANÇA TOTAL)
ipcMain.handle("gateway:ack-critical-event", async (_event, ackData) => {
  try {
    const ackType = ackData?.type || ackData?.eventType;
    const matchId = ackData?.matchId ?? ackData?.data?.matchId;
    if (!ACK_TYPE_TO_BACKEND_EVENT[ackType]) {
      return {
        success: false,
        acknowledged: false,
        error: "unsupported ack type",
      };
    }

    if (!matchId) {
      return {
        success: false,
        acknowledged: false,
        error: "missing matchId",
      };
    }

    const summonerName = await resolveValidatedSummonerName(
      ackData?.summonerName || ackData?.playerName
    );
    const localAcknowledged = acknowledgePendingCriticalRendererEvent(
      ackType,
      matchId
    );
    const backendResponse = await postCriticalEventAckToBackend(
      ackType,
      matchId,
      summonerName,
      lastKnownCustomSessionId
    );

    safeLog("✅ [gateway-ack] Ack crítico confirmado", {
      ackType,
      matchId,
      summonerName,
      localAcknowledged,
      backendAcknowledged: backendResponse?.acknowledged === true,
    });

    return {
      success: true,
      acknowledged:
        localAcknowledged || backendResponse?.acknowledged === true,
      localAcknowledged,
      backendAcknowledged: backendResponse?.acknowledged === true,
    };
  } catch (error) {
    safeLog("❌ [gateway-ack] Falha ao confirmar ack crítico", {
      ackType: ackData?.type || ackData?.eventType,
      matchId: ackData?.matchId ?? ackData?.data?.matchId,
      error: error?.message || String(error),
    });
    return {
      success: false,
      acknowledged: false,
      error: error?.message || String(error),
    };
  }
});

ipcMain.handle("gateway:replay-pending-critical-events", async () => {
  const replayed = replayPendingCriticalRendererEvents();
  safeLog("ℹ️ [gateway-ack] Replay de eventos críticos pendentes", {
    replayed,
  });
  return {
    success: true,
    replayed,
  };
});

ipcMain.on("session:get-context", (event) => {
  event.returnValue = {
    customSessionId: lastKnownCustomSessionId || null,
    summonerName: lastKnownSummoner || null,
  };
});

ipcMain.handle("gateway:request-draft-state", async (_event, payload) => {
  try {
    return await requestDraftStateFromBackend(
      payload?.matchId,
      payload?.reason || "renderer_request"
    );
  } catch (error) {
    safeLog("❌ [draft-sync] Falha ao processar request_draft_state", {
      matchId: payload?.matchId,
      reason: payload?.reason,
      error: error?.message || String(error),
    });
    return {
      success: false,
      refreshed: false,
      error: error?.message || String(error),
    };
  }
});

// === MATCH ACTIONS ===
// === MATCH ACTIONS ===
ipcMain.handle("game-action-accept-match", async (event, matchData) => {
  console.log("[electron] 🎮 [IPC] game-action-accept-match (gRPC)", matchData);
  try {
    if (!GrpcManager.isConnected) throw new Error("Servidor gRPC não conectado");
    const summonerName = await resolveValidatedSummonerName(matchData?.summonerName);
    const response = await GrpcManager.acceptMatch(matchData.matchId, summonerName);
    return { success: response.success, accepted_count: response.accepted_count, total_players: response.total_players };
  } catch (error) {
    console.error("[electron] ❌ Erro ao aceitar partida (gRPC):", error);
    return { success: false, error: error.message };
  }
});

ipcMain.handle("game-action-decline-match", async (event, matchData) => {
  console.log("[electron] 🎮 [IPC] game-action-decline-match (gRPC)", matchData);
  try {
    if (!GrpcManager.isConnected) throw new Error("Servidor gRPC não conectado");
    const summonerName = await resolveValidatedSummonerName(matchData?.summonerName);
    const response = await GrpcManager.declineMatch(matchData.matchId, summonerName);
    return { success: response.success };
  } catch (error) {
    console.error("[electron] ❌ Erro ao recusar partida (gRPC):", error);
    return { success: false, error: error.message };
  }
});

ipcMain.handle("game-action-cancel-match", async (event, matchData) => {
  console.log("[electron] 🎮 [IPC] game-action-cancel-match (gRPC)", matchData);
  try {
    if (!GrpcManager.isConnected) throw new Error("Servidor gRPC não conectado");

    // Validar se matchData tem os campos necessários
    // match.proto CancelMatchRequest: match_id, reason
    const reason = matchData.reason || "Cancelado pelo usuário";

    const summonerName = await resolveValidatedSummonerName(matchData?.summonerName);
    const response = await GrpcManager.cancelMatch(matchData.matchId, summonerName, reason);
    return { success: response.success };
  } catch (error) {
    console.error("[electron] ❌ Erro ao cancelar partida (gRPC):", error);
    return { success: false, error: error.message };
  }
});

// === QUEUE ACTIONS ===
ipcMain.handle("game-action-join-queue", async (event, queueData) => {
  console.log("[electron] 🎮 [IPC] game-action-join-queue (gRPC)", queueData);
  try {
    // Mesmo que o Heartbeat falhe, tentar uso direto do gRPC.
    const summonerName = await resolveValidatedSummonerName(queueData?.summonerName);
    const response = await GrpcManager.joinQueue(
      summonerName,
      queueData.primaryLane,
      queueData.secondaryLane,
      queueData.region
    );
    return { success: response.success, message: response.message, position: response.position };
  } catch (error) {
    console.error("[electron] ❌ Erro ao entrar na fila (gRPC):", error);
    return { success: false, error: error.message || "Erro desconhecido ao entrar na fila" };
  }
});

ipcMain.handle("game-action-leave-queue", async (event, queueData) => {
  console.log("[electron] 🎮 [IPC] game-action-leave-queue (gRPC)", queueData);
  try {
    // Mesmo que o Heartbeat falhe, tentar uso direto do gRPC.
    const summonerName = await resolveValidatedSummonerName(queueData?.summonerName);
    const response = await GrpcManager.leaveQueue(summonerName);
    return { success: response.success, message: response.message };
  } catch (error) {
    console.error("[electron] ❌ Erro ao sair da fila (gRPC):", error);
    return { success: false, error: error.message || "Erro desconhecido ao sair da fila" };
  }
});

// === DRAFT ACTIONS ===
ipcMain.handle("game-action-pick-champion", async (event, pickData) => {
  console.log("[electron] 🎮 [IPC] game-action-pick-champion (gRPC)", pickData);
  try {
    if (!GrpcManager.isConnected) throw new Error("Servidor gRPC não conectado");
    const summonerName = await resolveValidatedSummonerName(
      pickData?.summonerName || pickData?.playerId
    );
    const response = await GrpcManager.pickChampion(
      summonerName,
      pickData.matchId,
      pickData.championId
    );
    return { success: response.success, message: response.message };
  } catch (error) {
    console.error("[electron] ❌ Erro ao escolher campeão (gRPC):", error);
    return { success: false, error: error.message };
  }
});

ipcMain.handle("game-action-ban-champion", async (event, banData) => {
  console.log("[electron] 🎮 [IPC] game-action-ban-champion (gRPC)", banData);
  try {
    if (!GrpcManager.isConnected) throw new Error("Servidor gRPC não conectado");
    const summonerName = await resolveValidatedSummonerName(
      banData?.summonerName || banData?.playerId
    );
    const response = await GrpcManager.banChampion(
      summonerName,
      banData.matchId,
      banData.championId
    );
    return { success: response.success, message: response.message };
  } catch (error) {
    console.error("[electron] ❌ Erro ao banir campeão (gRPC):", error);
    return { success: false, error: error.message };
  }
});

ipcMain.handle("game-action-confirm-draft", async (event, draftData) => {
  console.log("[electron] 🎮 [IPC] game-action-confirm-draft (gRPC)", draftData);
  try {
    if (!GrpcManager.isConnected) throw new Error("Servidor gRPC não conectado");
    const summonerName = await resolveValidatedSummonerName(
      draftData?.summonerName || draftData?.playerId
    );
    const response = await GrpcManager.confirmDraft(
      summonerName,
      draftData.matchId
    );
    return { success: response.success };
  } catch (error) {
    console.error("[electron] ❌ Erro ao confirmar draft (gRPC):", error);
    return { success: false, error: error.message };
  }
});

// === GAME IN PROGRESS ACTIONS ===
ipcMain.handle("game-action-vote-game-id", async (_event, voteData) => {
  console.log("[electron] [IPC] game-action-vote-game-id", voteData);
  try {
    const lcuGameId = Number(voteData?.lcuGameId ?? voteData?.gameId);
    if (!voteData?.matchId || !Number.isFinite(lcuGameId) || lcuGameId <= 0) {
      throw new Error("Parametros invalidos para votar na vinculacao da partida");
    }

    const summonerName = await resolveValidatedSummonerName(
      voteData?.summonerName || voteData?.playerId
    );
    return await postMatchVoteToBackend(
      voteData.matchId,
      summonerName,
      lcuGameId
    );
  } catch (error) {
    console.error("[electron] Erro ao votar gameId via backend:", error);
    return {
      success: false,
      error: error?.message || String(error),
    };
  }
});

ipcMain.handle("game-action-vote-winner", async (event, voteData) => {
  console.log("[electron] 🎮 [IPC] game-action-vote-winner (gRPC)", voteData);
  try {
    if (!GrpcManager.isConnected) throw new Error("Servidor gRPC não conectado");
    // Normaliza winner: "team1" -> "blue", "team2" -> "red"
    let winner = voteData.winner;
    if (winner === "team1") winner = "blue";
    if (winner === "team2") winner = "red";
    
    const summonerName = await resolveValidatedSummonerName(
      voteData?.summonerName || voteData?.playerId
    );
    const response = await GrpcManager.voteWinner(
      summonerName,
      voteData.matchId,
      winner
    );
    return { success: response.success };
  } catch (error) {
    console.error("[electron] ❌ Erro ao votar vencedor (gRPC):", error);
    return { success: false, error: error.message };
  }
});

ipcMain.handle("game-action-report-result", async (event, resultData) => {
  console.log("[electron] 🎮 [IPC] game-action-report-result (gRPC)", resultData);
  try {
    if (!GrpcManager.isConnected) throw new Error("Servidor gRPC não conectado");
    // Normaliza winner: "team1" -> "blue", "team2" -> "red"
    let winner = resultData.winner;
    if (winner === "team1") winner = "blue";
    if (winner === "team2") winner = "red";
    
    const summonerName = await resolveValidatedSummonerName(
      resultData?.summonerName || resultData?.playerId
    );
    const response = await GrpcManager.reportResult(
      summonerName,
      resultData.matchId,
      winner
    );
    return { success: response.success };
  } catch (error) {
    console.error("[electron] ❌ Erro ao reportar resultado (gRPC):", error);
    return { success: false, error: error.message };
  }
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

    // 2. Construir customSessionId por jogador + instalação + processo atual
    const fullName = `${summoner.gameName}#${summoner.tagLine}`;
    const customSessionId = buildCustomSessionId(fullName);
    if (!customSessionId) {
      safeLog("CustomSessionId indisponivel - identificacao abortada");
      return;
    }

    // ✅ NOVO: Verificar se já identificamos recentemente COM MESMA SESSION
    const now = Date.now();
    if (
      lastIdentifiedSession === customSessionId &&
      now - lastIdentificationTimestamp < IDENTIFICATION_COOLDOWN
    ) {
      safeLog(
        `⏭️ [Electron] Identificação ignorada - mesma sessão identificada há ${Math.round((now - lastIdentificationTimestamp) / 1000)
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
      "🔗 [Player-Sessions] [ELECTRON] Gateway Status:",
      GrpcManager.isConnected ? "gRPC CONECTADO" : "DESCONECTADO"
    );
    safeLog(
      "🔗 [Player-Sessions] ======================================================"
    );

    // 4. ✅ ENVIAR ao backend via gRPC (Fase 7)
    try {
      await GrpcManager.confirmIdentity(fullName, customSessionId);
      safeLog(
        `✅ [Electron] Identificação enviada via gRPC: ${fullName} → ${customSessionId}`
      );
      lastIdentifiedSession = customSessionId;
      lastIdentificationTimestamp = Date.now();
      lastKnownPuuid = summoner.puuid;
      lastKnownSummoner = fullName;
      lastKnownCustomSessionId = customSessionId;

      // 4b. ✅ Salvar dados de login (ranked/MMR) no banco via HTTP
      try {
        const soloQueue = ranked?.queueMap?.RANKED_SOLO_5x5;
        const loginPayload = {
          summoner_name: fullName,
          puuid: summoner.puuid || null,
          summoner_id: summoner.summonerId ? String(summoner.summonerId) : null,
          profile_icon_id: summoner.profileIconId || null,
          summoner_level: summoner.summonerLevel || null,
          tier: soloQueue?.tier || null,
          division: soloQueue?.division || null,
          lp: soloQueue?.leaguePoints ?? null,
          region: "br1",
        };
        const backendUrl = currentBackendBaseUrl || "http://204.216.170.224";
        const res = await fetch(`${backendUrl}/api/player/save-on-login`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(loginPayload),
        });
        const result = await res.json().catch(() => ({}));
        safeLog(
          `✅ [Electron] save-on-login: ${fullName} → current_mmr=${result.current_mmr}`,
          result.success
        );
      } catch (httpErr) {
        safeLog("⚠️ [Electron] save-on-login falhou (não crítico):", httpErr.message);
      }
      ensureGatewayStream(fullName, customSessionId);
      setTimeout(() => {
        requestActiveSessionsList();
        enableUnifiedLogs();
      }, 2000);
    } catch (err) {
      safeLog("❌ [Electron] Erro ao identificar via gRPC:", err);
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
        if (!newCustomSessionId) {
          safeLog("CustomSessionId indisponivel apos troca de summoner");
          return;
        }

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

// ✅ Fase 7: Solicitar lista de sessões ativas via gRPC
function requestActiveSessionsList() {
  if (!GrpcManager.isConnected) {
    safeLog("❌ [Electron] gRPC não conectado para solicitar sessões ativas");
    return;
  }
  GrpcManager.getActiveSessions()
    .then((res) => {
      safeLog("📋 [Electron] Sessões ativas recebidas via gRPC:", res.total_count);
      if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.webContents.send("active_sessions_list", {
          sessions: res.sessions || [],
          totalSessions: res.total_count || 0,
          identifiedSessions: res.total_count || 0,
          localSessions: res.total_count || 0,
        });
      }
    })
    .catch((err) => safeLog("❌ [Electron] Erro ao obter sessões ativas:", err));
}

// ✅ Fase 7: Logs unificados (opcional; sem endpoint gRPC dedicado)
function enableUnifiedLogs() {
  unifiedLogsEnabled = true;
  safeLog("📋 [Player-Sessions] [UNIFIED-LOGS] Modo gRPC-only - logs locais habilitados.");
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

// IPC handler so preload/renderer can send a richer identify payload (Fase 7: gRPC)
ipcMain.handle("lcu:identify", async (_evt, payload) => {
  try {
    lastRendererIdentify = payload;
    if (GrpcManager.isConnected && payload?.playerData?.displayName) {
      const summonerName = await resolveValidatedSummonerName(
        payload?.playerData?.displayName
      );
      const token = payload.customSessionId || buildCustomSessionId(summonerName);
      if (!token) {
        return { success: false, error: "customSessionId required" };
      }
      await GrpcManager.confirmIdentity(summonerName, token);
      ensureGatewayStream(summonerName, token);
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
      .map((f) => f.replaceAll(".json", "").replaceAll("_", " ")); // Reverter sanitização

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
          if (lastLoggedLockfilePath !== p) {
            safeLog("✅ [Electron] Lockfile encontrado em:", p);
            lastLoggedLockfilePath = p;
          }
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
  lastLoggedLockfilePath = null;
  if (Date.now() - lastMissingLockfileLogAt > 30000) {
    lastMissingLockfileLogAt = Date.now();
    safeLog(
      "⚠️ [Electron] Nenhum lockfile encontrado nos candidatos:",
      lockfileCandidates
    );
  }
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
