// O app de d4603a0 (main.js e preload.js tirados do git), sem Electron, sem LoL e sem rede.
// Usado pelo E367 (tests/integration/test_dez_clientes.py): node app_antigo.js <eventos|historico> <entrada.json>
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const fonte = (arquivo) =>
  execFileSync("git", ["show", `d4603a0:electron/${arquivo}`], {
    cwd: path.join(__dirname, ".."),
    encoding: "utf8",
    maxBuffer: 1 << 25,
  }).replaceAll("\r\n", "\n");

const mudo = { log() {}, warn() {}, error() {}, info() {}, debug() {} };

/** O `window.electronAPI` do app antigo, falando com um LoL de mentira (nunca o lockfile nem a rede). */
function preloadAntigo(respostas = {}) {
  let api;
  const canais = {};
  let registrando = "";
  const ipcRenderer = {
    on: (canal) => (canais[registrando] = canal),
    invoke: async () => ({}),
    sendSync: () => ({}),
    send() {},
  };
  const lockfileFalso = "LeagueClient:1:1:senha-inventada:http";
  const falsos = {
    electron: { contextBridge: { exposeInMainWorld: (_nome, exposto) => (api = exposto) }, ipcRenderer },
    fs: { existsSync: (p) => String(p).includes("lockfile"), readFileSync: () => lockfileFalso },
    "node:fs": null,
    http: lolFalso(respostas),
    https: lolFalso(respostas),
    path,
    url: require("node:url"),
  };
  falsos["node:fs"] = falsos.fs;
  const pedir = (nome) => {
    if (falsos[nome] || falsos[nome.replace(/^node:/, "")]) return falsos[nome] ?? falsos[nome.slice(5)];
    throw new Error(`o preload antigo pediu "${nome}"`);
  };
  vm.runInNewContext(fonte("preload.js"), {
    require: pedir,
    console: mudo,
    process: { env: { BACKEND_URL: "http://127.0.0.1:9" }, versions: {}, platform: "win32" },
    Buffer,
    URL,
    setTimeout: () => 0,
    setInterval: () => 0,
    fetch: async () => {
      throw new Error("sem rede no teste");
    },
    window: {},
    __dirname,
  });
  for (const nome of Object.keys(api)) {
    if (!/^on[A-Z]/.test(nome)) continue;
    registrando = nome;
    api[nome](() => {});
  }
  return { api, canais };
}

function lolFalso(respostas) {
  return {
    Agent: class {},
    request(url, _opcoes, tratar) {
      const caminho = new URL(url).pathname;
      const pedido = {
        on: () => pedido,
        write() {},
        setTimeout() {},
        end() {
          const corpo = respostas[caminho];
          const ouvintes = {};
          const resposta = {
            statusCode: corpo === undefined ? 404 : 200,
            headers: { "content-type": "application/json" },
            setEncoding() {},
            on: (tipo, fn) => ((ouvintes[tipo] = fn), resposta),
          };
          tratar(resposta);
          ouvintes.data?.(JSON.stringify(corpo ?? {}));
          ouvintes.end?.();
        },
      };
      return pedido;
    },
  };
}

/** Passa os eventos do servidor pelas funções de main.js e diz em que canal cada um chegou à tela. */
async function eventos({ nome, eventos: recebidos }) {
  const main = fonte("main.js");
  const funcoes = main.match(/^(async )?function \w+\([\s\S]*?^}/gm).join("\n");
  const bloco = (inicio, fim) => {
    const de = main.indexOf(inicio);
    if (de < 0) throw new Error(`main.js antigo sem "${inicio}"`);
    return main.slice(de, main.indexOf(fim, de) + fim.length).replace(/^const /, "var ");
  };
  const falhas = [];
  let tela = [];
  const contexto = vm.createContext({
    console: mudo,
    GrpcManager: {
      isConnected: true,
      stream: {},
      streamState: { summonerName: nome, customSessionId: "s" }, // o app sabe de quem é o canal
      startStream() {},
      confirmIdentity: async () => {},
    },
    mainWindow: {
      isDestroyed: () => false,
      webContents: { send: (canal, dados) => tela.push({ canal, dados }) },
    },
    setTimeout: () => 0,
    clearTimeout() {},
    pendingCriticalRendererEvents: new Map(),
    WebSocket: { OPEN: 1 },
    fetch: async () => ({ ok: true, json: async () => ({}) }),
    wsClient: null,
  });
  const inalterados = ["lastIdentifiedSession", "lastKnownPuuid", "lastKnownSummoner", "lastKnownCustomSessionId", "currentSummonerInfo"];
  vm.runInContext(
    [
      `var ${inalterados.join(" = null, ")} = null, gatewayEventChain = Promise.resolve();`,
      "var lastIdentificationTimestamp = 0, IDENTIFICATION_COOLDOWN = 5000, currentBackendBaseUrl = 'http://falso';",
      funcoes,
      bloco("const GRPC_EVENT_MAPPING", "\n};"),
      bloco("const CRITICAL_RENDERER_ACK_BY_CHANNEL", "\n};"),
    ].join("\n"),
    contexto
  );
  Object.assign(contexto, {
    safeLog: (...partes) => String(partes[0]).includes("Falha") && falhas.push(partes.map(String).join(" ")),
    logInternalError() {},
    performLcuRequest: () => Promise.reject(new Error("LoL fora")),
    readLockfileInfo: () => null,
  });
  vm.runInContext(bloco("const WEB_SOCKET_HANDLERS", "\n]);"), contexto);

  const entregues = [];
  for (const evento of recebidos) {
    tela = [];
    await contexto.dispatchGrpcGatewayEvent(evento);
    const placar = tela.find((item) => item.canal === "match-vote-progress"); // P24h, V15
    entregues.push({ tipo: evento.event_type, canais: tela.map((item) => item.canal), dados: placar?.dados });
  }
  return { entregues, falhas };
}

async function principal([modo, arquivo]) {
  const entrada = JSON.parse(fs.readFileSync(arquivo, "utf8"));
  if (modo === "eventos") return { ...(await eventos(entrada)), ouvidos: preloadAntigo().canais };
  const { api } = preloadAntigo(entrada.lol);
  const historico = await api.lcu.getMatchHistory();
  const jogo = await api.lcu.request(`/lol-match-history/v1/games/${entrada.jogo}`, "GET");
  return { historico, jogo };
}

principal(process.argv.slice(2)).then(
  (saida) => process.stdout.write(JSON.stringify(saida)),
  (erro) => {
    process.stderr.write(String(erro.stack || erro));
    process.exit(1);
  }
);
