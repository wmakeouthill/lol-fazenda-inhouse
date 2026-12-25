import { defer, Observable, of, throwError, timer } from 'rxjs';
import { catchError, filter, map, retry } from 'rxjs/operators';
import type { ApiService } from './api';

// E415: quanto se insiste no histórico antes de pedir para a pessoa tentar de novo
const RETRIES = 4;
const WAIT_MS = 3000;

export const NO_CUSTOM_GAME =
  'O histórico do LoL não trouxe nenhuma partida personalizada. Se o jogo acabou agora, ela pode ainda não ter aparecido.';

const lolIsClosed = (error: any) => /lockfile not found|ECONNREFUSED/.test(String(error?.message));
const notInApp = (error: any) => String(error?.message).includes('só está disponível no app');

/** O que dizer quando o histórico não veio. Nunca afirma que o jogo não existe. */
export function historyProblem(error: any): string {
  if (lolIsClosed(error)) return 'O League of Legends está fechado neste PC. Abra o LoL e tente de novo.';
  if (notInApp(error)) return error.message;
  return 'O LoL ainda está carregando o histórico. Tente de novo em instantes.';
}

/** Repete enquanto o LoL não entrega; LoL fechado e fora do app saem na hora. */
const retryWhileLoading = <T>(stillWanted: () => boolean = () => true) =>
  retry<T>({
    count: RETRIES,
    delay: error => lolIsClosed(error) || notInApp(error)
      ? throwError(() => error)
      : timer(WAIT_MS).pipe(filter(stillWanted)),
  });

const EMPTY_HISTORY = new Error('histórico vazio');

/**
 * A lista inteira do histórico. Recusado ou vazio é "ainda não": pergunta de novo por uns segundos.
 * Vazio até o fim sai como lista vazia (estado vazio da tela, E289).
 */
export function recentGames(api: Pick<ApiService, 'getLCUMatchHistoryAll'>, limit = 20): Observable<any[]> {
  return defer(() => api.getLCUMatchHistoryAll(0, limit)).pipe(
    map(found => {
      if (!found.matches?.length) throw EMPTY_HISTORY;
      return found.matches as any[];
    }),
    retryWhileLoading<any[]>(),
    catchError(error => (error === EMPTY_HISTORY ? of([]) : throwError(() => error))),
  );
}

/**
 * Os jogos personalizados mais novos, com detalhe. Recusado, histórico vazio ou detalhe que falha é
 * "ainda não": pergunta de novo por uns segundos. Lista vazia na resposta = não há personalizada.
 * `stillWanted` falso durante a espera encerra sem resposta.
 */
export function recentCustomGames(
  api: Pick<ApiService, 'getLCUCustomGamesWithDetails'>,
  newest = 3,
  stillWanted: () => boolean = () => true,
): Observable<any[]> {
  let partial: any[] = [];
  return defer(() => api.getLCUCustomGamesWithDetails(20, newest)).pipe(
    map(found => {
      partial = found.matches;
      if ((!found.matches.length && found.total === 0) || found.matches.includes(null)) {
        throw new Error('histórico incompleto');
      }
      return found.matches;
    }),
    retryWhileLoading<any[]>(stillWanted),
    // um jogo antigo sem detalhe não prende a escolha; sem o mais novo, não se oferece outro
    catchError(error => (partial[0] ? of(partial.filter(Boolean)) : throwError(() => error))),
  );
}
