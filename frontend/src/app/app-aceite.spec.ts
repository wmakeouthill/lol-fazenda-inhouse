import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { of, throwError } from 'rxjs';
import { App } from './app';
import { DraftPickBanComponent } from './components/draft/draft-pick-ban';
import { MatchFoundComponent } from './components/match-found/match-found';
import { ApiService } from './services/api';
import { ElectronEventsService } from './services/electron-events.service';
import { nameHeaderInterceptor } from './utils/name-header.interceptor';

const eu = { id: 1, gameName: 'Ana', tagLine: 'BR1', displayName: 'Ana#BR1', summonerName: 'Ana#BR1' };

/** Partida como o servidor manda: 2 jogadores bastam para o que se mede aqui. */
const partida = (extra: Record<string, unknown> = {}) => ({
  matchId: 7,
  teams: {
    blue: { players: [{ summonerName: 'Ana#BR1' }] },
    red: { players: [{ summonerName: 'Bia#BR1' }] },
  },
  ...extra,
});

describe('Aceite, cancelamento e contadores', () => {
  let onerror: OnErrorEventHandler;
  let onrejection: typeof window.onunhandledrejection;
  const inicio = new Date('2026-12-24T12:00:00Z');

  beforeEach(async () => {
    onerror = window.onerror;
    onrejection = window.onunhandledrejection;
    spyOn(App.prototype as any, 'initializeAppSequence').and.resolveTo();
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [provideHttpClient(withInterceptors([nameHeaderInterceptor])), provideHttpClientTesting()],
    }).compileComponents();
    jasmine.clock().install();
    jasmine.clock().mockDate(inicio);
  });

  afterEach(() => {
    jasmine.clock().uninstall();
    window.onerror = onerror;
    window.onunhandledrejection = onrejection;
  });

  const novoApp = () => {
    const app = TestBed.createComponent(App).componentInstance as any;
    app.currentPlayer = eu;
    return app;
  };

  const janela = (extra: Record<string, unknown> = {}) => {
    const fixture = TestBed.createComponent(MatchFoundComponent);
    const tela = fixture.nativeElement as HTMLElement;
    const mostrar = (dados: any) => {
      fixture.componentRef.setInput('matchData', dados);
      fixture.detectChanges();
    };
    fixture.componentRef.setInput('isVisible', true);
    mostrar(partida({ phase: 'match_found', acceptanceTimer: 30, ...extra }));
    const passar = (ms: number) => {
      jasmine.clock().tick(ms);
      fixture.detectChanges();
    };
    const botoes = () => [...tela.querySelectorAll<HTMLButtonElement>('.action-buttons button')];
    return { fixture, tela, mostrar, passar, botoes, componente: fixture.componentInstance };
  };

  it('E399: tempo restante zero continua zero na tela do aceite', () => {
    const app = novoApp();
    app.handleMatchFound({ data: partida({ secondsRemaining: 12 }) });

    app.handleBackendMessage({ type: 'acceptance_timer', matchId: 7, secondsRemaining: 0 });

    expect(app.matchFoundData.acceptanceTimer).toBe(0);
  });

  it('E397: aviso de aceite que chega depois do cancelamento não abre contagem; a partida seguinte abre', () => {
    const app = novoApp();
    app.handleCancelled({ matchId: 7 });

    app.handleMatchFound({ data: partida({ secondsRemaining: 30 }) });
    expect(app._showMatchFoundSignal()).toBeFalse();

    app.handleMatchFound({ data: partida({ matchId: 8, secondsRemaining: 30 }) });
    expect(app._showMatchFoundSignal()).toBeTrue();
  });

  it('E73: a contagem não congela ao clicar; com o pedido no ar os botões travam', () => {
    const { fixture, passar, botoes, componente } = janela();
    botoes()[0].click();
    passar(3000);
    expect(componente.acceptTimeLeft()).toBe(27);

    fixture.componentRef.setInput('responseState', 'sending');
    fixture.detectChanges();
    expect(botoes().map((b) => b.disabled)).toEqual([true, true]);

    fixture.componentRef.setInput('responseState', 'idle');
    fixture.detectChanges();
    expect(botoes().map((b) => b.disabled)).toEqual([false, false]);
    fixture.destroy();
  });

  it('E73: quem já aceitou vê que aceitou e não pode responder de novo', () => {
    const { fixture, mostrar, botoes } = janela();
    mostrar(partida({
      phase: 'match_found',
      acceptanceTimer: 30,
      teams: { blue: { players: [{ summonerName: 'Ana#BR1', isCurrentUser: true, acceptanceStatus: 'accepted' }] }, red: { players: [] } },
    }));
    expect(botoes().map((b) => b.disabled)).toEqual([true, true]);
    expect(botoes()[0].textContent).toContain('Aceito');
    fixture.destroy();
  });

  it('E287: sem conexão e com o prazo vencido, os botões desligam e a janela diz que caiu', () => {
    const { fixture, tela, passar, botoes } = janela();
    fixture.componentRef.setInput('offline', true);
    fixture.detectChanges();
    // com tempo sobrando dá para tentar: a rede pode voltar
    expect(botoes().map((b) => b.disabled)).toEqual([false, false]);

    passar(31000);

    expect(botoes().map((b) => b.disabled)).toEqual([true, true]);
    expect(tela.querySelector('.timer-message')!.textContent).toContain('A conexão caiu');
    fixture.componentRef.setInput('offline', false);
    fixture.detectChanges();
    expect(tela.querySelector('.timer-message')!.textContent).toContain('0s para aceitar');
    fixture.destroy();
  });

  it('E73: aceitar e recusar mandam um pedido só, e a falha libera os botões', async () => {
    const app = novoApp();
    const controle = TestBed.inject(HttpTestingController);
    app.handleMatchFound({ data: partida() });
    const pedidos = () => controle.match((r) => /match\/(accept|decline)$/.test(r.url));

    const primeiro = app.acceptMatch();
    void app.acceptMatch();
    void app.declineMatch();
    const enviados = pedidos();
    expect(enviados.map((p) => p.request.url.split('/').pop())).toEqual(['accept']);
    expect(app.matchResponse).toBe('sending');

    enviados[0].flush({ detail: 'Erro interno' }, { status: 500, statusText: 'x' });
    await primeiro;
    expect(app.matchResponse).toBe('idle');

    const segundo = app.acceptMatch();
    pedidos()[0].flush({});
    await segundo;
    expect(app.matchResponse).toBe('accepted');

    // partida nova começa liberada
    app.handleMatchFound({ data: partida({ matchId: 8 }) });
    expect(app.matchResponse).toBe('idle');
  });

  it('E74: partida achada com aceites já dados mostra a conta e o tempo que falta', () => {
    const app = novoApp();
    app.handleMatchFound({ data: partida({ acceptedPlayers: ['Bia#BR1'], acceptedCount: 1, secondsRemaining: 12 }) });

    expect(app.matchFoundData.acceptanceTimer).toBe(12);
    expect(app.matchFoundData.acceptedCount).toBe(1);
    expect(app.matchFoundData.teams.red.players[0].acceptanceStatus).toBe('accepted');
    expect(app.matchFoundData.teams.blue.players[0].acceptanceStatus).toBe('pending');
    expect(app.matchFoundData.teams.blue.players[0].isCurrentUser).toBeTrue();
  });

  it('E74: restaurar a partida ao reabrir usa o retrato do servidor', async () => {
    const app = novoApp();
    spyOn(TestBed.inject(ApiService), 'getMyActiveMatch').and.returnValue(
      of(partida({ id: 7, status: 'accepting', acceptedPlayers: ['Ana#BR1'], acceptedCount: 1, secondsRemaining: 12 }))
    );

    await app.checkAndRestoreActiveMatch();

    expect(app.matchFoundData.acceptanceTimer).toBe(12);
    expect(app.matchFoundData.acceptedCount).toBe(1);
    expect(app.matchResponse).toBe('accepted');
    // sem a fase, a janela restaurada ficava sem os botões
    expect(app.matchFoundData.phase).toBe('match_found');
  });

  it('E74: aceite perdido na queda do canal volta pela conferência periódica', async () => {
    const app = novoApp();
    app.handleMatchFound({ data: partida() });
    spyOn(TestBed.inject(ApiService), 'getCurrentCustomSessionId').and.returnValue('s');
    spyOn(TestBed.inject(ApiService), 'getMyActiveMatch').and.returnValue(
      of(partida({ id: 7, status: 'accepting', acceptedPlayers: ['Ana#BR1', 'Bia#BR1'], acceptedCount: 2, secondsRemaining: 9 }))
    );

    await app.reconcileActiveMatch();

    expect(app.matchFoundData.acceptedCount).toBe(2);
    expect(app.matchFoundData.totalPlayers).toBe(10);
    expect(app.matchFoundData.acceptanceTimer).toBe(9);
    expect(app.matchResponse).toBe('accepted');
  });

  it('E78: cancelamento de outra partida é ignorado; o desta explica o motivo', () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    app.currentPlayer = eu;
    const aviso = spyOn(app, 'addNotification');
    const eventos = TestBed.inject(ElectronEventsService);
    app.handleMatchFound({ data: partida() });

    eventos.matchCancelled.set({ matchId: 6, reason: 'timeout' });
    fixture.detectChanges();
    expect(app.matchFoundData?.matchId).toBe(7);
    expect(aviso).not.toHaveBeenCalled();

    eventos.matchCancelled.set({ matchId: 7, reason: 'declined_by_Bia#BR1' });
    fixture.detectChanges();
    expect(app.matchFoundData).toBeNull();
    expect(aviso).toHaveBeenCalledOnceWith('warning', 'Partida cancelada', 'Bia#BR1 recusou a partida.');

    // o mesmo cancelamento repetido, já fora da partida, não avisa de novo
    eventos.draftCancelled.set({ matchId: 7, reason: 'declined_by_Bia#BR1' });
    fixture.detectChanges();
    expect(aviso).toHaveBeenCalledTimes(1);
    fixture.destroy();
  });

  it('E78: os outros motivos também são ditos', () => {
    const app = novoApp();
    const aviso = spyOn(app, 'addNotification');
    // cada partida com o seu número, como o servidor faz: o aviso de uma já cancelada é ignorado (E397)
    for (const [matchId, reason] of [[7, 'timeout'], [8, 'confirmation_timeout'], [9, 'qualquer_outro']]) {
      app.handleMatchFound({ data: partida({ matchId }) });
      app.handleCancelled({ data: { matchId, reason } });
    }
    expect(aviso.calls.allArgs().map((a: any) => a[2])).toEqual([
      'O tempo para aceitar acabou.',
      'O tempo para confirmar o draft acabou.',
      'A partida foi cancelada.',
    ]);
  });

  it('E78: partida que some sem evento também é avisada', async () => {
    const app = novoApp();
    const aviso = spyOn(app, 'addNotification');
    app.handleMatchFound({ data: partida() });
    spyOn(TestBed.inject(ApiService), 'getCurrentCustomSessionId').and.returnValue('s');
    spyOn(TestBed.inject(ApiService), 'getMyActiveMatch').and.returnValue(of(null as any));
    spyOn(TestBed.inject(ApiService), 'getMatch').and.returnValue(of({ status: 'cancelled' }));

    await app.reconcileActiveMatch();
    expect(aviso).not.toHaveBeenCalled();
    await app.reconcileActiveMatch();

    expect(app.matchFoundData).toBeNull();
    expect(aviso).toHaveBeenCalledOnceWith('warning', 'Partida cancelada', 'A partida foi cancelada.');
  });

  it('E126: dado novo com o mesmo tempo antigo não faz a contagem voltar', () => {
    const { fixture, mostrar, passar, componente } = janela();
    passar(3000);
    mostrar(partida({ phase: 'match_found', acceptanceTimer: 30, acceptedCount: 1 }));
    passar(0);
    expect(componente.acceptTimeLeft()).toBe(27);

    // tempo novo do servidor vale
    mostrar(partida({ phase: 'match_found', acceptanceTimer: 15 }));
    passar(1000);
    expect(componente.acceptTimeLeft()).toBe(14);
    fixture.destroy();
  });

  it('E79: o aceite conta pelo relógio, mesmo com a janela parada', () => {
    const { fixture, passar, componente } = janela();
    jasmine.clock().mockDate(new Date(inicio.getTime() + 20000));
    passar(1000);
    expect(componente.acceptTimeLeft()).toBe(9);
    fixture.destroy();
  });

  it('E79: o draft também conta pelo relógio e obedece o tempo do servidor', () => {
    const fixture = TestBed.createComponent(DraftPickBanComponent);
    const draft = fixture.componentInstance;
    draft.updateTimerFromBackend({ matchId: 7, timeRemaining: 30 });
    jasmine.clock().mockDate(new Date(inicio.getTime() + 20000));
    jasmine.clock().tick(1000);
    expect(draft.timeRemaining()).toBe(9);

    draft.updateTimerFromBackend({ matchId: 7, timeRemaining: 25 });
    jasmine.clock().tick(1000);
    expect(draft.timeRemaining()).toBe(24);
    fixture.destroy();
  });

  it('E84: o app confirma que recebeu o início do draft e do jogo', () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    app.currentPlayer = eu;
    const enviado = spyOn(TestBed.inject(ApiService), 'sendWebSocketMessage');
    const eventos = TestBed.inject(ElectronEventsService);

    eventos.draftStarted.set({ matchId: 7, version: 1 });
    fixture.detectChanges();
    eventos.gameStarted.set({ matchId: 7 });
    fixture.detectChanges();

    expect(enviado.calls.allArgs().map(([m]: any) => [m.type, m.matchId])).toEqual(
      jasmine.arrayContaining([['draft_acknowledged', 7], ['game_acknowledged', 7]])
    );
    fixture.destroy();
  });

  it('E170: o aviso de início repetido não reabre o draft de quem já está dentro', () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    app.currentPlayer = eu;
    const eventos = TestBed.inject(ElectronEventsService);
    eventos.draftStarted.set({ matchId: 7, version: 3, timeRemaining: 30 });
    fixture.detectChanges();
    const antes = app.draftData;

    eventos.draftStarted.set({ matchId: 7, version: 3, timeRemaining: 30 });
    fixture.detectChanges();

    expect(app.draftData).toBe(antes);
    fixture.destroy();
  });

  it('E78: confirmação de outra partida não tira do draft atual', () => {
    const app = novoApp();
    app.inDraftPhase = true;
    app.draftData = { matchId: 7 };

    app.handleDraftConfirmed({ matchId: 6 });
    expect(app.inDraftPhase).toBeTrue();

    app.handleDraftConfirmed({ matchId: 7 });
    expect(app.inGamePhase).toBeTrue();
  });
});

