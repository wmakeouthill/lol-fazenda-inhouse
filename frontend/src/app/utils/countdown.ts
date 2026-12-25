/** Contagem pelo relógio: janela em segundo plano ou PC que dormiu não atrasam os segundos. */
export function countdown(seconds: number, tick: (left: number) => void): number {
  const deadline = Date.now() + seconds * 1000;
  const id = globalThis.window.setInterval(() => {
    const left = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
    tick(left);
    if (left === 0) clearInterval(id);
  }, 1000);
  return id;
}
