import { fakeAsync, TestBed, tick, discardPeriodicTasks } from '@angular/core/testing';
import { signal } from '@angular/core';
import { of } from 'rxjs';
import { ApiService } from '../../services/api';
import { ConfirmService } from '../confirm-dialog/confirm-dialog';
import { GameInProgressComponent } from './game-in-progress';

describe('partida em andamento: relato do fim do jogo (E353)', () => {
  function tela(inApp: boolean) {
    const avisos = { tell: jasmine.createSpy().and.resolveTo() };
    const api = {
      isElectron: () => inApp,
      getLCUMatchHistoryAll: jasmine.createSpy().and.returnValue(of({ matches: [] })),
      getLCUGameDetails: jasmine.createSpy().and.callFake((id: number) => of({ gameId: id })),
      reportGame: jasmine.createSpy().and.returnValue(of({ success: true })),
    };
    TestBed.configureTestingModule({ providers: [{ provide: ConfirmService, useValue: avisos }] });
    const none = {} as any;
    const screen: any = TestBed.runInInjectionContext(
      () => new GameInProgressComponent(api as any, none, none, none, none, none),
    );
    screen.gameData = signal({ matchId: 7 });
    screen.currentPlayer = signal({ gameName: 'Jog', tagLine: 'BR1', displayName: 'Jog' });
    return { api, screen, avisos };
  }

  it('dentro do app, quando o jogo aparece no histórico o relato sai sozinho', fakeAsync(() => {
    const { api, screen } = tela(true);

    screen.startResultReport();
    tick(0);
    const antes = api.reportGame.calls.count();
    api.getLCUMatchHistoryAll.and.returnValue(
      of({ matches: [{ gameId: 5, gameCreation: 1, queueId: 0 }] }),
    );
    tick(60_000);

    expect(antes).toBe(0);
    expect(api.reportGame.calls.allArgs()).toEqual([[7, 'Jog#BR1', { gameId: 5 }, true]]);
    screen.stopTimers();
    discardPeriodicTasks();
  }));

  it('avisa quando há relatos de sobra e mesmo assim a partida não encerra', fakeAsync(() => {
    const { api, screen, avisos } = tela(true);
    api.getLCUMatchHistoryAll.and.returnValue(
      of({ matches: [{ gameId: 5, gameCreation: 1, queueId: 0 }] }),
    );
    api.reportGame.and.returnValue(
      of({ hasConsensus: true, linked: false, linkReason: 'Os relatos do jogo não batem' }),
    );

    screen.startResultReport();
    tick(90_000);

    expect(avisos.tell.calls.allArgs()).toEqual([['Os relatos do jogo não batem', 7]]);
    screen.stopTimers();
    discardPeriodicTasks();
  }));

  it('a tela sai antes de o jogo acabar (voto à mão): o relato ainda vai, sem aviso', fakeAsync(() => {
    const { api, screen, avisos } = tela(true);

    screen.startResultReport();
    tick(0);
    screen.gameData = signal(null);
    screen.ngOnDestroy();
    api.getLCUMatchHistoryAll.and.returnValue(
      of({ matches: [{ gameId: 5, gameCreation: 1, queueId: 0 }] }),
    );
    api.reportGame.and.returnValue(
      of({ hasConsensus: true, linked: false, linkReason: 'Os relatos do jogo não batem' }),
    );
    tick(60_000);

    expect(api.reportGame.calls.allArgs()).toEqual([[7, 'Jog#BR1', { gameId: 5 }, true]]);
    expect(avisos.tell).not.toHaveBeenCalled();
    discardPeriodicTasks();
  }));

  it('no navegador não lê o LoL', fakeAsync(() => {
    const { api, screen } = tela(false);

    screen.startResultReport();
    tick(60_000);

    expect(api.getLCUMatchHistoryAll).not.toHaveBeenCalled();
  }));
});

describe('partida em andamento: sobras removidas (E409)', () => {
  it('não há declaração de vencedor sem uso nem rota do LoL que o servidor não tem', () => {
    const tela = GameInProgressComponent.prototype as any;
    expect([tela.declareWinner, tela.confirmWinner, tela.toggleLCUDetection]).toEqual([
      undefined, undefined, undefined,
    ]);
    expect((ApiService.prototype as any).getCurrentGame).toBeUndefined();
  });
});
