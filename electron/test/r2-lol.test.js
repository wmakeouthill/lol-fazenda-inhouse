// LoL no app (E209, E210, E211, E220, E225, E226): o que a tela pode pedir, onde o LoL está e
// com quem se fala. LoL de mentira em pasta temporária. Rodar: npm test
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const vm = require("node:vm");
const { spawnSync } = require("node:child_process");
const { X509Certificate } = require("node:crypto");
const { EventEmitter } = require("node:events");
const Lol = require("../src/lol");

const ler = (arquivo) => fs.readFileSync(path.join(__dirname, "..", arquivo), "utf8");
const main = ler("main.js").replaceAll("\r\n", "\n");
const funcao = (nome) => {
  const achada = main.match(new RegExp(`^(async )?function ${nome}\\([\\s\\S]*?^}`, "m"));
  assert.ok(achada, `main.js não tem a função ${nome}`);
  return achada[0];
};

function temporaria(t) {
  const pasta = fs.mkdtempSync(path.join(os.tmpdir(), "lol-"));
  t.after(() => fs.rmSync(pasta, { recursive: true, force: true }));
  return pasta;
}
function instalar(pasta, pid, senha = "s") {
  fs.mkdirSync(pasta, { recursive: true });
  fs.writeFileSync(path.join(pasta, "lockfile"), `LeagueClient:${pid}:5000:${senha}:https`);
  return pasta;
}
const pidMorto = () => spawnSync(process.execPath, ["-e", ""]).pid;

// readLockfileInfo e performLcuRequest REAIS, olhando só as pastas do teste
function pedidoAoLol(pastas, aoPedir) {
  const contexto = vm.createContext({
    Lol: { ...Lol, pastasDoLol: () => pastas },
    https: {
      request: (url, opcoes) => {
        aoPedir(url, opcoes);
        const pedido = new EventEmitter();
        Object.assign(pedido, { setTimeout() {}, write() {}, end: () => pedido.emit("error", new Error("fim")) });
        return pedido;
      },
    },
    http: {},
    URL,
    Buffer,
    safeLog() {},
  });
  vm.runInContext(
    [
      "var pastaConfigurada = null, lastLoggedLockfilePath = null, lastMissingLockfileLogAt = 0;",
      funcao("readLockfileInfo"),
      funcao("performLcuRequest"),
    ].join("\n"),
    contexto
  );
  return contexto.performLcuRequest;
}

// preload.js REAL; só "electron" pode ser carregado: sem fs nem https, não há outro caminho ao LoL
function carregarPreload(invoke) {
  let api = null;
  const contexto = vm.createContext({
    require: (nome) => {
      assert.strictEqual(nome, "electron", `o preload não pode usar ${nome}`);
      return {
        contextBridge: { exposeInMainWorld: (_nome, exposto) => (api = exposto) },
        ipcRenderer: { on() {}, invoke, send() {}, sendSync() {} },
      };
    },
    process: { env: {}, versions: {} },
    console: { log() {}, warn() {}, error() {} },
  });
  vm.runInContext(ler("preload.js"), contexto);
  return api;
}

test("E209 e E226: a tela só chega ao LoL pelo app, com os comandos que usa", async () => {
  const pedidos = [];
  const principal = vm.createContext({
    Lol,
    performLcuRequest: async (metodo, caminho) => {
      pedidos.push(`${metodo} ${caminho}`);
      return { summonerId: 7 };
    },
  });
  vm.runInContext(funcao("pedidoDaTela"), principal);
  const { lcu } = carregarPreload((canal, ...args) => {
    assert.strictEqual(canal, "lcu:request");
    return principal.pedidoDaTela(...args);
  });

  await lcu.getCurrentSummoner();
  await lcu.getGameflowPhase();
  await lcu.getMatchHistory();
  await lcu.request("/lol-match-history/v1/games/123", "GET");
  assert.deepStrictEqual(pedidos, [
    "GET /lol-summoner/v1/current-summoner",
    "GET /lol-gameflow/v1/gameflow-phase",
    "GET /lol-summoner/v1/current-summoner",
    "GET /lol-match-history/v1/products/lol/current-summoner/matches",
    "GET /lol-match-history/v1/games/123",
  ]);

  pedidos.length = 0;
  for (const [caminho, metodo] of [
    ["/lol-store/v1/wallet", "GET"],
    ["/lol-matchmaking/v1/ready-check/accept", "POST"],
    ["/lol-summoner/v1/current-summoner", "DELETE"],
    ["/lol-summoner/v1/current-summoner?x=1", "GET"],
    ["/lol-summoner/v1/current-summoner\n", "GET"],
    ["/lol-match-history/v1/games/1/../../../../lol-store/v1/wallet", "GET"],
    ["lol-summoner/v1/current-summoner", "GET"],
    ["/lol-gameflow/v1/session", "GET"],
    [["/lol-summoner/v1/current-summoner"], "GET"],
  ]) {
    await assert.rejects(lcu.request(caminho, metodo), /não permitido/, `${metodo} ${caminho}`);
  }
  assert.deepStrictEqual(pedidos, []);
});

test("E209: o registro do canal usa a lista", () => {
  assert.match(main, /ipcMain\.handle\("lcu:request", \(_event, pathname, method\) => pedidoDaTela\(pathname, method\)\);/);
});

test("E210: a sobra de um LoL fechado não esconde o que está aberto em outra pasta", (t) => {
  const raiz = temporaria(t);
  const sobra = instalar(path.join(raiz, "C"), pidMorto(), "velha");
  const aberto = instalar(path.join(raiz, "D"), process.pid, "nova");

  assert.strictEqual(Lol.lerLockfile([sobra, aberto]).password, "nova");
  assert.strictEqual(Lol.lerLockfile([sobra]), null);
});

test("E220: LoL fechado com sobra de lockfile, o app não tenta conectar", async (t) => {
  const sobra = instalar(temporaria(t), pidMorto());
  let tentativas = 0;

  await assert.rejects(pedidoAoLol([sobra], () => tentativas++)("GET", "/x"), /^Error: lockfile not found$/);
  assert.strictEqual(tentativas, 0);
});

test("E211: acha o LoL onde a Riot anotou que instalou, ou na pasta configurada", (t) => {
  const raiz = temporaria(t);
  const riot = path.join(raiz, "ProgramData", "Riot Games");
  const env = { ProgramData: path.join(raiz, "ProgramData") };
  const achada = (configurada) => Lol.lerLockfile(Lol.pastasDoLol(configurada, env))?.password;
  const anotada = (pasta) => pasta.replaceAll("\\", "/");

  const peloCliente = instalar(path.join(raiz, "E", "League of Legends"), process.pid, "cliente");
  fs.mkdirSync(path.join(riot, "Metadata", "league_of_legends.live"), { recursive: true });
  fs.writeFileSync(
    path.join(riot, "RiotClientInstalls.json"),
    JSON.stringify({ associated_client: { [`${anotada(peloCliente)}/`]: "x.exe" } })
  );
  assert.strictEqual(achada(null), "cliente");

  const pelaFicha = instalar(path.join(raiz, "Jogos", "LoL"), process.pid, "ficha");
  fs.writeFileSync(
    path.join(riot, "Metadata", "league_of_legends.live", "league_of_legends.live.product_settings.yaml"),
    `locale_data:\n    default_locale: "pt_BR"\nproduct_install_full_path: "${anotada(pelaFicha)}"\n`
  );
  assert.strictEqual(achada(null), "ficha");

  const escolhida = instalar(path.join(raiz, "outra"), process.pid, "escolhida");
  assert.strictEqual(achada(escolhida), "escolhida");
});

test("E211: não há outra lista de pastas no app", () => {
  for (const arquivo of ["main.js", "preload.js"]) {
    assert.doesNotMatch(ler(arquivo), /Riot Games[\/"]/, arquivo);
  }
});

test("E225: o pedido ao LoL só aceita certificado emitido pela raiz da Riot", async (t) => {
  const aberto = instalar(temporaria(t), process.pid);
  let usado = null;

  await assert.rejects(pedidoAoLol([aberto], (_url, opcoes) => (usado = opcoes.agent))("GET", "/x"));

  assert.strictEqual(usado, Lol.agente);
  assert.match(new X509Certificate(usado.options.ca).subject, /CN=LoL Game Engineering Certificate Authority/);
  assert.notStrictEqual(usado.options.rejectUnauthorized, false);
  for (const arquivo of ["main.js", "preload.js"]) {
    assert.doesNotMatch(ler(arquivo), /rejectUnauthorized:\s*false/, arquivo);
  }
});

test("LoL reaberto com outra porta e outra senha: o pedido seguinte usa as novas", async (t) => {
  const pasta = instalar(temporaria(t), process.pid, "primeira");
  const usados = [];
  const pedir = pedidoAoLol([pasta], (url, opcoes) =>
    usados.push({ url: String(url), senha: JSON.stringify(opcoes.headers) })
  );

  await assert.rejects(pedir("GET", "/x"));
  fs.writeFileSync(path.join(pasta, "lockfile"), `LeagueClient:${process.pid}:6000:segunda:https`);
  await assert.rejects(pedir("GET", "/x"));

  assert.match(usados[0].url, /:5000\//);
  assert.match(usados[1].url, /:6000\//);
  assert.notStrictEqual(usados[0].senha, usados[1].senha);
});

test("E371: sobra com número de processo reaproveitado perde para o lockfile mais novo", (t) => {
  const raiz = temporaria(t);
  // o número da sobra agora é de outro programa vivo, e a pasta dela vem antes
  const sobra = instalar(path.join(raiz, "C"), process.pid, "velha");
  const aberto = instalar(path.join(raiz, "D"), process.pid, "nova");
  const ontem = new Date(Date.now() - 86_400_000);
  fs.utimesSync(path.join(sobra, "lockfile"), ontem, ontem);

  assert.strictEqual(Lol.lerLockfile([sobra, aberto]).password, "nova");
  assert.strictEqual(Lol.lerLockfile([aberto, sobra]).password, "nova");
});
