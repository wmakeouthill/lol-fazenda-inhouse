// Executa o preload.js REAL com um LoL falso aberto. Rodar: npm test
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const ler = (arquivo) => fs.readFileSync(path.join(__dirname, "..", arquivo), "utf8");

test("E148: o preload não manda a senha local do LoL a servidor nenhum", async () => {
  const pedidos = [];
  const lockfile = "LeagueClient:1:5000:senha-falsa:https";
  const falsos = {
    electron: { contextBridge: { exposeInMainWorld() {} }, ipcRenderer: { on() {}, invoke() {}, sendSync() {} } },
    fs: { existsSync: () => true, readFileSync: () => lockfile },
    path,
  };
  const contexto = vm.createContext({
    require: (nome) => falsos[nome] ?? require(nome),
    process: { env: {}, versions: {} },
    console: { log() {}, warn() {}, error() {} },
    fetch: async (url, opcoes) => {
      pedidos.push(`${opcoes?.method} ${url}`);
      return { status: 200, ok: true };
    },
    AbortController,
    setTimeout,
    Buffer,
    module: {},
  });
  contexto.globalThis = contexto;
  contexto.window = contexto;
  vm.runInContext(ler("preload.js"), contexto);
  for (let i = 0; i < 20; i++) await new Promise((resolver) => setImmediate(resolver));

  assert.deepStrictEqual(pedidos, []);
});

test("E148: o registro do processo principal não mostra a senha nem no console", () => {
  const main = ler("main.js").replaceAll("\r\n", "\n");
  const funcoes = main.match(/^function (safeLog|sanitizeForLog)\([\s\S]*?^}/gm);
  assert.strictEqual(funcoes.length, 2);
  const saida = [];
  const contexto = vm.createContext({
    console: { log: (...partes) => saida.push(JSON.stringify(partes)) },
    appendLogLine: (linha) => saida.push(linha),
    logInternalError() {},
  });
  vm.runInContext(funcoes.join("\n"), contexto);

  contexto.safeLog("lockfile parsed", { port: 5000, password: "senha-falsa" });
  contexto.safeLog("posting LCU config to", "http://127.0.0.1", { password: "senha-falsa" });

  assert.strictEqual(saida.length, 4);
  assert.ok(saida.every((linha) => !linha.includes("senha-falsa")), "a senha apareceu no registro");
});
