/** A forma em que dois nomes são comparados: caixa, espaços e acento composto não mudam quem é. */
export function nameKey(value: unknown): string {
  return String(value ?? '').normalize('NFC').toLowerCase().replaceAll('ς', 'σ').replaceAll(/\s+/g, '');
}

/** Mesma pessoa pelo nome inteiro; a tag só é ignorada quando um dos lados não a tem. */
export function sameName(a: unknown, b: unknown): boolean {
  const x = nameKey(a);
  const y = nameKey(b);
  if (!x || !y) return false;
  if (x.includes('#') && y.includes('#')) return x === y;
  return x.split('#')[0] === y.split('#')[0];
}

/** Nome completo (`jogo#tag`) de um jogador, venha como vier. */
export function fullName(player: any): string {
  if (!player) return '';
  if (typeof player === 'string') return player;
  const name = player.gameName ?? player.riotIdGameName;
  const tag = player.tagLine ?? player.riotIdTagline;
  if (name && tag && !String(name).includes('#')) return `${name}#${tag}`;
  return player.summonerName || player.displayName || player.name || '';
}

// Cabeçalho HTTP só leva Latin-1; o servidor decodifica o prefixo utf-8''.
export function headerName(name: string): string {
  return /[^\x00-\xff]/.test(name) ? `utf-8''${encodeURIComponent(name)}` : name;
}

export function plainName(header: string): string {
  return header.startsWith("utf-8''") ? decodeURIComponent(header.slice(7)) : header;
}
