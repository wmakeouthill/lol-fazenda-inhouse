import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { discardPeriodicTasks, fakeAsync, TestBed, tick } from '@angular/core/testing';
import { signal } from '@angular/core';
import { of } from 'rxjs';
import { ApiService } from '../../services/api';
import { ConfirmService } from '../confirm-dialog/confirm-dialog';
import { GameInProgressComponent } from './game-in-progress';

const CARREGANDO = 'O LoL ainda está carregando o histórico. Tente de novo em instantes.';
const FECHADO = 'O League of Legends está fechado neste PC. Abra o LoL e tente de novo.';
const SEM_PERSONALIZADA =
  'O histórico do LoL não trouxe nenhuma partida personalizada. Se o jogo acabou agora, ela pode ainda não ter aparecido.';

// o que o app devolve quando o LoL recusa (a frase do IPC leva o erro do processo principal)
const erroDoApp = (texto: string) =>
  Promise.reject(new Error(`Error invoking remote method 'lcu:request': Error: ${texto}`));
const recusado = () => erroDoApp('LCU status 400: {}');
const fechado = () => erroDoApp('lockfile not found');
const historico = (...jogos: any[]) => () => Promise.resolve({ games: { games: jogos } });
const vazio = historico();
const jogo = (gameId: number) => ({ gameId, gameCreation: gameId, queueId: 0, gameType: 'CUSTOM_GAME' });
const detalhe = (gameId: number) => ({ gameId, participants: Array(10).fill({}), teams: [] });

describe('partida em andamento: histórico do LoL ainda carregando (E415)', () => {
  let antes: any;
  let lol: { getMatchHistory: jasmine.Spy; request: jasmine.Spy };

  beforeEach(() => (antes = (window as any).electronAPI));
  afterEach(() => ((window as any).electronAPI = antes));

  /** `respostas`: uma por leitura do histórico; a última se repete. */
  function tela(respostas: (() => Promise<any>)[], detalhes = (id: number) => Promise.resolve<any>(detalhe(id))) {
    lol = {
      getMatchHistory: jasmine.createSpy().and.callFake(() =>
        (respostas.length > 1 ? respostas.shift()! : respostas[0])()),
      request: jasmine.createSpy().and.callFake((rota: string) => detalhes(Number(rota.split('/').pop()))),
    };
    (window as any).electronAPI = { lcu: lol };
    const avisos = { tell: jasmine.createSpy().and.resolveTo(), dismissAll: () => {} };
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting(), { provide: ConfirmService, useValue: avisos }],
    });
    const api = TestBed.inject(ApiService);
    spyOn(api, 'isElectron').and.returnValue(true);
    const nada = {} as any;
    const cdr = { markForCheck: () => {}, detectChanges: () => {} } as any;
    const screen: any = TestBed.runInInjectionContext(
      () => new GameInProgressComponent(api, nada, nada, nada, cdr, nada, nada),
    );
    screen.gameData = signal({ matchId: 7 });
    screen.currentPlayer = signal({ gameName: 'Jog', tagLine: 'BR1', displayName: 'Jog' });
    const falas = () => avisos.tell.calls.allArgs().map((args: any[]) => args[0]);
    const escolhidos = () =>
      screen.showWinnerConfirmationModal() ? screen.customMatchesForConfirmation().map((m: any) => m.gameId) : null;
    return { api, screen, falas, escolhidos };
  }

  it('app reaberto no fim do jogo: 400, vazio, detalhe falhando e depois o jogo dão UM relato', fakeAsync(() => {
    let detalhesPedidos = 0;
    const { api, screen } = tela(
      [recusado, vazio, historico(jogo(5))],
      (id) => (detalhesPedidos++ === 0 ? recusado() : Promise.resolve(detalhe(id))),
    );
    const relato = spyOn(api, 'reportGame').and.returnValue(of({ success: true }));

    screen.startResultReport();
    tick(0);
    for (let volta = 0; volta < 8; volta++) tick(30_000);

    expect(relato.calls.count()).toBe(1);
    expect(relato.calls.mostRecent().args[2].gameId).toBe(5);
    screen.stopTimers();
    discardPeriodicTasks();
  }));

  it('escolha à mão: insiste sozinha no 400, no vazio e no detalhe que falha, e abre com o jogo', fakeAsync(() => {
    let detalhesPedidos = 0;
    const { screen, falas, escolhidos } = tela(
      [recusado, vazio, historico(jogo(5))],
      (id) => (detalhesPedidos++ === 0 ? recusado() : Promise.resolve(detalhe(id))),
    );

    void screen.retryAutoDetection();
    tick(30_000);

    expect(escolhidos()).toEqual([5]);
    expect(falas()).toEqual([]);
  }));

  for (const [caso, resposta] of [['o LoL recusa', recusado], ['o histórico vem vazio', vazio]] as const) {
    it(`escolha à mão: se ${caso} até o fim, pede para tentar em instantes, sem negar o jogo`, fakeAsync(() => {
      const { screen, falas, escolhidos } = tela([resposta]);

      void screen.retryAutoDetection();
      tick(60_000);

      expect(falas()).toEqual([CARREGANDO]);
      expect(lol.getMatchHistory.calls.count()).toBe(5);
      expect(escolhidos()).toBeNull();
      expect(screen.isAutoDetecting()).toBeFalse();
    }));
  }

  it('escolha à mão: LoL fechado tem aviso próprio e não insiste', fakeAsync(() => {
    const { screen, falas } = tela([fechado]);

    void screen.retryAutoDetection();
    tick(60_000);

    expect(falas()).toEqual([FECHADO]);
    expect(lol.getMatchHistory.calls.count()).toBe(1);
  }));

  it('escolha à mão: histórico cheio e sem personalizada diz isso, sem afirmar que o jogo não existe', fakeAsync(() => {
    const { screen, falas } = tela([historico({ gameId: 9, gameCreation: 9, queueId: 420 })]);

    void screen.retryAutoDetection();
    tick(60_000);

    expect(falas()).toEqual([SEM_PERSONALIZADA]);
    expect(lol.getMatchHistory.calls.count()).toBe(1);
  }));

  it('escolha à mão: sem o detalhe do jogo mais novo, não oferece os antigos no lugar dele', fakeAsync(() => {
    const { screen, falas, escolhidos } = tela(
      [historico(jogo(4), jogo(5))],
      (id) => (id === 5 ? recusado() : Promise.resolve(detalhe(id))),
    );

    void screen.retryAutoDetection();
    tick(60_000);

    expect(escolhidos()).toBeNull();
    expect(falas()).toEqual([CARREGANDO]);
  }));

  it('escolha à mão: um jogo antigo sem detalhe não prende a escolha do mais novo', fakeAsync(() => {
    const { screen, escolhidos } = tela(
      [historico(jogo(4), jogo(5))],
      (id) => (id === 4 ? recusado() : Promise.resolve(detalhe(id))),
    );

    void screen.retryAutoDetection();
    tick(60_000);

    expect(escolhidos()).toEqual([5]);
  }));

  const saidas: [string, (screen: any) => void][] = [
    ['fechar a tela', (screen) => screen.ngOnDestroy()],
    ['trocar de partida', (screen) => (screen.gameData = signal({ matchId: 8 }))],
  ];
  for (const [caso, sair] of saidas) {
    it(`escolha à mão: ${caso} para as tentativas e não avisa nada`, fakeAsync(() => {
      const { screen, falas, escolhidos } = tela([recusado]);

      void screen.retryAutoDetection();
      tick(4_000);
      const feitas = lol.getMatchHistory.calls.count();
      sair(screen);
      tick(60_000);

      expect(feitas).toBeGreaterThan(1);
      expect(lol.getMatchHistory.calls.count()).toBe(feitas);
      expect(falas()).toEqual([]);
      expect(escolhidos()).toBeNull();
    }));
  }
});
