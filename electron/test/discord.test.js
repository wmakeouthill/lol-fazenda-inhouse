// O Discord aberto neste PC, pela função REAL do main.js (E190, E234). Rodar: npm test
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const main = fs.readFileSync(path.join(__dirname, "..", "main.js"), "utf8").replaceAll("\r\n", "\n");

function montar({ clientId = "123", usuario, falha, conectar, prazo = setTimeout } = {}) {
  const funcao = main.match(/^async function localDiscordUser\([\s\S]*?^}/m);
  assert.ok(funcao, "localDiscordUser não existe no main.js");
  const contexto = vm.createContext({
    process: { env: { DISCORD_CLIENT_ID: clientId } },
    safeLog() {},
    setTimeout: prazo,
    clearTimeout,
    DiscordIpcClient: class {
      on() {}
      disconnect() {}
      async connect() {
        if (conectar) return (this.isConnected = true) && conectar(this);
        if (falha) throw new Error(falha);
        this.isConnected = true;
        this.user = usuario;
        return usuario;
      }
    },
  });
  vm.runInContext(funcao[0], contexto);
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

test("E323: diz se o Discord está fechado ou só não respondeu como devia", async () => {
  const fechado = Object.assign(new Error("sem pipe"), { closed: true });
  const fechou = montar({ conectar: async () => { throw fechado; } });
  assert.strictEqual((await fechou()).closed, true);
  assert.strictEqual((await montar({ clientId: "" })()).closed, true);

  const recusou = montar({ falha: "Rate limited" });
  assert.strictEqual((await recusou()).closed, false);

  let vencer;
  const mudo = montar({ conectar: () => new Promise(() => {}), prazo: (fim) => (vencer = fim) });
  const pedido = mudo();
  vencer();
  assert.strictEqual((await pedido).closed, false);
});

// o cliente REAL do pipe, com canais de mentira: nada toca no Discord deste PC
function clienteCom(aoConectar = () => {}) {
  const codigo = fs.readFileSync(path.join(__dirname, "..", "src", "discord_ipc.js"), "utf8");
  const canais = [];
  const net = {
    createConnection() {
      const socket = new (require("node:events").EventEmitter)();
      Object.assign(socket, { setTimeout() {}, write() {}, destroy() { this.destroyed = true; } });
      const indice = canais.push(socket) - 1;
      process.nextTick(() => aoConectar(socket, indice));
      return socket;
    },
  };
  const module = { exports: {} };
  vm.runInNewContext(codigo, {
    module, process, Buffer,
    require: (nome) => (nome === "net" ? net : require(nome)),
  });
  return { cliente: new module.exports.DiscordIpcClient("123"), canais };
}

const falha = (code) => Object.assign(new Error(code), { code });
const naoExiste = (socket) => socket.emit("error", falha("ENOENT"));

test("E323: só os dez canais inexistentes são Discord fechado", async () => {
  await assert.rejects(clienteCom(naoExiste).cliente.connect(), (erro) => erro.closed === true);

  const casos = {
    ocupado: (socket) => socket.emit("error", falha("EBUSY")),
    negado: (socket) => socket.emit("error", falha("EPERM")),
    lento: (socket) => socket.emit("timeout"),
    recusado: (socket) => (socket.emit("connect"), socket.emit("close")),
  };
  for (const [nome, primeiro] of Object.entries(casos)) {
    const { cliente } = clienteCom((socket, i) => (i ? naoExiste(socket) : primeiro(socket)));
    await assert.rejects(cliente.connect(), (erro) => !erro.closed, nome);
  }
});

test("E323: depois de desligar, a busca não segue e o canal no ar é encerrado", async () => {
  for (const depois of ["timeout", "error"]) {
    const { cliente, canais } = clienteCom((socket, i) => i < 3 && naoExiste(socket));
    void cliente.connect().catch(() => {});
    await new Promise(setImmediate);
    assert.strictEqual(canais.length, 4, "o quarto canal ficou no ar");

    cliente.disconnect();
    assert.strictEqual(canais[3].destroyed, true);
    canais[3].emit(depois, falha("ECONNRESET"));
    await new Promise(setImmediate);
    assert.strictEqual(canais.length, 4, `nada novo depois de ${depois}`);
  }
});

test("E323: desligar uma conversa aberta ainda avisa o Discord antes de fechar o canal", async () => {
  const escritas = [];
  const { cliente, canais } = clienteCom((socket) => {
    socket.write = () => escritas.push(Boolean(socket.destroyed));
    socket.emit("connect");
    socket.emit("close");
  });
  await cliente.connect().catch(() => {});

  cliente._connected = true; // o pipe de mentira fechou só para soltar o connect
  cliente.disconnect();

  assert.deepStrictEqual(escritas, [false, false], "o aviso de fim saiu num canal já fechado");
  assert.strictEqual(canais[0].destroyed, true);
});

test("E323: cada pedido lê de novo: trocou o Discord, responde o novo", async () => {
  let aberto = { id: "1", username: "ana_dc" };
  const perguntar = montar({ conectar: async (cliente) => (cliente.user = aberto) });

  assert.strictEqual((await perguntar()).username, "ana_dc");
  aberto = { id: "2", username: "bia_dc" };
  assert.strictEqual((await perguntar()).username, "bia_dc");
});

test("E323: Discord que não responde não prende a leitura", async () => {
  let vencer;
  const perguntar = montar({ conectar: () => new Promise(() => {}), prazo: (fim) => (vencer = fim) });

  const pedido = perguntar();
  assert.ok(vencer, "a leitura não tem prazo");
  vencer();
  assert.strictEqual((await pedido).success, false);
});

test("a tela pede o Discord local, e o vínculo não sai do processo principal", () => {
  const preload = fs.readFileSync(path.join(__dirname, "..", "preload.js"), "utf8");
  assert.match(preload, /discordLocalUser: \(\) => ipcRenderer\.invoke\("discord:local-user"\)/);
  assert.doesNotMatch(main, /discord\/auto-link/);
});
