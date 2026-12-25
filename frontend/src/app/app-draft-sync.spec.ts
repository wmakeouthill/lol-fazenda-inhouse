import { of } from 'rxjs';
import { App } from './app';

/** Métodos do App rodados sobre um estado mínimo, sem montar a aplicação inteira. */
describe('App: sincronia do draft', () => {
  const app = App.prototype as any;

  function draftApp(extra: any = {}): any {
    return Object.assign(Object.create(app), {
      inDraftPhase: true,
      inGamePhase: false,
      draftTimer: 30,
      draftData: { matchId: 7, version: 5, currentAction: 4, timeRemaining: 30, phases: [] },
      cdr: { markForCheck() { }, detectChanges() { } },
      audioService: { stopDraftMusic() { }, stopMatchFound() { } },
      addNotification() { },
      _showMatchFoundSignal: () => false,
      ...extra,
    });
  }

  it('estado mais novo passa e leva a versão', () => {
    const target = draftApp();
    target.updateDraftUpdated({ matchId: 7, version: 6, currentAction: 5 });
    expect(target.draftData.currentAction).toBe(5);
    expect(target.draftData.version).toBe(6);
  });

  it('CA7: estado velho ou repetido não volta a tela', () => {
    const target = draftApp();
    target.updateDraftUpdated({ matchId: 7, version: 5, currentAction: 1 });
    target.updateDraftUpdated({ matchId: 7, version: 3, currentAction: 2 });
    expect(target.draftData.currentAction).toBe(4);
  });

  it('evento de outra partida não mexe na atual', () => {
    const target = draftApp();
    target.updateDraftUpdated({ matchId: 6, version: 40, currentAction: 19 });
    target.updateDraftTimer({ matchId: 6, timeRemaining: 1 });
    expect(target.draftData.currentAction).toBe(4);
    expect(target.draftData.timeRemaining).toBe(30);
  });

  it('E40: os status que o servidor responde restauram a partida', async () => {
    for (const status of ['in_draft', 'in_game']) {
      const restore = jasmine.createSpy('restore').and.resolveTo();
      const target = draftApp({ inDraftPhase: false, checkAndRestoreActiveMatch: restore, _isInQueueSignal: () => false });
      await target.handleStatusChange(status, {});
      expect(restore).withContext(status).toHaveBeenCalled();
    }
  });

  const polling = (answer: any, extra: any = {}) => Object.defineProperty(draftApp({
    apiService: { getCurrentCustomSessionId: () => 'sessao', getMyActiveMatch: () => of(answer), getMatch: () => of({ status: 'cancelled' }) },
    checkAndRestoreActiveMatch: jasmine.createSpy('restore').and.resolveTo(),
    clearActiveStates: jasmine.createSpy('clear'),
    recheckQueue: jasmine.createSpy('recheck'),
    missingMatchCount: 0,
    ...extra,
  }), 'currentPlayer', { value: { gameName: 'Caio', tagLine: 'BR1', displayName: 'Caio#BR1' } }) as any;

  it('E28: no aceite, a consulta de segurança traz o draft perdido', async () => {
    const target = polling({ status: 'draft', matchId: 7 }, { inDraftPhase: false, _showMatchFoundSignal: () => true });
    await target.checkSyncStatus();
    expect(target.checkAndRestoreActiveMatch).toHaveBeenCalled();
  });

  it('E28: partida que sumiu do servidor só sai da tela na segunda confirmação', async () => {
    const target = polling(null);
    await target.checkSyncStatus();
    expect(target.clearActiveStates).not.toHaveBeenCalled();
    await target.checkSyncStatus();
    expect(target.clearActiveStates).toHaveBeenCalled();
    expect(target.currentView).toBe('queue');
    expect(target.recheckQueue).toHaveBeenCalled(); // E282
  });
});
