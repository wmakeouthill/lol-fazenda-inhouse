// O Discord aberto neste PC, pela função REAL do main.js (E190, E234). Rodar: npm test
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const main = fs.readFileSync(path.join(__dirname, "..", "main.js"), "utf8").replaceAll("\r\n", "\n");

function montar({ clientId = "123", usuario, falha } = {}) {
  const funcao = main.match(/^async function localDiscordUser\([\s\S]*?^}/m);
  assert.ok(funcao, "localDiscordUser não existe no main.js");
  const contexto = vm.createContext({
    process: { env: { DISCORD_CLIENT_ID: clientId } },
    safeLog() {},
    DiscordIpcClient: class {
      on() {}
      async connect() {
        if (falha) throw new Error(falha);
        this.isConnected = true;
        this.user = usuario;
        return usuario;
      }
    },
  });
  vm.runInContext(`let _discordIpcClient = null;\n${funcao[0]}`, contexto);
  // o retorno vem do outro contexto: copiar antes de comparar
  return async () => ({ ...(await contexto.localDiscordUser()) });
}

test("diz qual Discord está aberto neste PC, sem falar com servidor nenhum", async () => {
  const perguntar = montar({ usuario: { id: "111111111111111111", username: "ana_dc" } });

  const esperado = { success: true, id: "111111111111111111", username: "ana_dc" };
  assert.deepStrictEqual(await perguntar(), esperado);
  assert.deepStrictEqual(await perguntar(), esperado);
});

test("Discord fechado ou sem id do aplicativo não é sucesso", async () => {
  assert.strictEqual((await montar({ falha: "sem pipe" })()).success, false);
  assert.strictEqual((await montar({ clientId: "" })()).success, false);
});

test("a tela pede o Discord local, e o vínculo não sai do processo principal", () => {
  const preload = fs.readFileSync(path.join(__dirname, "..", "preload.js"), "utf8");
  assert.match(preload, /discordLocalUser: \(\) => ipcRenderer\.invoke\("discord:local-user"\)/);
  assert.doesNotMatch(main, /discord\/auto-link/);
});
