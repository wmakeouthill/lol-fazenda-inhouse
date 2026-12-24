/**
 * Junta um estado do draft vindo do servidor (evento, retrato ou entrada) à sessão da tela.
 * Devolve null quando o estado é velho ou repetido (RF4): a tela não muda.
 */
export function mergeDraftState(session: any, state: any): any | null {
  if (!state) return null;

  const matchId = state.matchId ?? state.id;
  const sameMatch = !!session && (matchId === undefined || Number(matchId) === Number(session.matchId));
  const known = sameMatch ? session.version : undefined;
  if (typeof known === 'number' && !(state.version > known)) return null;

  const old = sameMatch ? session : {};
  const actions = state.phases?.length ? state.phases : state.actions?.length ? state.actions : old.phases ?? [];
  const team = (players: any, teamIndex: number) =>
    players?.map((p: any) => ({ ...p, summonerName: p.summonerName || p.name, teamIndex }));
  const pick = (...lists: any[]) => lists.find((list) => list?.length);

  return {
    ...old,
    ...state,
    matchId: Number(matchId ?? old.matchId),
    id: Number(matchId ?? old.matchId),
    phases: actions,
    actions,
    currentAction: state.currentAction ?? state.currentIndex ?? old.currentAction ?? 0,
    currentPlayer: 'currentPlayer' in state ? state.currentPlayer : old.currentPlayer,
    blueTeam: pick(team(state.teams?.blue?.players, 1), team(state.blueTeam, 1), team(state.team1, 1), old.blueTeam) ?? [],
    redTeam: pick(team(state.teams?.red?.players, 2), team(state.redTeam, 2), team(state.team2, 2), old.redTeam) ?? [],
    teams: state.teams ?? old.teams,
  };
}

/** Mesma regra de nome do servidor (`normalize_identity`). */
export function sameName(a: unknown, b: unknown): boolean {
  const normalize = (value: unknown) => String(value ?? '').trim().toLowerCase().replaceAll(' ', '');
  return !!normalize(a) && normalize(a) === normalize(b);
}
