// Funções REAIS de main.js (inclusive o pedido ao LoL) com um LoL falso e relógio controlado.
// Formato da fila solo do elo: o da documentação, NÃO conferido no LoL real. Rodar: npm test
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { EventEmitter } = require("node:events");

const main = fs.readFileSync(path.join(__dirname, "..", "main.js"), "utf8").replaceAll("\r\n", "\n");
const funcoes = main.match(/^(async )?function \w+\([\s\S]*?^}/gm).join("\n");
const constantes = (main.match(/^const ELO_[^;]*;/gm) ?? []).join("\n").replaceAll(/^const /gm, "var ");

const conta = (nome, puuid) => {
  const [gameName, tagLine] = nome.split("#");
  return { displayName: "", gameName, tagLine, puuid, summonerId: 7, summonerLevel: 30, profileIconId: 1 };
};
const fila = { queueType: "RANKED_SOLO_5x5", tier: "GOLD", division: "IV", leaguePoints: 12 };
const OURO = { queueMap: { RANKED_SOLO_5x5: fila } };
const escoar = async () => {
  for (let i = 0; i < 20; i++) await new Promise((resolver) => setImmediate(resolver));
};

// O summoner responde na hora; o elo "nunca responde" até o teste soltar o pedido.
function carregar() {
  const lol = { conta: conta("Eu#BR1", "puuid-eu"), aberto: true, senha: "s1", elos: [], abertosJuntos: 0 };
  const servidor = { no_ar: true, cadastros: [] };
  const tela = [];
  let agora = 0;

  const https = {
    Agent: class {},
    request(url, _opcoes, aoResponder) {
      const pedido = new EventEmitter();
      const elo = url.pathname.startsWith("/lol-ranked/");
      const estado = { caminho: url.pathname, inicio: agora, aberto: true, fim: Infinity };
      const responder = (dados) => {
        if (!estado.aberto) return;
        estado.aberto = false;
        const resposta = new EventEmitter();
        resposta.statusCode = 200;
        resposta.headers = { "content-type": "application/json" };
        aoResponder(resposta);
        resposta.emit("data", JSON.stringify(dados));
        resposta.emit("end");
      };
      const falhar = (erro) => {
        if (!estado.aberto) return;
        estado.aberto = false;
        pedido.emit("error", erro);
      };
      pedido.setTimeout = (ms, estourar) => Object.assign(estado, { fim: agora + ms, estourar });
      pedido.destroy = falhar;
      pedido.write = () => {};
      pedido.end = () => {
        if (!elo) return queueMicrotask(() => responder(lol.conta));
        lol.elos.push(Object.assign(estado, { responder, falhar }));
        lol.abertosJuntos = Math.max(lol.abertosJuntos, lol.elos.filter((e) => e.aberto).length);
      };
      return pedido;
    },
  };

  const contexto = vm.createContext({
    console: { log() {}, warn() {}, error() {} },
    GrpcManager: {
      isConnected: true, stream: {}, streamState: null,
      confirmIdentity: async () => {}, startStream() {}, stopStream() {},
    },
    mainWindow: { isDestroyed: () => false, webContents: { send: (canal, dados) => tela.push({ canal, dados }) } },
    setTimeout() {}, clearTimeout() {},
    pendingCriticalRendererEvents: new Map(),
    https, http: https, URL, Buffer,
    Date: class extends Date { static now() { return agora; } },
    fetch: async (_url, { body }) => {
      if (!servidor.no_ar) throw new Error("servidor fora");
      servidor.cadastros.push(JSON.parse(body));
      return { json: async () => ({ success: true }) };
    },
  });
  vm.runInContext(
    [
      "var gatewayEventChain = Promise.resolve(); var streamStartTimer = null;",
      "var lastKnownPuuid = null, lastKnownSummoner = null, lastKnownCustomSessionId = null, refusedSummoner = null;",
      "var currentBackendBaseUrl = 'http://falso', refusedSession = null, refusedUntil = 0;",
      "var eloDaConta = null, lendoElo = false;",
      constantes,
      funcoes,
    ].join("\n"),
    contexto
  );
  Object.assign(contexto, {
    safeLog() {}, logInternalError() {}, ensureGatewayStream() {},
    buildCustomSessionId: (nome) => `sessao-${nome}`,
    readLockfileInfo: () =>
      lol.aberto ? { protocol: "https", host: "127.0.0.1", port: 1, password: lol.senha } : null,
  });

  // o relógio anda de segundo em segundo, estourando prazos; a cada 3 s roda o ciclo do app
  const ciclo = async (ms = 0) => {
    const ate = agora + ms;
    do {
      agora = Math.min(ate, agora + 1000);
      for (const e of lol.elos) if (e.aberto && agora >= e.fim) e.estourar();
      await escoar();
      if (agora % 3000 === 0 || ms === 0) await contexto.syncLolAccount();
      await escoar();
    } while (agora < ate);
  };
  const avisos = () => tela.filter((t) => t.canal === "lol-elo").map((t) => [t.dados.summonerName, t.dados.pendente]);
  return { lol, servidor, tela, ciclo, avisos };
}

const UMA_HORA = 3600000;

test("E229: identifica e cadastra na hora, sem esperar o elo", async () => {
  const { lol, servidor, tela, ciclo, avisos } = carregar();
  await ciclo();

  assert.ok(tela.some((t) => t.canal === "lol-account-changed"));
  assert.deepStrictEqual(servidor.cadastros.map((c) => [c.summoner_name, c.tier, c.lp]), [["Eu#BR1", null, null]]);
  assert.deepStrictEqual(lol.elos.map((e) => e.caminho), ["/lol-ranked/v1/ranked-stats/puuid-eu"]);
  assert.deepStrictEqual(avisos(), [["Eu#BR1", true]]);
});

test("elo mudo a sessão inteira: 10 s cada, um só aberto, seis tentativas e para", async () => {
  const { lol, ciclo, avisos } = carregar();
  await ciclo(UMA_HORA);

  assert.strictEqual(lol.elos.length, 6);
  assert.strictEqual(lol.abertosJuntos, 1);
  assert.ok(lol.elos.every((e) => !e.aberto));
  // prazo de 10 s e depois 30 s, 1, 2, 5 e 10 min, na folga do ciclo de 3 s
  assert.deepStrictEqual(lol.elos.map((e) => e.fim - e.inicio), Array(6).fill(10000));
  const esperas = lol.elos.slice(1).map((e, i) => (e.inicio - lol.elos[i].fim) / 1000);
  [30, 60, 120, 300, 600].forEach((s, i) => assert.ok(esperas[i] >= s && esperas[i] <= s + 3, `${esperas}`));
  assert.deepStrictEqual(avisos().at(-1), ["Eu#BR1", true]);
});

test("depois do limite, LoL reaberto ou conta trocada voltam a tentar", async () => {
  const { lol, ciclo } = carregar();
  await ciclo(UMA_HORA);

  lol.aberto = false;
  await ciclo(UMA_HORA);
  assert.strictEqual(lol.elos.length, 6, "perguntou com o LoL fechado");
  Object.assign(lol, { aberto: true, senha: "s2" });
  await ciclo(UMA_HORA);
  assert.strictEqual(lol.elos.length, 12);

  lol.conta = conta("Outra#BR1", "puuid-outra");
  await ciclo(UMA_HORA);
  assert.strictEqual(lol.elos.length, 18);
  assert.strictEqual(lol.abertosJuntos, 1);
});

test("E212: lido na terceira tentativa, grava e não pergunta mais", async () => {
  const { lol, servidor, ciclo, avisos } = carregar();
  await ciclo(120000); // 3 s até o 1º ciclo, 10 + 30 + 10 + 60 s e a folga do ciclo
  assert.strictEqual(lol.elos.length, 3);

  lol.elos[2].responder(OURO);
  await ciclo(UMA_HORA);

  assert.strictEqual(lol.elos.length, 3);
  assert.deepStrictEqual(
    servidor.cadastros.map((c) => [c.tier, c.division, c.lp]),
    [[null, null, null], ["GOLD", "IV", 12]]
  );
  assert.deepStrictEqual(avisos().at(-1), ["Eu#BR1", false]);
});

test("a outra forma da resposta (queues) também vale", async () => {
  const { lol, servidor, ciclo } = carregar();
  await ciclo();
  lol.elos[0].responder({ queues: [fila] });
  await ciclo();

  assert.strictEqual(servidor.cadastros.at(-1).tier, "GOLD");
});

test("formato desconhecido é elo não lido, nunca sem elo", async () => {
  for (const estranho of [{}, { queueMap: {} }, { queues: [] }, { RANKED_SOLO_5x5: fila },
    { queueMap: { RANKED_SOLO_5x5: { tier: "OBSIDIANA" } } }]) {
    const { lol, ciclo, avisos } = carregar();
    await ciclo();
    lol.elos[0].responder(estranho);
    await ciclo(33000);

    assert.strictEqual(lol.elos.length, 2, JSON.stringify(estranho));
    assert.deepStrictEqual(avisos().at(-1), ["Eu#BR1", true], JSON.stringify(estranho));
  }
});

test("E212: jogador sem elo confirmado não é perguntado de novo", async () => {
  const { lol, servidor, ciclo, avisos } = carregar();
  await ciclo();
  lol.elos[0].responder({ queueMap: { RANKED_SOLO_5x5: { tier: "NONE", division: "NA", leaguePoints: 0 } } });
  await ciclo(UMA_HORA);

  assert.strictEqual(lol.elos.length, 1);
  assert.strictEqual(servidor.cadastros.length, 1);
  assert.deepStrictEqual(avisos().at(-1), ["Eu#BR1", false]);
});

test("E212: trocar de conta na espera não grava o elo da anterior nem abre dois pedidos", async () => {
  const { lol, servidor, ciclo } = carregar();
  await ciclo();
  lol.conta = conta("Outra#BR1", "puuid-outra");
  await ciclo(3000);
  assert.strictEqual(lol.elos.length, 1, "abriu outro com o primeiro em voo");

  lol.elos[0].responder(OURO);
  await ciclo(3000);

  assert.deepStrictEqual(lol.elos.map((e) => e.caminho.split("/").at(-1)), ["puuid-eu", "puuid-outra"]);
  assert.strictEqual(lol.abertosJuntos, 1);
  assert.deepStrictEqual(servidor.cadastros.map((c) => [c.summoner_name, c.tier]), [
    ["Eu#BR1", null],
    ["Outra#BR1", null],
  ]);
});

test("E212: com o servidor fora, tenta de novo", async () => {
  const { lol, servidor, ciclo } = carregar();
  await ciclo();
  servidor.no_ar = false;
  lol.elos[0].responder(OURO);
  await ciclo();
  servidor.no_ar = true;
  await ciclo(33000);
  lol.elos[1].responder(OURO);
  await ciclo();

  assert.deepStrictEqual(servidor.cadastros.map((c) => c.tier), [null, "GOLD"]);
});
