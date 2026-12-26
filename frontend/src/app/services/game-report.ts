import { catchError, EMPTY, exhaustMap, firstValueFrom, from, Subscription, take, takeWhile, timer } from 'rxjs';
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

/** De quanto em quanto tempo o app procura o jogo acabado no histórico do LoL. */
export const REPORT_EVERY_MS = 30_000;
// 90 minutos: o voto à mão pode fechar a partida antes de o jogo do LoL acabar
const TRIES_AFTER_LEAVING = 180;

/** A tela do jogo saiu: o relato segue sozinho, sem aviso, até o servidor usar o jogo ou o prazo acabar. */
export function reportAfterLeaving(
  api: ReportApi,
  matchId: number,
  summonerName: string,
  handled: Set<number>,
): Subscription {
  return timer(REPORT_EVERY_MS, REPORT_EVERY_MS).pipe(
    take(TRIES_AFTER_LEAVING),
    exhaustMap(() => from(reportFinishedGame(api, matchId, summonerName, handled)).pipe(catchError(() => EMPTY))),
    takeWhile(answer => !answer?.linked),
  ).subscribe();
}
