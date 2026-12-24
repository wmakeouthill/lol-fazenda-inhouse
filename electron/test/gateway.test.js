// Executa as funções REAIS de main.js com o LCU falso. Rodar: npm test
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const lerFonte = (arquivo) =>
  fs.readFileSync(path.join(__dirname, "..", arquivo), "utf8").replaceAll("\r\n", "\n");

const main = lerFonte("main.js");
const funcoes = main.match(/^(async )?function \w+\([\s\S]*?^}/gm).join("\n");
const bloco = (inicio, fim) => {
  const de = main.indexOf(inicio);
  return main.slice(de, main.indexOf(fim, de) + fim.length).replace(/^const /, "var ");
};

function carregar({ lcu, grpc = {} } = {}) {
  const tela = [];
  const aberturas = [];
  const esperas = [];
  const GrpcManager = {
    isConnected: true,
    stream: {},
    streamState: { summonerName: "Eu#BR1", customSessionId: "player_eu_br1__install_a__session_1" },
    startStream(summonerName, customSessionId, onData) {
      this.streamState = { summonerName, customSessionId, onData };
      this.stream = {};
      aberturas.push([summonerName, customSessionId]);
    },
    ...grpc,
  };
  const contexto = vm.createContext({
    console: { log() {}, warn() {}, error() {} },
    GrpcManager,
    mainWindow: {
      isDestroyed: () => false,
      webContents: { send: (canal, dados) => tela.push({ canal, dados }) },
    },
    setTimeout: (fn, ms) => esperas.push({ fn, ms }),
    clearTimeout() {},
    pendingCriticalRendererEvents: new Map(),
    WebSocket: { OPEN: 1 },
    wsClient: null,
  });
  const stubs = {
    safeLog() {},
    logInternalError() {},
    performLcuRequest: lcu ?? (() => Promise.reject(new Error("LCU fora"))),
  };
  vm.runInContext(
    [
      "var gatewayEventChain = Promise.resolve(); var streamStartTimer = null;",
      funcoes,
      bloco("const GRPC_EVENT_MAPPING", "\n};"),
      bloco("const CRITICAL_RENDERER_ACK_BY_CHANNEL", "\n};"),
    ].join("\n"),
    contexto
  );
  Object.assign(contexto, stubs);
  vm.runInContext(bloco("const WEB_SOCKET_HANDLERS", "\n]);"), contexto);
  return { contexto, GrpcManager, tela, aberturas, esperas };
}

const equipes = {
  blue: { players: [{ summonerName: "Eu#BR1" }] },
  red: { players: [{ summonerName: "Outro#BR1" }] },
};
const destinatarios = ["Eu#BR1", "Outro#BR1"];
const evento = (event_type, payload) => ({
  event_type,
  payload_json: JSON.stringify({ matchId: 1, ...payload }),
});
const partida = [
  evento("draft.draft_started", { version: 1, teams: equipes, recipients: destinatarios }),
  ...[2, 3, 4, 5].map((version) =>
    evento("draft.draft_action", { version, teams: equipes, recipients: destinatarios })
  ),
  evento("draft.timer", { version: 5, timeRemaining: 9, recipients: destinatarios }),
  evento("draft.draft_completed", { version: 6, teams: equipes, recipients: destinatarios }),
  evento("draft.confirmation_update", { version: 7, recipients: destinatarios }),
  // o servidor manda os times dentro de `session`, não na raiz
  evento("draft.confirmed", { version: 8, session: { teams: equipes }, recipients: destinatarios }),
  evento("match.cancelled", { version: 9, recipients: destinatarios }),
];

async function entregar({ contexto, tela }) {
  for (const um of partida) contexto.dispatchGrpcGatewayEvent(um);
  const fim = Date.now() + 3000;
  while (tela.length < partida.length && Date.now() < fim) {
    await new Promise((resolver) => setImmediate(resolver));
  }
  return tela.map((item) => item.dados.version ?? item.dados.data?.version);
}

const emOrdem = [1, 2, 3, 4, 5, 5, 6, 7, 8, 9];

test("LCU fora do ar: todos os eventos chegam à tela, na ordem", async () => {
  assert.deepStrictEqual(await entregar(carregar()), emOrdem);
});

test("LCU lento e irregular não embaralha os eventos", async () => {
  const lcu = () =>
    new Promise((resolver) =>
      globalThis.setTimeout(() => resolver({ gameName: "Eu", tagLine: "BR1" }), Math.random() * 60)
    );
  // sem canal identificado, o nome ainda vem do LCU: a ordem tem de valer mesmo assim
  const app = carregar({ lcu, grpc: { streamState: null } });
  assert.deepStrictEqual(await entregar(app), emOrdem);
});

test("LoL demorando a subir: o canal é tentado de novo", async () => {
  let pronto = false;
  const lcu = () =>
    pronto
      ? Promise.resolve({ gameName: "Eu", tagLine: "BR1" })
      : Promise.reject(new Error("LoL fechado"));
  const app = carregar({ lcu, grpc: { stream: null, streamState: null } });
  app.contexto.buildCustomSessionId = () => "player_eu_br1__install_a__session_1";

  app.contexto.startGrpcStreamWhenReady("http://servidor");
  await new Promise((resolver) => setImmediate(resolver));
  assert.strictEqual(app.aberturas.length, 0);
  assert.strictEqual(app.esperas.length, 1, "desistiu em vez de tentar de novo");

  pronto = true;
  app.esperas.pop().fn();
  await new Promise((resolver) => setImmediate(resolver));
  assert.deepStrictEqual(app.aberturas, [["Eu#BR1", "player_eu_br1__install_a__session_1"]]);
});

test("trocar de conta reabre o canal; a mesma sessão não reabre", () => {
  const app = carregar();
  app.contexto.ensureGatewayStream("Eu#BR1", "player_eu_br1__install_a__session_1");
  assert.strictEqual(app.aberturas.length, 0);
  app.contexto.ensureGatewayStream("Smurf#BR1", "player_smurf_br1__install_a__session_1");
  assert.deepStrictEqual(app.aberturas, [["Smurf#BR1", "player_smurf_br1__install_a__session_1"]]);
});

test("todo canal de eventos passa por ensureGatewayStream", () => {
  const diretas = main
    .replace(/^async function connectWebSocketGateway[\s\S]*?^}/m, "") // código sem chamador
    .match(/GrpcManager\.startStream\(/g);
  assert.strictEqual(diretas?.length, 1);
});

test("troca de conta durante a reconexão abre o canal da conta nova", async () => {
  const modulo = { exports: {} };
  vm.runInNewContext(lerFonte("src/grpc/grpc_manager.js"), {
    module: modulo,
    __dirname: path.join(__dirname, "..", "src", "grpc"),
    console: { log() {}, warn() {}, error() {} },
    require: (nome) => (nome === "path" ? path : {}),
    setTimeout: () => 1,
    clearTimeout() {},
  });
  const manager = modulo.exports;
  const abertas = [];
  Object.assign(manager, {
    client: {},
    isConnected: true,
    openStream: (summonerName) => abertas.push(summonerName),
    streamState: { summonerName: "Eu#BR1", customSessionId: "a" },
    confirmIdentity: async (summonerName) => {
      if (summonerName === "Eu#BR1") {
        manager.streamState = { summonerName: "Smurf#BR1", customSessionId: "b" };
      }
    },
  });
  await manager.restoreStream();
  await manager.restoreStream();
  assert.deepStrictEqual(abertas, ["Smurf#BR1"]);
});

test("um tratamento preso no LoL não segura os eventos seguintes", async () => {
  let chamadas = 0;
  const lcu = () =>
    chamadas++ === 0 ? new Promise(() => {}) : Promise.resolve({ gameName: "Eu", tagLine: "BR1" });
  const app = carregar({ lcu, grpc: { streamState: null } });
  app.contexto.setTimeout = (fn) => globalThis.setTimeout(fn, 10);
  assert.deepStrictEqual(await entregar(app), emOrdem.slice(1));
});
