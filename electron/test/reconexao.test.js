// GrpcManager REAL contra um servidor gRPC de mentira que cai e volta. Rodar: npm test
// QUEDA_S muda o tempo fora (padrão 70 s, o do teste pela tela).
const test = require("node:test");
const assert = require("node:assert");
const path = require("node:path");
const Module = require("node:module");

const carregarModulo = Module._load;
Module._load = function (pedido, ...resto) {
  if (pedido === "electron") return { app: {} };
  return carregarModulo.call(this, pedido, ...resto);
};

const grpc = require("@grpc/grpc-js");
const protoLoader = require("@grpc/proto-loader");
const GrpcManager = require("../src/grpc/grpc_manager");

const protos = path.join(__dirname, "..", "protos");
const { SessionService } = grpc.loadPackageDefinition(
  protoLoader.loadSync(path.join(protos, "lol_fazenda", "gateway", "v1", "session.proto"), {
    keepCase: true,
    includeDirs: [protos],
  })
).lol_fazenda.gateway.v1;

function ligarServidor(porta, rotas = {}) {
  const servidor = new grpc.Server();
  servidor.addService(SessionService.service, {
    Heartbeat: (_chamada, responder) => responder(null, { server_timestamp_ms: Date.now(), pong: true }),
    ConfirmIdentity: (_chamada, responder) => responder(null, { success: true }),
    OpenEventStream: (chamada) => chamada.write({ event_type: "CONNECTED", payload_json: "{}" }),
    ...rotas,
  });
  return new Promise((resolver, rejeitar) =>
    servidor.bindAsync(`127.0.0.1:${porta}`, grpc.ServerCredentials.createInsecure(), (erro, ligada) =>
      erro ? rejeitar(erro) : resolver({ servidor, porta: ligada })
    )
  );
}

function desligar(ligado) {
  GrpcManager.stopStream();
  clearInterval(GrpcManager.heartbeatInterval);
  for (const cliente of Object.values(GrpcManager)) if (cliente instanceof grpc.Client) cliente.close();
  ligado.servidor.forceShutdown();
}

const esperar = (ms) => new Promise((resolver) => setTimeout(resolver, ms));

test("E166: o motivo da reconexão não cresce a cada tentativa", async () => {
  const motivos = [];
  const registro = console.log;
  console.log = (texto) => String(texto).includes("reconnect") && motivos.push(String(texto));
  try {
    GrpcManager.streamReconnectDelayMs = 1;
    GrpcManager.streamState = { summonerName: "Eu#BR1", customSessionId: "s", onData() {} };
    await GrpcManager.restoreStream("stream-error");
    await esperar(100);
  } finally {
    console.log = registro;
    GrpcManager.clearStreamReconnectTimer();
    GrpcManager.streamState = null;
    GrpcManager.streamReconnectDelayMs = 1500;
  }
  assert.ok(motivos.length > 3, `só ${motivos.length} tentativas`);
  assert.strictEqual(motivos.at(-1), motivos[1]);
});

test("E141: depois de o servidor voltar, os eventos voltam em até 5 s", async () => {
  const fora = Number(process.env.QUEDA_S || 70) * 1000;
  const { log, warn, error } = console;
  console.log = console.warn = console.error = () => {};
  let chegou;
  const proximoEvento = () => new Promise((resolver) => (chegou = resolver));
  let ligado = await ligarServidor(0);
  try {
    const primeiro = proximoEvento();
    GrpcManager.init(`127.0.0.1:${ligado.porta}`);
    GrpcManager.startStream("Eu#BR1", "player_eu__install_a__session_1", (e) => chegou?.(e));
    await primeiro;

    ligado.servidor.forceShutdown();
    await esperar(fora);
    const depois = proximoEvento();
    ligado = await ligarServidor(ligado.porta);
    const voltou = Date.now();
    await depois;
    const levou = (Date.now() - voltou) / 1000;
    process.stdout.write(`# E141: ${fora / 1000} s fora, eventos de volta em ${levou.toFixed(1)} s\n`);
    assert.ok(levou <= 5, `levou ${levou.toFixed(1)} s`);
  } finally {
    desligar(ligado);
    Object.assign(console, { log, warn, error });
  }
});

test("E284: o servidor encerra o canal porque a conta abriu em outro PC, e o app fica sabendo na hora", async () => {
  const { log, error } = console;
  const registros = [];
  console.log = (texto) => registros.push(String(texto));
  console.error = () => {};
  let chamada;
  const ligado = await ligarServidor(0, {
    OpenEventStream: (c) => {
      chamada = c;
      c.write({ event_type: "CONNECTED", payload_json: "{}" });
    },
  });
  let avisado;
  const aviso = new Promise((resolver) => (avisado = resolver));
  // a confirmação que abriu o canal também passa aqui, sem erro
  GrpcManager.onIdentity = (nome, sessao, erro) => erro && avisado({ nome, sessao, codigo: erro.code });
  try {
    GrpcManager.init(`127.0.0.1:${ligado.porta}`);
    await new Promise((resolver) => GrpcManager.startStream("Eu#BR1", "player_eu__install_a__session_1", resolver));
    chamada.emit("error", { code: grpc.status.PERMISSION_DENIED, details: "aberta em outro computador" });

    assert.deepStrictEqual(await Promise.race([aviso, esperar(3000)]), {
      nome: "Eu#BR1",
      sessao: "player_eu__install_a__session_1",
      codigo: grpc.status.PERMISSION_DENIED,
    });
    // E292: o canal para; quem volta a pedir é o ciclo do app que confere o LoL
    await esperar(50);
    assert.strictEqual(GrpcManager.streamState, null);
    assert.ok(!registros.some((r) => r.includes("Scheduling stream reconnect")), "o canal insistiu sozinho");
  } finally {
    desligar(ligado);
    GrpcManager.onIdentity = undefined;
    Object.assign(console, { log, error });
  }
});
