import { fullName, sameName } from './names';

/** Partida da casa vista por um jogador, só com o que o servidor manda: sem dado, `null` (E330). */
export function customMatchResult(match: any, player: any): {
  won: boolean | null;
  lpChange: number | null;
  participant: any | null;
} {
  const me = fullName(player);
  const isMe = (entry: any) => sameName(fullName(entry), me) || sameName(entry?.summonerName, me);
  const draft = parsed(match.pickBanData ?? match.pick_ban_data);
  const participant =
    (parsed(match.participantsData ?? match.participants_data) ?? []).find?.(isMe)
    ?? [...(draft?.teams?.blue?.players ?? []), ...(draft?.teams?.red?.players ?? [])].find(isMe)
    ?? null;

  const inTeam = (names: unknown) => Array.isArray(names) && names.some(name => sameName(name, me));
  let team: number | null = null;
  if (inTeam(match.team1_players ?? match.team1Players ?? match.team1)) team = 1;
  else if (inTeam(match.team2_players ?? match.team2Players ?? match.team2)) team = 2;
  else if (participant?.teamId) team = Number(participant.teamId) === 200 ? 2 : 1;

  const winner = winnerTeamNumber(match.winnerTeam ?? match.winner_team);
  const changes = parsed(match.lpChanges ?? match.lp_changes) ?? {};
  const mine = Object.keys(changes).find(name => sameName(name, me));
  return {
    won: winner && team ? winner === team : null,
    lpChange: mine === undefined ? null : Number(changes[mine]),
    participant,
  };
}

/** Nome de campeão que o servidor gravou; '' quando não há ou é só o número ("32", "Champion 32"). */
export function writtenChampionName(participant: any): string {
  const name = String(participant?.championName ?? '').trim();
  return /^(champion[ _]?)?\d*$/i.test(name) ? '' : name;
}

/** 1 é o azul, 2 o vermelho; `null` quando o servidor não diz. */
export function winnerTeamNumber(value: unknown): 1 | 2 | null {
  if (value === 'team1' || value === 'blue' || value === 1 || value === '1') return 1;
  if (value === 'team2' || value === 'red' || value === 2 || value === '2') return 2;
  return null;
}

function parsed(value: any): any {
  if (typeof value !== 'string') return value ?? null;
  try {
    return JSON.parse(value);
  } catch {
    return null;
  }
}
