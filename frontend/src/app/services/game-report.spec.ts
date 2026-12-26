import { discardPeriodicTasks, fakeAsync, tick } from '@angular/core/testing';
import { of, throwError } from 'rxjs';
import { reportAfterLeaving, reportFinishedGame } from './game-report';

describe('reportFinishedGame (E353)', () => {
  const custom = (gameId: number, gameCreation: number) =>
    ({ gameId, gameCreation, queueId: 0, gameType: 'CUSTOM_GAME' });
  const ranked = { gameId: 9, gameCreation: 999, queueId: 420, gameType: 'MATCHED_GAME' };

  function api(matches: any[], answer = of<any>({ success: true })) {
    return {
      getLCUMatchHistoryAll: jasmine.createSpy().and.returnValue(of({ success: true, matches })),
      getLCUGameDetails: jasmine.createSpy().and.callFake((id: number) => of({ gameId: id })),
      reportGame: jasmine.createSpy().and.returnValue(answer),
    };
  }

  it('manda o último jogo personalizado, uma vez só', async () => {
    const fake = api([custom(1, 100), ranked, custom(2, 200)]);
    const handled = new Set<number>();

    await reportFinishedGame(fake, 7, 'Jog#BR1', handled);
    await reportFinishedGame(fake, 7, 'Jog#BR1', handled);

    expect(fake.reportGame.calls.allArgs()).toEqual([[7, 'Jog#BR1', { gameId: 2 }, true]]);
  });

  it('não insiste num jogo que o servidor recusou', async () => {
    const fake = api([custom(1, 100)], throwError(() => ({ status: 409 })));
    const handled = new Set<number>();

    await reportFinishedGame(fake, 7, 'Jog#BR1', handled);
    await reportFinishedGame(fake, 7, 'Jog#BR1', handled);

    expect(fake.reportGame).toHaveBeenCalledTimes(1);
  });

  it('tenta de novo quando o envio falha', async () => {
    const fake = api([custom(1, 100)], throwError(() => ({ status: 0 })));
    const handled = new Set<number>();

    await expectAsync(reportFinishedGame(fake, 7, 'Jog#BR1', handled)).toBeRejected();
    await expectAsync(reportFinishedGame(fake, 7, 'Jog#BR1', handled)).toBeRejected();

    expect(fake.reportGame).toHaveBeenCalledTimes(2);
  });

  it('sem jogo personalizado no histórico não manda nada', async () => {
    const fake = api([ranked]);

    await reportFinishedGame(fake, 7, 'Jog#BR1', new Set());

    expect(fake.reportGame).not.toHaveBeenCalled();
  });
});

describe('relato depois que a tela do jogo saiu', () => {
  const jogo = { gameId: 2, gameCreation: 200, queueId: 0 };

  function api(answer: any) {
    const fake = {
      matches: [] as any[],
      getLCUMatchHistoryAll: jasmine.createSpy().and.callFake(() => of({ matches: fake.matches })),
      getLCUGameDetails: jasmine.createSpy().and.callFake((id: number) => of({ gameId: id })),
      reportGame: jasmine.createSpy().and.returnValue(of(answer)),
    };
    return fake;
  }

  it('manda o jogo quando ele aparece e para quando o servidor o usa', fakeAsync(() => {
    const fake = api({ linked: true });

    reportAfterLeaving(fake, 7, 'Jog#BR1', new Set());
    tick(60_000);
    fake.matches = [jogo];
    tick(60_000);
    const leituras = fake.getLCUMatchHistoryAll.calls.count();
    tick(600_000);

    expect(fake.reportGame.calls.allArgs()).toEqual([[7, 'Jog#BR1', { gameId: 2 }, true]]);
    expect(fake.getLCUMatchHistoryAll.calls.count()).toBe(leituras);
    discardPeriodicTasks();
  }));

  it('desiste depois de 90 minutos, mesmo com o LoL fechado', fakeAsync(() => {
    const fake = api({ linked: false });
    fake.getLCUMatchHistoryAll.and.returnValue(throwError(() => new Error('LoL fechado')));

    reportAfterLeaving(fake, 7, 'Jog#BR1', new Set());
    tick(91 * 60_000);
    const leituras = fake.getLCUMatchHistoryAll.calls.count();
    tick(600_000);

    expect(leituras).toBe(180);
    expect(fake.getLCUMatchHistoryAll.calls.count()).toBe(leituras);
  }));
});
