import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { of, throwError } from 'rxjs';
import { App } from './app';
import { ApiService } from './services/api';

const ana = { id: 1, gameName: 'Ana', tagLine: 'BR1', displayName: 'Ana#BR1', summonerName: 'Ana#BR1' };
const assenta = () => new Promise((resolver) => setTimeout(resolver));
const semRede = () => throwError(() => Object.assign(new Error('Sem conexão com o servidor.'), { status: 0 }));

describe('Partida que acabou sem a tela saber (E300)', () => {
  let onerror: OnErrorEventHandler;
  let onrejection: typeof window.onunhandledrejection;

  beforeEach(async () => {
    onerror = window.onerror;
    onrejection = window.onunhandledrejection;
    spyOn(App.prototype as any, 'initializeAppSequence').and.resolveTo();
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    }).compileComponents();
  });

  afterEach(() => {
    window.onerror = onerror;
    window.onunhandledrejection = onrejection;
    delete (window as any).electronAPI;
    sessionStorage.removeItem('trocandoConta');
    document.querySelectorAll('app-confirm-dialog').forEach((aberto) => aberto.parentElement?.remove());
  });

  const caixa = () => document.querySelector('.confirm-dialog');

  /** O app no jogo da partida 7, com o servidor respondendo o que o teste mandar. */
  function noJogo() {
    const app = TestBed.createComponent(App).componentInstance as any;
    const api = TestBed.inject(ApiService);
    spyOn(api, 'getCurrentCustomSessionId').and.returnValue('s');
    const ativa = spyOn(api, 'getMyActiveMatch').and.returnValue(of(null));
    const gravada = spyOn(api, 'getMatch').and.returnValue(of({ id: 7, status: 'cancelled' }));
    const aviso = spyOn(app, 'addNotification');
    spyOn(api, 'checkSyncStatus').and.returnValue(of({ status: 'none' })); // sem partida na tela, o app pergunta aqui
    app.currentPlayer = ana;
    app.gameData = { matchId: 7 };
    app.inGamePhase = true;
    return { app, ativa, gravada, aviso };
  }

  it('cancelada sem rede: sai na segunda resposta sem partida', async () => {
    const { app, ativa, aviso } = noJogo();
    ativa.and.returnValue(semRede());
    for (let volta = 0; volta < 3; volta++) await app.checkSyncStatus();
    expect(app.inGamePhase).withContext('erro de rede não é resposta').toBeTrue();

    ativa.and.returnValue(of(null));
    await app.checkSyncStatus();
    expect(app.inGamePhase).withContext('uma resposta só não basta').toBeTrue();
    await app.checkSyncStatus();

    expect(app.inGamePhase).toBeFalse();
    expect(app.gameData).toBeNull();
    expect(app.currentView).toBe('queue');
    expect(aviso).toHaveBeenCalledOnceWith('warning', 'Partida cancelada', 'A partida foi cancelada.');
  });

  const nadaNaTela = (app: any) => {
    expect(app.inGamePhase).toBeFalse();
    expect(app.inDraftPhase).toBeFalse();
    expect(app._showMatchFoundSignal()).toBeFalse();
    expect(app.gameData).toBeNull();
  };

  for (const [caso, registro, fim] of [
    ['cancelada', { id: 7, status: 'cancelled' }, ['warning', 'Partida cancelada', 'A partida foi cancelada.']],
    ['terminada com vencedor', { id: 7, status: 'completed', winnerTeam: 1 }, ['info', 'Partida encerrada', 'A partida terminou.']],
  ] as const) {
    it(`cai a rede, a partida é ${caso}, a rede volta: sai e nada reaparece ao recarregar nem ao trocar de conta`, async () => {
      const { app, ativa, gravada, aviso } = noJogo();
      const esquecer = jasmine.createSpy('forgetCriticalEvent');
      (window as any).electronAPI = { forgetCriticalEvent: esquecer };
      gravada.and.returnValue(of(registro));

      ativa.and.returnValue(semRede());
      await app.checkSyncStatus();
      await app.checkSyncStatus();
      expect(app.inGamePhase).toBeTrue();

      ativa.and.returnValue(of(null));
      await app.checkSyncStatus();
      await app.checkSyncStatus();
      nadaNaTela(app);
      expect(aviso.calls.allArgs()).toEqual([[...fim]]);
      expect(esquecer).toHaveBeenCalledOnceWith(7);

      const recarregada = TestBed.createComponent(App).componentInstance as any;
      recarregada.currentPlayer = ana;
      await recarregada.checkAndRestoreActiveMatch();
      await recarregada.checkSyncStatus();
      nadaNaTela(recarregada);

      // trocar de conta recarrega a tela; a outra conta também não vê a partida
      const recarregar = spyOn(recarregada, 'reloadApp');
      recarregada.showAccount({ situacao: 'aceita', summonerName: 'Bia#BR1' });
      expect(recarregar).toHaveBeenCalled();
      const daBia = TestBed.createComponent(App).componentInstance as any;
      daBia.currentPlayer = { ...ana, gameName: 'Bia', displayName: 'Bia#BR1', summonerName: 'Bia#BR1' };
      await daBia.checkAndRestoreActiveMatch();
      nadaNaTela(daBia);

    });
  }

  it('a tela que conclui que não há partida manda o app esquecer o aviso guardado (E301)', async () => {
    const { app } = noJogo();
    const esquecer = jasmine.createSpy('forgetCriticalEvent');
    (window as any).electronAPI = { forgetCriticalEvent: esquecer };

    await app.checkSyncStatus();
    await app.checkSyncStatus();

    expect(esquecer).toHaveBeenCalledOnceWith(7);
  });

  it('com a janela de cancelar aberta, ela fecha junto', async () => {
    const { app } = noJogo();
    const resposta = app.confirmation.ask('Cancelar?', 'Cancelar partida', 'Voltar', 7);

    await app.checkSyncStatus();
    await app.checkSyncStatus();
    app.ngDoCheck();
    await assenta();

    expect(caixa()).toBeNull();
    expect(await resposta).toBeFalse();
    expect(app.inGamePhase).toBeFalse();
  });

  it('partida viva: não reinicia o relógio, o voto nem a janela', async () => {
    const { app, ativa } = noJogo();
    const tela = { matchId: '7', startTime: new Date(), votos: { Ana: 'blue' } };
    app.gameData = tela;
    ativa.and.returnValue(of({ id: 7, matchId: 7, status: 'in_progress', teams: {} }));
    const resposta = app.confirmation.ask('Cancelar?', 'Cancelar partida', 'Voltar', 7);

    await app.checkSyncStatus();
    await app.checkSyncStatus();
    app.ngDoCheck();
    await assenta();

    expect(app.gameData).toBe(tela);
    expect(caixa()).not.toBeNull();
    document.querySelector<HTMLButtonElement>('.confirm-dialog button.dismiss')!.click();
    await resposta;
  });

  it('terminada: sai sem dizer que foi cancelada', async () => {
    const { app, gravada, aviso } = noJogo();
    gravada.and.returnValue(of({ id: 7, status: 'completed' }));

    await app.checkSyncStatus();
    await app.checkSyncStatus();

    expect(app.inGamePhase).toBeFalse();
    expect(app.currentView).toBe('queue');
    expect(aviso).toHaveBeenCalledOnceWith('info', 'Partida encerrada', 'A partida terminou.');
  });

  it('sem conseguir ler a partida, fica; apagada (404), sai', async () => {
    const { app, gravada } = noJogo();
    gravada.and.returnValue(semRede());
    await app.checkSyncStatus();
    await app.checkSyncStatus();
    expect(app.inGamePhase).toBeTrue();

    gravada.and.returnValue(throwError(() => Object.assign(new Error('não encontrada'), { status: 404 })));
    await app.checkSyncStatus();
    expect(app.inGamePhase).toBeFalse();
  });

  it('partida que o servidor ainda diz viva não sai da tela', async () => {
    const { app, gravada } = noJogo();
    gravada.and.returnValue(of({ id: 7, status: 'in_progress' }));

    for (let volta = 0; volta < 4; volta++) await app.checkSyncStatus();

    expect(app.inGamePhase).toBeTrue();
  });

  it('o servidor já está em outra partida: a velha sai da tela', async () => {
    const { app, ativa } = noJogo();
    ativa.and.returnValue(of({ id: 8, matchId: 8, status: 'accepting', secondsRemaining: 20, teams: { blue: { players: [ana] }, red: { players: [] } } }));

    await app.checkSyncStatus();

    expect(app.inGamePhase).toBeFalse();
    expect(app.gameData).toBeNull();
    expect(app.matchFoundData?.matchId).toBe(8);
  });
});
