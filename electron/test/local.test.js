// E491: rodar local não pode chegar à produção por nenhum caminho. Rodar: npm test
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const ler = (arquivo) => fs.readFileSync(path.join(__dirname, "..", arquivo), "utf8").replaceAll("\r\n", "\n");
const main = ler("main.js");
const { scripts } = JSON.parse(ler("package.json"));

/** As variáveis que o script do npm define antes de abrir o app. */
function ambiente(nome) {
  const outro = /^npm run (\S+)$/.exec(scripts[nome]);
  if (outro) return ambiente(outro[1]);
  return Object.fromEntries([...scripts[nome].matchAll(/\b([A-Z_]+)=(\S+)/g)].map(([, chave, valor]) => [chave, valor]));
}

const funcao = (nome) => main.match(new RegExp(`^(?:async )?function ${nome}\\([\\s\\S]*?^}`, "m"))[0];

/** Todos os endereços que o app usaria com essas variáveis. */
async function enderecos(env) {
  const usados = {};
  const contexto = vm.createContext({
    process: { env },
    URL,
    console: { log() {}, error() {} },
    safeLog() {},
    setTimeout() {},
    startGrpcStreamWhenReady() {},
    GrpcManager: { init: (endereco) => (usados.grpc = endereco) },
    buildCustomSessionId: () => "sessao",
    encodeNameHeader: (nome) => nome,
    fetch: async (url) => {
      usados.cadastro = url;
      return { status: 200, json: async () => ({ success: true }) };
    },
    currentBackendBaseUrl: null, // o LoL pode ser lido antes de o app escolher o servidor
  });
  vm.runInContext(["normalizeFrontendUrl", "getFrontendUrl", "pickBackendUrl", "startWebSocketGateway",
    "saveLoginOnBackend"].map(funcao).join("\n"), contexto);
  usados.tela = contexto.getFrontendUrl();
  usados.servidor = await contexto.pickBackendUrl();
  await contexto.startWebSocketGateway(usados.servidor);
  await contexto.saveLoginOnBackend("Ana#BR1", {}, null);

  let exposto;
  const preload = vm.createContext({
    require: () => ({ contextBridge: { exposeInMainWorld: (_, api) => (exposto = api) }, ipcRenderer: { on() {} },
      existsSync: () => false }),
    process: { env, versions: {} },
    console: { log() {}, warn() {}, error() {} },
    setTimeout() {},
    module: {},
  });
  vm.runInContext(ler("preload.js"), preload);
  usados.telaPedeEm = exposto.getBackendApiUrl();
  return usados;
}

for (const nome of ["electron:angular", "dev"]) {
  test(`E491: "npm run ${nome}" só fala com este PC`, async () => {
    assert.deepStrictEqual(await enderecos(ambiente(nome)), {
      tela: "http://localhost:4200",
      servidor: "http://localhost:8080",
      grpc: "localhost:50052",
      cadastro: "http://localhost:8080/api/player/save-on-login",
      telaPedeEm: "http://localhost:8080/api",
    });
  });
}

test("E491: sem variável nenhuma, o app instalado segue no endereço de sempre", async () => {
  const usados = await enderecos({});
  assert.strictEqual(usados.servidor, "http://204.216.170.224");
  assert.strictEqual(usados.cadastro, "http://204.216.170.224/api/player/save-on-login");
});
