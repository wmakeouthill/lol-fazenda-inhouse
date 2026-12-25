/**
 * Discord IPC Client
 *
 * Conecta ao cliente Discord local via named pipe (Windows) ou socket Unix (Linux/Mac).
 * Faz handshake para obter o usuário Discord atualmente logado — o mesmo mecanismo
 * usado por jogos para mostrar rich presence.
 *
 * Não requer OAuth, não abre janelas, totalmente transparente pro usuário.
 * Requer que o Discord esteja aberto na máquina.
 *
 * Protocolo:
 *   Frame = [op: uint32 LE][len: uint32 LE][payload: JSON string]
 *   Op 0 = HANDSHAKE, Op 1 = FRAME, Op 2 = PING, Op 3 = PONG, Op 4 = CLOSE
 */

const net = require("net");
const { EventEmitter } = require("events");

const OP_HANDSHAKE = 0;
const OP_FRAME = 1;
const OP_CLOSE = 4;

/**
 * Retorna o caminho do socket Discord IPC.
 * Tenta discord-ipc-0 até discord-ipc-9 (Discord pode estar em qualquer um).
 */
function getIpcPath(index = 0) {
  if (process.platform === "win32") {
    return `\\\\?\\pipe\\discord-ipc-${index}`;
  }
  const tmpDir =
    process.env.XDG_RUNTIME_DIR ||
    process.env.TMPDIR ||
    process.env.TMP ||
    process.env.TEMP ||
    "/tmp";
  return `${tmpDir}/discord-ipc-${index}`;
}

/**
 * Monta um frame IPC do Discord.
 * @param {number} op
 * @param {object} payload
 * @returns {Buffer}
 */
function encodeFrame(op, payload) {
  const json = JSON.stringify(payload);
  const buf = Buffer.alloc(8 + Buffer.byteLength(json));
  buf.writeUInt32LE(op, 0);
  buf.writeUInt32LE(Buffer.byteLength(json), 4);
  buf.write(json, 8);
  return buf;
}

/**
 * Decodifica frames recebidos do socket (pode chegar em chunks).
 * Retorna lista de { op, payload } decodificados.
 * @param {Buffer} buf
 * @returns {{ op: number, payload: object }[]}
 */
function decodeFrames(buf) {
  const frames = [];
  let offset = 0;
  while (offset + 8 <= buf.length) {
    const op = buf.readUInt32LE(offset);
    const len = buf.readUInt32LE(offset + 4);
    if (offset + 8 + len > buf.length) break; // frame incompleto
    const json = buf.slice(offset + 8, offset + 8 + len).toString();
    try {
      frames.push({ op, payload: JSON.parse(json) });
    } catch (_) {
      // frame malformado — ignora
    }
    offset += 8 + len;
  }
  return frames;
}

class DiscordIpcClient extends EventEmitter {
  /**
   * @param {string} clientId - Application ID do bot Discord (visible no Developer Portal)
   */
  constructor(clientId) {
    super();
    this.clientId = clientId;
    this.socket = null;
    this._buf = Buffer.alloc(0);
    this._connected = false;
    this._user = null;
    this._trying = null; // canal ainda sem resposta
    this._stopped = false;
  }

  /** Usuário Discord logado, ou null se não conectado ainda. */
  get user() {
    return this._user;
  }

  get isConnected() {
    return this._connected;
  }

  /**
   * Tenta conectar ao Discord IPC, testando pipes de 0 a 9.
   * Resolve com o usuário Discord logado, ou rejeita se Discord não estiver aberto.
   * @returns {Promise<{id: string, username: string, discriminator: string}>}
   */
  connect() {
    return new Promise((resolve, reject) => {
      this._tryConnect(0, resolve, reject);
    });
  }

  _tryConnect(index, resolve, reject, closed = true) {
    if (this._stopped) return;
    if (index > 9) {
      // fechado só quando os dez pipes não existem: ocupado, negado ou lento é outra coisa (E323)
      reject(Object.assign(new Error("Discord não encontrado (pipes 0-9 testados)"), { closed }));
      return;
    }

    const pipePath = getIpcPath(index);
    const socket = net.createConnection(pipePath);
    this._trying = socket;
    socket.setTimeout(2000);

    socket.once("connect", () => {
      socket.setTimeout(0);
      this.socket = socket;
      this._connected = true;
      this._buf = Buffer.alloc(0);

      socket.on("data", (chunk) => this._onData(chunk));
      socket.on("close", () => this._onClose());
      socket.on("error", (err) => {
        this._connected = false;
        this.emit("error", err);
      });

      // Handshake: identifica o app e recebe o usuário logado
      this._send(OP_HANDSHAKE, { v: 1, client_id: this.clientId });
    });

    socket.once("timeout", () => {
      socket.destroy();
      this._tryConnect(index + 1, resolve, reject, false);
    });

    socket.once("error", (err) => {
      socket.destroy();
      this._tryConnect(index + 1, resolve, reject, closed && err.code === "ENOENT");
    });

    // Guarda resolve/reject para usar quando o READY chegar
    this._pendingReady = { resolve, reject };
  }

  _send(op, payload) {
    if (!this.socket || !this._connected) return;
    this.socket.write(encodeFrame(op, payload));
  }

  _onData(chunk) {
    this._buf = Buffer.concat([this._buf, chunk]);
    const frames = decodeFrames(this._buf);
    // Ajusta buffer para bytes não consumidos
    let consumed = 0;
    for (const { op, payload } of frames) {
      consumed += 8 + Buffer.byteLength(JSON.stringify(payload));
      this._handleFrame(op, payload);
    }
    if (consumed > 0) {
      this._buf = this._buf.slice(consumed);
    }
  }

  _handleFrame(op, payload) {
    if (op === OP_CLOSE) {
      this._onClose();
      return;
    }

    if (op !== OP_FRAME) return;

    // READY: Discord enviou o usuário logado após o handshake
    if (payload.evt === "READY" && payload.data && payload.data.user) {
      const user = payload.data.user;
      this._user = {
        id: user.id,
        username: user.username,
        discriminator: user.discriminator || "0",
        globalName: user.global_name || user.username,
      };
      this.emit("ready", this._user);

      if (this._pendingReady) {
        this._pendingReady.resolve(this._user);
        this._pendingReady = null;
      }
      return;
    }

    // ERROR durante handshake
    if (payload.evt === "ERROR") {
      const err = new Error(payload.data?.message || "Discord IPC error");
      this.emit("error", err);
      if (this._pendingReady) {
        this._pendingReady.reject(err);
        this._pendingReady = null;
      }
    }
  }

  _onClose() {
    this._connected = false;
    this._user = null;
    this.emit("disconnected");
    if (this._pendingReady) {
      this._pendingReady.reject(new Error("Discord IPC fechou antes do READY"));
      this._pendingReady = null;
    }
  }

  disconnect() {
    this._stopped = true; // nenhuma tentativa nova começa
    if (this.socket) {
      try {
        this._send(OP_CLOSE, {});
        this.socket.destroy();
      } catch (_) {}
      this.socket = null;
    }
    this._trying?.destroy(); // depois do aviso de fim, se for o mesmo canal
    this._connected = false;
    this._user = null;
  }
}

module.exports = { DiscordIpcClient };
