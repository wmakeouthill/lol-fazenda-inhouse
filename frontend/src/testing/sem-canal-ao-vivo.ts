// Fora do Electron o ApiService abre um WebSocket no mesmo endereço da página: nos testes,
// o próprio karma. O pedido ficava pendurado e derrubava o encerramento da suíte (ECONNRESET).
(window as any).WebSocket = class {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSING = 2;
  static readonly CLOSED = 3;
  readyState = 3;
  send(): void {}
  close(): void {}
};
