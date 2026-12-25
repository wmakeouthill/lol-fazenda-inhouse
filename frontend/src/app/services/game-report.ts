import { firstValueFrom } from 'rxjs';
import type { ApiService } from './api';

type ReportApi = Pick<ApiService, 'getLCUMatchHistoryAll' | 'getLCUGameDetails' | 'reportGame'>;

/**
 * Manda o relato do último jogo personalizado do histórico do LoL, sem ninguém clicar (E353).
 * `handled` guarda o que o servidor já recebeu ou recusou. Quem decide se serve é o servidor.
 */
export async function reportFinishedGame(
  api: ReportApi,
  matchId: number,
  summonerName: string,
  handled: Set<number>,
): Promise<any> {
  const history: any = await firstValueFrom(api.getLCUMatchHistoryAll(0, 20));
  const latest = (history?.matches ?? [])
    .filter((game: any) => game.queueId === 0 || game.gameType === 'CUSTOM_GAME')
    .sort((a: any, b: any) => b.gameCreation - a.gameCreation)[0];
  if (!latest || handled.has(latest.gameId)) return;

  const game = await firstValueFrom(api.getLCUGameDetails(latest.gameId));
  let answer: any;
  try {
    answer = await firstValueFrom(api.reportGame(matchId, summonerName, game, true));
  } catch (error: any) {
    if (error?.status !== 409) throw error;
  }
  handled.add(latest.gameId);
  return answer;
}
