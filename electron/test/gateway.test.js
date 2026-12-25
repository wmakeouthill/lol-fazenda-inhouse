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
    confirmIdentity: async () => {},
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
    fetch: async () => ({ json: async () => ({}) }),
    wsClient: null,
  });
  const stubs = {
    safeLog() {},
    logInternalError() {},
    performLcuRequest: lcu ?? (() => Promise.reject(new Error("LCU fora"))),
    readLockfileInfo: () => null, // a leitura do elo tem o seu teste (elo.test.js)
  };
  vm.runInContext(
    [
      "var gatewayEventChain = Promise.resolve(); var streamStartTimer = null;",
      "var lastIdentifiedSession = null, lastIdentificationTimestamp = 0, IDENTIFICATION_COOLDOWN = 30000;",
      "var eloDaConta = null, lendoElo = false, entradaPedida = null, currentBackendBaseUrl = 'http://falso';",
      bloco("const SEM_CONTA", "\n});"),
      "var contaAtual = SEM_CONTA;",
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
  await assentar();
  assert.deepStrictEqual(app.aberturas, [["Eu#BR1", "player_eu_br1__install_a__session_1"]]);
});

const assentar = async () => {
  for (let i = 0; i < 30; i++) await new Promise((resolver) => setImmediate(resolver));
};

const contasNaTela = (app) =>
  app.tela
    .filter((i) => i.canal === "lol-account-changed" && i.dados.situacao !== "confirmando")
    .map((i) => [i.dados.situacao, i.dados.recusada ?? i.dados.summonerName]);

function comLol(grpc = {}) {
  const lol = { conta: null };
  const confirmados = [];
  const app = carregar({
    lcu: async (_metodo, url) => {
      if (!lol.conta) throw new Error("LoL ainda na tela de login");
      return url.includes("current-summoner") ? { gameName: lol.conta, tagLine: "BR1" } : {};
    },
    grpc: {
      stream: null,
      streamState: null,
      confirmIdentity: async (nome) => confirmados.push(nome),
      ...grpc,
    },
  });
  app.contexto.buildCustomSessionId = (nome) => `player_${nome}__inst__proc`;
  const passo = async () => {
    app.esperas.splice(0).forEach((espera) => espera.fn());
    await assentar();
  };
  const ligar = async () => {
    app.contexto.startGrpcStreamWhenReady("http://servidor");
    await assentar();
  };
  return { ...app, lol, confirmados, passo, ligar };
}

test("E68: a identidade é tentada até dar certo, e só uma vez depois disso", async () => {
  const app = comLol();
  await app.ligar();
  await app.passo();
  assert.deepStrictEqual(app.confirmados, []);
  app.lol.conta = "Eu";
  await app.passo();
  await app.passo();
  assert.deepStrictEqual(app.confirmados, ["Eu#BR1"]);
  assert.strictEqual(app.contexto.contextoDaSessao().customSessionId, "player_Eu#BR1__inst__proc");
});

test("E69: trocar de conta leva canal, contexto e tela para a nova", async () => {
  const app = comLol();
  app.contexto.fetch = () => new Promise(() => {}); // save-on-login preso
  app.lol.conta = "Antiga";
  await app.ligar();
  app.lol.conta = null; // saiu da conta: o cliente reinicia
  await app.passo();
  assert.strictEqual(await app.contexto.getCurrentSummonerFromLCU(), "Antiga#BR1");
  app.lol.conta = "Nova";
  await app.passo();
  assert.deepStrictEqual(app.aberturas.map(([nome]) => nome), ["Antiga#BR1", "Nova#BR1"]);
  assert.strictEqual(app.contexto.contextoDaSessao().summonerName, "Nova#BR1");
  assert.deepStrictEqual(contasNaTela(app), [["aceita", "Antiga#BR1"], ["aceita", "Nova#BR1"]]);
});

test("E83: conta aberta em outro PC avisa uma vez e espera antes de insistir", async () => {
  let tentativas = 0;
  const app = comLol({
    confirmIdentity: async () => {
      tentativas++;
      throw Object.assign(new Error("7 PERMISSION_DENIED"), { code: 7 });
    },
  });
  app.lol.conta = "Eu";
  await app.ligar();
  await app.passo();
  await app.passo();
  assert.strictEqual(tentativas, 1);
  assert.strictEqual(app.aberturas.length, 0);
  assert.deepStrictEqual(contasNaTela(app), [["recusada", "Eu#BR1"]]);
});

class Metadados extends Map {
  add(chave, valor) {
    this.set(chave, valor);
  }
}

function carregarCanal(timers = []) {
  const modulo = { exports: {} };
  vm.runInNewContext(lerFonte("src/grpc/grpc_manager.js"), {
    module: modulo,
    __dirname: path.join(__dirname, "..", "src", "grpc"),
    console: { log() {}, warn() {}, error() {} },
    require: (nome) =>
      nome === "path" ? path : { connectivityState: { READY: "pronto" }, Metadata: Metadados },
    setTimeout: (fn, ms) => timers.push({ fn, ms }),
    clearTimeout() {},
    setInterval: (fn) => timers.push({ fn, intervalo: true }),
    clearInterval() {},
  });
  return modulo.exports;
}

test("E76: sinal de vida falhou: o canal velho é fechado e outro é aberto na volta", async () => {
  const timers = [];
  const manager = carregarCanal(timers);
  let falha = null;
  let fechado = 0;
  let reabertos = 0;
  let canalVoltou = null;
  Object.assign(manager, {
    client: {
      Heartbeat: (_pedido, ...resto) => resto.at(-1)(falha, { server_timestamp_ms: 0 }),
      getChannel: () => ({ getConnectivityState: () => "caido" }),
      waitForReady: (_prazo, avisar) => (canalVoltou = avisar),
    },
    isConnected: true,
    stream: { cancel: () => fechado++ },
    streamState: { summonerName: "Eu#BR1", customSessionId: "a" },
    restoreStream: async () => reabertos++,
  });
  manager.startHeartbeatLoop();
  const bater = timers.find((t) => t.intervalo).fn;
  falha = new Error("rede caiu");
  bater();
  assert.strictEqual(fechado, 1);
  assert.strictEqual(manager.stream, null);
  falha = null;
  canalVoltou(); // E141: sem esperar a próxima batida
  assert.strictEqual(reabertos, 1);
  bater();
  assert.strictEqual(reabertos, 1);
});

test("E83: canal recusado por outra instalação não insiste a cada segundo e meio", async () => {
  const timers = [];
  const manager = carregarCanal(timers);
  const avisos = [];
  Object.assign(manager, {
    client: {},
    isConnected: true,
    streamState: { summonerName: "Eu#BR1", customSessionId: "a" },
    onIdentity: (nome, _sessao, erro) => avisos.push([nome, erro?.code]),
    confirmIdentity: async () => {
      throw Object.assign(new Error("recusado"), { code: 7 });
    },
  });
  await manager.restoreStream();
  assert.deepStrictEqual(avisos, [["Eu#BR1", 7]]);
  // E292: nem volta a tentar; quem pede de novo é o ciclo que confere o LoL, a cada 30 s
  assert.deepStrictEqual(timers, []);
  assert.strictEqual(manager.streamState, null);
});

test("E75: a segunda abertura do app foca a primeira e sai", () => {
  const app = carregar();
  const chamadas = [];
  let aoAbrirDeNovo = null;
  const falso = (conseguiu) => ({
    requestSingleInstanceLock: () => conseguiu,
    quit: () => chamadas.push("quit"),
    on: (evento, fn) => evento === "second-instance" && (aoAbrirDeNovo = fn),
  });
  app.contexto.mainWindow = {
    isDestroyed: () => false,
    isMinimized: () => true,
    restore: () => chamadas.push("restore"),
    focus: () => chamadas.push("focus"),
  };
  assert.strictEqual(app.contexto.claimSingleInstance(falso(false)), false);
  assert.strictEqual(app.contexto.claimSingleInstance(falso(true)), true);
  aoAbrirDeNovo();
  assert.deepStrictEqual(chamadas, ["quit", "restore", "focus"]);
  assert.match(main, /if \(!claimSingleInstance\(app\)\) return;/);
});

const noPrazo = (pedido) =>
  Promise.race([
    pedido,
    new Promise((_, rejeitar) => setTimeout(() => rejeitar(new Error("ficou sem resposta")), 200)),
  ]);

function pedidoMudo() {
  const req = {
    erro: null,
    on: (_evento, fn) => (req.erro = fn),
    setTimeout: (ms, fn) => globalThis.setTimeout(fn, 5, (req.prazo = ms)),
    destroy: (erro) => req.erro(erro),
    write() {},
    end() {},
  };
  return req;
}

test("E68: pedido ao LoL que nunca responde desiste no prazo", async () => {
  const req = pedidoMudo();
  const contexto = vm.createContext({
    readLockfileInfo: () => ({ protocol: "https", host: "127.0.0.1", port: 1, password: "x" }),
    Lol: require("../src/lol"),
    https: { request: () => req },
    http: {},
    URL,
    Buffer,
    safeLog() {},
  });
  vm.runInContext(main.match(/^function performLcuRequest[\s\S]*?^}/m)[0], contexto);
  await assert.rejects(noPrazo(contexto.performLcuRequest("GET", "/x")), /LCU/);
  assert.strictEqual(req.prazo, 5000);
});

test("E68: o mesmo prazo vale para o pedido ao LoL feito pela ponte da tela", async () => {
  const req = pedidoMudo();
  const principal = vm.createContext({
    readLockfileInfo: () => ({ protocol: "https", host: "127.0.0.1", port: 1, password: "x" }),
    Lol: require("../src/lol"),
    https: { request: () => req },
    http: {},
    URL,
    Buffer,
    safeLog() {},
  });
  for (const nome of ["performLcuRequest", "pedidoDaTela"]) {
    vm.runInContext(main.match(new RegExp(`^(async )?function ${nome}[\\s\\S]*?^}`, "m"))[0], principal);
  }
  let exposto = null;
  const falsos = {
    electron: {
      contextBridge: { exposeInMainWorld: (_nome, api) => (exposto = api) },
      // o preload só repassa: quem fala com o LoL é o processo principal (E209)
      ipcRenderer: { on() {}, invoke: (_canal, ...args) => principal.pedidoDaTela(...args), send() {}, sendSync() {} },
    },
  };
  vm.runInNewContext(lerFonte("preload.js"), {
    require: (nome) => falsos[nome] ?? {},
    process: { env: {}, versions: {} },
    console: { log() {}, warn() {}, error() {} },
  });
  await assert.rejects(noPrazo(exposto.lcu.getGameflowPhase()), /LCU/);
  assert.strictEqual(req.prazo, 5000);
});

test("E123: nomes fora do alfabeto latino viram sessões diferentes e só com ASCII", () => {
  const { normalizeIdentityComponent: n } = carregar().contexto;
  assert.strictEqual(n("Fulano de Tal#BR1"), "fulano_de_tal_br1");
  const nomes = ["Łukasz#BR1", "Ľukasz#BR1", "이순신#KR1", "김유신#KR1", "😀#BR1", "🎮#BR1", "João#BR1"];
  const sessoes = nomes.map(n);
  assert.strictEqual(new Set(sessoes).size, nomes.length, sessoes.join(" "));
  for (const sessao of sessoes) assert.match(sessao, /^[a-z0-9_-]+$/);
  assert.strictEqual(n("Łukasz#BR1"), n("łukasz#br1"));
});

test("E123: nome que não cabe no cabeçalho vai codificado", () => {
  const { encodeNameHeader } = carregar().contexto;
  assert.strictEqual(encodeNameHeader("João 100%#BR1"), "João 100%#BR1");
  assert.strictEqual(encodeNameHeader("Łukasz#BR1"), `utf-8''${encodeURIComponent("Łukasz#BR1")}`);
  assert.doesNotMatch(main, /"X-Summoner-Name": (?!encodeNameHeader)/);
});

test("E71: a recusa do servidor chega à tela como o servidor escreveu", () => {
  const { actionErrorMessage } = carregar().contexto;
  const erro = (code, details) => Object.assign(new Error(`${code} X: ${details}`), { code, details });
  assert.strictEqual(actionErrorMessage(erro(9, "Agora é a vez de banir.")), "Agora é a vez de banir.");
  for (const code of [1, 4, 14]) {
    assert.strictEqual(actionErrorMessage(erro(code, "boom")), "Sem conexão com o servidor. Tente de novo.");
  }
  assert.strictEqual(actionErrorMessage(erro(13, "RST_STREAM")), "Erro interno no servidor. Tente de novo.");
  const handlers = main.slice(main.indexOf('ipcMain.handle("game-action-accept-match"'), main.indexOf("// === SPECTATOR ACTIONS"));
  assert.doesNotMatch(handlers, /error: error\.message/);
});

test("trocar de conta reabre o canal; a mesma sessão não reabre", () => {
  const app = carregar();
  app.contexto.ensureGatewayStream("Eu#BR1", "player_eu_br1__install_a__session_1");
  assert.strictEqual(app.aberturas.length, 0);
  app.contexto.ensureGatewayStream("Smurf#BR1", "player_smurf_br1__install_a__session_1");
  assert.deepStrictEqual(app.aberturas, [["Smurf#BR1", "player_smurf_br1__install_a__session_1"]]);
});

test("todo canal de eventos passa por ensureGatewayStream", () => {
  const diretas = main.match(/GrpcManager\.startStream\(/g);
  assert.strictEqual(diretas?.length, 1);
});

test("troca de conta durante a reconexão abre o canal da conta nova", async () => {
  const modulo = { exports: {} };
  vm.runInNewContext(lerFonte("src/grpc/grpc_manager.js"), {
    module: modulo,
    __dirname: path.join(__dirname, "..", "src", "grpc"),
    console: { log() {}, warn() {}, error() {} },
    require: (nome) => (nome === "path" ? path : { connectivityState: { READY: "pronto" } }),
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

test("E138/E147: LoL mudou para conta aberta em outro PC: a anterior sai do app e a tela segue o LoL", async () => {
  let parou = 0;
  const app = comLol({
    confirmIdentity: async (nome) => {
      if (nome === "Ocupada#BR1") throw Object.assign(new Error("7 PERMISSION_DENIED"), { code: 7 });
    },
    stopStream() {
      parou += 1;
      this.streamState = null;
      this.stream = null;
    },
  });
  app.lol.conta = "Antiga";
  await app.ligar();
  app.lol.conta = "Ocupada";
  await app.passo();
  await app.passo();

  assert.strictEqual(parou, 1);
  // valores criados dentro do vm: comparar campo a campo
  const sessao = app.contexto.contextoDaSessao();
  assert.strictEqual(sessao.customSessionId, null);
  assert.strictEqual(sessao.summonerName, null);
  assert.strictEqual(sessao.recusada, "Ocupada#BR1");
  assert.deepStrictEqual(contasNaTela(app), [["aceita", "Antiga#BR1"], ["recusada", "Ocupada#BR1"]]);

  app.lol.conta = "Antiga";
  await app.passo();
  assert.strictEqual(app.contexto.contextoDaSessao().recusada, null);
  assert.strictEqual(app.contexto.contextoDaSessao().summonerName, "Antiga#BR1");
});

test("E143: nome com acento decomposto no LoL é o mesmo do servidor", async () => {
  const lcu = () => Promise.resolve({ gameName: "Joa\u0303o", tagLine: "BR1" });
  const app = carregar({ lcu, grpc: { streamState: null } });
  const servidor = "Jo\u00e3o#BR1";
  await app.contexto.handleAcceptanceProgressEvent({ matchId: 1, targetSummoner: servidor });
  await app.contexto.handleAcceptanceTimerEvent({ matchId: 1, targetSummoner: servidor, secondsLeft: 9 });
  await app.contexto.handleDraftUpdateEvent({ matchId: 1, data: { allowedSummoners: [servidor] }, allowedSummoners: [servidor] });
  await app.contexto.handleMatchCancelledEvent({ matchId: 1, targetSummoner: servidor });

  assert.deepStrictEqual(
    app.tela.map((i) => i.canal),
    ["acceptance-progress", "acceptance-timer", "draft-update", "match-cancelled"]
  );
  assert.ok(await app.contexto.isDraftForThisPlayer({ team1: [{ summonerName: servidor }] }, "Joa\u0303o#BR1"));
});

// relógio do app controlado pelo teste, para a espera depois de uma recusa
function comRelogio(app) {
  const relogio = { agora: 0 };
  app.contexto.Date = class extends Date { static now() { return relogio.agora; } };
  return relogio;
}

test("E263: recusada ao religar o canal; o outro PC fecha e a fila volta sem reiniciar", async () => {
  let outroPc = false;
  const app = comLol({
    confirmIdentity: async () => {
      if (outroPc) throw Object.assign(new Error("7 PERMISSION_DENIED"), { code: 7 });
    },
    stopStream() {
      this.streamState = null;
      this.stream = null;
    },
  });
  const relogio = comRelogio(app);
  app.lol.conta = "Ana";
  await app.ligar();

  outroPc = true;
  const { customSessionId } = app.contexto.contextoDaSessao();
  // o que o canal chama ao religar (main.js liga GrpcManager.onIdentity a esta função)
  app.contexto.anotarConfirmacao("Ana#BR1", customSessionId, Object.assign(new Error("7"), { code: 7 }));
  assert.strictEqual(app.contexto.contextoDaSessao().recusada, "Ana#BR1");
  assert.strictEqual(app.contexto.contextoDaSessao().customSessionId, null);

  outroPc = false;
  relogio.agora = 31000;
  await app.passo();

  const sessao = app.contexto.contextoDaSessao();
  assert.deepStrictEqual([sessao.situacao, sessao.recusada, sessao.summonerName], ["aceita", null, "Ana#BR1"]);
});

test("E263/E264: recusada no começo espera para insistir; com o LoL fechado a recusa some", async () => {
  let tentativas = 0;
  const app = comLol({
    confirmIdentity: async () => {
      tentativas++;
      throw Object.assign(new Error("7 PERMISSION_DENIED"), { code: 7 });
    },
  });
  const relogio = comRelogio(app);
  app.lol.conta = "Ana";
  await app.ligar();
  await app.passo();
  // a tela que abre ou recarrega lê o estado inteiro
  assert.deepStrictEqual(
    { ...app.contexto.contextoDaSessao() },
    { situacao: "recusada", summonerName: null, customSessionId: null, recusada: "Ana#BR1" }
  );
  relogio.agora = 31000;
  await app.passo();
  assert.strictEqual(tentativas, 2);
  assert.deepStrictEqual(contasNaTela(app), [["recusada", "Ana#BR1"]], "a insistência não pisca a tela");

  app.lol.conta = null;
  await app.passo();
  assert.deepStrictEqual([app.contexto.contextoDaSessao().situacao, app.contexto.contextoDaSessao().recusada], ["sem-lol", null]);
});

test("E265: parar o canal durante a confirmação só a descarta", async () => {
  for (const falha of [null, new Error("caiu"), Object.assign(new Error("recusado"), { code: 7 })]) {
    const timers = [];
    const manager = carregarCanal(timers);
    const avisos = [];
    let soltar;
    Object.assign(manager, {
      client: {},
      isConnected: true,
      streamState: { summonerName: "Ana#BR1", customSessionId: "a" },
      onIdentity: (...partes) => avisos.push(partes),
      confirmIdentity: () => new Promise((ok, nao) => (soltar = falha ? () => nao(falha) : ok)),
    });
    const emVoo = manager.restoreStream();
    manager.stopStream();
    soltar();
    await emVoo;

    assert.strictEqual(manager.isRestoringStream, false, String(falha));
    assert.deepStrictEqual(avisos, []);
    assert.deepStrictEqual(timers, []);
  }
});

// a tabela do servidor: aviso que vai aos apps tem de ter tratador aqui e ouvinte na tela (E279)
test("E279: cada aviso que o servidor manda aos apps chega a quem a tela escuta", async () => {
  const avisos = JSON.parse(lerFonte("../backend-pythonic/src/app/interfaces/grpc/avisos.json"));
  const canais = new Map(
    [...lerFonte("preload.js").matchAll(/(\w+): \(callback\) =>\s*ipcRenderer\.on\(\s*"([\w-]+)"/g)]
      .map(([, metodo, canal]) => [canal, metodo])
  );
  const ouvintes = [
    "../frontend/src/app/services/electron-events.service.ts",
    "../frontend/src/app/app.ts",
  ].map(lerFonte).join("\n");
  // o servidor junta os dois num aviso só antes de mandar
  const comoSai = (nome) => (nome.startsWith("match.player_") ? "match.acceptance_progress" : nome);

  const perdidos = [];
  for (const [nome, { apps }] of Object.entries(avisos)) {
    if (!apps) continue;
    const app = carregar();
    await app.contexto.dispatchGrpcGatewayEvent(
      evento(comoSai(nome), { version: 1, teams: equipes, recipients: destinatarios })
    );
    const canal = app.tela[0]?.canal;
    if (!canal || !new RegExp(`\\.${canais.get(canal)}(\\?\\.)?\\(`).test(ouvintes)) perdidos.push(`${nome} (${canal ?? "sem canal"})`);
  }

  assert.deepStrictEqual(perdidos, []);
});

// main.js com o grpc_manager.js de verdade; de mentira só o servidor, o LoL e o relógio (E292, E293)
function comCanal() {
  const app = comLol();
  const relogio = comRelogio(app);
  app.lol.senha = "s1"; // o LoL troca a senha do lockfile cada vez que abre
  app.contexto.readLockfileInfo = () => ({ password: app.lol.senha });
  app.contexto.fetch = () => new Promise(() => {}); // o cadastro por HTTP não interessa aqui
  app.contexto.lerElo = async () => {}; // a leitura do elo tem o seu teste (elo.test.js)
  const servidor = { recusa: false, caiu: false, canal: null };
  const timers = [];
  const pedidos = [];
  const erro = (code) => Object.assign(new Error(`${code} recusado`), { code });
  const manager = carregarCanal(timers);
  Object.assign(manager, {
    isConnected: true,
    client: {
      ConfirmIdentity: (pedido, metadados, responder) => {
        pedidos.push({ nome: pedido.summoner_name, marcado: metadados.get("x-lol-login") === "1" });
        if (servidor.caiu) return responder(erro(14));
        responder(servidor.recusa ? erro(7) : null, { success: true });
      },
      OpenEventStream: () => {
        const ouvintes = {};
        servidor.canal = { on: (evento, fn) => (ouvintes[evento] = fn), cancel() {}, ouvintes };
        return servidor.canal;
      },
    },
    onIdentity: (...partes) => app.contexto.anotarConfirmacao(...partes),
  });
  app.contexto.GrpcManager = manager;
  // 40 s por vez: passa de todas as esperas de insistência
  const tempo = async () => {
    relogio.agora += 40000;
    timers.splice(0).forEach((timer) => !timer.intervalo && timer.fn());
    await app.passo();
  };
  const tomar = () => {
    servidor.recusa = true;
    servidor.canal.ouvintes.error(erro(7)); // o outro PC entrou: o servidor encerra este canal
  };
  return { ...app, servidor, manager, pedidos, tempo, tomar, marcas: () => pedidos.map((p) => p.marcado) };
}

test("E292: quem perdeu a conta não pede mais nada com o LoL fechado, nem depois de o servidor voltar", async () => {
  const app = comCanal();
  app.lol.conta = "Ana";
  await app.ligar();
  app.tomar();
  app.lol.conta = null;
  const antes = app.pedidos.length;

  app.servidor.recusa = false; // o servidor reiniciou e esqueceu quem perdeu
  await app.manager.restoreStream("heartbeat-restored"); // o que o sinal de vida chama na volta
  for (let i = 0; i < 5; i++) await app.tempo();

  assert.strictEqual(app.pedidos.length, antes);
  assert.strictEqual(app.manager.streamState, null);
  assert.strictEqual(app.manager.stream, null);
});

test("E292: recusada ao religar o canal, para do mesmo jeito", async () => {
  const app = comCanal();
  app.lol.conta = "Ana";
  await app.ligar();
  app.servidor.recusa = true;
  app.manager.stream = null;
  await app.manager.restoreStream("heartbeat-restored");
  assert.strictEqual(app.manager.streamState, null);
});

test("E293: só o primeiro pedido depois de o LoL entrar na conta leva a marca", async () => {
  const app = comCanal();
  app.lol.conta = "Ana";
  await app.ligar();
  assert.deepStrictEqual(app.marcas(), [true, false], "o canal aberto logo depois não marca");

  app.manager.stream = null;
  await app.manager.restoreStream("stream-ended");
  app.tomar();
  await app.tempo(); // insistência: o LoL deste PC segue respondendo pela conta
  app.lol.conta = null; // LoL lento num pedido só: mesma entrada
  await app.tempo();
  app.lol.conta = "Ana";
  await app.tempo();
  assert.ok(app.pedidos.length > 3);
  assert.deepStrictEqual(app.marcas().slice(1).filter(Boolean), []);

  const antes = app.pedidos.length;
  app.lol.senha = "s2"; // o LoL foi reaberto e entrou de novo na conta
  app.servidor.recusa = false;
  await app.passo(); // sem esperar os 30 s da recusa
  assert.deepStrictEqual(app.marcas().slice(antes), [true, false]);
  assert.strictEqual(app.contexto.contextoDaSessao().situacao, "aceita");
});

test("E293: LoL reaberto na conta já aceita pede de novo com a marca", async () => {
  const app = comCanal();
  app.lol.conta = "Ana";
  await app.ligar();
  app.lol.conta = null;
  await app.passo();
  app.lol.senha = "s2";
  app.lol.conta = "Ana";
  await app.passo();
  await app.passo();
  assert.deepStrictEqual(app.marcas(), [true, false, true]);
});

test("E293: trocar de conta e voltar marca de novo", async () => {
  const app = comCanal();
  for (const conta of ["Ana", "Bia", "Ana"]) {
    app.lol.conta = conta;
    await app.passo();
    if (!app.pedidos.length) await app.ligar();
    await app.passo();
  }
  assert.deepStrictEqual(app.pedidos.filter((p) => p.marcado).map((p) => p.nome), ["Ana#BR1", "Bia#BR1", "Ana#BR1"]);
});

test("E293: pedido marcado que não chegou ao servidor vai marcado de novo", async () => {
  const app = comCanal();
  app.servidor.caiu = true;
  app.lol.conta = "Ana";
  await app.ligar();
  app.servidor.caiu = false;
  await app.passo();
  assert.deepStrictEqual(app.marcas(), [true, true, false]);
});

test("E298: não há entrada que aceite a conta sem cadastrar", () => {
  assert.doesNotMatch(main, /lcu:identify/);
  assert.doesNotMatch(lerFonte("preload.js"), /lcu:identify|identifyPlayer/);
});

// E301: aviso guardado só volta à tela se o servidor confirmar a partida para a conta de agora
function comAviso(respostas) {
  const app = carregar();
  const { contexto } = app;
  const pedidos = [];
  contexto.fetch = async (url, opcoes) => {
    pedidos.push({ url, sessao: opcoes.headers["X-Custom-Session-Id"] });
    const resposta = respostas.shift();
    if (resposta instanceof Error) throw resposta;
    return { ok: true, json: async () => resposta };
  };
  contexto.process = { env: {} };
  contexto.mudarConta({ situacao: "aceita", summonerName: "Eu#BR1", customSessionId: "sessao-eu" });
  contexto.rememberPendingCriticalRendererEvent("match-found", { matchId: 9 });
  app.tela.length = 0;
  const avisos = () => app.tela.filter((t) => t.canal === "match-found").length;
  return { ...app, pedidos, avisos };
}

test("E301: partida que o servidor não confirma não reaparece, nem depois", async () => {
  const { contexto, avisos, pedidos } = comAviso([null, { id: 9, status: "accepting" }]);

  assert.strictEqual(await contexto.replayPendingCriticalRendererEvents(), 0);
  assert.strictEqual(await contexto.replayPendingCriticalRendererEvents(), 0);

  assert.strictEqual(avisos(), 0);
  assert.strictEqual(pedidos.length, 1, "o aviso morto foi apagado");
  assert.match(pedidos[0].url, /my-active-match\?summonerName=Eu%23BR1/);
  assert.strictEqual(pedidos[0].sessao, "sessao-eu");
});

test("E301: partida confirmada volta; sem resposta do servidor, espera", async () => {
  const { contexto, avisos } = comAviso([new Error("sem rede"), { matchId: 9, status: "accepting" }]);

  assert.strictEqual(await contexto.replayPendingCriticalRendererEvents(), 0);
  assert.strictEqual(avisos(), 0);
  assert.strictEqual(await contexto.replayPendingCriticalRendererEvents(), 1);
  assert.strictEqual(avisos(), 1);
});

test("E301: outra partida, ou a mesma em outra etapa, não traz o aviso velho", async () => {
  for (const ativa of [{ id: 10, status: "accepting" }, { id: 9, status: "in_progress" }]) {
    const { contexto, avisos } = comAviso([ativa]);
    assert.strictEqual(await contexto.replayPendingCriticalRendererEvents(), 0);
    assert.strictEqual(avisos(), 0);
  }
});

// o aviso guardado é a foto de quando chegou: o relógio reenviado é o que o servidor conta agora
test("E338: o aviso reenviado leva o relógio de agora, no jogo e no aceite", async () => {
  const jogo = comAviso([{ id: 9, status: "in_progress", elapsedSeconds: 64 }]);
  jogo.contexto.rememberPendingCriticalRendererEvent("game-started", {
    matchId: 9,
    gameData: { matchId: 9, elapsedSeconds: 0 },
  });
  assert.strictEqual(await jogo.contexto.replayPendingCriticalRendererEvents(), 1);
  assert.strictEqual(jogo.tela.at(-1).dados.gameData.elapsedSeconds, 64);

  const aceite = comAviso([{ id: 9, status: "accepting", secondsRemaining: 12 }]);
  assert.strictEqual(await aceite.contexto.replayPendingCriticalRendererEvents(), 1);
  assert.strictEqual(aceite.tela.at(-1).dados.secondsRemaining, 12);
});

// a rede cai, a partida acaba sem o app saber, a rede volta: o servidor não tem mais partida ativa
for (const caso of ["cancelada", "terminada com vencedor"]) {
  test(`E301: partida em andamento ${caso} sem rede não reaparece na volta, ao recarregar nem ao trocar de conta`, async () => {
    const { contexto, tela } = comAviso([new Error("sem rede"), null, null, null]);
    contexto.rememberPendingCriticalRendererEvent("game-started", { matchId: 9 });
    const conta = (summonerName, customSessionId) =>
      contexto.mudarConta({ situacao: "aceita", summonerName, customSessionId });

    assert.strictEqual(await contexto.replayPendingCriticalRendererEvents(), 0, "sem rede");
    assert.strictEqual(await contexto.replayPendingCriticalRendererEvents(), 0, "a rede voltou");
    assert.strictEqual(await contexto.replayPendingCriticalRendererEvents(), 0, "recarregou");
    conta("Outra#BR1", "sessao-outra");
    assert.strictEqual(await contexto.replayPendingCriticalRendererEvents(), 0, "outra conta");
    conta("Eu#BR1", "sessao-eu");
    assert.strictEqual(await contexto.replayPendingCriticalRendererEvents(), 0, "voltou à conta");

    assert.deepStrictEqual(tela.filter((t) => /^(match-found|draft-started|game-started)$/.test(t.canal)), []);
  });
}

test("E301: trocar de conta apaga o que estava guardado", async () => {
  const { contexto, avisos, pedidos } = comAviso([{ id: 9, status: "accepting" }]);

  contexto.mudarConta({ situacao: "aceita", summonerName: "Outra#BR1", customSessionId: "sessao-outra" });
  assert.strictEqual(await contexto.replayPendingCriticalRendererEvents(), 0);

  assert.strictEqual(avisos(), 0);
  assert.strictEqual(pedidos.length, 0);
});

test("E302: o espectador com acento decomposto é reconhecido", async () => {
  const { contexto } = carregar();
  const nome = "João#BR1";
  assert.strictEqual(
    await contexto.isSpectatorEventForThisPlayer({ spectator: nome.normalize("NFD") }, nome),
    true
  );
});

test("D3: o aviso de quem foi tirado da fila chega à tela", () => {
  const { contexto, tela } = carregar();
  const removed = [{ summonerName: "Eu#BR1", reason: "left_channel" }];

  contexto.handleQueueUpdateMessage({ type: "queue_update", data: { playersList: [], removed } });

  assert.deepStrictEqual(tela.at(-1).dados.removed, removed);
});

test("P19b: o aviso de espectador chega à tela, também de quem não está nos times", async () => {
  const app = carregar();

  await app.contexto.dispatchGrpcGatewayEvent(
    evento("discord.spectator_muted", { discordId: "7", team1: [], team2: [], recipients: ["Eu#BR1"] })
  );
  await app.contexto.dispatchGrpcGatewayEvent(
    evento("discord.spectator_unmuted", { discordId: "7", team1: [], team2: [], recipients: ["Eu#BR1"] })
  );

  assert.deepStrictEqual(app.tela.map((um) => [um.canal, um.dados.discordId]), [
    ["spectator-muted", "7"],
    ["spectator-unmuted", "7"],
  ]);
});

// E313: o servidor só grava com o canal aberto, e o app pede o canal logo antes de cadastrar
function cadastroRecusando(recusas) {
  const app = comLol();
  app.pedidos = [];
  app.contexto.fetch = async (url, opcoes) => {
    app.pedidos.push({ url: String(url), cabecalhos: opcoes.headers, corpo: JSON.parse(opcoes.body) });
    const status = app.pedidos.length <= recusas ? 401 : 200;
    return { status, json: async () => ({ success: status === 200 }) };
  };
  return app;
}

test("E313: o cadastro vai com a sessão e o nome da própria conta", async () => {
  const app = cadastroRecusando(0);
  app.lol.conta = "Ωmega";
  await app.ligar();

  assert.strictEqual(app.pedidos.length, 1);
  assert.match(app.pedidos[0].url, /\/api\/player\/save-on-login$/);
  assert.strictEqual(app.pedidos[0].cabecalhos["X-Custom-Session-Id"], "player_Ωmega#BR1__inst__proc");
  assert.strictEqual(app.pedidos[0].cabecalhos["X-Summoner-Name"], "utf-8''%CE%A9mega%23BR1");
});

test("E313: canal ainda fechado, o cadastro tenta de novo sem segurar a identificação", async () => {
  const app = cadastroRecusando(2);
  app.lol.conta = "Eu";
  await app.ligar();

  // identificado e na tela antes de o servidor aceitar o cadastro
  assert.deepStrictEqual(contasNaTela(app), [["aceita", "Eu#BR1"]]);
  assert.strictEqual(app.pedidos.length, 1);

  await app.passo();
  await app.passo();
  assert.strictEqual(app.pedidos.length, 3);
  await app.passo(); // aceito: não repete
  assert.strictEqual(app.pedidos.length, 3);
});

test("E313: o canal que nunca abre não vira repetição sem fim", async () => {
  const app = cadastroRecusando(Infinity);
  app.lol.conta = "Eu";
  await app.ligar();
  for (let i = 0; i < 12; i++) await app.passo();

  assert.strictEqual(app.pedidos.length, 6);
});

test("E313: trocar de conta na espera não manda mais nada da conta antiga", async () => {
  const app = cadastroRecusando(1);
  app.lol.conta = "Antiga";
  await app.ligar();
  app.lol.conta = "Nova";
  const [ciclo, espera] = [3000, 500].map((ms) => app.esperas.find((um) => um.ms === ms));
  app.esperas.length = 0;
  ciclo.fn(); // o app passa para a conta nova
  await assentar();
  espera.fn(); // e só então vence a espera da antiga
  await assentar();

  const enviados = app.pedidos.map((p) => [p.corpo.summoner_name, p.cabecalhos["X-Custom-Session-Id"]]);
  assert.deepStrictEqual(enviados, [
    ["Antiga#BR1", "player_Antiga#BR1__inst__proc"],
    ["Nova#BR1", "player_Nova#BR1__inst__proc"],
  ]);
});

test("E314: o app não executa no LoL o que chegar pelo canal", async () => {
  const pedidosAoLol = [];
  const app = carregar({ lcu: async (metodo, caminho) => pedidosAoLol.push([metodo, caminho]) });

  await app.contexto.dispatchGrpcGatewayEvent(
    evento("lcu_request", { id: "1", method: "POST", path: "/lol-lobby/v2/lobby" })
  );

  assert.deepStrictEqual(pedidosAoLol, []);
});

test("E351: o app não oferece mais encerrar a partida por um jogador só, nem votar por gRPC", () => {
  const fontes = [main, lerFonte("preload.js"), lerFonte("src/grpc/grpc_manager.js")].join("\n");
  assert.doesNotMatch(fontes, /game-action-(vote-winner|vote-game-id|report-result)/);
  assert.doesNotMatch(fontes, /\b(VoteWinner|ReportResult|VoteGameId)\(/);
});

// E403: aviso repetido ou atrasado vindo do canal. A tela confere com o servidor; o app não pode
// guardar o aviso morto para mostrar de novo depois.
test("E403: match_found repetido e atrasado, depois do cancelamento, não fica guardado", async () => {
  const { contexto, avisos } = comAviso([null]);
  const times = { teams: equipes, recipients: destinatarios };
  const achada = evento("match.found", times);
  for (const um of [achada, achada, evento("match.cancelled", { recipients: destinatarios }), achada]) {
    await contexto.dispatchGrpcGatewayEvent(um);
  }

  assert.strictEqual(avisos(), 3, "o app entrega o que chega, na ordem; quem filtra é a tela");
  contexto.pendingCriticalRendererEvents.delete("9");
  assert.strictEqual(contexto.pendingCriticalRendererEvents.size, 1, "repetido não duplica");
  assert.strictEqual(await contexto.replayPendingCriticalRendererEvents(), 0);
  assert.strictEqual(contexto.pendingCriticalRendererEvents.size, 0);
});

// E401: PC suspenso. O relógio salta, a batida em voo vence e o canal é refeito.
test("E401: depois de o PC dormir, a batida tem prazo no relógio novo e o canal é reaberto", async () => {
  const timers = [];
  const manager = carregarCanal(timers);
  const prazos = [];
  const respostas = [];
  let fechado = 0;
  let reabertos = 0;
  Object.assign(manager, {
    client: {
      Heartbeat: (_pedido, opcoes, responder) => {
        prazos.push(opcoes.deadline - Date.now());
        respostas.push(responder);
      },
      getChannel: () => ({ getConnectivityState: () => "caido" }),
      waitForReady: (_prazo, avisar) => setImmediate(() => avisar()),
    },
    isConnected: true,
    stream: { cancel: () => fechado++ },
    streamState: { summonerName: "Eu#BR1", customSessionId: "a" },
    restoreStream: async () => reabertos++,
  });
  manager.startHeartbeatLoop();

  // dorme com a batida em voo; na volta o gRPC a encerra porque o prazo passou
  respostas.shift()(new Error("4 DEADLINE_EXCEEDED"));
  assert.deepStrictEqual([fechado, manager.isConnected], [1, false]);

  await new Promise((resolver) => setImmediate(resolver));
  respostas.shift()(null, { server_timestamp_ms: 0 });

  assert.strictEqual(reabertos, 1);
  assert.ok(prazos.every((prazo) => prazo > 0 && prazo <= 4000), `prazos: ${prazos}`);
});
